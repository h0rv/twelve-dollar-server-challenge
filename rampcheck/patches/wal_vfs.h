/* Two additions to SQLite through its public extension points. Neither changes what reaches the files or its order.
 *
 * WAL writes. SQLite writes each frame of a commit with two calls, the 24 byte frame header and then the page. The VFS
 * "wal-batch" sits on unix-excl and collects the frames of a commit, so one pwrite writes all of them. It writes them
 * before the commit's last write returns, and SQLite updates the wal-index only after that, so no reader can find a frame
 * that is not in the file. The idea comes from c-iouring-pavlyhalim and fsharp-uring-delneg.
 *
 * Page cache. At each commit SQLite tells the cache to drop pages past the end of the file. The default cache keeps the
 * largest page number it ever held, and a page split parks a page at the number of the lock page for a moment. After that
 * it scans its whole table at every commit and finds nothing. The wrapper skips the scan when no such page can exist. The
 * finding and the rule come from c-iouring-pavlyhalim. */
#include <stdlib.h>
#include <string.h>

enum { FRAME_HEADER = 24, HELD_MAX = 0x1ffff /* the unix VFS writes at most 17 bits of length per call */ };

typedef struct {
    sqlite3_file base;
    sqlite3_file *real;
    unsigned char *held;
    int length, commit;
    sqlite3_int64 start, end;
} WalFile;

static sqlite3_vfs *plain_vfs;

static int wal_flush(WalFile *w) {
    int n = w->length;
    w->length = 0;
    return n ? w->real->pMethods->xWrite(w->real, w->held, n, w->start) : SQLITE_OK;
}

static int wal_write(sqlite3_file *file, const void *data, int n, sqlite3_int64 at) {
    WalFile *w = (WalFile *)file;
    int follows = at == w->end;
    w->end = at + n;
    if (!follows || w->length + n > HELD_MAX) {
        int rc = wal_flush(w);
        if (rc) return rc;
    }
    if (!follows || n > HELD_MAX) {
        w->commit = 0;
        return w->real->pMethods->xWrite(w->real, data, n, at);
    }
    if (!w->length) w->start = at;
    memcpy(w->held + w->length, data, (size_t)n);
    w->length += n;
    if (n == FRAME_HEADER) {
        /* Bytes 4 to 7 hold the database size in a commit's last frame, and zero in the others. */
        const unsigned char *h = data;
        w->commit = (h[4] | h[5] | h[6] | h[7]) != 0;
        return SQLITE_OK;
    }
    if (!w->commit) return SQLITE_OK;
    w->commit = 0;
    return wal_flush(w);
}

#define PASS(name, params, args)                      \
    static int wal_##name params {                    \
        WalFile *w = (WalFile *)file;                 \
        int rc = wal_flush(w);                        \
        return rc ? rc : w->real->pMethods->name args; \
    }
PASS(xRead, (sqlite3_file *file, void *p, int n, sqlite3_int64 at), (w->real, p, n, at))
PASS(xTruncate, (sqlite3_file *file, sqlite3_int64 size), (w->real, size))
PASS(xSync, (sqlite3_file *file, int flags), (w->real, flags))
PASS(xFileSize, (sqlite3_file *file, sqlite3_int64 *size), (w->real, size))
PASS(xLock, (sqlite3_file *file, int level), (w->real, level))
PASS(xUnlock, (sqlite3_file *file, int level), (w->real, level))
PASS(xCheckReservedLock, (sqlite3_file *file, int *out), (w->real, out))
PASS(xFileControl, (sqlite3_file *file, int op, void *arg), (w->real, op, arg))

static int wal_sector(sqlite3_file *file) { return ((WalFile *)file)->real->pMethods->xSectorSize(((WalFile *)file)->real); }
static int wal_traits(sqlite3_file *file) {
    return ((WalFile *)file)->real->pMethods->xDeviceCharacteristics(((WalFile *)file)->real);
}
static int wal_close(sqlite3_file *file) {
    WalFile *w = (WalFile *)file;
    int rc = wal_flush(w), closed = w->real->pMethods->xClose(w->real);
    sqlite3_free(w->held);
    return rc ? rc : closed;
}

/* Version 1 is enough, because SQLite uses shared memory and mmap only on the database file. */
static const sqlite3_io_methods wal_methods = {
    1, wal_close, wal_xRead, wal_write, wal_xTruncate, wal_xSync, wal_xFileSize, wal_xLock, wal_xUnlock,
    wal_xCheckReservedLock, wal_xFileControl, wal_sector, wal_traits, 0, 0, 0, 0, 0, 0,
};

static int batch_open(sqlite3_vfs *vfs, sqlite3_filename name, sqlite3_file *file, int flags, int *out) {
    (void)vfs;
    if (!(flags & SQLITE_OPEN_WAL)) return plain_vfs->xOpen(plain_vfs, name, file, flags, out);
    WalFile *w = (WalFile *)file;
    memset(w, 0, sizeof *w);
    if (!(w->held = sqlite3_malloc(HELD_MAX))) return SQLITE_NOMEM;
    w->end = -1;
    w->real = (sqlite3_file *)(w + 1);
    int rc = plain_vfs->xOpen(plain_vfs, name, w->real, flags, out);
    if (!w->real->pMethods) sqlite3_free(w->held);
    else w->base.pMethods = &wal_methods;
    return rc;
}

typedef struct {
    sqlite3_pcache *real;
    unsigned largest, lock_page, parked;
} Cache;

static sqlite3_pcache_methods2 plain_cache;
#define CACHE ((Cache *)p)

static int cache_init(void *arg) { (void)arg; return plain_cache.xInit(plain_cache.pArg); }
static void cache_shutdown(void *arg) { (void)arg; plain_cache.xShutdown(plain_cache.pArg); }
static sqlite3_pcache *cache_create(int page, int extra, int purgeable) {
    Cache *c = sqlite3_malloc(sizeof *c);
    if (!c) return NULL;
    *c = (Cache){plain_cache.xCreate(page, extra, purgeable), 0, 0x40000000u / (unsigned)page + 1, 0};
    if (c->real) return (sqlite3_pcache *)c;
    sqlite3_free(c);
    return NULL;
}
static void cache_entered(Cache *c, unsigned key) {
    if (key == c->lock_page) c->parked++;
    else if (key > c->largest) c->largest = key;
}
static sqlite3_pcache_page *cache_fetch(sqlite3_pcache *p, unsigned key, int create) {
    sqlite3_pcache_page *page = plain_cache.xFetch(CACHE->real, key, create);
    if (page && create) cache_entered(CACHE, key);
    return page;
}
static void cache_rekey(sqlite3_pcache *p, sqlite3_pcache_page *page, unsigned from, unsigned to) {
    plain_cache.xRekey(CACHE->real, page, from, to);
    if (from == CACHE->lock_page && CACHE->parked) CACHE->parked--;
    cache_entered(CACHE, to);
}
static void cache_truncate(sqlite3_pcache *p, unsigned limit) {
    if (!CACHE->parked && CACHE->largest < limit) return;
    plain_cache.xTruncate(CACHE->real, limit);
    if (limit && CACHE->largest >= limit) CACHE->largest = limit - 1;
    if (CACHE->lock_page >= limit) CACHE->parked = 0;
}
static void cache_size(sqlite3_pcache *p, int n) { plain_cache.xCachesize(CACHE->real, n); }
static int cache_count(sqlite3_pcache *p) { return plain_cache.xPagecount(CACHE->real); }
static void cache_unpin(sqlite3_pcache *p, sqlite3_pcache_page *page, int drop) { plain_cache.xUnpin(CACHE->real, page, drop); }
static void cache_shrink(sqlite3_pcache *p) { plain_cache.xShrink(CACHE->real); }
static void cache_destroy(sqlite3_pcache *p) { plain_cache.xDestroy(CACHE->real); sqlite3_free(p); }

/* Call once, before SQLite is used. */
static int install_extensions(void) {
    static sqlite3_vfs batch;
    static sqlite3_pcache_methods2 cache;
    if (sqlite3_config(SQLITE_CONFIG_GETPCACHE2, &plain_cache)) return -1;
    cache = plain_cache;
    cache.pArg = NULL;
    cache.xInit = cache_init;
    cache.xShutdown = cache_shutdown;
    cache.xCreate = cache_create;
    cache.xCachesize = cache_size;
    cache.xPagecount = cache_count;
    cache.xFetch = cache_fetch;
    cache.xUnpin = cache_unpin;
    cache.xRekey = cache_rekey;
    cache.xTruncate = cache_truncate;
    cache.xDestroy = cache_destroy;
    cache.xShrink = cache_shrink;
    const char *lab = getenv("TONIO_LAB");
    if (lab && strstr(lab, "pcache") && sqlite3_config(SQLITE_CONFIG_PCACHE2, &cache)) return -1;
    if (sqlite3_initialize()) return -1;
    if (!(plain_vfs = sqlite3_vfs_find("unix-excl"))) return -1;
    batch = *plain_vfs;
    batch.pNext = NULL;
    batch.zName = "wal-batch";
    batch.szOsFile += (int)sizeof(WalFile);
    batch.xOpen = batch_open;
    return sqlite3_vfs_register(&batch, 0) ? -1 : 0;
}
