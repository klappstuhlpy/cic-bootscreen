/* Boot screen: CFW app (type=native) that starts car/flash.sh and shows what it says. It has no flash logic of its own.
 *
 * run.sh runs the flasher as a process of its own and writes STATE (RAM). The app only reads that file, so leaving the page, closing the
 * app or losing HmiMain does not stop the flasher, and an app that is started again shows the run that is still going on.
 * HMI callbacks do no file access: a thread does it. C for GCC 3.3.5 (QNX 6.3).
 */
#include "cicfw/module.h"

#include <ctype.h>
#include <dirent.h>
#include <pthread.h>
#include <signal.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef STATE /* the PC test sets these at compile time; on the unit nothing can change them */
#define STATE "/dev/shmem/bootscreen.state"
#define USB0 "/fs/usb0/packs"
#define USB1 "/fs/usb1/packs"
#define POLL_US 500000
#endif

#define NAME_MAX_ 48  /* pack name with terminator */
#define PACKS_MAX 28  /* + "Back" and "not shown": 30 of the 32 rows */
#define LINES 3
#define WIDTH 40      /* characters of one row that are visible */

/* run.code while there is no exit code */
#define NEVER   (-1)  /* nothing ran since the unit was started */
#define UNKNOWN (-2)  /* ended without an exit code, or could not be started */

enum { CMD_CHECK, CMD_APPLY, CMD_ARM };
static const char *const commands[] = {"check", "apply", "arm"};

typedef struct Run {
    int running, code, cmd;
    int before;                   /* danger() of the runs before this one, kept by run.sh */
    char name[NAME_MAX_];         /* pack the command is about */
    char active[256];             /* "Picture: ..." of the flasher */
    char last[256];               /* last line, or the one with the reason */
} Run;

enum { PAGE_MAIN, PAGE_PACKS, PAGE_CONFIRM };
enum { DO_NOTHING, DO_MAIN, DO_PACKS, DO_PACK, DO_RESTORE, DO_TEST, DO_CHECK, DO_YES };

typedef struct App {
    const CicFwHostV1 *host;
    pthread_t thread;
    pthread_mutex_t lock;         /* everything below */
    int stop;
    /* written by the thread */
    Run run;
    int ready;                    /* run and packs have been read once */
    int npacks, hidden;
    char packs[PACKS_MAX][NAME_MAX_];
    char folder[32];              /* "" = no stick with packs */
    /* asked for by the page */
    int start, start_cmd, scan;
    char start_name[NAME_MAX_];
    /* page; HMI thread only, but under the lock too */
    int page, pressed;
    int cmd;
    char name[NAME_MAX_];
    int nrows;
    char todo[CICFW_ROWS_MAX], arg[CICFW_ROWS_MAX];
} App;

static App app;

/* ---- thread: files and processes ---- */

static int starts(const char *line, const char *with) { return !strncmp(line, with, strlen(with)); }

/* What the driver still has to be warned of: 0 nothing, 3 recovery mode, 4 broken picture, 5 not known, 255 no result. Only a run that
 * says how the unit starts (0, 1, 2) ends a warning. A refusal without knowing it (5) and a run that goes on do not. The same in run.sh. */
static int danger(const Run *r)
{
    if (r->running) return r->before;
    if (r->code == 5) return r->before ? r->before : 5;
    if (r->code == 3 || r->code == 4) return r->code;
    return r->code < NEVER || r->code > 5 ? 255 : 0;
}

/* Reads STATE. Returns the pid of its first line, 0 = no file. */
static int read_state(Run *r)
{
    char line[256], cmd[16], name[NAME_MAX_], c;
    int pid = 0, whole = 1, reason = 0, lines = 0, code, i;
    FILE *f = fopen(STATE, "r");
    memset(r, 0, sizeof *r);
    r->code = NEVER;
    if (!f)
        return 0;
    r->code = UNKNOWN;
    while (fgets(line, sizeof line, f)) {
        size_t n = strlen(line);
        int first = whole;        /* line starts at the start of a line */
        whole = n && line[n - 1] == '\n';
        if (!first)
            continue;
        if (!pid) {
            if (sscanf(line, "RUN %d %15s %47s%c", &pid, cmd, name, &c) != 4 || c != '\n' || pid < 2)
                break;
            for (i = 0; i < 3; ++i)
                if (!strcmp(cmd, commands[i]))
                    r->cmd = i;
            strcpy(r->name, name);
            continue;
        }
        if (!lines++ && sscanf(line, "BEFORE %d", &r->before) == 1)
            continue;
        r->code = UNKNOWN;        /* only the very last line counts */
        if (sscanf(line, "END %d%c", &code, &c) == 2 && c == '\n' && code >= 0) {
            r->code = code;
            continue;
        }
        if (whole)
            line[n - 1] = 0;
        if (starts(line, "Picture: ")) {
            strcpy(r->active, line + 9);
        } else if (starts(line, "REFUSED: ") || starts(line, "FAILED: ")) {
            strcpy(r->last, line);
            reason = 1;
        } else if (!reason && line[0] && line[0] != '*') {
            strcpy(r->last, line);
        }
    }
    fclose(f);
    return pid ? pid : -1;
}

static int alive(int pid)
{
    if (pid < 2 || waitpid(pid, 0, WNOHANG) == pid)
        return 0;
    return kill(pid, 0) == 0;
}

static int valid_name(const char *s)
{
    size_t n = strlen(s);
    return n && n < NAME_MAX_ && strspn(s, "abcdefghijklmnopqrstuvwxyz0123456789-") == n && strcmp(s, "unit") && strcmp(s, "stock");
}

static int by_name(const void *a, const void *b) { return strcmp((const char *)a, (const char *)b); }

static int find_packs(char packs[][NAME_MAX_], int *hidden, char *folder)
{
    static const char *const where[] = {USB0, USB1};
    char path[384];
    struct stat st;
    struct dirent *e;
    DIR *d;
    int i, n = 0;
    *hidden = 0;
    folder[0] = 0;
    for (i = 0; i < 2 && !folder[0]; ++i) {
        snprintf(path, sizeof path, "%s/stock/manifest.txt", where[i]);
        if (stat(path, &st) || !(d = opendir(where[i])))
            continue;
        strcpy(folder, where[i]);
        while ((e = readdir(d))) {
            snprintf(path, sizeof path, "%s/%.255s/manifest.txt", where[i], e->d_name);
            if (e->d_name[0] == '.' || !strcmp(e->d_name, "stock") || stat(path, &st))
                continue;
            if (valid_name(e->d_name) && n < PACKS_MAX)
                strcpy(packs[n++], e->d_name);
            else
                ++*hidden;
        }
        closedir(d);
    }
    qsort(packs, n, sizeof packs[0], by_name);
    return n;
}

static void show(const char *text)
{
    static const char *shown = "";
    const CicFwHostV1 *h = app.host;
    CicFwNoticeV1 note;
    if (text == shown || h->struct_size < offsetof(CicFwHostV1, hmi_notice) + sizeof h->hmi_notice || !h->hmi_notice ||
        !(h->capabilities & CICFW_HOST_CAP_HMI_NOTICE_FIXED))
        return;
    note.struct_size = sizeof note;
    note.text = text;
    note.ms = CICFW_NOTICE_FIXED;
    note.style = 1;
    if (!h->hmi_notice(h->ctx, &note))
        shown = text;
}

/* The message line at the top of the screen, for the driver who has left the page. On HmiMain builds that CFW knows. */
static void notice(const Run *r)
{
    const char *text = "";
    if (r->running && r->cmd != CMD_CHECK) text = "Boot picture: working. DO NOT SWITCH OFF";
    else if (danger(r) == 3) text = "Boot picture: RECOVERY MODE IS ON";
    else if (danger(r)) text = "Boot picture: DO NOT SWITCH OFF";
    show(text);
}

static void priority(int n)
{
#ifdef __QNXNTO__
    struct sched_param param;
    memset(&param, 0, sizeof param);
    param.sched_priority = n;
    pthread_setschedparam(pthread_self(), SCHED_RR, &param);
#else
    (void)n;
#endif
}

static int launch(const char *folder, int cmd, const char *name)
{
    char script[256];
    char *argv[7];
    int n = 0, pid;
    snprintf(script, sizeof script, "%s/run.sh", app.host->dir);
    argv[n++] = (char *)"ksh";
    argv[n++] = script;
    argv[n++] = (char *)(folder[0] ? folder : USB0); /* "stock" also works without the stick */
    argv[n++] = (char *)commands[cmd];
    if (cmd == CMD_APPLY) argv[n++] = (char *)name;
    if (cmd != CMD_CHECK) argv[n++] = (char *)"yes";
    argv[n] = 0;
    /* A child gets the priority of this thread. HmiMain has threads at 9 to 12: comparing keeps the CPU busy for minutes, and at 10 the
     * page and the message line were not updated any more. */
    priority(8);
    pid = app.host->spawn_logged(app.host->ctx, "/bin/ksh", argv);
    priority(10);
    return pid;
}

/* ponytail: looks twice a second as long as HmiMain lives; a condition variable if that ever shows in the load */
static void *work(void *unused)
{
    static char packs[PACKS_MAX][NAME_MAX_];
    char folder[32], name[NAME_MAX_];
    int child = 0, npacks = 0, hidden = 0, first = 1, scan, start, cmd = CMD_CHECK, pid, up, changed, before = 0;
    Run r;
    (void)unused;
    folder[0] = name[0] = 0;
    priority(10);
    for (;;) {
        pthread_mutex_lock(&app.lock);
        if (app.stop) {
            pthread_mutex_unlock(&app.lock);
            return 0;
        }
        scan = app.scan;
        app.scan = 0;
        start = app.start;
        if (start) {
            cmd = app.start_cmd;
            strcpy(name, app.start_name);
        }
        pthread_mutex_unlock(&app.lock);

        if (scan)
            npacks = find_packs(packs, &hidden, folder);
        if (first) {
            /* Show what is in the flash, unless a run (perhaps of an earlier HmiMain) has already said it. */
            pid = read_state(&r);
            if (!pid && folder[0]) start = 1;
            first = 0;
        }
        if (start) {
            read_state(&r);
            before = danger(&r);
            child = launch(folder, cmd, name);
            app.host->log(app.host->ctx, child > 0 ? "flasher started" : "flasher could not be started");
            if (child <= 0) child = -1;
        }
        if (child) {              /* our own run: until its first line is there the file is missing or from the run before */
            up = child > 0 && alive(child);
            pid = read_state(&r);
            if (pid != child && pid > 0 && r.code == UNKNOWN && alive(pid)) {
                up = 1;           /* run.sh found another run and left */
            } else if (pid != child) {
                memset(&r, 0, sizeof r);
                r.before = before;
                r.code = UNKNOWN;
                r.cmd = cmd;
                strcpy(r.name, name);
            }
        } else {
            pid = read_state(&r); /* for the pid; read again after looking for the process, it may end in between */
            up = pid > 0 && alive(pid);
            read_state(&r);
        }
        r.running = up && r.code == UNKNOWN; /* after END the pid may belong to another process */

        pthread_mutex_lock(&app.lock);
        changed = !app.ready || memcmp(&r, &app.run, sizeof r) || npacks != app.npacks || hidden != app.hidden ||
                  strcmp(folder, app.folder) || memcmp(packs, app.packs, npacks * sizeof packs[0]);
        app.run = r;
        app.npacks = npacks;
        app.hidden = hidden;
        strcpy(app.folder, folder);
        memcpy(app.packs, packs, sizeof packs);
        app.ready = 1;
        if (start) app.start = 0;
        pthread_mutex_unlock(&app.lock);
        notice(&r);
        if (changed)
            app.host->refresh(app.host->ctx);
        usleep(POLL_US);
    }
}

/* ---- page: HMI thread ---- */

typedef struct Rows { char (*text)[CICFW_ROW_MAX]; int max; } Rows;

static void row(Rows *out, int todo, int arg, const char *text)
{
    if (app.nrows >= out->max)
        return;
    strncpy(out->text[app.nrows], text, CICFW_ROW_MAX - 1);
    out->text[app.nrows][CICFW_ROW_MAX - 1] = 0;
    app.todo[app.nrows] = (char)todo;
    app.arg[app.nrows++] = (char)arg;
}

static void info(Rows *out, const char *text) { row(out, DO_NOTHING, 0, text); }

/* A long line of the flasher: up to LINES rows, cut at spaces. */
static void wrap(Rows *out, const char *s)
{
    char part[WIDTH + 1];
    int i, n, cut;
    for (i = 0; i < LINES && *s; ++i) {
        n = strlen(s);
        cut = n;
        if (n > WIDTH)
            for (cut = WIDTH; cut > 0 && s[cut] != ' '; --cut)
                ;
        if (!cut) cut = WIDTH;
        memcpy(part, s, cut);
        part[cut] = 0;
        info(out, part);
        s += cut;
        while (*s == ' ') ++s;
    }
}

static void status(Rows *out)
{
    const Run *r = &app.run;
    char text[256 + 32];
    int check = r->cmd == CMD_CHECK;
    if (r->running && check) {
        info(out, "Reading the flash. Takes some minutes");
        if (r->before == 3) info(out, "RECOVERY MODE IS ON");
        else if (r->before) info(out, "DO NOT SWITCH OFF OR RESTART");
        return;
    }
    if (r->running) {
        info(out, r->cmd == CMD_ARM ? "WORKING: recovery test" : "WORKING: writing the picture");
        if (r->cmd == CMD_APPLY) info(out, r->name);
        info(out, "DO NOT SWITCH OFF OR RESTART");
        info(out, "Keep ignition and charger on");
        info(out, "This takes some minutes");
        wrap(out, r->last);
        return;
    }
    switch (r->code) { /* docs/flasher.md */
    case NEVER:
        info(out, app.folder[0] ? "The flash was not read yet" : "No packs found. Insert the stick");
        return;
    case 0:
        if (!check) {
            info(out, "DONE");
            info(out, "Restart the unit to see the picture");
        }
        snprintf(text, sizeof text, "Picture now: %s", check ? r->active : r->name);
        wrap(out, text);
        return;
    case 1:
        info(out, "REFUSED. Nothing was written");
        info(out, "The unit starts normally");
        break;
    case 2:
        info(out, "FAILED. The new picture is not there");
        info(out, "The old or the original one is");
        info(out, "The unit starts normally");
        break;
    case 3:
        info(out, "RECOVERY MODE IS ON");
        info(out, "Next start: the recovery system");
        info(out, "To end: restore the original picture");
        info(out, "Remove this stick before using E-Sys");
        break;
    case 4:
        info(out, "DO NOT SWITCH OFF OR RESTART");
        info(out, "Broken picture, recovery mode is off");
        info(out, "Write the original back now (row below)");
        break;
    case 5:
        if (r->before == 3) {
            info(out, "REFUSED. RECOVERY MODE IS STILL ON");
            info(out, "Next start: the recovery system");
            break;
        }
        info(out, "DO NOT SWITCH OFF OR RESTART");
        info(out, "REFUSED. Nothing was written");
        info(out, r->before == 4 ? "The picture is still broken" : "NOT KNOWN if the unit starts normally");
        break;
    default:
        info(out, "NO RESULT from the flasher");
        info(out, "State of the flash: NOT KNOWN");
        info(out, "Do not switch off. Read the flash again");
        wrap(out, r->last);
        return;
    }
    if (starts(r->last, "REFUSED: ") || starts(r->last, "FAILED: ")) wrap(out, r->last);
}

static void confirm_rows(Rows *out)
{
    char text[NAME_MAX_ + 32];
    if (app.cmd == CMD_ARM) {
        info(out, "TEST, never run on a car. Charger on?");
        info(out, "Next start: recovery system, no menu");
        info(out, "This stick should then write the");
        info(out, "original back by itself (untested)");
        info(out, "Telnet or E-Sys ready, if it does not?");
    } else {
        snprintf(text, sizeof text, "Write: %s", strcmp(app.name, "stock") ? app.name : "the original picture");
        info(out, text);
        info(out, "Untested on hardware. Charger on?");
        info(out, "Wait for the result, do not switch off");
        info(out, "If power fails, this stick should write");
        info(out, "the original back by itself (untested)");
    }
    /* A second press without turning the knob must not hit YES. The HMI keeps the cursor on the row number that was pressed, or puts it
     * on the last row if the new list is shorter: so YES never has that number and is never the last one. */
    if (app.nrows == app.pressed) info(out, "-");
    row(out, DO_YES, 0, app.cmd == CMD_ARM ? "YES, switch recovery mode on" : "YES, write it now");
    row(out, DO_MAIN, 0, "Cancel");
}

static void main_rows(Rows *out)
{
    const Run *r = &app.run;
    int left = danger(r), bad = left == 4 || left == 255; /* one way on: the original */
    if (!app.ready || app.start) {
        info(out, "Please wait");
        return;
    }
    status(out);
    if (r->running)
        return;
    if (!bad && app.npacks) row(out, DO_PACKS, 0, "Choose a picture");
    row(out, DO_RESTORE, 0, "Restore the original picture");
    if (r->code == 0 && app.folder[0]) row(out, DO_TEST, 0, "Recovery test (ends with the original)");
    row(out, DO_CHECK, 0, "Read the flash again");
}

static void pack_rows(Rows *out)
{
    char text[CICFW_ROW_MAX];
    int i;
    row(out, DO_MAIN, 0, "Back");
    for (i = 0; i < app.npacks; ++i) row(out, DO_PACK, i, app.packs[i]);
    if (app.hidden) {
        snprintf(text, sizeof text, "%d not shown: too many, or bad name", app.hidden);
        info(out, text);
    }
}

static int rows(void *self, char text[][CICFW_ROW_MAX], int max)
{
    Rows out;
    int n;
    (void)self;
    out.text = text;
    out.max = max < CICFW_ROWS_MAX ? max : CICFW_ROWS_MAX;
    pthread_mutex_lock(&app.lock);
    app.nrows = 0;
    if (app.run.running || app.start) app.page = PAGE_MAIN;
    if (app.page == PAGE_PACKS) pack_rows(&out);
    else if (app.page == PAGE_CONFIRM) confirm_rows(&out);
    else main_rows(&out);
    n = app.nrows;
    pthread_mutex_unlock(&app.lock);
    return n;
}

static void ask(int cmd, const char *name)
{
    app.cmd = cmd;
    strcpy(app.name, name);
    app.page = PAGE_CONFIRM;
}

/* The only place that starts anything. */
static void start(int cmd, const char *name)
{
    app.page = PAGE_MAIN;
    if (app.start || app.run.running)
        return;
    app.start_cmd = cmd;
    strcpy(app.start_name, name);
    app.start = 1;
    app.scan = 1;
}

static int select_row(void *self, int n)
{
    (void)self;
    pthread_mutex_lock(&app.lock);
    if (n >= 0 && n < app.nrows && !app.run.running && !app.start) {
        app.pressed = n;
        switch (app.todo[n]) {
        case DO_MAIN: app.page = PAGE_MAIN; break;
        case DO_PACKS: app.page = PAGE_PACKS; app.scan = 1; break;
        case DO_PACK: if (app.arg[n] < app.npacks) ask(CMD_APPLY, app.packs[(int)app.arg[n]]); break;
        case DO_RESTORE: ask(CMD_APPLY, "stock"); break;
        case DO_TEST: ask(CMD_ARM, "stock"); break;
        case DO_CHECK: start(CMD_CHECK, "stock"); break;
        case DO_YES: start(app.cmd, app.name); break;
        default: break;
        }
        app.nrows = 0; /* nothing can be pressed before the next rows() */
    }
    pthread_mutex_unlock(&app.lock);
    return CICFW_SEL_STAY;
}

static int32_t event(void *self, uint32_t kind, uint32_t id, const void *parcel)
{
    int32_t handled = 0;
    (void)self; (void)id; (void)parcel;
    pthread_mutex_lock(&app.lock);
    if (kind == CICFW_MOD_EV_BACK_POLICY) {
        handled = app.page == PAGE_MAIN ? 0 : CICFW_BACK_PROVIDED;
    } else if (kind == CICFW_MOD_EV_FOCUS) {
        app.page = PAGE_MAIN;
        app.scan = 1;
        handled = 1;
    }
    pthread_mutex_unlock(&app.lock);
    return handled;
}

static int init(const CicFwHostV1 *host, void **self)
{
    if (host->abi_major != CICFW_MODULE_ABI_MAJOR ||
        host->struct_size < offsetof(CicFwHostV1, spawn_logged) + sizeof host->spawn_logged || !host->spawn_logged)
        return -1;
    memset(&app, 0, sizeof app);
    app.host = host;
    app.scan = 1;
    app.run.code = NEVER;
    pthread_mutex_init(&app.lock, 0);
    *self = &app;
    return pthread_create(&app.thread, 0, work, 0) ? -1 : 0;
}

/* The app is removed or the HMI ends. Ends the thread, not the flasher. */
static void shutdown_app(void *self)
{
    (void)self;
    pthread_mutex_lock(&app.lock);
    app.stop = 1;
    pthread_mutex_unlock(&app.lock);
    pthread_join(app.thread, 0);
    show("");                     /* nobody could take it away later */
}

static const CicFwModuleV1 module = {
    CICFW_MODULE_ABI_MAJOR, sizeof(CicFwModuleV1), init, shutdown_app, rows, select_row, event
};

const CicFwModuleV1 *cicfw_module_query(void) { return &module; }
