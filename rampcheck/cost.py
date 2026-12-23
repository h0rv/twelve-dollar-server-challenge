"""Sample the CPU time of CPU 0 and of the server, and work out the time per request once every user has arrived."""

import re
import sys
import time
from pathlib import Path


def sample(stat: str) -> None:
    while True:
        spent = [int(x) for x in Path("/proc/stat").read_text().splitlines()[1].split()[1:9]]
        #: user, nice, system, irq, softirq and steal, in hundredths of a second
        busy = sum(spent) - spent[3] - spent[4]
        used = int(re.search(r"usage_usec (\d+)", Path(stat).read_text())[1])
        print(time.time(), busy * 10_000, used, spent[7] * 10_000, flush=True)
        time.sleep(0.25)


def report(arm: str, cpu: str, users: str) -> None:
    samples = [[float(x) for x in line.split()] for line in Path(cpu).read_text().splitlines() if line.count(" ") == 3]
    text = Path(users).read_text()
    ticks = [
        {key: float(value) for key, value in re.findall(r"(\w+)=(-?[\d.]+)", line)}
        for line in text.splitlines()
        if line.startswith("tick ")
    ]
    #: ticks come every two seconds, and the first and last ones of the hold are partly ramp or partly over
    held = [t for t in ticks if 3 < t["s"] <= 19]
    end = held[-1]["at"]
    #: `at` is in whole seconds, so the window is long and the same for every arm
    begin = end - 2 * len(held)
    requests = sum(t["rps"] * 2 for t in held)

    def at(when: float) -> list[float]:
        return min(samples, key=lambda s: abs(s[0] - when))

    a, b = at(begin), at(end)
    whole = (b[1] - a[1]) / (b[0] - a[0]) * 2 * len(held) / requests
    server = (b[2] - a[2]) / (b[0] - a[0]) * 2 * len(held) / requests
    steal = 100 * (b[3] - a[3]) / 1e6 / (b[0] - a[0])
    errors = re.search(r"^WHOLE .*?errors=(\d+)", text, re.M)
    p99 = max(t["p99"] for t in held)
    print(
        f"COST arm={arm} us={whole:.3f} server_us={server:.3f} busy={100 * (b[1] - a[1]) / 1e6 / (b[0] - a[0]):.1f}"
        f" rps={requests / 2 / len(held):.0f} p99_ms={p99:.1f} steal={steal:.1f} errors={errors[1] if errors else '?'}"
    )


if sys.argv[1] == "sample":
    sample(sys.argv[2])
else:
    report(*sys.argv[2:])
