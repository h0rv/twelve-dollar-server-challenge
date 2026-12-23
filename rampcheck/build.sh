#!/usr/bin/env bash
# sudo bash rampcheck/build.sh NAME: build the entry in /srv/entries/NAME with the changes that NAME stands for.
# Words joined by + are applied together. The entry's own files in submissions/ stay as they are.
set -Eeuo pipefail
name=$1 here=$(cd "$(dirname "$0")" && pwd) dir=/srv/entries/$1
entry=$here/../submissions/python-goroutines-iouring-v5-h0rv
id deploy >/dev/null 2>&1 || useradd -m -s /bin/bash deploy
mkdir -p /srv/entries /srv/src; cp -a "$entry" "$dir"
env=()
patched() { # LIBRARY VARIABLE URL PATCH: commit the patch on top of the pinned revision and pin the result
    local tree=/srv/src/$1 rev
    rev=$(sed -n "s/^$2_REV=//p" "$dir/build.sh")
    if [[ ! -d $tree ]]; then git clone -q "$3" "$tree"; git -C "$tree" checkout -q "$rev"; fi
    git -C "$tree" apply --index "$here/patches/$4.patch"
    git -C "$tree" -c user.name=bench -c user.email=bench@localhost commit -q -m "$4"
    sed -i "s/^$2_REV=.*/$2_REV=$(git -C "$tree" rev-parse HEAD)/" "$dir/build.sh"
    env+=("$2_GIT=file://$tree")
}
for word in ${name//+/ }; do
    case $word in
        base) ;;
        # The box would use its own CPU's instructions. The runners differ, so this uses what they all have.
        v3) env+=('RUSTFLAGS=--cfg pyo3_disable_reference_pool -C target-cpu=x86-64-v3'); sed -i 's/^flags=(-O3 /&-march=x86-64-v3 /' "$dir/build.sh"; grep -q 'march=x86-64-v3' "$dir/build.sh" ;;
        alloc) sed -i 's/maturin.build-args=--locked/maturin.build-args="--locked --features mimalloc"/' "$dir/build.sh"; grep -q 'features mimalloc' "$dir/build.sh" ;;
        train) cp /srv/data/feed.db /srv/train.db; chmod a+r /srv/train.db; cp "$here/pgo_seed.py" "$dir/pgo_train.py" ;;
        lab) # every experiment in one build, switched by TONIO_LAB when the server starts
            patched tonio TONIO https://github.com/h0rv/tonio.git rings
            patched tonio TONIO https://github.com/h0rv/tonio.git lab
            patched goroutines GOROUTINES https://github.com/h0rv/python-goroutines.git rings.goroutines
            cp "$here/patches/wal_vfs.h" "$dir/"
            sed -i -e 's/^static int module_exec(PyObject \*m) {/#include "wal_vfs.h"\n&\n    if (install_extensions()) { PyErr_SetString(PyExc_RuntimeError, "SQLite extensions"); return -1; }/' "$dir/btreedb.c"
            grep -q install_extensions "$dir/btreedb.c" ;;
        # replies that a batch gives later, and a denser connection object
        later | layout) patched goroutines GOROUTINES https://github.com/h0rv/python-goroutines.git "$word.goroutines" ;;
        train2) cp "$here/pgo_like.py" "$dir/pgo_train.py" ;;
        sym) env+=(CARGO_PROFILE_RELEASE_STRIP=false CARGO_PROFILE_RELEASE_DEBUG=1) ;;
        *) patched tonio TONIO https://github.com/h0rv/tonio.git "$word" ;;
    esac
done
chown -R deploy:deploy "$dir" /srv/src; git config --system --add safe.directory '*'
bash "$dir/install.sh" >/tmp/install.log 2>&1 || { tail -30 /tmp/install.log; exit 1; }
sudo -u deploy -H env "${env[@]}" bash "$dir/build.sh" >/tmp/build.log 2>&1 || { tail -40 /tmp/build.log; exit 1; }
tail -1 /tmp/build.log
