#!/usr/bin/env bash
# bash cpython.sh DIR [bolt]: give the built entry in DIR a CPython 3.15.3 compiled here instead of uv's.
# It is the same free-threaded version, so the entry's compiled modules stay. The differences from uv's build: the profile comes from
# the server's own requests (pgo_python.py) instead of CPython's tests, the code is for newer x86 processors, and there are no
# frame pointers or stack checks. With bolt, LLVM's BOLT also orders the finished program by a second profile of the same requests.
# build.sh installs clang, lld and BOLT 20 for it, and puts this file next to pgo_python.py, arm.py, python_words.py and schema.sql. The box would use -march=native. The runners differ, so this uses what they all have.
set -Eeuo pipefail
dir=$1 bolt=${2:-} here=$(cd "$(dirname "$0")" && pwd)
version=3.15.3 sha256=56662f9aa410e0477977b21dcda5f81884e5e0083c915e7259d2f4ccde4fb1a8
prefix=$dir/.python/own work=$dir/.build/cpython
export PATH="/usr/lib/llvm-20/bin:$PATH"
mkdir -p "$work/train"; cd "$work"
curl -fsSL --retry 3 "https://www.python.org/ftp/python/$version/Python-$version.tar.xz" -o python.tar.xz
sha256sum -c <<<"$sha256  python.tar.xz"
tar -xJf python.tar.xz --strip-components=1

words=gc+python
site=$("$dir/.venv/bin/python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
if grep -q 'class Later' "$site"/goroutines/*.py; then words+=+later; fi
python3 "$here/arm.py" "$words" "$dir/server.py" "$work/train/server.py"
task="-X gil=0 $here/pgo_python.py $work/train:$dir:$site $here/schema.sql $work/train/feed.db"

options=()
if [[ $bolt == bolt ]]; then
    #: uv's own flags for the same version, without the ones for debug data. BOLT breaks the hash functions in the list.
    export BOLT_COMMON_FLAGS='-skip-funcs=_Py_trampoline_func_.*,sha256_update/.*,sha512_update/.*,PyBlake2_blake2b_compress/.*,PyBlake2_blake2s_compress/.*,update_block.*'
    export BOLT_APPLY_FLAGS="$BOLT_COMMON_FLAGS -reorder-blocks=ext-tsp -reorder-functions=cdsort -split-functions -split-strategy=cdsplit -icf=safe -inline-all -split-eh -reorder-functions-use-hot-size -peepholes=none -jump-tables=aggressive -inline-ap -indirect-call-promotion=all -dyno-stats -frame-opt=hot"
    options+=(--enable-bolt)
fi
#: OPT is CPython's default without -g, because debug data makes the last link need far more memory
env CC=clang CXX=clang++ OPT='-DNDEBUG -O3 -Wall' CFLAGS=-march=x86-64-v3 LDFLAGS="-fuse-ld=lld -Wl,-rpath,$prefix/lib" PROFILE_TASK="$task" \
    ./configure --prefix="$prefix" --disable-gil --enable-optimizations --with-lto=thin --with-tail-call-interp \
    --without-frame-pointers --disable-test-modules --without-ensurepip "${options[@]}" >configure.log
/usr/bin/time -o cost -f '%U %S %M %e' make -j"$(nproc)" >make.log 2>&1 || { tail -40 make.log; exit 1; }
#: one run for each profile
[[ $(grep -c '^trained on ' make.log) == $([[ $bolt == bolt ]] && echo 2 || echo 1) ]] || { echo "the profile is not from the server"; exit 1; }
make altinstall >install.log 2>&1 || { tail -40 install.log; exit 1; }
#: the server runs on the files of a bare Ubuntu, which may lack these
ldd "$prefix"/lib/python3.15t/lib-dynload/*.so "$prefix/bin/python3.15t" | awk '$3 ~ "^/" {print $3}' | sort -u |
    grep -vE '/(libc|libm|libdl|librt|libpthread|libgcc_s)\.so' | xargs cp -Lt "$prefix/lib"

ln -sfn "$prefix/bin/python3.15t" "$dir/.venv/bin/python"
sed -i "s#^home = .*#home = $prefix/bin#" "$dir/.venv/pyvenv.cfg"
cd "$dir"
.venv/bin/python -X gil=0 -c '
import sys, _hashlib, btreedb, goroutines, tonio.colored.net.uring
assert not sys._is_gil_enabled() and sys.base_prefix.endswith("/own"), sys.base_prefix'
read -r user system memory elapsed <"$work/cost"
find "$work" -mindepth 1 -delete
echo "CPYTHON $version ${bolt:-without bolt}: $(awk -v u="$user" -v s="$system" 'BEGIN {printf "%.0f", u + s}') CPU seconds, $elapsed s with $(nproc) CPUs, largest process $((memory / 1024)) MB"
