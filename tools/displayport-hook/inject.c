// inject.c -- minimal aarch64 ptrace .so injector for the DJI Goggles 2
// (Android 9, API 28). Runs ON the goggles as root; needs SELinux permissive
// for the cross-domain ptrace (see docs/selinux-permissive.md).
//
//   inject <pid> <abs_so_path>
//
// Mechanism: PTRACE_ATTACH the target, resolve dlopen() in it by taking our own
// dlopen offset within libdl.so and rebasing it onto the target's libdl base
// (same /system file => same offset). Write the .so path onto the target stack
// red-zone, set x0=path, x1=RTLD_NOW, pc=dlopen, LR=0 and continue. The call
// returns to address 0 -> SIGSEGV, which we catch; x0 then holds the dlopen
// handle (0 = failure). Restore the saved registers and detach, so the target
// keeps running with the library (and its constructor hook) loaded.
//
// The injector patches no target code itself; it only loads an extra .so, which
// does its own in-process hook. Reversible by restarting the target.
//
// Build (NDK): $CC -O2 -s -o inject inject.c   with
//   CC=$NDK/toolchains/llvm/prebuilt/*/bin/aarch64-linux-android28-clang
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <unistd.h>
#include <fcntl.h>
#include <dlfcn.h>
#include <sys/ptrace.h>
#include <sys/wait.h>
#include <sys/uio.h>
#include <elf.h>

// aarch64 register set (NT_PRSTATUS): 31 GPRs, sp, pc, pstate.
struct a64_regs { uint64_t regs[31]; uint64_t sp; uint64_t pc; uint64_t pstate; };

static int getregs(pid_t pid, struct a64_regs *r){
    struct iovec io={ .iov_base=r, .iov_len=sizeof(*r) };
    return ptrace(PTRACE_GETREGSET, pid, (void*)NT_PRSTATUS, &io);
}
static int setregs(pid_t pid, struct a64_regs *r){
    struct iovec io={ .iov_base=r, .iov_len=sizeof(*r) };
    return ptrace(PTRACE_SETREGSET, pid, (void*)NT_PRSTATUS, &io);
}

// Lowest load address of a mapping whose path contains `needle`, from maps.
static uint64_t map_base(pid_t pid, const char *needle){
    char p[64]; snprintf(p,sizeof p,"/proc/%d/maps", pid);
    FILE *f=fopen(p,"r"); if(!f) return 0;
    char line[512]; uint64_t base=0;
    while(fgets(line,sizeof line,f))
        if(strstr(line, needle)){
            uint64_t s=strtoull(line,NULL,16);
            if(base==0 || s<base) base=s;
        }
    fclose(f); return base;
}

static int write_mem(pid_t pid, uint64_t addr, const void *buf, size_t n){
    struct iovec local={ .iov_base=(void*)buf, .iov_len=n };
    struct iovec remote={ .iov_base=(void*)addr, .iov_len=n };
    return process_vm_writev(pid,&local,1,&remote,1,0)==(ssize_t)n ? 0 : -1;
}

int main(int argc,char**argv){
    if(argc<3){ fprintf(stderr,"usage: %s <pid> <abs_so_path>\n",argv[0]); return 2; }
    pid_t pid=atoi(argv[1]);
    const char *sopath=argv[2];
    size_t solen=strlen(sopath)+1;

    void *my_dlopen=dlsym(RTLD_DEFAULT,"dlopen");
    if(!my_dlopen){ fprintf(stderr,"dlsym(dlopen) failed\n"); return 1; }
    uint64_t my_libdl=map_base(getpid(),"/libdl.so");
    uint64_t tgt_libdl=map_base(pid,"/libdl.so");
    if(!my_libdl||!tgt_libdl){ fprintf(stderr,"libdl base: self=%p tgt=%p\n",(void*)my_libdl,(void*)tgt_libdl); return 1; }
    uint64_t remote_dlopen=tgt_libdl + ((uint64_t)my_dlopen - my_libdl);

    if(ptrace(PTRACE_ATTACH,pid,0,0)<0){ perror("ATTACH"); return 1; }
    int st; waitpid(pid,&st,0);

    struct a64_regs saved,regs;
    if(getregs(pid,&saved)<0){ perror("GETREGSET"); ptrace(PTRACE_DETACH,pid,0,0); return 1; }
    regs=saved;

    // Path string in the stack red-zone, 16-byte aligned; call frame below it.
    uint64_t str_addr=(saved.sp-512) & ~0xFULL;
    if(write_mem(pid,str_addr,sopath,solen)<0){ perror("write path"); ptrace(PTRACE_DETACH,pid,0,0); return 1; }
    regs.sp=(str_addr-256) & ~0xFULL;
    regs.regs[0]=str_addr;   // const char* filename
    regs.regs[1]=2;          // RTLD_NOW
    regs.regs[30]=0;         // LR=0 -> SIGSEGV on return == call finished
    regs.pc=remote_dlopen;
    if(setregs(pid,&regs)<0){ perror("SETREGSET"); ptrace(PTRACE_DETACH,pid,0,0); return 1; }

    // Run until the call returns into address 0 (SIGSEGV); tolerate other stops.
    uint64_t handle=0;
    for(int i=0;i<64;i++){
        if(ptrace(PTRACE_CONT,pid,0,0)<0){ perror("CONT"); break; }
        if(waitpid(pid,&st,0)<0){ perror("waitpid"); break; }
        if(WIFEXITED(st)||WIFSIGNALED(st)){ fprintf(stderr,"[inj] target gone\n"); return 1; }
        if(!WIFSTOPPED(st)) continue;
        int sig=WSTOPSIG(st);
        struct a64_regs cur; getregs(pid,&cur);
        if(sig==SIGSEGV && cur.pc<0x1000){ handle=cur.regs[0]; break; }  // return trap
        if(sig==SIGTRAP) continue;
        ptrace(PTRACE_CONT,pid,0,(void*)(long)sig); waitpid(pid,&st,0);  // forward
    }

    setregs(pid,&saved);
    ptrace(PTRACE_DETACH,pid,0,0);
    fprintf(stderr,"[inj] dlopen handle=0x%llx (%s)\n",
            (unsigned long long)handle, handle?"OK":"FAIL");
    return handle?0:1;
}
