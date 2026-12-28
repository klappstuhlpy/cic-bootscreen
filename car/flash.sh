#!/bin/ksh
# Writes a boot picture pack (docs/pack-format.md) into the flash of a CIC HIGH. Untested on hardware.
#
#   flash.sh PACKS check            read only: what is in the flash
#   flash.sh PACKS apply NAME yes   write a pack; "stock" restores the original
#   flash.sh PACKS arm yes          recovery test: only erase the FPGA sector, so that the next start is the recovery system
#
# Exit code: 0 done, 1 refused and flash not written, 2 failed but the old or original picture is complete and the unit starts normally,
# 3 the unit is LEFT IN RECOVERY MODE: run "apply" again (also from the recovery system) before it is used.
#
# Write order (docs/research-flash.md): erase the FPGA sector (from then on a start leads to the recovery system), write and compare
# the splash sectors, and only then write the FPGA sector back. What to do is always read from the flash, never from a saved state,
# so after any interruption the same command continues.
# Whole file is functions, so that the shell has read all of it before anything starts: the stick may be pulled later.

DEV=${BOOT_DEV:-/dev/fs0}
W=${BOOT_WORK:-/mnt/hbuser/bootscreen}          # hard disk; mounted at the same place in the recovery system
LOCK=${BOOT_LOCK:-/dev/shmem/bootscreen.lock}   # RAM: gone after a restart
# cmp: /mnt/EFS_RO/opt/bin in the normal system, /opt/bin in the recovery system
PATH=${BOOT_TOOLS:+$BOOT_TOOLS:}/bin:/usr/bin:/proc/boot:/sbin:/usr/sbin:/opt/bin:/mnt/EFS_RO/opt/bin
export PATH

# Positions as cmp prints them (first byte = 1). Sectors: FPGA 0x40000-0x7ffff, splash 0x680000-0x73ffff.
FPGA1=262145 FPGA2=524288 SPLASH1=6815745 END=7602177

say() { echo "$*"; echo "$*" >> "$W/report.txt"; } 2>/dev/null
refuse() { say "REFUSED: $*"; say "The flash was not written."; exit 1; }
left() {
    say "$*"
    say "**************************************************************"
    say "THE UNIT IS LEFT IN RECOVERY MODE."
    say "At the next start it comes up in the recovery system, not in the normal one."
    say "Do not leave it like this. To end it, keep the power on and run now: apply stock yes (or another pack)"
    say "If the unit was restarted: run it from the recovery system."
    say "**************************************************************"
    exit 3
}

# at SPLASH FPGA: POS = first byte where the flash differs from the unit's own content with these two in it.
# POS = END: everything up to the end of the splash sectors is equal. The byte after it is the "i" of the root file system; $W/blank
# (0xff) stands against it, so a short read of a file or of the device can never look like "equal".
# The device is read from its start, so this also proves that the offsets given to flashit are the right ones.
# fs0p1 is a mounted file system and may change between the two reads: try again.
at() {
    for try in 1 2 3; do
        m=$(cat "$W/p0-head" "$2" "$W/p0-tail" "${DEV}p1" "$W/p2-head" "$1" "$W/blank" 2>/dev/null | cmp - "$DEV" 2>/dev/null)
        case $m in
            *" differ: char "[1-9]*,*) POS=${m##* char }; POS=${POS%%,*} ;;
            *) POS=0 ;;
        esac
        in_fpga $POS && return
        [ $POS -ge $SPLASH1 ] && [ $POS -le $END ] && return
    done
    POS=0
}
in_fpga() { [ "$1" -ge $FPGA1 ] && [ "$1" -le $FPGA2 ]; }

# Neither the FPGA data nor empty (power lost while erasing or writing it): is everything else this unit?
only_fpga_differs() {
    cat "$W/p0-head" "$W/blank" "$W/p0-tail" "${DEV}p1" "$W/p2-head" 2>/dev/null | cmp -l - "$DEV" 2>/dev/null | {
        r=1
        while read p rest; do
            in_fpga "$p" && r=0 || { r=1; break; }
        done
        [ $r = 0 ]
    }
}

# STATE: intact (normal start), armed (FPGA sector empty), partial (FPGA sector broken), other (not this unit)
state() {
    STATE=other
    at "$W/stock.bin" "$W/fpga.bin"
    if [ $POS -ge $SPLASH1 ]; then STATE=intact; return; fi
    in_fpga $POS || return
    at "$W/stock.bin" "$W/blank"
    if [ $POS -ge $SPLASH1 ]; then STATE=armed; return; fi
    in_fpga $POS && only_fpga_differs && STATE=partial
}

# Its exit code is only reported. What counts is the comparison afterwards.
flash() {
    out=$(flashit -p "$DEV" "$@" 2>&1 < /dev/null) || say "flashit $*: $out"
}

arm() {
    for try1 in 1 2 3; do
        flash -a 40000 -e 40000
        at "$W/stock.bin" "$W/blank"
        [ $POS -ge $SPLASH1 ] && return 0
        say "Erasing the FPGA sector: not empty, try $try1"
    done
    return 1
}

# splash FILE SECOND_COPY
splash() {
    for try1 in 1 2 3; do
        flash -a 680000 -d -f "$1"
        at "$2" "$W/blank"
        [ $POS = $END ] && return 0
        say "Writing the picture: not equal, try $try1"
    done
    return 1
}

# disarm SPLASH: write the FPGA sector back. Erases it first in every case: an erase that was cut off can look complete.
disarm() {
    for try1 in 1 2 3; do
        flash -a 40000 -d -f "$W/fpga.bin"
        at "$1" "$W/fpga.chk"
        [ $POS = $END ] && return 0
        say "Writing the FPGA sector: not equal, try $try1"
        [ $POS -ge $SPLASH1 ] && break          # FPGA good but picture not: the one state that must not stay
    done
    arm || say "THE FPGA SECTOR CANNOT BE ERASED. Do not switch off and do not restart before this command has ended with OK."
    return 1
}

copy() { cp "$P/$1" "$W/$2" || refuse "cannot copy $1 to $W (missing, damaged stick or disk full)"; }
same() { cmp "$W/$1" "$W/$2" > /dev/null 2>&1 || refuse "$3"; }
# cmp -l reads on after a difference and complains (stderr) if one file is shorter
length() {
    m=$(cmp -l "$W/$1" - 2>&1 > /dev/null)
    [ -z "$m" ] || refuse "$1 has a wrong size"
}

pack_ok() {
    format= name=
    while IFS='=' read -r k v; do
        case $k in format) format=$v ;; name) name=$v ;; esac
    done < "$P/$1/manifest.txt"
    [ "$format" = 1 ] && [ "$name" = "$1" ]
} 2>/dev/null

# Everything that is needed after the first erase goes to the hard disk and is checked there.
prepare() {
    for t in cat cp cmp flashit; do command -v $t > /dev/null || refuse "$t not found on this unit"; done
    pack_ok "$NAME" || refuse "$NAME is not a complete pack"
    pack_ok stock || refuse "the pack stock is missing"
    copy unit/fs0p0-head.bin p0-head
    copy unit/fs0p0-tail.bin p0-tail
    copy unit/fs0p2-head.bin p2-head
    copy "$NAME/fpga.bin" fpga.bin
    copy stock/fpga.bin fpga.chk
    copy stock/original.bin stock.bin
    copy stock/patched.chk stock.chk
    copy "$NAME/original.bin" original
    copy "$NAME/patched.bin" new.bin
    copy "$NAME/patched.chk" new.chk
    print -n '\0377' > "$W/blank" || refuse "cannot write to $W"
    for i in 1 2 3 4 5 6 7 8 9; do              # 1 byte * 4^9 = 256 KiB
        cat "$W/blank" "$W/blank" "$W/blank" "$W/blank" > "$W/tmp" && cp "$W/tmp" "$W/blank" || refuse "cannot write to $W"
    done
    sync 2>/dev/null
    same fpga.bin fpga.chk "the two copies of the FPGA sector differ: damaged stick, or packs of different backups"
    same stock.bin stock.chk "the two copies of the original picture differ: damaged stick"
    same stock.bin original "$NAME was built from another backup than stock"
    same new.bin new.chk "the two copies of $NAME differ: damaged stick"
    length fpga.bin < "$W/blank"
    for f in stock.bin new.bin; do cat "$W/blank" "$W/blank" "$W/blank" | length $f; [ $? = 0 ] || exit 1; done
}

# ACTIVE = name of the pack in the flash, $W/cur = its picture sectors. FPGA = what the FPGA sector should be compared with
find_active() {
    ACTIVE=
    for d in stock "$NAME" "$P"/*; do           # ponytail: reads 7 MB of flash per pack; remember the last name if that is too slow
        d=${d##*/}
        [ "$d" != unit ] && pack_ok "$d" && cp "$P/$d/patched.bin" "$W/cur" || continue
        at "$W/cur" "$1"
        if [ $POS = $END ]; then ACTIVE=$d; return 0; fi
    done
    return 1
}

main() {
    P=$1 CMD=$2 NAME=stock
    case $CMD in
        check) OK=yes ;;
        arm) OK=$3 ;;
        apply) NAME=$3 OK=$4 ;;
        *) echo "usage: flash.sh PACKS check | apply NAME yes | arm yes"; exit 1 ;;
    esac
    [ -d "$W" ] || mkdir "$W" || { echo "REFUSED: cannot create $W"; exit 1; }
    # a lost telnet session or a closed window must not stop it half way
    trap '' HUP INT TERM PIPE
    ( set -C; : > "$LOCK" ) 2>/dev/null || { echo "REFUSED: already running (or restart the unit first)"; exit 1; }
    trap 'cp "$W/report.txt" "$P/report.txt" 2>/dev/null; rm -f "$LOCK"' EXIT
    echo "== $CMD $NAME" > "$W/report.txt"

    case $NAME in ''|unit|*[!a-z0-9-]*) refuse "bad pack name" ;; esac
    [ "$OK" = yes ] || refuse "not confirmed"
    prepare
    state
    say "FPGA sector: $STATE"
    [ $STATE != other ] || refuse "the flash is not the one these packs were built from (first difference: byte $POS)"
    RECOVERY=ok
    cmp "$P/unit/fs0p4.bin" "${DEV}p4" > /dev/null 2>&1 || RECOVERY=different

    if [ $STATE = intact ]; then
        find_active "$W/fpga.bin" || refuse "the picture in the flash is unknown. Put the pack that was written last on the stick"
        say "Picture: $ACTIVE"
        [ $RECOVERY = ok ] || refuse "the recovery system in the flash differs from the backup"
        [ $CMD = check ] && exit 0
        if [ $CMD = apply ]; then
            at "$W/new.chk" "$W/fpga.chk"
            if [ $POS = $END ]; then say "OK: $NAME is already in the flash."; exit 0; fi
        fi
    else
        [ $RECOVERY = ok ] || say "WARNING: the recovery system in the flash differs from the backup"
        [ $CMD = apply ] || left "The FPGA sector is $STATE."
    fi

    if [ $STATE != armed ]; then
        say "Do not switch off, do not leave the unit alone. Erasing the FPGA sector."
        if ! arm; then
            # the picture sectors were not touched, so the FPGA sector alone brings the old state back
            if [ $STATE = intact ]; then
                at "$W/cur" "$W/fpga.chk"
                [ $POS = $END ] || disarm "$W/cur" && { say "FAILED: could not erase. The old picture is still there, the unit starts normally."; exit 2; }
            fi
            left "FAILED: the FPGA sector could not be erased"
        fi
        STATE=armed
    fi
    say "Recovery mode is on: a restart now starts the recovery system."
    [ $CMD = arm ] && left "Recovery test: only the FPGA sector was erased."

    at "$W/new.chk" "$W/blank"
    if [ $POS = $END ]; then
        say "The picture sectors are already right."
    elif say "Writing the picture."; ! splash "$W/new.bin" "$W/new.chk"; then
        say "$NAME could not be written. Writing the original picture back."
        splash "$W/stock.bin" "$W/stock.chk" || left "FAILED: the original picture could not be written either"
        disarm "$W/stock.chk" || left "FAILED: the FPGA sector could not be written"
        say "FAILED: $NAME was not written. The original picture is in the flash, the unit starts normally."
        exit 2
    fi
    say "Writing the FPGA sector back."
    disarm "$W/new.chk" || left "FAILED: the FPGA sector could not be written"
    say "OK: $NAME is in the flash, recovery mode is off. Restart the unit to see it."
    exit 0
}

main "$@"
