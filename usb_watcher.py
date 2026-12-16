#!/usr/bin/env python3
"""Lets the QA403 go when a virtual machine takes it, and brings desktop sound back when the machine lets go.

Runs as the systemd user service qa403-usb-watch; looks four times a second for a virtual machine process
holding the device's USB node open. --seconds N stops it after N seconds.
"""
import os
import sys
import time

import backend_linux as backend

POLL_SECONDS = 0.25


def log(text):
    print(time.strftime("%H:%M:%S ") + text, flush=True)


def main(argv):
    seconds = float(argv[argv.index("--seconds") + 1]) if "--seconds" in argv else None
    started = time.monotonic()
    while seconds is None or time.monotonic() - started < seconds:
        holders = backend.vm_holders()
        released = os.path.exists(backend.RELEASE_MARK)
        if holders and not released and backend.analyzer_nodes():
            backend.release_for_vm()
            log("released for %s" % ", ".join("%s (%s)" % holder for holder in holders))
        elif not holders and released and backend.device_present():
            backend.desktop_on()
            os.remove(backend.RELEASE_MARK)
            log("virtual machine let go: desktop sound back")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main(sys.argv)
