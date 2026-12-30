// The same file operations as the native app, in a private, throwaway directory.
#include "../desktop/settings_io.c"
#include <assert.h>
#include <signal.h>
#include <string.h>
#include <sys/resource.h>

int wblood_ui_settings_folder(void) {
    return open(".", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
}

// Model an editor finishing a save just as the first write runs out of space.
static void save_from_editor(int signo) {
    (void)signo;
    if (rename("editor.json", "theme.json") != 0) _exit(1);
}

static void failed_starter(void) {
    const char edit[] = "{\"name\":\"Mine\"}";
    int fd = open("editor.json", O_CREAT | O_EXCL | O_WRONLY, 0600);
    assert(fd >= 0 && write(fd, edit, sizeof(edit) - 1) == sizeof(edit) - 1 && close(fd) == 0);
    struct rlimit original;
    assert(getrlimit(RLIMIT_FSIZE, &original) == 0);
    struct rlimit limit = {1, original.rlim_max};
    assert(signal(SIGXFSZ, save_from_editor) != SIG_ERR && setrlimit(RLIMIT_FSIZE, &limit) == 0);
    assert(!wblood_ui_theme_create((const uint8_t *)"{}", 2));
    assert(setrlimit(RLIMIT_FSIZE, &original) == 0 && signal(SIGXFSZ, SIG_DFL) != SIG_ERR);
    uint8_t saved[sizeof(edit)];
    assert(wblood_ui_theme_load(saved, sizeof(saved)) == sizeof(edit) - 1);
    assert(!memcmp(saved, edit, sizeof(edit) - 1) && unlink("theme.json") == 0);
}

int main(void) {
    char temp[] = "build/prefs.XXXXXXXX";
    int cwd = open(".", O_RDONLY | O_DIRECTORY);
    assert(cwd >= 0 && mkdtemp(temp) && chdir(temp) == 0);
    alarm(5);
    uint8_t data[65536] = "{\"name\":\"Alex\"}", out[65536];
    const char *file = "preferences.json", *lock = "preferences.lock";
    assert(wblood_ui_settings_stamp() == 0);
    assert(!wblood_ui_settings_save(data, sizeof(data)));
    assert(wblood_ui_settings_lock() && !wblood_ui_settings_lock());
    assert(!wblood_ui_settings_save(data, 0) && !wblood_ui_settings_save(data, sizeof(data) + 1));
    assert(wblood_ui_settings_save(data, sizeof(data)));
    wblood_ui_settings_unlock();
    struct stat st;
    assert(stat(file, &st) == 0 && (st.st_mode & 0777) == 0600);
    const uint64_t stamp = wblood_ui_settings_stamp();
    assert(stamp && stamp != UINT64_MAX);
    assert(!wblood_ui_settings_load(out, sizeof(out) - 1));
    assert(wblood_ui_settings_load(out, sizeof(out)) == sizeof(data) && !memcmp(data, out, sizeof(out)));
    int held = open(lock, O_RDWR);
    assert(held >= 0 && flock(held, LOCK_EX | LOCK_NB) == 0);
    assert(!wblood_ui_settings_lock());
    close(held);
    assert(wblood_ui_settings_lock() && wblood_ui_settings_save(data, 15));
    assert(stamp != wblood_ui_settings_stamp());
    wblood_ui_settings_unlock();
    assert(rename(file, "untouched") == 0 && symlink("untouched", file) == 0);
    assert(wblood_ui_settings_stamp() == UINT64_MAX && !wblood_ui_settings_load(out, sizeof(out)));
    assert(wblood_ui_settings_lock() && !wblood_ui_settings_save(data, 2));
    wblood_ui_settings_unlock();
    assert(lstat(file, &st) == 0 && S_ISLNK(st.st_mode));
    assert(stat("untouched", &st) == 0 && st.st_size == 15);
    assert(unlink(file) == 0 && mkfifo(file, 0600) == 0);
    assert(wblood_ui_settings_stamp() == UINT64_MAX && !wblood_ui_settings_load(out, sizeof(out)));
    assert(unlink(lock) == 0 && mkfifo(lock, 0600) == 0 && !wblood_ui_settings_lock());
    assert(unlink(lock) == 0 && symlink("untouched", lock) == 0 && !wblood_ui_settings_lock());
    assert(unlink(lock) == 0 && unlink(file) == 0 && unlink("untouched") == 0);
    // Reset must not move an unrelated folder or link that happens to have the theme's name.
    assert(mkdir("theme.json", 0700) == 0);
    assert(!wblood_ui_theme_reset() && rmdir("theme.json") == 0);
    assert(symlink("elsewhere", "theme.json") == 0);
    assert(!wblood_ui_theme_reset() && unlink("theme.json") == 0);
    failed_starter();
    assert(wblood_ui_theme_create(data, 15) && wblood_ui_theme_create(data, 2));
    assert(wblood_ui_theme_load(out, sizeof(out)) == 15);
    assert(wblood_ui_theme_reset() == 1 && wblood_ui_theme_create(data, 2) && wblood_ui_theme_reset() == 2);
    assert(stat("theme-old-1.json", &st) == 0 && st.st_size == 15 && (st.st_mode & 0777) == 0600);
    assert(stat("theme-old-2.json", &st) == 0 && st.st_size == 2);
    assert(unlink("theme-old-1.json") == 0 && unlink("theme-old-2.json") == 0);
    assert(fchdir(cwd) == 0 && rmdir(temp) == 0);
    close(cwd);
    puts("Settings I/O passed round-trip, permissions, contention, replacement, link and pipe checks");
    return 0;
}
