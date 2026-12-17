/* g2shot — native (on-goggles, aarch64) screenshotter for DJI Goggles 2.
 * No ffmpeg, no host deps. Triggers /proc/display dumpframe, reads the plane
 * from /blackbox, converts to a PNG and writes it to stdout (or a file).
 * Uses the device's libz for PNG compression (-lz; present on Android).
 *
 *   plane 7 (default): full screen, video + OSD          (BGRA -> RGB)
 *   plane 4          : video only, no OSD, NV12 stride 2048 (BT.601 -> RGB)
 *   plane 5 / 6      : OSD/gfx overlay only               (BGRA -> RGB)
 *
 * Usage (on device): g2shot [plane] [outfile|-]
 * From host:         adb exec-out /data/local/tmp/g2shot 7 > shot.png
 *                    adb exec-out /data/local/tmp/g2shot 4 > video.png   (no OSD)
 *
 * Build: aarch64-linux-android28-clang -O2 g2shot.c -lz -o g2shot
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <zlib.h>

#define STRIDE 2048
#define W 1920
#define H 1080

static int clampb(int v){ return v<0?0:(v>255?255:v); }
static void be32(unsigned char*p,unsigned v){p[0]=v>>24;p[1]=v>>16;p[2]=v>>8;p[3]=v;}

/* write one PNG chunk (type + data) with CRC */
static int png_chunk(int out,const char*type,const unsigned char*data,unsigned len){
    unsigned char hdr[8]; be32(hdr,len); memcpy(hdr+4,type,4);
    uLong crc=crc32(0,(const Bytef*)type,4);
    if(len) crc=crc32(crc,data,len);
    unsigned char c[4]; be32(c,(unsigned)crc);
    if(write(out,hdr,8)!=8) return -1;
    if(len && write(out,data,len)!=(ssize_t)len) return -1;
    if(write(out,c,4)!=4) return -1;
    return 0;
}

/* encode a top-down RGB (W*H*3) buffer as PNG colortype 2 to fd out */
static int write_png(int out,const unsigned char*rgb){
    static const unsigned char sig[8]={137,80,78,71,13,10,26,10};
    if(write(out,sig,8)!=8) return -1;
    unsigned char ihdr[13];
    be32(ihdr,W); be32(ihdr+4,H);
    ihdr[8]=8; ihdr[9]=2; ihdr[10]=0; ihdr[11]=0; ihdr[12]=0;
    if(png_chunk(out,"IHDR",ihdr,13)) return -1;

    /* filtered raw: each row prefixed with filter byte 0 */
    long rb=(long)W*3, flen=(rb+1)*H;
    unsigned char* filt=malloc(flen);
    for(int y=0;y<H;y++){ filt[(rb+1)*y]=0; memcpy(filt+(rb+1)*y+1, rgb+rb*y, rb); }

    uLongf clen=compressBound(flen);
    unsigned char* comp=malloc(clen);
    if(compress2(comp,&clen,filt,flen,6)!=Z_OK){ free(filt);free(comp);return -1; }
    free(filt);
    int rc=png_chunk(out,"IDAT",comp,clen); free(comp);
    if(rc) return -1;
    return png_chunk(out,"IEND",NULL,0);
}

int main(int argc,char**argv){
    int plane = argc>1 ? atoi(argv[1]) : 7;
    const char* outpath = argc>2 ? argv[2] : "-";
    char dev[64]; snprintf(dev,sizeof dev,"/blackbox/.g2shot_%d.bin",(int)getpid());

    char cmd[160];
    snprintf(cmd,sizeof cmd,"dumpframe,vop=0,plane=%d,num=1,path=%s",plane,dev);
    int t=open("/proc/display/testcmd",O_WRONLY);
    if(t<0){ perror("open testcmd"); return 1; }
    if(write(t,cmd,strlen(cmd))<0){ perror("write testcmd"); return 1; }
    close(t);
    usleep(400*1000);

    int f=open(dev,O_RDONLY);
    if(f<0){ fprintf(stderr,"dump not produced (plane %d)\n",plane); return 1; }
    long cap = (plane==4)? (long)STRIDE*H*3/2 : (long)STRIDE*H*4;
    unsigned char* raw=malloc(cap);
    long n=0,r; while((r=read(f,raw+n,cap-n))>0){ n+=r; if(n>=cap)break; }
    close(f); unlink(dev);

    unsigned char* rgb=malloc((long)W*H*3);
    if(plane==4){
        const unsigned char* Y=raw;
        const unsigned char* UV=raw+(long)STRIDE*H;
        for(int y=0;y<H;y++) for(int x=0;x<W;x++){
            int c=Y[y*STRIDE+x]-16;
            int d=UV[(y>>1)*STRIDE+(x>>1)*2]-128;
            int e=UV[(y>>1)*STRIDE+(x>>1)*2+1]-128;
            unsigned char* p=rgb+((long)y*W+x)*3;
            p[0]=clampb((298*c+409*e+128)>>8);
            p[1]=clampb((298*c-100*d-208*e+128)>>8);
            p[2]=clampb((298*c+516*d+128)>>8);
        }
    } else {
        /* BGRA stride W*4 -> RGB */
        for(long i=0;i<(long)W*H;i++){
            rgb[i*3+0]=raw[i*4+2];
            rgb[i*3+1]=raw[i*4+1];
            rgb[i*3+2]=raw[i*4+0];
        }
    }
    free(raw);

    int out = strcmp(outpath,"-")? open(outpath,O_WRONLY|O_CREAT|O_TRUNC,0644) : 1;
    if(out<0){ perror("open out"); return 1; }
    int rc=write_png(out,rgb);
    if(out!=1) close(out);
    free(rgb);
    return rc?1:0;
}
