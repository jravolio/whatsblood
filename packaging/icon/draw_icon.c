// Draws the Fio icon. "Fio" is Portuguese for thread, so every concept is made of one.
// Usage: draw_icon CONCEPT SIZE OUT.png      CONCEPT is 1 to 4.
#include <CoreGraphics/CoreGraphics.h>
#include <ImageIO/ImageIO.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { double x, y; } P;
typedef struct { double r, g, b; } C;
enum { STEPS = 48, MAX_POINTS = 4096 };

static CGContextRef ctx;
static CGColorSpaceRef space;
static int size;
static const C coral = {1.00, 0.41, 0.29}, cream = {0.99, 0.94, 0.86}, ink = {0.10, 0.11, 0.19};

static C mix(C a, C b, double t) { return (C){a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t}; }
static CGColorRef color(C c, double alpha) { return CGColorCreate(space, (CGFloat[]){c.r, c.g, c.b, alpha}); }
static void stroke_color(C c, double a) { CGColorRef v = color(c, a); CGContextSetStrokeColorWithColor(ctx, v); CGColorRelease(v); }
static void fill_color(C c, double a) { CGColorRef v = color(c, a); CGContextSetFillColorWithColor(ctx, v); CGColorRelease(v); }
static void cast_shadow(double dy, double blur, double alpha) {
    // Shadow offsets ignore the drawing scale.
    double s = size / 1024.0;
    CGColorRef v = color((C){0.02, 0.02, 0.06}, alpha);
    CGContextSetShadowWithColor(ctx, CGSizeMake(0, -dy * s), blur * s, v);
    CGColorRelease(v);
}

static void gradient(C a, C b, P from, P to) {
    CGFloat parts[] = {a.r, a.g, a.b, 1, b.r, b.g, b.b, 1};
    CGGradientRef g = CGGradientCreateWithColorComponents(space, parts, NULL, 2);
    CGContextDrawLinearGradient(ctx, g, CGPointMake(from.x, from.y), CGPointMake(to.x, to.y),
                                kCGGradientDrawsBeforeStartLocation | kCGGradientDrawsAfterEndLocation);
    CGGradientRelease(g);
}

// Apple's grid: an 824 point tile centred on a 1024 canvas.
static CGPathRef tile(double inset) {
    CGMutablePathRef path = CGPathCreateMutable();
    double r = 412 - inset;
    for (int i = 0; i < 720; i++) {
        double a = i * M_PI / 360, c = cos(a), s = sin(a);
        double x = 512 + r * copysign(pow(fabs(c), 0.4), c), y = 512 + r * copysign(pow(fabs(s), 0.4), s);
        if (i) CGPathAddLineToPoint(path, NULL, x, y);
        else CGPathMoveToPoint(path, NULL, x, y);
    }
    CGPathCloseSubpath(path);
    return path;
}

static void background(C top, C bottom) {
    CGPathRef shape = tile(0);
    CGContextSaveGState(ctx);
    cast_shadow(12, 28, 0.38);
    fill_color(bottom, 1);
    CGContextAddPath(ctx, shape);
    CGContextFillPath(ctx);
    CGContextRestoreGState(ctx);
    CGContextAddPath(ctx, shape);
    CGContextClip(ctx);
    gradient(top, bottom, (P){512, 924}, (P){512, 100});
    CGPathRelease(shape);
    // A hairline of light on the upper rim.
    CGPathRef rim = tile(2);
    CGContextSaveGState(ctx);
    CGContextAddPath(ctx, rim);
    CGContextSetLineWidth(ctx, 4);
    CGContextReplacePathWithStrokedPath(ctx);
    CGContextClip(ctx);
    CGFloat parts[] = {1, 1, 1, 0.34, 1, 1, 1, 0};
    CGGradientRef g = CGGradientCreateWithColorComponents(space, parts, NULL, 2);
    CGContextDrawLinearGradient(ctx, g, CGPointMake(512, 924), CGPointMake(512, 560), 0);
    CGGradientRelease(g);
    CGContextRestoreGState(ctx);
    CGPathRelease(rim);
}

// Centripetal Catmull-Rom, so tight turns do not overshoot.
static int spline(const P *k, int n, bool closed, P *out) {
    int count = 0, spans = closed ? n : n - 1;
    for (int i = 0; i < spans; i++) {
        P p1 = k[i], p2 = k[(i + 1) % n];
        P p0 = closed ? k[(i + n - 1) % n] : i ? k[i - 1] : (P){2 * p1.x - p2.x, 2 * p1.y - p2.y};
        P p3 = closed ? k[(i + 2) % n] : i + 2 < n ? k[i + 2] : (P){2 * p2.x - p1.x, 2 * p2.y - p1.y};
        double d1 = sqrt(hypot(p1.x - p0.x, p1.y - p0.y)), d2 = sqrt(hypot(p2.x - p1.x, p2.y - p1.y)),
               d3 = sqrt(hypot(p3.x - p2.x, p3.y - p2.y));
#define TANGENT(a) \
    double m1##a = p2.a - p1.a + d2 * ((p1.a - p0.a) / d1 - (p2.a - p0.a) / (d1 + d2)); \
    double m2##a = p2.a - p1.a + d2 * ((p3.a - p2.a) / d3 - (p3.a - p1.a) / (d2 + d3));
        TANGENT(x) TANGENT(y)
        for (int j = 0; j < STEPS + (i == spans - 1); j++) {
            double t = (double)j / STEPS, t2 = t * t, t3 = t2 * t;
            double a = 2 * t3 - 3 * t2 + 1, b = t3 - 2 * t2 + t, c = -2 * t3 + 3 * t2, d = t3 - t2;
            out[count++] = (P){a * p1.x + b * m1x + c * p2.x + d * m2x, a * p1.y + b * m1y + c * p2.y + d * m2y};
        }
    }
    return count;
}

static void trace(const P *p, int n, double dx, double dy) {
    CGContextBeginPath(ctx);
    CGContextMoveToPoint(ctx, p[0].x + dx, p[0].y + dy);
    for (int i = 1; i < n; i++) CGContextAddLineToPoint(ctx, p[i].x + dx, p[i].y + dy);
}

// A twisted cord: shadow, body, soft lighting from above, then slanted ply marks.
static void cord(const P *p, int n, double width, C c) {
    CGContextSaveGState(ctx);
    CGContextSetLineCap(ctx, kCGLineCapRound);
    CGContextSetLineJoin(ctx, kCGLineJoinRound);
    CGContextSaveGState(ctx);
    cast_shadow(10, 22, 0.42);
    CGContextSetLineWidth(ctx, width);
    stroke_color(mix(c, ink, 0.30), 1);
    trace(p, n, 0, 0);
    CGContextStrokePath(ctx);
    CGContextRestoreGState(ctx);

    trace(p, n, 0, 0);
    CGContextSetLineWidth(ctx, width);
    CGContextReplacePathWithStrokedPath(ctx);
    CGContextClip(ctx);
    for (int i = 0; i < 6; i++) {
        double t = i / 5.0;
        CGContextSetLineWidth(ctx, width * (0.92 - 0.68 * t));
        stroke_color(mix(mix(c, ink, 0.16), mix(c, (C){1, 1, 1}, 0.24), t), 0.55);
        trace(p, n, -width * 0.07 * t, width * 0.15 * t);
        CGContextStrokePath(ctx);
    }
    if (size >= 128) {
        double pitch = width * 0.46, walked = 0, next = pitch / 2;
        CGContextSetLineWidth(ctx, width * 0.075);
        stroke_color(mix(c, ink, 0.62), 0.42);
        for (int i = 1; i < n; i++) {
            double dx = p[i].x - p[i - 1].x, dy = p[i].y - p[i - 1].y, step = hypot(dx, dy);
            if (step == 0) continue;
            dx /= step; dy /= step;
            for (; next <= walked + step; next += pitch) {
                double x = p[i - 1].x + dx * (next - walked), y = p[i - 1].y + dy * (next - walked);
                double along = width * 0.30, across = width * 0.56;
                CGContextMoveToPoint(ctx, x - dx * along + dy * across, y - dy * along - dx * across);
                CGContextAddCurveToPoint(ctx, x - dx * along * 0.1 + dy * across * 0.5, y - dy * along * 0.1 - dx * across * 0.5,
                                         x + dx * along * 0.1 - dy * across * 0.5, y + dy * along * 0.1 + dx * across * 0.5,
                                         x + dx * along - dy * across, y + dy * along + dx * across);
                CGContextStrokePath(ctx);
            }
            walked += step;
        }
    }
    CGContextRestoreGState(ctx);
}

// Redraws part of a cord on top near a crossing. The clip hides where the piece starts and ends.
static void over(const P *p, int n, P at, double radius, double width, C c) {
    int best = 0;
    double nearest = 1e9;
    for (int i = 0; i < n; i++) {
        double d = hypot(p[i].x - at.x, p[i].y - at.y);
        if (d < nearest) { nearest = d; best = i; }
    }
    int a = best, b = best;
    while (a > 0 && hypot(p[a].x - at.x, p[a].y - at.y) < radius + width) a--;
    while (b < n - 1 && hypot(p[b].x - at.x, p[b].y - at.y) < radius + width) b++;
    CGContextSaveGState(ctx);
    CGContextAddEllipseInRect(ctx, CGRectMake(at.x - radius, at.y - radius, 2 * radius, 2 * radius));
    CGContextClip(ctx);
    cord(p + a, b - a + 1, width, c);
    CGContextRestoreGState(ctx);
}

static double weight(double base) { return base * (size <= 16 ? 1.45 : size <= 32 ? 1.28 : size <= 64 ? 1.12 : 1); }

// 1. One thread closes into a speech bubble and runs on.
static void bubble(void) {
    background((C){0.21, 0.23, 0.38}, (C){0.09, 0.10, 0.18});
    P keys[] = {{262, 268}, {318, 330}, {402, 384}, {540, 396}, {690, 428}, {772, 560}, {706, 700}, {530, 756},
                {344, 716}, {254, 590}, {286, 462}, {372, 372}, {486, 304}, {614, 290}, {760, 330}};
    P p[MAX_POINTS];
    int n = spline(keys, 15, false, p);
    double w = weight(66);
    cord(p, n, w, coral);
    over(p + 10 * STEPS, n - 10 * STEPS, (P){352, 390}, w * 1.05, w, coral);
}

// 2. A spool whose loose end becomes the tail of a bubble.
static void spool(void) {
    background((C){1.00, 0.97, 0.91}, (C){0.93, 0.85, 0.74});
    C wood = {0.80, 0.58, 0.38};
    P tail[] = {{640, 372}, {560, 330}, {470, 322}, {392, 300}, {318, 226}};
    P p[MAX_POINTS];
    double w = weight(46);
    CGContextSaveGState(ctx);
    CGContextSaveGState(ctx);
    cast_shadow(14, 30, 0.35);
    CGPathRef body = CGPathCreateWithRoundedRect(CGRectMake(312, 340, 400, 370), 40, 40, NULL);
    fill_color(mix(coral, ink, 0.35), 1);
    CGContextAddPath(ctx, body);
    CGContextFillPath(ctx);
    CGContextRestoreGState(ctx);
    CGContextAddPath(ctx, body);
    CGContextClip(ctx);
    for (int i = 0; i < 9; i++) {
        double y = 352 + i * 44;
        P turn[] = {{280, y - 10}, {400, y - 12}, {512, y - 4}, {624, y + 8}, {744, y + 14}};
        int n = spline(turn, 5, false, p);
        cord(p, n, 48, coral);
    }
    CGContextRestoreGState(ctx);
    CGPathRelease(body);
    for (int i = 0; i < 2; i++) {
        CGRect rect = CGRectMake(262, i ? 690 : 306, 500, 88);
        CGPathRef cap = CGPathCreateWithRoundedRect(rect, 40, 40, NULL);
        CGContextSaveGState(ctx);
        cast_shadow(10, 22, 0.35);
        fill_color(wood, 1);
        CGContextAddPath(ctx, cap);
        CGContextFillPath(ctx);
        CGContextRestoreGState(ctx);
        CGContextSaveGState(ctx);
        CGContextAddPath(ctx, cap);
        CGContextClip(ctx);
        gradient(mix(wood, (C){1, 1, 1}, 0.38), mix(wood, ink, 0.18), (P){512, CGRectGetMaxY(rect)}, (P){512, rect.origin.y});
        CGContextRestoreGState(ctx);
        CGPathRelease(cap);
    }
    int n = spline(tail, 5, false, p);
    cord(p, n, w, coral);
}

static void needle(P eye, P tip, double width) {
    double dx = tip.x - eye.x, dy = tip.y - eye.y, length = hypot(dx, dy);
    CGContextSaveGState(ctx);
    CGContextTranslateCTM(ctx, eye.x, eye.y);
    CGContextRotateCTM(ctx, atan2(dy, dx));
    CGMutablePathRef path = CGPathCreateMutable();
    CGPathMoveToPoint(path, NULL, -width * 1.5, 0);
    CGPathAddCurveToPoint(path, NULL, -width * 1.4, width * 0.62, -width * 0.2, width * 0.60, width * 1.6, width * 0.5);
    CGPathAddLineToPoint(path, NULL, length * 0.72, width * 0.34);
    CGPathAddLineToPoint(path, NULL, length, 0);
    CGPathAddLineToPoint(path, NULL, length * 0.72, -width * 0.34);
    CGPathAddLineToPoint(path, NULL, width * 1.6, -width * 0.5);
    CGPathAddCurveToPoint(path, NULL, -width * 0.2, -width * 0.60, -width * 1.4, -width * 0.62, -width * 1.5, 0);
    CGPathCloseSubpath(path);
    CGPathAddEllipseInRect(path, NULL, CGRectMake(-width * 0.9, -width * 0.24, width * 1.9, width * 0.48));
    CGContextSaveGState(ctx);
    cast_shadow(10, 20, 0.4);
    fill_color((C){0.62, 0.66, 0.74}, 1);
    CGContextAddPath(ctx, path);
    CGContextEOFillPath(ctx);
    CGContextRestoreGState(ctx);
    CGContextAddPath(ctx, path);
    CGContextEOClip(ctx);
    gradient((C){0.97, 0.98, 1.0}, (C){0.50, 0.54, 0.64}, (P){0, width * 0.5}, (P){0, -width * 0.5});
    CGContextRestoreGState(ctx);
    CGPathRelease(path);
}

// 3. A threaded f, crossed by its needle.
static void letter(void) {
    background((C){1.00, 0.97, 0.91}, (C){0.94, 0.86, 0.76});
    P keys[] = {{286, 262}, {392, 236}, {470, 312}, {500, 450}, {528, 600}, {592, 736}, {692, 768}, {742, 690}};
    P p[MAX_POINTS];
    int n = spline(keys, 8, false, p);
    double w = weight(72);
    needle((P){338, 512}, (P){796, 562}, weight(50));
    cord(p, n, w, coral);
}

// 4. Two threads, linked. Each passes over the other once.
static void linked(void) {
    background((C){0.42, 0.20, 0.36}, (C){0.19, 0.08, 0.20});
    P a[] = {{246, 366}, {342, 424}, {470, 424}, {590, 486}, {604, 620}, {520, 724}, {380, 736}, {262, 660}, {250, 530}, {308, 442}};
    P b[] = {{782, 262}, {690, 316}, {560, 304}, {436, 362}, {418, 490}, {500, 600}, {644, 612}, {764, 540}, {778, 412}, {724, 330}};
    P pa[MAX_POINTS], pb[MAX_POINTS];
    int na = spline(a, 10, false, pa), nb = spline(b, 10, false, pb);
    double w = weight(56);
    cord(pa, na, w, coral);
    cord(pb, nb, w, cream);
    P best = {0, 0};
    double nearest = 1e9;
    for (int i = 0; i < na; i++)
        for (int j = 0; j < nb; j++) {
            double d = hypot(pa[i].x - pb[j].x, pa[i].y - pb[j].y) - (pa[i].x > 540 ? 100 : 0);
            if (d < nearest) { nearest = d; best = pa[i]; }
        }
    over(pa, na, best, w * 1.05, w, coral);
}

int main(int argc, char **argv) {
    int concept = argc == 4 ? atoi(argv[1]) : 0;
    size = argc == 4 ? atoi(argv[2]) : 0;
    if (concept < 1 || concept > 4 || size < 16 || size > 2048) {
        fprintf(stderr, "usage: draw_icon CONCEPT(1-4) SIZE OUT.png\n");
        return 64;
    }
    space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    ctx = CGBitmapContextCreate(NULL, (size_t)size, (size_t)size, 8, 0, space, kCGImageAlphaPremultipliedLast);
    CGContextScaleCTM(ctx, size / 1024.0, size / 1024.0);
    CGContextSetInterpolationQuality(ctx, kCGInterpolationHigh);
    (void (*[])(void)){bubble, spool, letter, linked}[concept - 1]();
    CGImageRef image = CGBitmapContextCreateImage(ctx);
    CFURLRef url = CFURLCreateFromFileSystemRepresentation(NULL, (const UInt8 *)argv[3], (CFIndex)strlen(argv[3]), false);
    CGImageDestinationRef out = CGImageDestinationCreateWithURL(url, CFSTR("public.png"), 1, NULL);
    if (!out) return 1;
    CGImageDestinationAddImage(out, image, NULL);
    return CGImageDestinationFinalize(out) ? 0 : 1;
}
