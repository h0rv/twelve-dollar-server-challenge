"""Print the builds and the jobs of this run for ramp.yml. Each job runs its arms in turn on one machine."""

import json

#: with the CPU this busy at 240,000 users, v5 does what it did on the box: it holds 230,000 and fails 240,000
AS_ON_THE_BOX = 92
BASE = "lab:gc+wait"
NET = "quickack+multi+l2+pollfirst+noevent+rings"
SQL = "vfs+pcache"
#: ideas that should lower the CPU per request, measured with the whole CPU
CPU = ["quickack", "multi+l2", "multi+l1", "noevent", "pollfirst", "reno", "vfs", "pcache", NET, SQL, f"{NET}+{SQL}"]
#: ideas about what happens under pressure, measured as busy as the box was
PRESSURE = ["newest", "newest512", "oldest", "rings", "rcvbuf", NET, f"{NET}+{SQL}", f"{NET}+{SQL}+newest"]


def job(change: str, target: int) -> dict[str, str | int]:
    arm = f"{BASE}+{change}"
    return {"name": f"{change} {target}", "order": f"{BASE},{arm},{arm},{BASE}", "users": 240000, "hold": 60, "target": target, "profile": 0}


jobs = [job(change, 0) for change in CPU] + [job(change, AS_ON_THE_BOX) for change in PRESSURE]
builds = sorted({"base"} | {arm.split(":")[0] for job in jobs for arm in job["order"].split(",")})
print("builds=" + json.dumps(builds))
print("jobs=" + json.dumps(jobs))
