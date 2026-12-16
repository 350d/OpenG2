/* g2feed.so — LD_PRELOAD feeder for Doom on the DJI Goggles 2 panel.
 *
 * Strategy: let the stock /system/bin/test_disp run its PROVEN GRAPH0 setup
 * (duss_hal_initialize's device-registration table, device/display open,
 * aquire_plane(type=6,{5}), plane_blending_set alpha=255, port_enable 7,
 * begin_pushframe). We interpose only two HAL calls:
 *   - duss_hal_mem_map: record handle->VA so we know the display buffer's VA.
 *   - duss_hal_display_push_frame: on the FIRST push, capture (disp, plane,
 *     descriptor, buffer VA), start a feeder thread, and do that one real push
 *     (shows the seed frame). Every later push from test_disp's ~1fps timer is
 *     suppressed (return 0) so ONLY our thread drives the panel, at Doom's rate.
 * The feeder thread reads full 8294400-byte RGBA frames from $G2FEED_PIPE
 * straight into the display buffer VA, mem_syncs, and calls the real push.
 * doomg2 is unchanged: it already writes forced-opaque frames to that pipe.
 *
 * Build (bionic/NDK):
 *   aarch64-linux-android24-clang -O2 -fPIC -shared g2feed.c -o g2feed.so -ldl -lpthread
 * Run:
 *   LD_LIBRARY_PATH=/system/lib64 LD_PRELOAD=/data/local/tmp/g2feed.so \
 *     test_disp -t <cfg.json> -s 1 -d <dir>
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <fcntl.h>

#define FB_SIZE   8294400u
#define SYNC_CPU2DEV 0x17
#define DESC_HANDLE_OFF 0x20   /* ION handle lives at descriptor + 0x20 */

static int  (*real_mem_sync)(void *handle, int dir);
static int  (*real_push)(void *disp, int plane, void *desc);

/* small handle->VA table captured from mem_map */
#define MAXH 16
static void *h_handle[MAXH];
static void *h_va[MAXH];
static int   h_n = 0;

static void *va_for(void *handle) {
    for (int i = 0; i < h_n; i++) if (h_handle[i] == handle) return h_va[i];
    return NULL;
}

/* captured display state */
static volatile int started = 0;
static void *g_disp, *g_desc, *g_va, *g_handle;
static int   g_plane;

static void log_line(const char *s) { fprintf(stderr, "[G2FEED] %s\n", s); fflush(stderr); }

static void *feeder(void *arg) {
    (void)arg;
    const char *fifo = getenv("G2FEED_PIPE");
    if (!fifo || !*fifo) fifo = "/data/doom.pipe";
    fprintf(stderr, "[G2FEED] feeder up: va=%p handle=%p plane=%d pipe=%s\n",
            g_va, g_handle, g_plane, fifo); fflush(stderr);
    unsigned long frames = 0;
    for (;;) {
        int fd = open(fifo, O_RDONLY);   /* blocks until doomg2 opens the writer */
        if (fd < 0) { usleep(100000); continue; }
        log_line("pipe opened; streaming");
        for (;;) {
            size_t got = 0;
            while (got < FB_SIZE) {
                ssize_t n = read(fd, (char *)g_va + got, FB_SIZE - got);
                if (n <= 0) break;
                got += (size_t)n;
            }
            if (got < FB_SIZE) break;            /* writer closed -> reopen */
            if (real_mem_sync) real_mem_sync(g_handle, SYNC_CPU2DEV);
            if (real_push) real_push(g_disp, g_plane, g_desc);
            if ((++frames % 300) == 0) { fprintf(stderr, "[G2FEED] frames=%lu\n", frames); fflush(stderr); }
        }
        close(fd);
        log_line("pipe closed; waiting for writer");
    }
    return NULL;
}

int duss_hal_mem_map(void *handle, void **out_va) {
    static int (*r)(void *, void **);
    if (!r) r = dlsym(RTLD_NEXT, "duss_hal_mem_map");
    int rc = r(handle, out_va);
    if (rc == 0 && out_va && h_n < MAXH) { h_handle[h_n] = handle; h_va[h_n] = *out_va; h_n++; }
    return rc;
}

int duss_hal_display_push_frame(void *disp, int plane, void *desc) {
    if (!real_push) real_push = dlsym(RTLD_NEXT, "duss_hal_display_push_frame");
    if (!real_mem_sync) real_mem_sync = dlsym(RTLD_NEXT, "duss_hal_mem_sync");
    if (!started) {
        g_disp = disp; g_plane = plane; g_desc = desc;
        g_handle = *(void **)((char *)desc + DESC_HANDLE_OFF);
        g_va = va_for(g_handle);
        started = 1;
        if (!g_va) { log_line("WARN: no VA for descriptor handle; feeder disabled"); return real_push(disp, plane, desc); }
        pthread_t th;
        pthread_create(&th, NULL, feeder, NULL);
        pthread_detach(th);
        return real_push(disp, plane, desc);   /* one real push of the seed frame */
    }
    return 0;   /* suppress test_disp's slow timer; feeder owns the panel now */
}
