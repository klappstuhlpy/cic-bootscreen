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

# To RAM, because the stick may be pulled. Compared: half a script must never run. What is already there and equal is left alone: it may
# be running.
to_ram() {
    for f; do
        cmp "$stick/BOOTSCREEN/$f" "$S-$f" > /dev/null 2>&1 || cp "$stick/BOOTSCREEN/$f" "$S-$f" && cmp "$stick/BOOTSCREEN/$f" "$S-$f" > /dev/null 2>&1 && { [ -x "$S-$f" ] || chmod 755 "$S-$f"; } || return 1
    done
} 2>/dev/null

recovery() {
    # How the FPGA sector differs from the unit's own one: "ours", "esys" (exactly the first 4 bytes are 0), or "unknown", if it cannot be
    # compared or nothing differs. With the copies on the hard disk that "check" has just used: saved- or stick-, two of each sector.
    # The other set can be an old one. So one "esys" is enough to stop.
    sector() {
        found=unknown
        for o in /mnt/hbuser/bootscreen/saved- /mnt/hbuser/bootscreen/stick-; do
            [ -s "${o}p0-head" ] && [ -s "${o}fpga.bin" ] && cmp "${o}fpga.bin" "${o}fpga.chk" > /dev/null 2>&1 || continue
            this=$(cat "${o}p0-head" "${o}fpga.bin" 2>/dev/null | cmp -l - /dev/fs0 2>/dev/null | {
                n=0 first=
                while read -r at backup flash; do
                    n=$((n + 1))
                    first=${first:-$at}
                    [ "$at $flash" = "$((262144 + n)) 0" ] || n=5
                    [ $n -le 4 ] || break
                done
                [ $n = 4 ] && echo esys && exit
                [ "${first:-0}" -gt 262144 ] && [ "$first" -le 524288 ] && echo ours
            })
            [ "$this" = esys ] && found=esys && break
            [ "$this" = ours ] && found=ours
        done
        echo $found
    }
    log() { echo "$*" >> "$stick/recovery.txt"; } 2>/dev/null       # only for the driver: a pulled stick must not stop anything
    # On the first car (F25) the restart did not show: the screen stayed black until the car had gone to sleep.
    restart() {
        log "restarting"
        sync 2>/dev/null
        $S-restart
        sleep 30
        log "the unit is still running. Pull the stick, switch off, lock the car for 20 minutes"
    }
    # For the menu (pages.h): a recovery test ended well here. The menu only runs in the normal system, so when it reads this, the unit has
    # also come back. If it cannot be written, nothing else changes.
    passed() { ( : > /mnt/hbuser/bootscreen/recovery-ok ) 2>/dev/null; }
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
    # The flasher was clearing the tag (recovery test, or before an erase): 4 zero bytes are then ours. The flasher removes the mark as soon
    # as they are gone, so that it cannot be left over for a later E-Sys run.
    tagtest=
    [ -f /mnt/hbuser/bootscreen/tagtest ] && tagtest=yes
    ksh $S-flash.sh "$stick/packs" check < /dev/null > /dev/null 2>&1
    code=$?
    log "check: $code (3 = recovery mode, only then something is written)"
    if [ $code = 0 ] && [ -n "$tagtest" ]; then
        log "recovery test: the recovery system started and ran this stick, and the FPGA tag is back already. Nothing to write"
        passed
        restart
        exit 0
    fi
    [ $code = 3 ] || exit 1
    # BMW's programming does not erase the FPGA sector first, it only sets its first 4 bytes to 0 (docs/research-flash.md, section 4).
    # Exactly that = not our doing: hands off. The same if it cannot be compared.
    found=$(sector)
    # Mark but no "writing": the picture was never touched. A half or empty FPGA sector is then BMW's repair at work, or our own erase that
    # was cut off: wait, then write at most that sector. Never write the picture while BMW's code may be writing the flash.
    if [ "$found" = ours ] && [ -n "$tagtest" ] && [ ! -f /mnt/hbuser/bootscreen/writing ]; then
        log "the FPGA sector is not complete: waiting a minute, BMW's system may be putting it back"
        sleep 60
        ksh $S-flash.sh "$stick/packs" untest yes < /dev/null > /dev/null 2>&1
        code=$?
        log "untest: $code (0 = done)"
        if [ $code = 0 ]; then
            passed
            restart
            exit 0
        fi
        found=$(sector)         # untest refused: the picture is unknown, it has to be written
    fi
    if [ "$found" = esys ] && [ -n "$tagtest" ]; then
        log "recovery test: writing the FPGA sector back"
        ksh $S-flash.sh "$stick/packs" untest yes < /dev/null > /dev/null 2>&1
        code=$?
        log "untest: $code (0 = done; other codes: docs/flasher.md, reason: packs/report.txt)"
        if [ $code = 0 ]; then
            passed
            restart
            exit 0
        fi
        # untest only takes a complete picture. Refused in the middle of a picture write: the picture has to be written.
        [ -f /mnt/hbuser/bootscreen/writing ] || exit 1
        found=ours
    fi
    if [ "$found" != ours ]; then
        [ "$found" = esys ] && log "the FPGA sector is as BMW's programming (E-Sys) leaves it, not as this menu does. Nothing was written" ||
            log "it could not be checked if E-Sys is programming the unit. Nothing was written"
        log "only if E-Sys is surely not programming the unit: restore by hand over telnet, see docs/safety.md, Do the recovery test first"
        exit 1
    fi
    log "writing the original picture"
    ksh $S-flash.sh "$stick/packs" apply stock yes < /dev/null > /dev/null 2>&1
    code=$?
    log "apply stock: $code (0 = done; other codes: docs/flasher.md, reason: packs/report.txt)"
    [ $code = 0 ] || exit 1
    restart
    exit 0
}

# May the unit be restarted? Only after a run that ended well, or for the recovery test. Never while the flasher runs, was killed or has left a
# half written picture. Exit code 3 of the recovery test is not enough: it is also 3 if the FPGA sector could not be erased. The menu only offers it then, this is the second look.
restart_ok() {
    [ -e $S.lock ] || [ -e /mnt/hbuser/bootscreen/writing ] && return 1
    run= last= armed=
    while read -r a b c; do
        [ "$a" = RUN ] && run=${run:-$c}
        [ "$a $b $c" = "Recovery test: only the FPGA tag was cleared." ] && armed=yes
        last="$a $b$c"
    done < $S.state
    [ "$last" = "END 0" ] || { [ "$last" = "END 3" ] && [ "$run" = "arm stock" ] && [ -n "$armed" ]; }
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
            0|11) break ;;                      # 11: another menu is running
            10) restart_ok || continue
                cp $S.log "$stick/menu.txt"
                $S-restart ;;
        esac
        sleep 2
    done
    cp $S.log "$stick/menu.txt"
}

# Only one of these scripts. The pid of a killed one does not count, also not if another program has it now (if pidin can tell).
only_one() {
    for try in 1 2 3; do
        if ( set -C; echo $$ > $S.script ); then
            sleep 1                             # two that both removed the file of a killed one: the last one stays
            read -r pid < $S.script
            [ "$pid" = $$ ]
            return
        fi
        [ -s $S.script ] || sleep 1             # the other one is about to write its pid
        pid=
        read -r pid < $S.script
        if kill -0 "$pid"; then
            case $(pidin -p "$pid" -f A) in ''|*copie_scr*) return 1 ;; esac
        fi
        rm -f $S.script
    done
    return 1
} 2>/dev/null

main() {
    # cmp and chmod: /mnt/EFS_RO/opt/bin in the normal system
    PATH=/bin:/usr/bin:/proc/boot:/sbin:/usr/sbin:/opt/bin:/mnt/EFS_RO/opt/bin
    export PATH
    trap '' HUP INT TERM PIPE
    # After a write /mnt/EFS_RO may be gone: then the copy the flasher has made
    [ -f $S.lock.cmp.ok ] && cmp() { $S.lock.cmp "$@"; }
    for stick in "$1" /fs/usb0 /fs/usb1 /mnt/umass*; do
        [ -f "$stick/BOOTSCREEN/flash.sh" ] && [ -d "$stick/packs" ] && break
        stick=
    done
    [ -n "$stick" ] || exit 1
    echo "$stick" > $S.stick                    # a menu that is still shown finds the stick again
    only_one || exit 0
    trap 'rm -f $S.script' EXIT
    # Only the recovery system has boot_BL.sh. Not the Bootloader program: its file is gone as soon as it runs.
    if [ -f /usr/bin/boot_BL.sh ]; then
        recovery
    else
        normal < /dev/null > /dev/null 2>&1
    fi
    exit 0
}
# The launcher runs this from /HBpersistence, which is in the flash. After a write to /dev/fs0 a shell with an open file there cannot start
# commands any more, not even the restart. So: go on from a copy in RAM. "copie_scr" stays in the name, only_one looks for it.
case $0 in
    /dev/shmem/*) cd / ;;
    *) /bin/cp "$0" /dev/shmem/bootscreen-copie_scr.sh.$$ && exec /bin/ksh /dev/shmem/bootscreen-copie_scr.sh.$$ "$@" ;;
esac
main "$@"
