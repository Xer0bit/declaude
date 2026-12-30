/* Interpose gethostname so Electron/Node's os.hostname() returns DECLAUDE_FAKE_HOSTNAME. */
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <dlfcn.h>

typedef int (*gethostname_fn)(char *, size_t);

static int my_gethostname(char *name, size_t len) {
    static gethostname_fn real = NULL;
    const char *h = getenv("DECLAUDE_FAKE_HOSTNAME");
    if (h && *h && name && len > strlen(h)) {
        strcpy(name, h);
        return 0;
    }
    if (!real) real = (gethostname_fn)dlsym(RTLD_NEXT, "gethostname");
    if (!real) return -1;
    return real(name, len);
}

__attribute__((used)) static struct { const void *replacement; const void *replacee; }
_interpose_gethost __attribute__((section("__DATA,__interpose"))) = { (const void *)&my_gethostname, (const void *)&gethostname };
