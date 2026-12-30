---
title: Intro
---

# Intro

List, prioritize, signal, and background work. Covers classic job control in the shell as well as system-wide process tools (`ps`, `top` family, `pgrep`/`pkill`).

## Commands in this part

| Command | Role |
|---------|------|
| [`ps`](01-ps.md) | ps snapshots processes. |
| [`pstree`](02-pstree.md) | pstree shows running processes as a tree, making parent/child relationships obvious — ideal for seeing what a… |
| [`top`](03-top.md) | top is the classic interactive process monitor: CPU, memory, and a live-sorted process table. |
| [`htop`](04-htop.md) | htop is an interactive process viewer with a clearer UI than classic top: mouse support, tree view, easy… |
| [`procs`](05-procs.md) | procs is a modern replacement for ps written in Rust, with colorized output, tree views, keyword highlighting, and… |
| [`pgrep`](06-pgrep.md) | pgrep lists process IDs matching selection criteria (name, full command line, user, terminal, etc.). |
| [`pidof`](07-pidof.md) | pidof prints the PIDs of running programs matched by name. |
| [`kill`](08-kill.md) | kill sends a signal to one or more processes by PID. |
| [`killall`](09-killall.md) | killall sends a signal to all processes matching a command name. |
| [`jobs`](10-jobs.md) | jobs lists active jobs of the current shell: running background tasks, stopped jobs, and their job IDs. |
| [`fg`](11-fg.md) | fg resumes a job in the foreground, giving it the terminal again (stdin/stdout/signals). |
| [`bg`](12-bg.md) | bg resumes a stopped job in the background so it continues running without occupying the terminal. |
| [`nohup`](13-nohup.md) | nohup runs a command immune to SIGHUP, so it keeps running after you log out of a terminal session. |
| [`timeout`](14-timeout.md) | timeout runs a command and sends a signal if it still runs after a duration. |
| [`watch`](15-watch.md) | watch runs a command repeatedly, showing fullscreen output so you can see changes over time. |
| [`sleep`](16-sleep.md) | sleep suspends execution for a specified time. |
| [`nice`](17-nice.md) | nice starts a command with a modified CPU niceness — a soft priority bias for the scheduler. |
| [`renice`](18-renice.md) | The renice command alters the scheduling priority of running processes. |
| [`ionice`](19-ionice.md) | ionice sets or queries the I/O scheduling class and priority of a process (Linux CFQ/BFQ-oriented interface;… |
| [`fuser`](20-fuser.md) | fuser lists PIDs using a file, mount point, or network port. |
| [`ulimit`](21-ulimit.md) | ulimit is a shell builtin (bash/zsh/etc.) that shows or sets resource limits for the current shell and its child… |
| [`ipcs`](22-ipcs.md) | ipcs lists System V IPC objects: message queues, shared memory segments, and semaphore arrays. |
| [`ipcrm`](23-ipcrm.md) | ipcrm removes System V IPC objects: shared memory segments, semaphore arrays, and message queues. |
| [`flock`](24-flock.md) | flock wraps a command or script section in a kernel file lock so two copies never run at once (cron overlap, deploy/backup mutual exclusion). |
| [`taskset`](25-taskset.md) | taskset reads and sets CPU affinity: which CPUs a process, or every one of its threads, may run on. |
| [sched_ext](26-sched-ext-sub-schedulers.md) | sched_ext sub-schedulers: lending CPUs from a BPF root |
| [`choom`](27-choom-oom-score.md) | choom shows and sets a process's OOM-killer bias (`oom_score_adj`); the chapter explains how the kernel scores and picks an OOM victim, globally and per memory cgroup. |
| [`pidfd`](28-pidfd.md) | pidfds are file descriptors that name one process and survive PID reuse: signal, wait, poll for exit (even of non-children), copy fds and identify socket peers without racing a recycled PID. |
| [strace filtering](29-strace-filtering.md) | Focused strace with -e trace Filters |
| [`signalfd` / `timerfd` / `eventfd`](30-fd-event-loop.md) | Signals, timers and cross-thread wake-ups as file descriptors in one `epoll` loop: blocking first, read-to-clear, coalesced counts, and the blocked mask that leaks into children. |
| [execve](31-how-programs-get-run.md) | How programs get run: execve, binfmt_elf, PT_INTERP and the auxiliary vector |
| [clone flags](32-clone-flags-threads.md) | Threads Are Just clone() Flags: What CLONE_VM, FILES, FS and SIGHAND Share |

## Which tool should I use?

| Need | Best Choice | Why |
|------|-------------|-----|
| One-off snapshot in scripts | `ps -eo pid,ppid,comm,%cpu,%mem` | Predictable columns; `procs` for interactive colorized trees |
| Live interactive monitor | `htop` (or `top` on minimal hosts) | Tree view, mouse/F-key sorting, easy signaling |
| Find PIDs safely before signaling | `pgrep -fa pattern` | Shows full command line so you don't signal the wrong process |
| Run a long job over flaky SSH | `tmux` (preferred) or `nohup` | `tmux` lets you reattach; `nohup` just survives `SIGHUP` |
| Prevent overlapping cron jobs | `flock -n /var/lock/job.lock cmd` | Kernel-enforced lock that auto-releases if the process crashes |

## Pipeline & Control Recipes

```bash
# 1. Find the top 10 memory-consuming processes
ps -eo pid,ppid,user,comm,%mem,rss --sort=-rss | head -n 11

# 2. Gracefully stop a hung worker, escalating to SIGKILL after 10s
timeout -k 10s 30s ./slow-job.sh

# 3. Run a heavy backup at lowest CPU and idle I/O priority
nice -n 19 ionice -c 3 tar -I zstd -cf /backups/home.tar.zst /home
```

## Suggested starting points

1. Inventory: `ps`, `pstree`, then interactive `top`/`htop`/`btop`.
2. Select by name: `pgrep` / `pidof` before `kill`/`killall`.
3. Job control in one shell: `jobs`, `fg`, `bg`, `nohup`.
4. Priority, I/O class, and CPU placement: `nice`, `renice`, `ionice`, `taskset`.
5. Limits and IPC: `ulimit`, `ipcs`/`ipcrm`, `fuser`.
6. Mutual exclusion for jobs and scripts: `flock`.
7. Out-of-memory victims: `choom -p PID`, `/proc/PID/oom_score`, and cgroup `memory.events`.
8. Race-free process handles: pidfds (`pidfd_open`, `pidfd_send_signal`, `waitid(P_PIDFD)`) instead of saved PIDs.
9. One event loop for signals, timers and wake-ups: `signalfd`, `timerfd`, `eventfd` with `epoll`.

## Related parts

- System monitoring — deeper CPU/I/O tracing
- Services and runtime — prefer `systemctl` for daemons
- Shell commands — `time` while iterating

Continue with the individual command pages in this part.
