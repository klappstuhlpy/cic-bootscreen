#!/bin/ksh
# Started by the app (bootscreen.c) as a process of its own. Runs flash.sh and leaves its output and its end in RAM for the app:
#   RUN <pid> <command> <name>      first line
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
    if [ -f $STATE ]; then
        read -r word pid rest < $STATE
        [ "$word" = RUN ] && kill -0 "$pid" 2>/dev/null && exit 1       # still running: do not touch its file
    fi
    exec < /dev/null > $STATE 2>&1
    name=stock
    [ "$2" = apply ] && name=$3
    echo "RUN $$ $2 $name"
    /bin/ksh "${0%/*}/flash.sh" "$@"
    echo "END $?"
    exit 0
}
main "$@"
