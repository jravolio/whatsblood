// Average a snapshot over a grid, one line of RGB per cell. The bytes come straight from Metal, without a display colour profile.
#import <AppKit/AppKit.h>

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 4) return 2;
        NSBitmapImageRep *im = [[NSBitmapImageRep alloc] initWithData:[NSData dataWithContentsOfFile:@(argv[1])]];
        NSInteger cols = atoi(argv[2]), rows = atoi(argv[3]);
        if (!im || cols < 1 || rows < 1 || cols > im.pixelsWide || rows > im.pixelsHigh) return 3;
        if (im.bitsPerSample != 8 || im.samplesPerPixel != 4 || im.planar || (im.bitmapFormat & NSBitmapFormatAlphaFirst)) return 4;
        const unsigned char *px = im.bitmapData;
        for (NSInteger r = 0; r < rows; r++) for (NSInteger c = 0; c < cols; c++) {
            NSInteger x0 = c * im.pixelsWide / cols, x1 = (c + 1) * im.pixelsWide / cols;
            NSInteger y0 = r * im.pixelsHigh / rows, y1 = (r + 1) * im.pixelsHigh / rows;
            unsigned long sum[3] = {0};
            for (NSInteger y = y0; y < y1; y++) for (NSInteger x = x0; x < x1; x++)
                for (int i = 0; i < 3; i++) sum[i] += px[y * im.bytesPerRow + x * 4 + i];
            double n = (double)((x1 - x0) * (y1 - y0));
            printf("%.3f %.3f %.3f\n", sum[0] / n, sum[1] / n, sum[2] / n);
        }
    }
    return 0;
}
