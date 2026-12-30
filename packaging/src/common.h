// Shared by the launcher and the supervisor. See packaging/README.md for the process model.
#pragma once
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <sys/types.h>

#define WBLOOD_ARCHIVE "whatsblood.sqlite"
#define WBLOOD_DATA_LOCK "whatsblood.lock"
#define WBLOOD_LOG "whatsblood-engine.log"
#define WBLOOD_SOCKET_MAX 96 // Contract limit. Leaves room for ".agent" in sun_path.

// Descriptors the launcher hands to the supervisor.
// FD_WINDOWS reads a pipe that every window holds open as its stdin. It ends when the last one
// is gone, however it went.
enum { FD_DATA_LOCK = 3, FD_SOCKET_LOCK, FD_STATUS, FD_SOCKET_DIR, FD_WINDOWS };

// A pid alone can be reused, so every recorded process carries its start time.
typedef struct {
    pid_t pid;
    uint64_t sec, usec;
} Proc;

typedef struct {
    // ui is the CLI in a --once session, and the supervisor once only later windows remain.
    Proc ui, supervisor, engine;
    int once; // Ends by itself after one command, so others wait instead of joining.
} Session;

extern char wblood_error[1024];
bool wblood_fail(const char *format, ...) __attribute__((format(printf, 1, 2)));

double wblood_now(void);
bool proc_identify(pid_t pid, Proc *out);
bool proc_same(const Proc *a, const Proc *b);
bool proc_alive(const Proc *proc);
void session_write(int fd, const Session *session);
bool session_read(int fd, Session *session);

// Opens a folder owned by this user with no access for anyone else, creating the last
// component if asked. Returns -1 and sets wblood_error when it is a symlink or shared.
int open_private_dir(const char *path, bool create);
// Regular file, owned by this user, one link. A missing file is ENOENT.
int open_private_file(int dir, const char *name, int flags);
bool file_starts_with(int fd, const char *prefix, bool or_empty);
// Returns -1 with *busy set when another process holds the lock. Refuses an existing file that
// WhatsBlood did not write.
int lock_file(int dir, const char *name, bool *busy);

const char *path_leaf(const char *path);
// True when a status request succeeds. A nonzero pid must also be the process that is listening.
bool socket_answers(const char *path, pid_t pid);
typedef struct { dev_t device; ino_t inode; } FileIdentity;
typedef struct { FileIdentity paths[2]; } SocketFiles;
typedef enum { SOCKETS_CLEAR, SOCKETS_BUSY, SOCKETS_ERROR } SocketResult;
// With no previous identity, only an explicitly refused connection is stale.
// Shutdown and recovery also check the names against the running engine's files.
bool remember_sockets(int dir, const char *path, SocketFiles *files);
SocketResult clear_sockets(int dir, const char *path, const SocketFiles *expected);
bool same_private_file(int dir, const char *name, int fd);
