"""Print the memory of one control group every second, in MB: held cannot be given back, file can."""

import sys
import time

while True:
    try:
        with open(sys.argv[1]) as stat:
            got = {name: int(value) >> 20 for name, value in map(str.split, stat)}
    except OSError:
        break
    held = got["anon"] + got["kernel"] + got["sock"]
    print(f"at={int(time.time())} held={held} anon={got['anon']} slab={got['slab']} sock={got['sock']} file={got['file']}", flush=True)
    time.sleep(1)
