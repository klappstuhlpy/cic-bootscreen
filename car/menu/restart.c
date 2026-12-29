/* restart: restarts the unit. Neither system of the CIC has a command for it. The call is in the libc of both, and the CarPlay stick's
 * installer uses the same one (dspload sysreboot). Needs nothing but libc, so it also runs in the recovery system. */
#include <stdio.h>
#include <sys/sysmgr.h>
#include <unistd.h>

int main(void)
{
    sync();
    sleep(3);
    sync();
    sysmgr_reboot();
    perror("restart");
    return 1;
}
