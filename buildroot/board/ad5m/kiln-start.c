// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * kiln-start: the first program on an Adventurer 5M that starts Kiln
 * directly (init=/kiln/start, see kiln-boot).
 *
 * Flashforge's kernel has no initramfs, loop device or squashfs, so it
 * mounts the data partition as its root and Kiln is a folder there:
 *   /kiln/start   this program, linked statically
 *   /kiln/a, b    Kiln's systems (or "root", from before there were two)
 *   /kiln/slot    the name of the one to start
 *   /kiln/try     an update, to be tried once (kiln-update)
 *   /kiln/starts  how many starts since the last confirmed one; 3: the next
 *                 one is that short start, 4: it was
 *   /kiln/bad     a system that didn't work: never started by itself
 * It makes that folder the root, read-only, with the data partition at
 * /data, and becomes Kiln's init. For an update it first has the system
 * before it set itself as the next start: whatever goes wrong then, also a
 * hang or a power cut, ends there and not in Flashforge's system.
 *
 * A system that worked before and wasn't confirmed this time (a crash, or
 * only the power switch) gets one more start, then the other system one,
 * then comes Flashforge's. A start that hangs goes to the other system
 * directly. "starts" is on the chip before Kiln becomes the next start, so
 * this always ends.
 *
 * Before Flashforge's system comes a last short start that runs no Kiln: it
 * only puts the toolhead board into its boot loader (ad5m-mcu release).
 * Flashforge's program finds the board only there, and restarts the printer
 * over and over otherwise. After a crash nobody else has done that.
 *
 * The boot loader has already gone back to Flashforge's system for the
 * next start, so whatever fails here ends in a restart. A guard process
 * does the same when the start scripts don't finish in LIMIT seconds, and
 * feeds the chip's watchdog, which restarts a printer whose Linux hangs.
 * S99kiln-boot tells it how far the start is:
 *   /run/kiln-boot/started   every start script has run: no time limit now
 *   /run/kiln-boot/done      confirmed or not: the watchdog is turned off
 * What happened is in /data/kiln/start.log.
 */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/watchdog.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#ifndef KILN		/* tools/test_ad5m_start.py has its own */
#define KILN "/kiln"
#define PYTHON "/usr/bin/python3"
#endif
#define ARM_TIME 60	/* seconds for the system before to set itself */
#define LIMIT 600	/* seconds since power-on; kiln.limit= changes it */
#define WDT_TIMEOUT 16	/* the longest the chip's watchdog can */
#define WDT_PERIOD 4

static int log_fd = -1, kmsg_fd = -1;
static const char *next = "Flashforge's system";
static const char *starts = KILN "/starts";
static int counted;	/* this start is in "starts", and Kiln is next */

static int write_name(const char *path, const char *name, const char *more);

static long uptime(void)
{
	struct timespec t;

	clock_gettime(CLOCK_BOOTTIME, &t);
	return t.tv_sec;
}

static void say(const char *fmt, ...)
{
	char text[256], line[320];
	va_list ap;
	int n;

	va_start(ap, fmt);
	vsnprintf(text, sizeof(text), fmt, ap);
	va_end(ap);
	n = snprintf(line, sizeof(line), "kiln-start: %s\n", text);
	if (kmsg_fd >= 0 && write(kmsg_fd, line, n) < 0)
		kmsg_fd = -1;
	n = snprintf(line, sizeof(line), "%lds %s\n", uptime(), text);
	if (log_fd >= 0 && write(log_fd, line, n) == n)
		fsync(log_fd);
}

/* This start failed for sure: no second one, the other system is next */
static void restart(void)
{
	if (counted)
		write_name(starts, "2", "");
	sync();
	sleep(3);
	reboot(RB_AUTOBOOT);
	for (;;)
		pause();
}

static void fail(const char *what)
{
	say("%s: %s. Restarting, %s is next", what, strerror(errno), next);
	restart();
}

/* A small file's start; -1 when it isn't there (yet) */
static int slurp(const char *path, char *buf, size_t size)
{
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	ssize_t n;

	if (fd < 0)
		return -1;
	n = read(fd, buf, size - 1);
	close(fd);
	buf[n > 0 ? n : 0] = 0;
	return 0;
}

/* The system's logs, for a start that hangs: /data/kiln/last-start */
static void save_logs(void)
{
	pid_t pid = fork();
	int i;

	if (pid == 0) {
		execl("/etc/init.d/S99kiln-boot", "S99kiln-boot", "logs",
		      (char *)NULL);
		_exit(127);
	}
	/* less than the watchdog's time, it isn't fed meanwhile */
	for (i = 0; pid > 0 && i < 10; i++) {
		if (waitpid(pid, NULL, WNOHANG) == pid)
			return;
		sleep(1);
	}
}

static void guard(void)
{
	int wdt, seconds = WDT_TIMEOUT, limit = LIMIT, set_up = 0, fd;
	char cmdline[2048], *p;

	setsid();
	prctl(PR_SET_NAME, "kiln-guard");
	wdt = open("/dev/watchdog", O_RDWR | O_CLOEXEC);
	if (wdt >= 0)
		ioctl(wdt, WDIOC_SETTIMEOUT, &seconds);
	say(wdt >= 0 ? "watchdog on, %d s" : "no watchdog", seconds);
	for (;;) {
		if (wdt >= 0)
			ioctl(wdt, WDIOC_KEEPALIVE, 0);
		/* /proc is there once Kiln's init has mounted it */
		if (!set_up && !slurp("/proc/cmdline", cmdline,
				      sizeof(cmdline))) {
			set_up = 1;
			p = strstr(cmdline, "kiln.limit=");
			if (p && atoi(p + 11) > 0)
				limit = atoi(p + 11);
			/* never the kernel's choice when memory runs out */
			fd = open("/proc/self/oom_score_adj",
				  O_WRONLY | O_CLOEXEC);
			if (fd >= 0) {
				if (write(fd, "-1000", 5) != 5)
					say("guard: oom_score_adj not set");
				close(fd);
			}
		}
		if (!access("/run/kiln-boot/done", F_OK))
			break;
		if (uptime() > limit &&
		    access("/run/kiln-boot/started", F_OK)) {
			/* not fed any more: it helps if this hangs too */
			say("the start didn't finish in %d s. Restarting, "
			    "%s is next", limit, next);
			if (wdt >= 0)
				ioctl(wdt, WDIOC_KEEPALIVE, 0);
			save_logs();
			if (wdt >= 0)
				ioctl(wdt, WDIOC_KEEPALIVE, 0);
			restart();
		}
		sleep(WDT_PERIOD);
	}
	/* 'V' and close: the driver's way to turn it off */
	if (wdt >= 0 && write(wdt, "V", 1) == 1 && !close(wdt))
		say("start over, watchdog off");
	_exit(0);
}

/* A system's name from a file, 0 when it holds none */
static int read_name(const char *path, char *name, size_t size)
{
	if (slurp(path, name, size))
		return 0;
	name[strcspn(name, " \n")] = 0;
	return !strcmp(name, "a") || !strcmp(name, "b") ||
	       !strcmp(name, "root");
}

/* All of the file or nothing, also when the power goes */
static int write_name(const char *path, const char *name, const char *more)
{
	char text[32], new[64], *end;
	int n = snprintf(text, sizeof(text), "%s%s\n", name, more), r, fd;

	snprintf(new, sizeof(new), "%s.new", path);
	fd = open(new, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
	if (fd < 0)
		return -1;
	r = write(fd, text, n) == n && !fsync(fd) ? 0 : -1;
	close(fd);
	if (r || rename(new, path))
		return -1;
	end = strrchr(new, '/');
	*end = 0;
	fd = open(new, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
	if (fd < 0)
		return -1;
	r = fsync(fd);
	close(fd);
	return r;
}

/* Whether system NAME has a /sbin/init to start. Its links are followed
 * inside the system's own folder, as they are after chroot(): busybox's
 * applet links may be absolute (sbin/init -> /bin/busybox.nosuid), and
 * from here that would name a file of Flashforge's system. */
static int has_init(const char *name)
{
	char top[64], path[256], link[192], *slash;
	struct stat st;
	ssize_t n;
	int hops;

	snprintf(top, sizeof(top), KILN "/%s", name);
	snprintf(path, sizeof(path), "%s/sbin/init", top);
	for (hops = 0; hops < 8; hops++) {
		if (lstat(path, &st))
			return 0;
		if (!S_ISLNK(st.st_mode))
			return S_ISREG(st.st_mode) && !access(path, X_OK);
		n = readlink(path, link, sizeof(link) - 1);
		if (n <= 0 || n >= (ssize_t)sizeof(link) - 1)
			return 0;
		link[n] = 0;
		slash = strrchr(path, '/');
		if (link[0] == '/') {
			if (strlen(top) + n >= sizeof(path))
				return 0;
			snprintf(path, sizeof(path), "%s%s", top, link);
		} else {
			/* beside the link */
			if ((size_t)(slash + 1 - path) + n >= sizeof(path))
				return 0;
			strcpy(slash + 1, link);
		}
	}
	return 0;                       /* a loop, or too many links */
}

/* PROGRAM ARG of system NAME, before that system runs. 0 when it worked */
static int run(const char *name, const char *program, const char *arg)
{
	char top[64], dev[72], data[72];
	int status = -1, i;
	pid_t pid;

	snprintf(top, sizeof(top), KILN "/%s", name);
	snprintf(dev, sizeof(dev), "%s/dev", top);
	snprintf(data, sizeof(data), "%s/data", top);
	if (mount("devtmpfs", dev, "devtmpfs", MS_NOSUID, "mode=0755"))
		return -1;
	if (mount("/", data, NULL, MS_BIND, NULL))
		say("no /data for %s: %s", program, strerror(errno));
	pid = fork();
	if (pid == 0) {
		int null;

		if (chroot(top) || chdir("/"))
			_exit(126);
		null = open("/dev/null", O_RDONLY);
		dup2(null, 0);
		dup2(log_fd, 1);
		dup2(log_fd, 2);
		setenv("PATH", "/usr/sbin:/usr/bin:/sbin:/bin", 1);
		execl(PYTHON, "python3", "-B", program, arg, (char *)NULL);
		_exit(127);
	}
	for (i = 0; pid > 0 && i < ARM_TIME * 10; i++) {
		if (waitpid(pid, &status, WNOHANG) == pid) {
			pid = 0;
			break;
		}
		usleep(100000);
	}
	if (pid > 0) {
		kill(pid, SIGKILL);
		status = -1;
	}
	umount2(data, MNT_DETACH);
	umount2(dev, MNT_DETACH);
	return status ? -1 : 0;
}

/* System NAME sets itself as the next start, with its own kiln-boot */
static int arm(const char *name)
{
	return run(name, "/usr/sbin/kiln-boot", "arm");
}

/* The last start before Flashforge's system, which is next already */
static void release(const char *name, const char *other)
{
	if (write_name(starts, "4", ""))
		say("can't count the starts: %s", strerror(errno));
	if (run(name, "/usr/sbin/ad5m-mcu", "release") && *other)
		run(other, "/usr/sbin/ad5m-mcu", "release");
	say("Restarting, %s is next", next);
	rename(KILN "/start.log", KILN "/release.log");
	sync();
	sleep(3);
	reboot(RB_AUTOBOOT);
	for (;;)
		pause();
}

/* The last start's logs, before this one writes its own */
static void keep_logs(void)
{
	static const char old[] = KILN "/failed-update/last-start";
	DIR *dir = opendir(old);
	struct dirent *e;

	/* of an earlier failure: only files in it */
	while (dir && (e = readdir(dir)))
		if (e->d_name[0] != '.')
			unlinkat(dirfd(dir), e->d_name, 0);
	if (dir)
		closedir(dir);
	mkdir(KILN "/failed-update", 0755);
	rename(KILN "/last-start", KILN "/failed-update/last-start");
	rename(KILN "/start.log", KILN "/failed-update/start.log");
}

/* A system to go to when NAME doesn't work, 0 without one */
static int other_than(const char *name, char *other, size_t size)
{
	static const char *const names[] = { "a", "b", "root" };
	char bad[16];
	unsigned int i;

	if (!read_name(KILN "/bad", bad, sizeof(bad)))
		bad[0] = 0;
	for (i = 0; i < 3; i++)
		if (strcmp(names[i], name) && strcmp(names[i], bad) &&
		    has_init(names[i])) {
			snprintf(other, size, "%s", names[i]);
			return 1;
		}
	return 0;
}

/* Before this start's log: was the last one an update's first, or the last
 * one that the system in "slot" gets? Then that one didn't work. */
static void keep_failed(void)
{
	char slot[16], other[16], text[8];

	if (!access(KILN "/try", F_OK))
		return;
	if (!access(KILN "/tried", F_OK)) {
		keep_logs();
		rename(KILN "/tried", KILN "/bad");
		return;
	}
	if (!read_name(KILN "/slot", slot, sizeof(slot)))
		snprintf(slot, sizeof(slot), "root");
	if (!slurp(KILN "/starts", text, sizeof(text)) && text[0] == '2' &&
	    other_than(slot, other, sizeof(other)))
		keep_logs();
}

/* The system in "slot": 1 when it is the other one's turn, now in NAME */
static int count_start(char *name, size_t size)
{
	char text[8], other[16];
	int n = 0, have = other_than(name, other, sizeof(other));

	if (!have)
		other[0] = 0;
	if (!slurp(KILN "/starts", text, sizeof(text)))
		n = text[0] >= '1' && text[0] <= '4' ? text[0] - '0' : 2;
	if (n == 3)
		release(name, other);
	if (n == 4)		/* somebody chose Kiln again since */
		n = 0;
	/* One that never worked gets one start */
	if (access(KILN "/confirmed", F_OK)) {
		if (write_name(KILN "/starts", "3", ""))
			say("can't count the starts: %s", strerror(errno));
		else if (arm(name))
			say("Kiln couldn't be made the next start");
		return 0;
	}
	if (n == 2 && !have) {
		say("%s doesn't start any more, and there is no other system",
		    name);
		release(name, other);
	}
	snprintf(text, sizeof(text), "%d", n + 1);
	if (write_name(KILN "/starts", text, "")) {
		say("can't count the starts: %s", strerror(errno));
		return 0;
	}
	if (n == 2) {
		if (arm(other) && arm(name))
			say("Kiln couldn't be made the next start");
		snprintf(name, size, "%s", other);
		return 1;
	}
	if (arm(name) && (!have || arm(other))) {
		say("Kiln couldn't be made the next start");
		return 0;
	}
	counted = 1;
	next = have ? "the other Kiln system" : next;
	return 0;
}

/* Which system: 1 for the first try of an update, 2 for the other one */
static int choose(char *name, size_t size)
{
	char try[16];
	int fd;

	if (!read_name(KILN "/slot", name, size))
		snprintf(name, size, "root");
	if (!read_name(KILN "/try", try, sizeof(try)) ||
	    !strcmp(try, name) || !has_init(try)) {
		if (!unlink(KILN "/try"))
			say("the update isn't there");
		return count_start(name, size) ? 2 : 0;
	}
	unlink(KILN "/starts");
	if (arm(name))
		say("the system before the update couldn't set itself as the "
		    "next start");
	else
		next = "the system before the update";
	/* Only once: without this on the chip it could be tried for ever */
	fd = open(KILN, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
	if (write_name(KILN "/tried", try, "") || unlink(KILN "/try") ||
	    fd < 0 || fsync(fd)) {
		say("can't note the try: %s", strerror(errno));
		return 0;
	}
	close(fd);
	snprintf(name, size, "%s", try);
	return 1;
}

static const char *const kinds[] = { "", ", an update's first start",
	", the other one doesn't start any more" };

int main(void)
{
	char name[16], new[32], path[48];
	static char *const args[] = { "/sbin/init", NULL };
	static char *const env[] = { "HOME=/", "TERM=linux",
		"PATH=/usr/sbin:/usr/bin:/sbin:/bin", NULL };
	int fd, try;

	if (getpid() != 1) {
		fputs("kiln-start: only the kernel starts this\n", stderr);
		return 1;
	}
	umask(022);
	keep_failed();
	log_fd = open(KILN "/start.log",
		      O_WRONLY | O_CREAT | O_TRUNC | O_APPEND | O_CLOEXEC,
		      0644);
	try = choose(name, sizeof(name));
	snprintf(new, sizeof(new), KILN "/%s", name);
	if (!has_init(name))
		fail(new);
	/* "try" last: an older system's scripts look for that */
	if (write_name(KILN "/running", name,
		       try == 2 ? " back try" : try ? " try" : ""))
		fail(KILN "/running");
	if (mount(new, new, NULL, MS_BIND, NULL))
		fail("bind");
	snprintf(path, sizeof(path), "%s/dev", new);
	if (mount("devtmpfs", path, "devtmpfs", MS_NOSUID, "mode=0755"))
		fail("/dev");
	snprintf(path, sizeof(path), "%s/dev/kmsg", new);
	kmsg_fd = open(path, O_WRONLY | O_CLOEXEC);
	snprintf(path, sizeof(path), "%s/data", new);
	if (syscall(SYS_pivot_root, new, path))
		fail("pivot_root");
	starts = "/data" KILN "/starts";
	if (chroot("/") || chdir("/"))
		fail("/");
	if (mount(NULL, "/", NULL, MS_REMOUNT | MS_BIND | MS_RDONLY, NULL))
		fail("read-only root");
	/* the kernel had no /dev/console to open before */
	fd = open("/dev/console", O_RDWR | O_NOCTTY);
	if (fd < 0)
		fd = open("/dev/null", O_RDWR);
	if (fd >= 0) {
		dup2(fd, 0);
		dup2(fd, 1);
		dup2(fd, 2);
		if (fd > 2)
			close(fd);
	}
	if (fork() == 0)
		guard();
	say("Kiln's init, system %s%s", name, kinds[try]);
	execve(args[0], args, env);
	fail(args[0]);
}
