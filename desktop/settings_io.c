// Settings are shared by the main window and detached chats. Lock the whole
// read/merge/replace operation and never block the UI waiting for another writer.
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

extern int fio_ui_settings_folder(void);
static const char settings_file[] = "preferences.json";
static int settings_lock_fd = -1;
static int settings_dir_fd = -1;

static int regular_settings(const struct stat *st) {
    return S_ISREG(st->st_mode) && st->st_nlink == 1 && st->st_uid == geteuid();
}

// Zero means missing. A path which cannot safely be read must never look like a first launch.
uint64_t fio_ui_settings_stamp(void) {
    int fd = settings_dir_fd >= 0 ? settings_dir_fd : fio_ui_settings_folder();
    if (fd < 0) return UINT64_MAX;
    struct stat st;
    int ok = fstatat(fd, settings_file, &st, AT_SYMLINK_NOFOLLOW);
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

uint64_t fio_ui_settings_lock(void) {
    if (settings_lock_fd >= 0) return 0;
    int dir = fio_ui_settings_folder();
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

void fio_ui_settings_unlock(void) {
    if (settings_lock_fd >= 0) close(settings_lock_fd);
    if (settings_dir_fd >= 0) close(settings_dir_fd);
    settings_lock_fd = settings_dir_fd = -1;
}

uint64_t fio_ui_settings_load(uint8_t *out, size_t capacity) {
    int dir = settings_dir_fd >= 0 ? settings_dir_fd : fio_ui_settings_folder();
    if (dir < 0) return 0;
    int fd = openat(dir, settings_file, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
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

uint64_t fio_ui_settings_save(const uint8_t *bytes, size_t len) {
    int dir = settings_dir_fd;
    if (dir < 0 || !len || len > 64 * 1024) return 0;
    struct stat st;
    if (fstatat(dir, settings_file, &st, AT_SYMLINK_NOFOLLOW) == 0) {
        if (!regular_settings(&st)) return 0;
    } else if (errno != ENOENT) return 0;
    char name[64];
    snprintf(name, sizeof(name), ".preferences-%08x%08x", arc4random(), arc4random());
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
    if (close(fd) == 0 && complete && renameat(dir, name, dir, settings_file) == 0) return 1;
    unlinkat(dir, name, 0);
    return 0;
}
