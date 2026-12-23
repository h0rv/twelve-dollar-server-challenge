#!/usr/bin/env bash
# Run arms one after another on one CPU through the official load shape: a 60 s ramp and a hold, both counted.
# sudo bash rampcheck/run.sh ORDER USERS HOLD_S TARGET DISK_MB PROFILE [CLIMB [MEMORY_CAP [FRESH]]]. ORDER is a comma separated list of arms
# BUILD:CHANGES, where build.sh made BUILD and arm.py lists CHANGES. An arm can end
# in @N to run with N users. A first round measures how busy the CPU is without help. The later rounds take enough of the CPU away
# to make it TARGET percent busy in the hold. DISK_MB limits the disk in MB/s, and 0 means no limit.
# It expects the built entries in /srv/entries and feed.db, tokens.json and load in /srv/data.
set -Eeuo pipefail
trap 'echo "Failed at line $LINENO, status $?"' ERR
trap 'kill $(jobs -p) 2>/dev/null || :' EXIT
order=$1 users=$2 hold=$3 target=$4 disk=$5 profile=$6 climb=${7:-0} cap=${8:-1750M} fresh=${9:-0} burn=0
here=$(cd "$(dirname "$0")" && pwd)
echo "SETTINGS order=$order users=$users hold=$hold target=$target disk=$disk kernel=$(uname -r) io_uring_disabled=$(cat /proc/sys/kernel/io_uring_disabled) cpu=$(lscpu | sed -n 's/^Model name: *//p' | head -1) threads_per_core=$(lscpu | sed -n 's/^Thread(s) per core: *//p')"
systemctl stop apt-daily.timer apt-daily-upgrade.timer unattended-upgrades docker containerd 2>/dev/null || :
sysctl -qw kernel.io_uring_disabled=0
cp /srv/data/tokens.json /tokens.json
# The server and the users talk over a virtual cable. Packets for the server are handled on its own CPU, as on a box
# with one CPU.
# Linux sizes the table of open connections by memory, one bucket per 128 KB: 16,384 on the box, and many more here. With
# 300,000 connections each packet then searches a chain of about 18, so the server gets a table of the box's size.
sysctl -qw net.ipv4.tcp_child_ehash_entries=16384; ip netns add server
sysctl -qw net.ipv4.tcp_child_ehash_entries=0; ip netns add users
echo "TABLE server=$(ip netns exec server cat /proc/sys/net/ipv4/tcp_ehash_entries) users=$(ip netns exec users cat /proc/sys/net/ipv4/tcp_ehash_entries)"
ip link add s0 netns server type veth peer name u0 netns users
ip -n server addr add 10.9.200.1/16 dev s0; ip -n server link set s0 up; ip -n server link set lo up
for i in $(seq 1 130); do ip -n users addr add "10.9.0.$i/16" dev u0; done
ip -n users link set u0 up; ip -n users link set lo up
ip netns exec server bash -c 'echo 1 >/sys/class/net/s0/queues/rx-0/rps_cpus'
ip netns exec users bash -c 'echo e >/sys/class/net/u0/queues/rx-0/rps_cpus; echo "1024 65535" >/proc/sys/net/ipv4/ip_local_port_range'
limits=()
if (( disk )); then
    for side in Read Write; do limits+=("--property=IO${side}BandwidthMax=/srv ${disk}M" "--property=IO${side}IOPSMax=/srv 16000"); done
fi
mkdir -p /srv/root/srv /srv/root/home/deploy
round=0
if (( climb )); then climb_limit=400000; fi
all_users=$users
for item in base:v5 ${order//,/ }; do
    arm=${item%@*} users=$all_users; if [[ $item == *@* ]]; then users=${item#*@}; fi
    entry=/srv/entries/${arm%%:*} changes=${arm#*:} place=/srv/arms/${arm/:/-}
    extra=("TONIO_LAB=${changes//+/,}" "ENTRY_LAB=${changes//+/,}"); if [[ $changes == *thp* ]]; then extra+=(MIMALLOC_ALLOW_LARGE_OS_PAGES=1 GLIBC_TUNABLES=glibc.malloc.hugetlb=1); fi
    # The regular Python refuses the switch that turns the GIL off, and only it has the JIT.
    gil=(-X gil=0); if [[ +${arm%%:*}+ == *+gil+* ]]; then gil=(); fi
    if [[ +$changes+ == *+jit+* ]]; then [[ ${#gil[@]} == 0 ]] || { echo "jit needs a gil build: $arm"; exit 1; }; extra+=(PYTHON_JIT=1); fi
    if [[ +$changes+ == *+mimalloc+* ]]; then extra+=(PYTHONMALLOC=mimalloc); fi
    round=$((round + 1)); unit=server-$round; db=/srv/run/feed.db
    mkdir -p "$place" /srv/run
    python3 "$here/arm.py" "$changes" "$entry/server.py" "$place/server.py"
    rm -f "$db"{,-wal,-shm}; cp /srv/data/feed.db "$db"; chown -R deploy:deploy /srv/run /srv/arms; sync
    systemd-run --quiet --unit="$unit" --uid=deploy --gid=deploy --property=Type=exec --property=LimitNOFILE=65535 \
        --property=RootDirectory=/srv/root --property=BindPaths=/srv --property=MountAPIVFS=yes \
        "${limits[@]}" --property=MemoryMax="$cap" --property=MemorySwapMax=0 --property=NetworkNamespacePath=/run/netns/server \
        --property="StandardOutput=truncate:/tmp/server-$round" --property=StandardError=inherit taskset -c 0 \
        env HOME=/home/deploy JWT_SECRET=twelve-dollar-challenge HOST=0.0.0.0 PORT=3000 SQLITE_PATH="$db" OPEN_LIMIT="${climb_limit:-340000}" \
        PYTHONPATH="$entry" "${extra[@]}" "$entry/.venv/bin/python" "${gil[@]}" "$place/server.py"
    for _ in {1..120}; do ip netns exec users curl -sf --max-time 1 http://10.9.200.1:3000/health >/dev/null && break; sleep 0.5; done
    if (( burn )); then systemd-run --quiet --unit="burn-$round" python3 "$here/burn.py" "$burn"; fi
    python3 "$here/busy.py" >"/tmp/busy-$round" & busy=$!
    python3 "$here/memory.py" "/sys/fs/cgroup/system.slice/$unit.service/memory.stat" >"/tmp/memory-$round" & memory=$!
    kinds=
    if [[ $fresh != 0 ]]; then
        # The kinds of kernel memory that take the most, in MB, and the sockets of the server by state.
        (while sleep 40; do
            echo "slab $(awk 'NR > 2 {printf "%d %s\n", $3 * $4 / 1048576, $1}' /proc/slabinfo | sort -rn | head -12 | awk '{printf "%s=%d ", $2, $1}')"
            echo "sockets $(ip netns exec server grep '^TCP:' /proc/net/sockstat)"
        done) >"/tmp/kinds-$round" 2>&1 & kinds=$!
    fi
    if (( profile && round > 1 )); then
        for at in 48 85; do
            (sleep "$at"; taskset -c 1 perf record -q -g -C 0 -F 1999 -e cpu-clock -o "/tmp/perf-$round-$at" -- sleep 10 >/dev/null 2>&1) &
        done
    fi
    # FRESH is the share of requests that end their connection.
    shape=(-paced -n="$users" -warm=60s -duration="${hold}s" -fresh="$fresh")
    if (( round == 1 )); then shape=(-paced -n="$users" -warm=60s -duration=60s); fi
    # A climb adds 4,000 users per second, as the 240,000 user test does, until the server falls behind.
    if (( climb && round > 1 )); then shape=(-paced -n="$climb" -warm="$((climb / 4000))s" -duration=30s -break=500); fi
    systemd-run --quiet --wait --pipe --unit="users-$round" --property=LimitNOFILE=1000000 \
        --property=NetworkNamespacePath=/run/netns/users unshare -m bash "$here/users.sh" "${shape[@]}" -seed="$((100 + round))" \
        >"/tmp/users-$round" 2>&1 || echo "round $round: the load client stopped early"
    kill "$busy" "$memory" ${kinds:+"$kinds"} 2>/dev/null || :
    if [[ $fresh != 0 ]]; then sed "s/^/KERNEL round=$round arm=$item /" "/tmp/kinds-$round"; fi
    sed "s/^/MEMORY round=$round arm=$item /" "/tmp/memory-$round"
    pid=$(systemctl show -p MainPID --value "$unit")
    sed -n "s/^tick s=\([^ ]*\) users=\([^ ]*\) open=[^ ]* rps=\([^ ]*\) errors=\([^ ]*\) p95=\([^ ]*\) p99=\([^ ]*\).* at=\([0-9]*\).*/TICK $round $item s=\1 users=\2 rps=\3 errors=\4 p95=\5 p99=\6 at=\7/p" "/tmp/users-$round"
    if (( pid == 0 )); then
        echo "DEAD round=$round arm=$item $(systemctl show -p Result -p ExecMainStatus "$unit" | tr '\n' ' ') $(dmesg | grep -iE 'out of memory|oom-kill' | tail -1 | cut -c1-200)"
        tail -5 "/tmp/server-$round"; if (( burn )); then systemctl stop "burn-$round" || :; fi; systemctl reset-failed "$unit" || :; sleep 5
        continue
    fi
    echo "BREAKS round=$round arm=$item burn=$burn $(grep '^BREAK ' "/tmp/users-$round" || :)"
    echo "MEM round=$round arm=$arm $(awk '/^(Rss|Anonymous|AnonHugePages):/{printf "%s%dMB ", $1, $2 / 1024}' "/proc/$pid/smaps_rollup" 2>/dev/null || :) $(grep -E '^(sock|slab|kernel) ' "/sys/fs/cgroup/system.slice/$unit.service/memory.stat" | awk '{printf "%s:%dMB ", $1, $2 / 1048576}')"
    grep 'opened ring' "/tmp/server-$round" | sed "s/^/RING round=$round /" || :
    used=$(awk '/^usage_usec/{print $2}' "/sys/fs/cgroup/system.slice/$unit.service/cpu.stat")
    peak=$(cat "/sys/fs/cgroup/system.slice/$unit.service/memory.peak")
    whole=$(grep '^WHOLE ' "/tmp/users-$round" || echo "COLLAPSED $(grep -m1 '^panic' "/tmp/users-$round" || :)")
    n=$(sed -n 's/.*requests=\([0-9]*\).*/\1/p' <<<"$whole")
    echo "RESULT round=$round arm=$item burn=$burn us_per_request=$(awk -v u="$used" -v n="${n:-0}" 'BEGIN{printf "%.1f", n ? u / n : 0}') peak_mb=$((peak >> 20)) rings=$(grep -c 'opened ring' "/tmp/server-$round" || :) $whole $(grep -oE 'cores=[0-9.]+' "/tmp/users-$round" || :) $(grep -oE 'lag_p99_us=[0-9]+' "/tmp/users-$round" | tail -1)"
    echo "BUSY round=$round arm=$item per 2 s: $(sed 's/busy=\([0-9]*\).*/\1/' "/tmp/busy-$round" | tr '\n' ' ')"
    echo "DISK round=$round arm=$arm $(tr '\n' ' ' <"/sys/fs/cgroup/system.slice/$unit.service/io.stat") $(grep '^full' "/sys/fs/cgroup/system.slice/$unit.service/io.pressure")"
    echo "STEAL round=$round arm=$arm highest: $(sed 's/.*steal=//' "/tmp/busy-$round" | sort -n | tail -1)"
    grep -E 'Traceback|tonio: .*failed' "/tmp/server-$round" || :
    if (( burn )); then systemctl stop "burn-$round" || :; fi
    systemctl stop "$unit" || :
    if (( round == 1 )); then
        alone=$(tail -n 14 /tmp/busy-1 | head -n 11 | sed 's/busy=\([0-9]*\).*/\1/' | awk '{s += $1} END {printf "%d", s / NR}')
        burn=$(( target > alone ? target - alone : 0 ))
        echo "CALIBRATED alone=$alone target=$target burn=$burn"
    fi
    if (( profile && round > 1 )); then
        for at in 48 85; do
            echo "PROFILE round=$round from=${at}s"
            data=/tmp/perf-$round-$at
            for keys in comm,dso dso,symbol; do
                perf report -i "$data" --stdio --no-children -s "$keys" -g none --percent-limit 0.05 2>/dev/null | grep -E '^ +[0-9]' | sed -E "s/^ +/PROF self $keys /; s/ +/ /g" || :
            done
            perf report -i "$data" --stdio --children -s symbol -g none --percent-limit 0.3 2>/dev/null | grep -E '^ +[0-9]' | sed -E "s/^ +/PROF children /; s/ +/ /g" || :
        done
    fi
    sleep 5
done
echo DONE
