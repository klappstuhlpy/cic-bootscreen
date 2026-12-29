#!/bin/ksh
# copie_scr.sh of the stick (pc/build_stick.py encodes it). The unit's script launcher (proc_scriptlauncher) runs a decoded copy of it when the
# stick is inserted, and gives it the stick's folder. Nothing is installed.
#
# Normal system: copies the menu and the flasher to RAM and shows the menu. All writing is chosen there.
#
# Recovery system: there is no menu, so the stick writes the original picture back and switches recovery mode off, then restarts the
# unit. Only if the flasher says that the unit is in recovery mode. The driver agrees to this before every write (confirmation page).
# Never have this stick inserted while E-Sys programs the unit: that uses the same recovery system, and this script would write
# and restart in the middle of it. It only recognises the first moments of such a programming (see below).
# Result: recovery.txt and packs/report.txt on the stick.
#
# The launcher does not wait for this script and never ends it. A second insertion writes the decoded copy again and starts it once more, while
# this one still runs: so everything is in functions, which the shell has read before anything starts, and the second one leaves.
unset BOOT_DEV BOOT_WORK BOOT_LOCK BOOT_TOOLS
S=/dev/shmem/bootscreen

# To RAM, because the stick may be pulled. Compared: half a script must never run. Overwriting is safe while a flasher of an earlier menu
# still runs, its shell has read it all.
to_ram() {
    for f; do
        cp "$stick/BOOTSCREEN/$f" "$S-$f" && cmp "$stick/BOOTSCREEN/$f" "$S-$f" > /dev/null 2>&1 && chmod 755 "$S-$f" || return 1
    done
} 2>/dev/null

recovery() {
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
    to_ram flash.sh restart || {
        log "cannot copy from the stick. Nothing was done"
        exit 1
    }
    ksh $S-flash.sh "$stick/packs" check < /dev/null > /dev/null 2>&1
    code=$?
    log "check: $code (3 = recovery mode, only then something is written)"
    [ $code = 3 ] || exit 1
    # BMW's programming does not erase the FPGA sector first, it only sets its first 4 bytes to 0 (docs/research-flash.md, section 4).
    # Exactly that = not our doing: hands off. Every other result, also a failed comparison, goes on.
    if esys_begun; then
        log "the FPGA sector is as BMW's programming (E-Sys) leaves it, not as this menu does. Nothing was written"
        log "only if E-Sys is surely not programming the unit: restore by hand over telnet, see docs/safety.md, Do the recovery test first"
        exit 1
    fi
    log "writing the original picture"
    ksh $S-flash.sh "$stick/packs" apply stock yes < /dev/null > /dev/null 2>&1
    code=$?
    log "apply stock: $code (0 = done; other codes: docs/flasher.md, reason: packs/report.txt)"
    [ $code = 0 ] || exit 1
    log "restarting"
    sync 2>/dev/null
    $S-restart
    exit 0
}

# May the unit be restarted? Only after a run that ended well, or for the recovery test. Never while the flasher runs, was killed or has left a
# half written picture. The menu only offers it then, this is the second look.
restart_ok() {
    [ -e $S.lock ] || [ -e /mnt/hbuser/bootscreen/writing ] && return 1
    run= last=
    while read -r a b c; do
        [ "$a" = RUN ] && run=${run:-$c}
        last="$a $b$c"
    done < $S.state
    [ "$last" = "END 0" ] || { [ "$last" = "END 3" ] && [ "$run" = "arm stock" ]; }
} 2>/dev/null

normal() {
    to_ram flash.sh run.sh menu restart || {
        echo "cannot copy from the stick. Nothing was done" >> "$stick/menu.txt"
        exit 1
    }
    LD_LIBRARY_PATH=/usr/lib:/lib:/lib/dll:/proc/boot:$LD_LIBRARY_PATH
    export LD_LIBRARY_PATH
    $S-menu restore                             # left by a menu that was killed together with this script
    # A menu that crashed is started again, so that a warning does not disappear with it. The flasher is another process and goes on.
    for try in 1 2 3; do
        $S-menu
        code=$?
        $S-menu restore
        case $code in
            0) break ;;
            10) restart_ok || continue
                cp $S.log "$stick/menu.txt"
                $S-restart ;;
        esac
        sleep 2
    done
    cp $S.log "$stick/menu.txt"
}

main() {
    # cmp and chmod: /mnt/EFS_RO/opt/bin in the normal system
    PATH=/bin:/usr/bin:/proc/boot:/sbin:/usr/sbin:/opt/bin:/mnt/EFS_RO/opt/bin
    export PATH
    trap '' HUP INT TERM PIPE
    for stick in "$1" /fs/usb0 /fs/usb1 /mnt/umass*; do
        [ -f "$stick/BOOTSCREEN/flash.sh" ] && [ -d "$stick/packs" ] && break
        stick=
    done
    [ -n "$stick" ] || exit 1
    echo "$stick" > $S.stick                    # a menu that is still shown finds the stick again
    [ -f $S.script ] && read -r pid < $S.script && kill -0 "$pid" 2>/dev/null && exit 0
    echo $$ > $S.script
    trap 'rm -f $S.script' EXIT
    if [ -f /usr/HBproject/Bootloader ]; then   # only in the recovery system
        recovery
    else
        normal < /dev/null > /dev/null 2>&1
    fi
    exit 0
}
main "$@"
