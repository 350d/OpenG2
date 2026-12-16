// g2_sound_stub.c - silent no-op MUSIC module for the G2 build (no SDL).
// (SFX come from g2_sound_pcm.c's DG_sound_module; music stays off.)
#include <stddef.h>
#include "i_sound.h"

static boolean m_init(void) { return true; }
static void    m_v0(void) {}
static void    m_vol(int v) { (void)v; }
static void   *m_reg(void *d, int l) { (void)d; (void)l; return NULL; }
static void    m_unreg(void *h) { (void)h; }
static void    m_play(void *h, boolean lp) { (void)h; (void)lp; }
static boolean m_playing(void) { return false; }

music_module_t DG_music_module = {
    NULL, 0,          // sound_devices, num_sound_devices
    m_init,           // Init
    m_v0,             // Shutdown
    m_vol,            // SetMusicVolume
    m_v0,             // PauseMusic
    m_v0,             // ResumeMusic
    m_reg,            // RegisterSong
    m_unreg,          // UnRegisterSong
    m_play,           // PlaySong
    m_v0,             // StopSong
    m_playing,        // MusicIsPlaying
    m_v0,             // Poll
};
