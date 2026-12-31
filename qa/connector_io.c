// The window's transport and the launcher's worker start, over private socket pairs with made-up
// lines. Takes the path of a build of packaging/tests/mock_connector.c. Uses no network.
#include "../desktop/connector_io.c"
#include "../packaging/src/common.h"
#include "../packaging/src/connector.h"
#include <assert.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>

#define DEAD UINT64_MAX
enum { MIB = 1 << 20 };
static uint8_t big[MIB + 2], got[MIB];
static const char *self, *worker;
char wblood_error[1024];

bool wblood_fail(const char *format, ...) {
    va_list args;
    va_start(args, format);
    vsnprintf(wblood_error, sizeof wblood_error, format, args);
    va_end(args);
    return false;
}

static void name_link(int fd, int pid) {
    char value[64];
    snprintf(value, sizeof value, "%d:%d", fd, pid);
    assert(setenv(CONNECTOR_ENV, value, 1) == 0);
}

// Returns the other end of a fresh link, with small buffers so that long lines arrive in pieces.
static int fresh(void) {
    int pair[2], size = 4096;
    wblood_ui_link_close();
    assert(socketpair(AF_UNIX, SOCK_STREAM, 0, pair) == 0);
    for (int i = 0; i < 2; i++) assert(setsockopt(pair[i], SOL_SOCKET, SO_SNDBUF, &size, sizeof size) == 0);
    assert(fcntl(pair[1], F_SETFL, O_NONBLOCK) == 0);
    name_link(pair[0], getpid());
    link_adopt();
    assert(link_fd == pair[0] && !getenv(CONNECTOR_ENV));
    assert((fcntl(link_fd, F_GETFD) & FD_CLOEXEC) && (fcntl(link_fd, F_GETFL) & O_NONBLOCK));
    return pair[1];
}

static uint64_t send_text(const char *text) { return wblood_ui_link_send((const uint8_t *)text, strlen(text)); }
static void put(int fd, const char *text) { assert(write(fd, text, strlen(text)) == (ssize_t)strlen(text)); }

static void expect(const char *text) {
    assert(wblood_ui_link_next(got, sizeof got) == strlen(text) && memcmp(got, text, strlen(text)) == 0);
}

// Bounded wait for the next result other than "nothing yet".
static uint64_t wait_next(void) {
    for (int i = 0; i < 5000; i++) {
        uint64_t n = wblood_ui_link_next(got, sizeof got);
        if (n) return n;
        nanosleep(&(struct timespec){.tv_nsec = 1000000}, NULL);
    }
    assert(!"no answer in time");
    return 0;
}

static void framing(void) {
    int peer = fresh();
    assert(wblood_ui_link_next(got, sizeof got) == 0);
    put(peer, "{\"a\"");
    assert(wblood_ui_link_next(got, sizeof got) == 0);
    put(peer, ":1}\n\n\n{\"b\":2}\n{\"c\"");
    expect("{\"a\":1}");
    expect("{\"b\":2}");
    assert(wblood_ui_link_next(got, sizeof got) == 0);
    put(peer, ":3}\n");
    // Too little room reports an error once and keeps the line.
    assert(wblood_ui_link_next(got, 6) == DEAD && wblood_ui_link_next(NULL, 0) == DEAD);
    expect("{\"c\":3}");
    // Whole lines sent before the end still arrive. An unfinished one does not.
    put(peer, "{\"last\":1}\n{\"torn\"");
    close(peer);
    expect("{\"last\":1}");
    assert(wblood_ui_link_next(got, sizeof got) == DEAD && wblood_ui_link_next(got, sizeof got) == DEAD);
    assert(!send_text("{}") && link_fd == -1);
}

static void largest_incoming(size_t size, bool allowed) {
    int peer = fresh();
    memset(big, 'x', sizeof big);
    big[size] = '\n';
    size_t sent = 0;
    uint64_t n = 0;
    while (!n) {
        if (sent <= size) {
            ssize_t wrote = send(peer, big + sent, size + 1 - sent, LINK_SEND_FLAGS);
            if (wrote > 0) sent += (size_t)wrote;
        }
        n = wblood_ui_link_next(got, sizeof got);
    }
    assert(n == (allowed ? size : DEAD) && (link_fd >= 0) == allowed);
    if (allowed) assert(memcmp(got, big, size) == 0);
    close(peer);
}

static void blank_flood(void) {
    int peer = fresh();
    pid_t child = fork();
    assert(child >= 0);
    if (!child) {
        assert(fcntl(peer, F_SETFL, 0) == 0);
        close(link_fd);
        memset(big, '\n', sizeof big);
        for (;;) if (write(peer, big, sizeof big) < 0) _exit(0);
    }
    close(peer);
    for (int i = 0; i < 20; i++) assert(wblood_ui_link_next(got, sizeof got) == 0);
    assert(kill(child, SIGKILL) == 0 && waitpid(child, NULL, 0) == child);
}

static void sending(void) {
    int peer = fresh();
    assert(!send_text("") && !wblood_ui_link_send(NULL, 4) && !send_text("{}\n{}"));
    memset(big, 'y', sizeof big);
    assert(!wblood_ui_link_send(big, MIB + 1) && !wblood_ui_link_send(big, UINT64_MAX));
    // Nobody reads. Every accepted line is kept, then the queue refuses instead of waiting.
    size_t accepted = 0;
    while (accepted < 16 && wblood_ui_link_send(big, MIB)) accepted++;
    assert(accepted >= 2 && accepted < 16);
    // Drain in pieces. next() alone moves the queue, and refused lines fit again.
    size_t lines = 0, column = 0, wanted = accepted + 3, retried = 0;
    static uint8_t piece[70000];
    while (lines < wanted) {
        assert(wblood_ui_link_next(got, sizeof got) == 0);
        if (retried < 3 && wblood_ui_link_send(big, MIB)) retried++;
        ssize_t n = read(peer, piece, sizeof piece);
        for (ssize_t i = 0; i < n; i++) {
            if (piece[i] == '\n') {
                assert(column == MIB);
                column = 0;
                lines++;
            } else {
                assert(piece[i] == 'y');
                column++;
            }
        }
    }
    assert(retried == 3 && !column);
    // The default SIGPIPE action would end this process here.
    put(peer, "{\"bye\":1}\n");
    close(peer);
    assert(!send_text("{}") && !send_text("{}"));
    expect("{\"bye\":1}");
    assert(wblood_ui_link_next(got, sizeof got) == DEAD);
    // Closing hands over what fits, and is safe to repeat.
    peer = fresh();
    assert(send_text("{\"op\":\"cancel\"}") == 1);
    wblood_ui_link_close();
    wblood_ui_link_close();
    char text[64] = "";
    assert(read(peer, text, sizeof text) == 16 && strcmp(text, "{\"op\":\"cancel\"}\n") == 0);
    assert(read(peer, text, sizeof text) == 0);
    close(peer);
}

// Names that must never turn some other descriptor into the link.
static void rejected_names(void) {
    int pair[2], udp[2], file = open("/dev/null", O_RDWR);
    assert(socketpair(AF_UNIX, SOCK_STREAM, 0, pair) == 0 && socketpair(AF_UNIX, SOCK_DGRAM, 0, udp) == 0 && file >= 0);
    int tcp = socket(AF_INET, SOCK_STREAM, 0);
    assert(tcp >= 0);
    char good[32];
    snprintf(good, sizeof good, "%d:%d", pair[0], getpid());
    const char *formats[] = {"", ":", "x", "7", "7:", ":7", "-1:7", "99999999999999999999:7", "4: x"};
    for (size_t i = 0; i < sizeof formats / sizeof *formats; i++) {
        assert(setenv(CONNECTOR_ENV, formats[i], 1) == 0);
        link_adopt();
        assert(link_fd == -1 && !getenv(CONNECTOR_ENV));
    }
    strcat(good, "x");
    setenv(CONNECTOR_ENV, good, 1);
    link_adopt();
    int wrong[][2] = {{pair[0], getppid()}, {udp[0], getpid()}, {file, getpid()}, {tcp, getpid()}, {0, getpid()}, {900, getpid()}};
    for (size_t i = 0; i < sizeof wrong / sizeof *wrong; i++) {
        name_link(wrong[i][0], wrong[i][1]);
        link_adopt();
        assert(link_fd == -1 && !getenv(CONNECTOR_ENV));
    }
    // None of them was closed or changed either.
    assert(fcntl(pair[0], F_GETFD) == 0 && fcntl(pair[0], F_GETFL) == O_RDWR && fcntl(udp[0], F_GETFD) == 0);
    assert(wblood_ui_link_next(got, sizeof got) == DEAD && !send_text("{}"));
    int all[] = {pair[0], pair[1], udp[0], udp[1], file, tcp};
    for (int i = 0; i < 6; i++) close(all[i]);
}

static void eligibility(void) {
    const char *home = "/tmp/wblood-demo-1/ipc";
    char *plain[] = {"HOME=/x", "WBLOOD_THEME=dark", "WBLOOD_VARIANT=2", "WBLOOD_LANGUAGE=pt", "WBLOOD_SIZE=1180x760",
                     "WBLOOD_SOCKET=/tmp/wblood-demo-1/ipc", "XWBLOOD_PROBE=1", NULL};
    char *empty[] = {"WBLOOD_SOCKET=", NULL}, *none[] = {NULL};
    assert(connector_wanted(1, plain, home) && connector_wanted(1, empty, home) && connector_wanted(1, none, home));
    assert(!connector_wanted(2, none, home) && !connector_wanted(0, none, home));
    char *no[] = {"WBLOOD_DATA_HOME=/x", "WBLOOD_DATA_HOME=", "WBLOOD_SNAPSHOT=x.png", "WBLOOD_PROBE=1", "WBLOOD_OPEN_CHAT=3",
                  "WBLOOD_SCENE=inbox", "WBLOOD_SETUP_MS=0", "WBLOOD_SOCKET=/tmp/other", "WBLOOD_THEMES=1", "WBLOOD_LATER=1"};
    for (size_t i = 0; i < sizeof no / sizeof *no; i++) assert(!connector_wanted(1, (char *[]){"A=1", no[i], NULL}, home));
}

static void gone(int pid) {
    for (int i = 0; i < 5000; i++) {
        if (kill(pid, 0) != 0 && errno == ESRCH) return;
        nanosleep(&(struct timespec){.tv_nsec = 1000000}, NULL);
    }
    assert(!"the worker outlived its socket");
}

static int fact(const char *name) {
    const char *at = strstr((char *)got, name);
    assert(at);
    return atoi(at + strlen(name));
}

// This process after exec, where the constructor has already run.
static int as_window(const char *mode) {
    assert(link_fd >= 32 && !getenv(CONNECTOR_ENV) && (fcntl(link_fd, F_GETFD) & FD_CLOEXEC));
    assert(wblood_ui_link_next(got, sizeof got) == 0 && send_text("{\"op\":\"facts\"}"));
    uint64_t n = wait_next();
    assert(n < sizeof got);
    got[n] = 0;
    int pid = fact("\"pid\":");
    assert(!fact("\"fds\":") && !fact("\"blocked\":") && !fact("\"ignored\":") && fact("\"umask\":") == 077);
    // connector_start() waited for the process in between, so the worker already has its last parent.
    int parent = fact("\"parent\":");
    assert(parent != getpid() && (kill(parent, 0) == 0 || errno == EPERM));
    assert(strstr((char *)got, "\"leader\":true") && strstr((char *)got, "\"quiet\":true"));
    assert(strstr((char *)got, "\"cwd\":\"/\""));
    const char *environment = "\"env\":\"HOME=/synthetic home|TMPDIR=/tmp|PATH=/usr/bin:/bin:/usr/sbin:/sbin|LANG=en_US.UTF-8\"}";
    assert(strstr((char *)got, environment));
    // The largest line there and back, then a program started from here must not hold the socket.
    memset(big, 'z', sizeof big);
    assert(wblood_ui_link_send(big, MIB) && wait_next() == MIB && memcmp(got, big, MIB) == 0);
    pid_t child = fork();
    if (!child) {
        execl("/bin/sleep", "sleep", "30", (char *)NULL);
        _exit(1);
    }
    nanosleep(&(struct timespec){.tv_nsec = 50000000}, NULL);
    dprintf(STDOUT_FILENO, "%d\n", pid);
    if (strcmp(mode, "killed") == 0) {
        dprintf(STDOUT_FILENO, "%d\n", child);
        for (;;) pause();
    }
    if (strcmp(mode, "lost") == 0) {
        assert(kill(pid, SIGKILL) == 0 && wait_next() == DEAD && !send_text("{}"));
    } else {
        wblood_ui_link_close();
    }
    gone(pid);
    assert(kill(child, SIGKILL) == 0 && waitpid(child, NULL, 0) == child);
    // No worker is left for the window to reap.
    assert(waitpid(-1, NULL, WNOHANG) == -1 && errno == ECHILD);
    return 0;
}

// Does what the launcher does, with settings and descriptors the worker must not see.
static void launched(const char *mode) {
    int report[2];
    assert(pipe(report) == 0);
    pid_t window = fork();
    assert(window >= 0);
    if (!window) {
        assert(dup2(report[1], STDOUT_FILENO) == STDOUT_FILENO && dup2(report[1], 700) == 700);
        close(report[0]);
        close(report[1]);
        setenv("TMPDIR", "relative", 1);
        setenv("WBLOOD_SECRET", "leak", 1);
        setenv(CONNECTOR_ENV, "5:1", 1);
        signal(SIGUSR2, SIG_IGN);
        sigset_t held;
        sigemptyset(&held);
        sigaddset(&held, SIGTERM);
        sigprocmask(SIG_BLOCK, &held, NULL);
        umask(077);
        if (strcmp(mode, "closed") == 0) close(STDIN_FILENO);
        int fd = connector_start(worker, "/synthetic home");
        assert(fd >= 32 && (fcntl(fd, F_GETFD) & FD_CLOEXEC) && connector_hand_over(fd));
        execl(self, self, "--window", mode, (char *)NULL);
        _exit(1);
    }
    close(report[1]);
    FILE *lines = fdopen(report[0], "r");
    int pid = 0, child = 0, status;
    assert(lines && fscanf(lines, "%d", &pid) == 1 && pid > 1);
    if (strcmp(mode, "killed") == 0) {
        assert(fscanf(lines, "%d", &child) == 1 && child > 1);
        assert(kill(window, SIGKILL) == 0 && waitpid(window, &status, 0) == window);
        gone(pid);
        kill(child, SIGKILL);
    } else {
        assert(waitpid(window, &status, 0) == window && WIFEXITED(status) && WEXITSTATUS(status) == 0);
    }
    fclose(lines);
}

static void failed_starts(void) {
    char folder[] = "build/connector.XXXXXXXX", path[PATH_MAX];
    int before = dup(0);
    close(before);
    assert(mkdtemp(folder));
    snprintf(path, sizeof path, "%s/wblood-connector", folder);
    assert(connector_start(path, "/") == -1 && strstr(wblood_error, "wblood-connector is missing"));
    assert(symlink("/bin/cat", path) == 0 && connector_start(path, "/") == -1 && unlink(path) == 0);
    int fd = open(path, O_CREAT | O_WRONLY, 0600);
    assert(fd >= 0 && close(fd) == 0);
    char full[PATH_MAX];
    assert(realpath(path, full));
    assert(connector_start(full, "/") == -1 && strstr(wblood_error, "Permission denied"));
    assert(unlink(path) == 0 && rmdir(folder) == 0);
    int after = dup(0);
    close(after);
    assert(before == after && waitpid(-1, NULL, WNOHANG) == -1 && errno == ECHILD);
}

int main(int argc, char **argv) {
    alarm(60);
    if (argc == 3 && strcmp(argv[1], "--window") == 0) return as_window(argv[2]);
    static char self_path[PATH_MAX], worker_path[PATH_MAX];
    assert(argc == 2 && realpath(argv[0], self_path) && realpath(argv[1], worker_path));
    self = self_path;
    worker = worker_path;
    assert(link_fd == -1);
    rejected_names();
    framing();
    largest_incoming(MIB, true);
    largest_incoming(MIB + 1, false);
    blank_flood();
    sending();
    wblood_ui_link_close();
    eligibility();
    failed_starts();
    launched("quit");
    launched("closed");
    launched("lost");
    launched("killed");
    puts("Connector I/O passed framing, limits, backpressure, isolation, eligibility and shutdown checks");
    return 0;
}
