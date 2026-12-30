---
title: Intro
---

# Intro

Identify the host, kernel, time zone, logged-in users, environment, and high-level hardware inventory. Start here when answering “what machine is this?” and “who is on it?”.

## Commands in this part

| Command | Role |
|---------|------|
| [`uname`](01-uname.md) | uname prints system information: kernel name, hostname/nodename, kernel release/version, machine hardware name, and… |
| [`hostname`](02-hostname.md) | hostname prints or sets the system hostname. |
| [`hostnamectl`](03-hostnamectl.md) | hostnamectl queries and changes the system hostname and related machine identity fields on systemd systems. |
| [`lsb_release`](04-lsb_release.md) | lsb_release prints distribution identification claimed via the Linux Standard Base (LSB) interfaces and… |
| [`uptime`](05-uptime.md) | uptime shows how long the system has been running, how many users are logged in, and the load average (1, 5, and 15… |
| [`date`](06-date.md) | date prints or sets the system date and time. |
| [`timedatectl`](07-timedatectl.md) | timedatectl views and changes the system clock, timezone, RTC settings, and NTP synchronization on systemd systems. |
| [`cal`](08-cal.md) | cal displays a calendar in the terminal — current month by default, or a specific month/year. |
| [`whoami`](09-whoami.md) | whoami prints the effective username of the current user. |
| [`id`](10-id.md) | id prints the real and effective user and group IDs for a process (by default, yours), plus supplementary groups. |
| [`who`](11-who.md) | who shows who is logged in, with terminal, login time, and sometimes host/remote info from utmp/wtmp accounting. |
| [`w`](12-w.md) | w shows who is logged in and what they are doing, plus system uptime and load averages. |
| [`last`](13-last.md) | last shows a history of logins, reboots, and runlevel changes from the wtmp accounting file (typically /var/log/wtmp). |
| [`env`](14-env.md) | env runs a program in a modified environment, or prints the current environment variables when given no command. |
| [`free`](15-free.md) | free summarizes system memory usage: physical RAM and swap. |
| [`lscpu`](16-lscpu.md) | lscpu displays CPU architecture information from sysfs and /proc/cpuinfo: sockets, cores, threads, model name,… |
| [`lsmem`](17-lsmem.md) | The lsmem command displays information about memory ranges and their online/offline status. |
| [`lsusb`](18-lsusb.md) | lsusb lists USB devices connected to the system (buses, IDs, vendor/product strings). |
| [`lsmod`](19-lsmod.md) | lsmod lists loaded kernel modules (name, size, use count, dependents). |
| [`hwinfo`](20-hwinfo.md) | The hwinfo command provides comprehensive hardware information. |
| [Kernel interfaces](21-four-ways-to-talk-to-the-kernel.md) | Four Ways to Talk to the Kernel |
| [CPU masks](22-cpu-masks-and-kernel-bitmaps.md) | CPU masks and lists: reading the kernel's bitmaps |


## Suggested starting points

1. Kernel/OS: `uname`, `lsb_release` / os-release, `hostnamectl`.
2. Time: `date`, `timedatectl`.
3. Identity: `whoami`, `id`, `who`, `w`, `last`.
4. Resources snapshot: `free`, `lscpu`, `lsmem`, `uptime`.
5. Hardware peek: `lsusb`, `lsmod`, `hwinfo` (deeper inventory is in Hardware).

## Related parts

- Hardware — PCI/DMI/disk identity tools
- Processes and jobs — live load after identity checks
- Services and runtime — other systemd `*ctl` tools

Continue with the individual command pages in this part.
