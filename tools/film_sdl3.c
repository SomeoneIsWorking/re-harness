/* film_sdl3.c - films an SDL3 program from the inside; film_sdl3.py builds and runs it.
 *
 * Preloaded between the program and libSDL3.so.0. The program's clock is ours: it moves only when the
 * program sleeps, so every picture falls exactly on its frame however busy the host is, and the same
 * input gives the same film. Each film frame is the last picture presented before it. Sound is what the
 * program queues, placed where the clock stood. Input comes from a script, as ordinary SDL events at
 * exact film frames. The window stays hidden and nothing is played aloud.
 *
 * It covers programs that push sound with SDL_PutAudioStreamData (16-bit stereo) or give SDL a callback for it, and
 * pace themselves on the thread that presents with SDL_Delay{NS,Precise}, or with nanosleep against CLOCK_MONOTONIC.
 * SDL_Delay is left alone: other threads poll with it.
 *
 * Environment: FILM_VIDEO, FILM_AUDIO (files or pipes; absent = play the script, film nothing),
 * FILM_EVENTS, FILM_SIZE=WxH, FILM_FPS, FILM_REFRESH (Hz the program is told), FILM_FIRST, FILM_LAST,
 * FILM_FINGERS=1 (draw the script's fingers).
 */
#define _GNU_SOURCE
#include <SDL3/SDL.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/auxv.h>
#include <time.h>
#include <unistd.h>

#define REAL(name) ((__typeof__(&name))real(#name))
#define NS 1000000000ull
#define FINGERS 4

static void *real(const char *name) {
    void *found = dlsym(RTLD_NEXT, name);
    if (!found) {
        fprintf(stderr, "film: SDL has no %s\n", name);
        _exit(4);
    }
    return found;
}

static long setting(const char *name, long otherwise) {
    const char *text = getenv(name);
    return text && *text ? atol(text) : otherwise;
}

struct event {
    long frame;
    char kind[16], what[24], state[8];
    float x, y;
};

static SDL_AtomicInt s_ready;
static Uint64 s_now = NS;
static SDL_ThreadID s_presenter;
static long s_fps, s_frame, s_first, s_last, s_refresh;
static int s_width, s_height, s_show_fingers;
static int s_video = -1, s_audio = -1;
static Uint8 *s_picture;
static Uint64 s_sound_at; /* sample frames written so far */
static int s_rate;
static struct event *s_events;
static size_t s_event_count, s_event_next;
static struct { bool down; float x, y; } s_fingers[FINGERS];
static SDL_Window *s_window;
/* The stream of a program that hands over sound when asked; no device ever asks, the film does. */
static struct { SDL_AudioStream *stream; SDL_AudioStreamCallback ask; void *user; int rate; Uint64 asked; bool playing; } s_pull;

static void write_all(int fd, const void *data, size_t size) {
    const Uint8 *at = data;
    while (size) {
        const ssize_t put = write(fd, at, size);
        if (put <= 0) {
            perror("film: write");
            _exit(4);
        }
        at += put;
        size -= (size_t)put;
    }
}

static void read_events(const char *path) {
    FILE *file = fopen(path, "r");
    if (!file) {
        perror(path);
        _exit(4);
    }
    char line[256];
    while (fgets(line, sizeof line, file)) {
        struct event event = {0};
        const int got = sscanf(line, "%ld %15s %23s %7s %f %f", &event.frame, event.kind, event.what,
                               event.state, &event.x, &event.y);
        if (got < 4) {
            continue;
        }
        s_events = realloc(s_events, (s_event_count + 1) * sizeof *s_events);
        s_events[s_event_count++] = event;
    }
    fclose(file);
}

static void start(void) {
    if (SDL_GetAtomicInt(&s_ready)) {
        return;
    }
    s_fps = setting("FILM_FPS", 60);
    s_refresh = setting("FILM_REFRESH", s_fps);
    s_first = setting("FILM_FIRST", 0);
    s_last = setting("FILM_LAST", 600);
    s_show_fingers = (int)setting("FILM_FINGERS", 0);
    const char *size = getenv("FILM_SIZE");
    if (!size || sscanf(size, "%dx%d", &s_width, &s_height) != 2) {
        s_width = 1920;
        s_height = 1080;
    }
    s_picture = calloc((size_t)s_width * s_height, 4);
    const char *path = getenv("FILM_EVENTS");
    if (path && *path) {
        read_events(path);
    }
    path = getenv("FILM_VIDEO");
    if (path && *path) {
        s_video = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    }
    path = getenv("FILM_AUDIO");
    if (path && *path) {
        s_audio = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    }
    unsetenv("LD_PRELOAD");
    SDL_SetAtomicInt(&s_ready, 1);
}

static void dot(Uint8 *out, float fx, float fy) {
    const float radius = (float)s_height * 0.045f;
    const int cx = (int)(fx * (float)s_width), cy = (int)(fy * (float)s_height);
    for (int y = SDL_max(0, cy - (int)radius); y < SDL_min(s_height, cy + (int)radius); y++) {
        for (int x = SDL_max(0, cx - (int)radius); x < SDL_min(s_width, cx + (int)radius); x++) {
            const float d = SDL_sqrtf((float)((x - cx) * (x - cx) + (y - cy) * (y - cy))) / radius;
            if (d > 1.0f) {
                continue;
            }
            const float a = d > 0.86f ? 0.85f : 0.38f;
            Uint8 *p = out + ((size_t)y * s_width + x) * 4;
            for (int c = 0; c < 3; c++) {
                p[c] = (Uint8)((float)p[c] * (1.0f - a) + 255.0f * a);
            }
        }
    }
}

static void emit_picture(void) {
    static Uint8 *marked;
    const Uint8 *out = s_picture;
    if (s_show_fingers) {
        const size_t size = (size_t)s_width * s_height * 4;
        marked = marked ? marked : malloc(size);
        memcpy(marked, s_picture, size);
        for (int i = 0; i < FINGERS; i++) {
            if (s_fingers[i].down) {
                dot(marked, s_fingers[i].x, s_fingers[i].y);
            }
        }
        out = marked;
    }
    write_all(s_video, out, (size_t)s_width * s_height * 4);
}

static void send_key(const struct event *event) {
    char name[24];
    snprintf(name, sizeof name, "%s", event->what);
    for (char *c = name; *c; c++) {
        *c = *c == '_' ? ' ' : *c;
    }
    SDL_Event out = {0};
    const bool down = !strcmp(event->state, "down");
    out.type = down ? SDL_EVENT_KEY_DOWN : SDL_EVENT_KEY_UP;
    out.key.key = SDL_GetKeyFromName(name);
    out.key.scancode = SDL_GetScancodeFromName(name);
    out.key.down = down;
    out.key.windowID = SDL_GetWindowID(s_window);
    if (out.key.key == SDLK_UNKNOWN) {
        fprintf(stderr, "film: no key called %s\n", name);
        _exit(4);
    }
    SDL_PushEvent(&out);
}

static void send_finger(const struct event *event) {
    const int id = atoi(event->what);
    if (id < 1 || id > FINGERS) {
        fprintf(stderr, "film: fingers are 1 to %d\n", FINGERS);
        _exit(4);
    }
    SDL_Event out = {0};
    out.type = !strcmp(event->state, "down")   ? SDL_EVENT_FINGER_DOWN
               : !strcmp(event->state, "move") ? SDL_EVENT_FINGER_MOTION
                                               : SDL_EVENT_FINGER_UP;
    out.tfinger.fingerID = (SDL_FingerID)id;
    out.tfinger.x = event->x;
    out.tfinger.y = event->y;
    out.tfinger.windowID = SDL_GetWindowID(s_window);
    s_fingers[id - 1].down = out.type != SDL_EVENT_FINGER_UP;
    if (s_fingers[id - 1].down) {
        s_fingers[id - 1].x = event->x;
        s_fingers[id - 1].y = event->y;
    }
    SDL_PushEvent(&out);
}

static void send_events(void) {
    while (s_event_next < s_event_count && s_events[s_event_next].frame <= s_frame) {
        const struct event *event = &s_events[s_event_next++];
        if (!strcmp(event->kind, "key")) {
            send_key(event);
        } else if (!strcmp(event->kind, "finger")) {
            send_finger(event);
        } else if (!strcmp(event->kind, "window")) {
            REAL(SDL_SetWindowSize)(s_window, atoi(event->what), atoi(event->state));
        } else {
            fprintf(stderr, "film: what is \"%s\"?\n", event->kind);
            _exit(4);
        }
    }
}

/* Asks for the sound of the time gone by since the last asking; time spent paused is skipped. */
static void pull_sound(void) {
    if (!s_pull.stream) {
        return;
    }
    const Uint64 due = (s_now - NS) * (Uint64)s_pull.rate / NS;
    if (s_pull.playing && due > s_pull.asked) {
        const int bytes = (int)(due - s_pull.asked) * 4;
        s_pull.ask(s_pull.user, s_pull.stream, bytes, bytes);
    }
    s_pull.asked = due;
}

/* The clock passes `until`; every film frame on the way gets its picture. */
static void pass_time(Uint64 until) {
    for (;;) {
        /* Half a frame off the program's own schedule, so no picture arrives on the edge between two. */
        const Uint64 next = NS + (Uint64)(s_frame * 2 + 1) * NS / (Uint64)(2 * s_fps);
        if (next > until) {
            break;
        }
        s_now = next;
        if (s_frame >= s_first && s_video >= 0) {
            emit_picture();
        }
        pull_sound();
        s_frame++;
        send_events();
        if (s_frame >= s_last) {
            fprintf(stderr, "film: %ld frames, sound at %d Hz\n", s_frame - s_first, s_rate);
            fflush(NULL);
            _exit(0);
        }
    }
    s_now = until;
}

static void sleep_for(Uint64 ns) {
    start();
    if (s_presenter && SDL_GetCurrentThreadID() == s_presenter) {
        pass_time(s_now + ns);
    } else {
        REAL(SDL_DelayNS)(ns);
    }
}

Uint64 SDL_GetTicksNS(void) {
    start();
    return s_now;
}
Uint64 SDL_GetTicks(void) {
    return SDL_GetTicksNS() / 1000000;
}
Uint64 SDL_GetPerformanceCounter(void) {
    return SDL_GetTicksNS();
}
Uint64 SDL_GetPerformanceFrequency(void) {
    return NS;
}
void SDL_DelayNS(Uint64 ns) {
    sleep_for(ns);
}
void SDL_DelayPrecise(Uint64 ns) {
    sleep_for(ns);
}

/* Only the program's own waits and readings move to the film's clock: SDL and the graphics driver share the thread. */
static bool from_program(void *caller) {
    Dl_info at, program;
    return s_presenter && SDL_GetCurrentThreadID() == s_presenter && dladdr(caller, &at) &&
           dladdr((void *)getauxval(AT_ENTRY), &program) && at.dli_fbase == program.dli_fbase;
}
int nanosleep(const struct timespec *wanted, struct timespec *left) {
    if (!from_program(__builtin_return_address(0))) {
        return REAL(nanosleep)(wanted, left);
    }
    pass_time(s_now + (Uint64)wanted->tv_sec * NS + (Uint64)wanted->tv_nsec);
    return 0;
}
int clock_gettime(clockid_t clock, struct timespec *out) {
    if (clock != CLOCK_MONOTONIC || !from_program(__builtin_return_address(0))) {
        return REAL(clock_gettime)(clock, out);
    }
    out->tv_sec = (time_t)(s_now / NS);
    out->tv_nsec = (long)(s_now % NS);
    return 0;
}

/* A hidden window is filmed as one that is seen, on a display of the asked-for rate. */
SDL_Window *SDL_CreateWindow(const char *title, int w, int h, SDL_WindowFlags flags) {
    start();
    /* Every size the program asks for afterwards is refused; only the script changes it. */
    s_window = REAL(SDL_CreateWindow)(title, s_width, s_height,
                                      (flags | SDL_WINDOW_HIDDEN) & ~(SDL_WindowFlags)SDL_WINDOW_HIGH_PIXEL_DENSITY);
    s_presenter = SDL_GetCurrentThreadID();
    (void)w;
    (void)h;
    return s_window;
}
bool SDL_SetWindowSize(SDL_Window *window, int w, int h) {
    (void)window;
    (void)w;
    (void)h;
    return true;
}
bool SDL_ShowWindow(SDL_Window *window) {
    (void)window;
    return true;
}
SDL_WindowFlags SDL_GetWindowFlags(SDL_Window *window) {
    return REAL(SDL_GetWindowFlags)(window) &
           ~(SDL_WindowFlags)(SDL_WINDOW_HIDDEN | SDL_WINDOW_MINIMIZED | SDL_WINDOW_OCCLUDED);
}
const SDL_DisplayMode *SDL_GetCurrentDisplayMode(SDL_DisplayID display) {
    static SDL_DisplayMode mode;
    (void)display;
    start();
    mode.w = s_width;
    mode.h = s_height;
    mode.refresh_rate = (float)s_refresh;
    mode.refresh_rate_numerator = (int)s_refresh;
    mode.refresh_rate_denominator = 1;
    return &mode;
}
/* The desktop's clipboard belongs to the user: the program copies to and pastes from the film's own. */
static char *s_clipboard;
bool SDL_SetClipboardText(const char *text) {
    SDL_free(s_clipboard);
    s_clipboard = SDL_strdup(text ? text : "");
    return true;
}
char *SDL_GetClipboardText(void) {
    return SDL_strdup(s_clipboard ? s_clipboard : "");
}
bool SDL_HasClipboardText(void) {
    return s_clipboard && *s_clipboard;
}

bool SDL_SetRenderVSync(SDL_Renderer *renderer, int vsync) {
    (void)renderer;
    (void)vsync;
    return true;
}

static void keep_picture(SDL_Renderer *renderer) {
    int w = 0, h = 0;
    SDL_RendererLogicalPresentation mode;
    SDL_GetRenderLogicalPresentation(renderer, &w, &h, &mode);
    SDL_SetRenderLogicalPresentation(renderer, 0, 0, SDL_LOGICAL_PRESENTATION_DISABLED);
    SDL_Surface *raw = SDL_RenderReadPixels(renderer, NULL);
    SDL_SetRenderLogicalPresentation(renderer, w, h, mode);
    if (!raw || raw->w > s_width || raw->h > s_height) {
        fprintf(stderr, "film: frame %ld is %dx%d, too large for %dx%d\n", s_frame, raw ? raw->w : 0,
                raw ? raw->h : 0, s_width, s_height);
        SDL_DestroySurface(raw);
        return;
    }
    /* A window made smaller by the script stands in the middle of a black film. */
    if (raw->w != s_width || raw->h != s_height) {
        for (size_t i = 0; i < (size_t)s_width * s_height; i++) {
            memcpy(s_picture + i * 4, "\0\0\0\377", 4);
        }
    }
    const size_t corner = (size_t)((s_height - raw->h) / 2) * s_width + (size_t)((s_width - raw->w) / 2);
    SDL_ConvertPixels(raw->w, raw->h, raw->format, raw->pixels, raw->pitch, SDL_PIXELFORMAT_BGRA32,
                      s_picture + corner * 4, s_width * 4);
    SDL_DestroySurface(raw);
}

bool SDL_RenderPresent(SDL_Renderer *renderer) {
    start();
    if (s_video >= 0 && s_frame + 2 >= s_first) {
        keep_picture(renderer);
    }
    return REAL(SDL_RenderPresent)(renderer);
}

SDL_AudioStream *SDL_OpenAudioDeviceStream(SDL_AudioDeviceID device, const SDL_AudioSpec *spec,
                                           SDL_AudioStreamCallback callback, void *user) {
    if (!callback) {
        return REAL(SDL_OpenAudioDeviceStream)(device, spec, callback, user);
    }
    start();
    s_pull.stream = SDL_CreateAudioStream(spec, spec);
    s_pull.ask = callback;
    s_pull.user = user;
    s_pull.rate = spec->freq;
    s_pull.asked = (s_now - NS) * (Uint64)spec->freq / NS;
    s_pull.playing = false; /* as SDL's own stream starts */
    return s_pull.stream;
}
bool SDL_ResumeAudioStreamDevice(SDL_AudioStream *stream) {
    if (stream != s_pull.stream) {
        return REAL(SDL_ResumeAudioStreamDevice)(stream);
    }
    s_pull.playing = true;
    return true;
}
bool SDL_PauseAudioStreamDevice(SDL_AudioStream *stream) {
    if (stream != s_pull.stream) {
        return REAL(SDL_PauseAudioStreamDevice)(stream);
    }
    s_pull.playing = false;
    return true;
}
void SDL_DestroyAudioStream(SDL_AudioStream *stream) {
    if (stream == s_pull.stream) {
        s_pull.stream = NULL;
    }
    REAL(SDL_DestroyAudioStream)(stream);
}

int SDL_GetAudioStreamQueued(SDL_AudioStream *stream) {
    (void)stream;
    return 0;
}
bool SDL_PutAudioStreamData(SDL_AudioStream *stream, const void *data, int size) {
    start();
    if (!s_rate) {
        SDL_AudioSpec spec = {0};
        SDL_GetAudioStreamFormat(stream, &spec, NULL);
        s_rate = spec.freq;
        if (spec.format != SDL_AUDIO_S16 || spec.channels != 2) {
            fprintf(stderr, "film: only 16-bit stereo sound can be filmed\n");
            _exit(4);
        }
    }
    const Uint64 from = NS + (Uint64)s_first * NS / (Uint64)s_fps;
    if (s_audio < 0 || s_now < from) {
        return true;
    }
    /* A gap in what is queued (a load) is silence of the same length. */
    static const Sint16 silence[2] = {0, 0};
    const Uint64 due = (s_now - from) * (Uint64)s_rate / NS;
    if (due > s_sound_at + (Uint64)s_rate / 10) {
        while (s_sound_at < due) {
            write_all(s_audio, silence, sizeof silence);
            s_sound_at++;
        }
    }
    write_all(s_audio, data, (size_t)size);
    s_sound_at += (Uint64)size / 4;
    return true;
}
