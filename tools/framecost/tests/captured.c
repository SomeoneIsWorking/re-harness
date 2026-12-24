/* Preloaded into the replayer beside RenderDoc: records the time between its first two batches into
   $CAPTURE_TO. RenderDoc wants to be asked by the thread that calls Vulkan, which writes them. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/uio.h>
#include <unistd.h>

/* Places in RENDERDOC_API_1_0_0, a struct of function pointers. */
enum { SET_PATH = 11, START = 19, END = 21 };

static void** renderdoc(void) {
    void** api = NULL;
    void* library = dlopen("librenderdoc.so", RTLD_NOW | RTLD_NOLOAD);
    int (*get)(int, void**) =
        library ? (int (*)(int, void**))dlsym(library, "RENDERDOC_GetAPI") : NULL;
    return get && get(10000, (void**)&api) ? api : NULL;
}

static void wrote(int file) {
    static int batches = 0;
    char link[64];
    char path[4096] = {0};
    snprintf(link, sizeof link, "/proc/self/fd/%d", file);
    if (batches > 1 || readlink(link, path, sizeof path - 1) < 0 ||
        !strstr(path, "/batches.jsonl")) {
        return;
    }
    void** api = renderdoc();
    if (api && ++batches == 1) {
        ((void (*)(const char*))api[SET_PATH])(getenv("CAPTURE_TO"));
        ((void (*)(void*, void*))api[START])(NULL, NULL);
    } else if (api) {
        ((unsigned (*)(void*, void*))api[END])(NULL, NULL);
    }
}

ssize_t write(int file, const void* data, size_t size) {
    ssize_t done =
        ((ssize_t (*)(int, const void*, size_t))dlsym(RTLD_NEXT, "write"))(file, data, size);
    wrote(file);
    return done;
}

ssize_t writev(int file, const struct iovec* parts, int count) {
    ssize_t done = ((ssize_t (*)(int, const struct iovec*, int))dlsym(RTLD_NEXT, "writev"))(
        file, parts, count);
    wrote(file);
    return done;
}
