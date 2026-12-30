// The real native queue under forced interleavings, with no decoder, screen or clipboard.
#include "../desktop/thumb_queue.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdatomic.h>
#include <sched.h>

static int folder(void) {
    int fd = open(".", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    assert(fd >= 0);
    return fd;
}

static void closed(int fd) {
    assert(fcntl(fd, F_GETFD) == -1 && errno == EBADF);
}

static ThumbDone result(ThumbAsk ask, int status) {
    close(ask.store);
    ThumbDone done = { .status = status };
    memcpy(done.key, ask.key, THUMB_KEY);
    if (status == THUMB_READY) {
        done.kind = THUMB_KIND_PHOTO;
        done.w = done.h = 1;
        done.rgba = calloc(4, 1);
        assert(done.rgba);
        done.rgba[0] = ask.key[0];
        done.rgba[3] = 255;
    }
    return done;
}

static void once(void) {
    uint8_t key[THUMB_KEY] = {1}, got[THUMB_KEY], pixels[4];
    uint64_t info[6];
    ThumbAsk a;
    assert(thumb_push(folder(), key, 480) == THUMB_START);
    assert(thumb_next(&a));
    int dup_fd = folder();
    assert(thumb_push(dup_fd, key, 480) == THUMB_ACCEPTED);
    closed(dup_fd);
    assert(waiting_count == 0);
    thumb_finish(result(a, THUMB_MISSING));
    assert(thumb_push(folder(), key, 480) == THUMB_ACCEPTED);
    assert(!thumb_next(&a));
    assert(wblood_ui_thumb_ready() == 1);
    assert(wblood_ui_thumb_take(got, THUMB_KEY-1, info, 6, pixels, 4) == UINT64_MAX);
    assert(wblood_ui_thumb_take(got, THUMB_KEY, info, 5, pixels, 4) == UINT64_MAX);
    assert(wblood_ui_thumb_take(got, THUMB_KEY, info, 6, pixels, 4) == 0);
    assert(info[0] == THUMB_MISSING && !info[2] && !memcmp(got, key, THUMB_KEY));
    assert(wblood_ui_thumb_take(got, THUMB_KEY, info, 6, pixels, 4) == UINT64_MAX);
    for (int i = 1; i <= THUMB_SLOTS; ++i) {
        key[0] = (uint8_t)i;
        assert(thumb_push(folder(), key, 480) == (i == 1 ? THUMB_START : THUMB_ACCEPTED));
    }
    key[0] = 99;
    int busy = folder();
    assert(thumb_push(busy, key, 480) == THUMB_BUSY);
    closed(busy);
    while (thumb_next(&a)) thumb_finish(result(a, THUMB_READY));
    for (int i = 1; i <= THUMB_SLOTS; ++i) {
        bool small = i == 1;
        assert(wblood_ui_thumb_take(got, THUMB_KEY, info, 6, pixels, small ? 3 : 4) == (small ? 0 : 4));
        assert(got[0] == i && info[0] == (small ? THUMB_PLAIN : THUMB_READY));
        if (small) assert(!info[2] && !info[3]);
        else assert(pixels[0] == i && pixels[3] == 255);
    }
}

static void switch_chat(void) {
    uint8_t key[THUMB_KEY] = {1};
    ThumbAsk a;
    int queued = folder();
    assert(thumb_push(folder(), key, 480) == THUMB_START);
    assert(thumb_next(&a));
    thumb_finish(result(a, THUMB_READY));
    key[0]++;
    assert(thumb_push(folder(), key, 480) == THUMB_ACCEPTED);
    assert(thumb_next(&a));
    key[0]++;
    assert(thumb_push(queued, key, 480) == THUMB_ACCEPTED);
    wblood_ui_thumb_forget();
    closed(queued);
    assert(!wblood_ui_thumb_ready() && fcntl(a.store, F_GETFD) != -1);
    // Same key in the new chat must queue again even while the old decode runs.
    assert(thumb_push(folder(), a.key, 480) == THUMB_ACCEPTED);
    thumb_finish(result(a, THUMB_READY));
    assert(!wblood_ui_thumb_ready());
    assert(thumb_next(&a) && a.key[0] == 2);
    thumb_finish(result(a, THUMB_PLAIN));
    assert(!thumb_next(&a) && wblood_ui_thumb_ready() == 1);
    wblood_ui_thumb_forget();
}

static atomic_bool stop;

static void *decoder(void *unused) {
    (void)unused;
    while (!atomic_load(&stop)) {
        ThumbAsk a;
        if (thumb_next(&a)) thumb_finish(result(a, THUMB_READY));
        else sched_yield();
    }
    return NULL;
}

static void stress(void) {
    pthread_t thread;
    assert(pthread_create(&thread, NULL, decoder, NULL) == 0);
    uint8_t key[THUMB_KEY] = {1}, got[THUMB_KEY], pixels[4];
    uint64_t info[6];
    unsigned n = 0;
    for (unsigned i = 1; i <= 10000; i++) {
        key[0] = 1 + i % 100;
        thumb_push(folder(), key, 480);
        if (i % 23 == 0) wblood_ui_thumb_forget();
        if (wblood_ui_thumb_ready()) {
            assert(wblood_ui_thumb_take(got, THUMB_KEY, info, 6, pixels, 4) == 4);
            assert(got[0] == pixels[0] && info[0] == THUMB_READY);
            n++;
        }
    }
    atomic_store(&stop, true);
    assert(pthread_join(thread, NULL) == 0);
    wblood_ui_thumb_forget();
    assert(!wblood_ui_thumb_ready() && n > 0);
}

int main(void) {
    once();
    switch_chat();
    stress();
    puts("Thumbnail queue passed duplicate, capacity, late result, descriptor and concurrency checks");
}
