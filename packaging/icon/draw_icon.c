// Draw the same Jade artwork for Icon Composer, older Macs and the README.
#include <CoreGraphics/CoreGraphics.h>
#include <ImageIO/ImageIO.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef unsigned RGB;
static CGContextRef ctx;
static CGColorSpaceRef space;
static double scale;

static CGColorRef color(RGB rgb, double alpha) {
    return CGColorCreateSRGB((rgb >> 16) / 255., ((rgb >> 8) & 255) / 255., (rgb & 255) / 255., alpha);
}

static CGGradientRef gradient(RGB a, RGB b, RGB c, double start, double mid, double end) {
    CGColorRef colors[] = {color(a, start), color(b, mid), color(c, end)};
    CFArrayRef stops = CFArrayCreate(NULL, (const void **)colors, 3, &kCFTypeArrayCallBacks);
    CGGradientRef result = CGGradientCreateWithColors(space, stops, NULL);
    CFRelease(stops);
    for (int i = 0; i < 3; i++) CGColorRelease(colors[i]);
    return result;
}

static void wash(CGPathRef path, CGPoint from, CGPoint to, RGB a, RGB b, RGB c) {
    CGGradientRef fill = gradient(a, b, c, 1, 1, 1);
    CGContextSaveGState(ctx);
    CGContextAddPath(ctx, path);
    CGContextEOClip(ctx);
    CGContextDrawLinearGradient(ctx, fill, from, to, kCGGradientDrawsBeforeStartLocation | kCGGradientDrawsAfterEndLocation);
    CGContextRestoreGState(ctx);
    CGGradientRelease(fill);
}

static void glow(CGPathRef path, double x, double y, double radius, RGB rgb, double strength) {
    CGGradientRef fill = gradient(rgb, rgb, rgb, strength, strength / 2, 0);
    CGContextSaveGState(ctx);
    CGContextAddPath(ctx, path);
    CGContextEOClip(ctx);
    CGContextDrawRadialGradient(ctx, fill, CGPointMake(x, y), 0, CGPointMake(x, y), radius, 0);
    CGContextRestoreGState(ctx);
    CGGradientRelease(fill);
}

static void cast_shadow(CGPathRef path, double y, double blur, RGB rgb, double alpha, bool inner) {
    CGContextSaveGState(ctx);
    if (inner) {
        // Clip the shadow of the inverse silhouette to the inside edge.
        CGContextAddPath(ctx, path);
        CGContextEOClip(ctx);
        CGContextAddRect(ctx, CGRectMake(-100, -100, 1224, 1224));
    }
    CGColorRef shade = color(rgb, alpha);
    // Quartz shadows use pixels with a positive Y axis pointing up, independent of the CTM.
    CGContextSetShadowWithColor(ctx, CGSizeMake(0, -y * scale), blur * scale * 2, shade);
    CGColorRelease(shade);
    CGContextAddPath(ctx, path);
    CGContextSetRGBFillColor(ctx, 0, 0, 0, 1);
    CGContextEOFillPath(ctx);
    CGContextRestoreGState(ctx);
}

static void rim(CGPathRef path, double width, double alpha) {
    CGRect box = CGPathGetPathBoundingBox(path);
    CGGradientRef fill = gradient(0xFFFFFF, 0xFFFFFF, 0xFFFFFF, alpha, alpha * .18, alpha * .28);
    CGContextSaveGState(ctx);
    CGContextAddPath(ctx, path);
    CGContextSetLineJoin(ctx, kCGLineJoinRound);
    CGContextSetLineWidth(ctx, width);
    CGContextReplacePathWithStrokedPath(ctx);
    CGContextClip(ctx);
    CGContextDrawLinearGradient(ctx, fill, CGPointMake(512, CGRectGetMinY(box)), CGPointMake(512, CGRectGetMaxY(box)), 0);
    CGContextRestoreGState(ctx);
    CGGradientRelease(fill);
}

static void tile(bool dark) {
    CGMutablePathRef p = CGPathCreateMutable();
    // A continuous corner turned through four sides of the 824-pixel macOS tile.
    for (int i = 0; i < 4; i++) {
        const int x[] = {1, 0, -1, 0}, y[] = {0, 1, 0, -1};
        CGAffineTransform t = CGAffineTransformMake(x[i], y[i], -y[i], x[i], 512, 512);
        if (!i) CGPathMoveToPoint(p, &t, -88, -412);
        CGPathAddLineToPoint(p, &t, 88, -412);
        CGPathAddCurveToPoint(p, &t, 185, -412, 249, -412, 312, -370);
        CGPathAddCurveToPoint(p, &t, 361, -337, 393, -292, 405, -225);
        CGPathAddCurveToPoint(p, &t, 412, -186, 412, -147, 412, -88);
    }
    CGPathCloseSubpath(p);
    cast_shadow(p, 17, 19, 0x050E14, .23, false);
    cast_shadow(p, 4, 4, 0x060911, .12, false);
    CGPoint from = CGPointMake(456, 100), to = CGPointMake(554, 923);
    if (dark) wash(p, from, to, 0x222222, 0x181818, 0x0D0D0D);
    else wash(p, from, to, 0x34E773, 0x00B85C, 0x00815A);
    glow(p, 273, 144, 614, dark ? 0x262627 : 0xB2FD7D, .36);
    glow(p, 852, 830, 432, dark ? 0x131314 : 0x00D880, .28);
    cast_shadow(p, 17, 19, 0xFFFFFF, .22, true);
    cast_shadow(p, -7, 8, 0x001F20, .30, true);
    cast_shadow(p, 5, 4, 0xFFFFFF, .36, true);
    rim(p, 3.4, .62);
    CGPathRelease(p);
}

static void bubble(CGMutablePathRef p, double s) {
    CGAffineTransform t = CGAffineTransformMake(s, 0, 0, s, 512 * (1 - s), 511 * (1 - s));
    CGPathMoveToPoint(p, &t, 512, 218);
    CGPathAddCurveToPoint(p, &t, 679, 218, 810, 341, 810, 504);
    CGPathAddCurveToPoint(p, &t, 810, 664, 681, 793, 512, 793);
    CGPathAddCurveToPoint(p, &t, 466, 793, 427, 785, 388, 769);
    CGPathAddCurveToPoint(p, &t, 370, 762, 359, 763, 338, 772);
    CGPathAddCurveToPoint(p, &t, 307, 785, 269, 800, 239, 804);
    CGPathAddCurveToPoint(p, &t, 223, 806, 216, 795, 223, 782);
    CGPathAddCurveToPoint(p, &t, 242, 744, 269, 701, 265, 678);
    CGPathAddCurveToPoint(p, &t, 264, 671, 260, 665, 255, 657);
    CGPathAddCurveToPoint(p, &t, 228, 613, 214, 562, 214, 504);
    CGPathAddCurveToPoint(p, &t, 214, 341, 345, 218, 512, 218);
    CGPathCloseSubpath(p);
}

static void drop(CGMutablePathRef p, double s, double y) {
    CGAffineTransform t = CGAffineTransformMake(s, 0, 0, s, 512 * (1 - s), y - 512 * s);
    CGPathMoveToPoint(p, &t, 512, 335);
    CGPathAddCurveToPoint(p, &t, 488, 381, 394, 480, 394, 546);
    CGPathAddCurveToPoint(p, &t, 394, 612, 446, 665, 512, 665);
    CGPathAddCurveToPoint(p, &t, 578, 665, 630, 612, 630, 546);
    CGPathAddCurveToPoint(p, &t, 630, 480, 536, 381, 512, 335);
    CGPathCloseSubpath(p);
}

static void jade(bool dark, int size) {
    CGMutablePathRef p = CGPathCreateMutable();
    bubble(p, 1);
    if (dark) {
        // Keep a full pixel of green around the bubble at Finder's smallest size.
        bubble(p, size <= 24 ? .744 : .818);
        drop(p, size <= 24 ? 1.02 : .94, 503);
        cast_shadow(p, 6, 8, 0, .37, false);
        wash(p, CGPointMake(512, 216), CGPointMake(512, 803), 0x08EE63, 0x02D55D, 0x03B856);
        glow(p, 409, 246, 501, 0x96FFAE, .13);
        if (size > 32) {
            cast_shadow(p, -5, 5, 0x005D2E, .27, true);
            cast_shadow(p, 4, 5, 0x78FFA1, .47, true);
            rim(p, 2.4, .47);
        }
    } else {
        drop(p, size <= 32 ? 1.12 : 1.02, 505);
        cast_shadow(p, 19, 19, 0x003B25, .30, false);
        cast_shadow(p, 6, 5, 0x003B25, .22, false);
        wash(p, CGPointMake(460, 218), CGPointMake(564, 794), 0xFFFFFF, 0xFCFEFE, 0xE0F6EB);
        if (size > 32) {
            cast_shadow(p, -13, 13, 0x003B25, .12, true);
            cast_shadow(p, 5, 6, 0xFFFFFF, .92, true);
            rim(p, 3, .76);
        }
    }
    CGPathRelease(p);
}

int main(int argc, char **argv) {
    int size = argc == 5 ? atoi(argv[3]) : 0;
    if (size < 16 || size > 1024 || (strcmp(argv[1], "light") && strcmp(argv[1], "dark")) ||
        (strcmp(argv[2], "icon") && strcmp(argv[2], "layer"))) {
        fprintf(stderr, "usage: draw_icon light|dark icon|layer SIZE OUT.png\n");
        return 64;
    }
    bool dark = !strcmp(argv[1], "dark"), layer = !strcmp(argv[2], "layer");
    int edge = size < 256 ? size * 4 : size;
    space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    ctx = CGBitmapContextCreate(NULL, edge, edge, 8, 0, space, kCGImageAlphaPremultipliedLast);
    if (!ctx) return 1;
    scale = edge / (layer ? 824. : 1024.);
    CGContextTranslateCTM(ctx, edge / 2., edge / 2.);
    CGContextScaleCTM(ctx, scale, -scale);
    CGContextTranslateCTM(ctx, -512, -512);
    if (!layer) tile(dark);
    jade(dark, size);
    CGImageRef image = CGBitmapContextCreateImage(ctx);
    CGContextRelease(ctx);
    if (size < edge) {
        ctx = CGBitmapContextCreate(NULL, size, size, 8, 0, space, kCGImageAlphaPremultipliedLast);
        if (!ctx) return 1;
        CGContextSetInterpolationQuality(ctx, kCGInterpolationHigh);
        CGContextDrawImage(ctx, CGRectMake(0, 0, size, size), image);
        CGImageRelease(image);
        image = CGBitmapContextCreateImage(ctx);
        CGContextRelease(ctx);
    }
    CGColorSpaceRelease(space);
    CFURLRef url = CFURLCreateFromFileSystemRepresentation(NULL, (const UInt8 *)argv[4], strlen(argv[4]), false);
    CGImageDestinationRef out = CGImageDestinationCreateWithURL(url, CFSTR("public.png"), 1, NULL);
    CFRelease(url);
    if (!out) return 1;
    CGImageDestinationAddImage(out, image, NULL);
    bool written = CGImageDestinationFinalize(out);
    CFRelease(out);
    CGImageRelease(image);
    return written ? 0 : 1;
}
