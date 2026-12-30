// Tests desktop/clips.m in a private folder under the launcher's own network rule. The panels, the
// microphone, the recorder and the window are stand-ins, so nothing is shown, asked for or recorded.
#import <AVFoundation/AVFoundation.h>
#import <AVKit/AVKit.h>
#import <Cocoa/Cocoa.h>
#import <ImageIO/ImageIO.h>
#import <PDFKit/PDFKit.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#import <objc/runtime.h>
#include <sandbox.h>
#include <spawn.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <sys/xattr.h>
#define REQUIRE(...) do { if (!(__VA_ARGS__)) { fprintf(stderr, "Line %d failed: %s\n", __LINE__, #__VA_ARGS__); exit(1); } } while (0)

static int panels, asks, shown, opened;
static NSURL *picked, *target;
static NSString *suggested;
static NSURL *suggestedFolder;
static NSArray<UTType *> *offered;
static AVAuthorizationStatus access_now;
static double take_seconds, take_limit;
static uint32_t speech_frames; // When set, a take is the next stretch of one voice instead of a tone.
static uint64_t speech_at;
static BOOL recorder_works = YES;
static void write_tone(NSURL *url, double seconds);
static void write_speech(NSURL *url, uint32_t frames);

@interface FakeOpenPanel : NSObject
@property BOOL canChooseFiles, canChooseDirectories, allowsMultipleSelection;
@property(copy) NSArray<UTType *> *allowedContentTypes;
@property(readonly) NSURL *URL;
@end
@implementation FakeOpenPanel
+ (instancetype)openPanel { return [self new]; }
- (NSModalResponse)runModal {
    panels++;
    REQUIRE(self.canChooseFiles && !self.canChooseDirectories && !self.allowsMultipleSelection);
    offered = self.allowedContentTypes;
    return picked ? NSModalResponseOK : NSModalResponseCancel;
}
- (NSURL *)URL { return picked; }
@end

@interface FakeSavePanel : NSObject
@property BOOL canCreateDirectories;
@property(copy) NSURL *directoryURL;
@property(copy) NSArray<UTType *> *allowedContentTypes;
@property(copy) NSString *nameFieldStringValue;
@property(readonly) NSURL *URL;
@end
@implementation FakeSavePanel
+ (instancetype)savePanel { return [self new]; }
- (NSModalResponse)runModal { panels++; suggested = self.nameFieldStringValue; suggestedFolder = self.directoryURL; return target ? NSModalResponseOK : NSModalResponseCancel; }
- (NSURL *)URL { return target; }
@end

@interface FakeDevice : NSObject
@end
@implementation FakeDevice
+ (AVAuthorizationStatus)authorizationStatusForMediaType:(AVMediaType)type { REQUIRE(type == AVMediaTypeAudio); return access_now; }
+ (void)requestAccessForMediaType:(AVMediaType)type completionHandler:(void (^)(BOOL))done { asks++; done(NO); }
@end

@interface FakeRecorder : NSObject
@property BOOL meteringEnabled;
@property(getter=isRecording) BOOL recording;
@property NSURL *url;
@end
@implementation FakeRecorder
- (instancetype)initWithURL:(NSURL *)url settings:(NSDictionary *)settings error:(NSError **)error {
    REQUIRE([settings[AVFormatIDKey] unsignedIntValue] == kAudioFormatMPEG4AAC && [settings[AVNumberOfChannelsKey] intValue] == 1);
    self = [super init];
    self.url = url;
    return self;
}
- (BOOL)recordForDuration:(NSTimeInterval)limit { REQUIRE(self.meteringEnabled && limit <= 900); take_limit = limit; return self.recording = recorder_works; }
- (NSTimeInterval)currentTime { return self.recording ? take_seconds : 0; }
- (void)updateMeters { REQUIRE(self.recording); }
- (float)averagePowerForChannel:(NSUInteger)channel { return -25; }
- (void)stop {
    if (!self.recording) return;
    if (speech_frames) write_speech(self.url, speech_frames);
    else if (take_seconds > 0) write_tone(self.url, take_seconds);
    self.recording = NO;
}
@end

@interface FakeWindow : NSWindow
@end
@implementation FakeWindow
- (void)makeKeyAndOrderFront:(id)sender { shown++; }
@end

// Real decoding, counted beside the main thread, that waits there inside read number `wave_hold`.
static _Atomic int main_opens, wave_opens, wave_reads, wave_hold;
@interface CountedFile : AVAudioFile
@end
@implementation CountedFile
- (instancetype)initForReading:(NSURL *)url error:(NSError **)error { if (NSThread.isMainThread) main_opens++; else wave_opens++; return [super initForReading:url error:error]; }
- (BOOL)readIntoBuffer:(AVAudioPCMBuffer *)buffer frameCount:(AVAudioFrameCount)count error:(NSError **)error {
    int read = NSThread.isMainThread ? 0 : ++wave_reads;
    while (read && wave_hold == read) usleep(1000);
    return [super readIntoBuffer:buffer frameCount:count error:error];
}
@end

#define NSOpenPanel FakeOpenPanel
#define NSSavePanel FakeSavePanel
#define AVCaptureDevice FakeDevice
#define AVAudioRecorder FakeRecorder
#define AVAudioFile CountedFile
#define NSWindow FakeWindow
#import "../desktop/clips.m"
#undef NSOpenPanel
#undef NSSavePanel
#undef AVCaptureDevice
#undef AVAudioRecorder
#undef AVAudioFile
#undef NSWindow

#define BYTES(s) (const uint8_t *)(s).UTF8String, strlen((s).UTF8String)
static NSFileManager *files;
static NSString *root, *home, *clips;
static uint8_t key_out[KEY_LEN + 1], title_out[512];

static NSString *in_root(NSString *name) { return [root stringByAppendingPathComponent:name]; }
static NSString *in_clips(NSString *name) { return [clips stringByAppendingPathComponent:name]; }
static NSData *bytes_of(NSString *text) { return [text dataUsingEncoding:NSUTF8StringEncoding]; }
static NSString *key_now(void) { return @((char *)key_out); }
static NSString *title_now(void) { return @((char *)title_out); }
static NSArray<NSString *> *stored(void) { return [files contentsOfDirectoryAtPath:clips error:NULL] ?: @[]; }

static NSString *fixture(NSString *name, NSData *data) {
    NSString *path = in_root(name);
    REQUIRE([data writeToFile:path atomically:NO]);
    return path;
}

static uint64_t pick_from(NSString *folder, NSString *path, BOOL photos) {
    memset(key_out, 0, sizeof key_out);
    memset(title_out, 0, sizeof title_out);
    picked = path ? [NSURL fileURLWithPath:path] : nil;
    return wblood_ui_clip_pick(BYTES(folder), photos, key_out, KEY_LEN, title_out, sizeof title_out);
}
static uint64_t pick(NSString *path) { return pick_from(home, path, NO); }
static uint64_t show(NSString *key) { return wblood_ui_clip_show(BYTES(home), BYTES(key), BYTES(@"Title")); }
static uint64_t discard(NSString *key) { return wblood_ui_clip_discard(BYTES(home), BYTES(key)); }
static NSString *path_for(NSString *key) {
    uint8_t out[1024];
    size_t n = wblood_ui_clip_path(BYTES(home), BYTES(key), out, sizeof out);
    return [[NSString alloc] initWithBytes:out length:n encoding:NSUTF8StringEncoding];
}
static uint64_t export_as(NSString *key, NSString *title, NSString *path) {
    target = path ? [NSURL fileURLWithPath:path] : nil;
    return wblood_ui_clip_export(BYTES(home), BYTES(key), BYTES(title));
}
static uint64_t stop(uint64_t *ms) {
    memset(key_out, 0, sizeof key_out);
    memset(title_out, 0, sizeof title_out);
    return wblood_ui_voice_stop(key_out, KEY_LEN, title_out, sizeof title_out, ms, 1);
}

// Four equal stretches of a tone, each as loud as `levels` says. The file is complete once `file` is gone.
static void write_steps(NSURL *url, double seconds, const float levels[4]) {
    AVAudioFile *file = [[AVAudioFile alloc] initForWriting:url settings:@{ AVFormatIDKey : @(kAudioFormatMPEG4AAC), AVSampleRateKey : @44100,
                                                                             AVNumberOfChannelsKey : @1 } error:NULL];
    AVAudioFrameCount count = (AVAudioFrameCount)(seconds * 44100);
    AVAudioPCMBuffer *tone = [[AVAudioPCMBuffer alloc] initWithPCMFormat:file.processingFormat frameCapacity:count];
    REQUIRE(file && tone);
    tone.frameLength = count;
    for (AVAudioFrameCount i = 0; i < count; i++) tone.floatChannelData[0][i] = levels[(uint64_t)i * 4 / count] * sinf(i * 0.06f);
    REQUIRE([file writeFromBuffer:tone error:NULL]);
}
static void write_tone(NSURL *url, double seconds) { write_steps(url, seconds, (float[]){ 0.2f, 0.2f, 0.2f, 0.2f }); }

// A gliding pitch with harmonics and syllables. Every sample is known, so a cut, a gap or a repeat shows.
static float speech(uint64_t frame) {
    double t = (double)frame / 44100, phase = 2 * M_PI * 140 * t - 40 / 1.7 * cos(2 * M_PI * 1.7 * t), v = 0;
    for (int h = 1; h < 9; h++) v += sin(h * phase) / h;
    return (float)(0.18 * v * (0.55 + 0.45 * sin(2 * M_PI * 3.1 * t)));
}
static void write_speech(NSURL *url, uint32_t frames) {
    AVAudioFile *file = [[AVAudioFile alloc] initForWriting:url settings:@{ AVFormatIDKey : @(kAudioFormatMPEG4AAC), AVSampleRateKey : @44100,
                                                                             AVNumberOfChannelsKey : @1, AVEncoderBitRateKey : @64000 } error:NULL];
    AVAudioPCMBuffer *voice = [[AVAudioPCMBuffer alloc] initWithPCMFormat:file.processingFormat frameCapacity:frames];
    REQUIRE(file && voice);
    voice.frameLength = frames;
    for (uint32_t i = 0; i < frames; i++) voice.floatChannelData[0][i] = speech(speech_at + i);
    REQUIRE([file writeFromBuffer:voice error:NULL]);
    speech_at += frames;
}

static CGContextRef canvas(int w, int h) {
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef ctx = CGBitmapContextCreate(NULL, w, h, 8, w * 4, space, (CGBitmapInfo)kCGImageAlphaPremultipliedLast);
    CGColorSpaceRelease(space);
    return ctx;
}

static NSData *encoded(CGContextRef ctx, UTType *type, NSDictionary *properties) {
    CGImageRef image = CGBitmapContextCreateImage(ctx);
    NSMutableData *data = [NSMutableData data];
    CGImageDestinationRef out = CGImageDestinationCreateWithData((__bridge CFMutableDataRef)data, (__bridge CFStringRef)type.identifier, 1, NULL);
    CGImageDestinationAddImage(out, image, (__bridge CFDictionaryRef)properties);
    REQUIRE(CGImageDestinationFinalize(out));
    CFRelease(out);
    CGImageRelease(image);
    CGContextRelease(ctx);
    return data;
}

static NSData *picture(int w, int h) { // Red, green and blue thirds from left to right.
    CGContextRef ctx = canvas(w, h);
    for (int i = 0; i < 3; i++) {
        CGContextSetRGBFillColor(ctx, i == 0, i == 1, i == 2, 1);
        CGContextFillRect(ctx, CGRectMake(i * w / 3.0, 0, w / 3.0 + 1, h));
    }
    return encoded(ctx, UTTypePNG, nil);
}

static void write_video(NSString *path) {
    AVAssetWriter *writer = [AVAssetWriter assetWriterWithURL:[NSURL fileURLWithPath:path] fileType:AVFileTypeQuickTimeMovie error:NULL];
    AVAssetWriterInput *input = [AVAssetWriterInput assetWriterInputWithMediaType:AVMediaTypeVideo outputSettings:@{
        AVVideoCodecKey : AVVideoCodecTypeH264, AVVideoWidthKey : @160, AVVideoHeightKey : @120 }];
    AVAssetWriterInputPixelBufferAdaptor *frames = [AVAssetWriterInputPixelBufferAdaptor assetWriterInputPixelBufferAdaptorWithAssetWriterInput:input
                                                                                                                    sourcePixelBufferAttributes:nil];
    [writer addInput:input];
    REQUIRE([writer startWriting]);
    [writer startSessionAtSourceTime:kCMTimeZero];
    for (int i = 0; i < 10; i++) {
        CVPixelBufferRef frame;
        REQUIRE(CVPixelBufferCreate(NULL, 160, 120, kCVPixelFormatType_32BGRA, NULL, &frame) == kCVReturnSuccess);
        while (!input.readyForMoreMediaData) usleep(1000);
        REQUIRE([frames appendPixelBuffer:frame withPresentationTime:CMTimeMake(i, 10)]);
        CVPixelBufferRelease(frame);
    }
    [input markAsFinished];
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    [writer finishWritingWithCompletionHandler:^{ dispatch_semaphore_signal(done); }];
    dispatch_semaphore_wait(done, DISPATCH_TIME_FOREVER);
    REQUIRE(writer.status == AVAssetWriterStatusCompleted);
}

static void test_hidden(void) {
    REQUIRE(pick_from(@"", nil, NO) == CLIP_UNAVAILABLE && wblood_ui_face_pick(BYTES(home)) == CLIP_UNAVAILABLE);
    REQUIRE(show(@"") == CLIP_UNAVAILABLE && export_as(@"", @"", nil) == CLIP_UNAVAILABLE);
    REQUIRE(wblood_ui_clip_paste(BYTES(home), BYTES(@"board"), BYTES(@"Pasted"), key_out, KEY_LEN, title_out, sizeof title_out) == CLIP_UNAVAILABLE);
    REQUIRE(wblood_ui_mic_access() == 3 && wblood_ui_voice_start(BYTES(home)) == CLIP_UNAVAILABLE);
    wblood_ui_mic_ask();
    REQUIRE(panels == 0 && asks == 0 && shown == 0);
    // An empty home is the person's real archive, which a hidden run may not touch.
    REQUIRE(open_store(BYTES(@"")) == -1);
}

static void test_sweep(void) {
    REQUIRE([files createDirectoryAtPath:clips withIntermediateDirectories:NO attributes:@{ NSFilePosixPermissions : @0700 } error:NULL]);
    NSString *hex = [@"" stringByPaddingToLength:32 withString:@"ab" startingAtIndex:0];
    NSString *old = [NSString stringWithFormat:@".%@.m4a", hex], *kept = [hex stringByAppendingString:@".m4a"], *fresh = [NSString stringWithFormat:@".%@.pdf", hex];
    for (NSString *name in @[ old, kept, fresh, @".notes", @".face.rgba" ]) [NSData.data writeToFile:in_clips(name) atomically:NO];
    for (NSString *name in @[ old, kept, @".notes", @".face.rgba" ]) // WhatsBlood 0.2 used the last name for a face draft.
        REQUIRE([files setAttributes:@{ NSFileModificationDate : [NSDate dateWithTimeIntervalSinceNow:-2 * 86400] } ofItemAtPath:in_clips(name) error:NULL]);
    close(open_store(BYTES(home)));
    REQUIRE([[NSSet setWithArray:stored()] isEqualToSet:[NSSet setWithArray:@[ kept, fresh, @".notes" ]]]);
    REQUIRE([files removeItemAtPath:clips error:NULL]);
}

static void test_store(void) {
    NSString *file = fixture(@"plain.txt", bytes_of(@"hello"));
    REQUIRE(pick_from(@"relative", file, NO) == CLIP_STORAGE && pick_from(in_root(@"none"), file, NO) == CLIP_STORAGE);
    REQUIRE(wblood_ui_clip_pick((const uint8_t *)"/tmp\0x", 6, 0, key_out, KEY_LEN, title_out, sizeof title_out) == CLIP_STORAGE);
    REQUIRE([files createSymbolicLinkAtPath:in_root(@"link") withDestinationPath:home error:NULL]);
    REQUIRE(pick_from(in_root(@"link"), file, NO) == CLIP_STORAGE);
    chmod(home.fileSystemRepresentation, 0777);
    REQUIRE(pick(file) == CLIP_STORAGE);
    chmod(home.fileSystemRepresentation, 0700);
    NSString *elsewhere = in_root(@"elsewhere");
    REQUIRE([files createDirectoryAtPath:elsewhere withIntermediateDirectories:NO attributes:nil error:NULL]);
    REQUIRE([files createSymbolicLinkAtPath:clips withDestinationPath:elsewhere error:NULL]);
    REQUIRE(pick(file) == CLIP_STORAGE && [files contentsOfDirectoryAtPath:elsewhere error:NULL].count == 0);
    REQUIRE([files removeItemAtPath:clips error:NULL]);
    mkdir(clips.fileSystemRepresentation, 0755);
    REQUIRE(pick(file) == CLIP_STORAGE);
    REQUIRE([files removeItemAtPath:clips error:NULL]);
    REQUIRE(panels == 0);
}

static void test_pick(void) {
    REQUIRE(pick(nil) == CLIP_CANCELLED && !key_out[0] && !title_out[0] && stored().count == 0 && offered == nil);
    NSData *data = bytes_of(@"%PDF-1.4 sample");
    NSString *source = fixture(@"Re\u0301sume\u0301 \u202Efdp.exe\n.PDF", data);
    chmod(source.fileSystemRepresentation, 0755);
    REQUIRE(setxattr(source.fileSystemRepresentation, "com.apple.quarantine", "0081;0;Test;", 12, 0, 0) == 0);
    REQUIRE(setxattr(source.fileSystemRepresentation, "local.whatsblood.private", "x", 1, 0, 0) == 0);
    REQUIRE(pick(source) == CLIP_OK);
    REQUIRE(is_key(key_out, KEY_LEN) && [title_now() isEqualToString:@"📎 Résumé fdp.exe.PDF"]);
    NSString *made = in_clips([key_now() stringByAppendingString:@".pdf"]);
    struct stat st;
    REQUIRE([stored() isEqualToArray:@[ made.lastPathComponent ]] && [[NSData dataWithContentsOfFile:made] isEqualToData:data]);
    REQUIRE(lstat(made.fileSystemRepresentation, &st) == 0 && (st.st_mode & 07777) == 0600);
    REQUIRE(getxattr(made.fileSystemRepresentation, "com.apple.quarantine", NULL, 0, 0, 0) > 0);
    REQUIRE(getxattr(made.fileSystemRepresentation, "local.whatsblood.private", NULL, 0, 0, 0) < 0);
    REQUIRE([path_for(key_now()) isEqualToString:made]);
    REQUIRE([[NSData dataWithContentsOfFile:source] isEqualToData:data]);
    REQUIRE(discard(key_now()) && stored().count == 0 && !discard(key_now()) && [files fileExistsAtPath:source]);

    REQUIRE([files createSymbolicLinkAtPath:in_root(@"alias.pdf") withDestinationPath:source error:NULL]);
    REQUIRE(pick(in_root(@"alias.pdf")) == CLIP_NOT_A_FILE);
    REQUIRE([files createDirectoryAtPath:in_root(@"Tool.app") withIntermediateDirectories:NO attributes:nil error:NULL]);
    REQUIRE(pick(in_root(@"Tool.app")) == CLIP_NOT_A_FILE);
    REQUIRE(mkfifo(in_root(@"pipe").fileSystemRepresentation, 0600) == 0 && pick(in_root(@"pipe")) == CLIP_NOT_A_FILE);
    REQUIRE(pick(in_root(@"gone.txt")) == CLIP_MISSING);
    NSString *huge = fixture(@"huge.mov", NSData.data);
    REQUIRE(truncate(huge.fileSystemRepresentation, kMaxBytes + 1) == 0 && pick(huge) == CLIP_TOO_LARGE);
    // Fails halfway: the download mark is longer than any real one. The unfinished copy goes too.
    NSString *marked = fixture(@"marked.txt", data);
    char mark[2000];
    memset(mark, 'x', sizeof mark);
    REQUIRE(setxattr(marked.fileSystemRepresentation, "com.apple.quarantine", mark, sizeof mark, 0, 0) == 0 && pick(marked) == CLIP_STORAGE);
    REQUIRE(!key_out[0] && stored().count == 0);
    [files removeItemAtPath:huge error:NULL];

    REQUIRE(pick_from(home, fixture(@"beach.png", picture(60, 40)), YES) == CLIP_OK);
    REQUIRE([offered isEqualToArray:(@[ UTTypeImage, UTTypeMovie ])] && [title_now() isEqualToString:@"📷 beach.png"]);
    REQUIRE(discard(key_now()));
    NSString *longName = [[@"" stringByPaddingToLength:80 withString:@"👍🏽" startingAtIndex:0] stringByAppendingString:@".a b"];
    REQUIRE(pick(fixture(longName, data)) == CLIP_OK && [title_now() hasSuffix:@".a b"]);
    REQUIRE([stored().firstObject hasSuffix:@".bin"] && discard(key_now()));
}

// Every board is a private pasteboard of this process, as native.m makes. The clipboard is never used.
static NSPasteboard *board_of(NSArray<id<NSPasteboardWriting>> *objects, NSData *data, NSPasteboardType type) {
    NSPasteboard *pb = [NSPasteboard pasteboardWithUniqueName];
    [pb clearContents];
    if (objects) REQUIRE([pb writeObjects:objects]);
    if (data) REQUIRE([pb setData:data forType:type]);
    return pb;
}

static uint64_t paste_named(NSString *board, NSString *name) {
    memset(key_out, 0, sizeof key_out);
    memset(title_out, 0, sizeof title_out);
    return wblood_ui_clip_paste(BYTES(home), BYTES(board), BYTES(name), key_out, KEY_LEN, title_out, sizeof title_out);
}

static uint64_t paste(NSPasteboard *pb, NSString *name) {
    uint64_t code = paste_named(pb.name, name);
    [pb releaseGlobally];
    return code;
}

static void test_paste(void) {
    int before = panels;
    // Only a board native.m made: never the clipboard, the drag pasteboard or nothing at all.
    for (NSString *shared in @[ NSPasteboardNameGeneral, NSPasteboardNameDrag, NSPasteboardNameFind, @"" ]) REQUIRE(paste_named(shared, @"x") == CLIP_MISSING);
    REQUIRE(paste(board_of(nil, nil, nil), @"Imagem colada") == CLIP_MISSING && stored().count == 0);

    // One file is copied exactly as a picked one: private, with its download mark and a clean name.
    NSData *data = bytes_of(@"%PDF-1.4 sample");
    NSString *source = fixture(@"Relatório ‮fdp.pdf", data);
    REQUIRE(setxattr(source.fileSystemRepresentation, "com.apple.quarantine", "0081;0;Test;", 12, 0, 0) == 0);
    REQUIRE(paste(board_of(@[ [NSURL fileURLWithPath:source] ], nil, nil), @"Imagem colada") == CLIP_OK);
    REQUIRE(is_key(key_out, KEY_LEN) && [title_now() isEqualToString:@"📎 Relatório fdp.pdf"]);
    NSString *made = in_clips([key_now() stringByAppendingString:@".pdf"]);
    struct stat st;
    REQUIRE([stored() isEqualToArray:@[ made.lastPathComponent ]] && [[NSData dataWithContentsOfFile:made] isEqualToData:data]);
    REQUIRE(lstat(made.fileSystemRepresentation, &st) == 0 && (st.st_mode & 07777) == 0600 && st.st_nlink == 1);
    REQUIRE(getxattr(made.fileSystemRepresentation, "com.apple.quarantine", NULL, 0, 0, 0) > 0);
    REQUIRE(discard(key_now()) && stored().count == 0 && [files fileExistsAtPath:source]);

    // Anything but one regular file stores nothing.
    NSString *other = fixture(@"other.txt", bytes_of(@"b"));
    REQUIRE(paste(board_of(@[ [NSURL fileURLWithPath:source], [NSURL fileURLWithPath:other] ], nil, nil), @"x") == CLIP_MANY);
    REQUIRE([files createSymbolicLinkAtPath:in_root(@"pasted-alias.pdf") withDestinationPath:source error:NULL]);
    REQUIRE(paste(board_of(@[ [NSURL fileURLWithPath:in_root(@"pasted-alias.pdf")] ], nil, nil), @"x") == CLIP_NOT_A_FILE);
    REQUIRE([files createDirectoryAtPath:in_root(@"Pasted.app") withIntermediateDirectories:NO attributes:nil error:NULL]);
    REQUIRE(paste(board_of(@[ [NSURL fileURLWithPath:in_root(@"Pasted.app")] ], nil, nil), @"x") == CLIP_NOT_A_FILE);
    REQUIRE(paste(board_of(@[ [NSURL fileURLWithPath:in_root(@"gone.pdf")] ], nil, nil), @"x") == CLIP_MISSING);
    REQUIRE(stored().count == 0);

    // A picture is named by the caller, keeps a compact form as it came and turns TIFF into PNG.
    NSData *png = picture(60, 40);
    REQUIRE(paste(board_of(nil, png, NSPasteboardTypePNG), @"Imagem colada") == CLIP_OK);
    REQUIRE([title_now() isEqualToString:@"📷 Imagem colada.png"]);
    REQUIRE([[NSData dataWithContentsOfFile:in_clips([key_now() stringByAppendingString:@".png"])] isEqualToData:png] && discard(key_now()));
    NSData *tiff = [[NSBitmapImageRep alloc] initWithData:png].TIFFRepresentation;
    REQUIRE(tiff.length > 0 && paste(board_of(nil, tiff, NSPasteboardTypeTIFF), @"Line\nbreak/and:colon") == CLIP_OK);
    REQUIRE([title_now() isEqualToString:@"📷 Linebreak-and-colon.png"]);
    NSData *converted = [NSData dataWithContentsOfFile:in_clips([key_now() stringByAppendingString:@".png"])];
    REQUIRE(converted.length > 8 && !memcmp(converted.bytes, "\x89PNG", 4));
    NSBitmapImageRep *pixels = [NSBitmapImageRep imageRepWithData:converted];
    REQUIRE(pixels.pixelsWide == 60 && pixels.pixelsHigh == 40 && discard(key_now()));
    REQUIRE(paste(board_of(nil, bytes_of(@"not a picture"), NSPasteboardTypeTIFF), @"x") == CLIP_UNSUPPORTED);
    REQUIRE(paste(board_of(nil, bytes_of(@"not a picture"), NSPasteboardTypePNG), @"x") == CLIP_UNSUPPORTED);
    REQUIRE(paste(board_of(nil, png, UTTypeJPEG.identifier), @"x") == CLIP_UNSUPPORTED);
    REQUIRE(paste(board_of(nil, png, NSPasteboardTypePNG), @"") == CLIP_OK && [title_now() isEqualToString:@"📷 WhatsBlood.png"] && discard(key_now()));
    for (NSString *name in stored()) REQUIRE(![name hasPrefix:@"."]);
    REQUIRE(stored().count == 0 && panels == before && shown == 0);
}

static void test_keys(void) {
    REQUIRE(pick(fixture(@"plain.txt", bytes_of(@"hello"))) == CLIP_OK);
    NSString *key = key_now(), *file = in_clips([key stringByAppendingString:@".txt"]);
    NSString *outside = in_root(@"home/whatsblood.sqlite");
    [bytes_of(@"archive") writeToFile:outside atomically:NO];
    [NSData.data writeToFile:in_clips(@"notes.txt") atomically:NO];
    for (NSString *bad in @[ @"", @"..", @"../whatsblood.sqlite", @"notes", key.uppercaseString, [key substringToIndex:31], [key stringByAppendingString:@"a"],
                             [key stringByAppendingString:@".txt"], [@"/" stringByAppendingString:[key substringFromIndex:1]],
                             [@"" stringByPaddingToLength:32 withString:@"*" startingAtIndex:0], [@"" stringByPaddingToLength:32 withString:@"0" startingAtIndex:0] ]) {
        REQUIRE(!discard(bad) && path_for(bad).length == 0 && show(bad) == CLIP_MISSING && export_as(bad, @"x", in_root(@"out")) == CLIP_MISSING);
    }
    REQUIRE([files fileExistsAtPath:outside] && stored().count == 2 && ![files fileExistsAtPath:in_root(@"out")] && shown == 0);

    // Two files with one stem are ambiguous, and links are not ours.
    NSString *twin = in_clips([key stringByAppendingString:@".pdf"]);
    [NSData.data writeToFile:twin atomically:NO];
    REQUIRE(path_for(key).length == 0 && !discard(key));
    REQUIRE([files removeItemAtPath:twin error:NULL] && path_for(key).length > 0);
    REQUIRE(link(file.fileSystemRepresentation, in_root(@"hard").fileSystemRepresentation) == 0 && path_for(key).length == 0);
    REQUIRE([files removeItemAtPath:in_root(@"hard") error:NULL] && [files removeItemAtPath:file error:NULL]);
    REQUIRE([files createSymbolicLinkAtPath:file withDestinationPath:outside error:NULL]);
    REQUIRE(path_for(key).length == 0 && show(key) == CLIP_MISSING && export_as(key, @"x", in_root(@"out")) == CLIP_MISSING);
    REQUIRE(discard(key) && [[NSData dataWithContentsOfFile:outside] isEqualToData:bytes_of(@"archive")]);
    [files removeItemAtPath:in_clips(@"notes.txt") error:NULL];
}

static void test_export(void) {
    NSData *data = bytes_of(@"a,b\n1,2\n");
    NSString *source = fixture(@"Budget.csv", data), *out = in_root(@"Copy.csv");
    REQUIRE(setxattr(source.fileSystemRepresentation, "com.apple.quarantine", "0081;0;Test;", 12, 0, 0) == 0);
    REQUIRE(pick(source) == CLIP_OK);
    NSString *key = key_now();
    REQUIRE(export_as(key, title_now(), nil) == CLIP_CANCELLED && [suggested isEqualToString:@"Budget.csv"]);
    REQUIRE(!suggestedFolder);
    wblood_ui_media_options(1,0);
    REQUIRE(export_as(key, title_now(), nil)==CLIP_CANCELLED && suggestedFolder);
    REQUIRE([suggestedFolder isEqual:[[files URLsForDirectory:NSDownloadsDirectory inDomains:NSUserDomainMask] firstObject]]);
    wblood_ui_media_options(0,0);
    REQUIRE(export_as(key, title_now(), out) == CLIP_OK && [[NSData dataWithContentsOfFile:out] isEqualToData:data]);
    REQUIRE(getxattr(out.fileSystemRepresentation, "com.apple.quarantine", NULL, 0, 0, 0) > 0);
    REQUIRE(export_as(key, @"x", in_root(@"none/Copy.csv")) == CLIP_STORAGE && path_for(key).length > 0);
    REQUIRE([export_name(@"📎 ../../.ssh/config", @"csv") isEqualToString:@"-..-.ssh-config.csv"]);
    REQUIRE([export_name(@"📎 run.command", @"bin") isEqualToString:@"run.command.bin"]);
    REQUIRE([export_name(@"", @"pdf") isEqualToString:@"WhatsBlood.pdf"] && [export_name(@"🎙 0:14", @"m4a") isEqualToString:@"WhatsBlood 0-14.m4a"]);
    REQUIRE(discard(key));
}

static void test_voice(void) {
    uint64_t take[3], ms = 0;
    access_now = AVAuthorizationStatusDenied;
    REQUIRE(wblood_ui_mic_access() == 2 && wblood_ui_voice_start(BYTES(home)) == CLIP_MICROPHONE);
    wblood_ui_mic_ask();
    REQUIRE(asks == 0);
    access_now = AVAuthorizationStatusNotDetermined;
    REQUIRE(wblood_ui_mic_access() == 0 && wblood_ui_voice_start(BYTES(home)) == CLIP_MICROPHONE && asks == 0);
    wblood_ui_mic_ask();
    wblood_ui_mic_ask();
    REQUIRE(asks == 1);
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
    wblood_ui_mic_ask();
    REQUIRE(asks == 2);

    access_now = AVAuthorizationStatusAuthorized;
    REQUIRE(stop(&ms) == CLIP_MISSING);
    take_seconds = 2.4;
    REQUIRE(wblood_ui_voice_start(BYTES(home)) == CLIP_OK && wblood_ui_voice_start(BYTES(home)) == CLIP_BUSY);
    REQUIRE(stored().count == 1 && [stored().firstObject hasPrefix:@"."]);
    wblood_ui_voice_take(take, 3);
    REQUIRE(take[0] == 1 && take[1] == 2400 && take[2] == 500);
    REQUIRE(stop(&ms) == CLIP_OK && ms > 2300 && ms < 2600 && [title_now() isEqualToString:@"🎙 0:02"]);
    NSString *path = path_for(key_now());
    struct stat st;
    REQUIRE([path hasSuffix:@".m4a"] && stat(path.fileSystemRepresentation, &st) == 0 && (st.st_mode & 07777) == 0600 && stored().count == 1);
    REQUIRE([[AVAudioPlayer alloc] initWithContentsOfURL:[NSURL fileURLWithPath:path] error:NULL].duration > 2.3);
    wblood_ui_voice_take(take, 3);
    REQUIRE(!take[0] && !take[1] && !take[2]);
    wblood_ui_voice_cancel(); // Nothing is in progress, so the finished take stays.
    REQUIRE(path_for(key_now()).length > 0 && discard(key_now()));

    take_seconds = 0.5;
    REQUIRE(wblood_ui_voice_start(BYTES(home)) == CLIP_OK && stop(&ms) == CLIP_SHORT && ms == 0 && !key_out[0] && stored().count == 0);
    take_seconds = 3;
    REQUIRE(wblood_ui_voice_start(BYTES(home)) == CLIP_OK);
    wblood_ui_voice_cancel();
    REQUIRE(stored().count == 0);
    // The time limit ends a take without a stop. It keeps its length and can still be saved.
    REQUIRE(wblood_ui_voice_start(BYTES(home)) == CLIP_OK);
    wblood_ui_voice_take(take, 3);
    [(FakeRecorder *)g_take stop];
    wblood_ui_voice_take(take, 3);
    REQUIRE(!take[0] && take[1] == 3000 && stop(&ms) == CLIP_OK && discard(key_now()));
    recorder_works = NO;
    REQUIRE(wblood_ui_voice_start(BYTES(home)) == CLIP_MICROPHONE && stored().count == 0 && !g_take);
    recorder_works = YES;
}

static NSString *steps(NSString *name, double seconds, const float levels[4]) {
    write_steps([NSURL fileURLWithPath:in_root(name)], seconds, levels);
    REQUIRE(pick(in_root(name)) == CLIP_OK);
    return key_now();
}
static void ask_wave(NSString *key) { wblood_ui_wave_request(BYTES(home), BYTES(key)); }
static BOOL wave_working(void) {
    os_unfair_lock_lock(&g_wave_lock);
    BOOL working = g_wave_working;
    os_unfair_lock_unlock(&g_wave_lock);
    return working;
}
static void wave_settles(void) {
    for (int i = 0; i < 10000 && wave_working(); i++) usleep(1000);
    REQUIRE(!wave_working());
}
static void hold_wave(NSString *key, int read) {
    wave_opens = wave_reads = 0;
    wave_hold = read;
    ask_wave(key);
    for (int i = 0; i < 10000 && wave_reads < read; i++) usleep(1000);
    REQUIRE(wave_reads == read);
}
static BOOL wave_is(const float levels[4]) {
    float bars[WAVE_BARS];
    if (wblood_ui_wave_take(bars, WAVE_BARS) != WAVE_BARS) return NO;
    // A bar beside a step also holds a little of the other side.
    for (int i = 0; i < WAVE_BARS; i++) if (i % 13 && i % 13 != 12 && fabsf(bars[i] - levels[i / 13]) > 0.02f) return NO;
    return *bars >= 0 && wblood_ui_wave_take(bars, WAVE_BARS) == 0;
}

static void test_wave(void) {
    float bars[WAVE_BARS];
    const float rising[4] = { 0.1f, 0.2f, 0, 0.4f }, falling[4] = { 0.6f, 0.3f, 0.15f, 0 }, silent[4] = { 0 };
    const float rising_shares[4] = { 0.25f, 0.5f, 0, 1 }, falling_shares[4] = { 1, 0.5f, 0.25f, 0 };
    NSString *up = steps(@"up.m4a", 8, rising), *down = steps(@"down.m4a", 1.2, falling), *quiet = steps(@"quiet.m4a", 1, silent);
    REQUIRE(wblood_ui_wave_take(bars, WAVE_BARS) == 0);
    main_opens = 0;
    ask_wave(up);
    wave_settles();
    REQUIRE(wblood_ui_wave_take(bars, WAVE_BARS - 1) == 0 && wave_is(rising_shares));
    ask_wave(down);
    wave_settles();
    REQUIRE(wave_is(falling_shares));
    ask_wave(quiet);
    wave_settles();
    REQUIRE(wave_is(silent));

    // Nothing to show for a clip that is missing, damaged or not sound, nor what the one before it left.
    NSData *whole = [NSData dataWithContentsOfFile:path_for(up)];
    NSMutableArray *bad = [@[ @"../up", [up substringToIndex:31], [@"" stringByPaddingToLength:32 withString:@"0" startingAtIndex:0] ] mutableCopy];
    for (NSData *data in @[ NSData.data, bytes_of(@"no sound"), [whole subdataWithRange:NSMakeRange(0, whole.length / 2)] ]) {
        REQUIRE(pick(fixture(@"broken.m4a", data)) == CLIP_OK);
        [bad addObject:key_now()];
    }
    for (NSString *key in bad) {
        ask_wave(up);
        wave_settles();
        ask_wave(key);
        wave_settles();
        REQUIRE(wblood_ui_wave_take(bars, WAVE_BARS) == 0);
    }

    // An empty key drops a finished result, and stops one in progress at its next read.
    ask_wave(up);
    wave_settles();
    ask_wave(@"");
    REQUIRE(wblood_ui_wave_take(bars, WAVE_BARS) == 0);
    for (int i = 0; i < WAVE_BARS; i++) REQUIRE(g_wave[i] == 0);
    for (int read = 1; read <= WAVE_BARS; read += WAVE_BARS - 1) { // `up` takes one read a bar, so also in the last one.
        hold_wave(up, read);
        REQUIRE(wblood_ui_wave_take(bars, WAVE_BARS) == 0);
        ask_wave(@"");
        wave_hold = 0;
        wave_settles();
        REQUIRE(wave_reads == read && wblood_ui_wave_take(bars, WAVE_BARS) == 0);
    }

    // Many requests at once: only the one in progress and the last one ever open a file.
    hold_wave(up, 1);
    for (int i = 0; i < 200; i++) ask_wave(i % 2 ? down : up);
    wave_hold = 0;
    wave_settles();
    REQUIRE(wave_opens == 2 && wave_is(falling_shares) && main_opens == 0);
    for (NSString *key in [@[ up, down, quiet ] arrayByAddingObjectsFromArray:[bad subarrayWithRange:NSMakeRange(3, 3)]]) REQUIRE(discard(key));
}

// MARK: Thumbnails

static NSData *document(int pages) { // US Letter pages, red along the top.
    NSMutableData *data = [NSMutableData data];
    CGDataConsumerRef out = CGDataConsumerCreateWithCFData((__bridge CFMutableDataRef)data);
    CGRect box = CGRectMake(0, 0, 612, 792);
    CGContextRef pdf = CGPDFContextCreate(out, &box, NULL);
    for (int i = 0; i < pages; i++) {
        CGPDFContextBeginPage(pdf, NULL);
        CGContextSetRGBFillColor(pdf, 1, 0, 0, 1);
        CGContextFillRect(pdf, CGRectMake(0, 692, 612, 100));
        CGPDFContextEndPage(pdf);
    }
    CGPDFContextClose(pdf);
    CGContextRelease(pdf);
    CGDataConsumerRelease(out);
    return data;
}

static NSString *stored_key(NSString *name, NSData *data) {
    REQUIRE(pick(fixture(name, data)) == CLIP_OK);
    return key_now();
}

static uint64_t ask_thumb(NSString *key) { return wblood_ui_thumb_request(BYTES(home), BYTES(key), 480); }

static BOOL thumb_waits(void) {
    for (int i = 0; i < 2000 && !wblood_ui_thumb_ready(); i++) usleep(5000);
    return wblood_ui_thumb_ready() > 0;
}

// Takes the one finished thumbnail, which has to be `key`'s.
static uint64_t take_thumb(NSString *key, uint64_t info[6], NSMutableData *rgba) {
    uint8_t got[KEY_LEN];
    REQUIRE(thumb_waits());
    uint64_t n = wblood_ui_thumb_take(got, KEY_LEN, info, 6, rgba.mutableBytes, rgba.length);
    REQUIRE(n != UINT64_MAX && memcmp(got, key.UTF8String, KEY_LEN) == 0);
    return n;
}

static void test_thumbs(void) {
    NSMutableData *rgba = [NSMutableData dataWithLength:480 * 480 * 4];
    const uint8_t *px = rgba.bytes;
    uint64_t info[6];
    uint8_t got[KEY_LEN];
    NSUInteger files = stored().count;
    REQUIRE(wblood_ui_thumb_ready() == 0 && wblood_ui_thumb_take(got, KEY_LEN, info, 6, rgba.mutableBytes, rgba.length) == UINT64_MAX);

    // A large photo is made small off the main thread, upright, with its own colours and proportions.
    NSString *wide = stored_key(@"wide.png", picture(1800, 900));
    REQUIRE(ask_thumb(wide) == 1 && ask_thumb(wide) == 1);
    REQUIRE(take_thumb(wide, info, rgba) == 480 * 240 * 4);
    REQUIRE(info[0] == THUMB_READY && info[1] == THUMB_KIND_PHOTO && info[2] == 480 && info[3] == 240);
    REQUIRE(px[0] > 200 && px[1] < 40 && px[2] < 40 && px[3] == 255);
    REQUIRE(px[479 * 4 + 2] > 200 && px[479 * 4] < 40);
    // Asking twice made one.
    usleep(100000);
    REQUIRE(wblood_ui_thumb_ready() == 0);

    // A small one is never made larger.
    NSString *small = stored_key(@"small.jpg", picture(90, 60));
    REQUIRE(ask_thumb(small) == 1 && take_thumb(small, info, rgba) == 90 * 60 * 4 && info[2] == 90 && info[3] == 60);

    // A video gives a frame and its length. The file may only point at itself.
    NSString *thumbnailMovie = in_root(@"thumbnail.mov");
    write_video(thumbnailMovie);
    REQUIRE(pick(thumbnailMovie) == CLIP_OK);
    NSString *video = key_now();
    REQUIRE(ask_thumb(video) == 1 && take_thumb(video, info, rgba) == 160 * 120 * 4);
    REQUIRE(info[0] == THUMB_READY && info[1] == THUMB_KIND_VIDEO && info[2] == 160 && info[3] == 120);
    REQUIRE(info[4] >= 800 && info[4] <= 1200);

    // A PDF gives its first page on white and how many pages there are.
    NSString *pdf = stored_key(@"Plan.pdf", document(3));
    REQUIRE(ask_thumb(pdf) == 1 && take_thumb(pdf, info, rgba) == info[2] * info[3] * 4);
    REQUIRE(info[0] == THUMB_READY && info[1] == THUMB_KIND_PDF && info[3] == 480 && info[2] >= 370 && info[2] <= 371 && info[5] == 3);
    REQUIRE(px[0] > 200 && px[1] < 40 && px[3] == 255);
    size_t last = (info[3] - 1) * info[2] * 4;
    REQUIRE(px[last] == 255 && px[last + 1] == 255 && px[last + 2] == 255 && px[last + 3] == 255);

    // Anything else, or a broken photo, has no picture, and a file that is gone says so.
    NSString *text = stored_key(@"notes.txt", bytes_of(@"Hello"));
    NSString *broken = stored_key(@"broken.png", bytes_of(@"not a picture at all"));
    REQUIRE(ask_thumb(text) == 1 && take_thumb(text, info, rgba) == 0 && info[0] == THUMB_PLAIN && info[1] == THUMB_KIND_NONE);
    REQUIRE(ask_thumb(broken) == 1 && take_thumb(broken, info, rgba) == 0 && info[0] == THUMB_PLAIN && info[1] == THUMB_KIND_PHOTO && !info[2]);
    NSString *gone = @"0123456789abcdef0123456789abcdef";
    REQUIRE(ask_thumb(gone) == 1 && take_thumb(gone, info, rgba) == 0 && info[0] == THUMB_MISSING);
    REQUIRE(wblood_ui_thumb_request(BYTES(home), BYTES(@"../clips"), 480) == 0);
    REQUIRE(wblood_ui_thumb_request(BYTES(home), BYTES(wide), 4096) == 0 && wblood_ui_thumb_request(BYTES(home), BYTES(wide), 8) == 0);

    // Pixels that don't fit the buffer are never written past it.
    REQUIRE(ask_thumb(wide) == 1 && thumb_waits());
    REQUIRE(wblood_ui_thumb_take(got, KEY_LEN, info, 6, rgba.mutableBytes, 1024) == 0 && info[0] == THUMB_PLAIN && info[2] == 0);

    // Only six wait at once, finished or not, until one is taken.
    NSMutableArray<NSString *> *many = [NSMutableArray array];
    for (int i = 0; i < 7; i++) [many addObject:stored_key([NSString stringWithFormat:@"many%d.png", i], picture(30 + i, 20))];
    for (int i = 0; i < 6; i++) REQUIRE(ask_thumb(many[i]) == 1);
    REQUIRE(ask_thumb(many[6]) == 0);
    REQUIRE(take_thumb(many[0], info, rgba) > 0 && ask_thumb(many[6]) == 1);
    for (int i = 1; i < 7; i++) REQUIRE(take_thumb(many[i], info, rgba) == (uint64_t)(30 + i) * 20 * 4);

    // Forgetting drops what waits and what is still being made.
    for (int i = 0; i < 3; i++) REQUIRE(ask_thumb(many[i]) == 1);
    wblood_ui_thumb_forget();
    usleep(300000);
    REQUIRE(wblood_ui_thumb_ready() == 0 && wblood_ui_thumb_take(got, KEY_LEN, info, 6, rgba.mutableBytes, rgba.length) == UINT64_MAX);
    for (int i = 0; i < 6; i++) REQUIRE(ask_thumb(many[i]) == 1);
    for (int i = 0; i < 6; i++) REQUIRE(take_thumb(many[i], info, rgba) > 0);

    // Nothing was written beside the stored files.
    REQUIRE(stored().count == files + 13);
    for (NSString *key in @[ wide, small, video, pdf, text, broken ]) REQUIRE(discard(key) == 1);
    for (NSString *key in many) REQUIRE(discard(key) == 1);
    REQUIRE(stored().count == files);
}

static uint64_t pause_take(uint64_t *ms) {
    memset(key_out, 0, sizeof key_out);
    memset(title_out, 0, sizeof title_out);
    return wblood_ui_take_pause(key_out, KEY_LEN, title_out, sizeof title_out, ms, 1);
}
// Asks again until the stretches are joined, as the app does once a turn.
static uint64_t joined(uint64_t (*ask)(uint64_t *), uint64_t *ms) {
    uint64_t code = ask(ms);
    REQUIRE(code == CLIP_BUSY && *ms == 0 && !key_out[0]);
    for (int i = 0; i < 5000 && code == CLIP_BUSY; i++) { usleep(1000); code = ask(ms); }
    return code;
}
static void start_speech(uint32_t frames) {
    speech_at = 0;
    speech_frames = frames;
    REQUIRE(wblood_ui_voice_start(BYTES(home)) == CLIP_OK && take_limit == 900);
}
static void resume_speech(uint32_t frames) {
    speech_frames = frames;
    REQUIRE(wblood_ui_take_resume() == CLIP_OK);
}
static BOOL take_is(uint64_t recording, uint64_t ms, uint64_t paused) {
    uint64_t take[4];
    wblood_ui_voice_take(take, 4);
    return take[0] == recording && take[1] == ms && take[2] == (recording ? 500 : 0) && take[3] == paused;
}
static NSString *g_take_path(void) { return in_clips([NSString stringWithFormat:@".%s.m4a", g_take_key]); }
static NSData *file_of(NSString *key) { return [NSData dataWithContentsOfFile:path_for(key)]; }

// The clip is `frames` of the voice from its start, in order, with nothing missing, added or repeated. Compared
// in short pieces, so one bad join can't hide in a long recording.
static BOOL is_speech(NSString *key, uint64_t frames) {
    AVAudioFile *file = [[AVAudioFile alloc] initForReading:[NSURL fileURLWithPath:path_for(key)] error:NULL];
    if ((uint64_t)file.length != frames) { fprintf(stderr, "%lld frames, not %llu\n", file.length, frames); return NO; }
    AVAudioPCMBuffer *piece = [[AVAudioPCMBuffer alloc] initWithPCMFormat:file.processingFormat frameCapacity:2205];
    for (uint64_t at = 0; at < frames; at += piece.frameLength) {
        double error = 0, power = 0;
        REQUIRE([file readIntoBuffer:piece error:NULL] && piece.frameLength);
        for (uint32_t i = 0; i < piece.frameLength; i++) {
            double want = speech(at + i), off = piece.floatChannelData[0][i] - want;
            error += off * off;
            power += want * want;
        }
        if (power < error * 30) { fprintf(stderr, "At frame %llu: %.1f dB\n", at, 10 * log10(power / error)); return NO; }
    }
    return YES;
}

static void test_pause(void) {
    uint64_t ms = 0;
    access_now = AVAuthorizationStatusAuthorized;
    take_seconds = 0.25;
    REQUIRE(pause_take(&ms) == CLIP_MISSING && wblood_ui_take_resume() == CLIP_MISSING && take_is(0, 0, 0));

    // The only stretch is the draft, as recorded. Only this window can find it.
    start_speech(66150);
    REQUIRE(take_is(1, 250, 0) && pause_take(&ms) == CLIP_OK && ms == 1500 && [title_now() isEqualToString:@"🎙 0:01"] && take_is(0, 1500, 1));
    NSString *first = key_now(), *raw = path_for(first);
    NSData *recorded = file_of(first);
    REQUIRE([raw isEqualToString:in_clips([NSString stringWithFormat:@".%@.m4a", first])] && stored().count == 1 && is_speech(first, 66150));
    REQUIRE(wblood_ui_voice_start(BYTES(home)) == CLIP_BUSY && pause_take(&ms) == CLIP_OK && [key_now() isEqualToString:first] && ms == 1500);
    // What was heard is what is sent.
    REQUIRE(stop(&ms) == CLIP_OK && ms == 1500 && [key_now() isEqualToString:first] && [file_of(first) isEqualToData:recorded]);
    struct stat st;
    REQUIRE([stored() isEqualToArray:@[ [first stringByAppendingString:@".m4a"] ]] && stat(path_for(first).fileSystemRepresentation, &st) == 0 && (st.st_mode & 07777) == 0600);
    REQUIRE(take_is(0, 0, 0) && pause_take(&ms) == CLIP_MISSING && discard(first));

    // Again and again, at lengths that fill no whole packet. Each draft has everything so far under a new key,
    // and the one before it can be played until then.
    uint32_t lengths[] = { 54553, 30011, 1500, 100001, 7 };
    uint64_t total = 0;
    NSString *last = nil;
    NSMutableSet *keys = [NSMutableSet set];
    for (int i = 0; i < 5; i++) {
        if (i) {
            resume_speech(lengths[i]);
            REQUIRE(fabs(take_limit - (900 - total / 44100.0)) < 0.001 && wblood_ui_take_resume() == CLIP_BUSY && is_speech(last, total));
            REQUIRE(take_is(1, total * 1000 / 44100 + 250, 0));
        } else start_speech(lengths[0]);
        total += lengths[i];
        REQUIRE((i ? joined(pause_take, &ms) : pause_take(&ms)) == CLIP_OK && ms == total * 1000 / 44100 && take_is(0, ms, 1));
        REQUIRE(is_speech(key_now(), total) && (!last || !path_for(last).length));
        last = key_now();
        [keys addObject:last];
        REQUIRE(stored().count == (NSUInteger)(i ? i + 2 : 1));
    }
    ask_wave(last);
    wave_settles();
    float bars[WAVE_BARS];
    REQUIRE(keys.count == 5 && wblood_ui_wave_take(bars, WAVE_BARS) == WAVE_BARS);
    NSData *heard = file_of(last);
    REQUIRE(stop(&ms) == CLIP_OK && [key_now() isEqualToString:last] && [file_of(last) isEqualToData:heard]);
    REQUIRE([stored() isEqualToArray:@[ [last stringByAppendingString:@".m4a"] ]] && discard(last));

    // Finished without another pause.
    start_speech(50000);
    REQUIRE(pause_take(&ms) == CLIP_OK);
    resume_speech(41234);
    REQUIRE(joined(stop, &ms) == CLIP_OK && ms == 91234 * 1000 / 44100 && is_speech(key_now(), 91234) && stored().count == 1 && discard(key_now()));

    // A resume that can't start takes nothing away.
    start_speech(50000);
    REQUIRE(pause_take(&ms) == CLIP_OK);
    first = key_now();
    recorded = file_of(first);
    recorder_works = NO;
    REQUIRE(wblood_ui_take_resume() == CLIP_MICROPHONE);
    recorder_works = YES;
    access_now = AVAuthorizationStatusDenied;
    REQUIRE(wblood_ui_take_resume() == CLIP_MICROPHONE);
    access_now = AVAuthorizationStatusAuthorized;
    chmod(clips.fileSystemRepresentation, 0500);
    REQUIRE(wblood_ui_take_resume() == CLIP_STORAGE);
    chmod(clips.fileSystemRepresentation, 0700);
    REQUIRE(stored().count == 1 && take_is(0, 1133, 1) && pause_take(&ms) == CLIP_OK && [key_now() isEqualToString:first] && [file_of(first) isEqualToData:recorded]);
    // Neither does one that heard nothing.
    take_seconds = 0;
    resume_speech(0);
    REQUIRE(pause_take(&ms) == CLIP_OK && [key_now() isEqualToString:first] && stored().count == 1);
    take_seconds = 0.25;
    // Nor a full disk. The sound waits for the next try.
    resume_speech(30000);
    REQUIRE(take_is(1, 1383, 0));
    speech_frames = 30000;
    [(FakeRecorder *)g_take stop];
    REQUIRE(take_is(0, 1383, 0));
    chmod(clips.fileSystemRepresentation, 0500);
    REQUIRE(pause_take(&ms) == CLIP_STORAGE && stop(&ms) == CLIP_STORAGE && ms == 0 && take_is(0, 1814, 1));
    chmod(clips.fileSystemRepresentation, 0700);
    REQUIRE([file_of(first) isEqualToData:recorded] && joined(pause_take, &ms) == CLIP_OK && is_speech(key_now(), 80000));
    // Nor one that fails half way, here at a stretch that can't be read.
    resume_speech(20000);
    REQUIRE(pause_take(&ms) == CLIP_BUSY);
    while (pause_take(&ms) == CLIP_BUSY) usleep(1000);
    last = key_now();
    resume_speech(20000);
    NSString *middle = in_clips([NSString stringWithFormat:@".%@.m4a", g_stretches[1]]);
    NSData *whole_middle = [NSData dataWithContentsOfFile:middle];
    REQUIRE(truncate(middle.fileSystemRepresentation, (off_t)whole_middle.length / 3) == 0);
    REQUIRE(joined(pause_take, &ms) == CLIP_STORAGE && is_speech(last, 100000) && take_is(0, 2721, 1));
    REQUIRE([whole_middle writeToFile:middle atomically:NO] && joined(stop, &ms) == CLIP_OK && is_speech(key_now(), 120000) && stored().count == 1 && discard(key_now()));

    // A stretch that can't be read is lost, which is said once if it was long. The rest can still be sent.
    start_speech(50000);
    REQUIRE(pause_take(&ms) == CLIP_OK);
    first = key_now();
    for (int seconds = 0; seconds < 3; seconds += 2) {
        take_seconds = seconds;
        resume_speech(30000);
        REQUIRE(take_is(1, 1133 + (uint64_t)seconds * 1000, 0));
        [(FakeRecorder *)g_take stop];
        REQUIRE(truncate(g_take_path().fileSystemRepresentation, 500) == 0);
        REQUIRE(!seconds || (pause_take(&ms) == CLIP_STORAGE && ms == 0 && take_is(0, 1133, 1)));
        REQUIRE(pause_take(&ms) == CLIP_OK && ms == 1133 && [key_now() isEqualToString:first] && stored().count == 1);
    }
    take_seconds = 0.25;
    // One that lost its end, as when the disk fills up, keeps the rest. macOS still says it is whole.
    speech_at = 50000;
    resume_speech(100000);
    [(FakeRecorder *)g_take stop];
    NSString *cut = g_take_path();
    REQUIRE(truncate(cut.fileSystemRepresentation, (off_t)[NSData dataWithContentsOfFile:cut].length - 2000) == 0);
    REQUIRE([[AVAudioFile alloc] initForReading:[NSURL fileURLWithPath:cut] error:NULL].length == 100000);
    REQUIRE(joined(pause_take, &ms) == CLIP_OK && g_done > 100000 && g_done < 150000 && ms == g_done * 1000 / 44100 && is_speech(key_now(), g_done));
    wblood_ui_voice_cancel();
    start_speech(50000);
    REQUIRE(pause_take(&ms) == CLIP_OK);
    first = key_now();
    // While it records again, its last draft can't be discarded by itself.
    resume_speech(30000);
    REQUIRE(!discard(first) && take_is(1, 1383, 0));
    wblood_ui_voice_cancel();
    REQUIRE(stored().count == 0);

    // Too short to send is not too short to keep.
    start_speech(0);
    take_seconds = 0;
    REQUIRE(pause_take(&ms) == CLIP_SHORT && ms == 0 && !key_out[0] && take_is(0, 0, 1) && stored().count == 0);
    take_seconds = 0.25;
    resume_speech(22050);
    REQUIRE(pause_take(&ms) == CLIP_OK && ms == 500 && stop(&ms) == CLIP_SHORT && ms == 0 && take_is(0, 500, 1));
    resume_speech(22050);
    REQUIRE(joined(stop, &ms) == CLIP_OK && ms == 1000 && is_speech(key_now(), 44100) && discard(key_now()));

    // The limit is for all of it.
    start_speech(44100);
    REQUIRE(pause_take(&ms) == CLIP_OK);
    g_done = 44100 * 899 + 22050;
    REQUIRE(wblood_ui_take_resume() == CLIP_FULL && take_is(0, 899500, 1));
    g_done = 44100;
    wblood_ui_voice_cancel();
    REQUIRE(stored().count == 0 && take_is(0, 0, 0));

    // Joining happens beside the window, and stops when the person goes on or gives up.
    start_speech(44100);
    REQUIRE(pause_take(&ms) == CLIP_OK);
    first = key_now();
    resume_speech(44100);
    wave_hold = wave_reads + 1;
    REQUIRE(pause_take(&ms) == CLIP_BUSY);
    while (wave_reads < wave_hold) usleep(1000);
    REQUIRE(pause_take(&ms) == CLIP_BUSY && stop(&ms) == CLIP_BUSY && is_speech(first, 44100));
    wave_hold = 0;
    resume_speech(44100);
    REQUIRE(stored().count == 3 && joined(pause_take, &ms) == CLIP_OK && is_speech(key_now(), 132300));
    resume_speech(44100);
    REQUIRE(pause_take(&ms) == CLIP_BUSY);
    wblood_ui_voice_cancel();
    REQUIRE(stored().count == 0 && take_is(0, 0, 0));

    // Discarding the draft is giving up on the recording.
    start_speech(44100);
    REQUIRE(pause_take(&ms) == CLIP_OK && discard(key_now()) && stored().count == 0 && take_is(0, 0, 0) && !path_for(key_now()).length);

    // A pause can outlast the time after which a new window clears up.
    start_speech(44100);
    REQUIRE(pause_take(&ms) == CLIP_OK);
    raw = path_for(key_now());
    REQUIRE([files setAttributes:@{ NSFileModificationDate : [NSDate dateWithTimeIntervalSinceNow:-2 * 86400] } ofItemAtPath:raw error:NULL]);
    int other = open(clips.fileSystemRepresentation, O_RDONLY | O_DIRECTORY);
    sweep(other);
    REQUIRE(stored().count == 1 && stop(&ms) == CLIP_OK && discard(key_now()));
    REQUIRE([NSData.data writeToFile:raw atomically:NO]);
    REQUIRE([files setAttributes:@{ NSFileModificationDate : [NSDate dateWithTimeIntervalSinceNow:-2 * 86400] } ofItemAtPath:raw error:NULL]);
    sweep(other);
    close(other);
    REQUIRE(stored().count == 0);
    speech_frames = 0;
}

static void swallow(id self, SEL _cmd, ...) { opened++; }

static NSView *open_view(NSString *path) {
    int before = shown;
    REQUIRE(pick(path) == CLIP_OK && show(key_now()) == CLIP_OK && shown == before + 1);
    REQUIRE(!g_viewer.visible && !NSApp.active && [g_viewer.title isEqualToString:@"Title"]);
    REQUIRE([g_viewer.contentView.accessibilityLabel isEqualToString:@"Title"]);
    return g_viewer.contentView;
}

static NSEvent *key_event(NSString *text, NSEventModifierFlags flags, unsigned short code) {
    return [NSEvent keyEventWithType:NSEventTypeKeyDown location:NSZeroPoint modifierFlags:flags timestamp:0 windowNumber:g_viewer.windowNumber
                             context:nil characters:text charactersIgnoringModifiers:text isARepeat:NO keyCode:code];
}

static NSData *two_frames(void) {
    NSMutableData *data = [NSMutableData data];
    CGImageDestinationRef out = CGImageDestinationCreateWithData((__bridge CFMutableDataRef)data, CFSTR("com.compuserve.gif"), 2, NULL);
    REQUIRE(out);
    for (int i=0; i<2; i++) {
        CGContextRef ctx=canvas(48,48);
        CGContextSetRGBFillColor(ctx,i,0,1-i,1);
        CGContextFillRect(ctx,CGRectMake(0,0,48,48));
        CGImageRef frame=CGBitmapContextCreateImage(ctx);
        CGImageDestinationAddImage(out,frame,(__bridge CFDictionaryRef)@{
            (id)kCGImagePropertyGIFDictionary:@{(id)kCGImagePropertyGIFDelayTime:@0.15}
        });
        CGImageRelease(frame);
        CGContextRelease(ctx);
    }
    REQUIRE(CGImageDestinationFinalize(out));
    CFRelease(out);
    return data;
}

static void test_viewer(void) {
    NSEvent *click = [NSEvent mouseEventWithType:NSEventTypeRightMouseDown location:NSZeroPoint modifierFlags:0 timestamp:0 windowNumber:0
                                         context:nil eventNumber:0 clickCount:1 pressure:1];
    REQUIRE([open_view(fixture(@"wide.png", picture(900, 300))) isKindOfClass:NSImageView.class]);
    NSData *gif=two_frames();
    wblood_ui_media_options(0,0);
    NSImageView *still=(NSImageView *)open_view(fixture(@"no-motion.gif",gif));
    REQUIRE(!still.animates);
    wblood_ui_media_options(0,1);
    NSImageView *moving=(NSImageView *)open_view(fixture(@"motion.gif",gif));
    if (!NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion) {
        REQUIRE(moving.animates);
        NSBitmapImageRep *rep=(NSBitmapImageRep *)moving.image.representations.firstObject;
        REQUIRE([[rep valueForProperty:NSImageFrameCount] intValue]==2);
    }
    wblood_ui_media_options(0,0);
    REQUIRE(!moving.animates);
    REQUIRE([open_view(fixture(@"note.txt", bytes_of(@"olá https://example.com"))) isKindOfClass:NSScrollView.class]);
    NSTextView *text = ((NSScrollView *)g_viewer.contentView).documentView;
    REQUIRE([text isKindOfClass:WBClipText.class] && [text.string hasPrefix:@"olá"] && !text.editable && ![text menuForEvent:click]);
    REQUIRE(![text.textStorage attribute:NSLinkAttributeName atIndex:6 effectiveRange:NULL]);

    // Scripts and playlists are only ever read. A playlist could make the player fetch an address.
    NSString *playlist = @"#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXTINF:4,\nhttp://127.0.0.1:9/a.ts\n#EXT-X-ENDLIST\n";
    for (NSString *name in @[ @"tool.command", @"list.m3u8" ])
        REQUIRE([open_view(fixture(name, bytes_of(playlist))) isKindOfClass:NSScrollView.class]);

    PDFDocument *document = [PDFDocument new];
    [document insertPage:[[PDFPage alloc] initWithImage:[[NSImage alloc] initWithData:picture(300, 400)]] atIndex:0];
    WBClipPDF *pdf = (WBClipPDF *)open_view(fixture(@"paper.pdf", document.dataRepresentation));
    REQUIRE([pdf isKindOfClass:WBClipPDF.class] && pdf.document.pageCount == 1 && ![pdf menuForEvent:click]);
    for (NSString *name in @[ @"openURL:", @"openURL:configuration:completionHandler:" ])
        method_setImplementation(class_getInstanceMethod(NSWorkspace.class, NSSelectorFromString(name)), (IMP)swallow);
    [pdf performAction:[[PDFActionURL alloc] initWithURL:[NSURL URLWithString:@"https://example.com"]]];
    [pdf performAction:[[PDFActionRemoteGoTo alloc] initWithPageIndex:0 atPoint:NSZeroPoint fileURL:[NSURL fileURLWithPath:@"/etc/hosts"]]];
    REQUIRE(opened == 0);

    NSString *tone = in_root(@"tone.m4a"), *video = in_root(@"clip.mov");
    write_tone([NSURL fileURLWithPath:tone], 1.5);
    write_video(video);
    AVPlayerView *player = (AVPlayerView *)open_view(tone);
    REQUIRE([title_now() isEqualToString:@"🎵 tone.m4a"] && player.player.rate == 0);
    player = (AVPlayerView *)open_view(video);
    REQUIRE([title_now() isEqualToString:@"🎥 clip.mov"] && player.player.rate == 0 && !player.showsSharingServiceButton);
    wblood_ui_clip_hide();
    REQUIRE(!player.player && !g_viewer);
    wblood_ui_clip_hide();

    fixture(@"note.txt", NSData.data);
    open_view(in_root(@"note.txt"));
    __block int closed = 0;
    [NSNotificationCenter.defaultCenter addObserverForName:NSWindowWillCloseNotification object:nil queue:nil usingBlock:^(NSNotification *n) { closed++; }];
    [g_viewer sendEvent:key_event(@"\x1b", 0, 53)];
    REQUIRE(closed == 1);
    open_view(in_root(@"note.txt"));
    closed = 0;
    REQUIRE(![g_viewer performKeyEquivalent:key_event(@"w", 0, 13)] && closed == 0);
    REQUIRE([g_viewer performKeyEquivalent:key_event(@"w", NSEventModifierFlagCommand, 13)] && closed == 1);
    wblood_ui_clip_hide();

    int before = shown;
    for (NSString *name in @[ @"page.html", @"logo.svg", @"broken.png", @"broken.pdf", @"broken.mov", @"broken.m4a", @"site.webloc", @"plain" ]) {
        REQUIRE(pick(fixture(name, bytes_of(playlist))) == CLIP_OK);
        if (show(key_now()) != CLIP_UNSUPPORTED) { fprintf(stderr, "%s opened\n", name.UTF8String); exit(1); }
    }
    NSMutableData *log = [NSMutableData dataWithLength:kMaxText + 1];
    memset(log.mutableBytes, 'a', log.length);
    REQUIRE(pick(fixture(@"big.txt", log)) == CLIP_OK && show(key_now()) == CLIP_UNSUPPORTED && shown == before);
}

typedef enum { RED, GREEN, BLUE, YELLOW, GREY, OTHER } Ink;
static const CGFloat inks[5][3] = { { 1, 0, 0 }, { 0, 1, 0 }, { 0, 0, 1 }, { 1, 1, 0 }, { 0.5, 0.5, 0.5 } };

// Grey, with a red, green, blue and yellow mark in the corners, clockwise from the top left as stored.
static NSData *marked(int w, int h, UTType *type, NSDictionary *properties) {
    CGContextRef ctx = canvas(w, h);
    CGFloat edge = MIN(w, h) / 4.0;
    const CGRect at[5] = { { { 0, h - edge }, { edge, edge } }, { { w - edge, h - edge }, { edge, edge } }, { { w - edge, 0 }, { edge, edge } },
                           { { 0, 0 }, { edge, edge } }, { { 0, 0 }, { w, h } } };
    for (int i = GREY; i >= RED; i--) {
        CGContextSetRGBFillColor(ctx, inks[i][0], inks[i][1], inks[i][2], 1);
        CGContextFillRect(ctx, at[i]);
    }
    return encoded(ctx, type, properties);
}

typedef struct { uint64_t w, h, legacy; NSMutableData *px; } Whole;
static Whole whole_face(void) {
    uint64_t out[3] = { 0 }, len = wblood_ui_face_open(BYTES(home), out, 3);
    Whole face = { out[0], out[1], out[2], len ? [NSMutableData dataWithLength:len] : nil };
    REQUIRE(wblood_ui_face_read(face.px.mutableBytes, len) == len && len == out[0] * out[1] * 4 && wblood_ui_face_read(face.px.mutableBytes, len) == 0);
    return face;
}
static NSData *round_face(void) {
    NSMutableData *px = [NSMutableData dataWithLength:FACE_BYTES];
    return wblood_ui_face_load(BYTES(home), px.mutableBytes, FACE_BYTES) == FACE_BYTES ? px : nil;
}
static uint64_t face_stamp(void) { return wblood_ui_face_stamp(BYTES(home)); }
static uint64_t pick_face(NSString *path) {
    picked = path ? [NSURL fileURLWithPath:path] : nil;
    return wblood_ui_face_pick(BYTES(home));
}

static Ink ink_at(Whole face, uint64_t x, uint64_t y) {
    const uint8_t *px = (const uint8_t *)face.px.bytes + (y * face.w + x) * 4;
    for (Ink i = RED; i < OTHER; i++) {
        BOOL same = px[3] == 255;
        for (int c = 0; c < 3; c++) same = same && fabs(px[c] - inks[i][c] * 255) < 24;
        if (same) return i;
    }
    return OTHER;
}
// The marks clockwise from the top left, a few pixels in.
static BOOL corners_are(Whole face, const Ink want[4]) {
    uint64_t in = MIN(face.w, face.h) / 16, r = face.w - 1 - in, b = face.h - 1 - in;
    return ink_at(face, in, in) == want[0] && ink_at(face, r, in) == want[1] && ink_at(face, r, b) == want[2] && ink_at(face, in, b) == want[3] &&
           ink_at(face, face.w / 2, face.h / 2) == GREY;
}
// The round photo is the middle of the whole one.
static BOOL round_matches(Whole face) {
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGDataProviderRef from = CGDataProviderCreateWithCFData((__bridge CFDataRef)face.px);
    CGImageRef image = CGImageCreate(face.w, face.h, 8, 32, face.w * 4, space, (CGBitmapInfo)kCGImageAlphaPremultipliedLast, from, NULL, NO, kCGRenderingIntentDefault);
    NSMutableData *want = [NSMutableData dataWithLength:FACE_BYTES];
    REQUIRE(image && draw_face(image, FACE_EDGE, FACE_EDGE, YES, want.mutableBytes));
    CGImageRelease(image);
    CGDataProviderRelease(from);
    CGColorSpaceRelease(space);
    const uint8_t *a = want.bytes, *b = round_face().bytes;
    for (int i = 0; i < FACE_BYTES; i++) if (!b || abs(a[i] - b[i]) > 2) return NO;
    return b[3] == 0 && b[FACE_BYTES - 1] == 0 && b[(64 * FACE_EDGE + 64) * 4 + 3] == 255;
}

static void test_face(void) {
    NSString *stored_face = in_clips(@"face.rgba");
    uint64_t out[3];
    uint8_t few[4];
    REQUIRE(!round_face() && !whole_face().px && face_stamp() == 0 && wblood_ui_face_clear(BYTES(home)));

    // Portrait and landscape are whole and upright, however the camera was held.
    static const Ink turned[8][4] = { { RED, GREEN, BLUE, YELLOW }, { GREEN, RED, YELLOW, BLUE }, { BLUE, YELLOW, RED, GREEN }, { YELLOW, BLUE, GREEN, RED },
                                      { RED, YELLOW, BLUE, GREEN }, { YELLOW, RED, GREEN, BLUE }, { BLUE, GREEN, RED, YELLOW }, { GREEN, BLUE, YELLOW, RED } };
    for (int i = 0; i < 16; i++) {
        BOOL wide = i < 8, sideways = i % 8 >= 4;
        int w = wide ? 600 : 300, h = wide ? 300 : 600;
        NSString *photo = fixture(@"Secret Beach.jpg", marked(w, h, UTTypeJPEG, @{ (id)kCGImagePropertyOrientation : @(i % 8 + 1),
            (id)kCGImagePropertyGPSDictionary : @{ (id)kCGImagePropertyGPSLatitude : @12.5, (id)kCGImagePropertyGPSLatitudeRef : @"N" } }));
        REQUIRE(pick_face(photo) == CLIP_OK && [offered isEqualToArray:@[ UTTypeImage ]]);
        Whole face = whole_face();
        REQUIRE(face.w == (uint64_t)(sideways ? h : w) && face.h == (uint64_t)(sideways ? w : h) && !face.legacy);
        REQUIRE(corners_are(face, turned[i % 8]) && round_matches(face));
    }
    // One private file of nothing but the two pictures.
    struct stat st;
    REQUIRE([stored() containsObject:@"face.rgba"] && lstat(stored_face.fileSystemRepresentation, &st) == 0 && (st.st_mode & 07777) == 0600);
    REQUIRE(st.st_size == (off_t)(sizeof(FaceHeader) + FACE_BYTES + 600 * 300 * 4) && getxattr(stored_face.fileSystemRepresentation, "com.apple.quarantine", NULL, 0, 0, 0) < 0);

    // At most 2048 pixels, at least one, and never enlarged.
    static const int sizes[6][4] = { { 5000, 1000, 2048, 410 }, { 1000, 5000, 410, 2048 }, { 2048, 2048, 2048, 2048 }, { 40, 30, 40, 30 }, { 1, 1, 1, 1 }, { 9000, 2, 2048, 1 } };
    for (int i = 0; i < 6; i++) {
        REQUIRE(pick_face(fixture(@"sized.png", marked(sizes[i][0], sizes[i][1], UTTypePNG, nil))) == CLIP_OK);
        Whole face = whole_face();
        if (face.w != (uint64_t)sizes[i][2] || llabs((int64_t)face.h - sizes[i][3]) > 1) { fprintf(stderr, "%d by %d became %llu by %llu\n", sizes[i][0], sizes[i][1], face.w, face.h); exit(1); }
        REQUIRE(i > 3 || (corners_are(face, turned[0]) && round_matches(face)));
    }
    // A see-through photo keeps its colours at every strength, and the round one stays premultiplied.
    CGContextRef glass = canvas(256, 256);
    for (int x = 0; x < 256; x++) {
        CGContextSetRGBFillColor(glass, 200 / 255.0, 100 / 255.0, 50 / 255.0, x / 255.0);
        CGContextFillRect(glass, CGRectMake(x, 0, 1, 256));
    }
    REQUIRE(pick_face(fixture(@"glass.png", encoded(glass, UTTypePNG, nil))) == CLIP_OK);
    Whole seen = whole_face();
    const uint8_t *px = (const uint8_t *)seen.px.bytes + 128 * 256 * 4;
    for (int x = 0; x < 256; x++, px += 4) {
        int near = x ? 1 + 255 / x : 0; // What 8 bits can hold at this strength.
        REQUIRE(abs(px[3] - x) <= 1 && (x < 8 || (abs(px[0] - 200) <= near && abs(px[1] - 100) <= near && abs(px[2] - 50) <= near)));
        REQUIRE(x || (!px[0] && !px[1] && !px[2]));
    }
    NSData *disc = round_face();
    px = (const uint8_t *)disc.bytes + (64 * FACE_EDGE + 32) * 4;
    REQUIRE(abs(px[3] - 65) <= 2 && abs(px[0] - 51) <= 2);

    // A pick that does not work out keeps the photo and leaves nothing behind.
    REQUIRE(pick_face(fixture(@"tall.png", marked(300, 500, UTTypePNG, nil))) == CLIP_OK);
    NSData *kept = [NSData dataWithContentsOfFile:stored_face];
    uint64_t stamp = face_stamp();
    NSUInteger count = stored().count;
    NSString *huge = fixture(@"huge.png", NSData.data);
    REQUIRE(stamp && stamp == face_stamp() && truncate(huge.fileSystemRepresentation, kMaxBytes + 1) == 0);
    REQUIRE([files createSymbolicLinkAtPath:in_root(@"alias.png") withDestinationPath:in_root(@"tall.png") error:NULL]);
    NSData *cut = [marked(600, 300, UTTypePNG, nil) subdataWithRange:NSMakeRange(0, 40)];
    REQUIRE(pick_face(nil) == CLIP_CANCELLED && pick_face(huge) == CLIP_TOO_LARGE && pick_face(in_root(@"alias.png")) == CLIP_NOT_A_FILE);
    REQUIRE(pick_face(in_root(@"gone.png")) == CLIP_MISSING && pick_face(root) == CLIP_NOT_A_FILE);
    for (NSData *bad in @[ NSData.data, bytes_of(@"no"), bytes_of(@"<svg xmlns='http://www.w3.org/2000/svg'/>"), cut ]) REQUIRE(pick_face(fixture(@"bad.png", bad)) == CLIP_UNSUPPORTED);
    chmod(clips.fileSystemRepresentation, 0500);
    REQUIRE(pick_face(in_root(@"wide.png")) == CLIP_STORAGE && !wblood_ui_face_clear(BYTES(home)));
    chmod(clips.fileSystemRepresentation, 0700);
    REQUIRE([[NSData dataWithContentsOfFile:stored_face] isEqualToData:kept] && face_stamp() == stamp && stored().count == count);
    [files removeItemAtPath:huge error:NULL];

    // Opening holds on to one photo, whatever another window does before the read.
    REQUIRE(wblood_ui_face_open(BYTES(home), out, 2) == 0 && wblood_ui_face_open(BYTES(home), out, 3) == 300 * 500 * 4);
    NSMutableData *held = [NSMutableData dataWithLength:300 * 500 * 4];
    REQUIRE(pick_face(in_root(@"wide.png")) == CLIP_OK && face_stamp() != stamp && wblood_ui_face_read(held.mutableBytes, held.length) == held.length);
    REQUIRE([held isEqualToData:[kept subdataWithRange:NSMakeRange(kept.length - held.length, held.length)]] && whole_face().w == 900);
    REQUIRE(wblood_ui_face_open(BYTES(home), out, 3) && wblood_ui_face_read(few, sizeof few) == 0 && wblood_ui_face_load(BYTES(home), few, sizeof few) == 0);
    NSMutableData *late = [NSMutableData dataWithLength:900 * 300 * 4];
    REQUIRE(wblood_ui_face_read(late.mutableBytes, late.length) == 0); // One read for each open, even a refused one.
    stamp = face_stamp();
    REQUIRE(pick_face(in_root(@"wide.png")) == CLIP_OK && face_stamp() != stamp);
    REQUIRE(wblood_ui_face_clear(BYTES(home)) && face_stamp() == 0 && !round_face() && !whole_face().px && ![files fileExistsAtPath:stored_face]);

    // WhatsBlood 0.2 kept the round photo alone. It still shows, says so, and gives way to a new one.
    NSData *old = [kept subdataWithRange:NSMakeRange(sizeof(FaceHeader), FACE_BYTES)];
    REQUIRE([old writeToFile:stored_face atomically:NO]);
    Whole face = whole_face();
    REQUIRE([round_face() isEqualToData:old] && face.w == FACE_EDGE && face.h == FACE_EDGE && face.legacy == 1 && face_stamp());
    const uint8_t *was = old.bytes, *now = face.px.bytes;
    int rim = 0;
    for (int i = 0; i < FACE_BYTES; i += 4) {
        REQUIRE(now[i + 3] == was[i + 3]);
        for (int c = 0; c < 3; c++) REQUIRE(abs(now[i + c] * was[i + 3] / 255 - was[i + c]) <= 1);
        if (was[i + 3] > 32 && was[i + 3] < 224 && now[i] > was[i]) rim++;
    }
    REQUIRE(rim > 50); // The half covered edge of the circle has its full colour back.
    REQUIRE(pick_face(in_root(@"tall.png")) == CLIP_OK && !whole_face().legacy && [round_face() isEqualToData:old]);
    REQUIRE([old writeToFile:stored_face atomically:NO] && wblood_ui_face_clear(BYTES(home)) && !round_face());

    // Anything else in its place is no photo.
    NSMutableArray<NSData *> *odd = [@[ NSData.data, [kept subdataWithRange:NSMakeRange(0, 10)], [kept subdataWithRange:NSMakeRange(0, kept.length - 1)],
                                        [old subdataWithRange:NSMakeRange(0, 100)] ] mutableCopy];
    for (NSArray<NSNumber *> *poke in @[ @[ @0, @'X' ], @[ @8, @0 ], @[ @9, @0xFF ], @[ @15, @0xFF ] ]) {
        NSMutableData *data = [kept mutableCopy];
        uint8_t value = poke[1].unsignedCharValue;
        [data replaceBytesInRange:NSMakeRange(poke[0].unsignedIntegerValue, 1) withBytes:&value];
        [odd addObject:data];
    }
    for (NSData *data in odd) {
        REQUIRE([data writeToFile:stored_face atomically:NO] && !round_face() && !whole_face().px);
    }
    // A folder there stops the last step of saving, and the draft goes too.
    REQUIRE([files removeItemAtPath:stored_face error:NULL] && mkdir(stored_face.fileSystemRepresentation, 0700) == 0);
    REQUIRE(pick_face(in_root(@"tall.png")) == CLIP_STORAGE && stored().count == count && !round_face() && face_stamp() == 0);
    REQUIRE([kept writeToFile:in_root(@"outside.rgba") atomically:NO] && [files removeItemAtPath:stored_face error:NULL]);
    REQUIRE([files createSymbolicLinkAtPath:stored_face withDestinationPath:in_root(@"outside.rgba") error:NULL] && !round_face() && !whole_face().px && face_stamp() == 0);
    REQUIRE(pick_face(in_root(@"tall.png")) == CLIP_OK && whole_face().h == 500 && [[NSData dataWithContentsOfFile:in_root(@"outside.rgba")] isEqualToData:kept]);
    REQUIRE(wblood_ui_face_clear(BYTES(home)) && stored().count == count - 1);
}

enum { RACE_PICKS = 60 };
// Two more processes save different photos over each other while this one reads.
static void test_face_race(const char *self) {
    NSArray<NSString *> *photos = @[ fixture(@"one.png", marked(700, 400, UTTypePNG, nil)), fixture(@"two.png", marked(300, 800, UTTypePNG, nil)) ];
    NSMutableArray<NSData *> *whole = [NSMutableArray array];
    pid_t child[2];
    for (int i = 0; i < 2; i++) {
        [whole addObject:face_of([NSData dataWithContentsOfFile:photos[i]])];
        char *args[] = { (char *)self, (char *)root.fileSystemRepresentation, (char *)photos[i].fileSystemRepresentation, NULL };
        extern char **environ;
        REQUIRE(posix_spawn(&child[i], self, NULL, NULL, args, environ) == 0);
    }
    int seen[2] = { 0 }, left = 2;
    while (left) @autoreleasepool {
        struct stat st;
        int status, fd = open_face(BYTES(home), &st);
        NSData *now = fd < 0 ? nil : read_all(fd);
        if (fd >= 0) close(fd);
        NSUInteger which = now ? [whole indexOfObject:now] : NSNotFound;
        REQUIRE(!now || which != NSNotFound);
        if (now) seen[which]++;
        pid_t done = waitpid(-1, &status, WNOHANG);
        if (done > 0) { REQUIRE(WIFEXITED(status) && WEXITSTATUS(status) == 0); left--; }
    }
    REQUIRE(seen[0] && seen[1] && whole_face().px && wblood_ui_face_clear(BYTES(home)));
}
static void race_child(NSString *photo) {
    for (int i = 0; i < RACE_PICKS; i++) @autoreleasepool {
        REQUIRE(pick_face(photo) == CLIP_OK);
        if (i % 7 == 3) REQUIRE(wblood_ui_face_clear(BYTES(home)));
    }
    REQUIRE(pick_face(photo) == CLIP_OK);
}

// Gives a disposable data folder a drawn owner's photo. Its top is red, right green, bottom blue and
// left yellow. Each side brightens clockwise and has a black line across it every tenth of the short
// side, so any crop, turn, mirroring or stretch shows. `legacy` is a photo as WhatsBlood 0.2 left it.
static void make_owner(NSString *folder, NSString *shape) {
    BOOL wide = [shape isEqualToString:@"landscape"], legacy = [shape isEqualToString:@"legacy"];
    REQUIRE(wide || legacy || [shape isEqualToString:@"portrait"]);
    REQUIRE([folder hasPrefix:@"/"] && ![folder.stringByStandardizingPath containsString:@"/Library/Application Support"]);
    REQUIRE([files createDirectoryAtPath:folder withIntermediateDirectories:YES attributes:@{ NSFilePosixPermissions : @0700 } error:NULL]);
    home = folder;
    int w = wide ? 1600 : 1000, h = wide ? 1000 : 1400;
    CGContextRef ctx = canvas(w, h);
    CGFloat unit = MIN(w, h) / 10.0, middle = w / 2.0;
    CGGradientRef sky = CGGradientCreateWithColorComponents(CGBitmapContextGetColorSpace(ctx), (CGFloat[]){ 0.96, 0.78, 0.58, 1, 0.36, 0.55, 0.72, 1 }, NULL, 2);
    CGContextDrawLinearGradient(ctx, sky, CGPointZero, CGPointMake(0, h), 0);
    CGGradientRelease(sky);
    CGContextSetRGBFillColor(ctx, 0.13, 0.29, 0.31, 1);
    CGContextFillEllipseInRect(ctx, CGRectMake(middle - 3.4 * unit, -3.2 * unit, 6.8 * unit, 6.6 * unit));
    CGContextSetRGBFillColor(ctx, 0.72, 0.48, 0.36, 1);
    CGContextFillEllipseInRect(ctx, CGRectMake(middle - 1.6 * unit, 3 * unit, 3.2 * unit, 4 * unit));
    for (int side = 0; side < 4; side++) {
        CGContextSaveGState(ctx);
        // Turned so that this side runs from left to right along the top.
        CGContextTranslateCTM(ctx, middle, h / 2.0);
        CGContextRotateCTM(ctx, -side * M_PI_2);
        CGFloat along = side % 2 ? h : w, out = (side % 2 ? w : h) / 2.0, thick = unit / 2;
        CGContextTranslateCTM(ctx, -along / 2, out - thick);
        CGContextClipToRect(ctx, CGRectMake(0, 0, along, thick));
        const CGFloat *ink = inks[side];
        CGGradientRef ramp = CGGradientCreateWithColorComponents(CGBitmapContextGetColorSpace(ctx),
            (CGFloat[]){ ink[0] * 0.3, ink[1] * 0.3, ink[2] * 0.3, 1, ink[0], ink[1], ink[2], 1 }, NULL, 2);
        CGContextDrawLinearGradient(ctx, ramp, CGPointZero, CGPointMake(along, 0), 0);
        CGGradientRelease(ramp);
        CGContextSetRGBFillColor(ctx, 0, 0, 0, 1);
        for (CGFloat at = unit; at < along; at += unit) CGContextFillRect(ctx, CGRectMake(at, 0, 4, thick));
        CGContextRestoreGState(ctx);
    }
    NSString *photo = [NSTemporaryDirectory() stringByAppendingPathComponent:[NSUUID.UUID.UUIDString stringByAppendingString:@".png"]];
    REQUIRE([encoded(ctx, UTTypePNG, nil) writeToFile:photo atomically:NO]);
    uint64_t code = pick_face(photo);
    REQUIRE([files removeItemAtPath:photo error:NULL] && code == CLIP_OK);
    if (legacy) REQUIRE([round_face() writeToFile:[home stringByAppendingPathComponent:@"clips/face.rgba"] atomically:NO]);
    Whole face = whole_face();
    // Points in the middle of each side's band, a quarter and three quarters of the way clockwise along it.
    printf("{\"width\":%llu,\"height\":%llu,\"legacy\":%s,\"samples\":[", face.w, face.h, face.legacy ? "true" : "false");
    for (int i = 0; i < 8 && !legacy; i++) {
        int side = i / 2, in = (int)unit / 4;
        double part = i % 2 ? 0.76 : 0.26, back = 1 - part;
        int x = side == 0 ? (int)(w * part) : side == 1 ? w - in : side == 2 ? (int)(w * back) : in;
        int y = side == 0 ? in : side == 1 ? (int)(h * part) : side == 2 ? h - in : (int)(h * back);
        const uint8_t *dot = (const uint8_t *)face.px.bytes + ((uint64_t)y * face.w + (uint64_t)x) * 4;
        printf("%s{\"x\":%d,\"y\":%d,\"rgb\":[%d,%d,%d]}", i ? "," : "", x, y, dot[0], dot[1], dot[2]);
    }
    puts("]}");
}

static int open_under(NSString *folder, BOOL name) {
    int count = 0;
    char path[PATH_MAX];
    for (int fd = 0; fd < 1024; fd++) if (fcntl(fd, F_GETPATH, path) == 0 && [@(path) hasPrefix:folder]) {
            if (name) fprintf(stderr, "Still open: %s\n", path);
            count++;
        }
    return count;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        // A folder runs the tests. A folder and a photo is a helper of theirs. --owner, a data folder and a shape makes a photo.
        REQUIRE(argc >= 2 && argc <= 4);
        BOOL helper = argc == 3, owner = argc == 4;
        REQUIRE(!owner || strcmp(argv[1], "--owner") == 0);
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
        REQUIRE(helper || sandbox_init("(version 1)(allow default)(deny network-outbound (remote ip))(deny network-inbound (local ip))"
                             "(deny network-bind (local ip))", 0, NULL) == 0);
#pragma clang diagnostic pop
        files = NSFileManager.defaultManager;
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
        if (owner) {
            unsetenv("WBLOOD_SNAPSHOT");
            unsetenv("WBLOOD_PROBE");
            make_owner(@(argv[2]), @(argv[3]));
            return 0;
        }
        char real[PATH_MAX];
        REQUIRE(realpath(argv[1], real));
        root = @(real);
        home = in_root(@"home");
        clips = [home stringByAppendingPathComponent:@"clips"];
        if (helper) { race_child(@(argv[2])); return 0; }
        REQUIRE(mkdir(home.fileSystemRepresentation, 0700) == 0);
        for (NSString *name in @[ @"WBLOOD_SNAPSHOT", @"WBLOOD_PROBE" ]) {
            setenv(name.UTF8String, "/tmp/out", 1);
            test_hidden();
            setenv(name.UTF8String, "", 1);
        }
        REQUIRE(!hidden());
        test_sweep();
        test_store();
        test_pick();
        test_paste();
        test_keys();
        test_export();
        test_voice();
        test_wave();
        test_thumbs();
        test_pause();
        @autoreleasepool { test_viewer(); }
        test_face();
        test_face_race(argv[0]);
        wblood_ui_clip_hide();
        // The player lets go of its file shortly after its window closes.
        for (int i = 0; i < 40 && open_under(home, NO); i++) [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
        REQUIRE(open_under(home, YES) == 0 && !NSApp.active);
        for (NSString *name in stored()) REQUIRE(![name hasPrefix:@"."]);
        puts("{\"ok\":true}");
    }
    return 0;
}
