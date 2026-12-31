// macOS stdio adapter. No Python interpreter in the per-connection process.
// One private Unix listener per account, home and installation. Only the negotiated
// protocol tag survives between requests. Never retry after sending a request.
#include <CommonCrypto/CommonDigest.h>
#include <errno.h>
#include <fcntl.h>
#include <libproc.h>
#include <signal.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

static char program[PROC_PIDPATHINFO_MAXSIZE];
static struct sockaddr_un endpoint;
static int listener = -1;

static int peer(int fd) {
    uid_t uid;
    gid_t gid;
    pid_t pid = 0;
    socklen_t size = sizeof pid;
    char image[PROC_PIDPATHINFO_MAXSIZE];
    if (getpeereid(fd, &uid, &gid) || uid != geteuid() ||
        getsockopt(fd, SOL_LOCAL, LOCAL_PEERPID, &pid, &size) ||
        pid <= 0 || proc_pidpath(pid, image, sizeof image) <= 0 ||
        strcmp(program, image)) return -1;
    return pid;
}

// Determine scope from the kernel, never from the request or the worker's cwd.
static PyObject *peer_directory(PyObject *self, PyObject *arg) {
    int fd = (int)PyLong_AsLong(arg);
    if (PyErr_Occurred()) return NULL;
    pid_t pid = peer(fd);
    struct proc_vnodepathinfo info;
    if (pid <= 0 || proc_pidinfo(pid, PROC_PIDVNODEPATHINFO, 0, &info, sizeof info) != sizeof info ||
        info.pvi_cdir.vip_path[0] != '/') Py_RETURN_NONE;
    return PyUnicode_DecodeFSDefault(info.pvi_cdir.vip_path);
}

static PyMethodDef methods[] = {
    {"directory", peer_directory, METH_O, NULL}, {NULL}
};
static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT, "_local_peer", NULL, -1, methods
};
static PyObject *peer_module(void) {
    PyObject *m = PyModule_Create(&module);
    if (m) PyModule_AddIntConstant(m, "listener", listener);
    return m;
}

static int prepare_endpoint(void) {
    const char *home = getenv("HOME");
    if (!home || home[0] != '/' || proc_pidpath(getpid(), program, sizeof program) <= 0) return -1;
    struct stat st;
    if (stat(program, &st)) return -1;
    char key[sizeof program + PATH_MAX + 128];
    int n = snprintf(key, sizeof key, "%llu:%llu:%s\n%s", (unsigned long long)st.st_dev,
                     (unsigned long long)st.st_ino, program, home);
    if (n < 0 || n >= sizeof key) return -1;
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(key, (CC_LONG)n, digest);
    char dir[80];
    snprintf(dir, sizeof dir, "/private/tmp/sjd-%u-", geteuid());
    for (int i = 0; i < 16; i++) sprintf(dir + strlen(dir), "%02x", digest[i]);
    umask(0077);
    if (mkdir(dir, 0700) && errno != EEXIST) return -1;
    int lock = open(dir, O_RDONLY | O_DIRECTORY | O_NOFOLLOW);
    if (lock < 0) return -1;
    if (fstat(lock, &st) || st.st_uid != geteuid() || (st.st_mode & 077)) {
        close(lock);
        return -1;
    }
    endpoint.sun_family = AF_UNIX;
    endpoint.sun_len = sizeof endpoint;
    snprintf(endpoint.sun_path, sizeof endpoint.sun_path, "%s/rpc", dir);
    return lock;
}

static int dial(void) {
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) return -2;
    if (connect(fd, (struct sockaddr *)&endpoint, sizeof endpoint)) {
        int missing = errno == ENOENT || errno == ECONNREFUSED;
        close(fd);
        return missing ? -1 : -2;
    }
    if (peer(fd) > 0) return fd;
    close(fd);
    return -2;  // Never replace an active or unverifiable listener.
}

static int start_worker(int lock) {
    // Called before Python initialization. Child shares the startup lock until listen().
    pid_t pid = fork();
    if (pid < 0) return -1;
    if (pid == 0) {
        if (setsid() < 0 || chdir("/")) _exit(1);
        int nullfd = open("/dev/null", O_RDWR);
        if (nullfd < 0) _exit(1);
        for (int i=0; i<3; ++i) if (dup2(nullfd, i) < 0) _exit(1);
        if (dup2(lock, 3) < 0) _exit(1);
        for (int i = 4, end = getdtablesize(); i < end; ++i) close(i);
        listener = socket(AF_UNIX, SOCK_STREAM, 0);
        unlink(endpoint.sun_path);
        if (listener < 0 || bind(listener, (struct sockaddr *)&endpoint, sizeof endpoint)
            || listen(listener, 128)) _exit(1);
        close(3);
        signal(SIGCHLD, SIG_DFL);
        return 0;
    }
    return 1;
}

static int channel(int *lock) {
    int fd = dial();
    if (fd != -1) return fd;
    // A new open file description is required after fork for flock to serialize launch.
    if (flock(*lock, LOCK_EX)) return -1;
    fd = dial();
    if (fd != -1) {
        flock(*lock, LOCK_UN);
        return fd;
    }
    int result = start_worker(*lock);
    if (result <= 0) return result;
    close(*lock);
    *lock = prepare_endpoint();
    if (*lock < 0 || flock(*lock, LOCK_EX)) return -1;
    fd = dial();
    flock(*lock, LOCK_UN);
    return fd;
}

static int send_bytes(int fd, const char *buf, size_t n) {
    while (n) {
        ssize_t wrote = write(fd, buf, n);
        if (wrote < 0 && errno == EINTR) continue;
        if (wrote <= 0) return -1;
        buf += wrote;
        n -= wrote;
    }
    return 0;
}

static int relay(void) {
    int lock = prepare_endpoint();
    if (lock < 0) return -1;
    signal(SIGCHLD, SIG_IGN);
    signal(SIGPIPE, SIG_IGN);
    char version = 0;
    static char line[256 * 1024 + 1];
    for (;;) {
        size_t n = 1;
        int c;
        while ((c = getc(stdin)) != EOF) {
            if (n == sizeof line) return 0;
            line[n++] = (char)c;
            if (c == '\n') break;
        }
        if (n == 1) return 0;
        int fd = -1;
        for (int attempt=0; attempt<2; ++attempt) {
            fd = channel(&lock);
            if (listener >= 0) return 1;
            if (fd < 0) return -1;
            char ready;
            struct timeval timeout = {15, 0};
            setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout);
            if (read(fd, &ready, 1) == 1 && ready == '+') {
                timeout.tv_sec = 0;
                setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout);
                break;
            }
            close(fd);
            fd = -1;
        }
        line[0] = version;
        if (fd < 0 || send_bytes(fd, line, n) || shutdown(fd, SHUT_WR) ||
            read(fd, &version, 1) != 1) return -1;
        char buf[16384];
        ssize_t count;
        while ((count = read(fd, buf, sizeof buf)) > 0)
            if (send_bytes(STDOUT_FILENO, buf, count)) return -1;
        close(fd);
        if (count < 0) return -1;
    }
}
