#!/bin/ksh
# Start of copie_scr.sh on the stick; pc/build_stick.py puts CFW's own installer behind it.
#
# Recovery system: there is no menu, so the stick writes the original picture back and switches recovery mode off, then restarts the
# unit. Only if the flasher says that the unit is in recovery mode. The driver agrees to this before every write (app, second page).
# Never have this stick inserted while E-Sys programs the unit: that uses the same recovery system with the same empty FPGA sector, and
# this script would write and restart in the middle of it.
# Result: recovery.txt and packs/report.txt on the stick.
unset BOOT_DEV BOOT_WORK BOOT_LOCK BOOT_TOOLS
if [ -f /usr/HBproject/Bootloader ]; then           # only in the recovery system
    recovery() {
        PATH=/bin:/usr/bin:/proc/boot:/sbin:/usr/sbin:/opt/bin
        export PATH
        trap '' HUP INT TERM PIPE
        # the normal system links /fs/usb0 to /mnt/umass...; whether this one does is not known
        for stick in /fs/usb0 /fs/usb1 /mnt/umass*; do
            [ -f "$stick/plugins/bootscreen/flash.sh" ] && [ -d "$stick/packs" ] && break
            stick=
        done
        [ -n "$stick" ] || exit 1
        log() { echo "$*" >> "$stick/recovery.txt"; } 2>/dev/null       # only for the driver: a pulled stick must not stop anything
        log "== recovery system. Do not switch off, do not use E-Sys, leave the stick in until the unit restarts"
        for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do     # hard disk
            [ -d /mnt/hbuser ] && break
            sleep 2
        done
        [ -d /mnt/hbuser ] && log "hard disk: there" || log "hard disk: MISSING"
        cp "$stick/plugins/bootscreen/flash.sh" /tmp/bootscreen-flash.sh && cp "$stick/CFW/cfwtool" /tmp/bootscreen-tool || {
            log "cannot copy from the stick. Nothing was done"
            exit 1
        }
        chmod 755 /tmp/bootscreen-tool
        ksh /tmp/bootscreen-flash.sh "$stick/packs" check < /dev/null > /dev/null 2>&1
        code=$?
        log "check: $code (3 = recovery mode, only then something is written)"
        [ $code = 3 ] || exit 1
        log "writing the original picture"
        ksh /tmp/bootscreen-flash.sh "$stick/packs" apply stock yes < /dev/null > /dev/null 2>&1
        code=$?
        log "apply stock: $code (0 = done; other codes: docs/flasher.md, reason: packs/report.txt)"
        [ $code = 0 ] || exit 1
        log "restarting"
        sync 2>/dev/null
        /tmp/bootscreen-tool sysreboot
        exit 0
    }
    recovery
fi
# Normal system: CFW's installer may restart the unit. Never while the flasher runs, was killed (no END), or has left a half written
# picture. First our pid, then the look: run.sh does it the other way round, so one of the two always sees the other.
echo $$ > /dev/shmem/bootscreen.installer || exit 0
[ -e /dev/shmem/bootscreen.lock ] && exit 0
[ -e /mnt/hbuser/bootscreen/writing ] && exit 0
if [ -f /dev/shmem/bootscreen.state ]; then
    last=
    while read -r word rest; do last=$word; done < /dev/shmem/bootscreen.state
    [ "$last" = END ] || exit 0
fi
