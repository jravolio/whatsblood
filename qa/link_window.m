#import <Cocoa/Cocoa.h>
#import <CoreImage/CoreImage.h>
#import <objc/runtime.h>
#include <stdint.h>
#include <string.h>

uint64_t wblood_ui_test_scan(const uint8_t *px, size_t len, uint64_t w, uint64_t h, uint8_t *out, size_t cap) {
    @autoreleasepool {
        if (!w || !h || len < w * h * 4) return 0;
        CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        CIImage *frame = [CIImage imageWithBitmapData:[NSData dataWithBytes:px length:w * h * 4] bytesPerRow:w * 4
                                                 size:CGSizeMake(w, h) format:kCIFormatBGRA8 colorSpace:space];
        CGColorSpaceRelease(space);
        CIContext *context = [CIContext contextWithOptions:@{ kCIContextUseSoftwareRenderer : @YES, kCIContextCacheIntermediates : @NO }];
        CIDetector *reader = [CIDetector detectorOfType:CIDetectorTypeQRCode context:context
                                                options:@{ CIDetectorAccuracy : CIDetectorAccuracyHigh }];
        NSArray<CIFeature *> *found = [reader featuresInImage:frame];
        if (found.count != 1) return 0;
        const char *text = ((CIQRCodeFeature *)found[0]).messageString.UTF8String;
        size_t n = text ? strlen(text) : 0;
        if (n > cap) return 0;
        memcpy(out, text, n);
        return n;
    }
}

// How many times Return got to the reply of a linked chat, whatever it did there.
static uint64_t returns;
static void (*insert_newline)(id, SEL, id);
static void count_newline(WBTextView *tv, SEL command, id sender) {
    if (tv.chat == LIVE_EDITOR) returns++;
    insert_newline(tv, command, sender);
}

uint64_t wblood_ui_test_returns(void) { return returns; }

// link_window.py names these.
enum { PRESSED, REPEATED, LET_GO };

// One Return from NSApp's private event queue to the hidden window, never a system event. The composer
// asks NSApp.currentEvent whether the key repeats, and only a key taken from the queue is that.
uint64_t wblood_ui_test_return(uint64_t phase) {
    @autoreleasepool {
        static dispatch_once_t once;
        dispatch_once(&once, ^{
            Method method = class_getInstanceMethod(WBTextView.class, @selector(insertNewline:));
            insert_newline = (void (*)(id, SEL, id))method_setImplementation(method, (IMP)count_newline);
        });
        BOOL up = phase == LET_GO, again = phase == REPEATED;
        NSEvent *key = [NSEvent keyEventWithType:up ? NSEventTypeKeyUp : NSEventTypeKeyDown location:NSZeroPoint modifierFlags:0
            timestamp:NSProcessInfo.processInfo.systemUptime windowNumber:g_window.windowNumber context:nil
            characters:@"\r" charactersIgnoringModifiers:@"\r" isARepeat:again keyCode:36];
        [NSApp postEvent:key atStart:YES];
        NSEvent *own = [NSApp nextEventMatchingMask:up ? NSEventMaskKeyUp : NSEventMaskKeyDown
            untilDate:[NSDate dateWithTimeIntervalSinceNow:0.3] inMode:NSDefaultRunLoopMode dequeue:YES];
        if (!own || own.keyCode != 36 || own.isARepeat != again) return 0;
        [g_window sendEvent:own];
        end_event();
        return 1;
    }
}

void wblood_ui_test_caret(uint64_t *out, size_t cap) {
    WBTextView *tv = existing_view(LIVE_EDITOR);
    if (!tv || cap < 3) return;
    out[0] = tv.selectedRange.location;
    out[1] = tv.selectedRange.length;
    out[2] = tv.hasMarkedText;
}

void wblood_ui_test_move_caret(uint64_t at, uint64_t length) {
    @autoreleasepool {
        existing_view(LIVE_EDITOR).selectedRange = NSMakeRange(at, length);
        end_event();
    }
}

void wblood_ui_test_command(const uint8_t *name, size_t len) {
    @autoreleasepool {
        [existing_view(LIVE_EDITOR) doCommandBySelector:NSSelectorFromString(text_of(name, len))];
        end_event();
    }
}

size_t wblood_ui_test_sample_yank(uint8_t *out, size_t cap) {
    @autoreleasepool {
        [view_for(1) doCommandBySelector:@selector(yank:)];
        size_t n = wblood_ui_composer_text(1, out, cap);
        wblood_ui_composer_drop(1);
        return n;
    }
}

// The host's queue, where a click waits for the window to poll. Only the hidden window gets anything.
uint64_t wblood_ui_test_post(uint64_t host, uint64_t kind, int64_t a, int64_t b) {
    return NSApp.activationPolicy == NSApplicationActivationPolicyProhibited && g_offscreen && blood_ui_post_event(host, kind, 0, a, b);
}

// What ⌘Q, Dock Quit, ⌘W and the close button all become: a request in the window's own queue, stamped by
// the host.
uint64_t wblood_ui_test_quit(uint64_t host) { return wblood_ui_test_post(host, 10, 0, 0); }

uint64_t wblood_ui_test_unseen(void) {
    if (NSApp.active || NSApp.activationPolicy != NSApplicationActivationPolicyProhibited) return 0;
    for (NSWindow *window in NSApp.windows) if (window.visible) return 0;
    return 1;
}
