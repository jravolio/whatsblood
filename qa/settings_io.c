// The same file operations as the native app, in a private, throwaway directory.
#include <assert.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>
#include "../desktop/settings_io.c"

int fio_ui_settings_folder(void) {
    return open(".", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
}

int main(void) {
    char temp[] = "build/prefs.XXXXXXXX";
    int cwd = open(".", O_RDONLY | O_DIRECTORY);
    assert(cwd >= 0 && mkdtemp(temp) && chdir(temp) == 0);
    alarm(5);
    uint8_t data[65536] = "{\"name\":\"Alex\"}", out[65536];
    const char *file = "preferences.json", *lock = "preferences.lock";
    assert(fio_ui_settings_stamp() == 0);
    assert(!fio_ui_settings_save(data, sizeof(data)));
    assert(fio_ui_settings_lock() && !fio_ui_settings_lock());
    assert(!fio_ui_settings_save(data, 0) && !fio_ui_settings_save(data, sizeof(data) + 1));
    assert(fio_ui_settings_save(data, sizeof(data)));
    fio_ui_settings_unlock();
    struct stat st;
    assert(stat(file, &st) == 0 && (st.st_mode & 0777) == 0600);
    const uint64_t stamp = fio_ui_settings_stamp();
    assert(stamp && stamp != UINT64_MAX);
    assert(!fio_ui_settings_load(out, sizeof(out) - 1));
    assert(fio_ui_settings_load(out, sizeof(out)) == sizeof(data) && !memcmp(data, out, sizeof(out)));
    int held = open(lock, O_RDWR);
    assert(held >= 0 && flock(held, LOCK_EX | LOCK_NB) == 0);
    assert(!fio_ui_settings_lock());
    close(held);
    assert(fio_ui_settings_lock() && fio_ui_settings_save(data, 15));
    assert(stamp != fio_ui_settings_stamp());
    fio_ui_settings_unlock();
    assert(rename(file, "untouched") == 0 && symlink("untouched", file) == 0);
    assert(fio_ui_settings_stamp() == UINT64_MAX && !fio_ui_settings_load(out, sizeof(out)));
    assert(fio_ui_settings_lock() && !fio_ui_settings_save(data, 2));
    fio_ui_settings_unlock();
    assert(lstat(file, &st) == 0 && S_ISLNK(st.st_mode));
    assert(stat("untouched", &st) == 0 && st.st_size == 15);
    assert(unlink(file) == 0 && mkfifo(file, 0600) == 0);
    assert(fio_ui_settings_stamp() == UINT64_MAX && !fio_ui_settings_load(out, sizeof(out)));
    assert(unlink(lock) == 0 && mkfifo(lock, 0600) == 0 && !fio_ui_settings_lock());
    assert(unlink(lock) == 0 && symlink("untouched", lock) == 0 && !fio_ui_settings_lock());
    assert(unlink(lock) == 0 && unlink(file) == 0 && unlink("untouched") == 0);
    assert(fchdir(cwd) == 0 && rmdir(temp) == 0);
    close(cwd);
    puts("Settings I/O passed round-trip, permissions, contention, replacement, link and pipe checks");
    return 0;
}
