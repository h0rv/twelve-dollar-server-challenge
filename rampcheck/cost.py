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


def report(arm: str, seconds: str, cpu: str, users: str) -> None:
    samples = [[float(x) for x in line.split()] for line in Path(cpu).read_text().splitlines() if line.count(" ") == 3]
    text = Path(users).read_text()
    ticks = [
        {key: float(value) for key, value in re.findall(r"(\w+)=(-?[\d.]+)", line)}
        for line in text.splitlines()
        if line.startswith("tick ")
    ]

    def window(some: list[dict[str, float]]) -> tuple[float, float, float, float, float]:
        """CPU 0 and server microseconds per request, percent busy, percent stolen, and requests per second."""
        end = some[-1]["at"]
        #: `at` is in whole seconds and ticks are two seconds apart
        begin = end - 2 * len(some)
        a, b = (min(samples, key=lambda s: abs(s[0] - when)) for when in (begin, end))
        passed = b[0] - a[0]
        rate = sum(t["rps"] for t in some) / len(some)
        spent = [(y - x) / passed for x, y in zip(a[1:], b[1:])]
        return spent[0] / rate, spent[1] / rate, spent[0] / 1e4, spent[2] / 1e4, rate

    #: ticks come every two seconds, and the first ones of the hold are partly ramp. After the hold the client waits for late
    #  replies and then closes every connection, which keeps the server busy without requests.
    held = [t for t in ticks if 3 < t["s"] <= float(seconds)]
    hold, ramp = window(held), window([t for t in ticks if t["s"] <= 0.5][1:])
    errors = re.search(r"^WHOLE .*?errors=(\d+)", text, re.M)
    print(
        f"COST arm={arm} us={hold[0]:.3f} server_us={hold[1]:.3f} busy={hold[2]:.1f} rps={hold[4]:.0f}"
        f" p99_ms={max(t['p99'] for t in held):.1f} steal={hold[3]:.1f} errors={errors[1] if errors else '?'}"
        f" ramp_us={ramp[0]:.3f} ramp_server_us={ramp[1]:.3f} ramp_rps={ramp[4]:.0f}"
    )


if sys.argv[1] == "sample":
    sample(sys.argv[2])
else:
    report(*sys.argv[2:])
