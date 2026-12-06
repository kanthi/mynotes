# Jail security and resource limits

## Design lifecycle management around safe recovery

When evaluating jail managers, ask how they represent identity and desired state, limit root privileges, attach optional ZFS datasets, report current state, and resume after a failed upgrade. These are design questions rather than promises that every tool supports them. A manager should make a partial failure diagnosable and recoverable, not require a host reboot as the routine repair path.

The [jail management design discussion](https://gist.github.com/dch/f7ba04a57f3bfca68e77e37e81bff1d1) collects proposals around non-root use, metadata, state reporting, and upgrade recovery. Treat it as a dated issue list, not a specification for current jail behavior.

## Set resource and service policy explicitly

When multiple jails share a host, resource controls can keep one workload from monopolizing CPU or memory. Apply limits with the jail's expected peak and recovery needs in mind, then observe behavior under load; an overly tight cap can make failure look like an application bug. Process priority is a softer scheduling hint and should not be confused with a hard resource boundary.

Ansible can manage jail services if the playbook has a clear host-to-jail execution path. Prefer a supported connection or module interface; shelling into the jail through the host is a compatibility workaround that needs tests against the exact Ansible and FreeBSD versions. The [jail priority example](https://it-notes.dragas.net/2024/07/11/limiting-process-priority-in-freebsd-jail/) and [Ansible service-management comparison](https://tudorr.ro/blog/ansible-service-in-jail/) inspired these cautions.

## Treat the jail boundary as one layer

A jail shares the host kernel, so its isolation model differs from a Linux container built around namespaces and cgroups. Review the privileges granted to the jail, its visible devices and filesystem mounts, its network attachment, and the system calls its workload needs. Keep the host patched and the jail's service account unprivileged; resource limits help contain accidental exhaustion but do not replace authorization boundaries.

If a workload needs a different kernel, device model, or stronger separation, put it in bhyve instead. A dedicated interface and firewall policy can reduce network exposure, while a small read-only base and explicit writable data mounts reduce the damage a compromised service can do. These choices are defense in depth, not a proof that the jail is safe.

The [jail security comparison](https://vermaden.wordpress.com/2025/04/11/freebsd-jails-security/) and [DIY jail tutorial](https://people.freebsd.org/~dch/posts/2022-06-22-diy-jails/) informed this threat-model checklist.

Jails reduce the view and authority of their processes, but their security depends on the host configuration. Treat jail boundaries as one layer in a threat model rather than a guarantee that a compromised service cannot affect anything else.

## Minimize the jail's view

Give each jail only the filesystem mounts it needs. Avoid broad host paths, writable system trees, and shared credentials. Configure `devfs` rules to expose only required devices. Do not grant powerful jail parameters or administrative capabilities just to make an application start.

Run application processes as dedicated unprivileged users. Keep jail management privileges on the host and limit which operators can modify jail definitions. Restrict network reachability as well as filesystem access; a service inside a jail can still attack reachable hosts.

## Bound resource consumption

Use the FreeBSD resource-control mechanisms available in the target release, including `rctl` where configured, to place limits on memory, CPU, process counts, and other resources. Confirm the accounting model and enforcement behavior with a test workload. Limits that are too low can trigger opaque service failures; limits that are too high do not protect the host.

Monitor host pressure, not just jail-local metrics. A jail can exhaust shared resources such as disk space, file descriptors, or network state. Set quotas on ZFS datasets and rotate logs so one workload cannot fill the host filesystem.

## Audit the generated configuration

Higher-level jail tools can obscure the final settings. Inspect the resulting jail parameters, mount table, devfs rules, and network interfaces after provisioning. Keep a minimal image, update it routinely, and practice rebuilding the jail from trusted inputs.
