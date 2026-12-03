---
title: 'Mandatory Access Control: SELinux vs. AppArmor'
---

# Mandatory Access Control: SELinux vs. AppArmor

Discretionary Access Control (DAC) relies on resource owners and UID checks, which means a compromised service running as `root`—or a confused-deputy daemon running as a privileged service account—can read or overwrite any file its UID permits. Mandatory Access Control (MAC) enforces a system-wide security policy inside the kernel via the Linux Security Modules (LSM) framework. Even if a process holds UID `0` and full Linux capabilities, the kernel denies any system call that the active MAC policy does not explicitly allow.

```bash
# Inspect active stacked LSMs on the running kernel
cat /sys/kernel/security/lsm
# Example output: lockdown,capability,landlock,yama,selinux,bpf
```

The kernel evaluates DAC first; only if DAC permits the operation does the LSM hook run. Consequently, MAC never grants access that DAC denies—it only narrows what a process can do.

## SELinux: Label-Based Type Enforcement

SELinux (Security-Enhanced Linux) models the entire operating system as **subjects** (processes) and **objects** (files, sockets, ports, IPC channels), where every subject and object carries a security context label stored in extended attributes (`security.selinux`).

```text
system_u:object_r:httpd_sys_content_t:s0
  │         │            │             └─ MLS/MCS sensitivity & category
  │         │            └─────────────── Type (primary Type Enforcement key)
  │         └──────────────────────────── Role (RBAC)
  └────────────────────────────────────── SELinux user
```

### Type Enforcement and MCS Container Isolation

The core mechanism in standard `targeted` policies is **Type Enforcement (TE)**. A process running in domain `httpd_t` can only access files labeled `httpd_sys_content_t` or `httpd_log_t` if an explicit `allow` rule exists in the compiled binary policy. It cannot read `/etc/shadow` (`shadow_t`) or user home directories (`user_home_t`), even when running as UID `0`.

In modern container runtimes (Podman, containerd, CRI-O), SELinux also enforces **Multi-Category Security (MCS)**. Every container receives a unique category pair such as `s0:c123,c456` on both its process (`container_t`) and its volume mount (`container_file_t`). If a container escapes its mount namespace, the kernel still blocks it from reading another container's files because the category tags do not match.

### Inspecting and Managing SELinux Labels

```bash
# Check enforcement mode (Enforcing, Permissive, or Disabled) and policy type
sestatus
getenforce

# Inspect process domains, file labels, and network socket labels
ps -eZ | grep -E 'httpd|nginx|sshd'
ls -Z /var/www/html /etc/shadow
ss -tlpnZ
```

When files are moved (`mv`) rather than copied (`cp`), they retain their source directory's `security.selinux` extended attribute—one of the most common causes of unexpected denials in production.

```bash
# Permanently map a custom directory to httpd_sys_content_t and relabel it
sudo semanage fcontext -a -t httpd_sys_content_t '/srv/webapp(/.*)?'
sudo restorecon -Rv /srv/webapp
```

### Debugging SELinux Denials

Never disable SELinux (`setenforce 0` permanently) to fix an application error. Switch a single domain to permissive mode if needed, inspect the exact Access Vector Cache (AVC) denial in the audit log, and determine whether the root cause is a mislabeled file, a missing boolean, or a genuinely missing policy rule.

```bash
# View recent AVC denials with full context
sudo ausearch -m AVC,USER_AVC -ts recent

# Check tunable booleans (e.g., allowing web servers to make outbound connections)
getsebool -a | grep httpd
sudo setsebool -P httpd_can_network_connect on
```

> [!WARNING]
> Avoid piping raw denials blindly into `audit2allow -M mypolicy && semodule -i mypolicy.pp`. If a file was mislabeled as `default_t` or `tmp_t`, `audit2allow` generates a rule allowing your daemon to read `default_t` or `tmp_t` across the entire filesystem instead of fixing the label with `restorecon`.

## AppArmor: Path-Based Confinement

AppArmor confines individual programs using profiles bound to **filesystem paths** rather than inode extended attributes. Because AppArmor does not depend on `xattr` support in the underlying filesystem, it works uniformly across `ext4`, `tmpfs`, `vfat`, `overlayfs`, and `nfs` without a filesystem relabeling step.

```bash
# Inspect loaded AppArmor profiles and their enforcement modes
sudo aa-status
```

Each profile runs in one of two modes:

- **`enforce`**: Violations are blocked with `EACCES`/`EPERM` and logged to `dmesg` / `auditd`.
- **`complain`**: Violations are permitted and logged (`ALLOWED`), allowing profile generation against live workloads.

### AppArmor 4.0 and Unprivileged User Namespaces

Modern Debian and Ubuntu distributions (AppArmor 4.0+) use AppArmor to mitigate kernel attack surface in unprivileged user namespaces. With `kernel.apparmor_restrict_unprivileged_userns=1`, any binary can still call `unshare(CLONE_NEWUSER)`, but capabilities *inside* that namespace are denied unless the binary has an AppArmor profile granting `userns,`. This confines tools such as `bwrap`, `podman`, and Chromium sandboxes without disabling rootless containers globally.

### Writing and Loading a Custom AppArmor Profile

Profiles live under `/etc/apparmor.d/` and declare ABI version, capability grants, network families, and path-glob permissions (`r` read, `w` write, `ix` inherit execute, `Px` discrete profile execute, `m` mmap executable).

```text
# /etc/apparmor.d/usr.local.bin.metrics-agent
abi <abi/4.0>,

include <tunables/global>

/usr/local/bin/metrics-agent {
  include <abstractions/base>
  include <abstractions/nameservice>

  capability net_bind_service,

  network inet stream,
  network inet6 stream,

  /usr/local/bin/metrics-agent mr,
  /etc/metrics-agent/*.yaml r,
  /proc/@{pid}/stat r,
  /proc/loadavg r,
  /var/log/metrics-agent/*.log rw,

  # Explicitly deny sensitive paths even if abstractions broaden later
  deny /etc/shadow r,
  deny /root/** rwklx,
}
```

Compile, load, and test the profile immediately:

```bash
# Load in complain mode first, exercise the daemon, then enforce
sudo apparmor_parser -r -C /etc/apparmor.d/usr.local.bin.metrics-agent
sudo aa-logprof
sudo aa-enforce /etc/apparmor.d/usr.local.bin.metrics-agent
```

## Architectural Comparison: SELinux vs. AppArmor

| Dimension | SELinux | AppArmor |
| :--- | :--- | :--- |
| **Object identification** | Inode extended attributes (`security.selinux`) | Filesystem path strings |
| **Policy scope** | Whole-system graph (every process and file) | Per-binary profiles (unlisted binaries are unconfined) |
| **Filesystem requirements** | Requires `xattr`-capable filesystems (`ext4`, `xfs`, `btrfs`, `overlayfs`) | Works on any filesystem (`vfat`, `nfs`, `tmpfs`) |
| **Hard links & renames** | Label stays on the inode; hard links cannot bypass policy | New hard link outside confined path can change path matching |
| **Container isolation** | Native MCS category isolation (`s0:cX,cY`) | Profile-per-runtime (`docker-default` / `containers-default`) |
| **Policy complexity** | High; steep learning curve (`TE`, `CIL`, booleans) | Low to medium; human-readable path rules |
| **Primary distros** | RHEL, Fedora, Alma/Rocky, Android, immutable `bootc`/`ostree` | Ubuntu, Debian, SUSE / openSUSE |

## Choosing and Integrating MAC in a Distribution

When designing a custom Linux distribution, select the MAC layer based on your target operational model:

1. **Choose SELinux** if you ship an immutable or container-host OS where every binary and filesystem tree is known at image build time, or if you require multi-tenant MCS isolation between containers and VMs (`sVirt`). Ensure your package build pipeline preserves `security.selinux` xattrs or runs `fixfiles` / `restorecon` during image assembly.
2. **Choose AppArmor** if you target developer workstations, appliances, or minimal embedded distributions where administrators frequently relocate directories, mount `NFS`/`vfat` volumes, and need to confine specific network-facing daemons quickly without maintaining a whole-system policy.
3. **Combine with Landlock and `systemd` sandboxing**: Neither SELinux nor AppArmor replaces per-service `systemd` directives (`DynamicUser=yes`, `ProtectSystem=strict`, `SystemCallFilter=@system-service`) or unprivileged Landlock rulesets embedded directly inside applications. Defense-in-depth stacks `systemd` capability/namespace isolation on top of the distribution's chosen LSM.
