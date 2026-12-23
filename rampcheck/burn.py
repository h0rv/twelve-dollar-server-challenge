"""Take a fixed share of CPU 0 in short slices ahead of every normal thread, so that the core acts slower."""

import os
import sys
import time

share = int(sys.argv[1]) / 100
PERIOD = 2_000_000
os.sched_setaffinity(0, {0})
os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(10))
due = time.monotonic_ns()
while True:
    due += PERIOD
    stop = time.monotonic_ns() + int(PERIOD * share)
    while time.monotonic_ns() < stop:
        pass
    now = time.monotonic_ns()
    if due > now:
        time.sleep((due - now) / 1e9)
    else:
        due = now
