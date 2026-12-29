/* Emulator only: behaves like the unit's flashit, but on an ordinary file. It refuses everything below /dev.
 * Erase sets whole 256 KiB sectors to 0xff, writing only clears bits, and the result is compared, as the original does. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define SECTOR 0x40000

static int fail(const char *why)
{
    fprintf(stderr, "fake flashit: %s\n", why);
    return 1;
}

int main(int argc, char **argv)
{
    static unsigned char new[SECTOR], old[SECTOR];
    const char *dev = 0, *file = 0;
    unsigned long at = 0, erase = 0, size, end, a;
    int c, d = 0, n, i;
    FILE *flash, *in = 0;
    while ((c = getopt(argc, argv, "p:a:e:f:d")) != -1) {
        if (c == 'p') dev = optarg;
        else if (c == 'a') at = strtoul(optarg, 0, 16);
        else if (c == 'e') erase = strtoul(optarg, 0, 16);
        else if (c == 'f') file = optarg;
        else if (c == 'd') d = 1;
        else return fail("unknown option");
    }
    if (!dev || !strncmp(dev, "/dev", 4) || strstr(dev, "..")) return fail("only for files");
    if (!(flash = fopen(dev, "r+b"))) return fail("cannot open the flash file");
    size = erase;
    if (file) {
        if (!(in = fopen(file, "rb"))) return fail("cannot open the input");
        fseek(in, 0, SEEK_END);
        size = ftell(in);
        rewind(in);
    }
    fseek(flash, 0, SEEK_END);
    end = ftell(flash);
    if (at + size > end) return fail("address+size larger than total flash size");
    if (d || !file) {
        memset(old, 0xff, SECTOR);
        for (a = at / SECTOR * SECTOR; a < at + size; a += SECTOR) {
            fseek(flash, a, SEEK_SET);
            if (fwrite(old, 1, SECTOR, flash) != SECTOR) return fail("erase");
        }
    }
    for (a = at; file && (n = fread(new, 1, SECTOR, in)) > 0; a += n) {
        fseek(flash, a, SEEK_SET);
        if (fread(old, 1, n, flash) != (size_t)n) return fail("read");
        for (i = 0; i < n; ++i) old[i] &= new[i];
        fseek(flash, a, SEEK_SET);
        if (fwrite(old, 1, n, flash) != (size_t)n) return fail("write");
        if (memcmp(old, new, n)) return fail("FAILED!!!");
    }
    return fclose(flash) ? fail("close") : 0;
}
