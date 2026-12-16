// g2_sound_pcm.c - Doom SFX mixer -> raw S16LE stereo PCM to a FIFO.
// The stock on-device `tinyplay` reads the FIFO and plays it (mirrors the
// display trick: let a stock tool own the hardware; no ALSA linking here).
// Provides DG_sound_module (used when built with -DFEATURE_SOUND). Music stays
// no-op (DG_music_module from g2_sound_stub.c).
//
// Env: DOOM_AUDIO_PIPE (/data/doom.audio), DOOM_OUT_RATE (11025).
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <pthread.h>

#include "i_sound.h"
#include "w_wad.h"
#include "z_zone.h"

#define NCH   8
#define BUFF  512          // frames per mix block

typedef struct { const uint8_t *data; uint32_t len; uint32_t rate; } sfxcache_t;

typedef struct {
    const uint8_t *data;
    uint32_t len, pos_fp, step_fp;   // 16.16 fixed-point position/step
    int lvol, rvol, active;
} chan_t;

// config vars normally defined in i_sdlsound.c (which we excluded); i_sound.c
// binds them in I_BindSoundVariables. We don't use libsamplerate.
int   use_libsamplerate   = 0;
float libsamplerate_scale = 0.65f;

static chan_t s_ch[NCH];
static pthread_mutex_t s_mx = PTHREAD_MUTEX_INITIALIZER;
static int s_fd = -1;
static volatile int s_on = 0;
static int OUT_RATE = 11025;

static int clampi(int v, int lo, int hi){ return v < lo ? lo : v > hi ? hi : v; }

static int parse_dmx(const uint8_t *lump, int lumplen, sfxcache_t *out) {
    if (lumplen < 8) return 0;
    uint16_t fmt = (uint16_t)(lump[0] | (lump[1] << 8));
    uint16_t r   = (uint16_t)(lump[2] | (lump[3] << 8));
    uint32_t n   = (uint32_t)(lump[4] | (lump[5] << 8) | (lump[6] << 16) | (lump[7] << 24));
    if (fmt != 3) return 0;
    const uint8_t *s = lump + 8;
    if (n > (uint32_t)(lumplen - 8)) n = (uint32_t)(lumplen - 8);
    if (n > 32) { s += 16; n -= 32; }     // trim 16-byte pad each side
    out->data = s; out->len = n; out->rate = r ? r : 11025;
    return n > 0;
}

static void *mix_thread(void *_) {
    (void)_;
    int16_t buf[BUFF * 2];
    while (s_on) {
        pthread_mutex_lock(&s_mx);
        for (int f = 0; f < BUFF; f++) {
            int l = 0, r = 0;
            for (int c = 0; c < NCH; c++) {
                chan_t *ch = &s_ch[c];
                if (!ch->active) continue;
                uint32_t idx = ch->pos_fp >> 16;
                if (idx >= ch->len) { ch->active = 0; continue; }
                int s = (int)ch->data[idx] - 128;     // 8-bit unsigned -> signed
                l += s * ch->lvol;                    // lvol/rvol 0..127
                r += s * ch->rvol;
                ch->pos_fp += ch->step_fp;
                if ((ch->pos_fp >> 16) >= ch->len) ch->active = 0;
            }
            buf[f * 2]     = (int16_t)clampi(l * 2, -32768, 32767);
            buf[f * 2 + 1] = (int16_t)clampi(r * 2, -32768, 32767);
        }
        pthread_mutex_unlock(&s_mx);
        const char *p = (const char *)buf; size_t left = sizeof buf;
        while (left) { ssize_t w = write(s_fd, p, left); if (w <= 0) { s_on = 0; break; } p += w; left -= (size_t)w; }
    }
    return NULL;
}

static boolean s_init(boolean use_sfx_prefix) {
    (void)use_sfx_prefix;
    const char *e = getenv("DOOM_OUT_RATE"); if (e && *e) { OUT_RATE = atoi(e); if (OUT_RATE < 8000) OUT_RATE = 11025; }
    const char *pipe = getenv("DOOM_AUDIO_PIPE"); if (!pipe || !*pipe) pipe = "/data/doom.audio";
    // Retry the non-blocking open: the audio reader (g2play) may attach a moment
    // after us. ENXIO means "no reader yet" -> wait and retry (up to ~5s) to avoid
    // a lost race leaving us silent. If no reader ever appears, stay silent.
    for (int i = 0; i < 50; i++) {
        s_fd = open(pipe, O_WRONLY | O_NONBLOCK);
        if (s_fd >= 0) break;
        usleep(100000);
    }
    fprintf(stderr, "[g2snd] init rate=%d pipe=%s fd=%d\n", OUT_RATE, pipe, s_fd);
    if (s_fd < 0) return false;
    int fl = fcntl(s_fd, F_GETFL); fcntl(s_fd, F_SETFL, fl & ~O_NONBLOCK);  // blocking = paced by tinyplay
    s_on = 1;
    pthread_t t; pthread_create(&t, NULL, mix_thread, NULL);
    return true;
}
static void s_shutdown(void) { s_on = 0; if (s_fd >= 0) close(s_fd); }

static int s_lump(sfxinfo_t *sfx) {
    char n[16]; snprintf(n, sizeof n, "ds%s", sfx->name);
    return W_GetNumForName(n);
}

static void set_vol(chan_t *ch, int vol, int sep) {
    vol = clampi(vol, 0, 127); sep = clampi(sep, 0, 254);
    ch->lvol = (vol * (254 - sep)) / 254;
    ch->rvol = (vol * sep) / 254;
}

static int s_start(sfxinfo_t *sfx, int channel, int vol, int sep) {
    if (channel < 0 || channel >= NCH) return -1;
    sfxcache_t *sc = (sfxcache_t *)sfx->driver_data;
    if (!sc) {
        int ln = sfx->lumpnum;
        if (ln < 0) { fprintf(stderr, "[g2snd] start name=%s lump<0 vol=%d\n", sfx->name, vol); return -1; }
        const uint8_t *lump = (const uint8_t *)W_CacheLumpNum(ln, PU_STATIC);
        int lumplen = W_LumpLength(ln);
        sc = (sfxcache_t *)malloc(sizeof *sc);
        if (!parse_dmx(lump, lumplen, sc)) { fprintf(stderr, "[g2snd] start name=%s lump=%d len=%d PARSE_FAIL\n", sfx->name, ln, lumplen); free(sc); return -1; }
        sfx->driver_data = sc;
    }
    pthread_mutex_lock(&s_mx);
    chan_t *ch = &s_ch[channel];
    ch->data = sc->data; ch->len = sc->len;
    ch->pos_fp = 0; ch->step_fp = (uint32_t)(((uint64_t)sc->rate << 16) / (uint32_t)OUT_RATE);
    set_vol(ch, vol, sep);
    ch->active = 1;
    pthread_mutex_unlock(&s_mx);
    return channel;
}

static void s_stop(int ch)    { if (ch >= 0 && ch < NCH) { pthread_mutex_lock(&s_mx); s_ch[ch].active = 0; pthread_mutex_unlock(&s_mx); } }
static boolean s_playing(int ch) { return (ch >= 0 && ch < NCH) ? s_ch[ch].active : false; }
static void s_update(void) {}
static void s_params(int ch, int vol, int sep) { if (ch >= 0 && ch < NCH) { pthread_mutex_lock(&s_mx); set_vol(&s_ch[ch], vol, sep); pthread_mutex_unlock(&s_mx); } }
static void s_cache(sfxinfo_t *s, int n) { (void)s; (void)n; }

// advertise the devices Doom's snd_sfxdevice may be set to (default SNDDEVICE_SB)
static snddevice_t s_devs[] = { SNDDEVICE_SB, SNDDEVICE_PAS, SNDDEVICE_GENMIDI, SNDDEVICE_WAVEBLASTER, SNDDEVICE_AWE32 };

sound_module_t DG_sound_module = {
    s_devs, (int)(sizeof s_devs / sizeof s_devs[0]),
    s_init,
    s_shutdown,
    s_lump,
    s_update,
    s_params,
    s_start,
    s_stop,
    s_playing,
    s_cache,
};
