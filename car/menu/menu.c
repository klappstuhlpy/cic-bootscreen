/* menu: the stick's menu for the CIC. stick.sh starts it from RAM next to HmiMain; nothing of it is installed.
 *
 *   menu            shows the menu. Ends with 0 = closed, 10 = the driver wants a restart (stick.sh does it), 2 = no screen,
 *                   11 = another menu is running
 *   menu restore    gives HmiMain the knob (from KNOB) and the screen back, in case the menu could not (stick.sh runs it after every end)
 *
 * What it shows and starts is in pages.h, the search for the knob in knob.h. Here: screen, HmiMain's memory, threads.
 *
 * From instmenu (src/instmenu.c) of the CarPlay stick, PolyForm Noncommercial 1.0.0, see NOTICE: the knob is read from HmiMain's memory through
 * /proc/<pid>/as, and HmiMain's own handling of it is muted while the menu is shown. The screen is a layer-manager displayable of its own, drawn
 * with libgf and a 5x7 font. A restart of the unit undoes all of it.
 *   Required Notice: Copyright (c) 2026 josemalm32 (https://github.com/josemalm32)
 *   Required Notice: Install menu by jmalm and scrypt_tokens
 * There is no countdown and no action without a press. Without a knob the menu only shows the state.
 */
#include <devctl.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <spawn.h>
#include <stdarg.h>
#include <sys/mman.h>
#include <sys/procfs.h>
#include "pages.h"

extern char **environ;

/* ---- libgf and the layer manager (no QNX gf headers in the 6.3 SH SDK: these follow
 * gf/gf.h, packed structs; only pointers and ints are passed) ---- */
typedef unsigned gf_sid_t;
typedef unsigned gf_color_t;
typedef struct _gf_dev *gf_dev_t;
typedef struct _gf_display *gf_display_t;
typedef struct _gf_surface *gf_surface_t;
typedef struct _gf_context *gf_context_t;
#pragma pack(1)
typedef struct { unsigned ndisplays, flags; const char *description; unsigned vendor_id, device_id;
                 int index; long reserved[3]; } gf_dev_info_t;
typedef struct { unsigned nlayers, main_layer_index; unsigned short xres, yres; unsigned format;
                 int refresh; long reserved[6]; } gf_display_info_t;
typedef struct { gf_sid_t sid; int w, h; unsigned format, stride; unsigned char *vaddr;
                 unsigned long long paddr; int ncolors; void *colors; unsigned flags;
                 long reserved[6]; } gf_surface_info_t;
#pragma pack()
#define GF_ERR_OK 0
#define GF_DEVICE_INDEX(n) ((const char *)(n))
extern int gf_dev_attach(gf_dev_t *, const char *, gf_dev_info_t *);
extern int gf_display_attach(gf_display_t *, gf_dev_t, unsigned, gf_display_info_t *);
extern int gf_surface_attach_by_sid(gf_surface_t *, gf_dev_t, gf_sid_t);
extern void gf_surface_free(gf_surface_t);
extern gf_surface_info_t *gf_surface_get_info(gf_surface_t, gf_surface_info_t *);
extern int gf_context_create(gf_context_t *);
extern int gf_context_set_surface(gf_context_t, gf_surface_t);
extern gf_color_t gf_context_set_fgcolor(gf_context_t, gf_color_t);
extern int gf_draw_begin(gf_context_t);
extern void gf_draw_end(gf_context_t);
extern int gf_draw_rect(gf_context_t, int, int, int, int);
extern int gf_draw_flush(gf_context_t);
extern int lmgrComponentConnect(void);
extern int lmgrComponentDisconnect(void);
extern int lmgrRegisterDisplayable(int cid, int w, int h, int flags);
extern int lmgrUnregisterDisplayable(int cid);
extern int lmgrGetVfb(int cid, int out[3]);
extern int lmgrUpdateVfb(int cid);
extern int lmgrShowDisplayables(int *cids, int n, int display);

#define LOG RAM ".log"
#define KNOB RAM ".knob"
#define MENU RAM ".menu"     /* pid of the menu that is running */
#define CID 300
#define HMI_CID 256
#define IDLE_S 120        /* no turn or press for this long: the menu closes, if ui_idle_end() */
#define HOLD_S 8
#define POLL_US 20000
#define PRIO 9            /* HmiMain's executor's own, round robin: never holds it off long */
#define KNOB_PRIO 11      /* the knob's thread: a few short reads every POLL_US */
#define FLASHER_PRIO 8    /* HmiMain has threads at 9 to 12, and comparing keeps the CPU busy for minutes */
#define CHUNK 65536
#define MAX_MAPS 2048

#define AUTHOR "by klappstuhlpy"

/* warm near-black, the chosen row orange, like the unit's own screen */
#define C_BG 0x14100d
#define C_FG 0xffffff
#define C_DIM 0xa89d94
#define C_BAR 0xf07800
#define C_BARBG 0x2c2927
#define C_ALARM 0xe0101c /* behind the big warnings */
#define C_ERR 0xff5a52   /* the same in small letters: lighter, to be readable */
#define C_OK 0x7ccf6a

static volatile sig_atomic_t g_stop;

/* In RAM; stick.sh copies it to the stick at the end. */
static void say(const char *fmt, ...) {
    static pthread_mutex_t mx = PTHREAD_MUTEX_INITIALIZER;
    static int lines;
    va_list ap;
    FILE *f;
    pthread_mutex_lock(&mx);
    if (++lines < 500 && (f = fopen(LOG, "a")) != 0) {
        va_start(ap, fmt);
        vfprintf(f, fmt, ap);
        va_end(ap);
        fputc('\n', f);
        fclose(f);
    }
    pthread_mutex_unlock(&mx);
}

static unsigned long now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (unsigned long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static int priority(int n) {
    struct sched_param p;
    memset(&p, 0, sizeof p);
    p.sched_priority = n;
    return pthread_setschedparam(pthread_self(), SCHED_RR, &p);
}

/* run.sh: a process of its own, in a group of its own, with nothing of ours open. It goes on when the menu ends. */
static int spawn_ksh(char **argv) {
    static const int fds[3] = {0, 1, 2};
    struct inheritance how;
    int pid;
    memset(&how, 0, sizeof how);
    how.flags = SPAWN_SETGROUP | SPAWN_NOZOMBIE;
    how.pgroup = SPAWN_NEWPGROUP;
    priority(FLASHER_PRIO); /* a child gets the priority of this thread */
    pid = spawn("/bin/ksh", 3, fds, &how, argv, environ);
    if (pid < 0) say("ERROR run.sh: errno %d", errno);
    else say("run.sh %s %s: pid %d", argv[3], argv[4] ? argv[4] : "", pid);
    priority(PRIO);
    return pid;
}

/* ---- HmiMain's memory ---- */

static int as_rd(void *c, im_u32 a, void *b, im_u32 n) {
    int fd = *(int *)c;
    if (lseek(fd, (off_t)a, SEEK_SET) == (off_t)-1) return -1;
    return read(fd, b, n);
}
static int as_wr(void *c, im_u32 a, const void *b, im_u32 n) {
    int fd = *(int *)c, r;
    if (lseek(fd, (off_t)a, SEEK_SET) == (off_t)-1) { say("write: lseek 0x%08x errno %d", a, errno); return -1; }
    r = write(fd, b, n);
    if (r != (int)n) say("write: 0x%08x -> %d errno %d", a, r, errno);
    return r;
}

/* Is the executable of process p called name? base: where it is loaded, or 0. */
static int exe_is(int p, const char *name, im_u32 *base) {
    char path[40];
    union { procfs_debuginfo i; char room[1100]; } u;
    int fd, is = 0;
    sprintf(path, "/proc/%d/as", p);
    if (p <= 1 || (fd = open(path, O_RDONLY)) < 0) return 0;
    memset(&u, 0, sizeof u);
    if (devctl(fd, DCMD_PROC_MAPDEBUG_BASE, &u, sizeof u, 0) == EOK) {
        const char *s;
        u.room[sizeof u - 1] = 0;
        s = strrchr(u.i.path, '/');
        is = !strcmp(s ? s + 1 : u.i.path, name);
        if (is && base) *base = (im_u32)u.i.vaddr;
    }
    close(fd);
    return is;
}

/* ---- only one menu ---- */

/* The menu that is running, 0 = none. A pid left by a killed one does not count, also not if another program has it now. */
static int menu_pid(void) {
    FILE *f = fopen(MENU, "r");
    int pid = 0;
    if (!f) return 0;
    if (fscanf(f, "%d", &pid) != 1) pid = 0;
    fclose(f);
    return exe_is(pid, "bootscreen-menu", 0) ? pid : 0;
}

/* 0 = this is the only menu. */
static int menu_lock(void) {
    int i, fd;
    char text[16];
    for (i = 0; i < 3; i++) {
        if ((fd = open(MENU, O_WRONLY | O_CREAT | O_EXCL, 0666)) >= 0) {
            sprintf(text, "%d\n", getpid());
            write(fd, text, strlen(text));
            close(fd);
            usleep(300000); /* two that both removed the file of a killed menu: the last one stays */
            return menu_pid() == getpid() ? 0 : -1;
        }
        usleep(300000); /* the other one may be about to write its pid */
        if (menu_pid()) return -1;
        unlink(MENU);
    }
    return -1;
}

/* The one process whose executable is HmiMain; 0 none, -1 more than one. */
static int hmi_pid(im_u32 *base) {
    DIR *d = opendir("/proc");
    struct dirent *e;
    int pid = 0, seen = 0;
    if (!d) { say("opendir /proc: errno %d", errno); return 0; }
    while ((e = readdir(d)) != 0) {
        int p = atoi(e->d_name);
        if (exe_is(p, "HmiMain", base)) {
            ++seen;
            pid = p;
        }
    }
    closedir(d);
    return seen > 1 ? -1 : pid;
}

static procfs_mapinfo g_maps[MAX_MAPS];
static unsigned char g_buf[CHUNK];

/* Every writable, cached mapping of HmiMain, lowest address first. */
static int find_controllers(const im_io *io, int fd, const im_layout *l, im_ctrl *found, int *n) {
    int nm = 0, i, j, more = 0, failed = 0;
    im_u32 bytes = 0, unread = 0;
    *n = 0;
    if (devctl(fd, DCMD_PROC_MAPINFO, g_maps, sizeof g_maps, &nm) != EOK) {
        say("MAPINFO failed: errno %d", errno);
        return IM_ERR_READ;
    }
    if (nm > MAX_MAPS) { say("ERROR %d mappings, room for %d: searched the first %d only", nm, MAX_MAPS, MAX_MAPS); nm = MAX_MAPS; }
    for (i = 1; i < nm; i++) /* insertion sort: a few hundred mappings */
        for (j = i; j > 0 && g_maps[j - 1].vaddr > g_maps[j].vaddr; j--) {
            procfs_mapinfo t = g_maps[j]; g_maps[j] = g_maps[j - 1]; g_maps[j - 1] = t;
        }
    for (i = 0; i < nm; i++) {
        im_u32 a = (im_u32)g_maps[i].vaddr, s = (im_u32)g_maps[i].size, f = g_maps[i].flags;
        if (!(f & PROT_WRITE) || (f & (PROT_NOCACHE | MAP_PHYS)) || g_maps[i].vaddr >= 0x7fff0000ULL || !s) continue;
        if (s > 0x7fff0000u - a) s = 0x7fff0000u - a;
        im_u32 was = unread;
        if (im_scan_range(io, l, a, s, g_buf, CHUNK, found, n, &more, &bytes, &unread) != IM_OK) {
            say("mapping 0x%08x size 0x%x flags 0x%x: 0x%x bytes not readable (errno %d), the rest searched", a, s, f,
                unread - was, errno);
            failed++;
        }
    }
    say("searched %u bytes in %d mappings; %u bytes in %d of them not readable", bytes, nm, unread, failed);
    if (more) say("ERROR %d more controllers than room for %d", more, IM_MAX_CTRL);
    return *n ? IM_OK : IM_ERR_NOT_FOUND;
}

/* ---- the screen (aapsplash's) ---- */

static const char kChars[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,:-%/()_>!+?=';abcdefghijklmnopqrstuvwxyz";
/* 5x7, bit 4 = the left column; an eighth row below the line for g, j, p, q, y. */
static const unsigned char kGlyph[][8] = {
    {14,17,17,31,17,17,17},{30,17,17,30,17,17,30},{14,17,16,16,16,17,14},{30,17,17,17,17,17,30},
    {31,16,16,30,16,16,31},{31,16,16,30,16,16,16},{14,17,16,23,17,17,15},{17,17,17,31,17,17,17},
    {14,4,4,4,4,4,14},{7,2,2,2,2,18,12},{17,18,20,24,20,18,17},{16,16,16,16,16,16,31},
    {17,27,21,21,17,17,17},{17,17,25,21,19,17,17},{14,17,17,17,17,17,14},{30,17,17,30,16,16,16},
    {14,17,17,17,21,18,13},{30,17,17,30,20,18,17},{15,16,16,14,1,1,30},{31,4,4,4,4,4,4},
    {17,17,17,17,17,17,14},{17,17,17,17,17,10,4},{17,17,17,21,21,21,10},{17,17,10,4,10,17,17},
    {17,17,10,4,4,4,4},{31,1,2,4,8,16,31},
    {14,17,19,21,25,17,14},{4,12,4,4,4,4,14},{14,17,1,2,4,8,31},{31,2,4,2,1,17,14},
    {2,6,10,18,31,2,2},{31,16,30,1,1,17,14},{6,8,16,30,17,17,14},{31,1,2,4,8,8,8},
    {14,17,17,14,17,17,14},{14,17,17,15,1,2,12},
    {0,0,0,0,0,12,12},{0,0,0,0,12,4,8},{0,12,12,0,12,12,0},{0,0,0,31,0,0,0},
    {24,25,2,4,8,19,3},{1,1,2,4,8,16,16},{2,4,8,8,8,4,2},{8,4,2,2,2,4,8},
    {0,0,0,0,0,0,31},{8,4,2,1,2,4,8},{4,4,4,4,4,0,4},{0,4,4,31,4,4,0},{14,17,1,2,4,0,4},{0,0,31,0,31,0,0},
    {4,4,8,0,0,0,0},{0,12,12,0,12,4,8},
    /* a-z */
    {0,0,14,1,15,17,15},{16,16,22,25,17,17,30},{0,0,14,16,16,17,14},{1,1,13,19,17,17,15},
    {0,0,14,17,31,16,14},{6,9,8,28,8,8,8},{0,0,15,17,17,15,1,14},{16,16,22,25,17,17,17},
    {4,0,12,4,4,4,14},{2,0,6,2,2,2,18,12},{16,16,18,20,24,20,18},{12,4,4,4,4,4,14},
    {0,0,26,21,21,17,17},{0,0,22,25,17,17,17},{0,0,14,17,17,17,14},{0,0,30,17,17,30,16,16},
    {0,0,15,17,17,15,1,1},{0,0,22,25,16,16,16},{0,0,14,16,14,1,30},{8,8,28,8,8,9,6},
    {0,0,17,17,17,19,13},{0,0,17,17,17,10,4},{0,0,17,17,21,21,10},{0,0,17,10,4,10,17},
    {0,0,17,17,17,15,1,14},{0,0,31,2,4,8,31}};

#define MAXB 4
static gf_dev_t g_dev;
static gf_context_t g_ctx;
static gf_surface_t g_sf[MAXB];
static gf_context_t g_cx[MAXB];
static int g_sid[MAXB], g_n, g_w, g_h, g_shown, g_registered;

/* Surfaces not used (too small) come back at every update: each is logged once. */
static int sid_said(int sid) {
    static int said[16], n;
    int i;
    for (i = 0; i < n; i++) if (said[i] == sid) return 1;
    if (n < 16) said[n++] = sid;
    return 0;
}

/* The back buffer of our displayable: lmgrGetVfb gives {back buffer sid, alpha sid, layer manager uid}; only the
 * first is a surface of ours. The uid is not a sid: taken as one, it can name another program's surface (HmiMain's
 * 8-bit glyph cache, 1024x624), and painting the menu into that turns every HMI text into blocks. The displayable is
 * double buffered: the other buffer is the back one after an update, and each is painted before each update, or a
 * flip shows an unpainted buffer. A surface that is not the screen's size is never drawn into. */
static void collect(const int vfb[3]) {
    int sid = vfb[0], i, rc, first;
    gf_surface_t sf = 0;
    gf_surface_info_t si;
    gf_context_t cx;
    if (sid < 0 || g_n >= MAXB) return;
    for (i = 0; i < g_n; i++)
        if (g_sid[i] == sid) return;
    if ((rc = gf_surface_attach_by_sid(&sf, g_dev, (gf_sid_t)sid)) != GF_ERR_OK) { say("attach sid %d -> %d", sid, rc); return; }
    memset(&si, 0, sizeof si);
    gf_surface_get_info(sf, &si);
    first = !sid_said(sid);
    if (first) say("sid %d: %dx%d fmt %x stride %u", sid, si.w, si.h, si.format, si.stride);
    if (si.w != g_w || si.h != g_h) {
        if (first) say("ERROR sid %d is not the screen's %dx%d: not drawn into", sid, g_w, g_h);
        gf_surface_free(sf);
        return;
    }
    if (gf_context_create(&cx) != GF_ERR_OK) { gf_surface_free(sf); return; }
    if (gf_context_set_surface(cx, sf) != GF_ERR_OK) { gf_surface_free(sf); return; }
    g_sf[g_n] = sf; g_cx[g_n] = cx; g_sid[g_n] = sid; g_n++;
}

/* The layer manager keeps the layer of a menu that was killed, still shown, and refuses to register it again. Connected already. */
static void layer_clean(void) {
    int hmi[1] = {HMI_CID};
    if (lmgrUnregisterDisplayable(CID) == 0) say("layer of a killed menu removed; screen back to the HMI: %d", lmgrShowDisplayables(hmi, 1, 0));
}

static int screen_open(void) {
    gf_display_t disp;
    gf_dev_info_t di;
    gf_display_info_t dpi;
    int rc, vfb[3] = {-1, -1, -1};
    memset(&di, 0, sizeof di);
    memset(&dpi, 0, sizeof dpi);
    if ((rc = gf_dev_attach(&g_dev, GF_DEVICE_INDEX(0), &di)) != GF_ERR_OK) { say("gf_dev_attach %d", rc); return -1; }
    if ((rc = gf_display_attach(&disp, g_dev, 0, &dpi)) != GF_ERR_OK) { say("gf_display_attach %d", rc); return -1; }
    g_w = dpi.xres;
    g_h = dpi.yres;
    say("display %dx%d", g_w, g_h);
    screen_w = g_w;
    screen_h = g_h;
    if ((rc = lmgrComponentConnect()) != 0) { say("lmgrComponentConnect %d", rc); return -1; }
    layer_clean();
    if ((rc = lmgrRegisterDisplayable(CID, g_w, g_h, 0)) != 0) { say("lmgrRegisterDisplayable %d", rc); lmgrComponentDisconnect(); return -1; }
    g_registered = 1;
    if ((rc = lmgrGetVfb(CID, vfb)) != 0) { say("lmgrGetVfb %d", rc); return -1; }
    collect(vfb);
    if (!g_n) { say("no usable surface"); return -1; }
    return 0;
}

static void screen_close(void) {
    int i, rc;
    if (g_shown) {
        int hmi[1] = {HMI_CID};
        rc = lmgrShowDisplayables(hmi, 1, 0);
        say("screen back to the HMI: %d", rc);
    }
    for (i = 0; i < g_n; i++) gf_surface_free(g_sf[i]);
    if (g_registered) {
        lmgrUnregisterDisplayable(CID);
        lmgrComponentDisconnect();
    }
}

static void rect(int x, int y, int w, int h, gf_color_t c) {
    if (w <= 0 || h <= 0) return;
    gf_context_set_fgcolor(g_ctx, c);
    gf_draw_rect(g_ctx, x, y, x + w - 1, y + h - 1);
}

static int text_w(const char *s, int sc) { return (int)strlen(s) * 6 * sc - sc; }

static void text(int x, int y, const char *s, int sc, gf_color_t c) {
    gf_context_set_fgcolor(g_ctx, c);
    for (; *s; ++s, x += 6 * sc) {
        int ch = (unsigned char)*s, r, col;
        const char *p = ch == ' ' ? 0 : strchr(kChars, ch);
        const unsigned char *g;
        if (!p) continue;
        g = kGlyph[p - kChars];
        for (r = 0; r < 8; ++r)
            for (col = 0; col < 5; ++col)
                if (g[r] & (16 >> col))
                    gf_draw_rect(g_ctx, x + col * sc, y + r * sc, x + col * sc + sc - 1, y + r * sc + sc - 1);
    }
}

/* Centred, at the largest of sc..1 that fits the width (never cut). */
static void ctext(int y, const char *s, int sc, gf_color_t c) {
    while (sc > 1 && text_w(s, sc) > g_w - 40) sc--;
    text((g_w - text_w(s, sc)) / 2, y, s, sc, c);
}

/* Title, lines and rows on one flat colour, with instmenu's layout. Rows get lower for many lines or rows, and the list scrolls when that is
 * not enough. Lines are never left out. */
static void paint(void) {
    static const gf_color_t tones[] = {C_FG, C_ERR, C_OK, C_FG}; /* TONE_... */
    int i, y = 118, bw = g_w / 2, bx, first = 0, fit, bottom = g_h - 42, pitch = 60, rh;
    rect(0, 0, g_w, g_h, C_BG);
    ctext(36, ui.title, 5, C_FG);
    ctext(82, ABOUT, 2, C_DIM);
    text(24, g_h - 30, AUTHOR, 2, C_DIM);
    for (i = 0; i < ui.nrows; i++) /* wider rows for a long label */
        if (text_w(ui.rows[i].text, 3) + 48 > bw) bw = text_w(ui.rows[i].text, 3) + 48;
    if (bw > g_w - 60) bw = g_w - 60;
    bx = (g_w - bw) / 2;
    rect(bx, 104, bw, 2, C_BARBG);
    for (i = 0; i < ui.nlines; i++) {
        const Line *l = &ui.lines[i];
        int big = l->tone == TONE_BIG_BAD;
        if (big) rect((g_w - text_w(l->text, 3)) / 2 - 16, y - 3, text_w(l->text, 3) + 32, 29, C_ALARM);
        ctext(big ? y + 1 : y, l->text, big ? 3 : 2, tones[l->tone]);
        y += big ? 36 : 24;
    }
    if (ui.nlines) y += 8;
    if (ui.run.running && ui.run.cmd != CMD_CHECK) { /* one part for each step, the running one in white. Steps differ much in time */
        int n = ui.run.cmd == CMD_ARM ? 2 : 4;
        for (i = 0; i < n; i++)
            rect(bx + bw * i / n, y, bw / n - 6, 20, i < ui.run.step ? C_BAR : i == ui.run.step ? C_FG : C_BARBG);
    }
    while (pitch > 38 && y + ui.nrows * pitch > bottom + pitch / 5) pitch--;
    rh = pitch - pitch / 5;
    fit = (bottom + pitch / 5 - y) / pitch;
    if (fit < 1) fit = 1;
    if (ui.nrows > fit) {
        int h = fit * pitch - pitch / 5;
        first = ui.m.sel - fit / 2;
        if (first > ui.nrows - fit) first = ui.nrows - fit;
        if (first < 0) first = 0;
        rect(bx + bw + 10, y, 6, h, C_BARBG); /* where in the list */
        rect(bx + bw + 10, y + h * first / ui.nrows, 6, h * fit / ui.nrows, C_DIM);
    }
    for (i = first; i < ui.nrows && i < first + fit; i++) {
        const char *t = ui.rows[i].text;
        int top = y + (i - first) * pitch, sc = 3;
        while (sc > 1 && text_w(t, sc) > bw - 16) sc--;
        rect(bx, top, bw, rh, i == ui.m.sel ? C_BAR : C_BARBG);
        text((g_w - text_w(t, sc)) / 2, top + (rh - 7 * sc) / 2, t, sc, ui.rows[i].todo == DO_NOFIT ? C_DIM : C_FG);
    }
}

static void show(void) {
    int i, rc, nb, vfb[3] = {-1, -1, -1};
    for (i = 0; i < g_n; i++) {
        g_ctx = g_cx[i];
        if (gf_draw_begin(g_ctx) != GF_ERR_OK) continue;
        paint();
        gf_draw_flush(g_ctx);
        gf_draw_end(g_ctx);
    }
    rc = lmgrUpdateVfb(CID);
    nb = g_n;
    if (lmgrGetVfb(CID, vfb) == 0) collect(vfb); /* a flip may hand out a buffer not seen yet */
    if (g_n != nb) {
        for (i = nb; i < g_n; i++) {
            g_ctx = g_cx[i];
            if (gf_draw_begin(g_ctx) != GF_ERR_OK) continue;
            paint();
            gf_draw_flush(g_ctx);
            gf_draw_end(g_ctx);
        }
        rc = lmgrUpdateVfb(CID);
    }
    if (!g_shown) {
        int cids[1] = {CID};
        int rs = lmgrShowDisplayables(cids, 1, 0);
        say("UpdateVfb %d, ShowDisplayables %d", rc, rs);
        g_shown = 1;
    }
}

static void message(const char *text) {
    ui.title = NAME;
    ui.nlines = ui.nrows = 0;
    line(TONE_TEXT, text);
    show();
}

/* ---- the knob ---- */

typedef struct {
    im_io io;
    im_layout l;
    im_ctrl c[IM_MAX_CTRL];
    int n, fd;
} knob_t;

static int state_write(int pid, const im_ctrl *c, int n) {
    FILE *f = fopen(KNOB, "w");
    int i, ok;
    if (!f) return -1;
    fprintf(f, "%d\n", pid);
    for (i = 0; i < n; i++) if (c[i].muted) fprintf(f, "%u %u\n", c[i].gate, c[i].saved);
    ok = fclose(f) == 0;
    return ok ? 0 : -1;
}

/* ---- giving the knob back ---- */

static int unmute_all(const im_io *io, im_ctrl *c, int n) {
    int i, bad = 0;
    for (i = 0; i < n; i++) {
        int rc;
        if (!c[i].muted) continue;
        rc = im_unmute(io, &c[i]);
        say("knob given back to HmiMain at 0x%08x (gate %u): %s", c[i].obj, c[i].saved, rc ? "FAILED" : "ok");
        if (rc) bad++;
    }
    if (!bad) unlink(KNOB);
    return bad ? -1 : 0;
}

/* instmenu restore: from the state file, for the HmiMain that is running now. */
static int restore(void) {
    FILE *f = fopen(KNOB, "r");
    int pid, now, fd, bad = 0;
    unsigned gate, saved;
    im_u32 base = 0;
    char path[40];
    im_io io;
    if (!f) { say("restore: no state file, nothing to give back"); return 0; }
    if (fscanf(f, "%d", &pid) != 1) { fclose(f); say("ERROR restore: state file unreadable"); return 1; }
    now = hmi_pid(&base);
    if (now != pid) { fclose(f); say("restore: HmiMain is pid %d, the state is for %d: nothing to give back", now, pid); unlink(KNOB); return 0; }
    sprintf(path, "/proc/%d/as", pid);
    if ((fd = open(path, O_RDWR)) < 0) { fclose(f); say("ERROR restore: open %s errno %d", path, errno); return 1; }
    io.ctx = &fd; io.rd = as_rd; io.wr = as_wr;
    while (fscanf(f, "%u %u", &gate, &saved) == 2) {
        im_ctrl c;
        memset(&c, 0, sizeof c);
        c.gate = gate; c.saved = saved; c.muted = 1;
        if (im_unmute(&io, &c) != IM_OK) bad++;
        say("restore 0x%08x -> %u: %s", gate, saved, c.muted ? "FAILED" : "ok");
    }
    fclose(f);
    close(fd);
    if (!bad) unlink(KNOB);
    return bad ? 1 : 0;
}

static void on_signal(int s) { (void)s; g_stop = 1; }

/* A flag two threads use. */
static int flag_get(pthread_mutex_t *mx, const int *f) {
    int v;
    pthread_mutex_lock(mx);
    v = *f;
    pthread_mutex_unlock(mx);
    return v;
}
static void flag_set(pthread_mutex_t *mx, int *f, int v) {
    pthread_mutex_lock(mx);
    *f = v;
    pthread_mutex_unlock(mx);
}

/* The knob's own thread: reads every controller each POLL_US and queues what changed. It has a
 * descriptor of its own (as_rd seeks, then reads) and copies of the controllers; the gates stay
 * main's. */
typedef struct {
    im_io io;
    im_layout l;
    im_ctrl c[IM_MAX_CTRL];
    int n;
    pthread_mutex_t mx; /* for what follows */
    im_events q;
    int stop, failed; /* failed: 1 + the controller that could not be read */
    int err;
    pthread_t th;
} sampler;

static void *sampler_main(void *arg) {
    sampler *s = (sampler *)arg;
    struct sched_param sp;
    int i, rc;
    memset(&sp, 0, sizeof sp);
    sp.sched_priority = KNOB_PRIO;
    if ((rc = pthread_setschedparam(pthread_self(), SCHED_RR, &sp)) != 0) say("knob thread: priority %d: error %d (left as it was)", KNOB_PRIO, rc);
    while (!flag_get(&s->mx, &s->stop)) {
        for (i = 0; i < s->n; i++) {
            unsigned long ms = now_ms();
            if (im_read_knob(&s->io, &s->l, &s->c[i]) != IM_OK) {
                int err = errno;
                pthread_mutex_lock(&s->mx);
                s->err = err;
                s->failed = 1 + i;
                pthread_mutex_unlock(&s->mx);
                return 0;
            }
            pthread_mutex_lock(&s->mx);
            im_events_read(&s->q, i, &s->c[i], ms);
            pthread_mutex_unlock(&s->mx);
        }
        usleep(POLL_US);
    }
    return 0;
}

static int sampler_start(sampler *s, const im_io *io, const im_layout *l, const im_ctrl *c, int n) {
    memset(s, 0, sizeof *s);
    s->io = *io;
    s->l = *l;
    memcpy(s->c, c, n * sizeof *c);
    s->n = n;
    im_events_init(&s->q, c, n);
    pthread_mutex_init(&s->mx, 0);
    return pthread_create(&s->th, 0, sampler_main, s);
}

static void sampler_end(sampler *s) {
    flag_set(&s->mx, &s->stop, 1);
    pthread_join(s->th, 0);
    pthread_mutex_destroy(&s->mx);
}

static int sampler_next(sampler *s, im_event *e) {
    int r;
    pthread_mutex_lock(&s->mx);
    r = im_events_next(&s->q, e);
    pthread_mutex_unlock(&s->mx);
    return r;
}

/* A menu is on the screen: what was turned or pressed before it was is not meant for it. */
static void sampler_restart(sampler *s) {
    int dropped;
    pthread_mutex_lock(&s->mx);
    dropped = im_events_restart(&s->q);
    pthread_mutex_unlock(&s->mx);
    if (dropped) say("%d knob changes before the menu was shown: not used", dropped);
}

/* Once a second: if HmiMain set a new power mode, mute again. */
static void knob_keep(knob_t *k, unsigned long *check0) {
    int i;
    if (now_ms() - *check0 < 1000) return;
    *check0 = now_ms();
    for (i = 0; i < k->n; i++) {
        int krc;
        if (im_keep_muted(&k->io, &k->c[i], &krc))
            say("controller %d: HmiMain set power mode %u; muted again: %d", i, k->c[i].saved, krc);
    }
}

/* Finds and mutes the knob. 0 = it can be used. */
static int knob_open(knob_t *k, sampler *smp, im_io *sio, int *sfd) {
    const char *which = "";
    char path[40];
    im_u32 base = 0;
    int pid, rc, i, nccs = 0;
    memset(k, 0, sizeof *k);
    pid = hmi_pid(&base);
    if (pid <= 0) { say("ERROR HmiMain processes: %s", pid < 0 ? "more than one" : "none"); return -1; }
    sprintf(path, "/proc/%d/as", pid);
    if ((k->fd = open(path, O_RDWR)) < 0) { say("ERROR open %s: errno %d", path, errno); return -1; }
    k->io.ctx = &k->fd; k->io.rd = as_rd; k->io.wr = as_wr;
    if ((rc = im_layout_read(&k->io, base, &k->l, &which)) != IM_OK) {
        say("ERROR layout: code %d at %s", rc, which);
        close(k->fd);
        return -1;
    }
    if (find_controllers(&k->io, k->fd, &k->l, k->c, &k->n) != IM_OK) k->n = 0;
    for (i = 0; i < k->n; i++) {
        if (im_read_knob(&k->io, &k->l, &k->c[i]) != IM_OK) say("controller %d: knob read: errno %d", i, errno);
        say("controller %d (kind %d) at 0x%08x, gate %u, knob %d, push %d", i, k->c[i].kind, k->c[i].obj, k->c[i].gate0, k->c[i].pos,
            k->c[i].push);
        if (k->c[i].kind == IM_KIND_CCS) nccs++;
    }
    if (!nccs) { /* the other kind alone: not the car's knob on any CIC seen */
        say("ERROR no iDrive controller found");
        close(k->fd);
        return -1;
    }
    for (i = 0; i < k->n; i++)
        if ((rc = im_mute(&k->io, &k->c[i])) != IM_OK) { say("ERROR controller %d: mute code %d", i, rc); goto fail; }
    if (state_write(pid, k->c, k->n) != 0) say("ERROR %s: errno %d (menu restore cannot help)", KNOB, errno);
    sio->ctx = sfd; sio->rd = as_rd; sio->wr = as_wr;
    if ((*sfd = open(path, O_RDONLY)) < 0) { say("ERROR knob thread: open: errno %d", errno); goto fail; }
    if ((rc = sampler_start(smp, sio, &k->l, k->c, k->n)) != 0) { say("ERROR knob thread: %d", rc); close(*sfd); goto fail; }
    return 0;
fail:
    unmute_all(&k->io, k->c, k->n);
    close(k->fd);
    return -1;
}

static void knob_close(knob_t *k, sampler *smp, int sfd) {
    sampler_end(smp);
    close(sfd);
    unmute_all(&k->io, k->c, k->n);
    close(k->fd);
}

static int run(void) {
    static sampler smp;
    static knob_t k;
    im_io sio;
    im_event e;
    unsigned long idle0, check0, poll0, draw0;
    int sfd = -1, knob, draw = 1, sel, code, end;

    message("Please wait");
    knob = knob_open(&k, &smp, &sio, &sfd) == 0;
    ui_start(knob);
    idle0 = check0 = poll0 = draw0 = now_ms();
    for (;;) {
        if (g_stop) { say("stopped by a signal"); break; }
        if (knob && flag_get(&smp.mx, &smp.failed)) {
            say("ERROR controller %d: knob read: errno %d", smp.failed - 1, smp.err);
            knob_close(&k, &smp, sfd);
            ui.knob = knob = 0;
            ui_build(1);
            draw = 1;
        }
        if (now_ms() - poll0 >= 500) {
            int r = ui_poll();
            poll0 = now_ms();
            if (r == 1) { draw = 1; idle0 = now_ms(); }
            if (r == 2 && now_ms() - draw0 >= 5000) draw = 1;
        }
        if (draw || ui.fresh) {
            show();
            if (ui.fresh && knob) sampler_restart(&smp); /* what was turned or pressed before the page was there is not meant for it */
            draw0 = now_ms();
            ui_drawn(draw0);
            draw = 0;
        }
        while (knob && !ui.fresh && !ui.quit && sampler_next(&smp, &e)) {
            sel = ui.m.sel;
            code = ui.nrows ? ui.rows[sel].todo : -1;
            switch (ui_knob(&e)) {
            case IM_MENU_CHOSEN: say("pressed: row %d, action %d", sel, code); /* fall through */
            case IM_MENU_MOVED: draw = 1; idle0 = now_ms();
            }
        }
        if (ui.quit) { say("closed"); break; }
        end = now_ms() - idle0 > (knob ? IDLE_S : HOLD_S) * 1000UL || (!ui.folder[0] && now_ms() - idle0 > 3000);
        if (end && ui_idle_end()) { say(ui.folder[0] ? "no input: closed" : "no stick: closed"); break; }
        if (knob) knob_keep(&k, &check0);
        usleep(POLL_US);
    }
    if (ui.quit == QUIT_RESTART) {
        message("Restarting");
        sleep(1);
    }
    code = ui.quit == QUIT_RESTART ? 10 : ui.quit || ui_idle_end() ? 0 : 3;
    if (knob) knob_close(&k, &smp, sfd);
    return code;
}

int main(int argc, char **argv) {
    int rc;
    if (argc == 2 && !strcmp(argv[1], "restore")) {
        if (menu_pid()) return 0; /* it still needs both */
        if (lmgrComponentConnect() == 0) {
            layer_clean();
            lmgrComponentDisconnect();
        }
        return restore();
    }
    if (menu_lock() != 0) return 11;
    say("=== menu");
    signal(SIGTERM, on_signal);
    signal(SIGINT, on_signal);
    signal(SIGHUP, on_signal);
    priority(PRIO);
    rc = screen_open() == 0 ? run() : 2;
    screen_close();
    say("exit %d", rc);
    unlink(MENU);
    return rc;
}
