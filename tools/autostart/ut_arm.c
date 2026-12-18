// Arm the upgrade_test saved-cmd trigger using the goggles' own library,
// so the on-disk tag/block format is guaranteed correct.
// Usage: ut_arm "<shell command to run on next boot>"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <dlfcn.h>

struct cfg { int mode; char _pad[4]; char dir[0x100]; };

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "usage: ut_arm <cmd>\n"); return 1; }
    const char *cmd = argv[1];
    int n = (int)strlen(cmd);

    void *h = dlopen("libupgrade_common.so", RTLD_NOW | RTLD_GLOBAL);
    if (!h) { printf("dlopen fail: %s\n", dlerror()); return 2; }

    int (*info_init)(void *)                         = dlsym(h, "upgrade_info_init");
    int (*set_int_tag)(const char *, int)            = dlsym(h, "upgrade_info_set_int_tag");
    int (*save_block)(const char *, const void *, int)= dlsym(h, "upgrade_info_save_block");
    int (*get_int_tag)(const char *, int *)          = dlsym(h, "upgrade_info_get_int_tag");
    printf("sym init=%p set=%p save=%p get=%p\n", info_init, set_int_tag, save_block, get_int_tag);
    if (!info_init || !set_int_tag || !save_block) return 3;

    struct cfg c; memset(&c, 0, sizeof c);
    c.mode = 0;
    strcpy(c.dir, "/cache/upgrade_test/");

    int ri = info_init(&c);
    int rs = set_int_tag("client_saved_cmd_size", n);
    int rb = save_block("UP_TEST_SAVED_CMD", cmd, n);
    printf("init=%d set_int_tag=%d save_block=%d n=%d\n", ri, rs, rb, n);

    if (get_int_tag) {
        int v = -1; int rg = get_int_tag("client_saved_cmd_size", &v);
        printf("readback get_int_tag ret=%d value=%d\n", rg, v);
    }
    return 0;
}
