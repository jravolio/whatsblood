// Soft focus. Finder supplies the app, Applications alias and both labels.
#import <AppKit/AppKit.h>
#import <CoreImage/CoreImage.h>

enum { Width = 600, Height = 360 };

static NSColor *color(unsigned rgb, CGFloat alpha) {
    return [NSColor colorWithSRGBRed:(rgb >> 16) / 255.0 green:((rgb >> 8) & 255) / 255.0
                                blue:(rgb & 255) / 255.0 alpha:alpha];
}

static void backdrop(CGContextRef c, int scale) {
    // Draw the ribbon first so only its edges are blurred.
    CGContextSaveGState(c);
    CGContextMoveToPoint(c, -96, 105);
    CGContextAddQuadCurveToPoint(c, 133, -10, 261, 131);
    CGContextAddQuadCurveToPoint(c, 389, 272, 680, 86);
    CGContextAddLineToPoint(c, 704, 216);
    CGContextAddCurveToPoint(c, 491, 244, 492, 323, 232, 233);
    CGContextAddQuadCurveToPoint(c, 97, 146, -96, 258);
    CGContextClip(c);
    NSGradient *ribbon = [[NSGradient alloc] initWithColorsAndLocations:
        color(0x6DF55A, 1), 0.0, color(0x05DFA2, 1), .43,
        color(0x05B8FB, 1), .65, color(0x757AFF, 1), 1.0, nil];
    CGContextTranslateCTM(c, -96, 53);
    CGContextScaleCTM(c, 800, 224);
    [ribbon drawFromPoint:NSMakePoint(.05, .6) toPoint:NSMakePoint(.97, .38)
                  options:NSGradientDrawsBeforeStartingLocation | NSGradientDrawsAfterEndingLocation];
    CGContextRestoreGState(c);

    // Reading NSBitmapImageRep.CGImage here would cache the unfinished artwork for PNG export.
    CGImageRef snapshot = CGBitmapContextCreateImage(c);
    CIImage *image = [CIImage imageWithCGImage:snapshot];
    CGImageRelease(snapshot);
    CIImage *blur = [[image imageByClampingToExtent] imageByApplyingGaussianBlurWithSigma:34 * scale];
    CIContext *context = [CIContext contextWithOptions:@{kCIContextUseSoftwareRenderer: @YES}];
    CGImageRef glow = [context createCGImage:blur fromRect:image.extent];
    if (!glow) exit(1);

    NSGradient *wash = [[NSGradient alloc] initWithColorsAndLocations:
        color(0xF1FFE3, 1), 0.0, color(0xCDFFF2, 1), .45, color(0xEEF3FF, 1), 1.0, nil];
    CGContextSaveGState(c);
    CGContextScaleCTM(c, Width, Height);
    [wash drawFromPoint:NSZeroPoint toPoint:NSMakePoint(.86, .91) options:NSGradientDrawsAfterEndingLocation];
    CGContextTranslateCTM(c, 0, 1);
    CGContextScaleCTM(c, 1, -1);
    CGContextDrawImage(c, CGRectMake(0, 0, 1, 1), glow);
    CGImageRelease(glow);
    CGContextRestoreGState(c);
}

static void pane(CGContextRef c, CGFloat x) {
    CGContextSaveGState(c);
    CGRect rect = CGRectMake(x, 12, 284, 336);
    CGPathRef panel = CGPathCreateWithRoundedRect(rect, 18, 18, NULL);
    [color(0xFFFFFF, .17) setFill];
    CGContextAddPath(c, panel);
    CGContextFillPath(c);
    CGContextAddPath(c, panel);
    CGPathRelease(panel);
    CGContextSetLineWidth(c, 1.1);
    CGContextReplacePathWithStrokedPath(c);
    CGContextClip(c);
    NSGradient *rim = [[NSGradient alloc] initWithColorsAndLocations:
        color(0xFFFFFF, .8), 0.0, color(0xFFFFFF, .2), .5, color(0x7781FF, .15), 1.0, nil];
    [rim drawFromPoint:rect.origin toPoint:NSMakePoint(x + 12, CGRectGetMaxY(rect))
               options:NSGradientDrawsBeforeStartingLocation | NSGradientDrawsAfterEndingLocation];
    CGContextRestoreGState(c);
}

// A small, repeatable amount of grain keeps the broad gradients from banding.
static void grain(NSBitmapImageRep *bitmap) {
    uint32_t seed = 42;
    for (NSInteger y = 0; y < bitmap.pixelsHigh; y++) {
        unsigned char *pixel = bitmap.bitmapData + y * bitmap.bytesPerRow;
        for (NSInteger x = 0; x < bitmap.pixelsWide; x++, pixel += 4) {
            seed = seed * 1664525u + 1013904223u;
            int shade = seed >> 29;
            for (int i = 0; i < 3; i++) pixel[i] = MAX(0, pixel[i] - shade);
        }
    }
}

static void cursors(CGContextRef c, int scale) {
    static const struct { CGFloat x, y, angle, size, opacity; } trail[] = {
        {228, 187, 64, .61, .28}, {261, 166, 72, .75, .49},
        {299, 151, 85, .91, .74}, {344, 151, 111, 1.2, 1}
    };
    static const CGPoint pointer[] = {{0,-18}, {11,7}, {3,4}, {3,13}, {-3,13}, {-3,4}, {-11,7}};
    CGContextSaveGState(c);
    [NSColor.whiteColor set];
    CGContextSetLineJoin(c, kCGLineJoinRound);
    CGContextSetLineWidth(c, 2.2);
    for (size_t i = 0; i < sizeof trail / sizeof *trail; i++) {
        CGContextSaveGState(c);
        CGContextTranslateCTM(c, trail[i].x, trail[i].y);
        CGContextRotateCTM(c, trail[i].angle * M_PI / 180);
        CGContextScaleCTM(c, trail[i].size, trail[i].size);
        CGContextSetAlpha(c, trail[i].opacity);
        CGContextSetShadowWithColor(c, CGSizeMake(-scale, -4 * scale), 7 * scale, color(0x0D3F62, .4).CGColor);
        // Fade the white fill and rounded edge together, without a darker seam.
        CGContextBeginTransparencyLayer(c, NULL);
        CGContextAddLines(c, pointer, sizeof pointer / sizeof *pointer);
        CGContextClosePath(c);
        CGContextDrawPath(c, kCGPathFillStroke);
        CGContextEndTransparencyLayer(c);
        CGContextRestoreGState(c);
    }

    CGContextTranslateCTM(c, 375, 153);
    CGContextRotateCTM(c, 25 * M_PI / 180);
    CGContextSetLineWidth(c, 2.7);
    CGContextSetLineCap(c, kCGLineCapRound);
    CGContextStrokeLineSegments(c, (CGPoint[]){{-5,-7}, {-8,-16}, {0,-9}, {3,-20}, {6,-5}, {14,-12}}, 6);
    CGContextRestoreGState(c);
}

static void instruction(void) {
    NSFont *font = [NSFont systemFontOfSize:16.5 weight:NSFontWeightSemibold];
    NSAttributedString *line = [[NSAttributedString alloc] initWithString:@"Drag WhatsBlood to Applications"
        attributes:@{NSFontAttributeName: font, NSKernAttributeName: @(-.3),
                     NSForegroundColorAttributeName: color(0x18344C, 1)}];
    [line drawAtPoint:NSMakePoint(round((Width - line.size.width) / 2), round(311 - font.ascender))];
}

static BOOL render(NSString *path, int scale) {
    NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL
        pixelsWide:Width * scale pixelsHigh:Height * scale bitsPerSample:8 samplesPerPixel:4
        hasAlpha:YES isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:0];
    [NSGraphicsContext saveGraphicsState];
    NSGraphicsContext.currentContext = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
    CGContextRef c = NSGraphicsContext.currentContext.CGContext;
    CGContextTranslateCTM(c, 0, Height * scale);
    CGContextScaleCTM(c, scale, -scale);
    NSGraphicsContext.currentContext = [NSGraphicsContext graphicsContextWithCGContext:c flipped:YES];
    backdrop(c, scale);
    pane(c, 12);
    pane(c, 304);
    grain(bitmap);
    cursors(c, scale);
    instruction();
    [NSGraphicsContext restoreGraphicsState];
    NSData *png = [bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}];

    // Check the encoded file, including the wash and the solid white leading cursor.
    NSBitmapImageRep *decoded = [NSBitmapImageRep imageRepWithData:png];
    NSColor *tip = [[decoded colorAtX:344 * scale y:151 * scale] colorUsingColorSpace:NSColorSpace.sRGBColorSpace];
    if (decoded.pixelsWide != Width * scale || decoded.pixelsHigh != Height * scale ||
        [decoded colorAtX:0 y:0].alphaComponent < 1 || tip.alphaComponent < 1 ||
        tip.redComponent < .99 || tip.greenComponent < .99 || tip.blueComponent < .99) {
        fprintf(stderr, "Incomplete %dx DMG background or missing white cursor\n", scale);
        return NO;
    }
    return [png writeToFile:path atomically:YES];
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 3) return 2;
        return render(@(argv[1]), 1) && render(@(argv[2]), 2) ? 0 : 1;
    }
}
