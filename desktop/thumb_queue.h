// A single background decoder serves the active chat. Each queued request owns
// its private store directory descriptor. The UI never needs a file path here.
#ifndef WBLOOD_THUMB_QUEUE_H
#define WBLOOD_THUMB_QUEUE_H

#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

enum { THUMB_SLOTS = 6, THUMB_EDGE_MAX = 640, THUMB_KEY = 32 };
// thumbs.blood names these.
enum { THUMB_READY = 1, THUMB_PLAIN = 2, THUMB_MISSING = 3 };
enum { THUMB_KIND_NONE, THUMB_KIND_PHOTO, THUMB_KIND_VIDEO, THUMB_KIND_PDF };
enum { THUMB_BUSY, THUMB_ACCEPTED, THUMB_START };

typedef struct {
    uint8_t key[THUMB_KEY];
    uint64_t status, kind, w, h, ms, pages;
    uint8_t *rgba; // Straight-alpha sRGB, top row first, or NULL.
} ThumbDone;

typedef struct {
    uint8_t key[THUMB_KEY];
    int edge, store;
    uint64_t epoch;
} ThumbAsk;

static pthread_mutex_t thumb_lock = PTHREAD_MUTEX_INITIALIZER;
static ThumbAsk pending[THUMB_SLOTS], decoding;
static ThumbDone finished[THUMB_SLOTS];
static unsigned waiting_count, ready_count;
static bool worker_started, in_progress;
static uint64_t thumb_epoch;

static bool thumb_known(const uint8_t *key) {
    if (in_progress && decoding.epoch == thumb_epoch && !memcmp(decoding.key, key, THUMB_KEY)) return true;
    for (unsigned i = 0; i < waiting_count; i++) if (!memcmp(pending[i].key, key, THUMB_KEY)) return true;
    for (unsigned i = 0; i < ready_count; i++) if (!memcmp(finished[i].key, key, THUMB_KEY)) return true;
    return false;
}

// Takes ownership of store on every path. The caller starts a worker only on THUMB_START.
static int thumb_push(int store, const uint8_t *key, int edge) {
    pthread_mutex_lock(&thumb_lock);
    int answer = THUMB_BUSY;
    if (thumb_known(key)) {
        answer = THUMB_ACCEPTED;
    } else if (waiting_count + ready_count + in_progress < THUMB_SLOTS) {
        ThumbAsk ask = { .edge = edge, .store = store, .epoch = thumb_epoch };
        memcpy(ask.key, key, THUMB_KEY);
        pending[waiting_count++] = ask;
        store = -1;
        answer = worker_started ? THUMB_ACCEPTED : THUMB_START;
        worker_started = true;
    }
    pthread_mutex_unlock(&thumb_lock);
    if (store >= 0) close(store);
    return answer;
}

static bool thumb_next(ThumbAsk *ask) {
    pthread_mutex_lock(&thumb_lock);
    if (!waiting_count) {
        worker_started = false;
        pthread_mutex_unlock(&thumb_lock);
        return false;
    }
    *ask = decoding = pending[0];
    memmove(pending, pending + 1, sizeof *pending * --waiting_count);
    in_progress = true;
    pthread_mutex_unlock(&thumb_lock);
    return true;
}

static void thumb_finish(ThumbDone done) {
    pthread_mutex_lock(&thumb_lock);
    in_progress = false;
    if (decoding.epoch == thumb_epoch) finished[ready_count++] = done;
    else free(done.rgba);
    pthread_mutex_unlock(&thumb_lock);
}

// The oldest finished thumbnail, with [status, kind, width, height, ms, pages].
// UINT64_MAX means nothing was taken. A result with no pixels returns zero.
uint64_t wblood_ui_thumb_take(uint8_t *key, size_t key_cap, uint64_t *info, size_t info_cap, uint8_t *rgba, size_t rgba_cap) {
    if (key_cap < THUMB_KEY || info_cap < 6) return UINT64_MAX;
    pthread_mutex_lock(&thumb_lock);
    if (!ready_count) {
        pthread_mutex_unlock(&thumb_lock);
        return UINT64_MAX;
    }
    ThumbDone done = finished[0];
    memmove(finished, finished + 1, sizeof *finished * --ready_count);
    pthread_mutex_unlock(&thumb_lock);
    uint64_t bytes = done.w * done.h * 4;
    bool fits = done.rgba && bytes <= rgba_cap;
    // Missing files have no pixels. Only downgrade an actual image that did not fit.
    uint64_t status = done.status == THUMB_READY && !fits ? THUMB_PLAIN : done.status;
    uint64_t facts[6] = { status, done.kind, fits ? done.w : 0, fits ? done.h : 0, done.ms, done.pages };
    memcpy(key, done.key, THUMB_KEY);
    memcpy(info, facts, sizeof facts);
    if (fits) memcpy(rgba, done.rgba, bytes);
    free(done.rgba);
    return fits ? bytes : 0;
}

uint64_t wblood_ui_thumb_ready(void) {
    pthread_mutex_lock(&thumb_lock);
    uint64_t n = ready_count;
    pthread_mutex_unlock(&thumb_lock);
    return n;
}

// The worker owns the active descriptor. It drops its result when the epoch changes.
void wblood_ui_thumb_forget(void) {
    pthread_mutex_lock(&thumb_lock);
    thumb_epoch++;
    for (unsigned i = 0; i < waiting_count; i++) if (pending[i].store >= 0) close(pending[i].store);
    for (unsigned i = 0; i < ready_count; i++) free(finished[i].rgba);
    waiting_count = ready_count = 0;
    pthread_mutex_unlock(&thumb_lock);
}
#endif
