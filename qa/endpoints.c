// The Mac launcher and supervisor use this same cleanup code.
#include "../packaging/src/common.h"
#include <assert.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

char wblood_error[1024];
bool wblood_fail(const char *format, ...) {
    va_list args;
    va_start(args, format);
    vsnprintf(wblood_error, sizeof wblood_error, format, args);
    va_end(args);
    return false;
}

static int bind_path(const char *path, bool listening) {
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    assert(fd >= 0);
    struct sockaddr_un address = {.sun_family = AF_UNIX};
    assert(strlen(path) < sizeof address.sun_path);
    strcpy(address.sun_path, path);
    assert(bind(fd, (struct sockaddr *)&address, sizeof address) == 0);
    if (listening) assert(listen(fd, 2) == 0);
    return fd;
}

static void foreign_listener(int dir, const char *path, const char *active, const char *other) {
    int live = bind_path(active, true);
    close(bind_path(other, false));
    assert(clear_sockets(dir, path, NULL) == SOCKETS_BUSY);
    struct stat st;
    assert(lstat(active, &st) == 0 && S_ISSOCK(st.st_mode));
    assert(lstat(other, &st) == 0 && S_ISSOCK(st.st_mode));
    assert(fcntl(live, F_SETFL, O_NONBLOCK) == 0);
    int peer = accept(live, NULL, NULL);
    assert(peer >= 0);
    char data;
    assert(recv(peer, &data, 1, 0) == 0);
    close(peer);
    close(live);
    assert(clear_sockets(dir, path, NULL) == SOCKETS_CLEAR);
}

int main(void) {
    char folder[] = "/tmp/wblood-endpoints-XXXXXX";
    assert(mkdtemp(folder));
    int dir = open(folder, O_RDONLY | O_DIRECTORY | O_NOFOLLOW);
    assert(dir >= 0);
    char path[80], agent[96];
    snprintf(path, sizeof path, "%s/ipc", folder);
    snprintf(agent, sizeof agent, "%s.agent", path);
    foreign_listener(dir, path, path, agent);
    foreign_listener(dir, path, agent, path);

    int app = bind_path(path, true);
    int cli = bind_path(agent, true);
    SocketFiles pair;
    assert(remember_sockets(dir, path, &pair));
    close(app);
    close(cli);
    assert(clear_sockets(dir, path, &pair) == SOCKETS_CLEAR);
    assert(access(path, F_OK) == -1 && access(agent, F_OK) == -1);

    // Keep the old name under another leaf so its inode cannot be recycled.
    close(bind_path(path, false));
    close(bind_path(agent, false));
    assert(remember_sockets(dir, path, &pair));
    assert(renameat(dir, "ipc.agent", dir, "old") == 0);
    close(bind_path(agent, false));
    assert(clear_sockets(dir, path, &pair) == SOCKETS_BUSY);
    assert(access(path, F_OK) == 0 && access(agent, F_OK) == 0);
    assert(unlinkat(dir, "old", 0) == 0);
    assert(unlink(agent) == 0);
    assert(symlink(path, agent) == 0);
    assert(clear_sockets(dir, path, NULL) == SOCKETS_ERROR);
    assert(access(path, F_OK) == 0 && unlink(agent) == 0);
    assert(mkfifo(agent, 0600) == 0);
    assert(clear_sockets(dir, path, NULL) == SOCKETS_ERROR);
    assert(access(path, F_OK) == 0 && unlink(agent) == 0);
    int file = open(agent, O_WRONLY | O_CREAT | O_EXCL, 0600);
    assert(file >= 0 && same_private_file(dir, "ipc.agent", file));
    assert(clear_sockets(dir, path, NULL) == SOCKETS_ERROR);
    assert(unlink(agent) == 0);
    close(bind_path(agent, false));
    assert(!same_private_file(dir, "ipc.agent", file));
    close(file);
    assert(clear_sockets(dir, path, NULL) == SOCKETS_CLEAR);
    close(dir);
    assert(rmdir(folder) == 0);
    puts("Launcher endpoint checks passed for active, stale, replaced and non-socket paths");
    return 0;
}
