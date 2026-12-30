// Stands in for build/wblood-engine. Behaviour comes from a "mock-engine" file beside the archive,
// because the real supervisor passes no test environment.
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <libgen.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

extern char **environ;
static char folder[1024], mode[64];
static volatile sig_atomic_t stopping;
static void on_term(int s) { (void)s; stopping = 1; }

static void event(const char *text) {
    char path[1100];
    snprintf(path, sizeof path, "%s/engine-events", folder);
    int fd = open(path, O_WRONLY | O_CREAT | O_APPEND, 0600);
    dprintf(fd, "%s\n", text);
    close(fd);
}

static int serve(const char *path) {
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    strlcpy(a.sun_path, path, sizeof a.sun_path);
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    // Refusing to replace an existing socket proves that the app cleared the stale one.
    if (bind(fd, (struct sockaddr *)&a, sizeof a) != 0 || listen(fd, 16) != 0) { perror("bind"); exit(9); }
    return fd;
}

int main(int argc, char **argv) {
    if (argc != 5 || strcmp(argv[1], "--db") || strcmp(argv[3], "--socket")) return 64;
    char copy[1024], line[2048];
    strlcpy(copy, argv[2], sizeof copy);
    strlcpy(folder, dirname(copy), sizeof folder);
    snprintf(line, sizeof line, "%s/mock-engine", folder);
    FILE *f = fopen(line, "r");
    if (f) { fscanf(f, "%63s", mode); fclose(f); }
    if (access(argv[2], R_OK | W_OK) != 0) return 8;

    int tcp = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in to = {.sin_family = AF_INET, .sin_port = htons(9), .sin_addr.s_addr = inet_addr("127.0.0.1")};
    int blocked = connect(tcp, (struct sockaddr *)&to, sizeof to) != 0 && errno == EPERM;
    close(tcp);
    int leaked = 0, inherited = 0;
    for (char **e = environ; *e; e++) leaked += strncmp(*e, "WBLOOD_", 7) == 0;
    for (int fd = 3; fd < 256; fd++) inherited += fcntl(fd, F_GETFD) >= 0;
    snprintf(line, sizeof line, "start %d offline=%d wblood_env=%d fds=%d", getpid(), blocked, leaked, inherited);
    event(line);
    if (!strcmp(mode, "exit3")) { fprintf(stderr, "mock failure\n"); return 3; }

    if (!strcmp(mode, "slowstart")) usleep(800000);
    if (!strcmp(mode, "stubborn")) signal(SIGTERM, SIG_IGN);
    else {
        struct sigaction act = {.sa_handler = on_term};
        sigaction(SIGTERM, &act, NULL);
    }
    char agent[200];
    snprintf(agent, sizeof agent, "%s.agent", argv[4]);
    struct pollfd fds[2] = {{.fd = serve(argv[4]), .events = POLLIN}, {.fd = -1, .events = POLLIN}};
    if (!strcmp(mode, "exitbound")) return 3;
    if (strcmp(mode, "noagent")) fds[1].fd = serve(agent);
    while (!stopping) {
        if (poll(fds, 2, 1000) <= 0) continue;
        for (int i = 0; i < 2; i++) {
            if (!(fds[i].revents & POLLIN)) continue;
            int c = accept(fds[i].fd, NULL, NULL);
            if (c < 0) continue;
            ssize_t n = recv(c, line, sizeof line, 0);
            if (n > 0) dprintf(c, "{\"ok\":true,\"pid\":%d,\"agent\":%s}\n", getpid(), i ? "true" : "false");
            close(c);
        }
    }
    if (!strcmp(mode, "slowstop")) usleep(800000);
    snprintf(line, sizeof line, "stop %d", getpid());
    event(line);
    if (strcmp(mode, "leavesockets")) { unlink(argv[4]); unlink(agent); }
    return 0;
}
