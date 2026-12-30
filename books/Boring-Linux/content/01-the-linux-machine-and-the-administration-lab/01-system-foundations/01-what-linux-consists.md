# Which Layer Failed?

A Linux system is a stack with useful boundaries: hardware and firmware, the kernel, system libraries and system calls, service managers and other userspace tools, then applications. The shell is one user-space interface among many, not the operating system itself. Following a request across these boundaries helps locate whether a failure belongs to hardware discovery, kernel policy, a library call, service configuration, or application logic. The [Linux architecture overview](https://freedium-mirror.cfd/medium.com/codex/linux-architecture-explained-c67e6fd4e8ec) gives a concise version of this model.

## Trace a missing command

Suppose `report` fails with “command not found” while `./report` in the same terminal succeeds. The second invocation exercises the same program on the same machine. What changed is how the shell located it.

```bash
command -v report
printf '%s\n' "$PATH"
ls -l ./report
```

If the first command prints nothing and the file exists, compare its directory with the search path. A slash in the command names the path directly. If both invocations fail, keep the exact second error. A file can exist and still name an unavailable interpreter on its first line.

## Check your diagnosis

A colleague can run `report` without the prefix. Ask them to run `command -v report` before copying any settings. They might be invoking a different executable, a shell function or an alias. Compare the result with [the system component walkthrough](01-what-linux-consists-of.md) and identify which layer changed.
