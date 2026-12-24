/* Preloaded into the replayer beside RenderDoc: records a short stretch of it into $CAPTURE_TO. */
#include <dlfcn.h>
#include <pthread.h>
#include <stdlib.h>
#include <unistd.h>

/* Places in RENDERDOC_API_1_0_0, a struct of function pointers. */
enum { SET_PATH = 11, START = 19, END = 21, FUNCTIONS = 26 };

static void* record(void* unused) {
    int (*get)(int, void**) = NULL;
    void** api = NULL;
    usleep(1500000);
    void* library = dlopen("librenderdoc.so", RTLD_NOW | RTLD_NOLOAD);
    if (library) {
        get = (int (*)(int, void**))dlsym(library, "RENDERDOC_GetAPI");
    }
    if (get && get(10000, (void**)&api)) {
        ((void (*)(const char*))api[SET_PATH])(getenv("CAPTURE_TO"));
        ((void (*)(void*, void*))api[START])(NULL, NULL);
        usleep(100000);
        ((unsigned (*)(void*, void*))api[END])(NULL, NULL);
    }
    return unused;
}

__attribute__((constructor)) static void begin(void) {
    pthread_t thread;
    if (getenv("CAPTURE_TO")) {
        pthread_create(&thread, NULL, record, NULL);
    }
}
