// Files, voice recordings and the profile photo that a person adds on this Mac:
// - the open and save panels, the microphone and an in-app viewer, each only after a click
// - one file or picture pasted or dropped, from the private pasteboard native.m kept it on
// - a private store, <home>/clips, where a file is <key>.<extension> and key is 32 random hex digits
// A file being written is named .<key>.<extension> and only gets its own name once it is complete.
// Nothing here opens a file in another app, and the viewer decodes in this process, so the
// launcher's network rule covers it. Everything runs on the main thread, except measuring a waveform,
// making thumbnails and joining the stretches of a recording.
#if !__has_feature(objc_arc)
#error "clips.m requires -fobjc-arc"
#endif
#import <AVFoundation/AVFoundation.h>
#import <AVKit/AVKit.h>
#import <Cocoa/Cocoa.h>
#import <ImageIO/ImageIO.h>
#import <PDFKit/PDFKit.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <os/lock.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <unistd.h>

// clips.blood names these.
enum { CLIP_OK, CLIP_CANCELLED, CLIP_MICROPHONE, CLIP_TOO_LARGE, CLIP_NOT_A_FILE, CLIP_UNSUPPORTED, CLIP_MISSING,
       CLIP_SHORT, CLIP_BUSY, CLIP_STORAGE, CLIP_UNAVAILABLE, CLIP_FULL, CLIP_MANY };
enum { KEY_LEN = 32, EXT_MAX = 16, NAME_CAP = 1 + KEY_LEN + 1 + EXT_MAX + 1 };
typedef enum { KIND_OTHER, KIND_PHOTO, KIND_VIDEO, KIND_AUDIO, KIND_PDF, KIND_TEXT } ClipKind;

static const off_t kMaxBytes = 256 << 20;
static const off_t kMaxText = 1 << 20;
static BOOL g_prefer_downloads, g_animate_gifs;
static const NSTimeInterval kLongestTake = 15 * 60;
static const uint64_t kShortestTakeMs = 1000;
static const time_t kAbandonedAfter = 24 * 60 * 60;
static const char kFace[] = "face.rgba", kOldFaceDraft[] = ".face.rgba", kQuarantine[] = "com.apple.quarantine";
static NSString *const kMicGlyph = @"🎙 ";

// Probes and snapshots never get a panel, a window or the microphone. This is Options.offscreen in
// stage.blood. NSApp's activation policy would not do: macOS can report the previous one for a while.
static BOOL hidden(void) {
    const char *snapshot = getenv("WBLOOD_SNAPSHOT"), *probe = getenv("WBLOOD_PROBE");
    return !NSApp || (snapshot && *snapshot) || (probe && *probe);
}

// MARK: The store

static NSString *string_of(const uint8_t *bytes, size_t len) {
    if (len && memchr(bytes, 0, len)) return nil;
    return len ? [[NSString alloc] initWithBytes:bytes length:len encoding:NSUTF8StringEncoding] : @"";
}

static BOOL is_key(const uint8_t *key, size_t len) {
    if (len != KEY_LEN) return NO;
    for (size_t i = 0; i < len; i++)
        if (!((key[i] >= '0' && key[i] <= '9') || (key[i] >= 'a' && key[i] <= 'f'))) return NO;
    return YES;
}

static BOOL is_ext(const char *ext) {
    size_t len = strlen(ext);
    if (!len || len > EXT_MAX) return NO;
    for (; *ext; ext++)
        if (!((*ext >= '0' && *ext <= '9') || (*ext >= 'a' && *ext <= 'z'))) return NO;
    return YES;
}

static void new_key(char key[KEY_LEN + 1]) {
    uint8_t random[KEY_LEN / 2];
    arc4random_buf(random, sizeof random);
    for (int i = 0; i < KEY_LEN / 2; i++) snprintf(key + 2 * i, 3, "%02x", random[i]);
}

static BOOL own_folder(int fd, mode_t forbidden) {
    struct stat st;
    return fstat(fd, &st) == 0 && S_ISDIR(st.st_mode) && st.st_uid == geteuid() && !(st.st_mode & forbidden);
}

// Takes away what a crash left behind. A copy still in progress in another window is newer. A paused
// recording may not be, so a window that has one holds a lock.
static void sweep(int store) {
    int fd = openat(store, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd >= 0 && flock(fd, LOCK_EX | LOCK_NB) != 0 && errno == EWOULDBLOCK) { close(fd); return; }
    DIR *list = fd < 0 ? NULL : fdopendir(fd);
    if (!list) { if (fd >= 0) close(fd); return; }
    for (struct dirent *e; (e = readdir(list));) {
        struct stat st;
        BOOL draft = e->d_name[0] == '.' && strlen(e->d_name) >= KEY_LEN + 3 && is_key((const uint8_t *)e->d_name + 1, KEY_LEN) &&
                     e->d_name[KEY_LEN + 1] == '.' && is_ext(e->d_name + KEY_LEN + 2);
        if (!draft && strcmp(e->d_name, kOldFaceDraft) != 0) continue;
        if (fstatat(store, e->d_name, &st, AT_SYMLINK_NOFOLLOW) == 0 && S_ISREG(st.st_mode) &&
            time(NULL) - st.st_mtime > kAbandonedAfter) unlinkat(store, e->d_name, 0);
    }
    closedir(list);
}

// `home` is the archive's own folder, which the launcher made. Empty is the default one, and a hidden
// run has to name its own.
static int open_store(const uint8_t *home, size_t len) {
    NSString *path = string_of(home, len);
    if (path && !path.length && !hidden()) path = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/WhatsBlood Offline"];
    if (![path hasPrefix:@"/"]) return -1;
    int parent = open(path.fileSystemRepresentation, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC), store = -1;
    if (parent >= 0 && own_folder(parent, 022) && (mkdirat(parent, "clips", 0700) == 0 || errno == EEXIST))
        store = openat(parent, "clips", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (parent >= 0) close(parent);
    if (store >= 0 && !own_folder(store, 077)) { close(store); return -1; }
    static BOOL swept;
    if (store >= 0 && !swept) { swept = YES; sweep(store); }
    return store;
}

static void name_of(char name[NAME_CAP], BOOL draft, const char *key, const char *ext) {
    snprintf(name, NAME_CAP, "%s%s.%s", draft ? "." : "", key, ext);
}

// A plain file of ours, never a link of either kind.
static int open_own(int store, const char *name) {
    int fd = openat(store, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    struct stat st;
    if (fd >= 0 && (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_uid != geteuid() || st.st_nlink != 1 || st.st_size > kMaxBytes)) {
        close(fd);
        return -1;
    }
    return fd;
}

// Finds the one file whose whole stem is `key`.
static BOOL find_clip(int store, const uint8_t *key, size_t len, char name[NAME_CAP]) {
    if (!is_key(key, len)) return NO;
    int fd = openat(store, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC), found = 0;
    DIR *list = fd < 0 ? NULL : fdopendir(fd);
    if (!list) { if (fd >= 0) close(fd); return NO; }
    for (struct dirent *e; (e = readdir(list));) {
        if (strncmp(e->d_name, (const char *)key, KEY_LEN) != 0 || e->d_name[KEY_LEN] != '.' || !is_ext(e->d_name + KEY_LEN + 1)) continue;
        strlcpy(name, e->d_name, NAME_CAP);
        found++;
    }
    closedir(list);
    return found == 1;
}

static NSString *path_of(int fd) {
    char path[PATH_MAX];
    return fcntl(fd, F_GETPATH, path) == 0 ? @(path) : nil;
}

static int open_draft(const uint8_t *key, size_t len);

// Opens the stored clip `key`, or this window's paused recording. `ext` gets its extension.
static int open_clip(const uint8_t *home, size_t home_len, const uint8_t *key, size_t key_len, NSString **ext) {
    int draft = open_draft(key, key_len);
    if (draft >= 0) {
        if (ext) *ext = @"m4a";
        return draft;
    }
    int store = open_store(home, home_len), fd = -1;
    char name[NAME_CAP];
    if (store >= 0 && find_clip(store, key, key_len, name)) fd = open_own(store, name);
    if (store >= 0) close(store);
    if (fd >= 0 && ext) *ext = @(name + KEY_LEN + 1);
    return fd;
}

static BOOL write_all(int fd, const uint8_t *bytes, size_t len) {
    while (len) {
        ssize_t n = write(fd, bytes, len);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return NO;
        bytes += n;
        len -= (size_t)n;
    }
    return YES;
}

// Copies the contents and the mark macOS puts on a download. No other attribute, permission or
// resource fork comes along.
static int copy_contents(int from, int to) {
    NSMutableData *buffer = [NSMutableData dataWithLength:1 << 20];
    off_t total = 0;
    for (;;) {
        ssize_t n = read(from, buffer.mutableBytes, buffer.length);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0) return CLIP_MISSING;
        if (n == 0) break;
        if ((total += n) > kMaxBytes) return CLIP_TOO_LARGE;
        if (!write_all(to, buffer.bytes, (size_t)n)) return CLIP_STORAGE;
    }
    char mark[1024];
    ssize_t n = fgetxattr(from, kQuarantine, mark, sizeof mark, 0, 0);
    if ((n < 0 && errno == ERANGE) || (n > 0 && fsetxattr(to, kQuarantine, mark, (size_t)n, 0, 0) != 0)) return CLIP_STORAGE;
    return fsync(to) == 0 ? CLIP_OK : CLIP_STORAGE;
}

// Opens what the person picked, which has to be a plain file.
static int open_picked(NSURL *url, int *code) {
    errno = 0;
    int fd = url.isFileURL ? open(url.fileSystemRepresentation, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC) : -1;
    struct stat st;
    if (fd < 0) { *code = errno == ELOOP ? CLIP_NOT_A_FILE : CLIP_MISSING; return -1; }
    *code = fstat(fd, &st) != 0 ? CLIP_MISSING : !S_ISREG(st.st_mode) ? CLIP_NOT_A_FILE : st.st_size > kMaxBytes ? CLIP_TOO_LARGE : CLIP_OK;
    if (*code == CLIP_OK) return fd;
    close(fd);
    return -1;
}

static int import_clip(int store, NSURL *url, const char *ext, char key[KEY_LEN + 1]) {
    int code, from = open_picked(url, &code);
    if (from < 0) return code;
    char draft[NAME_CAP], name[NAME_CAP];
    new_key(key);
    name_of(draft, YES, key, ext);
    name_of(name, NO, key, ext);
    int to = openat(store, draft, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    code = to < 0 ? CLIP_STORAGE : copy_contents(from, to);
    close(from);
    if (to < 0) return code;
    if (close(to) != 0 && code == CLIP_OK) code = CLIP_STORAGE;
    if (code == CLIP_OK && renameatx_np(store, draft, store, name, RENAME_EXCL) != 0) code = CLIP_STORAGE;
    if (code != CLIP_OK) unlinkat(store, draft, 0);
    return code;
}

// MARK: Names

static ClipKind kind_of(NSString *ext) {
    UTType *type = [UTType typeWithFilenameExtension:ext];
    if ([type conformsToType:UTTypePDF]) return KIND_PDF;
    if ([type conformsToType:UTTypeImage]) return KIND_PHOTO;
    if ([type conformsToType:UTTypeMovie]) return KIND_VIDEO;
    if ([type conformsToType:UTTypeAudio]) return KIND_AUDIO;
    if ([type conformsToType:UTTypePlainText] || [type conformsToType:UTTypeCommaSeparatedText]) return KIND_TEXT;
    return KIND_OTHER;
}

static NSString *glyph_of(ClipKind kind) {
    return kind == KIND_PHOTO ? @"📷 " : kind == KIND_VIDEO ? @"🎥 " : kind == KIND_AUDIO ? @"🎵 " : @"📎 ";
}

static NSString *ext_of(NSString *name) {
    NSString *ext = name.pathExtension.lowercaseString;
    return is_ext(ext.UTF8String ?: "") ? ext : @"bin";
}

// A file name that is safe to show and to suggest: one line, no path, nothing that reorders text.
static NSString *clean_name(NSString *name) {
    static NSCharacterSet *drop;
    if (!drop) {
        NSMutableCharacterSet *set = [NSMutableCharacterSet characterSetWithRange:NSMakeRange(0, 0x20)];
        [set addCharactersInRange:NSMakeRange(0x7F, 0x21)];
        [set addCharactersInString:@"\u061C\u200E\u200F\u2028\u2029\u202A\u202B\u202C\u202D\u202E\u2066\u2067\u2068\u2069\uFEFF"];
        drop = set;
    }
    name = [[name componentsSeparatedByCharactersInSet:drop] componentsJoinedByString:@""].precomposedStringWithCanonicalMapping;
    name = [[name stringByReplacingOccurrencesOfString:@"/" withString:@"-"] stringByReplacingOccurrencesOfString:@":" withString:@"-"];
    name = [name stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet];
    while ([name hasPrefix:@"."]) name = [name substringFromIndex:1];
    NSString *ext = name.pathExtension, *stem = name.stringByDeletingPathExtension;
    if (ext.length > EXT_MAX) { ext = @""; stem = name; }
    if (stem.length > 100) stem = [stem substringToIndex:[stem rangeOfComposedCharacterSequenceAtIndex:100].location];
    if (!stem.length) stem = @"WhatsBlood";
    return ext.length ? [stem stringByAppendingPathExtension:ext] : stem;
}

static void put_text(NSString *text, uint8_t *out, size_t cap) {
    if (cap) [text getCString:(char *)out maxLength:cap encoding:NSUTF8StringEncoding];
}

// MARK: Picking and saving files

static NSURL *ask_for_file(NSArray<UTType *> *types) {
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.canChooseFiles = YES;
    panel.canChooseDirectories = NO;
    panel.allowsMultipleSelection = NO;
    if (types) panel.allowedContentTypes = types;
    return [panel runModal] == NSModalResponseOK ? panel.URL : nil;
}

uint64_t wblood_ui_clip_pick(const uint8_t *home, size_t home_len, uint64_t photos, uint8_t *key, size_t key_cap, uint8_t *title,
                             size_t title_cap) {
    if (hidden()) return CLIP_UNAVAILABLE;
    if (key_cap < KEY_LEN) return CLIP_STORAGE;
    @autoreleasepool {
        int store = open_store(home, home_len);
        if (store < 0) return CLIP_STORAGE;
        NSURL *url = ask_for_file(photos ? @[ UTTypeImage, UTTypeMovie ] : nil);
        NSString *ext = ext_of(url.lastPathComponent);
        char made[KEY_LEN + 1];
        int code = url ? import_clip(store, url, ext.UTF8String, made) : CLIP_CANCELLED;
        close(store);
        if (code != CLIP_OK) return (uint64_t)code;
        memcpy(key, made, KEY_LEN);
        put_text([glyph_of(kind_of(ext)) stringByAppendingString:clean_name(url.lastPathComponent)], title, title_cap);
        return CLIP_OK;
    }
}

// MARK: Pasting and dropping

static const double kPastePixels = 120e6;

// Stores `data` as import_clip stores a copy: written privately under a draft name, then renamed.
static int import_data(int store, NSData *data, const char *ext, char key[KEY_LEN + 1]) {
    if (data.length > (NSUInteger)kMaxBytes) return CLIP_TOO_LARGE;
    char draft[NAME_CAP], name[NAME_CAP];
    new_key(key);
    name_of(draft, YES, key, ext);
    name_of(name, NO, key, ext);
    int to = openat(store, draft, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (to < 0) return CLIP_STORAGE;
    int code = write_all(to, data.bytes, data.length) && fsync(to) == 0 ? CLIP_OK : CLIP_STORAGE;
    if (close(to) != 0 && code == CLIP_OK) code = CLIP_STORAGE;
    if (code == CLIP_OK && renameatx_np(store, draft, store, name, RENAME_EXCL) != 0) code = CLIP_STORAGE;
    if (code != CLIP_OK) unlinkat(store, draft, 0);
    return code;
}

// TIFF, which screenshots and other apps copy uncompressed, as PNG with the same pixels.
static NSData *png_of(CGImageSourceRef source) {
    NSMutableData *out = [NSMutableData data];
    CGImageDestinationRef png = CGImageDestinationCreateWithData((__bridge CFMutableDataRef)out, (__bridge CFStringRef)UTTypePNG.identifier, 1, NULL);
    if (!png) return nil;
    CGImageDestinationAddImageFromSource(png, source, 0, NULL);
    BOOL ok = CGImageDestinationFinalize(png);
    CFRelease(png);
    return ok ? out : nil;
}

// The picture on `pb` in the form native.m kept, or nil with `code` set. `ext` gets its extension.
static NSData *pasted_picture(NSPasteboard *pb, NSString **ext, int *code) {
    NSPasteboardType type = [pb availableTypeFromArray:@[ NSPasteboardTypePNG, UTTypeJPEG.identifier, UTTypeHEIC.identifier, UTTypeGIF.identifier, NSPasteboardTypeTIFF ]];
    NSData *data = type ? [pb dataForType:type] : nil;
    *code = CLIP_MISSING;
    if (!data.length) return nil;
    if (data.length > (NSUInteger)kMaxBytes) { *code = CLIP_TOO_LARGE; return nil; }
    // Validate the offered representation before giving its bytes a file name.
    *code = CLIP_UNSUPPORTED;
    CGImageSourceRef source = CGImageSourceCreateWithData((__bridge CFDataRef)data, (__bridge CFDictionaryRef)@{ (id)kCGImageSourceShouldCache : @NO });
    if (!source) return nil;
    NSString *actual = (__bridge NSString *)CGImageSourceGetType(source);
    NSDictionary *meta = [actual isEqualToString:type] && CGImageSourceGetCount(source)
        ? CFBridgingRelease(CGImageSourceCopyPropertiesAtIndex(source, 0, NULL)) : nil;
    double w = [meta[(id)kCGImagePropertyPixelWidth] doubleValue], h = [meta[(id)kCGImagePropertyPixelHeight] doubleValue];
    if (!(w > 0 && h > 0)) data = nil;
    else if (w * h > kPastePixels) { *code = CLIP_TOO_LARGE; data = nil; }
    else if ([type isEqualToString:NSPasteboardTypeTIFF]) {
        data = png_of(source);
        type = NSPasteboardTypePNG;
    }
    CFRelease(source);
    if (!data.length) return nil;
    *ext = [UTType typeWithIdentifier:type].preferredFilenameExtension.lowercaseString;
    return data;
}

// Keeps a private copy of what a paste or drop offered: the one file on the pasteboard `board`, as
// if it was picked, or else its one picture, named `name` with the extension of its format. `board`
// has to be one native.m made. The clipboard and the drag pasteboard are never read here.
uint64_t wblood_ui_clip_paste(const uint8_t *home, size_t home_len, const uint8_t *board, size_t board_len, const uint8_t *name,
                              size_t name_len, uint8_t *key, size_t key_cap, uint8_t *title, size_t title_cap) {
    if (hidden()) return CLIP_UNAVAILABLE;
    if (key_cap < KEY_LEN) return CLIP_STORAGE;
    @autoreleasepool {
        NSString *board_name = string_of(board, board_len);
        NSArray<NSPasteboardName> *shared = @[ NSPasteboardNameGeneral, NSPasteboardNameDrag, NSPasteboardNameFind, NSPasteboardNameFont, NSPasteboardNameRuler ];
        if (!board_name.length || [shared containsObject:board_name]) return CLIP_MISSING;
        NSPasteboard *pb = [NSPasteboard pasteboardWithName:board_name];
        NSArray<NSURL *> *urls = [pb readObjectsForClasses:@[ NSURL.class ] options:@{ NSPasteboardURLReadingFileURLsOnlyKey : @YES }] ?: @[];
        if (urls.count > 1) return CLIP_MANY;
        NSURL *file = urls.firstObject.filePathURL;
        if (urls.count && !file) return CLIP_MISSING;
        NSString *ext = nil, *label = nil;
        NSData *data = nil;
        int code = CLIP_OK;
        if (file) {
            label = file.lastPathComponent;
            ext = ext_of(label);
        } else {
            data = pasted_picture(pb, &ext, &code);
            if (!data || !is_ext(ext.UTF8String ?: "")) return data ? CLIP_UNSUPPORTED : (uint64_t)code;
            label = [clean_name(string_of(name, name_len) ?: @"") stringByAppendingPathExtension:ext];
        }
        int store = open_store(home, home_len);
        if (store < 0) return CLIP_STORAGE;
        char made[KEY_LEN + 1];
        code = file ? import_clip(store, file, ext.UTF8String, made) : import_data(store, data, ext.UTF8String, made);
        close(store);
        if (code != CLIP_OK) return (uint64_t)code;
        memcpy(key, made, KEY_LEN);
        put_text([glyph_of(kind_of(ext)) stringByAppendingString:clean_name(label)], title, title_cap);
        return CLIP_OK;
    }
}

static NSData *read_all(int fd) {
    return [[[NSFileHandle alloc] initWithFileDescriptor:fd closeOnDealloc:NO] readDataToEndOfFileAndReturnError:NULL];
}

// What the save panel suggests for a message titled `title`.
static NSString *export_name(NSString *title, NSString *ext) {
    BOOL take = [title hasPrefix:kMicGlyph];
    for (NSString *glyph in @[ kMicGlyph, @"📷 ", @"🎥 ", @"🎵 ", @"📎 " ])
        if ([title hasPrefix:glyph]) { title = [title substringFromIndex:glyph.length]; break; }
    title = clean_name(take ? [@"WhatsBlood " stringByAppendingString:title] : title);
    return [title.pathExtension.lowercaseString isEqualToString:ext] ? title : [title stringByAppendingPathExtension:ext];
}

uint64_t wblood_ui_clip_export(const uint8_t *home, size_t home_len, const uint8_t *key, size_t key_len, const uint8_t *title,
                               size_t title_len) {
    if (hidden()) return CLIP_UNAVAILABLE;
    @autoreleasepool {
        NSString *ext;
        int fd = open_clip(home, home_len, key, key_len, &ext);
        if (fd < 0) return CLIP_MISSING;
        NSSavePanel *panel = [NSSavePanel savePanel];
        if (g_prefer_downloads)
            panel.directoryURL = [NSFileManager.defaultManager URLsForDirectory:NSDownloadsDirectory inDomains:NSUserDomainMask].firstObject;
        UTType *type = [UTType typeWithFilenameExtension:ext];
        if (type) panel.allowedContentTypes = @[ type ];
        panel.canCreateDirectories = YES;
        panel.nameFieldStringValue = export_name(string_of(title, title_len) ?: @"", ext);
        NSURL *url = [panel runModal] == NSModalResponseOK ? panel.URL : nil;
        NSData *data = url ? read_all(fd) : nil;
        char mark[1024];
        ssize_t n = fgetxattr(fd, kQuarantine, mark, sizeof mark, 0, 0);
        close(fd);
        if (!url) return CLIP_CANCELLED;
        if (!data || ![data writeToURL:url options:NSDataWritingAtomic error:NULL]) return CLIP_STORAGE;
        return n <= 0 || setxattr(url.fileSystemRepresentation, kQuarantine, mark, (size_t)n, 0, XATTR_NOFOLLOW) == 0 ? CLIP_OK : CLIP_STORAGE;
    }
}

// Copies up to `cap` bytes of the clip's path and returns its length, or 0 when there is no such clip.
uint64_t wblood_ui_clip_path(const uint8_t *home, size_t home_len, const uint8_t *key, size_t key_len, uint8_t *out, size_t cap) {
    @autoreleasepool {
        int fd = open_clip(home, home_len, key, key_len, NULL);
        if (fd < 0) return 0;
        const char *path = path_of(fd).UTF8String;
        close(fd);
        size_t n = path ? strlen(path) : 0;
        if (n > cap) return 0;
        memcpy(out, path, n);
        return n;
    }
}

static BOOL discard_draft(const uint8_t *key, size_t len);

uint64_t wblood_ui_clip_discard(const uint8_t *home, size_t home_len, const uint8_t *key, size_t key_len) {
    @autoreleasepool {
        if (discard_draft(key, key_len)) return 1;
        int store = open_store(home, home_len);
        char name[NAME_CAP];
        BOOL gone = store >= 0 && find_clip(store, key, key_len, name) && unlinkat(store, name, 0) == 0;
        if (store >= 0) close(store);
        return gone;
    }
}

// MARK: Recording

// A recording is one or more stretches, each a finished file of its own that nothing writes to again.
// A pause ends one and a resume starts the next, so neither can harm what is already there. The draft is
// what a pause hands over to play: the only stretch itself, or all of them joined.
enum { TAKE_RATE = 44100, PACKET = 1024 };
static int g_take_store = -1; // Open, and locked against sweep, from the start of a recording to its end.
static AVAudioRecorder *g_take; // Nil while paused.
static char g_take_key[KEY_LEN + 1]; // The stretch it is recording,
static uint64_t g_take_ms; // and how long that is.
static NSMutableArray<NSString *> *g_stretches; // The finished ones,
static NSMutableArray<NSNumber *> *g_lengths; // how many samples each has,
static uint64_t g_done; // and all of them together.
static NSString *g_draft;
static NSUInteger g_draft_holds; // How many stretches are in the draft.
static BOOL g_held; // It was paused before, so a failure keeps it.
static BOOL g_asking;

// 0 not asked yet, 1 allowed, 2 refused, 3 not possible here. macOS ends a process that asks without
// the usage text, so a build outside its bundle never gets that far.
uint64_t wblood_ui_mic_access(void) {
    if (hidden() || ![NSBundle.mainBundle objectForInfoDictionaryKey:@"NSMicrophoneUsageDescription"]) return 3;
    switch ([AVCaptureDevice authorizationStatusForMediaType:AVMediaTypeAudio]) {
        case AVAuthorizationStatusNotDetermined: return 0;
        case AVAuthorizationStatusAuthorized: return 1;
        default: return 2;
    }
}

void wblood_ui_mic_ask(void) {
    if (g_asking || wblood_ui_mic_access() != 0) return;
    g_asking = YES;
    [AVCaptureDevice requestAccessForMediaType:AVMediaTypeAudio completionHandler:^(BOOL allowed) {
        (void)allowed;
        dispatch_async(dispatch_get_main_queue(), ^{ g_asking = NO; });
    }];
}

static int mic_code(void) {
    uint64_t access = wblood_ui_mic_access();
    return access == 1 ? CLIP_OK : access == 3 ? CLIP_UNAVAILABLE : CLIP_MICROPHONE;
}

static NSDictionary *take_format(void) {
    return @{ AVFormatIDKey : @(kAudioFormatMPEG4AAC), AVSampleRateKey : @(TAKE_RATE), AVNumberOfChannelsKey : @1, AVEncoderBitRateKey : @64000 };
}

static uint64_t done_ms(void) { return g_done * 1000 / TAKE_RATE; }

// Makes an empty file for a stretch or a join and returns its path.
static NSString *new_draft(int store, char key[KEY_LEN + 1]) {
    char name[NAME_CAP];
    new_key(key);
    name_of(name, YES, key, "m4a");
    int fd = openat(store, name, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0) return nil;
    NSString *path = path_of(fd);
    close(fd);
    if (!path) unlinkat(store, name, 0);
    return path;
}

static void drop(int store, const char *key) {
    char name[NAME_CAP];
    name_of(name, YES, key, "m4a");
    unlinkat(store, name, 0);
}

// Opens a draft that was just written, private and safely on disk.
static int open_written(int store, const char *key) {
    char name[NAME_CAP];
    name_of(name, YES, key, "m4a");
    int fd = open_own(store, name);
    if (fd < 0 || (fchmod(fd, 0600) == 0 && fsync(fd) == 0)) return fd;
    close(fd);
    return -1;
}

static int open_draft(const uint8_t *key, size_t len) {
    if (!g_draft || len != KEY_LEN || memcmp(g_draft.UTF8String, key, KEY_LEN) != 0) return -1;
    char name[NAME_CAP];
    name_of(name, YES, g_draft.UTF8String, "m4a");
    return open_own(g_take_store, name);
}

// AVAudioFile raises for a file that ends early, which would end the app.
static BOOL read_frames(AVAudioFile *file, AVAudioPCMBuffer *chunk, AVAudioFrameCount count) {
    @try { return [file readIntoBuffer:chunk frameCount:count error:NULL] && chunk.frameLength; }
    @catch (NSException *e) { return NO; }
}
static BOOL write_frames(AVAudioFile *file, AVAudioPCMBuffer *chunk) {
    @try { return [file writeFromBuffer:chunk error:NULL]; }
    @catch (NSException *e) { return NO; }
}

@interface WBJoin : NSObject {
@public
    int store;
    NSString *key, *path;
    NSArray<NSString *> *stretches; // Paths.
    NSArray<NSNumber *> *lengths;
    _Atomic BOOL stopped;
    _Atomic int code; // CLIP_BUSY until it is done.
    dispatch_semaphore_t done;
}
@end
@implementation WBJoin
// AAC needs samples from before a cut to decode what follows it, so putting packets together would leave
// a gap or a click. This decodes every stretch to exactly the samples recorded, and encodes them as one.
- (BOOL)join {
    AVAudioFile *out = [[AVAudioFile alloc] initForWriting:[NSURL fileURLWithPath:path] settings:take_format() error:NULL];
    AVAudioPCMBuffer *chunk = out ? [[AVAudioPCMBuffer alloc] initWithPCMFormat:out.processingFormat frameCapacity:PACKET] : nil;
    if (!chunk) return NO;
    AVAudioFramePosition total = 0;
    for (NSUInteger i = 0; i < stretches.count; i++) {
        AVAudioFile *in = [[AVAudioFile alloc] initForReading:[NSURL fileURLWithPath:stretches[i]] error:NULL];
        if (![in.processingFormat isEqual:chunk.format]) return NO;
        for (AVAudioFramePosition left = lengths[i].longLongValue; left > 0; left -= chunk.frameLength) {
            if (stopped || !read_frames(in, chunk, (AVAudioFrameCount)MIN(left, PACKET)) || !write_frames(out, chunk)) return NO;
            total += chunk.frameLength;
        }
    }
    [out close];
    int fd = open_written(store, key.UTF8String);
    if (fd < 0) return NO;
    close(fd);
    AVAudioFramePosition more = [[AVAudioFile alloc] initForReading:[NSURL fileURLWithPath:path] error:NULL].length - total;
    return more >= 0 && more < PACKET; // Silence that fills up the last packet would do no harm.
}
@end
static WBJoin *g_join;

static void stop_join(void) {
    if (!g_join) return;
    g_join->stopped = YES;
    dispatch_semaphore_wait(g_join->done, DISPATCH_TIME_FOREVER); // At most one chunk away.
    drop(g_take_store, g_join->key.UTF8String);
    g_join = nil;
}

static int start_join(void) {
    char key[KEY_LEN + 1];
    NSString *path = new_draft(g_take_store, key), *folder = path.stringByDeletingLastPathComponent;
    if (!path) return CLIP_STORAGE;
    NSMutableArray *stretches = [NSMutableArray array];
    for (NSString *one in g_stretches) [stretches addObject:[folder stringByAppendingPathComponent:[NSString stringWithFormat:@".%@.m4a", one]]];
    WBJoin *job = g_join = [WBJoin new];
    job->store = g_take_store;
    job->key = @(key);
    job->path = path;
    job->stretches = stretches;
    job->lengths = [g_lengths copy];
    job->code = CLIP_BUSY;
    job->done = dispatch_semaphore_create(0);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        BOOL joined;
        @autoreleasepool { joined = [job join]; }
        job->code = joined ? CLIP_OK : CLIP_STORAGE;
        dispatch_semaphore_signal(job->done);
    });
    return CLIP_BUSY;
}

// Brings the draft up to date with the stretches. Joining takes about 0.2 s a minute, so it happens
// beside the window, and this is CLIP_BUSY until a later call finds it done.
static int update_draft(void) {
    if (g_draft_holds == g_stretches.count) return CLIP_OK;
    NSString *next = g_stretches.firstObject;
    if (g_stretches.count > 1) {
        if (!g_join) return start_join();
        int code = g_join->code;
        if (code == CLIP_BUSY) return code;
        next = g_join->key;
        g_join = nil;
        if (code != CLIP_OK) { drop(g_take_store, next.UTF8String); return code; }
    }
    if (g_draft && ![g_stretches containsObject:g_draft]) drop(g_take_store, g_draft.UTF8String);
    g_draft = next;
    g_draft_holds = g_stretches.count;
    return CLIP_OK;
}

static void end_take(void) {
    stop_join();
    [g_take stop];
    if (g_take) drop(g_take_store, g_take_key);
    for (NSString *key in g_stretches) drop(g_take_store, key.UTF8String);
    if (g_draft) drop(g_take_store, g_draft.UTF8String);
    close(g_take_store);
    g_take_store = -1;
    g_take = nil;
    g_stretches = nil;
    g_lengths = nil;
    g_draft = nil;
    g_take_ms = g_done = g_draft_holds = 0;
    g_held = NO;
}

static BOOL discard_draft(const uint8_t *key, size_t len) {
    int fd = g_take ? -1 : open_draft(key, len);
    if (fd < 0) return NO;
    close(fd);
    end_take();
    return YES;
}

// Records a new stretch, for as long as the limit still allows.
static int record(int store) {
    char key[KEY_LEN + 1];
    NSString *path = new_draft(store, key);
    if (!path) return CLIP_STORAGE;
    AVAudioRecorder *take = [[AVAudioRecorder alloc] initWithURL:[NSURL fileURLWithPath:path] settings:take_format() error:NULL];
    take.meteringEnabled = YES;
    if ([take recordForDuration:kLongestTake - (double)g_done / TAKE_RATE]) {
        g_take = take;
        g_take_ms = 0;
        memcpy(g_take_key, key, sizeof key);
        return CLIP_OK;
    }
    [take stop];
    drop(store, key);
    return take ? CLIP_MICROPHONE : CLIP_STORAGE;
}

static void count_take(void) {
    if (g_take.isRecording) g_take_ms = (uint64_t)(MAX(g_take.currentTime, 0) * 1000.0);
}

// How many samples can really be played. A disk that fills up can leave a file that promises more than
// it holds, which shows at its end. Only then does it read all of it.
static AVAudioFramePosition playable(NSString *path) {
    AVAudioFile *file = path ? [[AVAudioFile alloc] initForReading:[NSURL fileURLWithPath:path] error:NULL] : nil;
    AVAudioFramePosition length = file.length, at = MAX(length - PACKET, 0);
    AVAudioPCMBuffer *chunk = length > 0 ? [[AVAudioPCMBuffer alloc] initWithPCMFormat:file.processingFormat frameCapacity:PACKET] : nil;
    if (!chunk) return 0;
    file.framePosition = at;
    while (at < length && read_frames(file, chunk, (AVAudioFrameCount)(length - at))) at += chunk.frameLength;
    if (at >= length) return length;
    // One packet at a time, as the join does. A longer read fails as a whole near the end.
    file.framePosition = at = 0;
    while (at < length && read_frames(file, chunk, (AVAudioFrameCount)MIN(length - at, PACKET))) at += chunk.frameLength;
    return at;
}

// Ends the stretch in progress, if there is one, and adds it to the others.
static int settle(void) {
    if (!g_take) return CLIP_OK;
    count_take();
    [g_take stop];
    int fd = open_written(g_take_store, g_take_key);
    if (fd < 0) return CLIP_STORAGE;
    struct stat st;
    // macOS never closes an empty sound file that it was asked to read.
    NSString *path = fstat(fd, &st) == 0 && st.st_size ? path_of(fd) : nil;
    close(fd);
    // The file's own length, not what the recorder counted.
    AVAudioFramePosition samples = playable(path);
    BOOL lost = samples == 0 && g_take_ms >= kShortestTakeMs;
    if (samples > 0) {
        [g_stretches addObject:@(g_take_key)];
        [g_lengths addObject:@(samples)];
        g_done += (uint64_t)samples;
    } else drop(g_take_store, g_take_key);
    g_take = nil;
    g_take_ms = 0;
    return lost ? CLIP_STORAGE : CLIP_OK;
}

static uint64_t hand_over(int code, uint8_t *key, uint8_t *title, size_t title_cap, uint64_t *ms) {
    *ms = code == CLIP_OK ? done_ms() : 0;
    if (code != CLIP_OK) return (uint64_t)code;
    memcpy(key, g_draft.UTF8String, KEY_LEN);
    put_text([NSString stringWithFormat:@"%@%llu:%02llu", kMicGlyph, *ms / 60000, *ms / 1000 % 60], title, title_cap);
    return CLIP_OK;
}

uint64_t wblood_ui_voice_start(const uint8_t *home, size_t home_len) {
    if (g_take_store >= 0) return CLIP_BUSY;
    int code = mic_code();
    if (code != CLIP_OK) return (uint64_t)code;
    @autoreleasepool {
        int store = open_store(home, home_len);
        if (store < 0) return CLIP_STORAGE;
        flock(store, LOCK_SH);
        code = record(store);
        if (code != CLIP_OK) { close(store); return (uint64_t)code; }
        g_take_store = store;
        g_stretches = [NSMutableArray array];
        g_lengths = [NSMutableArray array];
        return CLIP_OK;
    }
}

// Whether it is recording, its length in milliseconds, its loudness from 0 to 1000 and whether it is paused.
void wblood_ui_voice_take(uint64_t *out, size_t cap) {
    if (cap < 3) return;
    BOOL live = g_take.isRecording;
    if (live) [g_take updateMeters];
    count_take();
    out[0] = live;
    out[1] = done_ms() + g_take_ms;
    out[2] = live ? (uint64_t)(MIN(MAX(([g_take averagePowerForChannel:0] + 50.0) / 50.0, 0.0), 1.0) * 1000.0) : 0;
    if (cap > 3) out[3] = g_take_store >= 0 && !g_take;
}

// Pauses, and hands over everything recorded so far as a clip that only this window can open. Asked
// again it hands over the same one.
uint64_t wblood_ui_take_pause(uint8_t *key, size_t key_cap, uint8_t *title, size_t title_cap, uint64_t *ms, size_t ms_cap) {
    if (g_take_store < 0 || key_cap < KEY_LEN || ms_cap < 1) return CLIP_MISSING;
    @autoreleasepool {
        g_held = YES;
        int code = settle();
        if (code == CLIP_OK) code = g_stretches.count ? update_draft() : CLIP_SHORT;
        return hand_over(code, key, title, title_cap, ms);
    }
}

// Goes on after what is there. The draft stays as it is until the next pause.
uint64_t wblood_ui_take_resume(void) {
    if (g_take_store < 0) return CLIP_MISSING;
    if (g_take.isRecording) return CLIP_BUSY;
    @autoreleasepool {
        g_held = YES;
        int code = settle(); // The recorder can also have stopped by itself.
        if (code == CLIP_OK && kLongestTake - (double)g_done / TAKE_RATE < 1) code = CLIP_FULL;
        if (code == CLIP_OK) code = mic_code();
        if (code == CLIP_OK) code = record(g_take_store);
        if (code == CLIP_OK) stop_join();
        return (uint64_t)code;
    }
}

uint64_t wblood_ui_voice_stop(uint8_t *key, size_t key_cap, uint8_t *title, size_t title_cap, uint64_t *ms, size_t ms_cap) {
    if (g_take_store < 0 || key_cap < KEY_LEN || ms_cap < 1) return CLIP_MISSING;
    @autoreleasepool {
        int code = settle();
        if (code == CLIP_OK) code = done_ms() < kShortestTakeMs ? CLIP_SHORT : update_draft();
        if (code == CLIP_OK) {
            char draft[NAME_CAP], name[NAME_CAP];
            name_of(draft, YES, g_draft.UTF8String, "m4a");
            name_of(name, NO, g_draft.UTF8String, "m4a");
            if (renameatx_np(g_take_store, draft, g_take_store, name, RENAME_EXCL) != 0) code = CLIP_STORAGE;
        }
        uint64_t result = hand_over(code, key, title, title_cap, ms);
        if (code == CLIP_OK || !g_held) end_take();
        return result;
    }
}

void wblood_ui_voice_cancel(void) {
    @autoreleasepool { if (g_take_store >= 0) end_take(); }
}

// MARK: The waveform of a recording

enum { WAVE_BARS = 52, WAVE_CHUNK = 16384 };
static _Atomic uint64_t g_wave_turn; // Goes up with every request, which stops the measuring in progress.
static os_unfair_lock g_wave_lock = OS_UNFAIR_LOCK_INIT; // For what follows, which the worker shares.
static NSString *g_wave_next; // Only the newest request waits for the one worker.
static BOOL g_wave_working, g_wave_ready;
static float g_wave[WAVE_BARS];

// The loudness (RMS) of equal stretches as a share of the loudest one, as read_waveform has it for a WAV.
static BOOL measure(NSString *path, uint64_t turn, float bars[WAVE_BARS]) {
    AVAudioFile *file = [[AVAudioFile alloc] initForReading:[NSURL fileURLWithPath:path] error:NULL];
    AVAudioFramePosition length = file.length, at = 0;
    if (length < WAVE_BARS || length > INT32_MAX) return NO;
    AVAudioPCMBuffer *chunk = [[AVAudioPCMBuffer alloc] initWithPCMFormat:file.processingFormat frameCapacity:WAVE_CHUNK];
    float loudest = 0;
    for (int bar = 0; bar < WAVE_BARS; bar++) {
        AVAudioFramePosition first = at, end = (bar + 1) * length / WAVE_BARS;
        double power = 0;
        while (at < end) {
            if (g_wave_turn != turn || !read_frames(file, chunk, (AVAudioFrameCount)MIN(end - at, WAVE_CHUNK))) return NO;
            for (AVAudioChannelCount c = 0; c < chunk.format.channelCount; c++) {
                const float *samples = chunk.floatChannelData[c];
                for (AVAudioFrameCount i = 0; i < chunk.frameLength; i++) power += (double)samples[i] * samples[i];
            }
            at += chunk.frameLength;
        }
        bars[bar] = (float)sqrt(power / (double)(end - first));
        if (!isfinite(bars[bar])) return NO;
        loudest = MAX(loudest, bars[bar]);
    }
    for (int bar = 0; bar < WAVE_BARS && loudest > 0; bar++) bars[bar] /= loudest;
    return YES;
}

static void measure_requests(void) {
    for (;;) @autoreleasepool {
        float bars[WAVE_BARS];
        os_unfair_lock_lock(&g_wave_lock);
        NSString *path = g_wave_next;
        uint64_t turn = g_wave_turn;
        g_wave_next = nil;
        g_wave_working = path != nil;
        os_unfair_lock_unlock(&g_wave_lock);
        if (!path) return;
        BOOL measured = measure(path, turn, bars);
        os_unfair_lock_lock(&g_wave_lock);
        if (measured && turn == g_wave_turn) {
            memcpy(g_wave, bars, sizeof bars);
            g_wave_ready = YES;
        }
        os_unfair_lock_unlock(&g_wave_lock);
    }
}

// Forgets the last request and its result, then has the clip measured. An empty key only forgets.
void wblood_ui_wave_request(const uint8_t *home, size_t home_len, const uint8_t *key, size_t key_len) {
    @autoreleasepool {
        int fd = key_len ? open_clip(home, home_len, key, key_len, NULL) : -1;
        struct stat st;
        // macOS never closes an empty sound file that it was asked to read.
        NSString *path = fd >= 0 && fstat(fd, &st) == 0 && st.st_size ? path_of(fd) : nil;
        if (fd >= 0) close(fd);
        os_unfair_lock_lock(&g_wave_lock);
        g_wave_turn++;
        g_wave_next = path;
        g_wave_ready = NO;
        memset(g_wave, 0, sizeof g_wave);
        BOOL start = path && !g_wave_working;
        if (start) g_wave_working = YES;
        os_unfair_lock_unlock(&g_wave_lock);
        if (start) dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{ measure_requests(); });
    }
}

// Hands over the result once. Returns 0 while there is none.
uint64_t wblood_ui_wave_take(float *out, size_t cap) {
    if (cap < WAVE_BARS) return 0;
    os_unfair_lock_lock(&g_wave_lock);
    BOOL ready = g_wave_ready;
    if (ready) memcpy(out, g_wave, sizeof g_wave);
    g_wave_ready = NO;
    os_unfair_lock_unlock(&g_wave_lock);
    return ready ? WAVE_BARS : 0;
}

// A token for something the archive must save once, however often it is asked to.
void wblood_ui_fresh_key(uint8_t *out, size_t cap) {
    char key[KEY_LEN + 1];
    if (cap < KEY_LEN) return;
    new_key(key);
    memcpy(out, key, KEY_LEN);
}

// MARK: Thumbnails

// Small still pictures of stored photos, videos and the first page of a PDF, for the chat and the
// attachment sheet. One worker decodes them off the main thread, from the private copy only, never
// the file the person picked. At most THUMB_SLOTS are waiting, being made or ready at once, each no
// larger than THUMB_EDGE_MAX on a side, and nothing is written to disk. Only pixels leave here: no
// path, name or metadata.
#include "thumb_queue.h"
_Static_assert((int)THUMB_KEY == (int)KEY_LEN, "thumbnail keys must match the clip store");
// Pictures above this many pixels are not decoded at all, whatever ImageIO could do with them.
static const double kThumbSourcePixels = 120e6;
static const int64_t kThumbPDFPages = 100000;

static uint64_t thumb_kind(NSString *ext) {
    switch (kind_of(ext)) {
        case KIND_PHOTO: return THUMB_KIND_PHOTO;
        case KIND_VIDEO: return THUMB_KIND_VIDEO;
        case KIND_PDF: return THUMB_KIND_PDF;
        default: return THUMB_KIND_NONE;
    }
}

// Straight-alpha pixels of `image` scaled to fit `edge`, or NULL. `w` and `h` get its size.
static uint8_t *thumb_pixels(CGImageRef image, int edge, uint64_t *w, uint64_t *h) {
    size_t iw = image ? CGImageGetWidth(image) : 0, ih = image ? CGImageGetHeight(image) : 0;
    if (!iw || !ih) return NULL;
    double scale = MIN(1.0, (double)edge / (double)MAX(iw, ih));
    size_t tw = MAX((size_t)1, (size_t)llround(iw * scale)), th = MAX((size_t)1, (size_t)llround(ih * scale));
    uint8_t *rgba = calloc(tw * th, 4);
    if (!rgba) return NULL;
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef ctx = CGBitmapContextCreate(rgba, tw, th, 8, tw * 4, space, (CGBitmapInfo)kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    CGColorSpaceRelease(space);
    if (!ctx) { free(rgba); return NULL; }
    CGContextSetInterpolationQuality(ctx, kCGInterpolationHigh);
    CGContextDrawImage(ctx, CGRectMake(0, 0, tw, th), image);
    CGContextRelease(ctx);
    for (size_t i = 0; i < tw * th * 4; i += 4) {
        uint8_t a = rgba[i + 3];
        if (a == 0 || a == 255) continue;
        for (int c = 0; c < 3; c++) rgba[i + c] = (uint8_t)MIN(255, (rgba[i + c] * 255 + a / 2) / a);
    }
    *w = tw;
    *h = th;
    return rgba;
}

static CGImageRef thumb_photo(CGDataProviderRef sourceBytes, int edge) CF_RETURNS_RETAINED {
    CGImageSourceRef source = CGImageSourceCreateWithDataProvider(sourceBytes, (__bridge CFDictionaryRef)@{ (id)kCGImageSourceShouldCache : @NO });
    if (!source) return NULL;
    NSDictionary *meta = CFBridgingRelease(CGImageSourceCopyPropertiesAtIndex(source, 0, NULL));
    double w = [meta[(id)kCGImagePropertyPixelWidth] doubleValue], h = [meta[(id)kCGImagePropertyPixelHeight] doubleValue];
    CGImageRef image = NULL;
    if (w > 0 && h > 0 && w * h <= kThumbSourcePixels)
        image = CGImageSourceCreateThumbnailAtIndex(source, 0, (__bridge CFDictionaryRef)@{
            (id)kCGImageSourceCreateThumbnailFromImageAlways : @YES, (id)kCGImageSourceCreateThumbnailWithTransform : @YES,
            (id)kCGImageSourceThumbnailMaxPixelSize : @(edge), (id)kCGImageSourceShouldCacheImmediately : @YES });
    CFRelease(source);
    return image;
}

// A frame a second in, or the first one of a shorter video. `ms` gets its length. Only AVFoundation
// is linked, so times are built and read here rather than with CoreMedia's functions.
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
static CGImageRef thumb_video(NSURL *url, int edge, uint64_t *ms) CF_RETURNS_RETAINED {
    // A movie file can point at other files or addresses. Only its own contents are read.
    AVURLAsset *asset = [AVURLAsset URLAssetWithURL:url options:@{ AVURLAssetReferenceRestrictionsKey : @(AVAssetReferenceRestrictionForbidAll) }];
    __block CMTime length = { 0 };
    dispatch_semaphore_t loaded = dispatch_semaphore_create(0);
    [asset loadValuesAsynchronouslyForKeys:@[ @"duration" ] completionHandler:^{ dispatch_semaphore_signal(loaded); }];
    if (dispatch_semaphore_wait(loaded, dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC)) != 0) { [asset cancelLoading]; return NULL; }
    if ([asset statusOfValueForKey:@"duration" error:NULL] == AVKeyValueStatusLoaded) length = asset.duration;
    BOOL numeric = (length.flags & kCMTimeFlags_Valid) && !(length.flags & (kCMTimeFlags_PositiveInfinity | kCMTimeFlags_NegativeInfinity | kCMTimeFlags_Indefinite));
    double seconds = numeric && length.timescale > 0 ? (double)length.value / length.timescale : 0;
    *ms = seconds > 0 && seconds < 1e7 ? (uint64_t)llround(seconds * 1000) : 0;
    AVAssetImageGenerator *frames = [AVAssetImageGenerator assetImageGeneratorWithAsset:asset];
    frames.appliesPreferredTrackTransform = YES;
    frames.maximumSize = CGSizeMake(edge, edge);
    __block CGImageRef image = NULL;
    dispatch_semaphore_t made = dispatch_semaphore_create(0);
    NSObject *gate = [NSObject new];
    __block BOOL cancelled = NO;
    CMTime at = { .value = seconds > 2 ? 600 : 0, .timescale = 600, .flags = kCMTimeFlags_Valid, .epoch = 0 };
    [frames generateCGImageAsynchronouslyForTime:at completionHandler:^(CGImageRef frame, CMTime actual, NSError *error) {
        @synchronized (gate) { if (!cancelled && frame) image = CGImageRetain(frame); }
        dispatch_semaphore_signal(made);
    }];
    if (dispatch_semaphore_wait(made, dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_SEC)) != 0) {
        @synchronized (gate) { cancelled = YES; }
        [frames cancelAllCGImageGeneration];
    }
    return image;
}
#pragma clang diagnostic pop

// The first page on white. A locked PDF has none. `pages` gets how many it has.
static CGImageRef thumb_pdf(CGDataProviderRef source, int edge, uint64_t *pages) CF_RETURNS_RETAINED {
    CGPDFDocumentRef doc = CGPDFDocumentCreateWithProvider(source);
    if (!doc) return NULL;
    size_t count = CGPDFDocumentIsUnlocked(doc) ? CGPDFDocumentGetNumberOfPages(doc) : 0;
    CGPDFPageRef page = count ? CGPDFDocumentGetPage(doc, 1) : NULL;
    CGRect box = page ? CGPDFPageGetBoxRect(page, kCGPDFCropBox) : CGRectZero;
    int turn = page ? ((CGPDFPageGetRotationAngle(page) % 360) + 360) % 360 : 0;
    double bw = turn % 180 ? box.size.height : box.size.width, bh = turn % 180 ? box.size.width : box.size.height;
    CGImageRef image = NULL;
    if (page && bw >= 1 && bh >= 1 && bw < 1e6 && bh < 1e6) {
        double scale = (double)edge / MAX(bw, bh);
        size_t w = MAX((size_t)1, (size_t)llround(bw * scale)), h = MAX((size_t)1, (size_t)llround(bh * scale));
        CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        CGContextRef ctx = CGBitmapContextCreate(NULL, w, h, 8, w * 4, space, (CGBitmapInfo)kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
        CGColorSpaceRelease(space);
        if (ctx) {
            CGContextSetRGBFillColor(ctx, 1, 1, 1, 1);
            CGContextFillRect(ctx, CGRectMake(0, 0, w, h));
            CGContextTranslateCTM(ctx, w / 2.0, h / 2.0);
            CGContextRotateCTM(ctx, -turn * M_PI / 180.0);
            CGContextScaleCTM(ctx, scale, scale);
            CGContextTranslateCTM(ctx, -CGRectGetMidX(box), -CGRectGetMidY(box));
            CGContextClipToRect(ctx, box);
            CGContextDrawPDFPage(ctx, page);
            image = CGBitmapContextCreateImage(ctx);
            CGContextRelease(ctx);
        }
    }
    *pages = (uint64_t)MIN((int64_t)count, kThumbPDFPages);
    CGPDFDocumentRelease(doc);
    return image;
}

// A path can change while work waits. Decode images and PDFs through the descriptor
// we verified, reading only what the decoder asks for.
static size_t thumb_read(void *info, void *buf, off_t at, size_t count) {
    ssize_t n;
    do { n = pread((int)(intptr_t)info, buf, count, at); } while (n < 0 && errno == EINTR);
    return n < 0 ? 0 : (size_t)n;
}

static CGImageRef thumb_decode(int fd, struct stat st, int edge, ThumbDone *done) CF_RETURNS_RETAINED {
    if (done->kind == THUMB_KIND_VIDEO) {
        // AVFoundation needs a URL. Resolve a file reference and check its identity
        // before reading, keeping the descriptor open until decoding ends.
        NSString *path = path_of(fd);
        NSURL *url = path ? [NSURL fileURLWithPath:path isDirectory:NO].fileReferenceURL : nil;
        struct stat now;
        if (!url || lstat(url.fileSystemRepresentation, &now) != 0 ||
            now.st_dev != st.st_dev || now.st_ino != st.st_ino) return NULL;
        return thumb_video(url, edge, &done->ms);
    }
    CGDataProviderDirectCallbacks callbacks = { .version = 0, .getBytesAtPosition = thumb_read };
    CGDataProviderRef source = CGDataProviderCreateDirect((void *)(intptr_t)fd, st.st_size, &callbacks);
    if (!source) return NULL;
    CGImageRef image = done->kind == THUMB_KIND_PHOTO ? thumb_photo(source, edge)
                                                       : thumb_pdf(source, edge, &done->pages);
    CGDataProviderRelease(source);
    return image;
}

static void thumb_requests(void) {
    ThumbAsk ask;
    while (thumb_next(&ask)) @autoreleasepool {
        ThumbDone done = { .status = THUMB_MISSING };
        memcpy(done.key, ask.key, KEY_LEN);
        char name[NAME_CAP];
        int fd = -1;
        if (ask.store >= 0) {
            if (find_clip(ask.store, ask.key, KEY_LEN, name)) fd = open_own(ask.store, name);
            close(ask.store);
        }
        if (fd >= 0) {
            done.status = THUMB_PLAIN;
            done.kind = thumb_kind(@(name + KEY_LEN + 1));
            struct stat st;
            if (done.kind != THUMB_KIND_NONE && fstat(fd, &st) == 0 && st.st_size > 0 && st.st_size <= kMaxBytes) {
                CGImageRef image = thumb_decode(fd, st, ask.edge, &done);
                done.rgba = thumb_pixels(image, ask.edge, &done.w, &done.h);
                if (image) CGImageRelease(image);
                if (done.rgba) done.status = THUMB_READY;
            }
            close(fd);
        }
        thumb_finish(done);
    }
}

// The UI checks the private folder. Even the directory scan for the key runs on the worker.
uint64_t wblood_ui_thumb_request(const uint8_t *home, size_t home_len, const uint8_t *key, size_t key_len, uint64_t edge) {
    if (!is_key(key, key_len) || edge < 16 || edge > THUMB_EDGE_MAX) return 0;
    @autoreleasepool {
        int result = thumb_push(open_store(home, home_len), key, (int)edge);
        if (result == THUMB_START) dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{ thumb_requests(); });
        return result != THUMB_BUSY;
    }
}

// MARK: The viewer

// Links, web searches, services and sharing all leave the app, so none is offered.
@interface WBClipPDF : PDFView
@end
@implementation WBClipPDF
- (NSMenu *)menuForEvent:(NSEvent *)event { return nil; }
@end

// Its own object, because a PDFView that is its own delegate calls itself without end.
@interface WBClipLinks : NSObject <PDFViewDelegate>
@end
@implementation WBClipLinks
- (void)PDFViewWillClickOnLink:(PDFView *)sender withURL:(NSURL *)url {}
- (void)PDFViewOpenPDF:(PDFView *)sender forRemoteGoToAction:(PDFActionRemoteGoTo *)action {}
@end

@interface WBClipText : NSTextView
@end
@implementation WBClipText
- (NSMenu *)menuForEvent:(NSEvent *)event { return nil; }
@end

@interface WBClipWindow : NSWindow
@end
@implementation WBClipWindow
// Escape closes it whichever view inside has the keyboard.
- (void)sendEvent:(NSEvent *)e {
    if (e.type == NSEventTypeKeyDown && e.keyCode == 53) [self close];
    else [super sendEvent:e];
}
- (BOOL)performKeyEquivalent:(NSEvent *)e {
    BOOL plain = (e.modifierFlags & NSEventModifierFlagDeviceIndependentFlagsMask & ~NSEventModifierFlagCapsLock) == NSEventModifierFlagCommand;
    if (plain && [e.charactersIgnoringModifiers.lowercaseString isEqualToString:@"w"]) { [self close]; return YES; }
    return [super performKeyEquivalent:e];
}
- (void)close {
    if ([self.contentView isKindOfClass:AVPlayerView.class]) {
        [((AVPlayerView *)self.contentView).player pause];
        ((AVPlayerView *)self.contentView).player = nil;
    }
    if ([self.contentView isKindOfClass:NSImageView.class]) ((NSImageView *)self.contentView).animates = NO;
    [super close];
}
@end

// Upright pixels no longer than `edge` on a side, whatever the file claims to hold.
static CGImageRef decode_image(NSData *data, int edge) CF_RETURNS_RETAINED {
    CGImageSourceRef source = data ? CGImageSourceCreateWithData((__bridge CFDataRef)data, NULL) : NULL;
    if (!source) return NULL;
    CGImageRef image = CGImageSourceCreateThumbnailAtIndex(source, 0, (__bridge CFDictionaryRef)@{
        (id)kCGImageSourceCreateThumbnailFromImageAlways : @YES, (id)kCGImageSourceCreateThumbnailWithTransform : @YES,
        (id)kCGImageSourceThumbnailMaxPixelSize : @(edge), (id)kCGImageSourceShouldCacheImmediately : @YES });
    CFRelease(source);
    return image;
}

// Animated previews can need space for many decoded frames. Large or malformed
// GIFs use exactly the same bounded first-frame path as other photos.
static NSImage *animated_image(NSData *data) {
    if (data.length < 6 || data.length > (8 << 20) || memcmp(data.bytes, "GIF8", 4)) return nil;
    CGImageSourceRef frames = CGImageSourceCreateWithData((__bridge CFDataRef)data, NULL);
    if (!frames) return nil;
    size_t count = CGImageSourceGetCount(frames);
    NSDictionary *meta = CFBridgingRelease(CGImageSourceCopyProperties(frames, NULL));
    CFRelease(frames);
    NSDictionary *canvas = meta[(id)kCGImagePropertyGIFDictionary];
    size_t w = [canvas[(id)kCGImagePropertyGIFCanvasPixelWidth] unsignedIntegerValue];
    size_t h = [canvas[(id)kCGImagePropertyGIFCanvasPixelHeight] unsignedIntegerValue];
    if (count < 2 || count > 180 || !w || !h || w > 2048 || h > 2048 || w * h * count > 12000000) return nil;
    return [[NSImage alloc] initWithData:data];
}

static NSView *photo_view(NSData *data) {
    CGImageRef image = decode_image(data, 4096);
    if (!image) return nil;
    NSSize size = NSMakeSize(CGImageGetWidth(image) / 2.0, CGImageGetHeight(image) / 2.0);
    NSImage *motion = g_animate_gifs && !NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion ? animated_image(data) : nil;
    NSImageView *view = [NSImageView imageViewWithImage:motion ?: [[NSImage alloc] initWithCGImage:image size:size]];
    view.animates = motion != nil;
    CGImageRelease(image);
    view.frame = NSMakeRect(0, 0, MAX(size.width, 240), MAX(size.height, 180));
    view.imageScaling = NSImageScaleProportionallyUpOrDown;
    // Otherwise the picture's own size stops the window from getting smaller.
    for (NSLayoutConstraintOrientation way = NSLayoutConstraintOrientationHorizontal; way <= NSLayoutConstraintOrientationVertical; way++)
        [view setContentCompressionResistancePriority:1 forOrientation:way];
    return view;
}

static NSView *pdf_view(NSData *data) {
    PDFDocument *document = data ? [[PDFDocument alloc] initWithData:data] : nil;
    if (!document) return nil;
    WBClipPDF *view = [[WBClipPDF alloc] initWithFrame:NSMakeRect(0, 0, 720, 900)];
    static WBClipLinks *links; // The view does not keep it.
    if (!links) links = [WBClipLinks new];
    view.delegate = links;
    view.autoScales = YES;
    view.document = document;
    return view;
}

static NSView *text_view(NSData *data) {
    NSString *text;
    if (data.length > (NSUInteger)kMaxText || (data.length && ![NSString stringEncodingForData:data encodingOptions:nil convertedString:&text usedLossyConversion:NULL])) return nil;
    NSScrollView *scroll = [WBClipText scrollableTextView];
    scroll.frame = NSMakeRect(0, 0, 640, 720);
    NSTextView *view = scroll.documentView;
    view.editable = NO;
    view.richText = NO;
    view.font = [NSFont monospacedSystemFontOfSize:12 weight:NSFontWeightRegular];
    view.textContainerInset = NSMakeSize(16, 16);
    view.string = text ?: @"";
    return scroll;
}

static NSView *player_view(NSString *path, BOOL video) {
    // A movie file can point at other files or addresses. Only its own contents play.
    AVURLAsset *asset = path ? [AVURLAsset URLAssetWithURL:[NSURL fileURLWithPath:path]
                                                   options:@{ AVURLAssetReferenceRestrictionsKey : @(AVAssetReferenceRestrictionForbidAll) }] : nil;
    if (!asset.playable) return nil;
    AVPlayerView *view = [[AVPlayerView alloc] initWithFrame:video ? NSMakeRect(0, 0, 960, 600) : NSMakeRect(0, 0, 440, 96)];
    view.controlsStyle = AVPlayerViewControlsStyleInline;
    view.allowsVideoFrameAnalysis = NO;
    view.updatesNowPlayingInfoCenter = NO;
    view.player = [AVPlayer playerWithPlayerItem:[AVPlayerItem playerItemWithAsset:asset]];
    return view;
}

static NSView *view_of(int fd, ClipKind kind) {
    switch (kind) {
        case KIND_PHOTO: return photo_view(read_all(fd));
        case KIND_PDF: return pdf_view(read_all(fd));
        case KIND_TEXT: return text_view(read_all(fd));
        case KIND_VIDEO: case KIND_AUDIO: return player_view(path_of(fd), kind == KIND_VIDEO);
        case KIND_OTHER: return nil;
    }
}

static WBClipWindow *g_viewer;

void wblood_ui_media_options(uint64_t downloads, uint64_t animate) {
    g_prefer_downloads = downloads != 0;
    g_animate_gifs = animate != 0;
    if (!g_animate_gifs && [g_viewer.contentView isKindOfClass:NSImageView.class])
        ((NSImageView *)g_viewer.contentView).animates = NO;
}

void wblood_ui_clip_hide(void) {
    @autoreleasepool {
        [g_viewer close];
        g_viewer = nil;
    }
}

uint64_t wblood_ui_clip_show(const uint8_t *home, size_t home_len, const uint8_t *key, size_t key_len, const uint8_t *title,
                             size_t title_len) {
    if (hidden()) return CLIP_UNAVAILABLE;
    @autoreleasepool {
        NSString *ext;
        int fd = open_clip(home, home_len, key, key_len, &ext);
        if (fd < 0) return CLIP_MISSING;
        NSString *name = string_of(title, title_len) ?: @"";
        NSView *view = view_of(fd, kind_of(ext));
        close(fd);
        if (!view) return CLIP_UNSUPPORTED;
        wblood_ui_clip_hide();
        view.accessibilityLabel = name;
        NSSize room = NSScreen.mainScreen.visibleFrame.size, size = view.frame.size;
        CGFloat fit = room.width > 0 ? MIN(1, MIN(room.width * 0.8 / size.width, room.height * 0.8 / size.height)) : 1;
        g_viewer = [[WBClipWindow alloc] initWithContentRect:NSMakeRect(0, 0, size.width * fit, size.height * fit)
                                                    styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                                                              NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable
                                                      backing:NSBackingStoreBuffered defer:YES];
        g_viewer.releasedWhenClosed = NO;
        g_viewer.restorable = NO;
        g_viewer.tabbingMode = NSWindowTabbingModeDisallowed;
        g_viewer.title = name;
        g_viewer.contentView = view;
        [g_viewer center];
        [g_viewer makeKeyAndOrderFront:nil];
        return CLIP_OK;
    }
}

// MARK: The profile photo

// face.rgba is a FaceHeader, the round 128 by 128 photo and then the whole one, all from one decode. A
// single file, so a rename replaces both at once for every window. Only pixels are kept, never the
// picked file, its name or its metadata. WhatsBlood 0.2 wrote the round photo alone, without a header.
enum { FACE_EDGE = 128, FACE_BYTES = FACE_EDGE * FACE_EDGE * 4, FACE_LONGEST = 2048 };
typedef struct { char magic[8]; uint32_t width, height; } FaceHeader;
static const char kFaceMagic[] = "WBloodF1";

// Draws the image over all of `w` by `h` premultiplied sRGB pixels, top row first, cutting off what
// does not fit. `round` leaves only the circle, the shape wblood_ui_photos gives the sample faces.
static BOOL draw_face(CGImageRef image, size_t w, size_t h, BOOL round, uint8_t *rgba) {
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef ctx = CGBitmapContextCreate(rgba, w, h, 8, w * 4, space, (CGBitmapInfo)kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    CGColorSpaceRelease(space);
    if (!ctx) return NO;
    CGFloat iw = CGImageGetWidth(image), ih = CGImageGetHeight(image), scale = MAX(w / iw, h / ih);
    if (round) {
        CGContextAddEllipseInRect(ctx, CGRectMake(0, 0, w, h));
        CGContextClip(ctx);
    }
    CGContextSetInterpolationQuality(ctx, kCGInterpolationHigh);
    CGContextDrawImage(ctx, CGRectMake((w - iw * scale) / 2, (h - ih * scale) / 2, iw * scale, ih * scale), image);
    CGContextRelease(ctx);
    return YES;
}

// What face.rgba holds for the picked file, or nil when it is not a photo.
static NSData *face_of(NSData *picked) {
    CGImageRef image = decode_image(picked, FACE_LONGEST);
    if (!image) return nil;
    size_t w = CGImageGetWidth(image), h = CGImageGetHeight(image);
    NSMutableData *face = nil;
    if (w && h && w <= FACE_LONGEST && h <= FACE_LONGEST) {
        FaceHeader head = { .width = (uint32_t)w, .height = (uint32_t)h };
        memcpy(head.magic, kFaceMagic, sizeof head.magic);
        face = [NSMutableData dataWithLength:sizeof head + FACE_BYTES + w * h * 4];
        uint8_t *bytes = face.mutableBytes;
        memcpy(bytes, &head, sizeof head);
        if (!draw_face(image, FACE_EDGE, FACE_EDGE, YES, bytes + sizeof head) || !draw_face(image, w, h, NO, bytes + sizeof head + FACE_BYTES)) face = nil;
    }
    CGImageRelease(image);
    return face;
}

// Each window writes a draft of its own, so two that save at once never mix.
static BOOL save_face(int store, NSData *face) {
    char key[KEY_LEN + 1], draft[NAME_CAP];
    new_key(key);
    name_of(draft, YES, key, "rgba");
    int fd = openat(store, draft, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0) return NO;
    BOOL saved = write_all(fd, face.bytes, face.length) && fsync(fd) == 0;
    saved = close(fd) == 0 && saved && renameat(store, draft, store, kFace) == 0;
    if (!saved) unlinkat(store, draft, 0);
    return saved;
}

uint64_t wblood_ui_face_pick(const uint8_t *home, size_t home_len) {
    if (hidden()) return CLIP_UNAVAILABLE;
    @autoreleasepool {
        int store = open_store(home, home_len);
        if (store < 0) return CLIP_STORAGE;
        NSURL *url = ask_for_file(@[ UTTypeImage ]);
        int code = CLIP_CANCELLED, from = url ? open_picked(url, &code) : -1;
        if (from >= 0) {
            NSData *face = face_of(read_all(from));
            close(from);
            code = !face ? CLIP_UNSUPPORTED : save_face(store, face) ? CLIP_OK : CLIP_STORAGE;
        }
        close(store);
        return (uint64_t)code;
    }
}

static int open_face(const uint8_t *home, size_t home_len, struct stat *st) {
    @autoreleasepool {
        int store = open_store(home, home_len), fd = store < 0 ? -1 : open_own(store, kFace);
        if (store >= 0) close(store);
        if (fd >= 0 && fstat(fd, st) == 0) return fd;
        if (fd >= 0) close(fd);
        return -1;
    }
}

static BOOL read_at(int fd, void *out, size_t len, off_t at) {
    for (uint8_t *to = out; len;) {
        ssize_t n = pread(fd, to, len, at);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return NO;
        to += n;
        at += n;
        len -= (size_t)n;
    }
    return YES;
}

// Reads the size of the whole photo. A photo from WhatsBlood 0.2 has none, and 0 by 0 here.
static BOOL read_face(int fd, off_t size, FaceHeader *head) {
    *head = (FaceHeader){ 0 };
    if (size == FACE_BYTES) return YES;
    return read_at(fd, head, sizeof *head, 0) && memcmp(head->magic, kFaceMagic, sizeof head->magic) == 0 && head->width && head->height &&
           head->width <= FACE_LONGEST && head->height <= FACE_LONGEST &&
           size == (off_t)(sizeof *head + FACE_BYTES + (size_t)head->width * head->height * 4);
}

uint64_t wblood_ui_face_load(const uint8_t *home, size_t home_len, uint8_t *rgba, size_t cap) {
    if (cap < FACE_BYTES) return 0;
    struct stat st;
    FaceHeader head;
    int fd = open_face(home, home_len, &st);
    BOOL read = fd >= 0 && read_face(fd, st.st_size, &head) && read_at(fd, rgba, FACE_BYTES, head.width ? sizeof head : 0);
    if (fd >= 0) close(fd);
    return read ? FACE_BYTES : 0;
}

static int g_face = -1; // Open from wblood_ui_face_open to wblood_ui_face_read, so both see the same photo.
static size_t g_face_len;

// Puts the whole photo's width, height and whether it is the round one of WhatsBlood 0.2 in `out`, and returns
// how many bytes wblood_ui_face_read needs. Returns 0 when there is no photo.
uint64_t wblood_ui_face_open(const uint8_t *home, size_t home_len, uint64_t *out, size_t cap) {
    if (g_face >= 0) close(g_face);
    g_face = -1;
    if (cap < 3) return 0;
    struct stat st;
    FaceHeader head;
    int fd = open_face(home, home_len, &st);
    if (fd < 0) return 0;
    if (!read_face(fd, st.st_size, &head)) { close(fd); return 0; }
    out[0] = head.width ?: FACE_EDGE;
    out[1] = head.height ?: FACE_EDGE;
    out[2] = !head.width;
    g_face = fd;
    return g_face_len = (size_t)(out[0] * out[1] * 4);
}

// The pixels, with straight alpha as upload_image wants. The file has them premultiplied, as CoreGraphics draws.
uint64_t wblood_ui_face_read(uint8_t *rgba, size_t cap) {
    if (g_face < 0) return 0;
    struct stat st;
    // The whole photo is the end of the file, and all of one from WhatsBlood 0.2.
    BOOL read = cap >= g_face_len && fstat(g_face, &st) == 0 && read_at(g_face, rgba, g_face_len, st.st_size - (off_t)g_face_len);
    close(g_face);
    g_face = -1;
    if (!read) return 0;
    for (uint8_t *px = rgba, *end = rgba + g_face_len; px < end; px += 4) {
        unsigned a = px[3];
        if (a && a < 255) for (int c = 0; c < 3; c++) px[c] = (uint8_t)MIN((px[c] * 255 + a / 2) / a, 255);
    }
    return g_face_len;
}

// Differs after every change to the photo, by any window. 0 is no photo.
uint64_t wblood_ui_face_stamp(const uint8_t *home, size_t home_len) {
    struct stat st;
    int fd = open_face(home, home_len, &st);
    if (fd < 0) return 0;
    close(fd);
    uint64_t when = (uint64_t)st.st_mtimespec.tv_sec * NSEC_PER_SEC + (uint64_t)st.st_mtimespec.tv_nsec;
    return (st.st_ino * 0x9E3779B97F4A7C15u ^ when) ?: 1;
}

uint64_t wblood_ui_face_clear(const uint8_t *home, size_t home_len) {
    @autoreleasepool {
        int store = open_store(home, home_len);
        BOOL gone = store >= 0 && (unlinkat(store, kFace, 0) == 0 || errno == ENOENT);
        if (store >= 0) close(store);
        return gone;
    }
}
