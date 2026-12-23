"""Print how busy CPU 0 was in every two seconds, with the share of steal."""

import os
import time

os.sched_setaffinity(0, {1})


def read() -> list[int]:
    with open("/proc/stat") as file:
        return [int(x) for x in file.read().splitlines()[1].split()[1:9]]


old = read()
while True:
    time.sleep(2)
    new = read()
    spent = [b - a for a, b in zip(old, new)]
    total = sum(spent) or 1
    print(f"busy={100 * (total - spent[3] - spent[4]) / total:.0f} softirq={100 * spent[6] / total:.0f} steal={100 * spent[7] / total:.0f}", flush=True)
    old = new
