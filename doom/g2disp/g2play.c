/* g2play - stream raw S16LE stereo PCM from a FIFO to the DJI G2 PCM device.
 * Replaces tinyplay for Doom audio: tinyplay reads the input SIZE up front, so a
 * FIFO (no size) plays silence. g2play streams the pipe straight to pcm_write and
 * recovers from XRUN underruns (pcm_prepare) instead of exiting.
 * Links the device's libtinyalsa.so. Config bytes captured from the WORKING
 * tinyplay file-playback: card0 dev0 flags0, ch2 rate11025 period1024 count4 fmtS16.
 *
 * Build (bionic/NDK): clang g2play.c -o g2play -L<dir> -ltinyalsa -Wl,--allow-shlib-undefined
 * Run: LD_LIBRARY_PATH=/system/lib64 ./g2play /data/doom.audio
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>

extern void       *pcm_open(unsigned card, unsigned device, unsigned flags, const void *config);
extern int         pcm_write(void *pcm, const void *data, unsigned count);
extern int         pcm_prepare(void *pcm);
extern int         pcm_start(void *pcm);
extern int         pcm_is_ready(void *pcm);
extern const char *pcm_get_error(void *pcm);
extern int         pcm_close(void *pcm);

/* pcm_config from tinyplay (card0 dev0): ch=2 rate=11025 period_size=1024
 * period_count -> 2 (was 4) to halve device-buffer latency. format=S16_LE(0). */
static uint32_t cfg[16] = { 2, 11025, 128, 3, 0, 2, 0, 0, 0, 0, 0, 0x5c, 0, 0, 0, 0 };

#ifndef F_SETPIPE_SZ
#define F_SETPIPE_SZ 1031
#endif

#define CHUNK 16384   /* bytes per read/write, matching tinyplay */

int main(int argc, char **argv) {
    const char *fifo = (argc > 1) ? argv[1] : "/data/doom.audio";
    /* Open O_RDWR so the open completes immediately and registers a reader NOW:
     * Doom's s_init does open(O_WRONLY|O_NONBLOCK) which returns ENXIO unless a
     * reader is already attached. A blocking O_RDONLY here can't complete until a
     * writer arrives -> deadlock -> Doom silently falls back to no-audio. O_RDWR
     * (Linux-specific, standard trick) avoids that. We never write our own end. */
    int fd = open(fifo, O_RDWR);
    if (fd < 0) { fprintf(stderr, "[g2play] open(%s) failed\n", fifo); return 1; }
    int psz = fcntl(fd, F_SETPIPE_SZ, 4096);    /* shrink pipe backlog -> low latency */
    fprintf(stderr, "[g2play] fifo open (O_RDWR) reader registered: %s (pipe_sz=%d)\n", fifo, psz);

    void *pcm = pcm_open(0, 0, 0 /*PCM_OUT*/, cfg);
    if (!pcm || !pcm_is_ready(pcm)) {
        fprintf(stderr, "[g2play] pcm_open failed: %s\n", pcm ? pcm_get_error(pcm) : "(null)");
        return 1;
    }
    fprintf(stderr, "[g2play] pcm ready (card0 dev0 11025 S16 stereo); streaming\n");

    char *buf = malloc(CHUNK);
    for (;;) {
        ssize_t n = read(fd, buf, CHUNK);       /* blocks for data; never EOF (we hold a write end) */
        if (n <= 0) { usleep(2000); continue; }
        n -= (n % 4);                           /* frame-align (4 bytes/frame) */
        if (n <= 0) continue;
        if (pcm_write(pcm, buf, (unsigned)n) != 0) {
            pcm_prepare(pcm);                   /* XRUN recovery; keep going */
        }
    }
    pcm_close(pcm);
    free(buf);
    return 0;
}
