// Measures what WhatsBlood keeps in its data folder, for the storage pages: the archive, and the store that
// clips.m writes. It reads names and sizes, never contents, never follows a link, and changes nothing.
// The folder is read beside the main thread. Everything else here belongs to the main thread.
#if !__has_feature(objc_arc)
#error "storage.m requires -fobjc-arc"
#endif
#import <Foundation/Foundation.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <os/lock.h>
#include <stdatomic.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

enum { DISK_KEY = 32, DISK_EXT = 16 };
// storage.blood names these.
enum { DISK_PHOTO = 1, DISK_VIDEO, DISK_AUDIO, DISK_DOCUMENT };
static const off_t kLargestClip = 256 << 20; // As clips.m has it. It opens nothing larger.
typedef struct { char key[DISK_KEY]; uint64_t kind, bytes; } DiskFile;

@interface WBDisk : NSObject {
@public
    BOOL failed;
    uint64_t archive, store;
    NSMutableData *files; // Of DiskFile, by key.
}
@end
@implementation WBDisk
@end

static _Atomic uint64_t g_disk_turn; // Goes up with every request, which stops the one in progress.
static os_unfair_lock g_disk_lock = OS_UNFAIR_LOCK_INIT; // For what follows, which the worker shares.
static NSString *g_disk_next; // Only the newest request waits for the one worker.
static BOOL g_disk_working;
static WBDisk *g_disk_found;
static WBDisk *g_disk_taken; // Main thread only, until its files are read.

// Whether it is a plain file of this person's, never a link of either kind.
static BOOL disk_file(int folder, const char *name, off_t *size) {
    struct stat st;
    if (fstatat(folder, name, &st, AT_SYMLINK_NOFOLLOW) != 0 || !S_ISREG(st.st_mode) || st.st_uid != geteuid() || st.st_nlink != 1) return NO;
    *size = st.st_size;
    return YES;
}

static int disk_folder(int parent, const char *path, mode_t forbidden) {
    int fd = openat(parent, path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    struct stat st;
    if (fd < 0 || (fstat(fd, &st) == 0 && st.st_uid == geteuid() && !(st.st_mode & forbidden))) return fd;
    close(fd);
    errno = EPERM;
    return -1;
}

// The extension in <key>.<extension>, or NULL for any other name.
static const char *disk_ext(const char *name) {
    for (int i = 0; i < DISK_KEY; i++) if (!((name[i] >= '0' && name[i] <= '9') || (name[i] >= 'a' && name[i] <= 'f'))) return NULL;
    const char *ext = name + DISK_KEY + 1;
    if (name[DISK_KEY] != '.' || !*ext || strlen(ext) > DISK_EXT) return NULL;
    for (const char *c = ext; *c; c++) if (!((*c >= '0' && *c <= '9') || (*c >= 'a' && *c <= 'z'))) return NULL;
    return ext;
}

static uint64_t disk_kind(NSString *ext, NSMutableDictionary<NSString *, NSNumber *> *known) {
    NSNumber *kind = known[ext];
    if (!kind) {
        UTType *type = [UTType typeWithFilenameExtension:ext];
        kind = @([type conformsToType:UTTypeImage] ? DISK_PHOTO : [type conformsToType:UTTypeMovie] ? DISK_VIDEO : [type conformsToType:UTTypeAudio] ? DISK_AUDIO : DISK_DOCUMENT);
        known[ext] = kind;
    }
    return kind.unsignedLongLongValue;
}

static BOOL measure_store(int folder, WBDisk *disk, uint64_t turn) {
    int fd = openat(folder, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    DIR *list = fd < 0 ? NULL : fdopendir(fd);
    if (!list) { if (fd >= 0) close(fd); return NO; }
    NSMutableDictionary *known = [NSMutableDictionary dictionary];
    for (struct dirent *e; g_disk_turn == turn && (e = readdir(list));) @autoreleasepool {
        BOOL draft = e->d_name[0] == '.', face = strcmp(e->d_name, "face.rgba") == 0;
        const char *ext = face ? NULL : disk_ext(e->d_name + draft);
        off_t size;
        if ((!face && !ext) || !disk_file(folder, e->d_name, &size)) continue;
        disk->store += (uint64_t)size;
        if (face || draft || size > kLargestClip) continue;
        DiskFile file = { .kind = disk_kind(@(ext), known), .bytes = (uint64_t)size };
        memcpy(file.key, e->d_name, DISK_KEY);
        [disk->files appendBytes:&file length:sizeof file];
    }
    closedir(list);
    // Two files with one key: clips.m opens neither.
    DiskFile *all = disk->files.mutableBytes;
    size_t count = disk->files.length / sizeof *all, kept = 0;
    if (count > 1) qsort_b(all, count, sizeof *all, ^(const void *a, const void *b) { return memcmp(a, b, DISK_KEY); });
    for (size_t i = 0, next; i < count; i = next) {
        for (next = i + 1; next < count && memcmp(all[i].key, all[next].key, DISK_KEY) == 0;) next++;
        if (next == i + 1) all[kept++] = all[i];
    }
    disk->files.length = kept * sizeof *all;
    return YES;
}

static WBDisk *measure_disk(NSString *home, uint64_t turn) {
    WBDisk *disk = [WBDisk new];
    disk->files = [NSMutableData data];
    int folder = disk_folder(AT_FDCWD, home.fileSystemRepresentation, 022), store = -1;
    off_t size;
    if (folder >= 0) for (NSString *name in @[ @"whatsblood.sqlite", @"whatsblood.sqlite-wal", @"whatsblood.sqlite-shm" ])
        if (disk_file(folder, name.UTF8String, &size)) disk->archive += (uint64_t)size;
    if (folder >= 0) store = disk_folder(folder, "clips", 077);
    // An archive without files has no folder for them.
    disk->failed = folder < 0 || (store < 0 ? errno != ENOENT : !measure_store(store, disk, turn));
    if (store >= 0) close(store);
    if (folder >= 0) close(folder);
    return disk;
}

static void measure_disks(void) {
    for (;;) @autoreleasepool {
        os_unfair_lock_lock(&g_disk_lock);
        NSString *home = g_disk_next;
        uint64_t turn = g_disk_turn;
        g_disk_next = nil;
        g_disk_working = home != nil;
        os_unfair_lock_unlock(&g_disk_lock);
        if (!home) return;
        WBDisk *disk = measure_disk(home, turn);
        os_unfair_lock_lock(&g_disk_lock);
        if (turn == g_disk_turn) g_disk_found = disk;
        os_unfair_lock_unlock(&g_disk_lock);
    }
}

// Has the archive folder `home` measured, in place of any request before it. Empty is the default folder,
// except in a snapshot or a probe, which has to name its own.
void wblood_ui_storage_scan(const uint8_t *home, size_t len) {
    @autoreleasepool {
        const char *snapshot = getenv("WBLOOD_SNAPSHOT"), *probe = getenv("WBLOOD_PROBE");
        BOOL hidden = (snapshot && *snapshot) || (probe && *probe);
        NSString *path = len && memchr(home, 0, len) ? nil : [[NSString alloc] initWithBytes:home length:len encoding:NSUTF8StringEncoding];
        if (path && !path.length && !hidden) path = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/WhatsBlood Offline"];
        if (![path hasPrefix:@"/"]) path = nil;
        os_unfair_lock_lock(&g_disk_lock);
        g_disk_turn++;
        g_disk_next = path;
        g_disk_found = nil;
        if (!path) {
            g_disk_found = [WBDisk new];
            g_disk_found->failed = YES;
        }
        BOOL start = path && !g_disk_working;
        if (start) g_disk_working = YES;
        os_unfair_lock_unlock(&g_disk_lock);
        g_disk_taken = nil;
        if (start) dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{ measure_disks(); });
    }
}

// Hands over the newest result once: 0 there is none yet, 1 measured, 2 not possible. `out` gets the bytes
// of the archive, those of the store, and how many files wblood_ui_storage_files has.
uint64_t wblood_ui_storage_found(uint64_t *out, size_t cap) {
    if (cap < 3) return 0;
    os_unfair_lock_lock(&g_disk_lock);
    WBDisk *disk = g_disk_found;
    g_disk_found = nil;
    os_unfair_lock_unlock(&g_disk_lock);
    if (!disk) return 0;
    g_disk_taken = disk->failed ? nil : disk;
    out[0] = disk->archive;
    out[1] = disk->store;
    out[2] = disk->files.length / sizeof(DiskFile);
    return disk->failed ? 2 : 1;
}

// The files a message can hold: 32 bytes of key for each, and its kind and size.
uint64_t wblood_ui_storage_files(uint8_t *keys, size_t keys_cap, uint64_t *facts, size_t facts_cap) {
    const DiskFile *all = g_disk_taken ? g_disk_taken->files.bytes : NULL;
    size_t count = g_disk_taken ? g_disk_taken->files.length / sizeof *all : 0;
    if (keys_cap < count * DISK_KEY || facts_cap < count * 2) return 0;
    for (size_t i = 0; i < count; i++) {
        memcpy(keys + i * DISK_KEY, all[i].key, DISK_KEY);
        facts[i * 2] = all[i].kind;
        facts[i * 2 + 1] = all[i].bytes;
    }
    g_disk_taken = nil;
    return count;
}
