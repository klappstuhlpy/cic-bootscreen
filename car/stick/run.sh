#!/bin/ksh
# Started by the menu (car/menu) as a process of its own, from RAM. Runs flash.sh and leaves its output and its end in RAM for the menu:
#   RUN <pid> <command> <name>      first line
#   BEFORE <code>                   danger left by the runs before: 0 none, else 3, 4, 5 or 255 (no result), see danger() in pages.h
#   ...                             output of flash.sh
#   END <exit code>                 last line. Without it the end is not known.
# The file is gone after a restart, like the lock of flash.sh.
#
#   run.sh PACKS check | apply NAME yes | arm yes
STATE=/dev/shmem/bootscreen.state

main() {
    # The test overrides of flash.sh must never come in from outside on a unit.
    unset BOOT_DEV BOOT_WORK BOOT_LOCK BOOT_TOOLS
    trap '' HUP INT TERM PIPE
    # Looking at the file of the run before and starting a new one must not be done by two at the same time.
    mine=
    for try in 1 2 3 4 5; do
        ( set -C; echo $$ > $STATE.lock ) 2>/dev/null && mine=yes && break
        read -r pid < $STATE.lock && { kill -0 "$pid" || rm -f $STATE.lock; }       # killed in that moment
        sleep 1
    done 2>/dev/null
    [ -n "$mine" ] || exit 1
    before= pid= old= last=
    if [ -f $STATE ]; then
        while read -r a b c; do
            case $a in RUN) pid=${pid:-$b} ;; BEFORE) old=${old:-$b} ;; esac
            last="$a $b$c"
        done < $STATE
        [ -z "$a" ] || last=                    # cut off
        case $last in
            "END 0"|"END 1"|"END 2") before=0 ;;
            "END 3"|"END 4") before=${last#END } ;;
            "END 5") before=$old; [ "${old:-0}" = 0 ] && before=5 ;;    # refused: what was wrong before still is
            "END "*) before=255 ;;
            *) kill -0 "$pid" 2>/dev/null && { rm -f $STATE.lock; exit 1; }     # still running: do not touch its file
               before=255 ;;
        esac
    fi
    exec < /dev/null > $STATE 2>&1
    name=stock
    [ "$2" = apply ] && name=$3
    echo "RUN $$ $2 $name
BEFORE ${before:-0}"
    rm -f $STATE.lock
    /bin/ksh "${0%/*}/bootscreen-flash.sh" "$@"
    echo "END $?"
    exit 0
}
main "$@"
