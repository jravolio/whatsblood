// The wallpaper is an original repeating illustration. Render its outlines once
// in one mid grey, which is darker than the light wall and lighter than the dark
// one, so a theme change does not require another GPU texture.
#include <CoreGraphics/CoreGraphics.h>
#include <stdint.h>
#include <stdlib.h>
#include <math.h>

typedef CGContextRef Ink;
static void stroke(Ink c, const char *path) {
    // All coordinates here are integers from the drawings below, in a 40 pt box.
    char *end;
    while (*path) {
        char op = *path++;
        if (op == ' ') continue;
        if (op == 'Z') { CGContextClosePath(c); continue; }
        double p[6];
        int n = op == 'C' ? 6 : op == 'Q' ? 4 : 2;
        for (int i = 0; i < n; i++) {
            p[i] = strtol(path, &end, 10);
            if (end == path) return;
            path = end;
        }
        switch (op) {
            case 'M': CGContextMoveToPoint(c,p[0],p[1]); break;
            case 'L': CGContextAddLineToPoint(c,p[0],p[1]); break;
            case 'Q': CGContextAddQuadCurveToPoint(c,p[0],p[1],p[2],p[3]); break;
            case 'C': CGContextAddCurveToPoint(c,p[0],p[1],p[2],p[3],p[4],p[5]); break;
        }
    }
    CGContextStrokePath(c);
}

static void oval(Ink c, double x, double y, double a, double b) {
    CGContextStrokeEllipseInRect(c, CGRectMake(x-a,y-b,a*2,b*2));
}

static void dot(Ink c, double x, double y, double radius) {
    CGContextFillEllipseInRect(c, CGRectMake(x-radius,y-radius,radius*2,radius*2));
}

static void soft(Ink c, double x, double y, double w, double h, double r) {
    CGPathRef rect=CGPathCreateWithRoundedRect(CGRectMake(x,y,w,h),r,r,NULL);
    CGContextAddPath(c,rect);
    CGContextStrokePath(c);
    CGPathRelease(rect);
}

static void sketch(Ink c, int motif) {
    switch (motif) {
        case 0: // tram
            soft(c,-13,-13,26,27,5); soft(c,-10,-7,20,10,2);
            stroke(c,"M-9 -13L-7 -16L7 -16L10 -13M-4 -10L4 -10M0 -7L0 3M-13 6L13 6"
                     "M-9 14L-14 19M9 14L14 19M-12 17L12 17M-3 10L3 10");
            oval(c,-8,10,1.4,1.4); oval(c,8,10,1.4,1.4); break;
        case 1: // bica
            stroke(c,"M-15 -5Q-14 12 0 12Q11 12 12 -5ZM12 -3C22 -6 21 6 10 5"
                     "M-16 12Q0 21 16 12M-6 -9C-12 -14 -3 -12 -7 -18M2 -9C5 -13 -1 -13 3 -18");
            stroke(c,"M-6 0C-4 -2 0 -2 -1 1C1 -2 5 -2 4 1Q4 4 -1 7Q-5 4 -6 0"); break;
        case 2: // instant camera
            soft(c,-18,-10,36,24,4); oval(c,0,2,8,8); oval(c,0,2,5,5);
            stroke(c,"M-8 -10L-6 -15L6 -15L9 -10M-15 -13L-11 -13M-3 1Q-2 -2 0 -1M-17 8L-11 8M12 8L18 8");
            dot(c,12,-5,1.5); break;
        case 3: // orange
            stroke(c,"M0 -7C-17 -15 -19 13 -4 16C13 20 21 -10 3 -8Q0 -6 -2 -8"
                     "M0 -6Q-1 -17 -11 -17Q-9 -10 -2 -11M0 -8Q0 -16 10 -16Q9 -12 4 -11"
                     "M-10 3Q-10 -3 -6 -4");
            dot(c,7,5,1); dot(c,5,9,1.1); dot(c,9,1,1); break;
        case 4: // fish
            stroke(c,"M-16 0Q-1 -17 13 -2L20 -8L19 6L13 1Q0 17 -16 0Z"
                     "M-7 -6Q-3 0 -7 6M-1 -7Q-2 -12 6 -10L4 -6M-1 -3Q3 -1 -1 1M4 -2Q8 0 4 2M0 4Q4 6 0 7");
            dot(c,-10,-1,1.3); oval(c,-18,-9,2,2); dot(c,-14,-15,1); break;
        case 5: // headphones
            stroke(c,"M-15 6C-22 -23 20 -23 15 6M-12 1C-11 -15 12 -15 12 1"
                     "M7 15C5 18 -2 16 -3 13Q-5 10 1 11");
            soft(c,-16,-1,8,14,3); soft(c,8,-1,8,14,3);
            stroke(c,"M-12 0L-12 13M12 0L12 13"); break;
        case 6: // postcard
            soft(c,-18,-12,36,24,3);
            stroke(c,"M-17 -10L-3 1Q0 4 3 1L17 -10M-16 11L-6 0M16 11L6 0"
                     "M-14 -16L-7 -16M12 -16L15 -19M15 -15L20 -15"); break;
        case 7: // moon and a sleepy cloud
            stroke(c,"M2 -17C-8 -8 3 5 13 -1C12 5 7 9 2 9M-14 1C-18 -9 -8 -19 2 -17"
                     "M-13 14C-21 13 -19 5 -12 5C-10 -1 -1 -2 0 7C8 6 10 15 1 15Z"
                     "M8 -14L9 -11L13 -10L9 -9L8 -5L7 -9L4 -10L7 -11Z");
            dot(c,16,-14,1); break;
        case 8: // little sailboat
            stroke(c,"M-18 6L17 6Q14 13 10 13L-11 13ZM-2 6L-2 -18L14 2L1 2M-6 -13L-16 2L-6 2Z"
                     "M-19 17Q-13 13 -7 17Q-2 20 3 17Q8 13 15 17M-3 -18L-12 -16L-7 -13"); break;
        case 9: // record
            oval(c,0,0,16,16); oval(c,0,0,6,6); dot(c,0,0,1.3);
            stroke(c,"M-13 -2Q-12 -10 -4 -12M-10 -2Q-9 -8 -3 -9M13 1Q13 8 7 11M10 2Q10 5 7 8"); break;
        case 10: // kite
            stroke(c,"M-14 -4L-3 -17L11 -11L6 9ZM-3 -17L6 9M-14 -4L11 -11"
                     "M6 9Q13 9 10 15Q7 19 15 19M10 13L5 11L6 15ZM10 13L14 11L15 15Z"
                     "M-14 1L-10 5M-15 7L-10 12"); break;
        case 11: // birthday cake
            soft(c,-14,-3,28,17,3);
            stroke(c,"M-14 3Q-10 9 -7 3Q-4 9 0 3Q4 9 7 3Q10 9 14 3M-16 17L16 17M-14 10L14 10"
                     "M-3 -3L-3 -9L3 -9L3 -3M0 -11Q-6 -13 0 -19Q6 -13 0 -11M-8 -8L-12 -11M8 -8L12 -11"); break;
        case 12: // a sprig
            stroke(c,"M-6 18Q1 3 2 -12M0 7C-12 6 -15 -1 -15 -8Q-4 -6 0 7M-9 -1L-1 6"
                     "M2 -9Q0 -19 11 -19Q12 -11 2 -9M0 10Q2 0 15 -2Q14 9 0 10M1 9L10 3"); break;
        case 13: // heart
            stroke(c,"M0 15Q-22 0 -15 -10C-11 -17 -2 -12 0 -7C7 -18 18 -13 16 -3Q15 4 0 15Z"
                     "M-12 -5Q-11 -10 -7 -9M10 10L15 6"); break;
        case 14: // paper plane
            stroke(c,"M-19 -3L17 -15L4 17L-3 5L-10 12L-9 1ZM-9 1L17 -15L-3 5M-12 6L-18 9M-8 15L-11 18"); break;
        case 15: // sunny side up
            oval(c,0,0,11,11);
            for (int i=0;i<10;i++) {
                stroke(c,"M0 -14L0 -18"); CGContextRotateCTM(c,0.6283185307179586);
            }
            dot(c,-4,-1,1.3); dot(c,4,-1,1.3); stroke(c,"M-4 4Q0 8 4 4"); break;
        case 16: // beach umbrella
            stroke(c,"M-18 1Q-15 -13 0 -13Q15 -13 18 1Q13 -3 9 1Q5 -3 0 1Q-5 -3 -9 1Q-14 -3 -18 1Z"
                     "M0 -16L0 1M-9 1Q-8 -10 0 -13Q8 -10 9 1M0 1L0 15M-11 17Q1 12 13 17"); break;
        case 17: // cat
            stroke(c,"M-14 -3L-13 -16L-5 -9Q0 -11 6 -9L14 -15L14 -3C22 17 -20 17 -14 -3Z"
                     "M-2 3Q-1 7 -5 6M-2 3Q0 7 3 6M-10 2L-19 0M-10 5L-18 7M9 2L18 1M9 5L18 7");
            dot(c,-6,-2,1.2); dot(c,5,-2,1.2); dot(c,-2,2,1.3); break;
        case 18: // luggage
            soft(c,-14,-11,28,24,4); soft(c,-6,-16,12,5,2);
            stroke(c,"M-9 -11L-9 13M9 -11L9 13M-10 16L-7 16M10 16L7 16M-4 0L1 -5L5 -1L0 4Z"); break;
        case 19: // music
            stroke(c,"M-6 10L-6 -11L13 -16L13 6M-6 -6L13 -11"); oval(c,-11,10,5,4);oval(c,8,6,5,4); break;
        case 20: // toast
            stroke(c,"M-11 -1C-24 -9 -10 -18 1 -14C19 -15 21 -5 12 -1L12 11Q12 15 8 15L-7 15Q-12 15 -12 10Z"
                     "M-10 -6Q-9 -11 -3 -10M-5 7Q-1 11 4 7"); dot(c,-6,2,1.2); dot(c,6,2,1.2); break;
        case 21: // compass
            oval(c,0,0,16,16);
            stroke(c,"M-8 9L-3 -3L8 -9L3 3ZM-3 -3L3 3M-1 -13L-1 -10M-1 13L-1 10M-13 0L-10 0M13 0L10 0"); break;
        case 22: // pineapple
            stroke(c,"M-9 -2C-13 8 -8 18 0 18C8 18 13 8 9 -2C6 -7 -6 -7 -9 -2ZM-10 5L5 16M-6 -4L10 9M10 3L-5 16M6 -4L-10 9"
                     "M0 -6L0 -19M-1 -7Q-4 -14 -10 -15M1 -7Q4 -14 10 -15"); break;
        case 23: // balloon ride
            stroke(c,"M-12 -6C-12 -23 12 -23 12 -6C12 2 6 5 4 9L-4 9C-6 5 -12 2 -12 -6ZM-4 9C-9 -4 -5 -16 0 -18C5 -16 9 -4 4 9"
                     "M-4 9L-4 13M4 9L4 13M-4 13L4 13L3 19L-3 19Z"); break;
        case 24: // cactus
            stroke(c,"M-4 10L-4 -12Q0 -19 4 -12L4 10M-4 2L-8 2Q-12 2 -12 -6Q-10 -9 -8 -6L-8 -2L-4 -2"
                     "M4 -1L8 -1Q12 -1 12 -9Q10 -12 8 -9L8 -5L4 -5M-9 10L9 10L7 19L-7 19ZM0 -9L0 -7M0 -2L0 0M0 5L0 7"); break;
        case 25: // bicycle
            oval(c,-11,8,8,8); oval(c,11,8,8,8);
            stroke(c,"M-11 8L-4 -4L7 -4L0 8L-11 8M0 8L-6 -8M-10 -8L-3 -8M11 8L6 -9L12 -11"); break;
        case 26: // guitar
            stroke(c,"M-14 6C-21 12 -13 22 -6 17C-2 14 1 14 2 10C4 5 1 2 -2 1C-6 -3 -10 1 -9 4C-9 6 -12 5 -14 6Z"
                     "M0 1L12 -12M3 4L15 -9M12 -12L14 -18L20 -13L15 -9M-11 11L-6 16");
            oval(c,-5,9,3,3); break;
        case 27: // open book
            stroke(c,"M0 -8Q-8 -14 -18 -10L-18 11Q-8 7 0 13Q8 7 18 11L18 -10Q8 -14 0 -8L0 13"
                     "M-14 -5Q-9 -7 -4 -4M-14 1Q-9 -1 -4 2M14 -5Q9 -7 4 -4M14 1Q9 -1 4 2"); break;
        case 28: // ice cream
            stroke(c,"M-9 -1L0 19L9 -1M-6 5L5 9M6 5L-4 11M-11 -2Q-14 -8 -8 -10Q-8 -19 0 -19Q9 -19 8 -10Q14 -8 11 -2"
                     "Q7 2 4 -2Q0 3 -4 -2Q-8 2 -11 -2Z"); break;
        case 29: // snail
            oval(c,-3,1,11,11);
            stroke(c,"M-18 13L9 13Q17 13 17 3L17 -3M17 -3L13 -9M17 -3L20 -9M-3 8C-11 8 -10 -4 -2 -4C5 -4 5 4 -1 4C-4 4 -4 0 -1 0"); break;
        case 30: // rocket
            stroke(c,"M0 -19C9 -12 8 2 6 8L-6 8C-8 2 -9 -12 0 -19ZM-7 0L-13 8L-12 14L-6 8M7 0L13 8L12 14L6 8M-3 11Q-4 16 0 20Q4 16 3 11");
            oval(c,0,-5,3,3); break;
        case 31: // teapot
            stroke(c,"M-11 -2C-16 14 -6 15 0 15C6 15 16 14 11 -2ZM-6 -2Q0 -10 6 -2M12 4Q17 3 16 -5L20 -7M-12 1C-21 -1 -20 12 -12 10");
            dot(c,0,-8,1.6); break;
        case 32: // light bulb
            stroke(c,"M-5 9C-5 4 -11 2 -11 -5C-11 -19 11 -19 11 -5C11 2 5 4 5 9ZM-4 13L4 13M-2 17L2 17M-3 9L-4 -1L0 2L4 -1L3 9"); break;
        case 33: // key
            oval(c,-9,0,8,8); oval(c,-9,0,3,3); stroke(c,"M-1 0L18 0L18 6M12 0L12 5"); break;
        case 34: // mushroom
            stroke(c,"M-16 1C-16 -20 16 -20 16 1Q0 6 -16 1ZM-5 3L-6 15Q0 19 6 15L5 3");
            oval(c,-6,-6,3,2); oval(c,5,-8,2,2); oval(c,9,-2,2,1); break;
        case 35: // whale
            stroke(c,"M-18 3C-19 -12 1 -14 7 -3Q10 2 13 -2C9 -6 8 -11 11 -14Q13 -10 15 -9Q17 -12 20 -13C21 -6 18 2 13 7C5 15 -16 17 -18 3Z"
                     "M-17 6Q-9 11 0 8M-8 -9Q-8 -15 -12 -16M-8 -9Q-8 -15 -4 -16");
            dot(c,-11,1,1.3); break;
        case 36: // sock
            stroke(c,"M-7 -17L6 -17L6 3Q16 8 14 14Q12 18 4 16L-5 11Q-8 9 -7 5ZM-7 -11L6 -11M-5 11Q0 8 -1 3M9 16Q8 11 13 10"); break;
        case 37: // pencil
            stroke(c,"M-17 17L-13 7L9 -15Q13 -18 16 -14Q18 -11 15 -8L-7 13ZM-13 7L-7 13M5 -11L11 -4M-9 5L7 -11"); break;
        case 38: // a die
            soft(c,-13,-13,26,26,6);
            dot(c,-6,-6,1.7); dot(c,6,-6,1.7); dot(c,0,0,1.7); dot(c,-6,6,1.7); dot(c,6,6,1.7); break;
        case 39: // pizza
            stroke(c,"M-16 -12Q0 -20 16 -12L1 19ZM-14 -7Q0 -14 13 -7");
            oval(c,-5,-3,3,3); oval(c,5,1,3,3); oval(c,0,9,2,2); break;
        case 40: // rain
            stroke(c,"M-12 4C-22 3 -18 -9 -10 -8C-8 -19 8 -19 9 -8C19 -9 19 4 11 4ZM-8 9L-10 14M0 9L-3 17M8 9L6 14"); break;
        case 41: // bird
            stroke(c,"M-15 1C-14 -12 2 -13 6 -4L19 -9L12 3C9 14 -12 15 -15 1ZM-15 -1L-20 2L-14 4M-3 -1Q3 8 9 1M-4 12L-5 17M1 12L2 17");
            dot(c,-9,-3,1.3); break;
        case 42: // a glass
            stroke(c,"M-8 -17L8 -17Q9 0 0 1Q-9 0 -8 -17ZM0 1L0 15M-7 16L7 16M-8 -9Q-4 -12 0 -9Q4 -6 8 -9"); break;
        case 43: // planet
            oval(c,0,0,10,10);
            stroke(c,"M-9 -5C-26 5 -18 13 4 4C22 -4 24 -14 8 -7M-5 -3Q-3 -7 2 -7"); break;
        case 44: // tent
            stroke(c,"M-17 14L0 -13L17 14ZM0 -13L-5 14M0 -13L5 14M0 -13L-3 -18M0 -13L3 -18M-20 14L20 14"); break;
        case 45: // wave
            stroke(c,"M-19 8C-12 -13 8 -17 12 -4C14 4 4 6 4 0M-19 8Q-8 2 0 9Q8 16 19 8M-15 14Q-6 9 2 15Q8 19 14 16"); break;
        case 46: // croissant
            stroke(c,"M-17 8C-16 -13 14 -17 17 4C18 11 9 11 8 4C2 -3 -6 0 -9 8C-10 15 -18 14 -17 8ZM-10 -5L-6 2M0 -10L1 -1M10 -8L6 1"); break;
        case 47: // flower
            for (int i=0;i<6;i++) { oval(c,0,-10,4.6,6.4); CGContextRotateCTM(c,1.0471975511965976); }
            oval(c,0,0,3.4,3.4); break;
    }
}

static void small_mark(Ink c, int type) {
    switch (type) {
        case 0: stroke(c,"M0 -7Q1 -1 6 0Q1 1 0 7Q-1 1 -6 0Q-1 -1 0 -7Z"); break;
        case 1: stroke(c,"M-6 2Q-4 -5 0 0Q3 5 6 -2"); break;
        case 2: oval(c,0,0,3.8,3.8); break;
        case 3: stroke(c,"M-4 -4L4 4M-4 4L4 -4"); break;
        case 4: stroke(c,"M-6 -4L0 5L6 -3ZM-3 -1L4 -1"); break;
        case 5: stroke(c,"M-7 0Q-6 -7 0 -7Q7 -7 7 0Q5 6 0 5Q-4 4 -3 0Q-2 -2 1 -1"); break;
        case 6: dot(c,-3,1,1.4);dot(c,1,-2,1.2);dot(c,4,2,1.1);break;
        case 7: stroke(c,"M-7 -4L-1 1L4 -4M-7 1L-1 6L4 1"); break;
    }
}

enum { REPEAT = 512, MOTIFS = 48, MARKS = 8, MOST = 900 };
typedef struct { double x, y, r; int what; } Spot;

static uint32_t roll(uint32_t *seed) { *seed = *seed * 1664525u + 1013904223u; return *seed >> 8; }
static double between(uint32_t *seed, double lo, double hi) { return lo + (hi-lo) * (roll(seed) % 10007) / 10007.0; }

// The shortest way around, because the tile meets itself on every side.
static double apart(Spot a, double x, double y) {
    double dx=fabs(a.x-x), dy=fabs(a.y-y);
    if (dx>REPEAT/2) dx=REPEAT-dx;
    if (dy>REPEAT/2) dy=REPEAT-dy;
    return sqrt(dx*dx+dy*dy);
}

// Drops circles where they fit until `tries` run out, so nothing lines up in rows.
static int scatter(Spot *all, int n, uint32_t *seed, int tries, double big, double small, double gap) {
    for (int t=0; t<tries && n<MOST; t++) {
        double r=big+(small-big)*t/tries, x=between(seed,0,REPEAT), y=between(seed,0,REPEAT);
        int free=1;
        for (int i=0; i<n && free; i++) free = apart(all[i],x,y) >= all[i].r+r+gap;
        if (free) all[n++]=(Spot){x,y,r,-1};
    }
    return n;
}

static void place(Ink c, Spot s, double turn, double scale, int kind) {
    for (int dy=-REPEAT; dy<=REPEAT; dy+=REPEAT) for (int dx=-REPEAT; dx<=REPEAT; dx+=REPEAT) {
        double x=s.x+dx, y=s.y+dy;
        if (x < -30 || y < -30 || x > REPEAT+30 || y > REPEAT+30) continue;
        CGContextSaveGState(c);
        CGContextTranslateCTM(c,x,y);
        CGContextRotateCTM(c,turn);
        CGContextScaleCTM(c,scale,scale);
        CGContextSetLineWidth(c,1.1/scale);
        if (kind==0) sketch(c,s.what); else if (kind==1) small_mark(c,s.what); else dot(c,0,0,1.1);
        CGContextRestoreGState(c);
    }
}

static void draw_all(Ink c) {
    static Spot all[MOST];
    uint32_t seed=20261228;
    int large=scatter(all,0,&seed,9000,24.5,14.5,0.5);
    int medium=scatter(all,large,&seed,9000,7.5,5,1);
    int n=scatter(all,medium,&seed,3000,2,2,2.5);
    for (int i=0;i<large;i++) {
        // The next drawing that is not already close by.
        int pick=roll(&seed)%MOTIFS;
        for (int k=0;k<MOTIFS;k++,pick=(pick+1)%MOTIFS) {
            int near=0;
            for (int j=0;j<i;j++) if (all[j].what==pick && apart(all[j],all[i].x,all[i].y)<190) near=1;
            if (!near) break;
        }
        all[i].what=pick;
        place(c,all[i],between(&seed,-0.45,0.45),all[i].r/19.5,0);
    }
    for (int i=large;i<medium;i++) { all[i].what=roll(&seed)%MARKS; place(c,all[i],between(&seed,-1.2,1.2),all[i].r/6.5,1); }
    for (int i=medium;i<n;i++) place(c,all[i],0,1,2);
}

uint64_t wblood_ui_paper_tile(uint8_t *pixels, size_t len) {
    enum { edge = REPEAT*2 };
    if (!pixels || len != edge * edge * 4) return 0;
    uint8_t *a = calloc(edge*edge,1);
    if (!a) return 0;
    Ink c = CGBitmapContextCreate(a,edge,edge,8,edge,NULL,kCGImageAlphaOnly);
    if (!c) { free(a); return 0; }
    CGContextTranslateCTM(c,0,edge);
    CGContextScaleCTM(c,2,-2);
    CGContextSetLineJoin(c,kCGLineJoinRound);
    CGContextSetLineCap(c,kCGLineCapRound);
    draw_all(c);
    CGContextRelease(c);
    // Straight alpha as expected by ui.Window.upload_image. The view sets how strong it is.
    for (size_t i=0;i<edge*edge;i++) {
        pixels[i*4] = pixels[i*4+1] = pixels[i*4+2] = 133;
        pixels[i*4+3] = a[i];
    }
    free(a);
    return 1;
}
