#!/bin/ksh
# Started by the app (bootscreen.c) as a process of its own. Runs flash.sh and leaves its output and its end in RAM for the app:
#   RUN <pid> <command> <name>      first line
#   BEFORE <code>                   danger left by the runs before: 0 none, else 3, 4, 5 or 255 (no result), see danger() in bootscreen.c
#   ...                             output of flash.sh
#   END <exit code>                 last line. Without it the end is not known.
# The file is gone after a restart, like the lock of flash.sh.
#
#   run.sh PACKS check | apply NAME yes | arm yes
STATE=/dev/shmem/bootscreen.state
INSTALLER=/dev/shmem/bootscreen.installer      # pid of the stick script (car/stick/recovery.sh)

main() {
    # The test overrides of flash.sh must never come in from outside on a unit.
    unset BOOT_DEV BOOT_WORK BOOT_LOCK BOOT_TOOLS
    trap '' HUP INT TERM PIPE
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
            *) kill -0 "$pid" 2>/dev/null && exit 1     # still running: do not touch its file
               before=255 ;;
        esac
    fi
    exec < /dev/null > $STATE 2>&1
    name=stock
    [ "$2" = apply ] && name=$3
    echo "RUN $$ $2 $name
BEFORE ${before:-0}"
    # CFW's installer may restart the unit when it is done. It writes its pid first and then looks at our file, we do it the other way
    # round. ponytail: a new process with the pid of an ended installer blocks writing until the next start.
    if [ "$2" != check ] && [ -f $INSTALLER ] && read -r pid < $INSTALLER && kill -0 "$pid" 2>/dev/null; then
        echo "REFUSED: the CFW installer is running. Try later. If it surely is not, delete $INSTALLER"
        [ "$before" = 0 ] && echo "END 1" || echo "END 5"
        exit 0
    fi
    /bin/ksh "${0%/*}/flash.sh" "$@"
    echo "END $?"
    exit 0
}
main "$@"
