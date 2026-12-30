// Stands in for build/wblood. Prints the engine's reply, facts about itself, its arguments and, for
// "draft", its stdin. "exit N" returns N and "hang" waits for a signal.
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

int main(int argc, char **argv) {
    char buffer[4096];
    if (argc < 2 || argv[1][0] == '-') { puts("mock help"); return 0; }
    int inherited = 0;
    for (int fd = 3; fd < 256; fd++) inherited += fcntl(fd, F_GETFD) >= 0;
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    snprintf(a.sun_path, sizeof a.sun_path, "%s.agent", getenv("WBLOOD_SOCKET") ? getenv("WBLOOD_SOCKET") : "");
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (connect(fd, (struct sockaddr *)&a, sizeof a) != 0) {
        fprintf(stderr, "{\"ok\":false,\"error\":\"engine_unavailable\"}\n");
        return 3;
    }
    send(fd, "{\"op\":\"status\"}\n", 16, 0);
    ssize_t n = recv(fd, buffer, sizeof buffer, 0);
    if (n <= 0) return 3;
    fwrite(buffer, 1, (size_t)n, stdout);
    close(fd);

    int tcp = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in to = {.sin_family = AF_INET, .sin_port = htons(9), .sin_addr.s_addr = inet_addr("127.0.0.1")};
    int blocked = connect(tcp, (struct sockaddr *)&to, sizeof to) != 0 && errno == EPERM;
    close(tcp);
    printf("{\"pid\":%d,\"offline\":%s,\"fds\":%d,\"umask\":%d}\n", getpid(), blocked ? "true" : "false", inherited,
           umask(0));
    for (int i = 1; i < argc; i++) printf("%s|", argv[i]);
    printf("\n");
    fflush(stdout);
    fprintf(stderr, "mock stderr\n");
    if (!strcmp(argv[1], "draft"))
        while ((n = read(0, buffer, sizeof buffer)) > 0) fwrite(buffer, 1, (size_t)n, stdout);
    if (!strcmp(argv[1], "hang")) for (;;) pause();
    return argc > 2 && !strcmp(argv[1], "exit") ? atoi(argv[2]) : 0;
}
