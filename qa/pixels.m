// Compare the bytes emitted by Metal without AppKit applying a display colour profile.
#import <AppKit/AppKit.h>

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc < 4 || argc % 2) return 2;
        NSBitmapImageRep *im = [[NSBitmapImageRep alloc] initWithData:[NSData dataWithContentsOfFile:@(argv[1])]];
        for (int i = 2; i < argc; i += 2) {
            NSInteger x = atoi(argv[i]), y = atoi(argv[i+1]);
            if (x < 0 || y < 0 || x >= im.pixelsWide || y >= im.pixelsHigh) return 3;
            if (im.bitsPerSample != 8 || im.samplesPerPixel != 4) return 4;
            NSUInteger c[4] = {0};
            [im getPixel:c atX:x y:y];
            printf("%lu %lu %lu\n", c[0], c[1], c[2]);
        }
    }
    return 0;
}
