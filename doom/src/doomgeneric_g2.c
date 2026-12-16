// doomgeneric_g2.c - DJI Goggles 2 (Eagle, AArch64) backend for doomgeneric.
//
// DISPLAY: alpha-forced RGBA8888 frames -> named pipe -> stock test_disp -> GRAPH0
//   (plane 5, pixfmt 6). GRAPH0 memory order B,G,R,A == doomgeneric 0x00RRGGBB
//   (B,G,R,00), so we only OR alpha=0xFF (no R/B swap; confirmed vs fm_cvbs_demod.c).
// INPUT (background thread, hotplug-rescanned):
//   - goggle side touchpad (cyttsp5) as an analog stick + tap=fire
//   - goggle buttons (gpio) + capacitive edge keys
//   - ANY USB/Bluetooth KEYBOARD   -> full Doom keymap
//   - ANY USB/Bluetooth MOUSE      -> smooth look (posts ev_mouse via D_PostEvent)
//   - ANY USB/Bluetooth GAMEPAD    -> sticks + face buttons
//   - optional HEADTRACKER fifo    -> smooth turn (fed into the mouse-turn accumulator)
//
// Build -DDOOMGENERIC_RESX=1920 -DDOOMGENERIC_RESY=1080 (Doom scales 320x200 x5).
// Env: DOOM_FB_PIPE(/data/doom.pipe) DOOM_HEADTRACK_PIPE DOOM_TOUCH_THRESH(60)
//      DOOM_MOUSE_SCALE(1) DOOM_HEADTRACK_SCALE(/8 via divisor, default 8)

#include "doomgeneric.h"
#include "d_event.h"          // D_PostEvent, event_t, ev_mouse (safe: no KEY_* clash)

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <time.h>
#include <pthread.h>
#include <sys/ioctl.h>
#include <signal.h>
#include <linux/input.h>

// --- Doom key values (numeric; avoids clashing with linux/input.h KEY_*) ---
#define DK_RIGHT  0xae
#define DK_LEFT   0xac
#define DK_UP     0xad
#define DK_DOWN   0xaf
#define DK_USE    0xa2
#define DK_FIRE   0xa3
#define DK_ESC    27
#define DK_ENTER  13
#define DK_TAB    9
#define DK_RSHIFT 0xb6   // run
#define DK_RALT   0xb8   // strafe

// ---------------- key ring (thread-safe) ----------------
#define QN 256
static unsigned short s_q[QN];
static volatile unsigned s_qr = 0, s_qw = 0;
static pthread_mutex_t s_qm = PTHREAD_MUTEX_INITIALIZER;
static void push_key(int pressed, unsigned char k) {
    if (!k) return;
    pthread_mutex_lock(&s_qm);
    s_q[s_qw & (QN - 1)] = (unsigned short)((pressed ? 0x100 : 0) | k);
    s_qw++;
    if ((s_qw - s_qr) > QN) s_qr = s_qw - QN;
    pthread_mutex_unlock(&s_qm);
}
static void tap_key(unsigned char k) { push_key(1, k); push_key(0, k); }

// ---------------- mouse/look accumulator ----------------
static pthread_mutex_t s_mm = PTHREAD_MUTEX_INITIALIZER;
static int s_mdx = 0, s_mdy = 0, s_mbtn = 0;    // accumulated dx/dy, held-button bitfield
static int s_mscale = 1;

static void mouse_motion(int dx, int dy) { pthread_mutex_lock(&s_mm); s_mdx += dx; s_mdy += dy; pthread_mutex_unlock(&s_mm); }
static void mouse_turn(int dx)           { pthread_mutex_lock(&s_mm); s_mdx += dx; pthread_mutex_unlock(&s_mm); }
static void mouse_button(int bit, int down) { pthread_mutex_lock(&s_mm); if (down) s_mbtn |= bit; else s_mbtn &= ~bit; pthread_mutex_unlock(&s_mm); }

// posted from DG_GetKey (main thread) so D_PostEvent is race-free
static void post_mouse(void) {
    int dx, dy, b;
    pthread_mutex_lock(&s_mm);
    dx = s_mdx; dy = s_mdy; b = s_mbtn; s_mdx = 0; s_mdy = 0;
    pthread_mutex_unlock(&s_mm);
    if (dx || dy || b) {
        event_t e;
        e.type = ev_mouse;
        e.data1 = b;
        e.data2 = dx * s_mscale;   // X -> turn
        e.data3 = -dy * s_mscale;  // Y -> forward/back
        e.data4 = 0;
        D_PostEvent(&e);
    }
}

// ---------------- keyboard map (linux keycode -> doom key byte) ----------------
static unsigned char s_kbd[KEY_CNT];
static void kbd_init(void) {
    memset(s_kbd, 0, sizeof s_kbd);
    s_kbd[KEY_UP]=DK_UP; s_kbd[KEY_DOWN]=DK_DOWN; s_kbd[KEY_LEFT]=DK_LEFT; s_kbd[KEY_RIGHT]=DK_RIGHT;
    s_kbd[KEY_LEFTCTRL]=DK_FIRE; s_kbd[KEY_RIGHTCTRL]=DK_FIRE;
    s_kbd[KEY_SPACE]=DK_USE;
    s_kbd[KEY_LEFTSHIFT]=DK_RSHIFT; s_kbd[KEY_RIGHTSHIFT]=DK_RSHIFT;
    s_kbd[KEY_LEFTALT]=DK_RALT; s_kbd[KEY_RIGHTALT]=DK_RALT;
    s_kbd[KEY_ESC]=DK_ESC; s_kbd[KEY_ENTER]=DK_ENTER; s_kbd[KEY_KPENTER]=DK_ENTER;
    s_kbd[KEY_TAB]=DK_TAB; s_kbd[KEY_BACKSPACE]=0x7f;
    s_kbd[KEY_MINUS]='-'; s_kbd[KEY_EQUAL]='=';
    for (int i=0;i<9;i++) s_kbd[KEY_1+i]=(unsigned char)('1'+i);
    s_kbd[KEY_0]='0';
    const char *r1="qwertyuiop", *r2="asdfghjkl", *r3="zxcvbnm";
    for (int i=0;r1[i];i++) s_kbd[KEY_Q+i]=(unsigned char)r1[i];
    for (int i=0;r2[i];i++) s_kbd[KEY_A+i]=(unsigned char)r2[i];
    for (int i=0;r3[i];i++) s_kbd[KEY_Z+i]=(unsigned char)r3[i];
}

// ---------------- display ----------------
static int s_fb_fd = -1;
static uint32_t *s_out = NULL;
static const int W = DOOMGENERIC_RESX;
static const int H = DOOMGENERIC_RESY;
static uint32_t now_ms(void){ struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return (uint32_t)(t.tv_sec*1000u+t.tv_nsec/1000000u); }

void DG_Init(void) {
    s_out = (uint32_t *)malloc((size_t)W * H * 4);
    for (int i = 0; i < W * H; i++) DG_ScreenBuffer[i] = 0xFF000000u;
    const char *p = getenv("DOOM_FB_PIPE"); if (!p || !*p) p = "/data/doom.pipe";
    s_fb_fd = open(p, O_WRONLY);
    const char *e = getenv("DOOM_MOUSE_SCALE"); if (e && *e) { s_mscale = atoi(e); if (s_mscale < 1) s_mscale = 1; }
}
void DG_DrawFrame(void) {
    const int n = W * H;
    for (int i = 0; i < n; i++) s_out[i] = 0xFF000000u | (DG_ScreenBuffer[i] & 0x00FFFFFFu);
    if (s_fb_fd >= 0) {
        const char *c = (const char *)s_out; size_t left = (size_t)n * 4;
        while (left) { ssize_t w = write(s_fb_fd, c, left); if (w <= 0) { if (errno == EINTR) continue; break; } c += w; left -= (size_t)w; }
    }
}
int DG_GetKey(int *pressed, unsigned char *key) {
    pthread_mutex_lock(&s_qm);
    if (s_qr != s_qw) {
        unsigned short d = s_q[s_qr & (QN - 1)]; s_qr++;
        *pressed = (d & 0x100) ? 1 : 0; *key = (unsigned char)(d & 0xFF);
        pthread_mutex_unlock(&s_qm);
        return 1;
    }
    pthread_mutex_unlock(&s_qm);
    post_mouse();          // ring empty: flush look/buttons once per frame (main thread)
    return 0;
}
void DG_SleepMs(uint32_t ms){ usleep(ms*1000u); }
uint32_t DG_GetTicksMs(void){ return now_ms(); }
void DG_SetWindowTitle(const char *t){ (void)t; }

// ---------------- evdev device discovery + routing ----------------
enum { DT_NONE, DT_TOUCH, DT_BTN, DT_KBD, DT_MOUSE, DT_PAD };
static int s_fd[32];     // fd per /dev/input/eventN, or -1
static int s_type[32];

static int test_bit(const unsigned long *arr, int bit){ return (arr[bit/(8*sizeof(long))] >> (bit%(8*sizeof(long)))) & 1; }

static int classify(int fd) {
    char name[160] = {0};
    ioctl(fd, EVIOCGNAME(sizeof name), name);
    if (strstr(name, "cyttsp5")) return DT_TOUCH;
    if (strstr(name, "gpio"))    return DT_BTN;
    unsigned long rel[ (REL_MAX/(8*sizeof(long)))+1 ] = {0};
    unsigned long key[ (KEY_MAX/(8*sizeof(long)))+1 ] = {0};
    unsigned long abs[ (ABS_MAX/(8*sizeof(long)))+1 ] = {0};
    ioctl(fd, EVIOCGBIT(EV_REL, sizeof rel), rel);
    ioctl(fd, EVIOCGBIT(EV_KEY, sizeof key), key);
    ioctl(fd, EVIOCGBIT(EV_ABS, sizeof abs), abs);
    if (test_bit(rel, REL_X) && test_bit(key, BTN_LEFT)) return DT_MOUSE;
    if (test_bit(abs, ABS_X) && (test_bit(key, BTN_GAMEPAD) || test_bit(key, BTN_SOUTH) || test_bit(key, BTN_A))) return DT_PAD;
    if (test_bit(key, KEY_SPACE) || test_bit(key, KEY_A)) return DT_KBD;
    return DT_NONE;
}

static void rescan(void) {
    for (int i = 0; i < 32; i++) {
        if (s_fd[i] >= 0) continue;
        char p[64]; snprintf(p, sizeof p, "/dev/input/event%d", i);
        int fd = open(p, O_RDONLY | O_NONBLOCK);
        if (fd < 0) continue;
        int t = classify(fd);
        if (t == DT_NONE) { close(fd); continue; }
        s_fd[i] = fd; s_type[i] = t;
        const char *n[] = {"none","touch","button","keyboard","mouse","gamepad"};
        fprintf(stderr, "[doomg2] input: event%d -> %s\n", i, n[t]);
    }
}

// gamepad button map
static unsigned char pad_btn(int code) {
    switch (code) {
        case BTN_SOUTH: return DK_FIRE;   // A
        case BTN_EAST:  return DK_USE;    // B
        case BTN_WEST:  return DK_RSHIFT; // X (run)
        case BTN_NORTH: return '1';       // Y
        case BTN_TL:    return DK_RALT;   // L1 strafe
        case BTN_TR:    return DK_FIRE;   // R1 fire
        case BTN_START: return DK_ENTER;
        case BTN_SELECT:return DK_ESC;
        default: return 0;
    }
}
static unsigned char goggle_btn(int code) {
    switch (code) {
        case KEY_PROG3:    return DK_USE;
        case KEY_HOMEPAGE: return DK_FIRE;
        case KEY_MENU:     return DK_ENTER;
        case KEY_BACK:     return DK_ESC;
        case KEY_SEARCH:   return DK_RSHIFT;
        default: return 0;
    }
}

static void *input_thread(void *_) {
    (void)_;
    for (int i = 0; i < 32; i++) s_fd[i] = -1;
    rescan();
    int thr = 60; { const char *e = getenv("DOOM_TOUCH_THRESH"); if (e && *e) thr = atoi(e); if (thr < 10) thr = 10; }

    // touch state
    int cx = 0, cy = 0, t_down = 0, ox = 0, oy = 0, moved = 0, hx = 0, hy = 0;
    // gamepad stick-held state
    int px = 0, py = 0;
    struct input_event ev;
    int spin = 0;

    for (;;) {
        int any = 0;
        for (int i = 0; i < 32; i++) {
            if (s_fd[i] < 0) continue;
            while (read(s_fd[i], &ev, sizeof ev) == (ssize_t)sizeof ev) {
                any = 1;
                int ty = s_type[i];
                if (ty == DT_KBD) {
                    if (ev.type == EV_KEY && ev.value < 2) { unsigned char k = s_kbd[ev.code]; if (k) push_key(ev.value, k); }
                } else if (ty == DT_MOUSE) {
                    if (ev.type == EV_REL) { if (ev.code == REL_X) mouse_motion(ev.value, 0); else if (ev.code == REL_Y) mouse_motion(0, ev.value); }
                    else if (ev.type == EV_KEY) {
                        if (ev.code == BTN_LEFT)  mouse_button(1, ev.value);
                        else if (ev.code == BTN_RIGHT) push_key(ev.value?1:0, DK_USE);
                        else if (ev.code == BTN_MIDDLE) push_key(ev.value?1:0, DK_RALT);
                    }
                } else if (ty == DT_PAD) {
                    if (ev.type == EV_KEY && ev.value < 2) { unsigned char k = pad_btn(ev.code); if (k) push_key(ev.value, k); }
                    else if (ev.type == EV_ABS) {
                        if (ev.code == ABS_X || ev.code == ABS_RX) { mouse_turn(ev.value / 2000); }         // stick -> smooth turn
                        else if (ev.code == ABS_Y) {
                            int w = (ev.value < -9000) ? DK_UP : (ev.value > 9000) ? DK_DOWN : 0;
                            if (w != py) { if (py) push_key(0, py); if (w) push_key(1, w); py = w; }
                        } else if (ev.code == ABS_HAT0X) {
                            int w = (ev.value < 0) ? DK_LEFT : (ev.value > 0) ? DK_RIGHT : 0;
                            if (w != px) { if (px) push_key(0, px); if (w) push_key(1, w); px = w; }
                        }
                    }
                } else if (ty == DT_BTN) {
                    if (ev.type == EV_KEY) { unsigned char k = goggle_btn(ev.code); if (k) push_key(ev.value ? 1 : 0, k); }
                } else if (ty == DT_TOUCH) {
                    if (ev.type == EV_ABS) {
                        if (ev.code == ABS_MT_POSITION_X || ev.code == ABS_X) cx = ev.value;
                        else if (ev.code == ABS_MT_POSITION_Y || ev.code == ABS_Y) cy = ev.value;
                    } else if (ev.type == EV_KEY && ev.code == BTN_TOUCH) {
                        if (ev.value) { t_down = 1; ox = cx; oy = cy; moved = 0; }
                        else { if (hx){push_key(0,hx);hx=0;} if (hy){push_key(0,hy);hy=0;} if (t_down && !moved) tap_key(DK_FIRE); t_down = 0; }
                    } else if (ev.type == EV_SYN && t_down) {
                        int dx = cx - ox, dy = cy - oy;
                        int wx = (dx > thr) ? DK_RIGHT : (dx < -thr) ? DK_LEFT : 0;
                        if (wx != hx) { if (hx) push_key(0, hx); if (wx) push_key(1, wx); hx = wx; }
                        int wy = (dy < -thr) ? DK_UP : (dy > thr) ? DK_DOWN : 0;
                        if (wy != hy) { if (hy) push_key(0, hy); if (wy) push_key(1, wy); hy = wy; }
                        if (wx || wy) moved = 1;
                    }
                }
            }
            if (errno == ENODEV) { close(s_fd[i]); s_fd[i] = -1; }  // hot-unplug
        }
        if (!any) usleep(2000);
        if (++spin >= 500) { spin = 0; rescan(); }   // hotplug ~ once/sec
    }
    return NULL;
}

// headtracker -> smooth turn (feeds the mouse-turn accumulator)
static void *headtrack_thread(void *_) {
    (void)_;
    const char *hp = getenv("DOOM_HEADTRACK_PIPE"); if (!hp || !*hp) return NULL;
    int div = 8; { const char *e = getenv("DOOM_HEADTRACK_SCALE"); if (e && *e) { div = atoi(e); if (div < 1) div = 1; } }
    FILE *f = fopen(hp, "r"); if (!f) return NULL;
    long prev = 0; int have = 0; char line[256];
    while (fgets(line, sizeof line, f)) {
        long yaw, pitch; if (sscanf(line, "%ld %ld", &yaw, &pitch) != 2) continue;
        if (have) { long d = yaw - prev; if (d > (1<<14)) d -= (1<<16); if (d < -(1<<14)) d += (1<<16); mouse_turn((int)(d / div)); }
        prev = yaw; have = 1;
    }
    fclose(f); return NULL;
}

int main(int argc, char **argv) {
    signal(SIGPIPE, SIG_IGN);   // a dead FB/audio pipe reader must never kill the game
    kbd_init();
    pthread_t it, ht;
    pthread_create(&it, NULL, input_thread, NULL);
    pthread_create(&ht, NULL, headtrack_thread, NULL);
    doomgeneric_Create(argc, argv);
    for (;;) doomgeneric_Tick();
    return 0;
}
