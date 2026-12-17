// dp_hook.c -- minimal DisplayPortProcess hook for the DJI Goggles 2.
//
// Loaded into dji_glasses by inject.c. It intercepts DisplayPortProcess in
// libapp_util.so and logs each MSP DisplayPort WRITE_STRING with the RAW attr
// byte -- read at buf+0x17 BEFORE the goggles mask it to attr & 3. Bits 2..7
// are what the covert channel uses (see docs/covert-displayport-attr.md); here
// they are only read and logged, nothing on the goggles is changed.
//
// Buffer layout (arg1 = x1), WRITE_STRING:
//   buf+0x14 sub-command (3 = WRITE_STRING)
//   buf+0x15 row   buf+0x16 col   buf+0x17 attr   buf+0x18.. char codes
//
// Address: load_bias = maps_base - 0x7000, because libapp_util's first
// executable LOAD segment has p_vaddr 0x7000 at file offset 0. Patch
// maps_base + vaddr and the detour lands 0x7000 past the function and never
// fires. Confirm the bias for the build in hand with `llvm-readelf -l`.
//
// Hook style: a 16-byte absolute jump at the function entry into our hook; the
// overwritten 16 bytes live in a naked in-.text slot (already R-X, file-backed)
// that tail-jumps back to target+16, so no executable anonymous page and no
// mprotect(PROT_EXEC) is needed. The entry's first 16 bytes on this build are
// `sub sp,..` + 3x `stp` -- all PC-independent, safe to relocate.
//
// Build (NDK): $CC -O2 -shared -fPIC -s -o dp_hook.so dp_hook.c
#define _GNU_SOURCE
#include <stdint.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include "hookkit.h"

#define LOGFILE "/data/local/tmp/dp_hook.log"
#define SKEW    0x7000UL        // load_bias = maps_base - SKEW
#define VA      0x113338UL      // DisplayPortProcess, file vaddr on 10.00.81.84
#define MAXLOG  2000

static void emit(const char *b, int n){
    int fd=open(LOGFILE,O_WRONLY|O_CREAT|O_APPEND,0644);
    if(fd>=0){ (void)write(fd,b,n); close(fd); }
}
static void lg(const char *f, ...){
    char b[256]; va_list a; va_start(a,f);
    int n=vsnprintf(b,sizeof b,f,a); va_end(a);
    if(n>0) emit(b, n<(int)sizeof b ? n : (int)sizeof b);
}
static int mem_write(void *dst, const void *src, size_t n){
    int fd=open("/proc/self/mem",O_RDWR); if(fd<0) return -1;
    ssize_t w=pwrite(fd,src,n,(off_t)(uintptr_t)dst); close(fd);
    return w==(ssize_t)n ? 0 : -1;
}

typedef long (*fn_t)(void*,void*,long,long,long,long,long,long);

// In-.text slot holding the original 16 bytes + a jump back to target+16.
__attribute__((naked,aligned(16)))
static long orig_slot(void*a,void*b,long c,long d,long e,long f,long g,long h){
    __asm__ volatile("nop;nop;nop;nop;nop;nop;nop;nop;nop;nop;nop;nop;nop;nop;nop;nop");
}
static fn_t g_orig=(fn_t)orig_slot;
static volatile unsigned logged=0;

static long hook(void*x0,void*x1,long x2,long x3,long x4,long x5,long x6,long x7){
    unsigned char *b=(unsigned char*)x1;
    if(b && b[0x14]==3 && logged<MAXLOG){            // WRITE_STRING
        unsigned attr=b[0x17];                        // raw, pre-mask
        char s[33]; int i=0;
        for(; i<32; i++){ unsigned c=b[0x18+i]; if(!c) break;
                          s[i]=(c>=0x20&&c<0x7f)?(char)c:'.'; }
        s[i]=0;
        logged++;
        lg("WRITE_STRING row=%2u col=%2u attr=0x%02x upper6=0x%02x blink=%u str=\"%s\"\n",
           b[0x15], b[0x16], attr, (attr>>2)&0x3f, (attr>>6)&1, s);
    }
    return g_orig(x0,x1,x2,x3,x4,x5,x6,x7);
}

static uint64_t lib_base(const char *name){
    int fd=open("/proc/self/maps",O_RDONLY); if(fd<0) return 0;
    char buf[8192], ln[512]; int ll=0; uint64_t base=0; ssize_t r;
    while((r=read(fd,buf,sizeof buf))>0)
        for(ssize_t k=0;k<r;k++){
            char c=buf[k];
            if(c!='\n' && ll<511){ ln[ll++]=c; continue; }
            ln[ll]=0; ll=0;
            if(strstr(ln,name)){
                uint64_t s=strtoull(ln,NULL,16);
                if(!base || s<base) base=s;
            }
        }
    close(fd); return base;
}

__attribute__((constructor))
static void init(void){
    uint64_t mb=lib_base("libapp_util.so"); if(!mb) return;
    uint64_t target=mb - SKEW + VA;

    // Fill the slot: original 16 bytes, then a jump to target+16.
    uint8_t slot[32];
    memcpy(slot, (void*)target, 16);
    odji_hk_encode_jump(slot+16, target+16);
    if(mem_write((void*)orig_slot, slot, 32)!=0) return;
    __builtin___clear_cache((char*)orig_slot,(char*)orig_slot+32);

    // Redirect the entry to our hook.
    uint8_t jmp[16];
    odji_hk_encode_jump(jmp, (uint64_t)hook);
    if(mem_write((void*)target, jmp, 16)!=0) return;
    __builtin___clear_cache((char*)target,(char*)target+16);

    lg("[dp_hook] armed target=0x%llx (base=0x%llx)\n",
       (unsigned long long)target,(unsigned long long)mb);
}
