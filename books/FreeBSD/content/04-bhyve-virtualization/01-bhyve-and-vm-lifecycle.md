# bhyve, vm-bhyve, and VM lifecycle

## Keep a recovery path when adding a VM dashboard

Graphical managers can make guest status and lifecycle operations easier to discover, while tools such as `vm-bhyve` and small scripts fit a terminal-driven workflow. A minimal FreeBSD micro-VM image can also be useful for disposable tests. In each case, verify which component owns the guest definition, disk image, and network setup. Export or back up those inputs so recovery does not depend on a particular control panel being available.

The [Sylve interface](https://github.com/AlchemillaHQ/Sylve), [BVCP control panel](https://bhyve.npulse.net/installation), and [smolBSD micro-VM project](https://smolbsd.org/) show different management and image-building approaches.

## Put VM disks on datasets with a clear lifecycle

Keeping each guest's disks in a named ZFS dataset makes snapshots, space accounting, and backup selection easier to understand. The management layer can be `vm-bhyve` or a small helper, but document where its configuration and disk files live. Take a consistent snapshot before risky upgrades and copy critical images to a separate host; snapshots on the same pool do not protect against pool loss.

Control panels can help with routine operations, but retain a CLI recovery path and test guest start-up after restoring a disk. The [bhyve-on-ZFS example](https://nafn.de/blog/freebsd-bhyve-vm-on-zfs/) and [vm-bhyve operations guide](https://gyptazy.com/howto-managing-vm-on-freebsd-with-bhyve-and-vm-bhyve/) provide implementation context.

## Use management helpers without hiding VM state

Tools around bhyve can list guests, report disk use, and simplify routine start and stop operations. A paused VM process can save host resources during interactive work, but the guest's clock may lag behind real time; ensure time synchronization resumes correctly before relying on time-sensitive services. Keep the underlying VM configuration and storage paths understandable so helper scripts remain optional conveniences rather than the only way to recover a machine.

See the [bhyve companion-tool notes](https://vermaden.wordpress.com/2024/06/23/freebsd-bhyve-companion-tools/) for examples of these operator conveniences.

bhyve uses hardware virtualization to run guests with their own kernels. It complements jails: use a jail for low-overhead services sharing the host kernel, and a VM when you need a different operating system or stronger kernel separation.

## Plan storage and networking

![FreeBSD bhyve hypervisor and VM stack](../../images/diagram-freebsd-bhyve-vm-stack.svg)

Store VM disks in a dataset with a quota and backup policy. Raw files and ZFS-backed volumes have different operational trade-offs; choose a format that your management tools can snapshot and restore reliably. Keep guest images and writable disks separate so you can replace a template without destroying state.

For networking, a bridge connects guest interfaces to a host or external network. A tap interface, bridge membership, and host firewall rules must be ready before the guest starts. If using NAT, document the forwarding and DNS behavior so a VM that boots successfully is also reachable in the intended way.

## Use management tools for repeatability

`vm-bhyve` provides templates and lifecycle commands that make common guest operations easier to reproduce. Companion tools such as BVCP or Sylve can add a web interface, but the underlying VM configuration and storage remain the source of truth. Keep a text-based copy of important VM definitions so recovery does not depend on one UI.

Test start, stop, console access, guest-agent behavior, and snapshot restoration. Ensure the host has enough memory and CPU headroom for guests, and make the boot order explicit. A VM should not be considered highly available merely because it can restart on one host.
