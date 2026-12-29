#!/bin/ksh
# Start of copie_scr.sh on the stick; pc/build_stick.py puts CFW's own installer behind it.
#
# Recovery system: there is no menu, so the stick writes the original picture back and switches recovery mode off, then restarts the
# unit. Only if the flasher says that the unit is in recovery mode. The driver agrees to this before every write (app, second page).
# Result: packs/report.txt on the stick.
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
        for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do     # hard disk
            [ -d /mnt/hbuser ] && break
            sleep 2
        done
        cp "$stick/plugins/bootscreen/flash.sh" /tmp/bootscreen-flash.sh && cp "$stick/CFW/cfwtool" /tmp/bootscreen-tool || exit 1
        chmod 755 /tmp/bootscreen-tool
        ksh /tmp/bootscreen-flash.sh "$stick/packs" check < /dev/null > /dev/null 2>&1
        [ $? = 3 ] || exit 1
        ksh /tmp/bootscreen-flash.sh "$stick/packs" apply stock yes < /dev/null > /dev/null 2>&1 || exit 1
        sync 2>/dev/null
        /tmp/bootscreen-tool sysreboot
        exit 0
    }
    recovery
fi
# Normal system: CFW's installer may restart the unit. Never while the flash is being written.
[ -e /dev/shmem/bootscreen.lock ] && exit 0
