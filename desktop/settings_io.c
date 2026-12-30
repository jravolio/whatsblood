// Settings are shared by the main window and detached chats. Lock the whole
// read/merge/replace operation and never block the UI waiting for another writer.
#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE
#endif
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

extern int wblood_ui_settings_folder(void);
static const char settings_file[] = "preferences.json";
// The person writes this one in an editor. The app only creates it, reads it and moves it aside.
static const char theme_file[] = "theme.json";
static int settings_lock_fd = -1;
static int settings_dir_fd = -1;

static int regular_settings(const struct stat *st) {
    return S_ISREG(st->st_mode) && st->st_nlink == 1 && st->st_uid == geteuid();
}

// Zero means missing. A path which cannot safely be read must never look like a first launch.
static uint64_t stamp_of(const char *file, uint64_t no_folder) {
    int fd = settings_dir_fd >= 0 ? settings_dir_fd : wblood_ui_settings_folder();
    if (fd < 0) return no_folder;
    struct stat st;
    int ok = fstatat(fd, file, &st, AT_SYMLINK_NOFOLLOW);
    int why = errno;
    if (settings_dir_fd < 0) close(fd);
    if (ok != 0) return why == ENOENT ? 0 : UINT64_MAX;
    if (!regular_settings(&st)) return UINT64_MAX;
    // Two rapid replacements can reuse an inode before an inactive window polls.
#ifdef __APPLE__
    struct timespec changed = st.st_ctimespec;
#else
    struct timespec changed = st.st_ctim;
#endif
    uint64_t stamp = (uint64_t)st.st_ino ^ ((uint64_t)changed.tv_sec << 32) ^ (uint64_t)changed.tv_nsec;
    return stamp ? stamp : 1;
}

uint64_t wblood_ui_settings_stamp(void) { return stamp_of(settings_file, UINT64_MAX); }

uint64_t wblood_ui_settings_lock(void) {
    if (settings_lock_fd >= 0) return 0;
    int dir = wblood_ui_settings_folder();
    if (dir < 0) return 0;
    int fd = openat(dir, "preferences.lock", O_CREAT | O_WRONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK, 0600);
    struct stat st;
    if (fd < 0 || fstat(fd, &st) != 0 || !regular_settings(&st) || flock(fd, LOCK_EX | LOCK_NB) != 0) {
        if (fd >= 0) close(fd);
        close(dir);
        return 0;
    }
    settings_dir_fd = dir;
    settings_lock_fd = fd;
    return 1;
}

void wblood_ui_settings_unlock(void) {
    if (settings_lock_fd >= 0) close(settings_lock_fd);
    if (settings_dir_fd >= 0) close(settings_dir_fd);
    settings_lock_fd = settings_dir_fd = -1;
}

static uint64_t load_from(const char *file, uint8_t *out, size_t capacity) {
    int dir = settings_dir_fd >= 0 ? settings_dir_fd : wblood_ui_settings_folder();
    if (dir < 0) return 0;
    int fd = openat(dir, file, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (settings_dir_fd < 0) close(dir);
    if (fd < 0) return 0;
    struct stat st;
    if (fstat(fd, &st) != 0 || !regular_settings(&st) || st.st_size <= 0 || (uint64_t)st.st_size > capacity) {
        close(fd);
        return 0;
    }
    size_t used = 0;
    while (used < (size_t)st.st_size) {
        ssize_t n = read(fd, out + used, (size_t)st.st_size - used);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) { close(fd); return 0; }
        used += (size_t)n;
    }
    close(fd);
    return used;
}

// A failed write must never remove a file an editor has just put at the destination.
static int write_temp(int dir, char *name, size_t capacity, const uint8_t *bytes, size_t len) {
    snprintf(name, capacity, ".preferences-%08x%08x", arc4random(), arc4random());
    int fd = openat(dir, name, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0) return 0;
    size_t used = 0;
    while (used < len) {
        ssize_t n = write(fd, bytes + used, len - used);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) break;
        used += (size_t)n;
    }
    int complete = used == len && fsync(fd) == 0;
    if (close(fd) == 0 && complete) return 1;
    unlinkat(dir, name, 0);
    return 0;
}

uint64_t wblood_ui_settings_load(uint8_t *out, size_t capacity) { return load_from(settings_file, out, capacity); }

uint64_t wblood_ui_settings_save(const uint8_t *bytes, size_t len) {
    int dir = settings_dir_fd;
    if (dir < 0 || !len || len > 64 * 1024) return 0;
    struct stat st;
    if (fstatat(dir, settings_file, &st, AT_SYMLINK_NOFOLLOW) == 0) {
        if (!regular_settings(&st)) return 0;
    } else if (errno != ENOENT) return 0;
    char name[64];
    if (!write_temp(dir, name, sizeof(name), bytes, len)) return 0;
    if (renameat(dir, name, dir, settings_file) == 0) return 1;
    unlinkat(dir, name, 0);
    return 0;
}

// A person who has no folder yet, or none for this run, simply has no look of their own.
uint64_t wblood_ui_theme_stamp(void) { return stamp_of(theme_file, 0); }

uint64_t wblood_ui_theme_load(uint8_t *out, size_t capacity) { return load_from(theme_file, out, capacity); }

static int move_new(int dir, const char *from, const char *to) {
#ifdef __APPLE__
    return renameatx_np(dir, from, dir, to, RENAME_EXCL);
#else
    return renameat2(dir, from, dir, to, RENAME_NOREPLACE);
#endif
}

// Writes a first file. One that is already there, whatever it is, is left alone.
uint64_t wblood_ui_theme_create(const uint8_t *bytes, size_t len) {
    int dir = wblood_ui_settings_folder();
    if (dir < 0) return 0;
    struct stat st;
    int ready = fstatat(dir, theme_file, &st, AT_SYMLINK_NOFOLLOW) == 0;
    char name[64];
    if (!ready && errno == ENOENT && write_temp(dir, name, sizeof(name), bytes, len)) {
        ready = move_new(dir, name, theme_file) == 0;
        if (!ready) {
            ready = errno == EEXIST;
            unlinkat(dir, name, 0);
        }
    }
    close(dir);
    return (uint64_t)ready;
}

// Puts the file aside as theme-old-N.json and answers N. Nothing is ever deleted or replaced.
uint64_t wblood_ui_theme_reset(void) {
    int dir = wblood_ui_settings_folder();
    if (dir < 0) return 0;
    struct stat source;
    if (fstatat(dir, theme_file, &source, AT_SYMLINK_NOFOLLOW) != 0 || !regular_settings(&source)) {
        close(dir);
        return 0;
    }
    uint64_t kept = 0;
    for (int n = 1; n < 1000 && !kept; n++) {
        char name[32];
        snprintf(name, sizeof(name), "theme-old-%d.json", n);
        if (move_new(dir, theme_file, name) == 0) kept = (uint64_t)n;
        else if (errno != EEXIST) break;
    }
    close(dir);
    return kept;
}
