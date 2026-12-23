"""Print the builds and the jobs of this run for ramp.yml. Each job runs its arms in turn on one machine."""

import json

#: with the CPU this busy at 240,000 users, v5 fails near 240,000 on most machines, as it did on the box
AS_ON_THE_BOX = 92
NET = "quickack+multi+l2+pollfirst+noevent+rings"
FULL = f"gc+wait+{NET}"
BEST = f"lab:{FULL}+thp"
#: The official shape at fixed users: a 60 s ramp and a 120 s hold, scored as a whole. A climb cannot judge the order of answers,
#  because it stops at the first slow seconds, which the official score forgives when few requests are slow.
ALL = f"lab+train2:{FULL}+thp+vfs"
WIDE = f"lab+train2:gc+wait2+{NET}+thp+vfs"
#: v5 held 230,000 users on the box and failed at 240,000. The right target gives the same result here.
TARGETS = (95, 97, 99)
MACHINES = 5
ORDER = ["lab:v5@230000", "lab:v5@240000"] + [f"{BEST}+newest@{users}" for users in (240000, 250000, 260000, 270000, 280000)]

jobs = [
    {
        "name": f"fixed target {target} {n}",
        "order": ",".join(ORDER if n % 2 else ORDER[::-1]),
        "users": 240000, "hold": 120, "target": target, "profile": 0, "climb": 0, "cap": "1750M",
    }
    for target in TARGETS
    for n in range(1, MACHINES + 1)
]
builds = sorted({"base"} | {arm.split(":")[0] for job in jobs for arm in job["order"].split(",")})
print("builds=" + json.dumps(builds))
print("jobs=" + json.dumps(jobs))
