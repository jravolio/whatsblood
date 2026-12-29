// Observe only executables in this build. No pixels, window titles, pasteboard
// contents or details of other applications are saved or printed.
#import <AppKit/AppKit.h>
#import <CoreGraphics/CoreGraphics.h>
#import <libproc.h>
#include <poll.h>

static NSString *products;
static NSUInteger samples, windows, activations, frontmost;

static BOOL ours(pid_t pid) {
    char path[PROC_PIDPATHINFO_MAXSIZE];
    if (pid <= 0 || proc_pidpath(pid, path, sizeof path) <= 0) return NO;
    return [[NSString stringWithUTF8String:path] hasPrefix:products];
}

static void sample(void) {
    NSRunningApplication *active = NSWorkspace.sharedWorkspace.frontmostApplication;
    if (ours(active.processIdentifier)) frontmost++;
    CFArrayRef list = CGWindowListCopyWindowInfo(
        kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements, kCGNullWindowID);
    if (!list) return;
    for (NSDictionary *row in CFBridgingRelease(list)) {
        pid_t owner = [row[(__bridge NSString *)kCGWindowOwnerPID] intValue];
        if (ours(owner)) windows++;
    }
    samples++;
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 2 || argv[1][0] != '/') return 64;
        products = [[NSString stringWithUTF8String:argv[1]] stringByAppendingString:@"/"];
        NSNotificationCenter *center = NSWorkspace.sharedWorkspace.notificationCenter;
        id token = [center addObserverForName:NSWorkspaceDidActivateApplicationNotification
            object:nil queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *event) {
                NSRunningApplication *app = event.userInfo[NSWorkspaceApplicationKey];
                if (ours(app.processIdentifier)) activations++;
            }];
        struct pollfd control = { .fd = STDIN_FILENO, .events = POLLIN };
        sample();
        puts("ready");
        fflush(stdout);
        while (poll(&control, 1, 0) == 0) @autoreleasepool {
            [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.05]];
            sample();
        }
        [center removeObserver:token];
        printf("{\"window_samples\":%lu,\"windows_visible\":%lu,\"activation_events\":%lu,\"foreground_samples\":%lu}\n",
               (unsigned long)samples, (unsigned long)windows, (unsigned long)activations, (unsigned long)frontmost);
        return (samples < 2 || windows || activations || frontmost) ? 1 : 0;
    }
}
