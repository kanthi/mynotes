# Services, periodic work, and operational checks

## Choose the shell with the script's portability in mind

FreeBSD provides several shells, and the root account may use `/bin/sh` by default. Interactive shell preferences do not automatically apply to scripts: declare the intended interpreter, use POSIX syntax when `/bin/sh` portability is the goal, and test under the actual shell named by the shebang. A command that works in `bash` or `tcsh` may fail in the base `sh` environment.

The [FreeBSD shell introduction](https://klarasystems.com/articles/interacting-with-freebsd-learning-the-fundamentals-of-the-freebsd-shell-2/) highlights these distinctions.

## Use source code to answer system questions

FreeBSD documentation is spread across manual pages and source, so a practical investigation can start with `apropos`, follow a promising library function, then inspect how an existing utility uses it. For example, process tools such as `ps` and `procstat` can lead to the `kinfo` and `libprocstat` interfaces for reading process state. Check the manual's ownership and lifetime requirements before using a returned structure, and compile small experiments against the target release.

The [process-inspection programming walkthrough](https://patmaddox.com/doc/trunk/www/programming-freebsd-reading-process-information/) demonstrates this source-led method. For remote editing, an SSH-based editor can keep the tool interface local while builds and tests run on a FreeBSD host; confirm that the chosen editor's remote server component supports the target release. See the [VS Code Remote over SSH notes for FreeBSD](https://group.miletic.net/en/blog/2024-06-14-how-to-run-visual-studio-vs-code-remote-over-ssh-on-freebsd-13-and-14/) for one setup.

## Monitor the host with small, inspectable tools

For a small server, a temperature or sensor script and simple status checks can provide useful local signals. If a shell workflow uses a service such as Redis as a work queue, treat that daemon as an operational dependency: define startup ordering, persistence expectations, and what happens when it is unavailable. Keep monitoring output bounded and avoid adding a new service merely to report a value that can already be read from the system.

The [FreeBSD sensors utility](https://github.com/vermaden/sensors) and [Redis-backed shell administration example](https://blog.fredalix.com/using-redis-server-for-shell-scripting-in-freebsd-system-administration) are starting points for these small-host patterns.

## Validate service configuration before applying it

Keep `/etc/rc.conf` declarative and reviewable. A syntax checker can catch malformed assignments before a reboot or service restart turns a typo into an outage. Validate the file after automation changes it, then inspect the service's effective settings and startup result. Periodic scripts are another useful maintenance hook, but keep their jobs short, log failures, and avoid making unattended cleanup destructive without a retention policy.

FreeBSD 14 also introduced DMA as a lightweight default mail transfer agent in place of Sendmail for basic local delivery. That is enough for many system notifications, but a host that relays mail externally still needs explicit relay, authentication, and delivery testing. The [periodic-script overview](https://klarasystems.com/articles/freebsd-periodic-scripts/) and [rc.conf validation tool](https://dev.to/scovl/validate-your-freebsd-rcconf-e94) informed these checks; see also the note on [DMA replacing Sendmail](https://klarasystems.com/articles/freebsd14-replaces-sendmail-with-dma/).

## System calls are a versioned kernel interface

Applications ask the kernel to perform privileged work through system calls. FreeBSD's syscall definitions and generated dispatch tables live in the source tree, and the available set includes compatibility and obsolete entries as well as active interfaces. When tracing or developing low-level software, use the manual pages and source for the target release and architecture; numeric syscall identifiers are an implementation detail and should not be hard-coded into portable programs.

The [FreeBSD syscall reference table](https://alfonsosiciliano.gitlab.io/posts/2023-08-28-freebsd-15-system-calls.html) is a navigation aid; the target release's source and developer handbook are authoritative for implementation work.

FreeBSD services are managed through the `rc` system. Package services usually provide an `rc.d` script, with enablement and runtime options declared in `/etc/rc.conf` or a file under `/etc/rc.conf.d/`.

## Enable and inspect a service

Set a service's documented `*_enable` variable, then use `service` to control it:

```sh
sysrc sshd_enable="YES"
service sshd status
service sshd restart
```

`sysrc` edits the right configuration file without requiring a hand-written line append. Use `service -e` to inspect enabled scripts and `rcorder` when diagnosing dependencies. A service can be enabled but still fail at runtime; inspect `/var/log/messages` and the service's own logs.

## Schedule maintenance with periodic

The `periodic` framework runs daily, weekly, and monthly maintenance scripts. Local settings belong in `/etc/periodic.conf`; avoid editing defaults under `/etc/defaults`. Use `periodic daily` to run a job manually while testing its output. If a task needs application-specific locking, retries, or a clear run history, a dedicated script and scheduler may be easier to operate.

FreeBSD's `rc.conf` parser accepts shell-like assignments but is not an unrestricted shell script. Keep values quoted, validate the file with `service` or `rcorder`, and review changes before rebooting a remote host. A malformed network or firewall setting can remove the access path needed to fix it.

For jail and VM hosts, check the service after boot, not just at install time. Include data mount readiness and network dependencies in the operational check so a service does not start against an empty mount point.
