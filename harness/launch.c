// Runs one command pinned to a CPU list and records its time, CPU use and peak memory.
//
//   launch <result-file> <cpu,cpu,...> <command> [args...]
//
// Linux carries a process's peak memory across exec, so a child forked straight from the
// Python harness would report at least Python's own size. This launcher stays tiny, so the
// number belongs to the command.
#define _GNU_SOURCE
#include <errno.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static void die(const char *what) {
    fprintf(stderr, "launch: %s: %s\n", what, strerror(errno));
    exit(125);
}

static long long now_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000000LL + t.tv_nsec;
}

int main(int argc, char **argv) {
    if (argc < 4) {
        fprintf(stderr, "usage: launch <result-file> <cpu,cpu,...> <command> [args...]\n");
        return 125;
    }
    FILE *out = fopen(argv[1], "we");
    if (!out) die(argv[1]);
    cpu_set_t cpus;
    CPU_ZERO(&cpus);
    for (char *p = strtok(argv[2], ","); p; p = strtok(NULL, ",")) CPU_SET(atoi(p), &cpus);
    if (sched_setaffinity(0, sizeof cpus, &cpus) != 0) die("sched_setaffinity");

    long long start = now_ns();
    pid_t pid = fork();
    if (pid < 0) die("fork");
    if (pid == 0) {
        // If the harness kills this launcher after a timeout, the command must not keep running.
        prctl(PR_SET_PDEATHSIG, SIGKILL);
        execv(argv[3], argv + 3);
        die(argv[3]);
    }
    int status;
    struct rusage usage;
    if (wait4(pid, &status, 0, &usage) != pid) die("wait4");
    long long wall = now_ns() - start;

    fprintf(out,
            "{\"exit\": %d, \"signal\": %d, \"wall_ns\": %lld, \"user_us\": %lld, \"sys_us\": %lld, \"peak_rss_kb\": %ld}\n",
            WIFEXITED(status) ? WEXITSTATUS(status) : -1, WIFSIGNALED(status) ? WTERMSIG(status) : 0, wall,
            usage.ru_utime.tv_sec * 1000000LL + usage.ru_utime.tv_usec,
            usage.ru_stime.tv_sec * 1000000LL + usage.ru_stime.tv_usec, usage.ru_maxrss);
    return fclose(out) == 0 ? 0 : 125;
}
