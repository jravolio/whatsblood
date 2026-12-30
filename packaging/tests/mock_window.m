// Stands in for build/WhatsBloodUI when a test needs several windows. Draws nothing. USR1 opens another
// window the way wblood_ui_new_window() in desktop/native.m does. Windows are numbered by
// WBLOOD_OPEN_CHAT: 0 opens 1 and 2, and 1 opens 11. Each reports to WBLOOD_MOCK_REPORT.
#import <Foundation/Foundation.h>
#include <errno.h>
#include <arpa/inet.h>
#include <fcntl.h>
#include <signal.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

static volatile sig_atomic_t wanted;
static void on_wake(int number) { (void)number; wanted = 1; }

static BOOL open_window(int chat) {
    NSURL *program = [NSURL fileURLWithPath:NSProcessInfo.processInfo.arguments.firstObject];
    NSTask *child = [NSTask new];
    child.executableURL = program;
    NSMutableDictionary *environment = [NSProcessInfo.processInfo.environment mutableCopy];
    environment[@"WBLOOD_OPEN_CHAT"] = @(chat).stringValue;
    child.environment = environment;
    return [child launchAndReturnError:nil];
}

int main(void) {
    @autoreleasepool {
        // Not sigwait(), which holds TERM back on macOS.
        sigset_t wake, none;
        sigemptyset(&none);
        sigemptyset(&wake);
        sigaddset(&wake, SIGUSR1);
        sigprocmask(SIG_BLOCK, &wake, NULL);
        signal(SIGUSR1, on_wake);
        NSDictionary *env = NSProcessInfo.processInfo.environment;
        int chat = [env[@"WBLOOD_OPEN_CHAT"] intValue], opened = 0, extra = 0;
        // Opens a window and is gone at once, the tightest handover there is.
        if (!chat && env[@"WBLOOD_MOCK_HANDOVER"]) _exit(open_window(1) ? 0 : 1);

        struct stat input;
        fstat(STDIN_FILENO, &input);
        for (int fd = 3; fd < 256; fd++) extra += fcntl(fd, F_GETFD) >= 0;
        int tcp = socket(AF_INET, SOCK_STREAM, 0);
        struct sockaddr_in to = {.sin_family = AF_INET, .sin_port = htons(9), .sin_addr.s_addr = inet_addr("127.0.0.1")};
        BOOL offline = connect(tcp, (struct sockaddr *)&to, sizeof to) != 0 && errno == EPERM;
        close(tcp);
        NSDictionary *report = @{@"pid": @(getpid()), @"pipe": @(S_ISFIFO(input.st_mode)), @"offline": @(offline),
                                 @"fds": @(extra), @"socket": env[@"WBLOOD_SOCKET"] ?: @"", @"voice": env[@"WBLOOD_VOICE"] ?: @"",
                                 @"bundle": NSBundle.mainBundle.bundleIdentifier ?: @""};
        NSString *path = env[@"WBLOOD_MOCK_REPORT"];
        if (chat) path = [path stringByAppendingFormat:@".%d", chat];
        [[NSJSONSerialization dataWithJSONObject:report options:0 error:nil] writeToFile:path atomically:YES];
        for (;;) {
            while (!wanted) sigsuspend(&none);
            wanted = 0;
            open_window(chat * 10 + ++opened);
        }
    }
}
