"""Print the builds and the jobs of this run for ramp.yml. Each job runs its arms in turn on one machine."""

import json

#: with the CPU this busy at 240,000 users, v5 fails near 240,000 on most machines, as it did on the box
AS_ON_THE_BOX = 92
NET = "quickack+multi+l2+pollfirst+noevent+rings"
#: name: (memory cap, machines, arms). Without a cap a climb ends when the CPU runs out, and the log shows the memory on the way.
GROUPS = {
    "cpu": ("infinity", 8, ["lab:v5", "lab:gc+wait", f"lab:gc+wait+{NET}", f"lab:gc+wait+{NET}+thp"]),
    "buffers": ("infinity", 4, ["lab:v5", f"lab:gc+wait+{NET}", f"lab:gc+wait+{NET}+rcvbuf", f"lab:gc+wait+{NET}+newest"]),
    "capped": ("1750M", 4, ["lab:v5", f"lab:gc+wait+{NET}"]),
}

jobs = [
    {
        "name": f"climb {name} {n}",
        "order": ",".join(arms + arms[::-1] + arms),
        "users": 240000, "hold": 60, "target": AS_ON_THE_BOX, "profile": 0, "climb": 340000, "cap": cap,
    }
    for name, (cap, machines, arms) in GROUPS.items()
    for n in range(1, machines + 1)
]
builds = sorted({"base"} | {arm.split(":")[0] for job in jobs for arm in job["order"].split(",")})
print("builds=" + json.dumps(builds))
print("jobs=" + json.dumps(jobs))
