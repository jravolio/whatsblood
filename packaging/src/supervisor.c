// Contents/Helpers/wblood-supervisor ENGINE ARCHIVE SOCKET UI_PID. Started only by the launcher,
// which passes the descriptors listed in common.h. Owns the engine until UI_PID and every window
// opened from it are gone.
#include "common.h"

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/event.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static const double kReadyLimit = 15, kStopLimit = 5, kCrashWindow = 60;
enum { MAX_RESTARTS = 3 };

static const char *engine_path, *archive_path, *socket_path;
static Session session;
static pid_t engine;
static double engine_started;
static SocketFiles endpoints;
static bool observed;

static void announce(const char *text) {
    dprintf(FD_STATUS, "%s\n", text);
    close(FD_STATUS);
}

static void record(void) {
    session_write(FD_DATA_LOCK, &session);
    session_write(FD_SOCKET_LOCK, &session);
}

static bool start_engine(void) {
    extern char **environ;
    if (clear_sockets(FD_SOCKET_DIR, socket_path, observed ? &endpoints : NULL) != SOCKETS_CLEAR) return false;
    observed = false;
    posix_spawn_file_actions_t files;
    posix_spawnattr_t attributes;
    posix_spawn_file_actions_init(&files);
    posix_spawnattr_init(&attributes);
    sigset_t none, all;
    sigemptyset(&none);
    sigfillset(&all);
    posix_spawnattr_setsigmask(&attributes, &none);
    posix_spawnattr_setsigdefault(&attributes, &all);
    posix_spawnattr_setflags(&attributes,
                             POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETSIGMASK);
    // The engine keeps both locks open. If this process is killed, the archive stays locked
    // until the engine is gone too.
    for (int fd = 0; fd <= FD_SOCKET_LOCK; fd++) posix_spawn_file_actions_addinherit_np(&files, fd);
    char *arguments[] = {(char *)engine_path, "--db", (char *)archive_path, "--socket", (char *)socket_path, NULL};
    int failure = posix_spawn(&engine, engine_path, &files, &attributes, arguments, environ);
    posix_spawn_file_actions_destroy(&files);
    posix_spawnattr_destroy(&attributes);
    if (failure) {
        engine = 0;
        return wblood_fail("The engine could not start: %s.", strerror(failure));
    }
    proc_identify(engine, &session.engine);
    record();
    engine_started = wblood_now();
    return true;
}

static bool engine_ready(void) {
    char agent[WBLOOD_SOCKET_MAX + 8];
    snprintf(agent, sizeof agent, "%s.agent", socket_path);
    observed = remember_sockets(FD_SOCKET_DIR, socket_path, &endpoints) &&
               socket_answers(socket_path, engine) && socket_answers(agent, engine);
    return observed;
}

static void describe_exit(int status) {
    if (WIFSIGNALED(status)) wblood_fail("The engine stopped with signal %d.", WTERMSIG(status));
    else wblood_fail("The engine stopped with code %d.", WEXITSTATUS(status));
}

static void stop_engine(void) {
    if (!engine) return;
    kill(engine, SIGTERM);
    double limit = wblood_now() + kStopLimit;
    while (waitpid(engine, NULL, WNOHANG) == 0) {
        if (wblood_now() > limit) {
            fprintf(stderr, "supervisor: engine ignored TERM, killing it\n");
            kill(engine, SIGKILL);
            waitpid(engine, NULL, 0);
            break;
        }
        usleep(5000);
    }
    engine = 0;
}

// True once no process holds the other end. Waits up to the given time for that.
static bool windows_closed(int milliseconds) {
    struct pollfd windows = {.fd = FD_WINDOWS, .events = POLLIN};
    char ignored[64];
    while (poll(&windows, 1, milliseconds) > 0)
        if (read(FD_WINDOWS, ignored, sizeof ignored) <= 0) return true;
    return false;
}

// Both locks must be held by the launcher's own descriptors and name the same UI process.
static bool valid_handoff(pid_t ui) {
    for (int fd = FD_DATA_LOCK; fd <= FD_SOCKET_LOCK; fd++) {
        struct stat st;
        Session from = {0};
        if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_uid != getuid() ||
            flock(fd, LOCK_EX | LOCK_NB) != 0 || !session_read(fd, &from) || from.ui.pid != ui ||
            !proc_alive(&from.ui))
            return false;
        session.ui = from.ui;
        session.once = from.once;
    }
    struct stat dir, windows;
    if (fstat(FD_WINDOWS, &windows) != 0 || !S_ISFIFO(windows.st_mode)) return false;
    return fstat(FD_SOCKET_DIR, &dir) == 0 && S_ISDIR(dir.st_mode) && dir.st_uid == getuid() && !(dir.st_mode & 077);
}

int main(int argc, char **argv) {
    if (argc != 5 || !valid_handoff(atoi(argv[4]))) {
        fprintf(stderr, "wblood-supervisor is started by WhatsBlood.app.\n");
        return 64;
    }
    if (fork() != 0) _exit(0);
    engine_path = argv[1];
    archive_path = argv[2];
    socket_path = argv[3];
    pid_t ui = atoi(argv[4]);

    int queue = kqueue();
    int stops[] = {SIGTERM, SIGINT, SIGHUP};
    struct kevent change;
    for (int i = 0; i < 3; i++) {
        signal(stops[i], SIG_IGN);
        EV_SET(&change, stops[i], EVFILT_SIGNAL, EV_ADD, 0, 0, NULL);
        kevent(queue, &change, 1, NULL, 0, NULL);
    }
    signal(SIGPIPE, SIG_IGN);
    EV_SET(&change, SIGCHLD, EVFILT_SIGNAL, EV_ADD, 0, 0, NULL);
    kevent(queue, &change, 1, NULL, 0, NULL);
    EV_SET(&change, ui, EVFILT_PROC, EV_ADD, NOTE_EXIT, 0, NULL);
    bool watching = kevent(queue, &change, 1, NULL, 0, NULL) == 0;
    proc_identify(getpid(), &session.supervisor);
    record();

    bool announced = false, ready = false, running = watching && proc_alive(&session.ui);
    double crashes[MAX_RESTARTS] = {0}, restart_at = 0;
    int crash_count = 0;
    bool started = running && start_engine();
    if (running && !started) {
        announce(wblood_error);
        running = false;
    }
    while (running) {
        bool polling = (engine && !ready) || restart_at;
        struct timespec tick = {.tv_nsec = 5000000};
        struct kevent event;
        int n = kevent(queue, NULL, 0, &event, 1, polling ? &tick : NULL);
        if (n > 0 && event.filter == EVFILT_SIGNAL && event.ident != SIGCHLD) break;
        if (n > 0 && event.filter == EVFILT_READ && windows_closed(0)) break;
        if (n > 0 && event.filter == EVFILT_PROC) {
            // The wait only guards against calling a closing session a lasting one.
            if (windows_closed(100)) break;
            // Later windows still need the engine. This process now stands for them, so other
            // launches see a session in use.
            session.ui = session.supervisor;
            record();
            EV_SET(&change, FD_WINDOWS, EVFILT_READ, EV_ADD, 0, 0, NULL);
            if (kevent(queue, &change, 1, NULL, 0, NULL) != 0) break;
        }

        int status;
        bool lost = engine && waitpid(engine, &status, WNOHANG) == engine;
        if (lost) describe_exit(status);
        if (!lost && engine && !ready) {
            if (engine_ready()) {
                ready = true;
                if (!announced) announce("ready");
                announced = true;
            } else if (wblood_now() - engine_started > kReadyLimit) {
                stop_engine();
                wblood_fail("The engine did not answer in time.");
                lost = true;
            }
        }
        if (lost) {
            engine = 0;
            ready = false;
            session.engine = (Proc){0};
            record();
            fprintf(stderr, "supervisor: %s\n", wblood_error);
            if (!announced) {
                announce(wblood_error);
                break;
            }
            double oldest = crashes[crash_count % MAX_RESTARTS], now = wblood_now();
            if (crash_count >= MAX_RESTARTS && now - oldest < kCrashWindow) {
                // The UI keeps running and shows its offline state. A headless session ends.
                fprintf(stderr, "supervisor: too many failures, giving up\n");
                break;
            }
            crashes[crash_count++ % MAX_RESTARTS] = now;
            restart_at = now + 0.2;
        }
        if (restart_at && wblood_now() >= restart_at) {
            restart_at = 0;
            if (!start_engine()) {
                fprintf(stderr, "supervisor: %s\n", wblood_error);
                break;
            }
        }
    }

    stop_engine();
    // A crash can leave a bound socket before the first readiness check.
    // In that case use the same stale-socket checks as on a restart.
    if (started) clear_sockets(FD_SOCKET_DIR, socket_path, observed ? &endpoints : NULL);
    session = (Session){0};
    record();
    char lock_name[NAME_MAX + 1];
    snprintf(lock_name, sizeof lock_name, "%s.lock", path_leaf(socket_path));
    if (same_private_file(FD_SOCKET_DIR, lock_name, FD_SOCKET_LOCK)) unlinkat(FD_SOCKET_DIR, lock_name, 0);
    return 0;
}
