// What linking a WhatsApp account needs from the Mac: the folder panel for a session that already
// exists, and the modules of a link code. Neither keeps, logs or saves what passes through it.
#if !__has_feature(objc_arc)
#error "link.m requires -fobjc-arc"
#endif
#import <Cocoa/Cocoa.h>
#import <CoreImage/CoreImage.h>
#include <stdint.h>
#include <string.h>

static NSString *words(const uint8_t *bytes, size_t len) {
    return [[NSString alloc] initWithBytes:bytes length:len encoding:NSUTF8StringEncoding] ?: @"";
}

// Asks for one folder and copies its exact path. 0 when the person chose none. Browsing changes
// nothing: the panel cannot create a folder, and a chosen link is not followed to another one.
uint64_t wblood_ui_link_folder(const uint8_t *note, size_t note_len, const uint8_t *button, size_t button_len,
                               uint8_t *out, size_t cap) {
    if (NSApp.activationPolicy == NSApplicationActivationPolicyProhibited) return 0;
    @autoreleasepool {
        NSOpenPanel *panel = [NSOpenPanel openPanel];
        panel.canChooseDirectories = YES;
        panel.canChooseFiles = NO;
        panel.allowsMultipleSelection = NO;
        panel.canCreateDirectories = NO;
        panel.resolvesAliases = NO;
        // wacli keeps its sessions in a folder whose name starts with a dot.
        panel.showsHiddenFiles = YES;
        panel.treatsFilePackagesAsDirectories = YES;
        panel.message = words(note, note_len);
        panel.prompt = words(button, button_len);
        if ([panel runModal] != NSModalResponseOK || panel.URLs.count != 1 || !panel.URL.isFileURL) return 0;
        const char *path = panel.URL.fileSystemRepresentation;
        size_t n = path ? strlen(path) : 0;
        if (!n || n > cap) return 0;
        memcpy(out, path, n);
        return n;
    }
}

// Writes one byte per module, 1 for a dark one, with the generator's margin, and returns how many
// there are on a side. 0 when there is no code for this text or no room for it.
uint64_t wblood_ui_link_qr(const uint8_t *text, size_t len, uint8_t *grid, size_t cap) {
    if (!len) return 0;
    @autoreleasepool {
        CIFilter *maker = [CIFilter filterWithName:@"CIQRCodeGenerator"];
        [maker setValue:[NSData dataWithBytes:text length:len] forKey:@"inputMessage"];
        [maker setValue:@"M" forKey:@"inputCorrectionLevel"];
        CIImage *code = maker.outputImage;
        CGRect size = code.extent;
        size_t n = (size_t)size.size.width;
        if (!code || CGRectIsInfinite(size) || n < 21 || n != (size_t)size.size.height || n * n > cap) return 0;
        CIContext *ctx = [CIContext contextWithOptions:@{ kCIContextWorkingColorSpace : NSNull.null,
                                                          kCIContextUseSoftwareRenderer : @YES,
                                                          kCIContextCacheIntermediates : @NO }];
        NSMutableData *pixels = [NSMutableData dataWithLength:n * n * 4];
        if (!ctx || !pixels) return 0;
        uint8_t *px = pixels.mutableBytes;
        [ctx render:code toBitmap:px rowBytes:(ptrdiff_t)(n * 4) bounds:size format:kCIFormatRGBA8 colorSpace:nil];
        for (size_t i = 0; i < n * n; i++) grid[i] = px[i * 4 + 3] > 127 && px[i * 4] < 128;
        memset(px, 0, pixels.length);
        return n;
    }
}
