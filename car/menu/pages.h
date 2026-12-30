/* pages.h: what the stick menu shows and starts. No flash logic of its own: it starts car/flash.sh through car/stick/run.sh and shows what that
 * says. No QNX in here, so test_menu.py runs it on the PC. C for GCC 3.3.5 (QNX 6.3).
 *
 * run.sh runs the flasher as a process of its own and writes STATE (RAM). The menu only reads that file, so a menu that ends does not stop
 * the flasher, and a menu that is started again shows the run that is still going on and every warning that is still true.
 *
 * Nothing that writes flash is started from anywhere but ui_choose(), DO_YES: a press on a page where the knob had to be turned first.
 */
#ifndef BOOTSCREEN_PAGES_H
#define BOOTSCREEN_PAGES_H

#include <dirent.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "knob.h"

#ifndef RAM /* the PC test sets this at compile time; on the unit nothing can change it */
#define RAM "/dev/shmem/bootscreen"
#endif
#ifndef TESTED
#define TESTED "/mnt/hbuser/bootscreen/recovery-ok" /* made by stick.sh in the recovery system after a recovery test */
#endif
#define STATE RAM ".state"
#define STICK RAM ".stick"    /* folder of the stick, written by stick.sh at every insertion */
#define RUNSH RAM "-run.sh"

#define NAME_MAX_ 48   /* pack name with terminator */
#define PACKS_MAX 28
#define NAME "Bootscreen Swap"
#define ABOUT "Boot picture changer v0.1"
#define ROWS_MAX (PACKS_MAX + 1)
#define LINES_MAX 12
#define TEXT_MAX 64    /* characters of a line that fit on the narrow screen, with terminator */

/* run.code while there is no exit code */
#define NEVER   (-1)   /* nothing ran since the unit was started */
#define UNKNOWN (-2)   /* ended without an exit code, or could not be started */

enum { CMD_CHECK, CMD_APPLY, CMD_ARM, CMD_RESTART, CMD_CLOSE }; /* the last two are not for the flasher */
static const char *const commands[] = {"check", "apply", "arm"};

typedef struct {
    int running, code, cmd;
    int step;                  /* writing: 0 comparing, 1 erasing, 2 the picture, 3 the FPGA sector back. From the flasher's last such line */
    int armed;                 /* the recovery test did clear the FPGA tag: only then is its exit code 3 a success */
    int before;                /* danger() of the runs before this one, kept by run.sh */
    char name[NAME_MAX_];      /* pack the command is about */
    char active[256];          /* "Picture: ..." of the flasher */
    char last[256];            /* last line, or the one with the reason */
} Run;

enum { PAGE_MAIN, PAGE_PACKS, PAGE_CONFIRM };
enum { DO_MAIN, DO_PACKS, DO_PACK, DO_RESTORE, DO_TEST, DO_CHECK, DO_RESTART, DO_CLOSE, DO_YES, DO_NOFIT };
enum { TONE_TEXT, TONE_BAD, TONE_GOOD, TONE_BIG_BAD }; /* colour; BIG = in large letters */
#define STILL_MS 700
enum { STAY, QUIT, QUIT_RESTART };

typedef struct { char text[TEXT_MAX]; int tone; } Line;
typedef struct { char text[TEXT_MAX]; int todo, arg; } Row;

static struct {
    int knob;                  /* 0: the knob cannot be read, nothing can be chosen */
    int quit;
    Run run;
    int child, before;         /* our own run: its pid (-1 = not started), and the danger when it was started */
    int cmd;
    char name[NAME_MAX_];
    time_t since;              /* when the menu first saw it run */
    int npacks, hidden;
    char packs[PACKS_MAX][NAME_MAX_];
    char folder[128];          /* "" = no stick with packs */
    /* what the page asks */
    int page, ask_cmd;
    char ask_name[NAME_MAX_];
    /* what is on the screen */
    const char *title;
    int nlines, nrows;
    Line lines[LINES_MAX];
    Row rows[ROWS_MAX];
    im_menu m;                 /* the cursor */
    int awake;                 /* a confirmation page takes input, see ui_knob() */
    unsigned long moved;       /* when the knob was last turned, or the page was drawn, ms */
    int drawn;                 /* the row that is marked on the screen, and since when */
    unsigned long drawn_ms;
    int fresh;                 /* other rows than before: what was turned or pressed before they are shown must be dropped */
} ui;

static int spawn_ksh(char **argv); /* menu.c; returns the pid */
static int screen_w, screen_h;     /* the display, set by menu.c; 0 = not known */

/* ---- files and processes ---- */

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
        int first = whole;     /* line starts at the start of a line */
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
        r->code = UNKNOWN;     /* only the very last line counts */
        if (sscanf(line, "END %d%c", &code, &c) == 2 && c == '\n' && code >= 0) {
            r->code = code;
            continue;
        }
        if (whole)
            line[n - 1] = 0;
        if (starts(line, "Do not switch off, ")) r->step = 1;
        else if (starts(line, "Writing the picture.")) r->step = 2;
        else if (starts(line, "Writing the FPGA sector back.")) r->step = 3;
        if (!strcmp(line, "Recovery test: only the FPGA tag was cleared.")) r->armed = 1;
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

/* 0 = the name ends in -WxH (the size of the picture it was made from) and the display has another size. Nothing to do with flashing: a
 * pack has both screen sizes of the splash in it. */
static int fits(const char *name)
{
    const char *s = strrchr(name, '-');
    int w, h;
    char c;
    return !screen_w || !screen_h || !s || sscanf(s + 1, "%dx%d%c", &w, &h, &c) != 2 || (w == screen_w && h == screen_h);
}

/* PACKS on the stick, "" when it is not there */
static void find_folder(char *folder)
{
    char path[96], stock[160];
    struct stat st;
    FILE *f = fopen(STICK, "r");
    path[0] = folder[0] = 0;
    if (!f)
        return;
    if (!fgets(path, sizeof path, f))
        path[0] = 0;
    fclose(f);
    path[strcspn(path, "\n")] = 0;
    snprintf(stock, sizeof stock, "%s/packs/stock/manifest.txt", path);
    if (path[0] == '/' && !stat(stock, &st))
        sprintf(folder, "%s/packs", path);
}

static void find_packs(void)
{
    char path[400];
    struct stat st;
    struct dirent *e;
    DIR *d;
    ui.npacks = ui.hidden = 0;
    find_folder(ui.folder);
    if (!ui.folder[0] || !(d = opendir(ui.folder)))
        return;
    while ((e = readdir(d))) {
        snprintf(path, sizeof path, "%s/%.255s/manifest.txt", ui.folder, e->d_name);
        if (e->d_name[0] == '.' || !strcmp(e->d_name, "stock") || stat(path, &st))
            continue;
        if (valid_name(e->d_name) && ui.npacks < PACKS_MAX)
            strcpy(ui.packs[ui.npacks++], e->d_name);
        else
            ++ui.hidden;
    }
    closedir(d);
    qsort(ui.packs, ui.npacks, sizeof ui.packs[0], by_name);
}

static void launch(int cmd, const char *name)
{
    char *argv[7];
    Run r;
    int n = 0;
    read_state(&r);
    ui.before = danger(&r);
    ui.cmd = cmd;
    strcpy(ui.name, name);
    argv[n++] = (char *)"ksh";
    argv[n++] = (char *)RUNSH;
    argv[n++] = (char *)(ui.folder[0] ? ui.folder : "/fs/usb0/packs"); /* "stock" can also work without the stick */
    argv[n++] = (char *)commands[cmd];
    if (cmd == CMD_APPLY) argv[n++] = ui.name;
    if (cmd != CMD_CHECK) argv[n++] = (char *)"yes";
    argv[n] = 0;
    ui.child = spawn_ksh(argv);
    if (ui.child <= 0) ui.child = -1;
}

/* the run as it is now */
static void look(Run *r)
{
    int pid, up;
    if (ui.child) {            /* our own run: until its first line is there the file is missing or from the run before */
        up = ui.child > 0 && alive(ui.child);
        pid = read_state(r);
        if (pid != ui.child && pid > 0 && r->code == UNKNOWN && alive(pid)) {
            up = 1;            /* run.sh found another run and left */
        } else if (pid != ui.child) {
            memset(r, 0, sizeof *r);
            r->before = ui.before;
            r->code = UNKNOWN;
            r->cmd = ui.cmd;
            strcpy(r->name, ui.name);
        }
    } else {
        pid = read_state(r);   /* for the pid; read again after looking for the process, it may end in between */
        up = pid > 0 && alive(pid);
        read_state(r);
    }
    r->running = up && r->code == UNKNOWN; /* after END the pid may belong to another process */
}

/* ---- the pages ---- */

static void line(int tone, const char *text)
{
    if (ui.nlines >= LINES_MAX)
        return;
    strncpy(ui.lines[ui.nlines].text, text, TEXT_MAX - 1);
    ui.lines[ui.nlines].text[TEXT_MAX - 1] = 0;
    ui.lines[ui.nlines++].tone = tone;
}

static void row(int todo, int arg, const char *text)
{
    if (ui.nrows >= ROWS_MAX)
        return;
    strncpy(ui.rows[ui.nrows].text, text, TEXT_MAX - 1);
    ui.rows[ui.nrows].text[TEXT_MAX - 1] = 0;
    ui.rows[ui.nrows].todo = todo;
    ui.rows[ui.nrows++].arg = arg;
}

/* A long line of the flasher: up to three, cut at spaces. */
static void wrap(const char *s)
{
    char part[TEXT_MAX];
    int i, n, cut;
    for (i = 0; i < 3 && *s; ++i) {
        n = cut = strlen(s);
        if (n > TEXT_MAX - 1)
            for (cut = TEXT_MAX - 1; cut > 0 && s[cut] != ' '; --cut)
                ;
        if (!cut) cut = TEXT_MAX - 1;
        memcpy(part, s, cut);
        part[cut] = 0;
        line(TONE_TEXT, part);
        s += cut;
        while (*s == ' ') ++s;
    }
}

/* name of the pack in the flash, "" = not known */
static const char *in_flash(void)
{
    const Run *r = &ui.run;
    if (!r->running && r->code == 0) return r->cmd == CMD_CHECK ? r->active : r->name;
    return !r->running && r->code == 1 ? r->active : "";
}

static void status(void)
{
    const Run *r = &ui.run;
    char text[256 + 32];
    int check = r->cmd == CMD_CHECK;
    if (r->running) {
        int s = ui.since ? (int)(time(0) - ui.since) : 0;
        if (check) line(TONE_TEXT, "Reading the flash. Takes some minutes. Nothing is written");
        else line(TONE_TEXT, r->cmd == CMD_ARM ? "WORKING: recovery test" : "WORKING: writing the picture");
        if (r->cmd == CMD_APPLY) line(TONE_TEXT, r->name);
        if (!check || (r->before && r->before != 3)) line(TONE_BIG_BAD, "DO NOT SWITCH OFF OR RESTART");
        if (check && r->before == 3) line(TONE_BIG_BAD, "RECOVERY MODE IS ON");
        if (!check) {
            line(TONE_TEXT, "Keep ignition and charger on. This takes some minutes");
            line(TONE_TEXT, "Leave the stick in");
        }
        if (check) snprintf(text, sizeof text, "Running for at least %d:%02d", s / 60, s % 60);
        else snprintf(text, sizeof text, "Step %d of %d. Running for at least %d:%02d", r->step + 1, r->cmd == CMD_ARM ? 2 : 4, s / 60, s % 60);
        line(TONE_TEXT, text);
        if (!check) wrap(r->last);
        return;
    }
    switch (r->code) { /* docs/flasher.md */
    case NEVER:
        line(TONE_TEXT, ui.folder[0] ? "The flash was not read yet" : "No packs found on the stick");
        return;
    case 0:
        if (!check) {
            line(TONE_GOOD, "DONE");
            line(TONE_TEXT, "Restart the unit to see the picture");
        }
        snprintf(text, sizeof text, "Picture now: %s", in_flash());
        wrap(text);
        return;
    case 1:
        line(TONE_BAD, "REFUSED. This run wrote nothing");
        line(TONE_GOOD, "The unit starts normally");
        break;
    case 2:
        line(TONE_BAD, "FAILED. The new picture is not there");
        line(TONE_TEXT, "The old or the original one is");
        line(TONE_GOOD, "The unit starts normally");
        break;
    case 3:
        if (r->cmd == CMD_ARM && !r->armed) { /* the sector may be half erased */
            line(TONE_BIG_BAD, "DO NOT SWITCH OFF OR RESTART");
            line(TONE_BAD, "The recovery test FAILED. NOT KNOWN what the next start does");
            line(TONE_BAD, "Restore the original picture now");
            break;
        }
        line(TONE_BIG_BAD, "RECOVERY MODE IS ON");
        line(TONE_BAD, "Next start: the recovery system");
        line(TONE_TEXT, "To end it: restore the original picture");
        line(TONE_TEXT, "Remove this stick before using E-Sys");
        break;
    case 4:
        line(TONE_BIG_BAD, "DO NOT SWITCH OFF OR RESTART");
        line(TONE_BAD, "Broken picture, recovery mode is off");
        line(TONE_BAD, "Write the original back now (row below)");
        break;
    case 5:
        if (r->before == 3) {
            line(TONE_BIG_BAD, "REFUSED. RECOVERY MODE IS STILL ON");
            line(TONE_BAD, "Next start: the recovery system");
            break;
        }
        line(TONE_BIG_BAD, "DO NOT SWITCH OFF OR RESTART");
        line(TONE_BAD, "REFUSED. This run wrote nothing");
        line(TONE_BAD, r->before == 4 ? "The picture is still broken" : "NOT KNOWN if the unit starts normally");
        break;
    default:
        line(TONE_BIG_BAD, "DO NOT SWITCH OFF OR RESTART");
        line(TONE_BAD, "NO RESULT from the flasher. State of the flash: NOT KNOWN");
        line(TONE_BAD, "Read the flash again");
        wrap(r->last);
        return;
    }
    if (starts(r->last, "REFUSED: ") || starts(r->last, "FAILED: ")) wrap(r->last);
}

/* "Cancel" is first, where the cursor is: a second press without turning the knob never confirms. */
static void confirm_page(void)
{
    char text[NAME_MAX_ + 32];
    const char *yes = "YES, write it now";
    struct stat st;
    switch (ui.ask_cmd) {
    case CMD_ARM:
        ui.title = "Recovery test";
        line(TONE_BAD, "A TEST, run on only one car so far. Is the charger on?");
        line(TONE_TEXT, "It clears the FPGA tag, not the picture");
        line(TONE_TEXT, "Next start: the recovery system. There is no menu in it");
        line(TONE_TEXT, "Then insert this stick (again). It should end recovery mode");
        line(TONE_TEXT, "and restart. Screen stays black? Lock the car 20 minutes");
        line(TONE_BAD, "Telnet and E-Sys ready, if it does not?");
        yes = "YES, switch recovery mode on";
        break;
    case CMD_RESTART:
        ui.title = "Restart the unit";
        if (danger(&ui.run)) {
            line(TONE_BIG_BAD, "RECOVERY MODE IS ON");
            line(TONE_TEXT, "No menu there. Black for 30 min? Lock the car 20 minutes");
            line(TONE_TEXT, "Then pull this stick, insert it again and wait");
        } else {
            line(TONE_TEXT, "The unit restarts now");
        }
        yes = "YES, restart now";
        break;
    case CMD_CLOSE:
        ui.title = "Close";
        line(TONE_BIG_BAD, "NOT KNOWN if the unit starts normally");
        line(TONE_TEXT, "That stays so when the menu is closed");
        line(TONE_TEXT, "To come back: pull the stick and insert it again");
        yes = "YES, close the menu";
        break;
    default:
        ui.title = "Write a picture";
        snprintf(text, sizeof text, "Write: %s", strcmp(ui.ask_name, "stock") ? ui.ask_name : "the original picture");
        line(TONE_TEXT, text);
        if (strcmp(ui.ask_name, "stock") && stat(TESTED, &st))
            line(TONE_BAD, "Recovery NOT TESTED on this unit"); /* a warning only */
        line(TONE_BAD, "Run on one car only so far. It can brick. Charger on?");
        line(TONE_TEXT, "Wait for the result. Do not switch off, do not restart");
        line(TONE_TEXT, "Power failed? Start the unit, then insert the stick (again):");
        line(TONE_TEXT, "it should restore the original picture");
    }
    row(DO_MAIN, 0, "Cancel");
    row(DO_YES, 0, yes);
}

static void main_page(void)
{
    const Run *r = &ui.run;
    int left = danger(r), bad = left == 4 || left == 255; /* one way on: the original */
    ui.title = NAME;
    status();
    if (!ui.knob) {
        line(TONE_BAD, "The iDrive knob cannot be read: nothing can be chosen");
        return;
    }
    if (r->running) {
        if (r->cmd == CMD_CHECK && !left) row(DO_CLOSE, 0, "Close");
        return;
    }
    if (r->code == 0 && r->cmd != CMD_CHECK) row(DO_RESTART, 0, "Restart the unit");
    if (r->code == 3 && r->cmd == CMD_ARM && r->armed) row(DO_RESTART, 0, "Restart the unit (recovery test)");
    if (!bad && ui.npacks) row(DO_PACKS, 0, "Choose a picture");
    row(DO_RESTORE, 0, "Restore the original picture");
    if (r->code == 0 && ui.folder[0]) row(DO_TEST, 0, "Recovery test (ends with original)");
    row(DO_CHECK, 0, "Read the flash again");
    /* A warning keeps its screen until a good end. Only "not known" without an earlier warning may be closed, after a question. */
    if (!left || left == 5) row(DO_CLOSE, 0, "Close");
}

static void packs_page(void)
{
    char text[TEXT_MAX];
    const char *now = in_flash();
    int i;
    ui.title = "Choose a picture";
    row(DO_MAIN, 0, "Back");
    for (i = 0; i < ui.npacks; ++i) {
        int ok = fits(ui.packs[i]);
        snprintf(text, sizeof text, "%s%s", ui.packs[i],
                 !strcmp(ui.packs[i], now) ? " (in flash)" : ok ? "" : " (does not fit this screen)");
        row(ok ? DO_PACK : DO_NOFIT, i, text); /* DO_NOFIT: grey, a press does nothing */
    }
    if (ui.hidden) {
        snprintf(text, sizeof text, "%d not shown: too many, or bad name", ui.hidden);
        line(TONE_TEXT, text);
    }
}

/* Fills the screen from the state. Other rows, or a new page: cursor on the first one. */
static void ui_build(int new_page)
{
    static Row old[ROWS_MAX];
    int n = ui.nrows;
    memcpy(old, ui.rows, sizeof old);
    memset(ui.rows, 0, sizeof ui.rows);
    if (ui.run.running || !ui.knob) ui.page = PAGE_MAIN;
    ui.nlines = ui.nrows = 0;
    if (ui.page == PAGE_PACKS) packs_page();
    else if (ui.page == PAGE_CONFIRM) confirm_page();
    else main_page();
    if (!new_page && n == ui.nrows && !memcmp(old, ui.rows, sizeof old))
        return;
    im_menu_init(&ui.m, ui.nrows);
    ui.fresh = 1;
    ui.awake = 0;
}

/* Looks at the run and the stick, twice a second. 1 = the screen is another one, 2 = only the clock on it has changed. */
static int ui_poll(void)
{
    static int ticks;
    Run r;
    char folder[128];
    int changed;
    look(&r);
    changed = memcmp(&r, &ui.run, sizeof r) != 0;
    if (r.running && !ui.since) ui.since = time(0);
    if (!r.running) ui.since = 0;
    ui.run = r;
    if (!r.running && ++ticks % 4 == 0) {
        find_folder(folder);
        if (strcmp(folder, ui.folder)) {
            find_packs();
            changed = 1;
        }
    }
    if (changed || r.running) ui_build(0);
    return changed ? 1 : r.running ? 2 : 0;
}

/* knob: can it be read? Shows what is in the flash, unless a run (perhaps started by an earlier menu) has already said it. */
static void ui_start(int knob)
{
    memset(&ui, 0, sizeof ui);
    ui.knob = knob;
    find_packs();
    look(&ui.run);
    if (knob && ui.run.code == NEVER && ui.folder[0]) launch(CMD_CHECK, "stock"); /* only reads */
    ui_poll();
    ui_build(1);
}

static void ask(int cmd, const char *name)
{
    ui.ask_cmd = cmd;
    strcpy(ui.ask_name, name);
    ui.page = PAGE_CONFIRM;
}

/* The only place that starts the flasher, except for the first look in ui_start(). */
static void start(int cmd, const char *name)
{
    Run r;
    ui.page = PAGE_MAIN;
    look(&r);
    if (r.running)
        return;
    find_packs();
    launch(cmd, name);
    ui.since = 0;
}

static void ui_choose(int n)
{
    const Row *r = &ui.rows[n];
    if (n < 0 || n >= ui.nrows || !ui.knob)
        return;
    if (r->todo == DO_NOFIT || (ui.run.running && r->todo != DO_CLOSE))
        return; /* DO_NOFIT: the cursor stays where it is */
    switch (r->todo) {
    case DO_MAIN: ui.page = PAGE_MAIN; break;
    case DO_PACKS: ui.page = PAGE_PACKS; find_packs(); break;
    case DO_PACK: ask(CMD_APPLY, ui.packs[r->arg]); break;
    case DO_RESTORE: ask(CMD_APPLY, "stock"); break;
    case DO_TEST: ask(CMD_ARM, "stock"); break;
    case DO_CHECK: start(CMD_CHECK, "stock"); break;
    case DO_RESTART: ask(CMD_RESTART, "stock"); break;
    case DO_CLOSE:
        if (danger(&ui.run)) ask(CMD_CLOSE, "stock");
        else ui.quit = QUIT;
        break;
    case DO_YES:
        if (ui.ask_cmd == CMD_CLOSE) ui.quit = QUIT;
        else if (ui.ask_cmd == CMD_RESTART) ui.quit = QUIT_RESTART; /* stick.sh looks again before it does it */
        else start(ui.ask_cmd, ui.ask_name);
        break;
    }
    ui_poll();
    ui_build(1);
}

/* The screen now shows what is in ui, since ms. */
static void ui_drawn(unsigned long ms)
{
    if (ui.fresh) ui.moved = ms;
    if (ui.fresh || ui.drawn != ui.m.sel) {
        ui.drawn = ui.m.sel;
        ui.drawn_ms = ms;
    }
    ui.fresh = 0;
}

/* One change of the knob, IM_MENU_... The first one after a new page only says where the knob is (im_events_restart).
 * All times are those of the reading (e->ms), not of this call: the menu can be held up, and then many changes come at once.
 * A confirmation page takes
 *   nothing before the knob has been still for STILL_MS: turns can arrive after the press that opened the page (seen in the emulator, the last
 *   steps of a fast turn), and they would move the cursor to YES,
 *   no press together with a turn or within STILL_MS after one: a finger that slips by one step while it presses must not choose YES,
 *   no press from before its row was marked on the screen. */
static int ui_knob(const im_event *e)
{
    int r, sel = ui.m.sel, turned, still;
    if (!ui.nrows)
        return IM_MENU_NONE;
    if (!ui.m.from[e->c].have)
        return im_menu_feed(&ui.m, e->c, e->pos, e->push);
    turned = e->pos != ui.m.from[e->c].last_pos;
    still = (long)(e->ms - ui.moved) >= STILL_MS;
    r = im_menu_feed(&ui.m, e->c, e->pos, e->push);
    if (ui.page == PAGE_CONFIRM) {
        if (!ui.awake && !still) {
            ui.moved = e->ms;
            ui.m.sel = sel;
            return IM_MENU_NONE;
        }
        ui.awake = 1;
        if (turned) ui.moved = e->ms;
        if (r == IM_MENU_CHOSEN && (turned || !still || ui.m.sel != ui.drawn || (long)(e->ms - ui.drawn_ms) < 0))
            return ui.m.sel != sel ? IM_MENU_MOVED : IM_MENU_NONE;
    }
    if (r == IM_MENU_CHOSEN) ui_choose(ui.m.sel);
    return r;
}

/* May the menu end by itself (nobody touches the knob, stick pulled)? Never while something runs or a warning is true. */
static int ui_idle_end(void) { return !ui.run.running && !danger(&ui.run); }

#endif
