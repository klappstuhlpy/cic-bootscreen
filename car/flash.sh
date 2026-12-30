#!/bin/ksh
# Writes a boot picture pack (docs/pack-format.md) into the flash of a CIC HIGH. Run on one car only, see docs/safety.md.
#
#   flash.sh PACKS check            read only: what is in the flash
#   flash.sh PACKS apply NAME yes   write a pack; "stock" restores the original
#   flash.sh PACKS arm yes          recovery test: only clear the FPGA tag, so that the next start is the recovery system
#   flash.sh PACKS untest yes       end of the recovery test: only write the FPGA sector back
#
# Exit code (docs/flasher.md): 0 done, 1 refused, nothing written, the unit starts normally, 2 failed, but the old or original picture is
# complete and the unit starts normally, 3 the unit is LEFT IN RECOVERY MODE, 4 the picture is BROKEN and recovery mode is off,
# 5 refused, nothing written, and it is not known how the unit starts.
#
# Write order (docs/research-flash.md): clear the FPGA tag, erase the FPGA sector (from then on a start leads to the recovery system), write
# and compare the splash sectors, only then write the FPGA sector back, and its tag last. The tag is so never valid over a half sector. What to do is always read from the flash, never from a saved state,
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
refuse() {
    case $STATE in
        armed|partial) left "REFUSED: $* (nothing was written)" ;;
        broken) broken "REFUSED: $* (nothing was written)" ;;
        intact) say "REFUSED: $*"; say "The flash was not written. The unit starts normally."; exit 1 ;;
    esac
    say "REFUSED: $*"
    say "The flash was not written. NOT KNOWN: whether the unit starts normally. If an earlier run left it in recovery mode or with a"
    say "broken picture, that is still so."
    exit 5
}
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
broken() {
    say "$*"
    say "**************************************************************"
    say "THE PICTURE IN THE FLASH IS BROKEN AND RECOVERY MODE IS OFF."
    say "The next start would be the normal one with the broken picture. The unit may then not start any more."
    say "DO NOT SWITCH OFF, DO NOT RESTART. Keep the power on and run now: apply stock yes"
    say "**************************************************************"
    exit 4
}

# at SPLASH FPGA: POS = first byte where the flash differs from the unit's own content with these two in it.
# POS = END: everything up to the end of the splash sectors is equal. The byte after it is the "i" of the root file system; "blank"
# (0xff) stands against it, so a short read of a file or of the device can never look like "equal".
# The device is read from its start, so this also proves that the offsets given to flashit are the right ones.
# fs0p1 is a mounted file system and may change between the two reads: try again.
at() {
    for try in 1 2 3; do
        m=$(cat "${O}p0-head" "$2" "${O}p0-tail" "${DEV}p1" "${O}p2-head" "$1" "${O}blank" 2>/dev/null | cmp - "$DEV" 2>/dev/null)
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

# rest_equal POSITION < CONTENT: is there no difference outside the FPGA sector before POSITION? (For that sector the content has the unit's
# own FPGA data: with only the tag cleared that is 4 differing bytes to read past, not 256 K of them.) The content must have a wrong byte at
# POSITION: that difference must be seen, otherwise the comparison has ended too early.
rest_equal() {
    say "Comparing, please wait."
    cmp -l - "$DEV" 2>/dev/null | {
        while read p rest; do in_fpga "$p" || break; done
        [ "$p" = $1 ]
    }
}
# Neither the FPGA data nor empty (power lost while erasing or writing it): is everything else up to the picture this unit?
# The wrong byte is a letter: the byte in the flash cannot be both.
only_fpga_differs() {
    for x in x y; do
        { cat "${O}p0-head" "${O}fpga.bin" "${O}p0-tail" "${DEV}p1" "${O}p2-head"; print -n $x; } 2>/dev/null | rest_equal $SPLASH1 && return 0
    done
    return 1
}
# in_flash FILE: are the picture sectors equal to it? The FPGA sector must be good, or STATE partial: then it is left out.
in_flash() {
    if [ $STATE != partial ]; then at "$1" "${O}fpga.bin"; [ $POS = $END ]; return; fi
    for try in 1 2; do
        cat "${O}p0-head" "${O}fpga.bin" "${O}p0-tail" "${DEV}p1" "${O}p2-head" "$1" "${O}blank" 2>/dev/null | rest_equal $END && return 0
    done
    return 1
}

# STATE: intact (normal start), armed (FPGA sector empty), partial (FPGA sector broken), other (not this unit)
# main() adds: broken (FPGA sector good, picture sectors half written), empty (not known)
state() {
    STATE=other
    at "${O}stock.bin" "${O}fpga.bin"
    if [ $POS -ge $SPLASH1 ]; then STATE=intact; return; fi
    in_fpga $POS || return
    at "${O}stock.bin" "${O}blank"
    if [ $POS -ge $SPLASH1 ]; then STATE=armed; return; fi
    in_fpga $POS && only_fpga_differs && STATE=partial
}

# Its exit code is only reported. What counts is the comparison afterwards.
flash() {
    out=$(flashit -p "$DEV" "$@" 2>&1 < /dev/null) || say "flashit $*: $out"
}

# marked PICTURE: is the flash equal to this picture and the unit's FPGA sector, except that the sector's first 4 bytes (".HDG") are 0?
# The fifth difference cmp lists is then the byte behind the picture sectors, the one that must differ (see at).
marked() {
    for try1 in 1 2 3; do
        cat "${O}p0-head" "${O}fpga.bin" "${O}p0-tail" "${DEV}p1" "${O}p2-head" "$1" "${O}blank" 2>/dev/null | cmp -l - "$DEV" 2>/dev/null | {
            n=0
            while read -r p a b; do
                n=$((n + 1))
                [ $n = 5 ] && break
                [ "$p $b" = "$((FPGA1 + n - 1)) 0" ] || exit 1
            done
            [ $n = 5 ] && [ "$p" = $END ]
        } && return 0
    done
    return 1
}

# The recovery test sets only these 4 bytes to 0, without erasing, as BMW's own programming does (docs/research-flash.md, section 4):
# the recovery system may then put them back by itself, and so can the stick. Only with a complete picture in the flash: with a half
# written one that repair would start it, so a picture write always erases the whole sector (arm).
mark() {
    ( : > "$W/tagtest" ) 2>/dev/null || refuse "cannot write to $W (disk full?)"
    sync 2>/dev/null
    flash -a 40000 -f "$LOCK.zero4"
    marked "$CUR" && return 0
    at "$CUR" "${O}fpga.chk"
    rm -f "$W/tagtest"
    [ $POS = $END ] || disarm "$CUR" || left "FAILED: the recovery test did not work and the FPGA sector could not be written back"
    say "FAILED: could not clear the FPGA tag. The old picture is still there, the unit starts normally."
    exit 2
}

# Every erase of the FPGA sector: the tag is cleared first, so that an erase which is cut off cannot leave it in front of a damaged FPGA
# image. 4 zero bytes look like E-Sys to the stick, so the mark that they are ours goes on the disk before them.
# ponytail: the zeros are not compared, the erase follows anyway; if they could not be written, the erase hardly can.
erase_fpga() {
    ( : > "$W/tagtest" ) 2>/dev/null
    sync 2>/dev/null
    flash -a 40000 -f "$LOCK.zero4"
    flash -a 40000 -e 40000
}

arm() {
    for try1 in 1 2 3; do
        erase_fpga
        at "${O}stock.bin" "${O}blank"
        [ $POS -ge $SPLASH1 ] && return 0
        say "Erasing the FPGA sector: not empty, try $try1"
    done
    return 1
}

# splash FILE SECOND_COPY FPGA: FPGA = what the FPGA sector contains now
splash() {
    for try1 in 1 2 3; do
        flash -a 680000 -d -f "$1"
        at "$2" "$3"
        [ $POS = $END ] && return 0
        say "Writing the picture: not equal, try $try1"
    done
    return 1
}

# disarm SPLASH: write the FPGA sector back. Erases it first in every case: an erase that was cut off can look complete.
# The sector is written with an empty tag, and only if it and the picture then compare equal, the tag.
disarm() {
    for try1 in 1 2 3; do
        erase_fpga
        flash -a 40000 -f "${O}fpga.notag"
        at "$1" "${O}fpga.notag"
        [ $POS = $END ] && flash -a 40000 -f "$LOCK.tag"
        at "$1" "${O}fpga.chk"
        [ $POS = $END ] && { rm -f "$W/tagtest"; return 0; }
        say "Writing the FPGA sector: not equal, try $try1"
        [ $POS -ge $SPLASH1 ] && break          # FPGA good but picture not: the one state that must not stay
    done
    arm && return 1
    at "$1" "${O}fpga.chk"
    [ $POS = $END ] && { rm -f "$W/tagtest"; return 0; }
    [ $POS -ge $SPLASH1 ] && repair
    in_fpga $POS || broken "FAILED: the flash cannot be compared any more"
    return 1
}

# FPGA sector good: are the picture sectors surely an unfinished write of this script? Only if it has begun to write them (they are
# written back to normal start only when they equal next or stock), a pair of copies of next is good, and the flash is neither next nor stock.
half_written() {
    [ -n "$WRITING" ] || [ -f "$W/writing" ] || return 1
    pairs=0
    for f in "$W/next" "$W/next2" "${O}stock"; do
        same "$f.bin" "$f.chk" && picture_length "$f.bin" || continue
        pairs=$((pairs + 1))
        at "$f.chk" "${O}fpga.chk"
        [ $POS -ge $SPLASH1 ] && [ $POS -lt $END ] || return 1
    done
    [ $pairs -ge 2 ]                            # stock is always good here
}

# FPGA sector good, picture broken, and no way to switch recovery mode on: writing the picture without it. This is the only place that
# does so, and only if the picture is surely incomplete: a complete one must never be put at risk.
repair() {
    [ $CMD = apply ] || broken "FAILED: recovery mode cannot be switched on"
    half_written || broken "FAILED: recovery mode cannot be switched on, and the picture is not surely a half written one: not touched"
    say "Recovery mode cannot be switched on. Writing the original picture without it."
    splash "${O}stock.bin" "${O}stock.chk" "${O}fpga.chk" && original_back
    broken "FAILED: the original picture could not be written"
}

original_back() {
    rm -f "$W/writing" "$W/tagtest"
    [ "$NAME" = stock ] && { say "OK: stock is in the flash, recovery mode is off."; exit 0; }
    say "FAILED: $NAME was not written. The original picture is in the flash, the unit starts normally."
    exit 2
}

# The unit's own content, in two sets of files on the hard disk (O = path and start of the file names):
#   saved-   checked, and it matched this flash. Written before the first erase. Only replaced if it no longer passes the checks and the
#            comparison with the flash, and only by a set that does. As long as it is good, the stick is not needed for "apply stock".
#   stick-   fresh copy from the stick, may be damaged
SET="p0-head p0-tail p2-head p4 blank fpga.bin fpga.chk fpga.notag stock.bin stock.chk"

copy() { cp "$P/$1" "$2" || { WHY="cannot copy $1 to $W (missing, damaged stick or disk full)"; return 1; }; }
same() { cmp "$1" "$2" > /dev/null 2>&1 || { WHY=$3; return 1; }; }
# cmp -l reads on after a difference and complains (stderr) if one file is shorter
length() { m=$(cmp -l "$1" - 2>&1 > /dev/null); [ -z "$m" ]; }
picture_length() { cat "${O}blank" "${O}blank" "${O}blank" | length "$1"; }

pack_ok() {
    format= name=
    while IFS='=' read -r k v; do
        case $k in format) format=$v ;; name) name=$v ;; esac
    done < "$P/$1/manifest.txt"
    [ "$format" = 1 ] && [ "$name" = "$1" ]
} 2>/dev/null

from_stick() {
    pack_ok stock || { WHY="the pack stock is missing"; return 1; }
    copy unit/fs0p0-head.bin "${O}p0-head" && copy unit/fs0p0-tail.bin "${O}p0-tail" && copy unit/fs0p2-head.bin "${O}p2-head" &&
        copy unit/fs0p4.bin "${O}p4" && copy stock/fpga.bin "${O}fpga.bin" &&
        copy stock/fpga-notag.bin "${O}fpga.notag" && copy stock/original.bin "${O}stock.bin" &&
        copy stock/patched.chk "${O}stock.chk" || return 1
    # Second copy of the FPGA sector: from another pack. A damaged file must not pass as "the FPGA sector in the flash is broken".
    for d in "$NAME" "$P"/*; do
        d=${d##*/}
        [ "$d" != unit ] && [ "$d" != stock ] && copy "$d/fpga.bin" "${O}fpga.chk" 2>/dev/null &&
            same "${O}fpga.bin" "${O}fpga.chk" && break
        d=
    done
    [ -n "$d" ] || { WHY="no pack has the same FPGA sector as stock (damaged stick, or stock is the only pack)"; return 1; }
    WHY="cannot write to $W"
    print -n '\0377' > "${O}blank" || return 1
    for i in 1 2 3 4 5 6 7 8 9; do              # 1 byte * 4^9 = 256 KiB
        cat "${O}blank" "${O}blank" "${O}blank" "${O}blank" > "$W/tmp" && cp "$W/tmp" "${O}blank" || return 1
    done
}

# cmp -l: exactly the 4 bytes of the tag differ, and are empty in the second file
notag_ok() {
    cmp -l "${O}fpga.bin" "${O}fpga.notag" 2>&1 | {
        n=0
        while read -r p a b; do
            n=$((n + 1))
            [ "$p $b" = "$n 377" ] || exit 1
        done
        [ $n = 4 ]
    }
}

set_ok() {
    same "${O}fpga.bin" "${O}fpga.chk" "the two copies of the FPGA sector differ" &&
        same "${O}stock.bin" "${O}stock.chk" "the two copies of the original picture differ" || return 1
    WHY="the FPGA sector without its tag does not fit the FPGA sector"
    notag_ok || return 1
    WHY="the empty sector is not empty"          # compared with itself one byte later: all bytes are the same, and the first is 0xff
    [ -z "$({ print -n '\0377'; cat "${O}blank"; } 2>/dev/null | cmp - "${O}blank" 2>/dev/null)" ] || return 1
    WHY="the FPGA sector or the original picture has a wrong size"
    length "${O}fpga.bin" < "${O}blank" && picture_length "${O}stock.bin"
}

# Finds a good set, and with it the STATE. Refuses if there is none.
originals() {
    good= known=
    for O in "$W/saved-" "$W/stick-"; do
        [ "$O" = "$W/saved-" ] || from_stick || continue
        set_ok || continue
        state
        if [ $STATE = other ]; then
            WHY="the flash is not the one these packs were built from (first difference: byte $POS)"
            continue
        fi
        [ -n "$good" ] || good=$O known=$STATE
        same "${O}p4" "${DEV}p4" && { RECOVERY=ok; return; }
    done
    O=$good STATE=$known RECOVERY=different
    [ -n "$O" ] || refuse "$WHY"
}

save() {
    [ "$O" = "$W/saved-" ] && return
    for f in $SET; do
        cp "$O$f" "$W/saved-$f" && same "$O$f" "$W/saved-$f" || refuse "cannot write to $W (disk full?)"
    done
    O=$W/saved-
}

# NEW.bin, NEW.chk = the picture to write, on the hard disk and checked
new_picture() {
    NEW=${O}stock
    [ "$NAME" = stock ] && return
    NEW=$W/new
    pack_ok "$NAME" || refuse "$NAME is not a complete pack"
    copy "$NAME/original.bin" "$W/tmp" && same "$W/tmp" "${O}stock.bin" "$NAME was built from another backup, or damaged stick" &&
        copy "$NAME/fpga.bin" "$W/tmp" && same "$W/tmp" "${O}fpga.bin" "$NAME was built from another backup, or damaged stick" &&
        copy "$NAME/patched.bin" "$NEW.bin" && copy "$NAME/patched.chk" "$NEW.chk" &&
        same "$NEW.bin" "$NEW.chk" "the two copies of $NAME differ: damaged stick" || refuse "$WHY"
    picture_length "$NEW.bin" || refuse "$NAME has a wrong size"
}

# ACTIVE = name of the pack in the flash, CUR = its picture sectors
find_active() {
    ACTIVE=stock CUR=${O}stock.chk
    in_flash "$CUR" && return 0
    CUR=$W/cur
    last=                                       # see remember
    [ -f "$W/active" ] && read -r last < "$W/active"
    for d in "$NAME" "$last" "$P"/*; do         # every pack tried reads 7 MB of flash
        d=${d##*/}
        [ "$d" != unit ] && [ "$d" != stock ] && pack_ok "$d" && cp "$P/$d/patched.bin" "$CUR" || continue
        if in_flash "$CUR"; then ACTIVE=$d; return 0; fi
    done
    ACTIVE="written by an earlier run, its pack is not on the stick or damaged"
    for CUR in "$W/next.bin" "$W/next2.bin" "$W/last.bin"; do
        [ -f "$CUR" ] && in_flash "$CUR" && return 0
    done
    return 1
}

# The name of the pack written last, so that find_active tries it first. Only saves time: the flash is compared as for any other pack, and
# if the file cannot be written, nothing else changes.
remember() {
    ( echo "$NAME" > "$W/active" ) 2>/dev/null
    sync 2>/dev/null
}

# Copies of the pictures for find_active, made after the last refusal and before the first erase: last = in the flash now, next = to be
# written. At every moment one of the files is a good copy of a complete picture in the flash.
keep_pictures() {
    if [ $STATE = intact ] && [ "$ACTIVE" != stock ]; then
        same "$CUR" "$W/last.bin" || { cp "$CUR" "$W/last.bin" && same "$CUR" "$W/last.bin"; } || refuse "cannot write to $W (disk full?)"
        sync 2>/dev/null                        # last must be on the disk before next changes
        CUR=$W/last.bin                         # it may have been next.bin, which now changes
    fi
    [ $CMD = apply ] || return
    # two pairs, one after the other: if the disk is full, one of them stays good, old or new
    for f in next2 next; do
        cp "$NEW.bin" "$W/$f.bin" && cp "$NEW.chk" "$W/$f.chk" && same "$W/$f.bin" "$NEW.chk" && same "$W/$f.chk" "$NEW.bin" || {
            f=
            break
        }
    done
    [ -n "$f" ] && return
    # stock is always known from saved-, so a full disk must not stop the way back to it
    [ "$NAME" = stock ] || refuse "cannot write to $W (disk full?)"
}

main() {
    P=$1 CMD=$2 NAME=stock STATE= WRITING=
    case $CMD in
        check) OK=yes ;;
        arm|untest) OK=$3 ;;
        apply) NAME=$3 OK=$4 ;;
        *) echo "usage: flash.sh PACKS check | apply NAME yes | arm yes | untest yes"; exit 5 ;;
    esac
    [ -d "$W" ] || mkdir "$W" || { echo "REFUSED: cannot create $W"; exit 5; }
    # a lost telnet session or a closed window must not stop it half way
    trap '' HUP INT TERM PIPE
    ( set -C; : > "$LOCK" ) 2>/dev/null || {
        echo "REFUSED: already running. Wait until it has ended. Do not restart the unit because of this message."
        echo "Only if it surely no longer runs (it was killed): delete $LOCK and run this again."
        exit 5
    }
    trap 'cp "$W/report.txt" "$P/report.txt" 2>/dev/null; rm -f "$LOCK"' EXIT
    echo "== $CMD $NAME" > "$W/report.txt"

    case $NAME in ''|unit|*[!a-z0-9-]*) refuse "bad pack name" ;; esac
    [ "$OK" = yes ] || refuse "not confirmed"
    # cmp and chmod are in a flash file system (/mnt/EFS_RO) in the normal system, and the flash driver may unmount those when /dev/fs0 is
    # written. So cmp is copied to RAM before anything is written, and the copy stays until the restart: a later run has nothing else.
    # cp, cat, rm and flashit are in the boot and root images, which are in RAM.
    if [ ! -f "$LOCK.cmp.ok" ]; then
        c=$(command -v cmp) && cat "$c" > "$LOCK.cmp" && chmod 755 "$LOCK.cmp" && "$LOCK.cmp" "$c" "$LOCK.cmp" && : > "$LOCK.cmp.ok" ||
            refuse "cannot copy cmp to RAM"
    fi
    cmp() { "$LOCK.cmp" "$@"; }
    print -n '\0000\0000\0000\0000' > "$LOCK.zero4" && print -n .HDG > "$LOCK.tag" || refuse "cannot write to RAM"
    for t in cat cp rm flashit; do command -v $t > /dev/null || refuse "$t not found on this unit"; done
    originals
    say "FPGA sector: $STATE"

    if [ $STATE = intact ]; then
        if find_active; then
            rm -f "$W/writing"                  # a complete picture: that run was finished except for this
            sync 2>/dev/null                    # not in the recovery system
            say "Picture: $ACTIVE"
        elif half_written; then
            STATE=broken
            say "Picture: BROKEN, left by a run that did not finish"
        else
            STATE=
            refuse "the picture in the flash is unknown. Put the pack that was written last on the stick"
        fi
    fi
    [ $STATE = intact ] && rm -f "$W/tagtest"      # a recovery test is over
    if [ $RECOVERY != ok ]; then
        case $STATE in
            intact) refuse "the recovery system in the flash differs from the backup" ;;
            *) say "WARNING: the recovery system in the flash differs from the backup" ;;
        esac
    fi
    if [ $CMD = check ]; then
        case $STATE in
            intact) exit 0 ;;
            broken) broken "Nothing was written." ;;
            *) left "The FPGA sector is $STATE." ;;
        esac
    fi
    [ $CMD = arm ] && [ $STATE != intact ] && [ $STATE != broken ] && left "The FPGA sector is $STATE."
    if [ $CMD = apply ]; then
        new_picture
        if [ $STATE = intact ]; then
            at "$NEW.chk" "${O}fpga.chk"
            if [ $POS = $END ]; then remember; say "OK: $NAME is already in the flash."; exit 0; fi
        fi
    fi

    save
    # The end of a recovery test, used by the stick in the recovery system: BMW's system may be putting the tag back at the same time, so
    # the picture, which is complete, is never touched. Only the FPGA sector is written, with the same content BMW would write.
    if [ $CMD = untest ]; then
        [ $STATE = intact ] && { say "OK: recovery mode is off."; exit 0; }
        [ $STATE = armed ] && STATE=partial     # empty sector (an erase of our own was cut off): only the sector is missing too
        [ $STATE = partial ] && find_active || left "REFUSED: not the state of a recovery test (nothing was written)."
        disarm "$CUR" || left "FAILED: the FPGA sector could not be written back"
        say "OK: recovery mode is off. The picture was not touched."
        exit 0
    fi
    if [ $STATE = partial ] && [ $RECOVERY != ok ]; then
        # Do not write the picture: a power loss would start a recovery system that is not known. If the picture is complete, only the FPGA
        # sector is missing.
        find_active || left "REFUSED: the recovery system differs from the backup and the picture is unknown (nothing was written).
Put the stick with all packs in, also the one that was in the flash."
        say "Picture: $ACTIVE. It is complete. Writing only the FPGA sector back."
        disarm "$CUR" || left "FAILED: the FPGA sector could not be written back"
        rm -f "$W/writing"
        same "$CUR" "$NEW.chk" && { say "OK: $NAME is in the flash, recovery mode is off."; exit 0; }
        say "FAILED: $NAME was not written. The picture from before is still there. The unit starts normally."
        exit 2
    fi
    keep_pictures
    sync 2>/dev/null

    if [ $CMD = arm ] && [ $STATE = intact ]; then
        say "Do not switch off. Clearing the FPGA tag."
        mark
        say "Recovery mode is on: a restart now starts the recovery system."
        left "Recovery test: only the FPGA tag was cleared."
    fi

    if [ $STATE != armed ]; then
        [ $RECOVERY = ok ] || repair            # only "broken" comes here with a recovery system that is not known: do not start it
        say "Do not switch off, do not leave the unit alone. Erasing the FPGA sector."
        if ! arm; then
            if [ $STATE = intact ]; then
                # the picture sectors were not touched, so the FPGA sector alone brings the old state back
                at "$CUR" "${O}fpga.chk"
                [ $POS = $END ] || disarm "$CUR" && {
                    rm -f "$W/writing" "$W/tagtest"
                    say "FAILED: could not erase. The old picture is still there, the unit starts normally."
                    exit 2
                }
            elif [ $STATE = broken ]; then
                at "${O}stock.chk" "${O}fpga.chk"
                [ $POS -ge $SPLASH1 ] && repair
                in_fpga $POS || broken "FAILED: the flash cannot be compared any more"
            fi
            left "FAILED: the FPGA sector could not be erased"
        fi
        STATE=armed
    fi
    rm -f "$W/tagtest"                  # the sector is empty now: the mark of a recovery test is gone
    say "Recovery mode is on: a restart now starts the recovery system."
    [ $CMD = arm ] && left "Recovery mode is on, but the picture is broken. Write a picture now."

    # From here until a good end the picture sectors may be half written. If the file cannot be made, only a later run lacks this knowledge.
    WRITING=yes
    # In a subshell: a redirection that fails on ":" ends the shell.
    ( : > "$W/writing" ) 2>/dev/null
    sync 2>/dev/null
    # Also if the picture sectors look right already: a write that was cut off can look complete.
    say "Writing the picture."
    if ! splash "$NEW.bin" "$NEW.chk" "${O}blank"; then
        say "$NAME could not be written. Writing the original picture back."
        splash "${O}stock.bin" "${O}stock.chk" "${O}blank" || left "FAILED: the original picture could not be written either"
        disarm "${O}stock.chk" || left "FAILED: the FPGA sector could not be written back"
        original_back
    fi
    say "Writing the FPGA sector back."
    disarm "$NEW.chk" || left "FAILED: the FPGA sector could not be written back"
    rm -f "$W/writing"
    remember
    say "OK: $NAME is in the flash, recovery mode is off. Restart the unit to see it."
    exit 0
}

main "$@"
