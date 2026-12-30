#include "common.h"

#include <errno.h>
#include <fcntl.h>
#include <libproc.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/proc.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

char wblood_error[1024];

bool wblood_fail(const char *format, ...) {
    va_list args;
    va_start(args, format);
    vsnprintf(wblood_error, sizeof wblood_error, format, args);
    va_end(args);
    return false;
}

double wblood_now(void) { return (double)clock_gettime_nsec_np(CLOCK_UPTIME_RAW) / 1e9; }

bool proc_identify(pid_t pid, Proc *out) {
    struct proc_bsdinfo info;
    *out = (Proc){0};
    if (pid <= 0 || proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &info, sizeof info) != (int)sizeof info) return false;
    if (info.pbi_status == SZOMB) return false;
    *out = (Proc){.pid = pid, .sec = info.pbi_start_tvsec, .usec = info.pbi_start_tvusec};
    return true;
}

bool proc_same(const Proc *a, const Proc *b) { return a->pid == b->pid && a->sec == b->sec && a->usec == b->usec; }

bool proc_alive(const Proc *proc) {
    Proc now;
    return proc_identify(proc->pid, &now) && proc_same(&now, proc);
}

void session_write(int fd, const Session *s) {
    char text[256];
    memset(text, ' ', sizeof text);
    int n = snprintf(text, sizeof text, "wblood1 %d %llu %llu %d %llu %llu %d %llu %llu %d", s->ui.pid, s->ui.sec, s->ui.usec,
                     s->supervisor.pid, s->supervisor.sec, s->supervisor.usec, s->engine.pid, s->engine.sec,
                     s->engine.usec, s->once);
    text[n] = ' ';
    text[sizeof text - 1] = '\n';
    (void)pwrite(fd, text, sizeof text, 0);
}

bool session_read(int fd, Session *s) {
    char text[257] = {0};
    if (pread(fd, text, 256, 0) != 256) return false;
    return sscanf(text, "wblood1 %d %llu %llu %d %llu %llu %d %llu %llu %d", &s->ui.pid, &s->ui.sec, &s->ui.usec,
                  &s->supervisor.pid, &s->supervisor.sec, &s->supervisor.usec, &s->engine.pid, &s->engine.sec,
                  &s->engine.usec, &s->once) == 10;
}

// Anyone who can write to an ancestor could swap the folder, so each one must belong to root
// or this user and be closed to others, or be sticky like /tmp.
static bool trusted_ancestors(const char *real) {
    char prefix[PATH_MAX];
    size_t length = strlen(real);
    for (size_t i = 0; i <= length; i++) {
        if (i != 0 && real[i] != '/' && real[i] != 0) continue;
        size_t end = i == 0 ? 1 : i;
        memcpy(prefix, real, end);
        prefix[end] = 0;
        struct stat st;
        if (lstat(prefix, &st) != 0) return wblood_fail("Cannot inspect %s: %s.", prefix, strerror(errno));
        if (!S_ISDIR(st.st_mode) || (st.st_uid != 0 && st.st_uid != getuid()) ||
            ((st.st_mode & 022) && !(st.st_mode & S_ISVTX)))
            return wblood_fail("%s can be changed by other users.", prefix);
    }
    return true;
}

int open_private_dir(const char *path, bool create) {
    char parent[PATH_MAX], real[PATH_MAX];
    size_t length = strlen(path);
    if (path[0] != '/' || length < 2 || length >= sizeof parent || path[length - 1] == '/' || strstr(path, "//") ||
        strstr(path, "/../") || strstr(path, "/./")) {
        wblood_fail("%s is not a plain absolute path.", path);
        return -1;
    }
    const char *leaf = path_leaf(path);
    if (strcmp(leaf, ".") == 0 || strcmp(leaf, "..") == 0) {
        wblood_fail("%s is not a plain absolute path.", path);
        return -1;
    }
    size_t parent_length = (size_t)(leaf - path) > 1 ? (size_t)(leaf - path) - 1 : 1;
    memcpy(parent, path, parent_length);
    parent[parent_length] = 0;
    if (!realpath(parent, real)) {
        wblood_fail("Cannot open %s: %s.", parent, strerror(errno));
        return -1;
    }
    if (!trusted_ancestors(real)) return -1;
    int parent_fd = open(real, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (parent_fd < 0) {
        wblood_fail("Cannot open %s: %s.", parent, strerror(errno));
        return -1;
    }
    if (create && mkdirat(parent_fd, leaf, 0700) != 0 && errno != EEXIST) {
        wblood_fail("Cannot create %s: %s.", path, strerror(errno));
        close(parent_fd);
        return -1;
    }
    int fd = openat(parent_fd, leaf, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    int reason = errno;
    close(parent_fd);
    if (fd < 0) {
        if (reason == ELOOP || reason == ENOTDIR) wblood_fail("%s is a symlink or not a folder.", path);
        else wblood_fail("Cannot open %s: %s.", path, strerror(reason));
        return -1;
    }
    struct stat st;
    if (fstat(fd, &st) != 0 || st.st_uid != getuid() || (st.st_mode & 077)) {
        wblood_fail("%s must belong to you and be closed to other users (mode 700).", path);
        close(fd);
        return -1;
    }
    return fd;
}

int open_private_file(int dir, const char *name, int flags) {
    // O_NONBLOCK keeps a planted FIFO from hanging the open.
    int fd = openat(dir, name, flags | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC, 0600);
    if (fd < 0) {
        int reason = errno;
        if (reason == ELOOP) wblood_fail("%s is a symlink.", name);
        else wblood_fail("Cannot open %s: %s.", name, strerror(reason));
        errno = reason;
        return -1;
    }
    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_uid != getuid() || st.st_nlink > 1) {
        wblood_fail("%s is not a private file.", name);
        close(fd);
        errno = EPERM;
        return -1;
    }
    return fd;
}

bool file_starts_with(int fd, const char *prefix, bool or_empty) {
    char head[32];
    size_t length = strlen(prefix);
    ssize_t n = pread(fd, head, length, 0);
    return (n == 0 && or_empty) || (n == (ssize_t)length && memcmp(head, prefix, length) == 0);
}

int lock_file(int dir, const char *name, bool *busy) {
    *busy = false;
    for (int attempt = 0; attempt < 100; attempt++) {
        int fd = open_private_file(dir, name, O_RDWR | O_CREAT);
        if (fd < 0 && errno == ENOENT) {
            // macOS can report this while another process is creating the same file.
            usleep(1000);
            continue;
        }
        if (fd < 0) return -1;
        if (flock(fd, LOCK_EX | LOCK_NB) != 0) {
            *busy = errno == EWOULDBLOCK;
            wblood_fail("Cannot lock %s: %s.", name, strerror(errno));
            close(fd);
            return -1;
        }
        // The previous owner may have unlinked this file between our open and our lock.
        if (same_private_file(dir, name, fd)) {
            if (file_starts_with(fd, "wblood1 ", true)) return fd;
            wblood_fail("%s was not written by WhatsBlood. It was left unchanged.", name);
            close(fd);
            return -1;
        }
        close(fd);
    }
    wblood_fail("Cannot lock %s.", name);
    return -1;
}

static int connect_socket(const char *path) {
    struct sockaddr_un address = {.sun_family = AF_UNIX};
    if (strlcpy(address.sun_path, path, sizeof address.sun_path) >= sizeof address.sun_path) return -1;
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) return -1;
    fcntl(fd, F_SETFD, FD_CLOEXEC);
    int on = 1;
    setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &on, sizeof on);
    struct timeval limit = {.tv_sec = 1};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof limit);
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof limit);
    if (connect(fd, (struct sockaddr *)&address, sizeof address) == 0) return fd;
    close(fd);
    return -1;
}

bool socket_answers(const char *path, pid_t pid) {
    static const char request[] = "{\"op\":\"status\"}\n";
    char reply[4096];
    size_t used = 0;
    int fd = connect_socket(path);
    if (fd < 0) return false;
    pid_t peer = 0;
    socklen_t peer_size = sizeof peer;
    if (pid && (getsockopt(fd, SOL_LOCAL, LOCAL_PEERPID, &peer, &peer_size) != 0 || peer != pid)) {
        close(fd);
        return false;
    }
    if (send(fd, request, sizeof request - 1, 0) == (ssize_t)sizeof request - 1) {
        while (used < sizeof reply - 1) {
            ssize_t n = recv(fd, reply + used, sizeof reply - 1 - used, 0);
            if (n <= 0) break;
            used += (size_t)n;
            if (reply[used - 1] == '\n') break;
        }
    }
    close(fd);
    reply[used] = 0;
    if (!used || reply[used - 1] != '\n') return false;
    const char *ok = strstr(reply, "\"ok\"");
    if (!ok) return false;
    ok += 4;
    ok += strspn(ok, " :");
    return strncmp(ok, "true", 4) == 0;
}
