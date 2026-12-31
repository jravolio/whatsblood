// Stands in for wblood-connector. Sends nothing until asked, answers {"op":"facts"} with what it was
// given and returns any other line as it came. Ends with its input. Also builds on Linux.
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

extern char **environ;

static void facts(void) {
    int extra = 0, blocked = 0, ignored = 0;
    for (int fd = 3; fd < 1024; fd++) extra += fcntl(fd, F_GETFD) >= 0;
    sigset_t mask;
    sigprocmask(SIG_BLOCK, NULL, &mask);
    for (int s = 1; s < 32; s++) {
        struct sigaction now;
        blocked += sigismember(&mask, s) == 1;
        ignored += sigaction(s, NULL, &now) == 0 && now.sa_handler == SIG_IGN;
    }
    struct stat err, null;
    int quiet = fstat(2, &err) == 0 && stat("/dev/null", &null) == 0 && err.st_rdev == null.st_rdev;
    // Loopback only. Port 9 refuses it, unless the sandbox answers first.
    int tcp = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in to = {.sin_family = AF_INET, .sin_port = htons(9), .sin_addr.s_addr = inet_addr("127.0.0.1")};
    int offline = connect(tcp, (struct sockaddr *)&to, sizeof to) != 0 && errno == EPERM;
    close(tcp);
    char folder[PATH_MAX] = "";
    if (!getcwd(folder, sizeof folder)) folder[0] = 0;
    mode_t mask_now = umask(077);
    printf("{\"pid\":%d,\"parent\":%d,\"leader\":%s,\"fds\":%d,\"blocked\":%d,\"ignored\":%d,\"quiet\":%s,"
           "\"offline\":%s,\"cwd\":\"%s\",\"umask\":%d,\"env\":\"",
           getpid(), getppid(), getsid(0) == getpid() ? "true" : "false", extra, blocked, ignored, quiet ? "true" : "false",
           offline ? "true" : "false", folder, (int)mask_now);
    for (char **e = environ; *e; e++) printf("%s%s", *e, e[1] ? "|" : "");
    printf("\"}\n");
    fflush(stdout);
}

int main(void) {
    char *line = NULL;
    size_t room = 0;
    ssize_t n;
    while ((n = getline(&line, &room, stdin)) > 0) {
        if (strcmp(line, "{\"op\":\"facts\"}\n") == 0) facts();
        else if (fwrite(line, 1, (size_t)n, stdout) != (size_t)n || fflush(stdout) != 0) return 1;
    }
    free(line);
    return 0;
}
