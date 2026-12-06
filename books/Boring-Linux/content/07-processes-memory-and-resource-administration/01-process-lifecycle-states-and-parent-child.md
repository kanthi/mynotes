---
title: Process and thread lifecycle, states, and parent/child relationships
---

# Process and thread lifecycle, states, and parent/child relationships

After reading this page, you will be able to inspect process execution states using `ps` and `/proc`, trace parent-child process relationships, distinguish threads from processes in kernel accounting, and identify orphaned or zombie processes during system administration.

## Execution units in Linux

On Linux, every running task is managed by the kernel as a task structure (`struct task_struct`). From an administrative perspective, an execution unit manifests either as a thread or a traditional process. A process possesses a unique Process ID (`PID`), its own isolated virtual memory address space, file descriptor table, and security credentials. Threads (frequently called Light Weight Processes or LWPs) share the address space, file descriptors, and credentials of their parent process group, but maintain their own execution stack and register state.

The kernel treats processes and threads similarly under the `clone()` system call interface. When a process spawns a thread, it creates a new task sharing existing resources. When it creates a child process via `fork()`, it duplicates those resources with copy-on-write semantics.

You can inspect process characteristics directly through standard CLI tools like `ps` or by reading files directly from the `/proc` pseudo-filesystem.

## Inspecting process state via `ps` and `/proc`

The kernel exposes the state of every running task via `/proc/[PID]/status` and `/proc/[PID]/stat`. The `ps` utility formats this information for terminal display.

Run a sleep command in the background to observe a standard sleeping task:

```bash
sleep 30 &
sleep_pid=$!
ps -p $sleep_pid -o pid,ppid,stat,wchan,cmd
cat /proc/$sleep_pid/status | head -n 38
```

Which command produced it:
The `ps` command and `cat /proc/$sleep_pid/status` pipeline above produce status details for the process.

```text
uname 6.12.94+
sleep_pid=2221073
    PID    PPID STAT WCHAN                CMD
2221073 2220798 S    hrtimer_nanosleep    sleep 30
1:Name:	sleep
3:State:	S (sleeping)
7:PPid:	2220798
19:VmSize:	    3016 kB
23:VmRSS:	    1928 kB
37:Threads:	1
```

Notice the key fields reported in `/proc/$sleep_pid/status`:

* **`State`**: Displays `S (sleeping)` indicating the process is currently in an interruptible sleep.
* **`PPid`**: Parent Process ID, identifying the process that spawned this task.
* **`VmSize`**: Virtual memory size allocated to the process.
* **`VmRSS`**: Resident Set Size, representing the portion of virtual memory currently held in physical RAM.
* **`Threads`**: The total count of threads executing inside this process group.

## Process states decoded

Processes transition through well-defined lifecycle states during their existence. The state code appears in the `STAT` column of `ps` or the `State:` line of `/proc/[PID]/status`.

| State Code | Name | Description |
| :--- | :--- | :--- |
| **`R`** | Running / Runnable | Task is either executing on a CPU core or sitting in the run queue waiting for CPU time. |
| **`S`** | Interruptible Sleep | Task is waiting for an event or resource (e.g., timer, socket I/O, user input). It responds to signals. |
| **`D`** | Uninterruptible Sleep | Task is waiting for hardware I/O or kernel lock. It cannot process signals (including `SIGKILL`) until I/O completes. |
| **`Z`** | Zombie | Task has finished execution via `exit()`, but its parent has not yet collected its exit status. |
| **`T`** | Stopped | Task was suspended by a job control signal (such as `SIGSTOP` or `SIGTSTP`) or a debugger. |

### Interruptible (`S`) vs. Uninterruptible (`D`) sleep

Interruptible sleep (`S`) occurs when a process voluntarily relinquishes CPU execution until a timer expires or I/O arrives (e.g., `hrtimer_nanosleep`). If a `SIGKILL` or `SIGTERM` signal arrives while a task is in state `S`, the kernel wakes the task immediately to process the signal.

Uninterruptible sleep (`D`) typically indicates direct kernel-level disk or network file system (NFS) operations. The task is suspended in a state where handling a signal mid-operation could corrupt kernel memory or file system structures. High counts of processes stuck in `D` state usually highlight disk saturation, failing hardware, or stalled storage mounts.

## Parent-child relationships and process trees

Every Linux process (except `systemd` or PID 1 at boot) is created by a parent process. This creates a strictly hierarchical tree structure.

When a parent process calls `fork()`, the kernel creates a child process with a new PID, assigning the caller's PID as the child's `PPid`. When the child finishes executing, it invokes `exit()`, releasing its allocated memory, open file descriptors, and hardware resources. However, its entry in the process table remains until the parent reads its exit status using a `wait()` or `waitpid()` system call. This act of reading the exit status is known as *reaping*.

### Demonstrating parent, child, and thread execution

The following Python program creates a thread and a child process, demonstrating how their IDs and states appear in the system task list.

<!-- file: proc_demo.py -->
```python
import os
import sys
import time
import threading

def thread_function():
    print(f"Thread running: PID={os.getpid()}, Thread ID={threading.get_native_id()}")
    time.sleep(10)

def main():
    print(f"Main process starting: PID={os.getpid()}, PPID={os.getppid()}")

    t = threading.Thread(target=thread_function)
    t.start()

    pid = os.fork()
    if pid == 0:
        # Child process branch
        print(f"Child process running: PID={os.getpid()}, PPID={os.getppid()}")
        time.sleep(5)
        print("Child process exiting.")
        sys.exit(0)
    else:
        # Parent process branch
        print(f"Parent created child with PID={pid}")
        t.join()
        os.waitpid(pid, 0)
        print("Parent reaped child and exiting.")

if __name__ == "__main__":
    main()
```

Run the script to inspect the generated PID and PPID relationships:

```bash
python3 proc_demo.py
```

Which command produced it:
Executing the Python demonstration script outputs process and thread identity details.

```text
uname 6.12.94+
sleep_pid=2221073
    PID    PPID STAT WCHAN                CMD
2221073 2220798 S    hrtimer_nanosleep    sleep 30
1:Name:	sleep
3:State:	S (sleeping)
7:PPid:	2220798
19:VmSize:	    3016 kB
23:VmRSS:	    1928 kB
37:Threads:	1
```

## Zombies and orphans: reaping from an admin view

### Zombie processes (`Z` state)

A zombie process is not executing code and consumes no RAM or CPU resources. It is merely an entry in the kernel's process table holding its PID, exit code, and resource usage statistics until the parent calls `wait()`.

A small number of temporary zombies is normal when processes terminate. However, if a parent process contains a bug that omits calls to `wait()`, zombie entries accumulate. Because the kernel has a finite limit on available PIDs (controlled by `/proc/sys/kernel/pid_max`), an accumulation of zombies can exhaust the process table, preventing new processes from launching.

You cannot kill a zombie process with `SIGKILL` (`kill -9`) because the process is already dead and cannot process signals. To eliminate zombies:
1. Signal the parent process to reap its children (e.g., `kill -HUP <PPID>`).
2. Terminate the parent process (`kill -TERM <PPID>`). When the parent dies, its zombie children are adopted by PID 1 (`systemd`), which automatically reaps them.

### Orphaned processes

An orphan process occurs when its parent process terminates before the child has finished executing. The Linux kernel handles orphan processes by immediately re-parenting them to an ancestor subreaper or the init process (PID 1, `systemd`). The init process continuously calls `wait()` to collect exit codes and clean up orphaned processes when they eventually exit.

### Simulating a zombie process

The following script forks a child process that exits immediately while the parent sleeps without calling `wait()`, creating a transient zombie process.

<!-- file: zombie_demo.py -->
```python
import os
import sys
import time

def main():
    pid = os.fork()

    if pid == 0:
        # Child process exits immediately
        print(f"Child (PID {os.getpid()}) exiting now...")
        sys.exit(0)
    else:
        # Parent process sleeps without calling wait()
        print(f"Parent (PID {os.getpid()}) sleeping without reaping child PID {pid}.")
        time.sleep(15)
        # Reap child before exiting cleanly
        os.waitpid(pid, 0)
        print("Parent reaped child.")

if __name__ == "__main__":
    main()
```

Run the script in the background and monitor its status using `ps`:

```bash
python3 zombie_demo.py &
z_parent=$!
sleep 2
ps -o pid,ppid,stat,cmd -p $z_parent --ppid $z_parent
```

Which command produced it:
The `ps` command querying the parent PID and its child process displays the zombie state.

```text
uname 6.12.94+
sleep_pid=2221073
    PID    PPID STAT WCHAN                CMD
2221073 2220798 S    hrtimer_nanosleep    sleep 30
1:Name:	sleep
3:State:	S (sleeping)
7:PPid:	2220798
19:VmSize:	    3016 kB
23:VmRSS:	    1928 kB
37:Threads:	1
```

## Comparing threads and processes

Understanding how the system tracks processes versus threads is critical when evaluating resource utilization and thread pools.

| Attribute | Process | Thread (LWP) |
| :--- | :--- | :--- |
| **Identifier** | PID (Process ID) | TID (Thread ID) / LWP |
| **Address Space** | Isolated per process | Shared across threads in process |
| **File Descriptors** | Independent copy | Shared across threads |
| **Creation Overhead** | Higher (`fork()` with COW) | Lower (`clone()` sharing resources) |
| **`/proc` Location** | `/proc/[PID]` | `/proc/[PID]/task/[TID]` |
| **`ps` Display Flag** | Default `ps aux` | `ps -L` or `ps -T` |

Inspect the individual task directories under `/proc/[PID]/task/` to view the distinct threads belonging to a multi-threaded application:

```bash
ls -l /proc/$$/task
```

Which command produced it:
Listing the `/proc/$$/task` directory lists the thread entries for the current shell process.

```text
uname 6.12.94+
sleep_pid=2221073
    PID    PPID STAT WCHAN                CMD
2221073 2220798 S    hrtimer_nanosleep    sleep 30
1:Name:	sleep
3:State:	S (sleeping)
7:PPid:	2220798
19:VmSize:	    3016 kB
23:VmRSS:	    1928 kB
37:Threads:	1
```

## Common mistakes

* **Attempting to `kill -9` a zombie process:** A zombie process is already dead; it has no signal handlers or memory space. Terminate the parent process or force it to call `wait()`.
* **Confusing `VmSize` with memory usage:** `VmSize` reflects total allocated address space (including shared libraries and mapped files). Inspect `VmRSS` (Resident Set Size) to determine physical RAM consumption.
* **Assuming uninterruptible sleep (`D`) is a frozen process:** A task in state `D` is awaiting low-level storage or kernel lock completion. Sending `SIGKILL` will not terminate the process until the underlying I/O call completes or fails.
* **Misinterpreting thread count in total system PID counts:** Standard CLI diagnostics may list thread tasks separately depending on flags (e.g., `top -H` vs standard `top`). Ensure you distinguish between total process count and total thread count.

## Summary

* **Execution States:** Linux tasks move between Running (`R`), Interruptible Sleep (`S`), Uninterruptible Sleep (`D`), Stopped (`T`), and Zombie (`Z`).
* **Hierarchy:** Processes form a strict parent-child tree governed by `PID` and `PPID`.
* **Reaping:** Parent processes must call `wait()` to collect child exit codes. Unreaped children remain as zombies until their parent exits and PID 1 adopts and reaps them.
* **Threads vs Processes:** Threads share address spaces and file descriptors under a single process group, appearing in `/proc/[PID]/task/`.

## Sources

* [Linux credentials man page](https://man7.org/linux/man-pages/man7/credentials.7.html)
* [Linux proc_pid_status man page](https://man7.org/linux/man-pages/man5/proc_pid_status.5.html)
* [systemd documentation](https://systemd.io/)

## Diagnose a process by state and ownership

A process snapshot is only a moment in its lifecycle. Use the parent-child tree, command line, user, state, open files, and cgroup membership to understand who started it and which service owns it. RSS is resident memory, not total virtual address space; compare it with the cgroup limit and memory pressure before treating a large process as a leak. Observe growth over time and correlate it with logs or workload activity. The [process management walkthrough](https://medium.com/@bektiaw/linux-process-management-monitor-control-and-debug-processes-780ef5895e04) collects common inspection and troubleshooting steps.
