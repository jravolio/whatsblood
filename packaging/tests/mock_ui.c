// Stands in for build/WhatsBloodUI. No window. Reports what it was given to WBLOOD_MOCK_REPORT, then exits with
// WBLOOD_MOCK_EXIT, or waits for a signal when that is unset.
#include <CoreFoundation/CoreFoundation.h>
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

static const char *value(const char *name) { const char *v = getenv(name); return v ? v : ""; }

int main(int argc, char **argv) {
    char identifier[256] = "", partial[1100];
    CFStringRef id = CFBundleGetIdentifier(CFBundleGetMainBundle());
    if (id) CFStringGetCString(id, identifier, sizeof identifier, kCFStringEncodingUTF8);
    int tcp = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in to = {.sin_family = AF_INET, .sin_port = htons(9), .sin_addr.s_addr = inet_addr("127.0.0.1")};
    int blocked = connect(tcp, (struct sockaddr *)&to, sizeof to) != 0 && errno == EPERM;
    close(tcp);
    int inherited = 0;
    for (int fd = 3; fd < 256; fd++) inherited += fcntl(fd, F_GETFD) >= 0;
    mode_t mask = umask(0);
    snprintf(partial, sizeof partial, "%s.partial", value("WBLOOD_MOCK_REPORT"));
    FILE *f = fopen(partial, "w");
    fprintf(f, "{\"pid\":%d,\"bundle\":\"%s\",\"argc\":%d,\"last\":\"%s\",\"socket\":\"%s\",\"voice\":\"%s\","
               "\"variant\":\"%s\",\"theme\":\"%s\",\"offline\":%s,\"fds\":%d,\"umask\":%d}",
            getpid(), identifier, argc, argv[argc - 1], value("WBLOOD_SOCKET"), value("WBLOOD_VOICE"), value("WBLOOD_VARIANT"),
            value("WBLOOD_THEME"), blocked ? "true" : "false", inherited, mask);
    fclose(f);
    rename(partial, value("WBLOOD_MOCK_REPORT"));
    if (getenv("WBLOOD_MOCK_EXIT")) return atoi(getenv("WBLOOD_MOCK_EXIT"));
    for (;;) pause();
}
