#!/bin/ksh
# Start of copie_scr.sh on the stick; pc/build_stick.py puts CFW's own installer behind it.
#
# Recovery system: there is no menu, so the stick writes the original picture back and switches recovery mode off, then restarts the
# unit. Only if the flasher says that the unit is in recovery mode. The driver agrees to this before every write (app, second page).
# Never have this stick inserted while E-Sys programs the unit: that uses the same recovery system, and this script would write
# and restart in the middle of it. It only recognises the first moments of such a programming (see below).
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
        esys_begun() {
            cat "$stick/packs/unit/fs0p0-head.bin" "$stick/packs/stock/fpga.bin" 2>/dev/null | cmp -l - /dev/fs0 2>/dev/null | {
                n=0
                while read -r at backup flash; do
                    n=$((n + 1))
                    [ "$at $flash" = "$((262144 + n)) 0" ] || n=5
                    [ $n -le 4 ] || break
                done
                [ $n = 4 ]
            }
        }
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
        # BMW's programming does not erase the FPGA sector first, it only sets its first 4 bytes to 0 (docs/research-flash.md, section 4).
        # Exactly that = not our doing: hands off. Every other result, also a failed comparison, goes on.
        if esys_begun; then
            log "the FPGA sector is as BMW's programming (E-Sys) leaves it, not as this app does. Nothing was written"
            log "only if E-Sys is surely not programming the unit: restore by hand over telnet, see README, Do the recovery test first"
            exit 1
        fi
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
# Normal system: CFW's installer may restart the unit. Never while the flasher runs, was killed (no END), has left a half written
# picture, or while its last result is a warning. First our pid, then the look: run.sh does it the other way round, so one of the two
# always sees the other.
echo $$ > /dev/shmem/bootscreen.installer || exit 0
no_install() {
    for stick in /fs/usb0 /fs/usb1; do
        [ -d "$stick/packs" ] && echo "CFW and the app were not installed: $*" >> "$stick/installer.txt"
    done
    exit 0
} 2>/dev/null
[ -e /dev/shmem/bootscreen.lock ] && no_install "the flasher runs or was killed (/dev/shmem/bootscreen.lock)"
[ -e /mnt/hbuser/bootscreen/writing ] &&
    no_install "a picture was not written to the end (/mnt/hbuser/bootscreen/writing). Left over after a repair with E-Sys? See README, Rules"
if [ -f /dev/shmem/bootscreen.state ]; then
    last= before=
    while read -r word rest; do
        [ "$word" = BEFORE ] && before=${before:-$rest}
        last="$word $rest"
    done < /dev/shmem/bootscreen.state
    # Like danger() in bootscreen.c, but the installer may run, and restart the unit, in two cases with a warning on the page: recovery
    # mode (3), and 5 with no warning before it, although the page then says DO NOT SWITCH OFF OR RESTART.
    case $last in
        "END 0"|"END 1"|"END 2"|"END 3") ;;
        "END 5") [ "$before" = 0 ] || no_install "the page Boot screen shows a warning (5 after $before)" ;;
        *) no_install "the page Boot screen shows a warning ($last)" ;;
    esac
fi
