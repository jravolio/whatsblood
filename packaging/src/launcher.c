// Contents/MacOS/WhatsBlood. Prepares private state, starts the supervisor, then becomes the UI with
// exec so macOS sees one app with one pid.
//   --headless  Stays as is, with no UI. The engine runs until this gets TERM, INT or HUP.
//   --attach    Opens the UI on an engine that is already running and does not manage it.
//   --once ...  Becomes the CLI instead of the UI, on the running session if there is one.
#include "common.h"
#include "connector.h"

#include <CoreFoundation/CoreFoundation.h>
#include <copyfile.h>
#include <errno.h>
#include <fcntl.h>
#include <mach-o/dyld.h>
#include <poll.h>
#include <pwd.h>
#include <sandbox.h>
#include <signal.h>
#include <spawn.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/event.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

enum { EXIT_USAGE = 64, EXIT_NO_ENGINE = 69, EXIT_LAUNCH = 70, EXIT_BUSY = 75 }; // Clear of the UI's own codes, 0 to 3.

static const double kStartupLimit = 20, kHandoverLimit = 12, kQueueLimit = 30, kOrphanGrace = 3;
static const off_t kLogLimit = 1 << 20;
static int data_lock = -1, socket_lock = -1, connector = -1;
static enum { OPEN, HEADLESS, ATTACH, ONCE } mode;
static mode_t caller_umask;

static bool may_show_alert(void) {
    return (mode == OPEN || mode == ATTACH) && getppid() == 1 && !getenv("WBLOOD_DATA_HOME") && !getenv("WBLOOD_SNAPSHOT") &&
           !getenv("WBLOOD_PROBE");
}

__attribute__((noreturn, format(printf, 2, 3))) static void quit(int code, const char *format, ...) {
    char message[1200];
    va_list args;
    va_start(args, format);
    vsnprintf(message, sizeof message, format, args);
    va_end(args);
    if (mode == ONCE) {
        // Same shape as the CLI's own errors, so a caller parses one format.
        const char *name = code == EXIT_BUSY ? "busy" : code == EXIT_NO_ENGINE ? "session_required" : "launch_failed";
        fprintf(stderr, "{\"ok\":false,\"error\":\"%s\",\"detail\":\"", name);
        for (const char *c = message; *c; c++) {
            if (*c == '"' || *c == '\\') fputc('\\', stderr);
            fputc((unsigned char)*c < 32 ? ' ' : *c, stderr);
        }
        fputs("\"}\n", stderr);
    } else {
        fprintf(stderr, "WhatsBlood: %s\n", message);
    }
    if (data_lock >= 0) close(data_lock);
    if (socket_lock >= 0) close(socket_lock);
    if (connector >= 0) close(connector); // The worker stops now, not when the alert is dismissed.
    if (may_show_alert()) {
        CFStringRef text = CFStringCreateWithCString(NULL, message, kCFStringEncodingUTF8);
        CFStringRef title = code == EXIT_BUSY ? CFSTR("WhatsBlood is already open") : CFSTR("WhatsBlood could not open");
        CFOptionFlags response;
        CFUserNotificationDisplayAlert(0, kCFUserNotificationStopAlertLevel, NULL, NULL, NULL, title, text, NULL, NULL,
                                       NULL, &response);
    }
    exit(code);
}

// The UI, supervisor and engine all inherit this. Unix sockets keep working. Only the connector,
// which has already started by then, does not.
static void go_offline(void) {
    static const char profile[] = "(version 1)(allow default)"
                                  "(deny network-outbound (remote ip))"
                                  "(deny network-inbound (local ip))"
                                  "(deny network-bind (local ip))";
    char *reason = NULL;
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    if (sandbox_init(profile, 0, &reason) != 0)
        quit(EXIT_LAUNCH, "Could not turn off network access: %s.", reason ? reason : "unknown error");
#pragma clang diagnostic pop
}

static void bundle_path(char out[PATH_MAX], const char *contents, const char *item) {
    if (snprintf(out, PATH_MAX, "%s/%s", contents, item) >= PATH_MAX) quit(EXIT_LAUNCH, "The app path is too long.");
    struct stat st;
    if (lstat(out, &st) != 0 || !S_ISREG(st.st_mode))
        quit(EXIT_LAUNCH, "This copy of WhatsBlood is incomplete. %s is missing.", item);
}

static void find_contents(char contents[PATH_MAX]) {
    char raw[PATH_MAX];
    uint32_t size = sizeof raw;
    if (_NSGetExecutablePath(raw, &size) != 0 || !realpath(raw, contents))
        quit(EXIT_LAUNCH, "Could not find the app's own files.");
    for (int i = 0; i < 2; i++) {
        char *slash = strrchr(contents, '/');
        if (!slash || slash == contents) quit(EXIT_LAUNCH, "WhatsBlood must run from inside its app bundle.");
        *slash = 0;
    }
}

static const char *home_folder(void) {
    const char *home = getenv("HOME");
    struct passwd *user = home && home[0] == '/' ? NULL : getpwuid(getuid());
    if (user) home = user->pw_dir;
    return home && home[0] == '/' ? home : NULL;
}

static const char *account_home(void) {
    const char *home = getenv("HOME");
    struct passwd *user = getpwuid(getuid());
    const char *own = user ? user->pw_dir : NULL;
    return own && own[0] == '/' && (!home || strcmp(home, own) == 0) ? own : NULL;
}

static void default_socket(char out[WBLOOD_SOCKET_MAX]) {
    snprintf(out, WBLOOD_SOCKET_MAX, "/tmp/wblood-demo-%u/ipc", getuid());
}

// The sample chats work without it, so a failure only leaves the window with no connection.
static void start_connector(const char *contents, int argc) {
    extern char **environ;
    char program[PATH_MAX], usual[WBLOOD_SOCKET_MAX];
    const char *home = account_home();
    default_socket(usual);
    if (!home || !connector_wanted(argc, environ, usual)) return;
    if (snprintf(program, sizeof program, "%s/Helpers/wblood-connector", contents) >= (int)sizeof program) return;
    connector = connector_start(program, home);
    if (connector < 0) fprintf(stderr, "WhatsBlood: %s\n", wblood_error);
}

static void choose_paths(char data[PATH_MAX], char sock[PATH_MAX]) {
    const char *override = getenv("WBLOOD_DATA_HOME");
    if (override && *override) {
        if (strlcpy(data, override, PATH_MAX) >= PATH_MAX) quit(EXIT_LAUNCH, "WBLOOD_DATA_HOME is too long.");
    } else {
        const char *home = home_folder();
        if (!home) quit(EXIT_LAUNCH, "Could not find your home folder.");
        if (snprintf(data, PATH_MAX, "%s/Library/Application Support/WhatsBlood Offline", home) >= PATH_MAX)
            quit(EXIT_LAUNCH, "Your home folder path is too long.");
    }
    override = getenv("WBLOOD_SOCKET");
    if (override && *override) {
        if (strlcpy(sock, override, PATH_MAX) >= PATH_MAX) quit(EXIT_LAUNCH, "WBLOOD_SOCKET is too long.");
    } else {
        default_socket(sock);
    }
    if (strlen(sock) >= WBLOOD_SOCKET_MAX) quit(EXIT_LAUNCH, "WBLOOD_SOCKET must be shorter than %d bytes.", WBLOOD_SOCKET_MAX);
    if (sock[0] != '/' || !*path_leaf(sock)) quit(EXIT_LAUNCH, "WBLOOD_SOCKET must be an absolute path to a socket.");
}

// A probe can post sample messages and clear saved replies. Keep scripted launches off the
// ordinary archive and its socket, including when a test runs with --attach.
static void check_test_paths(const char *data, const char *sock) {
    if (mode != OPEN && mode != ATTACH) return;
    const char *shot = getenv("WBLOOD_SNAPSHOT"), *probe = getenv("WBLOOD_PROBE");
    if ((!shot || !*shot) && (!probe || !*probe)) return;
    const char *override = getenv("WBLOOD_DATA_HOME"), *home = getenv("HOME");
    char default_sock[WBLOOD_SOCKET_MAX], default_data[PATH_MAX];
    default_socket(default_sock);
    snprintf(default_data, sizeof default_data, "%s/Library/Application Support/WhatsBlood Offline", home ? home : "");
    if (!override || !*override || strcmp(data, default_data) == 0 || strcmp(sock, default_sock) == 0)
        quit(EXIT_USAGE, "Offscreen tests need a separate WBLOOD_DATA_HOME and WBLOOD_SOCKET.");
}

static int open_parent(const char *path, bool create) {
    char parent[PATH_MAX];
    strlcpy(parent, path, sizeof parent);
    *strrchr(parent, '/') = 0;
    int fd = open_private_dir(parent, create);
    if (fd < 0) quit(EXIT_LAUNCH, "%s", wblood_error);
    return fd;
}

// Stops an engine that outlived its supervisor. Call repeatedly until the engine is gone.
static void stop_orphan(const Session *session, double *since) {
    if (proc_alive(&session->supervisor) || !proc_alive(&session->engine)) return;
    if (!*since) {
        *since = wblood_now();
        kill(session->engine.pid, SIGTERM);
    } else if (wblood_now() - *since > kOrphanGrace) {
        kill(session->engine.pid, SIGKILL);
    }
}

static bool peek_session(int dir, const char *name, Session *out) {
    int fd = open_private_file(dir, name, O_RDONLY);
    bool known = fd >= 0 && session_read(fd, out);
    if (fd >= 0) close(fd);
    return known;
}

// Waits out a session that is closing or running one command, and stops an engine whose
// supervisor and UI are gone. A lasting session is returned in *host with -1, or refused.
static int take_lock(int dir, const char *name, Session *host) {
    double start = wblood_now(), orphan_since = 0;
    for (;;) {
        bool busy;
        int fd = lock_file(dir, name, &busy);
        if (fd >= 0) return fd;
        if (!busy) quit(EXIT_LAUNCH, "%s", wblood_error);
        Session other = {0};
        bool known = peek_session(dir, name, &other), in_use = known && proc_alive(&other.ui);
        if (in_use && !other.once) {
            if (!host) quit(EXIT_BUSY, "WhatsBlood is already running with this archive or socket.");
            *host = other;
            return -1;
        }
        if (known && !in_use) stop_orphan(&other, &orphan_since);
        if (wblood_now() - start > (mode == ONCE ? kQueueLimit : kHandoverLimit))
            quit(EXIT_BUSY, in_use ? "An agent command is still using this archive or socket."
                                   : "The previous WhatsBlood session has not closed yet.");
        usleep(20000);
    }
}

static bool is_sqlite(int fd) {
    char header[16];
    return pread(fd, header, sizeof header, 0) == sizeof header && memcmp(header, "SQLite format 3", 16) == 0;
}

// Creates the archive from the seed once. An existing archive is only ever checked.
static void prepare_archive(int dir, const char *seed_path) {
    static const char *sidecars[] = {WBLOOD_ARCHIVE "-wal", WBLOOD_ARCHIVE "-shm", WBLOOD_ARCHIVE "-journal"};
    const char *leftover = NULL;
    for (int i = 0; i < 3; i++) {
        int fd = open_private_file(dir, sidecars[i], O_RDONLY);
        if (fd >= 0) {
            leftover = sidecars[i];
            close(fd);
        } else if (errno != ENOENT) {
            quit(EXIT_LAUNCH, "%s", wblood_error);
        }
    }
    int fd = open_private_file(dir, WBLOOD_ARCHIVE, O_RDONLY);
    if (fd >= 0) {
        if (!is_sqlite(fd)) quit(EXIT_LAUNCH, "The saved archive %s is damaged. It was left unchanged.", WBLOOD_ARCHIVE);
        fchmod(fd, 0600);
        close(fd);
        return;
    }
    if (errno != ENOENT) quit(EXIT_LAUNCH, "%s", wblood_error);
    // SQLite would replay an old journal into a fresh copy.
    if (leftover) quit(EXIT_LAUNCH, "%s is missing but %s remains. Nothing was changed.", WBLOOD_ARCHIVE, leftover);

    int seed = open(seed_path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (seed < 0 || !is_sqlite(seed)) quit(EXIT_LAUNCH, "The bundled sample archive is damaged.");
    char partial[64];
    snprintf(partial, sizeof partial, "." WBLOOD_ARCHIVE ".%08x%08x.partial", arc4random(), arc4random());
    fd = open_private_file(dir, partial, O_RDWR | O_CREAT | O_EXCL);
    if (fd < 0) quit(EXIT_LAUNCH, "%s", wblood_error);
    struct stat from, to;
    bool copied = fcopyfile(seed, fd, NULL, COPYFILE_DATA) == 0 && fsync(fd) == 0 && fstat(seed, &from) == 0 &&
                  fstat(fd, &to) == 0 && from.st_size == to.st_size && same_private_file(dir, partial, fd) &&
                  renameatx_np(dir, partial, dir, WBLOOD_ARCHIVE, RENAME_EXCL) == 0;
    int reason = errno;
    if (!copied && same_private_file(dir, partial, fd)) unlinkat(dir, partial, 0);
    close(fd);
    close(seed);
    if (!copied) {
        quit(EXIT_LAUNCH, "Could not create the sample archive: %s.", strerror(reason));
    }
    fsync(dir);
}

// Goes through a high copy so that no source is overwritten by an earlier target.
static void pass_fd(posix_spawn_file_actions_t *files, int fd, int target, int copies[], int *count) {
    int copy = fcntl(fd, F_DUPFD_CLOEXEC, 32);
    if (copy < 0) quit(EXIT_LAUNCH, "Too many open files.");
    posix_spawn_file_actions_adddup2(files, copy, target);
    copies[(*count)++] = copy;
}

// Returns the end of the pipe that windows hold. See FD_WINDOWS.
static int start_supervisor(const char *program, const char *engine, const char *archive, const char *sock, int data_dir,
                            int socket_dir) {
    int log = open_private_file(data_dir, WBLOOD_LOG, O_WRONLY | O_CREAT | O_APPEND);
    if (log < 0) quit(EXIT_LAUNCH, "%s", wblood_error);
    static const char log_head[] = "wblood engine log\n";
    int log_check = open_private_file(data_dir, WBLOOD_LOG, O_RDONLY);
    if (log_check < 0 || !file_starts_with(log_check, log_head, true))
        quit(EXIT_LAUNCH, "%s was not written by WhatsBlood. It was left unchanged.", WBLOOD_LOG);
    close(log_check);
    struct stat log_info = {0};
    if (fstat(log, &log_info) == 0 && log_info.st_size > kLogLimit && ftruncate(log, 0) == 0) log_info.st_size = 0;
    if (log_info.st_size == 0) write(log, log_head, sizeof log_head - 1);
    int status[2];
    if (pipe(status) != 0) quit(EXIT_LAUNCH, "Could not start the engine: %s.", strerror(errno));
    fcntl(status[0], F_SETFD, FD_CLOEXEC);
    fcntl(status[1], F_SETFD, FD_CLOEXEC);
    int held[2];
    if (pipe(held) != 0) quit(EXIT_LAUNCH, "Could not start the engine: %s.", strerror(errno));
    fcntl(held[0], F_SETFD, FD_CLOEXEC);
    fcntl(held[1], F_SETFD, FD_CLOEXEC);

    posix_spawn_file_actions_t files;
    posix_spawnattr_t attributes;
    posix_spawn_file_actions_init(&files);
    posix_spawnattr_init(&attributes);
    // Its own session, so quitting the app does not take the supervisor down before it cleans up.
    posix_spawnattr_setflags(&attributes, POSIX_SPAWN_SETSID | POSIX_SPAWN_CLOEXEC_DEFAULT);
    posix_spawn_file_actions_addopen(&files, 0, "/dev/null", O_RDONLY, 0);
    int copies[7], count = 0;
    pass_fd(&files, log, 1, copies, &count);
    pass_fd(&files, log, 2, copies, &count);
    pass_fd(&files, data_lock, FD_DATA_LOCK, copies, &count);
    pass_fd(&files, socket_lock, FD_SOCKET_LOCK, copies, &count);
    pass_fd(&files, status[1], FD_STATUS, copies, &count);
    pass_fd(&files, socket_dir, FD_SOCKET_DIR, copies, &count);
    pass_fd(&files, held[0], FD_WINDOWS, copies, &count);

    char pid_text[16];
    snprintf(pid_text, sizeof pid_text, "%d", getpid());
    char *arguments[] = {(char *)program, (char *)engine, (char *)archive, (char *)sock, pid_text, NULL};
    const char *home = getenv("HOME"), *temp = getenv("TMPDIR");
    char home_entry[PATH_MAX + 8], temp_entry[PATH_MAX + 8];
    snprintf(home_entry, sizeof home_entry, "HOME=%s", home ? home : "/var/empty");
    snprintf(temp_entry, sizeof temp_entry, "TMPDIR=%s", temp ? temp : "/tmp");
    char *environment[] = {home_entry, temp_entry, "PATH=/usr/bin:/bin", "LANG=en_US.UTF-8", NULL};
    pid_t pid;
    int failure = posix_spawn(&pid, program, &files, &attributes, arguments, environment);
    if (failure) quit(EXIT_LAUNCH, "Could not start the engine: %s.", strerror(failure));
    posix_spawn_file_actions_destroy(&files);
    posix_spawnattr_destroy(&attributes);
    while (count) close(copies[--count]);
    close(status[1]);
    close(held[0]);
    close(log);
    // The supervisor forks away at once so the UI never owns a child it did not start.
    while (waitpid(pid, NULL, 0) < 0 && errno == EINTR) {}

    char reply[1024] = {0};
    size_t used = 0;
    double limit = wblood_now() + kStartupLimit;
    while (used < sizeof reply - 1 && !strchr(reply, '\n')) {
        struct pollfd wait = {.fd = status[0], .events = POLLIN};
        int left = (int)((limit - wblood_now()) * 1000);
        if (left <= 0) break;
        int ready = poll(&wait, 1, left);
        if (ready < 0 && errno == EINTR) continue;
        ssize_t n = ready > 0 ? read(status[0], reply + used, sizeof reply - 1 - used) : 0;
        if (n <= 0) break;
        used += (size_t)n;
    }
    close(status[0]);
    char *end = strchr(reply, '\n');
    if (end) *end = 0;
    if (strcmp(reply, "ready") != 0)
        quit(EXIT_LAUNCH, "%s Details are in %s next to the archive.", *reply ? reply : "The engine did not start.",
             WBLOOD_LOG);
    return held[1];
}

// Stays alive as the process the supervisor watches. Exits only after the engine has stopped.
__attribute__((noreturn)) static void serve(const char *sock, int socket_dir, const char *lock_name) {
    Session session = {0};
    SocketFiles endpoints;
    bool observed = remember_sockets(socket_dir, sock, &endpoints);
    if (!session_read(data_lock, &session)) quit(EXIT_LAUNCH, "The engine session could not be read.");
    int queue = kqueue();
    struct kevent change, event;
    int stops[] = {SIGTERM, SIGINT, SIGHUP};
    for (int i = 0; i < 3; i++) {
        signal(stops[i], SIG_IGN);
        EV_SET(&change, stops[i], EVFILT_SIGNAL, EV_ADD, 0, 0, NULL);
        kevent(queue, &change, 1, NULL, 0, NULL);
    }
    EV_SET(&change, session.supervisor.pid, EVFILT_PROC, EV_ADD, NOTE_EXIT, 0, NULL);
    bool stopped = kevent(queue, &change, 1, NULL, 0, NULL) != 0;
    if (!stopped) {
        signal(SIGPIPE, SIG_IGN);
        printf("ready %s\n", sock);
        fflush(stdout);
        while (kevent(queue, NULL, 0, &event, 1, NULL) < 0 && errno == EINTR) {}
        stopped = event.filter == EVFILT_PROC;
    }
    if (!stopped && proc_alive(&session.supervisor)) kill(session.supervisor.pid, SIGTERM);
    double start = wblood_now(), orphan_since = 0;
    bool abandoned = false;
    // Both locks stay held here, so no other session can start until everything has stopped.
    while (session_read(data_lock, &session) &&
           (proc_alive(&session.supervisor) || proc_alive(&session.engine))) {
        abandoned = !proc_alive(&session.supervisor);
        stop_orphan(&session, &orphan_since);
        if (wblood_now() - start > kHandoverLimit) quit(EXIT_LAUNCH, "The engine did not stop.");
        usleep(5000);
    }
    if (abandoned && session.supervisor.pid) {
        if (observed) clear_sockets(socket_dir, sock, &endpoints);
        if (same_private_file(socket_dir, lock_name, socket_lock)) unlinkat(socket_dir, lock_name, 0);
    }
    if (stopped) quit(EXIT_LAUNCH, "The engine stopped. Details are in %s next to the archive.", WBLOOD_LOG);
    exit(0);
}

// Replaces this process, so the caller's pid, stdio, signals and exit code belong to the program.
__attribute__((noreturn)) static void become(const char *item, const char *contents, const char *sock, char **argv) {
    char program[PATH_MAX], voice[PATH_MAX];
    bundle_path(program, contents, item);
    bundle_path(voice, contents, "Resources/voice.wav");
    if (setenv("WBLOOD_SOCKET", sock, 1) != 0 || setenv("WBLOOD_VOICE", voice, 1) != 0) quit(EXIT_LAUNCH, "Out of memory.");
    umask(caller_umask);
    argv[0] = program;
    execv(program, argv);
    quit(EXIT_LAUNCH, "Could not start %s: %s.", item, strerror(errno));
}

// Reads nothing but the socket: no archive, no locks, no supervisor.
__attribute__((noreturn)) static void attach(const char *contents, const char *sock, char **argv) {
    struct stat st;
    Session host = {0};
    char lock_name[NAME_MAX + 1];
    int dir = open_parent(sock, false);
    snprintf(lock_name, sizeof lock_name, "%s.lock", path_leaf(sock));
    if (peek_session(dir, lock_name, &host) && host.once && proc_alive(&host.ui))
        quit(EXIT_NO_ENGINE, "Only an agent command is using %s. Its engine is about to stop.", sock);
    if (fstatat(dir, path_leaf(sock), &st, AT_SYMLINK_NOFOLLOW) != 0 || !S_ISSOCK(st.st_mode) ||
        st.st_uid != getuid() || !socket_answers(sock, 0))
        quit(EXIT_NO_ENGINE, "No engine is answering at %s.", sock);
    argv[1] = NULL;
    become("MacOS/WhatsBloodUI", contents, sock, argv);
}

// Becomes the CLI when a lasting session owns this archive on this socket. Otherwise returns the
// archive lock, and the caller starts an engine for this one command.
static int join_session(int data_dir, int socket_dir, const char *lock_name, const char *contents, const char *sock,
                        char **argv) {
    char agent[WBLOOD_SOCKET_MAX + 8];
    snprintf(agent, sizeof agent, "%s.agent", sock);
    double start = wblood_now();
    for (;;) {
        Session host = {0}, other = {0};
        int fd = take_lock(data_dir, WBLOOD_DATA_LOCK, &host);
        if (fd >= 0) return fd;
        if (peek_session(socket_dir, lock_name, &other) && proc_same(&other.ui, &host.ui)) {
            if (host.engine.pid && socket_answers(agent, host.engine.pid)) become("Helpers/wblood", contents, sock, argv);
        } else if (peek_session(data_dir, WBLOOD_DATA_LOCK, &other) && proc_same(&other.ui, &host.ui)) {
            // Still the same session, so the mismatch is real and not a session that just closed.
            quit(EXIT_BUSY, "This archive is open in a WhatsBlood session on another socket.");
        }
        if (wblood_now() - start > kStartupLimit) quit(EXIT_BUSY, "The running WhatsBlood session is not answering.");
        usleep(20000);
    }
}

int main(int argc, char **argv) {
    if (argc > 1 && strcmp(argv[1], "--headless") == 0) mode = HEADLESS;
    if (argc > 1 && strcmp(argv[1], "--attach") == 0) mode = ATTACH;
    if (argc > 1 && strcmp(argv[1], "--once") == 0) mode = ONCE;
    if ((mode == HEADLESS || mode == ATTACH) && argc != 2) quit(EXIT_USAGE, "%s takes no other arguments.", argv[1]);
    caller_umask = umask(077);
    unsetenv(CONNECTOR_ENV);
    char contents[PATH_MAX], engine[PATH_MAX], supervisor[PATH_MAX], seed[PATH_MAX], unused[PATH_MAX];
    char data[PATH_MAX], sock[PATH_MAX], archive[PATH_MAX];
    find_contents(contents);
    if (mode == OPEN) start_connector(contents, argc);
    go_offline();
    choose_paths(data, sock);
    check_test_paths(data, sock);
    if (mode == ATTACH) attach(contents, sock, argv);
    // The CLI's command comes first. Anything else is its help or a usage error and needs no engine.
    if (mode == ONCE && (argc == 2 || argv[2][0] == '-')) become("Helpers/wblood", contents, sock, argv + 1);
    bundle_path(unused, contents, "MacOS/WhatsBloodUI");
    bundle_path(engine, contents, "Helpers/wblood-engine");
    bundle_path(supervisor, contents, "Helpers/wblood-supervisor");
    bundle_path(seed, contents, "Resources/seed.sqlite");
    bundle_path(unused, contents, "Resources/voice.wav");

    int data_dir = open_private_dir(data, true);
    if (data_dir < 0) quit(EXIT_LAUNCH, "%s", wblood_error);
    int socket_dir = open_parent(sock, true);
    if (snprintf(archive, sizeof archive, "%s/%s", data, WBLOOD_ARCHIVE) >= (int)sizeof archive)
        quit(EXIT_LAUNCH, "The archive path is too long.");

    char lock_name[NAME_MAX + 1];
    snprintf(lock_name, sizeof lock_name, "%s.lock", path_leaf(sock));
    if (mode == ONCE) {
        data_lock = join_session(data_dir, socket_dir, lock_name, contents, sock, argv + 1);
        if (strcmp(argv[2], "watch") == 0)
            quit(EXIT_NO_ENGINE, "watch needs a running session. Open WhatsBlood or start it with --headless.");
    } else {
        data_lock = take_lock(data_dir, WBLOOD_DATA_LOCK, NULL);
    }
    socket_lock = take_lock(socket_dir, lock_name, NULL);
    Session session = {.once = mode == ONCE};
    proc_identify(getpid(), &session.ui);
    // Socket first: join_session() relies on it when it sees this session in the archive lock.
    session_write(socket_lock, &session);
    session_write(data_lock, &session);

    SocketResult sockets = clear_sockets(socket_dir, sock, NULL);
    if (sockets != SOCKETS_CLEAR) quit(sockets == SOCKETS_BUSY ? EXIT_BUSY : EXIT_LAUNCH, "%s", wblood_error);
    prepare_archive(data_dir, seed);
    int windows = start_supervisor(supervisor, engine, archive, sock, data_dir, socket_dir);

    if (mode == HEADLESS) serve(sock, socket_dir, lock_name);
    if (mode == ONCE) become("Helpers/wblood", contents, sock, argv + 1);
    // Stdin, because NSTask passes that and nothing else to a window opened from this one.
    if (dup2(windows, STDIN_FILENO) != STDIN_FILENO || fcntl(STDIN_FILENO, F_SETFD, 0) != 0)
        quit(EXIT_LAUNCH, "Could not prepare the window: %s.", strerror(errno));
    if (connector >= 0 && !connector_hand_over(connector)) quit(EXIT_LAUNCH, "Could not prepare the window: %s.", strerror(errno));
    become("MacOS/WhatsBloodUI", contents, sock, argv);
}
