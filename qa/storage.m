// Tests desktop/storage.m in a private folder. Build and run it from the repository's root:
//   clang -fobjc-arc -Wall -Wextra -Werror -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=undefined \
//     -mmacosx-version-min=15.0 -framework Foundation -framework UniformTypeIdentifiers qa/storage.m -o "$TMPDIR/storage" && "$TMPDIR/storage"
#import <Foundation/Foundation.h>
#include <time.h>
#define REQUIRE(...) do { if (!(__VA_ARGS__)) { fprintf(stderr, "Line %d failed: %s\n", __LINE__, #__VA_ARGS__); exit(1); } } while (0)
#import "../desktop/storage.m"

#define BYTES(s) (const uint8_t *)(s).UTF8String, strlen((s).UTF8String)
static NSFileManager *files;
static NSString *root, *home, *clips;

typedef struct { uint64_t code, archive, store, count; NSDictionary<NSString *, NSArray *> *files; } Found;

static NSString *key_of(int n) { return [NSString stringWithFormat:@"%032x", n]; }
static void put(NSString *path, size_t size) { REQUIRE([[NSMutableData dataWithLength:size] writeToFile:path atomically:NO]); }
static NSString *in_home(NSString *name) { return [home stringByAppendingPathComponent:name]; }
static NSString *in_clips(NSString *name) { return [clips stringByAppendingPathComponent:name]; }

static Found wait_found(void) {
    uint64_t out[3] = { 9, 9, 9 }, code = 0;
    for (int i = 0; i < 5000 && !(code = wblood_ui_storage_found(out, 3)); i++) usleep(1000);
    Found f = { .code = code, .archive = out[0], .store = out[1], .count = out[2] };
    REQUIRE(code && wblood_ui_storage_found(out, 3) == 0); // Once.
    if (code != 1) return f;
    NSMutableData *keys = [NSMutableData dataWithLength:f.count * 32], *facts = [NSMutableData dataWithLength:f.count * 16];
    REQUIRE(f.count == 0 || wblood_ui_storage_files(keys.mutableBytes, keys.length - 1, facts.mutableBytes, f.count * 2) == 0);
    REQUIRE(wblood_ui_storage_files(keys.mutableBytes, keys.length, facts.mutableBytes, f.count * 2) == f.count);
    REQUIRE(wblood_ui_storage_files(keys.mutableBytes, keys.length, facts.mutableBytes, f.count * 2) == 0);
    NSMutableDictionary *all = [NSMutableDictionary dictionary];
    for (uint64_t i = 0; i < f.count; i++) {
        NSString *key = [[NSString alloc] initWithBytes:(char *)keys.bytes + i * 32 length:32 encoding:NSASCIIStringEncoding];
        const uint64_t *fact = (const uint64_t *)facts.bytes + i * 2;
        all[key] = @[ @(fact[0]), @(fact[1]) ];
    }
    f.files = all;
    return f;
}
static Found scan(NSString *folder) { wblood_ui_storage_scan(BYTES(folder)); return wait_found(); }

static void test_kinds(void) {
    REQUIRE(wblood_ui_storage_found((uint64_t[3]){ 0 }, 3) == 0);
    // A new archive has no clips folder yet.
    put(in_home(@"whatsblood.sqlite"), 5000);
    Found f = scan(home);
    REQUIRE(f.code == 1 && f.archive == 5000 && f.store == 0 && f.count == 0);
    put(in_home(@"whatsblood.sqlite-wal"), 300);
    put(in_home(@"whatsblood.sqlite-shm"), 20);
    put(in_home(@"whatsblood.sqlite-old"), 7777);
    put(in_home(@"whatsblood.lock"), 7777);
    REQUIRE(mkdir(clips.fileSystemRepresentation, 0700) == 0);
    NSArray *exts = @[ @"jpg", @"HEIC", @"mov", @"mp4", @"m4a", @"mp3", @"pdf", @"csv", @"bin", @"zzz9" ];
    uint64_t kinds[] = { 1, 0, 2, 2, 3, 3, 4, 4, 4, 4 }, sum = 0;
    for (int i = 0; i < 10; i++) put(in_clips([NSString stringWithFormat:@"%@.%@", key_of(i), exts[i]]), 100 + i);
    f = scan(home);
    for (int i = 0; i < 10; i++) {
        // The store only makes lowercase extensions, so any other is not its file.
        if (!kinds[i]) { REQUIRE(!f.files[key_of(i)]); continue; }
        REQUIRE([f.files[key_of(i)] isEqual:@[ @(kinds[i]), @(100 + i) ]]);
        sum += 100 + i;
    }
    REQUIRE(f.archive == 5320 && f.count == 9 && f.store == sum);
}

static void test_strangers(void) {
    Found before = scan(home);
    NSString *outside = [root stringByAppendingPathComponent:@"outside"];
    put(outside, 1 << 20);
    // Links of either kind, folders, and names the store never makes.
    REQUIRE([files createSymbolicLinkAtPath:in_clips([key_of(50) stringByAppendingString:@".pdf"]) withDestinationPath:outside error:NULL]);
    REQUIRE(link(outside.fileSystemRepresentation, in_clips([key_of(51) stringByAppendingString:@".pdf"]).fileSystemRepresentation) == 0);
    REQUIRE(mkdir(in_clips([key_of(52) stringByAppendingString:@".pdf"]).fileSystemRepresentation, 0700) == 0);
    REQUIRE(mkfifo(in_clips([key_of(53) stringByAppendingString:@".pdf"]).fileSystemRepresentation, 0600) == 0);
    for (NSString *name in @[ @"notes.txt", @".DS_Store", @"face.rgba.bak", key_of(54), [key_of(55) stringByAppendingString:@"."],
                              [key_of(56) stringByAppendingString:@".a/b"].lastPathComponent, [key_of(57) stringByAppendingString:@".tar.gz"],
                              [[key_of(0xabc) uppercaseString] stringByAppendingString:@".pdf"], [key_of(58) stringByAppendingString:@".abcdefghijklmnopq"] ])
        put(in_clips(name), 4096);
    Found f = scan(home);
    REQUIRE(f.code == 1 && f.count == before.count && f.store == before.store && [f.files isEqual:before.files]);

    // The photo and a recording in progress take room, but no message holds them.
    put(in_clips(@"face.rgba"), 600);
    put(in_clips([NSString stringWithFormat:@".%@.m4a", key_of(60)]), 50);
    // Two files with one key can't be told apart, so neither is the message's.
    put(in_clips([key_of(61) stringByAppendingString:@".pdf"]), 7);
    put(in_clips([key_of(61) stringByAppendingString:@".png"]), 8);
    // Larger than any the store takes. Sparse, so it costs no room here.
    NSString *huge = in_clips([key_of(62) stringByAppendingString:@".mov"]);
    put(huge, 1);
    REQUIRE(truncate(huge.fileSystemRepresentation, (256 << 20) + 1) == 0);
    f = scan(home);
    REQUIRE(f.count == before.count && [f.files isEqual:before.files] && f.store == before.store + 665 + (256 << 20) + 1);
    REQUIRE([files removeItemAtPath:huge error:NULL]);
}

static void test_folders(void) {
    // Not a folder of ours, or none at all, is a failure and never a zero.
    REQUIRE(scan(@"").code == 2 && scan(@"relative").code == 2 && scan([root stringByAppendingPathComponent:@"none"]).code == 2);
    wblood_ui_storage_scan((const uint8_t *)"/tmp\0x", 6);
    REQUIRE(wait_found().code == 2);
    NSString *alias = [root stringByAppendingPathComponent:@"alias"];
    REQUIRE([files createSymbolicLinkAtPath:alias withDestinationPath:home error:NULL] && scan(alias).code == 2);
    NSString *swapped = [root stringByAppendingPathComponent:@"swapped"];
    REQUIRE(mkdir(swapped.fileSystemRepresentation, 0700) == 0 && scan(swapped).code == 1);
    REQUIRE([files createSymbolicLinkAtPath:[swapped stringByAppendingPathComponent:@"clips"] withDestinationPath:clips error:NULL]);
    REQUIRE(scan(swapped).code == 2);
    REQUIRE([files createSymbolicLinkAtPath:[root stringByAppendingPathComponent:@"swapped/whatsblood.sqlite"] withDestinationPath:in_home(@"whatsblood.sqlite") error:NULL]);
    REQUIRE([files removeItemAtPath:[swapped stringByAppendingPathComponent:@"clips"] error:NULL]);
    Found f = scan(swapped);
    REQUIRE(f.code == 1 && f.archive == 0);
    REQUIRE(chmod(swapped.fileSystemRepresentation, 0777) == 0 && scan(swapped).code == 2);
}

static void test_many(void) {
    NSString *big = [root stringByAppendingPathComponent:@"big"], *store = [big stringByAppendingPathComponent:@"clips"];
    REQUIRE(mkdir(big.fileSystemRepresentation, 0700) == 0 && mkdir(store.fileSystemRepresentation, 0700) == 0);
    for (int i = 0; i < 5000; i++) {
        int fd = open([store stringByAppendingPathComponent:[key_of(i) stringByAppendingString:i % 2 ? @".jpg" : @".m4a"]].fileSystemRepresentation, O_CREAT | O_WRONLY, 0600);
        REQUIRE(fd >= 0 && ftruncate(fd, i) == 0 && close(fd) == 0);
    }
    uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    wblood_ui_storage_scan(BYTES(big));
    double asked = (clock_gettime_nsec_np(CLOCK_MONOTONIC) - start) / 1e6;
    Found f = wait_found();
    double all = (clock_gettime_nsec_np(CLOCK_MONOTONIC) - start) / 1e6;
    REQUIRE(f.code == 1 && f.count == 5000 && f.store == 5000ull * 4999 / 2 && [f.files[key_of(4999)] isEqual:@[ @1, @4999 ]]);
    // Only the newest request answers, however many there were.
    for (int i = 0; i < 200; i++) wblood_ui_storage_scan(BYTES(i % 2 ? home : big));
    f = wait_found();
    REQUIRE(f.archive == 5320);
    usleep(50000);
    REQUIRE(wblood_ui_storage_found((uint64_t[3]){ 0 }, 3) == 0);
    fprintf(stderr, "5000 files: asking %.2f ms, measured %.0f ms\n", asked, all);
}

int main(void) {
    @autoreleasepool {
        files = NSFileManager.defaultManager;
        char folder[] = "/private/tmp/wblood-storage.XXXXXX";
        REQUIRE(mkdtemp(folder));
        root = @(folder);
        home = [root stringByAppendingPathComponent:@"home"];
        clips = in_home(@"clips");
        REQUIRE(mkdir(home.fileSystemRepresentation, 0700) == 0);
        setenv("WBLOOD_SNAPSHOT", "/tmp/out", 1);
        test_kinds();
        test_strangers();
        test_folders();
        test_many();
        char path[PATH_MAX];
        for (int fd = 0; fd < 256; fd++) REQUIRE(fcntl(fd, F_GETPATH, path) != 0 || ![@(path) hasPrefix:root]);
        REQUIRE([files removeItemAtPath:root error:NULL]);
        puts("{\"ok\":true}");
    }
    return 0;
}
