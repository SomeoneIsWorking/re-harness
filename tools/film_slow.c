/* Films a program that has its own SDL inside it and its own threads: no function of SDL can be replaced there,
 * so this stands at the C library instead. Preloaded, it gives the program a clock that runs FILM_RATE times slower
 * than the wall's, and every wait, sleep and timeout of the program itself is stretched to match. A program that
 * keeps up at real speed then has several times as long for each frame, which a busy host takes without a missed one.
 *
 * The program writes each frame as a binary PPM to the file named by FILM_FRAME, and SDL's disk audio driver writes
 * its sound to the one named by FILM_SOUND; neither is ever made. Frames go to 60 a second by the slow clock, and
 * the sound is let through exactly as fast as that clock plays it.
 *
 * FILM_STATE is a file of two numbers a driver writes while the program runs: the clock's rate (1000 is real speed,
 * 4000 is four times slower), and the take, 0 for none. A take's frames go to FILM_OUT/<take>.rgb, a pipe the driver
 * made before naming it, and its sound to FILM_OUT/<take>.pcm. film_slow.py drives it.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <link.h>
#include <linux/input.h>
#include <math.h>
#include <pthread.h>
#include <semaphore.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define REAL(name) ({ static typeof(&name) real; if (!real) { real = (typeof(&name))dlsym(RTLD_NEXT, #name); } real; })
#define FPS 60
#define SECOND 1000000000LL

typedef int64_t ns_t;

static struct { _Atomic int32_t rate, take; } *s_state;
static uintptr_t s_low, s_high;                 /* the program's own code */
static pthread_mutex_t s_lock = PTHREAD_MUTEX_INITIALIZER;
static ns_t s_wall, s_film, s_epoch;            /* the clocks where the rate last changed; REALTIME less MONOTONIC */
static int s_rate = 1000;

static ns_t from_spec(const struct timespec *at) { return at->tv_sec * SECOND + at->tv_nsec; }
static struct timespec to_spec(ns_t at) { return (struct timespec){at / SECOND, at % SECOND}; }

static ns_t wall_now(clockid_t clock) {
    struct timespec now;
    REAL(clock_gettime)(clock, &now);
    return from_spec(&now);
}

/* The film's time, and the rate it runs at. */
static ns_t film_now(int *rate) {
    pthread_mutex_lock(&s_lock);
    const ns_t wall = wall_now(CLOCK_MONOTONIC);
    const ns_t film = s_film + (wall - s_wall) * 1000 / s_rate;
    const int wanted = s_state ? atomic_load(&s_state->rate) : 1000;
    if (wanted > 0 && wanted != s_rate) {
        s_wall = wall, s_film = film, s_rate = wanted;
    }
    if (rate) {
        *rate = s_rate;
    }
    pthread_mutex_unlock(&s_lock);
    return film;
}

static void sleep_to(ns_t film) {
    for (;;) {
        int rate;
        const ns_t left = film - film_now(&rate);
        if (left <= 0) {
            return;
        }
        /* Never long at once: the rate can change on the way. */
        const struct timespec wait = to_spec(left * rate / 1000 < 20000000 ? left * rate / 1000 + 1 : 20000000);
        REAL(nanosleep)(&wait, NULL);
    }
}

static int first_object(struct dl_phdr_info *info, size_t size, void *out) {
    (void)size, (void)out;
    for (int i = 0; i < info->dlpi_phnum; i++) {
        const ElfW(Phdr) *part = &info->dlpi_phdr[i];
        if (part->p_type == PT_LOAD && (part->p_flags & PF_X)) {
            s_low = info->dlpi_addr + part->p_vaddr;
            s_high = s_low + part->p_memsz;
        }
    }
    return 1;
}

__attribute__((constructor)) static void begin(void) {
    dl_iterate_phdr(first_object, NULL);
    s_wall = s_film = wall_now(CLOCK_MONOTONIC);
    s_epoch = wall_now(CLOCK_REALTIME) - s_wall;
    const char *path = getenv("FILM_STATE");
    const int file = path ? open(path, O_RDWR) : -1;
    if (file < 0) {
        fprintf(stderr, "film_slow: FILM_STATE cannot be opened\n");
        _exit(3);
    }
    s_state = mmap(NULL, 8, PROT_READ | PROT_WRITE, MAP_SHARED, file, 0);
    close(file);
    unsetenv("LD_PRELOAD");
}

/* The graphics driver keeps the wall's clock. */
#define FROM_PROGRAM ((uintptr_t)__builtin_return_address(0) - s_low < s_high - s_low)

int clock_gettime(clockid_t clock, struct timespec *out) {
    if (!FROM_PROGRAM || clock == CLOCK_PROCESS_CPUTIME_ID || clock == CLOCK_THREAD_CPUTIME_ID) {
        return REAL(clock_gettime)(clock, out);
    }
    const bool dated = clock == CLOCK_REALTIME || clock == CLOCK_REALTIME_COARSE;
    *out = to_spec(film_now(NULL) + (dated ? s_epoch : 0));
    return 0;
}

int gettimeofday(struct timeval *restrict out, void *restrict zone) {
    if (!FROM_PROGRAM) {
        return REAL(gettimeofday)(out, zone);
    }
    const ns_t now = film_now(NULL) + s_epoch;
    *out = (struct timeval){now / SECOND, now % SECOND / 1000};
    return 0;
}

int nanosleep(const struct timespec *wanted, struct timespec *left) {
    if (!FROM_PROGRAM) {
        return REAL(nanosleep)(wanted, left);
    }
    sleep_to(film_now(NULL) + from_spec(wanted));
    return 0;
}

int usleep(useconds_t us) {
    if (!FROM_PROGRAM) {
        return REAL(usleep)(us);
    }
    sleep_to(film_now(NULL) + (ns_t)us * 1000);
    return 0;
}

/* A moment of the program's, on the wall's clock of the same kind. */
static struct timespec on_wall(clockid_t clock, const struct timespec *until) {
    int rate;
    const ns_t now = film_now(&rate) + (clock == CLOCK_REALTIME ? s_epoch : 0);
    const ns_t left = from_spec(until) - now;
    return to_spec(wall_now(clock) + (left > 0 ? left * rate / 1000 : 0));
}

/* Which clock a condition was made with is not kept anywhere to ask: the two are decades apart. */
static clockid_t clock_of(const struct timespec *until) {
    return from_spec(until) > s_epoch / 2 ? CLOCK_REALTIME : CLOCK_MONOTONIC;
}

int pthread_cond_timedwait(pthread_cond_t *restrict cond, pthread_mutex_t *restrict lock, const struct timespec *restrict until) {
    if (!FROM_PROGRAM) {
        return REAL(pthread_cond_timedwait)(cond, lock, until);
    }
    const struct timespec wall = on_wall(clock_of(until), until);
    return REAL(pthread_cond_timedwait)(cond, lock, &wall);
}

int pthread_cond_clockwait(pthread_cond_t *restrict cond, pthread_mutex_t *restrict lock, clockid_t clock,
                           const struct timespec *restrict until) {
    if (!FROM_PROGRAM) {
        return REAL(pthread_cond_clockwait)(cond, lock, clock, until);
    }
    const struct timespec wall = on_wall(clock, until);
    return REAL(pthread_cond_clockwait)(cond, lock, clock, &wall);
}

int sem_timedwait(sem_t *restrict sem, const struct timespec *restrict until) {
    if (!FROM_PROGRAM) {
        return REAL(sem_timedwait)(sem, until);
    }
    const struct timespec wall = on_wall(CLOCK_REALTIME, until);
    return REAL(sem_timedwait)(sem, &wall);
}

static struct {
    FILE *frame;            /* the frame being written */
    char *data;
    size_t size, room;
    int take, pipe, sound;  /* the take under way, its pipe and its sound */
    ns_t first;             /* its first frame's time */
    int64_t kept, again, dropped;
} s_film_out = {.pipe = -1, .sound = -1};
static pthread_mutex_t s_take_lock = PTHREAD_MUTEX_INITIALIZER;

static void put(int file, const char *data, size_t size) {
    while (size) {
        const ssize_t part = write(file, data, size);
        if (part < 0 && errno == EINTR) {
            continue;
        }
        if (part <= 0) {
            fprintf(stderr, "film_slow: a take cannot be written: %s\n", strerror(errno));
            return;
        }
        data += part, size -= (size_t)part;
    }
}

static void change_take(int take, ns_t now) {
    typeof(s_film_out) *out = &s_film_out;
    if (out->take) {
        fprintf(stderr, "film_slow: take %d: %ld frames, %ld shown twice, %ld dropped\n", out->take, (long)out->kept,
                (long)out->again, (long)out->dropped);
        close(out->pipe), close(out->sound);
    }
    out->take = take, out->pipe = out->sound = -1;
    if (take) {
        char path[4096];
        snprintf(path, sizeof path, "%s/%d.rgb", getenv("FILM_OUT"), take);
        out->pipe = REAL(open)(path, O_WRONLY);
        snprintf(path, sizeof path, "%s/%d.pcm", getenv("FILM_OUT"), take);
        out->sound = REAL(open)(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
        out->first = now, out->kept = out->again = out->dropped = 0;
    }
}

static ssize_t frame_write(void *cookie, const char *data, size_t size) {
    (void)cookie;
    typeof(s_film_out) *out = &s_film_out;
    if (out->size + size > out->room) {
        out->room = (out->size + size) * 2;
        out->data = realloc(out->data, out->room);
    }
    memcpy(out->data + out->size, data, size);
    out->size += size;
    return (ssize_t)size;
}

static int frame_close(void *cookie) {
    (void)cookie;
    typeof(s_film_out) *out = &s_film_out;
    pthread_mutex_lock(&s_take_lock);
    const ns_t now = film_now(NULL);
    const int take = atomic_load(&s_state->take);
    if (take != out->take) {
        change_take(take, now);
    }
    if (out->take && out->size > 16) {
        /* Three lines of header. */
        const char *pixels = out->data;
        for (int lines = 0; lines < 3; pixels++) {
            lines += *pixels == '\n';
        }
        /* A frame a little early or late is still the next one. */
        const double due = (double)(now - out->first) * FPS / SECOND - (double)out->kept;
        if (due < -0.75) {
            out->dropped++;
        } else {
            const int times = due > 0.75 ? (int)lround(due) + 1 : 1;
            for (int i = 0; i < times; i++) {
                put(out->pipe, pixels, out->size - (size_t)(pixels - out->data));
            }
            out->kept += times, out->again += times - 1;
        }
    }
    pthread_mutex_unlock(&s_take_lock);
    return 0;
}

/* Lets the program's sound out as fast as the film's clock plays it: 32-bit float stereo at FILM_SOUND_RATE. */
static ssize_t sound_write(void *cookie, const char *data, size_t size) {
    (void)cookie;
    static ns_t played;
    static int rate;
    if (!rate) {
        rate = getenv("FILM_SOUND_RATE") ? atoi(getenv("FILM_SOUND_RATE")) : 48000;
    }
    const ns_t now = film_now(NULL);
    if (!played || played < now - SECOND / 5) {
        played = now;
    }
    sleep_to(played);
    pthread_mutex_lock(&s_take_lock);
    if (s_film_out.take) {
        const ns_t at = (played - s_film_out.first) * rate / SECOND * 8;
        if (at >= 0 && pwrite(s_film_out.sound, data, size, at) != (ssize_t)size) {
            fprintf(stderr, "film_slow: the sound cannot be written\n");
        }
    }
    pthread_mutex_unlock(&s_take_lock);
    played += (ns_t)size / 8 * SECOND / rate;
    return (ssize_t)size;
}

static FILE *opened(const char *path, const char *mode) {
    const char *frame = getenv("FILM_FRAME"), *sound = getenv("FILM_SOUND");
    if (!strchr(mode, 'w')) {
        return NULL;
    }
    if (frame && !strcmp(path, frame)) {
        s_film_out.size = 0;
        FILE *file = fopencookie(NULL, "w", (cookie_io_functions_t){.write = frame_write, .close = frame_close});
        static char buffer[1 << 16];
        setvbuf(file, buffer, _IOFBF, sizeof buffer);
        return file;
    }
    if (sound && !strcmp(path, sound)) {
        FILE *file = fopencookie(NULL, "w", (cookie_io_functions_t){.write = sound_write});
        setvbuf(file, NULL, _IONBF, 0);
        return file;
    }
    return NULL;
}

FILE *fopen(const char *restrict path, const char *restrict mode) {
    FILE *ours = opened(path, mode);
    return ours ? ours : REAL(fopen)(path, mode);
}

FILE *fopen64(const char *restrict path, const char *restrict mode) {
    FILE *ours = opened(path, mode);
    return ours ? ours : REAL(fopen64)(path, mode);
}

/* ---- Controllers. FILM_PADS names pipes, separated by colons, each called <vendor>-<product>-<version>-<number> in
 * hex. A driver writes input events to them; to the program's SDL they are evdev gamepads (SDL_JOYSTICK_DEVICE), and
 * the controllers really plugged into this machine are not there. */
enum { PADS = 8, FILES = 4096 };
static _Atomic uint8_t s_pad_of[FILES]; /* the pad a file descriptor was opened on, from 1; checked by its inode */
static struct { ino_t inode; struct input_id id; } s_pads[PADS];
static _Atomic int s_pad_count;

static int pad_of(int file) {
    const int pad = file >= 0 && file < FILES ? atomic_load(&s_pad_of[file]) : 0;
    struct stat about;
    return pad && !REAL(fstat)(file, &about) && about.st_ino == s_pads[pad - 1].inode ? pad : 0;
}

static int open_file(const char *path, int flags, mode_t mode, typeof(open) *real) {
    const char *pads = getenv("FILM_PADS");
    if (pads && !strncmp(path, "/dev/input/", 11)) {
        errno = EACCES;
        return -1;
    }
    const int file = real(path, flags, mode);
    const char *found = pads && file >= 0 && file < FILES ? strstr(pads, path) : NULL;
    struct stat about;
    if (found && *path == '/' && !REAL(fstat)(file, &about) && S_ISFIFO(about.st_mode)) {
        int pad = 0;
        while (pad < atomic_load(&s_pad_count) && s_pads[pad].inode != about.st_ino) {
            pad++;
        }
        unsigned vendor, product, version;
        if (pad < PADS && sscanf(strrchr(path, '/') + 1, "%x-%x-%x-", &vendor, &product, &version) == 3) {
            s_pads[pad].inode = about.st_ino;
            s_pads[pad].id = (struct input_id){BUS_USB, (uint16_t)vendor, (uint16_t)product, (uint16_t)version};
            atomic_store(&s_pad_count, pad + 1 > atomic_load(&s_pad_count) ? pad + 1 : atomic_load(&s_pad_count));
            atomic_store(&s_pad_of[file], (uint8_t)(pad + 1));
        }
    }
    return file;
}

int open(const char *path, int flags, ...) {
    va_list args;
    va_start(args, flags);
    const mode_t mode = flags & (O_CREAT | O_TMPFILE) ? (mode_t)va_arg(args, int) : 0;
    va_end(args);
    return open_file(path, flags, mode, REAL(open));
}

int open64(const char *path, int flags, ...) {
    va_list args;
    va_start(args, flags);
    const mode_t mode = flags & (O_CREAT | O_TMPFILE) ? (mode_t)va_arg(args, int) : 0;
    va_end(args);
    return open_file(path, flags, mode, REAL(open64));
}

/* SDL tells devices apart by their device number, which a pipe has none of. */
static void number(int file, struct stat *out) {
    const int pad = pad_of(file);
    if (pad) {
        out->st_rdev = makedev(13, 64 + 200 + (unsigned)pad);
    }
}

int fstat(int file, struct stat *out) {
    const int result = REAL(fstat)(file, out);
    if (!result) {
        number(file, out);
    }
    return result;
}

int fstat64(int file, struct stat64 *out) {
    return fstat(file, (struct stat *)out);
}

static void set_bit(unsigned char *bits, size_t size, unsigned bit) {
    if (bit / 8 < size) {
        bits[bit / 8] |= (unsigned char)(1u << bit % 8);
    }
}

static int pad_ioctl(int pad, unsigned long request, void *data) {
    static const unsigned keys[] = {BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST, BTN_TL, BTN_TR, BTN_SELECT, BTN_START, BTN_MODE,
                                    BTN_THUMBL, BTN_THUMBR};
    static const unsigned axes[] = {ABS_X, ABS_Y, ABS_Z, ABS_RX, ABS_RY, ABS_RZ, ABS_HAT0X, ABS_HAT0Y};
    const unsigned code = _IOC_NR(request);
    const size_t size = _IOC_SIZE(request);
    if (_IOC_TYPE(request) != 'E' || _IOC_DIR(request) != _IOC_READ) {
        errno = ENOTTY;
        return -1;
    }
    if (request == EVIOCGID) {
        *(struct input_id *)data = s_pads[pad - 1].id;
        return 0;
    }
    memset(data, 0, size);
    if (code == _IOC_NR(EVIOCGNAME(0))) {
        snprintf(data, size, "Controller %d", pad);
        return (int)strlen(data) + 1;
    }
    if (code == _IOC_NR(EVIOCGUNIQ(0))) {
        errno = ENOENT;
        return -1;
    }
    if (code >= 0x40 && code < 0x80) {
        struct input_absinfo *axis = data;
        const unsigned which = code - 0x40;
        const bool trigger = which == ABS_Z || which == ABS_RZ, hat = which == ABS_HAT0X || which == ABS_HAT0Y;
        axis->minimum = trigger ? 0 : hat ? -1 : -32768;
        axis->maximum = trigger ? 255 : hat ? 1 : 32767;
        return 0;
    }
    if (code == 0x20) {
        set_bit(data, size, EV_SYN), set_bit(data, size, EV_KEY), set_bit(data, size, EV_ABS);
    } else if (code == 0x20 + EV_KEY) {
        for (size_t i = 0; i < sizeof keys / sizeof *keys; i++) {
            set_bit(data, size, keys[i]);
        }
        if (s_pads[pad - 1].id.vendor != 0x45e) { /* others report their triggers as buttons too */
            set_bit(data, size, BTN_TL2), set_bit(data, size, BTN_TR2);
        }
    } else if (code == 0x20 + EV_ABS) {
        for (size_t i = 0; i < sizeof axes / sizeof *axes; i++) {
            set_bit(data, size, axes[i]);
        }
    }
    return (int)size;
}

int ioctl(int file, unsigned long request, ...) {
    va_list args;
    va_start(args, request);
    void *data = va_arg(args, void *);
    va_end(args);
    const int pad = pad_of(file);
    return pad ? pad_ioctl(pad, request, data) : REAL(ioctl)(file, request, data);
}
