// Stale Unix sockets are normal after a crash. Never assume the name still
// belongs to us, even in an owner-only directory.
#include "common.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

const char *path_leaf(const char *path) {
    const char *slash = strrchr(path, '/');
    return slash ? slash + 1 : path;
}

static bool matches(int dir, const char *name, FileIdentity expected) {
    struct stat st;
    return fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW) == 0 &&
           st.st_dev == expected.device && st.st_ino == expected.inode;
}

bool same_private_file(int dir, const char *name, int fd) {
    struct stat st;
    return fstat(fd, &st) == 0 && matches(dir, name, (FileIdentity){st.st_dev, st.st_ino});
}

static bool endpoint(const char *path, int index, struct sockaddr_un *address) {
    *address = (struct sockaddr_un){.sun_family = AF_UNIX};
    int n = snprintf(address->sun_path, sizeof address->sun_path, "%s%s", path, index ? ".agent" : "");
    if (n <= 0 || (size_t)n >= sizeof address->sun_path)
        return wblood_fail("The socket path is too long.");
    return true;
}

bool remember_sockets(int dir, const char *path, SocketFiles *files) {
    SocketFiles result;
    for (int i = 0; i < 2; i++) {
        struct sockaddr_un address;
        if (!endpoint(path, i, &address)) return false;
        struct stat st;
        if (fstatat(dir, path_leaf(address.sun_path), &st, AT_SYMLINK_NOFOLLOW) != 0 ||
            !S_ISSOCK(st.st_mode) || st.st_uid != getuid()) return false;
        result.paths[i] = (FileIdentity){st.st_dev, st.st_ino};
    }
    *files = result;
    return true;
}

static bool refused(const struct sockaddr_un *address) {
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) return false;
    // No WhatsBlood request goes to an unknown peer. A full listen queue, a
    // different socket type or any uncertain result also means busy.
    bool stale = fcntl(fd, F_SETFL, O_NONBLOCK) == 0 &&
                 connect(fd, (const struct sockaddr *)address, sizeof *address) < 0 && errno == ECONNREFUSED;
    close(fd);
    return stale;
}

SocketResult clear_sockets(int dir, const char *path, const SocketFiles *expected) {
    struct sockaddr_un addresses[2];
    FileIdentity seen[2];
    bool stale[2] = {false, false};
    // Check both names before removing either one.
    for (int i = 0; i < 2; i++) {
        if (!endpoint(path, i, &addresses[i])) return SOCKETS_ERROR;
        const char *name = path_leaf(addresses[i].sun_path);
        struct stat st;
        if (fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW) != 0) {
            if (errno == ENOENT) continue;
            wblood_fail("Cannot inspect %s: %s.", name, strerror(errno));
            return SOCKETS_ERROR;
        }
        if (!S_ISSOCK(st.st_mode) || st.st_uid != getuid()) {
            wblood_fail("%s exists and is not a WhatsBlood socket.", name);
            return SOCKETS_ERROR;
        }
        seen[i] = (FileIdentity){st.st_dev, st.st_ino};
        if ((expected && (expected->paths[i].device != st.st_dev || expected->paths[i].inode != st.st_ino)) ||
            !refused(&addresses[i])) {
            wblood_fail("Another engine or process is using %s.", addresses[i].sun_path);
            return SOCKETS_BUSY;
        }
        stale[i] = true;
    }
    for (int i = 0; i < 2; i++) {
        if (!stale[i]) continue;
        const char *name = path_leaf(addresses[i].sun_path);
        if (!matches(dir, name, seen[i]) || (unlinkat(dir, name, 0) != 0 && errno != ENOENT)) {
            wblood_fail("Cannot safely remove the old socket %s.", name);
            return SOCKETS_ERROR;
        }
    }
    return SOCKETS_CLEAR;
}
