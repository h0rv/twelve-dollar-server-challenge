#!/usr/bin/env bash
# Measure the CPU time per request of several arms, one after another on one CPU, in about 35 seconds each.
# sudo bash rampcheck/cost.sh ORDER [SHAPE]. ORDER is a comma separated list of arms as in run.sh, usually mirrored (a,b,c,c,b,a), so that
# a drift of the machine cancels out. In the quick shape, 60,000 users that think a quarter as long send as many requests as
# 240,000 users. The full shape has 240,000 users, a 60 s ramp and a 30 s hold. In quickbusy and fullbusy another process takes
# enough of the CPU to make it 97% busy in the hold.
# This compares versions. It says nothing about how many users one can hold.
set -Eeuo pipefail
trap 'echo "Failed at line $LINENO, status $?"' ERR
trap 'kill $(jobs -p) 2>/dev/null || :' EXIT
order=$1 shape=${2:-quick} burn=0 here=$(cd "$(dirname "$0")" && pwd)
case $shape in
    quick*) hold=20 load=(-n=60000 -scale=0.25 -warm=8s) ;;
    full*) hold=30 load=(-n=240000 -warm=60s) ;;
esac
echo "SETTINGS cost shape=$shape order=$order kernel=$(uname -r) cpu=$(lscpu | sed -n 's/^Model name: *//p' | head -1)"
systemctl stop apt-daily.timer apt-daily-upgrade.timer unattended-upgrades docker containerd 2>/dev/null || :
sysctl -qw kernel.io_uring_disabled=0
cp /srv/data/tokens.json /tokens.json
# The same network as in run.sh.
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
mkdir -p /srv/root/srv /srv/root/home/deploy
round=0
# The first round warms the machine up and is not counted.
for arm in "${order%%,*}" ${order//,/ }; do
    entry=/srv/entries/${arm%%:*} changes=${arm#*:} place=/srv/arms/${arm/:/-}
    extra=("TONIO_LAB=${changes//+/,}" "ENTRY_LAB=${changes//+/,}")
    if [[ $changes == *thp* ]]; then extra+=(MIMALLOC_ALLOW_LARGE_OS_PAGES=1 GLIBC_TUNABLES=glibc.malloc.hugetlb=1); fi
    # The regular Python refuses the switch that turns the GIL off, and only it has the JIT.
    gil=(-X gil=0); if [[ +${arm%%:*}+ == *+gil+* ]]; then gil=(); fi
    if [[ +$changes+ == *+jit+* ]]; then [[ ${#gil[@]} == 0 ]] || { echo "jit needs a gil build: $arm"; exit 1; }; extra+=(PYTHON_JIT=1); fi
    if [[ +$changes+ == *+mimalloc+* ]]; then extra+=(PYTHONMALLOC=mimalloc); fi
    unit=server-$round db=/srv/run/feed.db
    mkdir -p "$place" /srv/run
    python3 "$here/arm.py" "$changes" "$entry/server.py" "$place/server.py"
    rm -f "$db"{,-wal,-shm}; cp /srv/data/feed.db "$db"; chown -R deploy:deploy /srv/run /srv/arms; sync
    systemd-run --quiet --unit="$unit" --uid=deploy --gid=deploy --property=Type=exec --property=LimitNOFILE=65535 \
        --property=RootDirectory=/srv/root --property=BindPaths=/srv --property=MountAPIVFS=yes \
        --property=MemoryMax=1750M --property=MemorySwapMax=0 --property=NetworkNamespacePath=/run/netns/server \
        --property="StandardOutput=truncate:/tmp/server-$round" --property=StandardError=inherit taskset -c 0 \
        env HOME=/home/deploy JWT_SECRET=twelve-dollar-challenge HOST=0.0.0.0 PORT=3000 SQLITE_PATH="$db" OPEN_LIMIT=340000 \
        PYTHONPATH="$entry" "${extra[@]}" "$entry/.venv/bin/python" "${gil[@]}" "$place/server.py"
    for _ in {1..120}; do ip netns exec users curl -sf --max-time 1 http://10.9.200.1:3000/health >/dev/null && break; sleep 0.25; done
    if (( burn )); then systemd-run --quiet --unit="burn-$round" python3 "$here/burn.py" "$burn"; fi
    taskset -c 1 python3 "$here/cost.py" sample "/sys/fs/cgroup/system.slice/$unit.service/cpu.stat" >"/tmp/cpu-$round" & sampler=$!
    systemd-run --quiet --wait --pipe --unit="users-$round" --property=LimitNOFILE=1000000 \
        --property=NetworkNamespacePath=/run/netns/users unshare -m bash "$here/users.sh" \
        -paced "${load[@]}" -duration="${hold}s" -seed="$((100 + round / 2))" >"/tmp/users-$round" 2>&1 || echo "round $round: the load client stopped early"
    kill "$sampler" 2>/dev/null || :
    if (( burn )); then systemctl stop "burn-$round" || :; fi
    python3 "$here/cost.py" report "$arm" "$hold" "/tmp/cpu-$round" "/tmp/users-$round" | tee "/tmp/cost-$round" | if (( round )); then cat; else sed "s/^COST/WARM/"; fi
    if [[ $round == 0 && $shape == *busy ]]; then burn=$(sed -n "s/.* busy=\([0-9]*\).*/\1/p" /tmp/cost-0); burn=$((burn < 97 ? 97 - burn : 0)); echo "BURN $burn"; fi
    grep -E 'Traceback|Error|tonio: .*failed|hugetext' "/tmp/server-$round" || :
    systemctl stop "$unit" || :
    round=$((round + 1)); sleep 1
done
echo DONE
