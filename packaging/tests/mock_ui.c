// Stands in for build/WhatsBloodUI. No window. Reports what it was given to WBLOOD_MOCK_REPORT, then exits with
// WBLOOD_MOCK_EXIT, or waits for a signal when that is unset. An ordinary launch has no such settings,
// so it then reports beside the socket, with what the connector says about itself.
#include "../../desktop/connector_io.c"
#include <CoreFoundation/CoreFoundation.h>
#include <arpa/inet.h>
#include <stdio.h>
#include <sys/stat.h>

static const char *value(const char *name) { const char *v = getenv(name); return v ? v : ""; }

static const char *connector(void) {
    static uint8_t facts[LINK_LINE + 1];
    static const char request[] = "{\"op\":\"facts\"}";
    if (!wblood_ui_link_send((const uint8_t *)request, sizeof request - 1)) return "null";
    for (int i = 0; i < 5000; i++) {
        uint64_t n = wblood_ui_link_next(facts, LINK_LINE);
        if (n == UINT64_MAX) return "\"ended\"";
        if (n) { facts[n] = 0; return (const char *)facts; }
        usleep(1000);
    }
    return "\"silent\"";
}

int main(int argc, char **argv) {
    char identifier[256] = "", report[1024], partial[1100];
    CFStringRef id = CFBundleGetIdentifier(CFBundleGetMainBundle());
    if (id) CFStringGetCString(id, identifier, sizeof identifier, kCFStringEncodingUTF8);
    int tcp = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in to = {.sin_family = AF_INET, .sin_port = htons(9), .sin_addr.s_addr = inet_addr("127.0.0.1")};
    int blocked = connect(tcp, (struct sockaddr *)&to, sizeof to) != 0 && errno == EPERM;
    close(tcp);
    int inherited = 0;
    for (int fd = 3; fd < 256; fd++) inherited += fcntl(fd, F_GETFD) >= 0;
    mode_t mask = umask(0);
    if (getenv("WBLOOD_MOCK_REPORT")) snprintf(report, sizeof report, "%s", value("WBLOOD_MOCK_REPORT"));
    else snprintf(report, sizeof report, "%s.report", value("WBLOOD_SOCKET"));
    snprintf(partial, sizeof partial, "%s.partial", report);
    FILE *f = fopen(partial, "w");
    fprintf(f, "{\"pid\":%d,\"bundle\":\"%s\",\"argc\":%d,\"last\":\"%s\",\"socket\":\"%s\",\"voice\":\"%s\","
               "\"variant\":\"%s\",\"theme\":\"%s\",\"offline\":%s,\"fds\":%d,\"umask\":%d,\"connector\":%s}",
            getpid(), identifier, argc, argv[argc - 1], value("WBLOOD_SOCKET"), value("WBLOOD_VOICE"), value("WBLOOD_VARIANT"),
            value("WBLOOD_THEME"), blocked ? "true" : "false", inherited, mask, connector());
    fclose(f);
    rename(partial, report);
    if (getenv("WBLOOD_MOCK_EXIT")) return atoi(getenv("WBLOOD_MOCK_EXIT"));
    for (;;) pause();
}
