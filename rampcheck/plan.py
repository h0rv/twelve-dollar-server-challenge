"""Print the builds and the jobs of this run for ramp.yml. Each job runs its arms in turn on one machine."""

import json

#: with the CPU this busy at 240,000 users, v5 fails near 240,000 on most machines, as it did on the box
AS_ON_THE_BOX = 92
NET = "quickack+multi+l2+pollfirst+noevent+rings"
FULL = f"gc+wait+{NET}"
#: name: (machines, arms). Without a memory cap a climb ends when the CPU runs out.
GROUPS = {
    "parts": (6, ["lab:v5", f"lab:{FULL}", f"lab:{NET}", f"lab:gc+{NET}"]),
    "sql": (6, ["lab:v5", f"lab:{FULL}", f"lab:{FULL}+vfs", f"lab+train2:{FULL}"]),
    "few": (4, ["lab:v5", f"lab:{FULL}", "lab:gc+wait+multi+l2+rings", "lab:gc+wait+pollfirst+noevent+rings"]),
}

jobs = [
    {
        "name": f"climb {name} {n}",
        "order": ",".join(arms + arms[::-1] + arms),
        "users": 240000, "hold": 60, "target": AS_ON_THE_BOX, "profile": 0, "climb": 340000, "cap": "infinity",
    }
    for name, (machines, arms) in GROUPS.items()
    for n in range(1, machines + 1)
] + [
    {
        "name": f"profile {n}", "order": f"lab+sym:v5,lab+sym:{FULL}",
        "users": 240000, "hold": 60, "target": 0, "profile": 1, "climb": 0, "cap": "1750M",
    }
    for n in range(1, 4)
]
builds = sorted({"base"} | {arm.split(":")[0] for job in jobs for arm in job["order"].split(",")})
print("builds=" + json.dumps(builds))
print("jobs=" + json.dumps(jobs))
