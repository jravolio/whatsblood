// The window's end of a private socket to wblood-connector. packaging/src/connector.c starts that
// worker and names the descriptor in WBLOOD_UI_LINK as FD:PID. Each way carries one JSON value per
// line. Nothing here waits. Call it from the UI thread only.
#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE
#endif
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#ifdef MSG_NOSIGNAL
enum { LINK_SEND_FLAGS = MSG_NOSIGNAL };
#else
enum { LINK_SEND_FLAGS = 0 };
#endif
// A line may hold 1 MiB before its newline. The queue always has room for one when it is empty.
#define LINK_LINE ((size_t)1 << 20)
#define LINK_IN (LINK_LINE + 1)
#define LINK_OUT (2 * (LINK_LINE + 1))

static int link_fd = -1;
static int link_writable;
static uint8_t link_in[LINK_IN], link_out[LINK_OUT];
static size_t in_start, in_seen, in_end, out_start, out_end;

// The pid survives the launcher's exec and nothing else. A window opened later can inherit the
// variable but not the descriptor, and the same number there may be some other socket.
static int link_named(const char *value) {
    char *end;
    long fd = strtol(value, &end, 10);
    if (end == value || *end != ':' || fd <= STDERR_FILENO || fd > INT_MAX) return -1;
    const char *owner = end + 1;
    long pid = strtol(owner, &end, 10);
    if (end == owner || *end || pid != (long)getpid()) return -1;
    struct sockaddr_storage name;
    socklen_t name_size = sizeof(name);
    int type = 0;
    socklen_t type_size = sizeof(type);
    if (getsockname((int)fd, (struct sockaddr *)&name, &name_size) != 0 || name.ss_family != AF_UNIX ||
        getsockopt((int)fd, SOL_SOCKET, SO_TYPE, &type, &type_size) != 0 || type != SOCK_STREAM) return -1;
    return (int)fd;
}

// Before main, so no code in the app can start a program that inherits the descriptor.
__attribute__((constructor)) static void link_adopt(void) {
    const char *value = getenv("WBLOOD_UI_LINK");
    if (!value) return;
    int fd = link_named(value);
    unsetenv("WBLOOD_UI_LINK");
    if (fd < 0) return;
    int flags = fcntl(fd, F_GETFL);
    int ready = fcntl(fd, F_SETFD, FD_CLOEXEC) == 0 && flags >= 0 && fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0;
#ifdef SO_NOSIGPIPE
    int on = 1;
    ready = ready && setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &on, sizeof(on)) == 0;
#endif
    if (!ready) {
        close(fd);
        return;
    }
    link_fd = fd;
    link_writable = 1;
}

static int link_later(void) { return errno == EAGAIN || errno == EWOULDBLOCK || errno == ENOBUFS; }

static void link_flush(void) {
    while (link_fd >= 0 && link_writable && out_start < out_end) {
        ssize_t n = send(link_fd, link_out + out_start, out_end - out_start, LINK_SEND_FLAGS);
        if (n > 0) out_start += (size_t)n;
        else if (n < 0 && errno == EINTR) continue;
        else if (n < 0 && link_later()) return;
        // Events the worker sent before it stopped are still readable, so only sending ends here.
        else link_writable = 0;
    }
    if (out_start == out_end) out_start = out_end = 0;
}

static void link_end(void) {
    if (link_fd >= 0) close(link_fd);
    link_fd = -1;
    link_writable = 0;
    in_start = in_seen = in_end = out_start = out_end = 0;
}

// Tries once more to hand over what is queued. The worker stops when it reads the end.
void wblood_ui_link_close(void) {
    link_flush();
    link_end();
}

// 1 when all of `data` is queued. 0 when it is not one line of at most 1 MiB, the queue is full or
// the worker is gone. After a full queue, the same line can be sent again once next() has flushed.
uint64_t wblood_ui_link_send(const uint8_t *data, uint64_t len) {
    if (!data || !len || len > LINK_LINE || memchr(data, '\n', (size_t)len)) return 0;
    link_flush();
    size_t need = (size_t)len + 1;
    if (link_fd < 0 || !link_writable || need > LINK_OUT - (out_end - out_start)) return 0;
    if (need > LINK_OUT - out_end) {
        memmove(link_out, link_out + out_start, out_end - out_start);
        out_end -= out_start;
        out_start = 0;
    }
    memcpy(link_out + out_end, data, (size_t)len);
    link_out[out_end + (size_t)len] = '\n';
    out_end += need;
    link_flush();
    return link_writable ? 1 : 0;
}

// Copies the next line without its newline and returns its size, or 0 when none is complete yet.
// UINT64_MAX means the link has ended, or that `out` is too small. A line that did not fit stays
// for a call with more room, and 1 MiB is always enough.
uint64_t wblood_ui_link_next(uint8_t *out, uint64_t cap) {
    link_flush();
    size_t taken = 0;
    while (link_fd >= 0) {
        uint8_t *newline = in_seen < in_end ? memchr(link_in + in_seen, '\n', in_end - in_seen) : NULL;
        if (newline) {
            size_t end = (size_t)(newline - link_in), size = end - in_start;
            if (size && (!out || size > cap)) return UINT64_MAX;
            if (size) memcpy(out, link_in + in_start, size);
            in_start = in_seen = end + 1;
            if (size) return size;
            continue;
        }
        if (in_start) {
            memmove(link_in, link_in + in_start, in_end - in_start);
            in_end -= in_start;
            in_start = 0;
        }
        in_seen = in_end;
        if (in_end == LINK_IN) break;
        // A worker that sends nothing but blank lines must not hold the window here.
        if (taken >= LINK_IN) return 0;
        ssize_t n = recv(link_fd, link_in + in_end, LINK_IN - in_end, 0);
        if (n > 0) {
            in_end += (size_t)n;
            taken += (size_t)n;
        } else if (n < 0 && errno == EINTR) {
            continue;
        } else if (n < 0 && link_later()) {
            return 0;
        } else {
            break;
        }
    }
    link_end();
    return UINT64_MAX;
}
