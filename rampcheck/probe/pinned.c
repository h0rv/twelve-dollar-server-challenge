/* Does one idle connection keep the files of every connection closed after it?
 *
 * pinned IDLE MULTI: opens IDLE connections that stay silent with a receive armed on a direct descriptor, a multishot one
 * if MULTI is 1. Then it opens, uses and closes many others, and prints kernel memory. Last, it cancels the receives of
 * the idle connections, arms them again and prints kernel memory once more.
 */
#include <arpa/inet.h>
#include <liburing.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <unistd.h>

enum { TABLE = 4096, ROUNDS = 30000, BUFFERS = 256, SIZE = 256, GROUP = 7 };
enum { ACCEPT = 1, RECV, SHUT, CLOSE, CANCEL, PROVIDE };

static struct io_uring ring;
static char memory[BUFFERS][SIZE];
static struct sockaddr_in address = {.sin_family = AF_INET};
static int multi;

static void check(int ok, const char *what) {
    if (!ok) {
        perror(what);
        exit(1);
    }
}

static struct io_uring_sqe *entry(int op, int slot) {
    struct io_uring_sqe *sqe = io_uring_get_sqe(&ring);
    check(sqe != NULL, "sqe");
    memset(sqe, 0, sizeof *sqe);
    (void)op, (void)slot;
    return sqe;
}

static void tag(struct io_uring_sqe *sqe, int op, int slot) { sqe->user_data = (unsigned long long)op << 32 | (unsigned)slot; }

/* Waits for one completion of the wanted kind and returns its result. The others are ignored. */
static int wait_for(int op, int slot, unsigned *flags) {
    for (;;) {
        struct io_uring_cqe *cqe;
        int rc = io_uring_submit_and_wait(&ring, 1);
        check(rc >= 0, "enter");
        check(io_uring_peek_cqe(&ring, &cqe) == 0, "peek");
        int got = cqe->user_data >> 32, at = (int)cqe->user_data, res = cqe->res;
        unsigned f = cqe->flags;
        io_uring_cqe_seen(&ring, cqe);
        if (got == op && (slot < 0 || at == slot)) {
            if (flags) *flags = f;
            return res;
        }
    }
}

static void provide(int first, int count) {
    struct io_uring_sqe *sqe = entry(PROVIDE, 0);
    io_uring_prep_provide_buffers(sqe, memory[first], SIZE, count, GROUP, first);
    tag(sqe, PROVIDE, 0);
}

static void arm(int slot) {
    struct io_uring_sqe *sqe = entry(RECV, slot);
    io_uring_prep_recv(sqe, slot, NULL, 0, 0);
    sqe->flags = IOSQE_FIXED_FILE | IOSQE_BUFFER_SELECT;
    sqe->buf_group = GROUP;
    if (multi) sqe->ioprio = 1 << 1; /* IORING_RECV_MULTISHOT */
    tag(sqe, RECV, slot);
}

static int open_one(int listener, int *slot) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    check(fd >= 0, "socket");
    struct io_uring_sqe *sqe = entry(ACCEPT, 0);
    io_uring_prep_accept(sqe, listener, NULL, NULL, 0);
    sqe->file_index = ~0u; /* the kernel picks the slot */
    tag(sqe, ACCEPT, 0);
    check(io_uring_submit(&ring) >= 0, "submit");
    check(connect(fd, (struct sockaddr *)&address, sizeof address) == 0, "connect");
    *slot = wait_for(ACCEPT, 0, NULL);
    check(*slot >= 0, "accept");
    arm(*slot);
    check(io_uring_submit(&ring) >= 0, "submit");
    return fd;
}

static long kernel_kb(void) {
    char line[256];
    long kb = 0;
    FILE *f = fopen("/proc/meminfo", "r");
    while (fgets(line, sizeof line, f))
        if (sscanf(line, "Slab: %ld", &kb) == 1) break;
    fclose(f);
    return kb;
}

static void report(const char *when) {
    fflush(stdout);
    sleep(2);
    printf("%-34s slab=%ld MB ", when, kernel_kb() / 1024);
    fflush(stdout);
    if (system("awk '$1 ~ /^(TCP|sock_inode_cache|filp|dentry)$/ {printf \"%s=%d \", $1, $2}' /proc/slabinfo; grep ^TCP: /proc/net/sockstat")) return;
}

int main(int argc, char **argv) {
    check(argc == 3, "usage: pinned IDLE MULTI");
    int idle = atoi(argv[1]), slots[64], one = 1;
    multi = atoi(argv[2]);
    check(idle <= 64, "at most 64 idle connections");
    printf("== idle=%d multishot=%d\n", idle, multi);
    struct rlimit files = {TABLE * 2, TABLE * 2};
    check(setrlimit(RLIMIT_NOFILE, &files) == 0, "file limit");
    struct io_uring_params p = {0};
    check(io_uring_queue_init_params(512, &ring, &p) == 0, "ring");
    int *empty = malloc(TABLE * sizeof *empty);
    for (int i = 0; i < TABLE; i++) empty[i] = -1;
    check(io_uring_register_files(&ring, empty, TABLE) == 0, "table");
    provide(0, BUFFERS);
    int listener = socket(AF_INET, SOCK_STREAM, 0);
    setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    socklen_t n = sizeof address;
    check(bind(listener, (struct sockaddr *)&address, n) == 0 && listen(listener, 128) == 0, "listen");
    getsockname(listener, (struct sockaddr *)&address, &n);

    for (int i = 0; i < idle; i++) open_one(listener, &slots[i]);
    report("start");
    for (int i = 0; i < ROUNDS; i++) {
        int slot, fd = open_one(listener, &slot);
        unsigned flags;
        check(write(fd, "x", 1) == 1, "write");
        check(wait_for(RECV, slot, &flags) == 1, "recv");
        provide(flags >> 16, 1);
        /* an RST at the end leaves no TIME_WAIT behind, so what stays is the server's */
        struct linger now = {1, 0};
        setsockopt(fd, SOL_SOCKET, SO_LINGER, &now, sizeof now);
        struct io_uring_sqe *sqe = entry(SHUT, slot);
        io_uring_prep_shutdown(sqe, slot, SHUT_RDWR);
        sqe->flags = IOSQE_FIXED_FILE | IOSQE_IO_HARDLINK;
        tag(sqe, SHUT, slot);
        sqe = entry(CLOSE, slot);
        io_uring_prep_close(sqe, 0);
        sqe->file_index = slot + 1;
        tag(sqe, CLOSE, slot);
        check(wait_for(CLOSE, slot, NULL) == 0, "close");
        close(fd);
    }
    report("after 30000 closed connections");
    for (int i = 0; i < idle; i++) {
        struct io_uring_sqe *sqe = entry(CANCEL, slots[i]);
        io_uring_prep_cancel(sqe, (void *)((unsigned long long)RECV << 32 | (unsigned)slots[i]), 0);
        tag(sqe, CANCEL, slots[i]);
        int rc = wait_for(CANCEL, slots[i], NULL);
        check(rc == 0, "cancel");
        arm(slots[i]);
        check(io_uring_submit(&ring) >= 0, "submit");
    }
    report("idle receives armed again");
    return 0;
}
