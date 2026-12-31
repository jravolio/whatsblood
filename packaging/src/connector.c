#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE
#endif
#include "connector.h"
#include "common.h"

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

bool connector_wanted(int argc, char *const environment[], const char *default_socket) {
    static const char *const looks[] = {"WBLOOD_VARIANT=", "WBLOOD_THEME=", "WBLOOD_LANGUAGE=", "WBLOOD_SIZE="};
    static const char socket_entry[] = "WBLOOD_SOCKET=";
    if (argc != 1) return false;
    for (; *environment; environment++) {
        const char *entry = *environment;
        if (strncmp(entry, "WBLOOD_", 7) != 0) continue;
        bool known = false;
        for (size_t i = 0; i < sizeof looks / sizeof *looks; i++) known |= strncmp(entry, looks[i], strlen(looks[i])) == 0;
        if (strncmp(entry, socket_entry, sizeof socket_entry - 1) == 0) {
            const char *path = entry + sizeof socket_entry - 1;
            known = !*path || strcmp(path, default_socket) == 0;
        }
        if (!known) return false;
    }
    return true;
}

// Out of the way of stdio, which may be closed here and is replaced in the worker.
static int move_high(int fd) {
    int copy = fcntl(fd, F_DUPFD_CLOEXEC, 32);
    int reason = errno;
    close(fd);
    errno = reason;
    return copy;
}

// The socket as stdin and stdout, and nothing else from this process: no descriptors, settings,
// blocked signals or terminal. stderr goes nowhere, since the engine log is not for messages.
static int spawn_worker(const char *program, const char *home, int fd) {
    const char *temp = getenv("TMPDIR");
    char home_entry[PATH_MAX + 8], temp_entry[PATH_MAX + 8];
    snprintf(home_entry, sizeof home_entry, "HOME=%s", home);
    snprintf(temp_entry, sizeof temp_entry, "TMPDIR=%s", temp && temp[0] == '/' ? temp : "/tmp");
    char *environment[] = {home_entry, temp_entry, "PATH=/usr/bin:/bin:/usr/sbin:/sbin", "LANG=en_US.UTF-8", NULL};
    char *arguments[] = {(char *)program, NULL};
    posix_spawn_file_actions_t files;
    posix_spawnattr_t attributes;
    int failure = posix_spawn_file_actions_init(&files);
    if (!failure) failure = posix_spawnattr_init(&attributes);
    if (failure) return failure;
    sigset_t none, usual;
    sigemptyset(&none);
    sigfillset(&usual);
    sigdelset(&usual, SIGKILL);
    sigdelset(&usual, SIGSTOP);
    posix_spawnattr_setsigmask(&attributes, &none);
    posix_spawnattr_setsigdefault(&attributes, &usual);
    short flags = POSIX_SPAWN_SETSID | POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF;
    failure = posix_spawn_file_actions_adddup2(&files, fd, STDIN_FILENO);
    if (!failure) failure = posix_spawn_file_actions_adddup2(&files, fd, STDOUT_FILENO);
    if (!failure) failure = posix_spawn_file_actions_addopen(&files, STDERR_FILENO, "/dev/null", O_WRONLY, 0);
#ifdef __APPLE__
    flags |= POSIX_SPAWN_CLOEXEC_DEFAULT;
#else
    if (!failure) failure = posix_spawn_file_actions_addclosefrom_np(&files, STDERR_FILENO + 1);
#endif
    if (!failure) failure = posix_spawnattr_setflags(&attributes, flags);
    pid_t pid;
    return failure ? failure : posix_spawn(&pid, program, &files, &attributes, arguments, environment);
}

int connector_start(const char *program, const char *home) {
    struct stat st;
    if (lstat(program, &st) != 0 || !S_ISREG(st.st_mode)) {
        wblood_fail("%s is missing.", path_leaf(program));
        return -1;
    }
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, pair) != 0) {
        wblood_fail("Could not start the connector: %s.", strerror(errno));
        return -1;
    }
    int ours = move_high(pair[0]), theirs = move_high(pair[1]), failure = ours < 0 || theirs < 0 ? EMFILE : 0;
    // macOS starts these at 8 KiB, which is many rounds for a long line. The default also works.
    int size = 256 * 1024;
    for (int i = 0; i < 2 && !failure; i++) {
        setsockopt(i ? theirs : ours, SOL_SOCKET, SO_SNDBUF, &size, sizeof size);
        setsockopt(i ? theirs : ours, SOL_SOCKET, SO_RCVBUF, &size, sizeof size);
    }
    // One process in between, so the worker belongs to launchd and is never a zombie of the window.
    pid_t between = failure ? -1 : fork();
    if (between == 0) _exit(chdir("/") == 0 ? spawn_worker(program, home, theirs) : errno);
    if (!failure && between < 0) failure = errno;
    if (theirs >= 0) close(theirs);
    int status = 0;
    pid_t done = -1;
    while (between > 0 && (done = waitpid(between, &status, 0)) < 0 && errno == EINTR) {}
    // With no status, a worker that did not start shows up as the end of the socket.
    if (!failure && done == between && status != 0) failure = WIFEXITED(status) ? WEXITSTATUS(status) : EIO;
    if (!failure) return ours;
    if (ours >= 0) close(ours);
    wblood_fail("Could not start the connector: %s.", strerror(failure));
    return -1;
}

bool connector_hand_over(int fd) {
    char value[32];
    snprintf(value, sizeof value, "%d:%d", fd, (int)getpid());
    return setenv(CONNECTOR_ENV, value, 1) == 0 && fcntl(fd, F_SETFD, 0) == 0;
}
