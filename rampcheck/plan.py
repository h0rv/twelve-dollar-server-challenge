"""Print the builds and the jobs of this run for ramp.yml. Each job runs its arms in turn on one machine."""

import json

#: with the CPU this busy at 240,000 users, v5 fails near 240,000 on most machines, as it did on the box
AS_ON_THE_BOX = 92
NET = "quickack+multi+l2+pollfirst+noevent+rings"
FULL = f"gc+wait+{NET}"
BEST = f"lab:{FULL}+thp"
#: The official shape at fixed users: a 60 s ramp and a 120 s hold, scored as a whole. A climb cannot judge the order of answers,
#  because it stops at the first slow seconds, which the official score forgives when few requests are slow.
GROUPS = {
    "order": (10, ["lab:v5@250000"] + [f"{BEST}{extra}@{users}" for users in (250000, 260000, 270000) for extra in ("", "+newest")] + [f"{BEST}+newest@280000"]),
    "amount": (5, [f"{BEST}{extra}@{users}" for users in (260000, 270000) for extra in ("+newest", "+newest512", "+oldest")]),
}

jobs = [
    {
        "name": f"fixed {name} {n}",
        "order": ",".join(arms if n % 2 else arms[::-1]),
        "users": 240000, "hold": 120, "target": AS_ON_THE_BOX, "profile": 0, "climb": 0, "cap": "1750M",
    }
    for name, (machines, arms) in GROUPS.items()
    for n in range(1, machines + 1)
]
builds = sorted({"base"} | {arm.split(":")[0] for job in jobs for arm in job["order"].split(",")})
print("builds=" + json.dumps(builds))
print("jobs=" + json.dumps(jobs))
