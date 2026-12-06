# Orchestrating jails and OCI workloads

## Combine configuration management with jail scheduling

Ansible can establish the host and manage jail definitions, while Pot provides an image-oriented workload layer and Nomad can place workloads across multiple hosts. I keep these responsibilities distinct: Ansible configures the platform, the jail manager owns instance lifecycle, and the scheduler decides placement. Avoid running competing controllers against the same jail, and ensure a failed host can be rebuilt from versioned inputs rather than from undocumented state.

The [virtual datacenter with Ansible and Pot](https://honeyguide.eu/posts/ansible-pot-foundation/) and [Nomad cluster provisioning notes](https://klarasystems.com/articles/cluster-provisioning-with-nomad-and-pot-on-freebsd/) provide deployment examples. For image construction, pin the FreeBSD release and verify the result in a disposable VM; the [custom image overview](https://klarasystems.com/articles/building-customized-freebsd-images/) introduces that workflow.

## Build OCI images with FreeBSD constraints in mind

Buildah and Podman can work with OCI image formats on FreeBSD, making it possible to produce and run some containerized applications without a Linux host. Compatibility still depends on the image's system-call and filesystem expectations. Prefer small images with known dependencies, test the exact workload on the target release, and do not assume that an image that builds will behave like it does under a Linux kernel.

The [FreeBSD-native OCI build walkthrough](https://honeyguide.eu/posts/build-own-containers-buildah-podman-freebsd/) is an example of this boundary.

## Pick a jail manager that matches the workflow

Bastille, AppJail, and `jailer` all reduce the amount of lifecycle work done by hand, but their configuration models and networking defaults differ. I would choose one, make its release and network settings explicit, and keep jail definitions in version control. Before using a manager to host a public service, rehearse create, update, snapshot, rollback, and destroy operations on disposable data. A UI can help with discovery, while a CLI remains valuable for reproducible automation and recovery.

Rocinante can complement jail tooling with configuration management, and a Nomad-plus-Pot design can coordinate workloads across hosts. Avoid letting two tools both own the same jail lifecycle. These [Bastille platform notes](https://bastillebsd.org/platform/), [jailer guide](https://jailer.dev/), [AppJail Director example](https://dtxdf.github.io/post/how-to-install-gitea-on-freebsd-using-appjail-director/), and [Rocinante project](https://github.com/BastilleBSD/rocinante) are useful starting points for comparing approaches.

## Choose image and lifecycle tools deliberately

FreeBSD jail managers such as Bastille and AppJail provide repeatable lifecycle operations; Pot adds an image-oriented workflow that can pair with Nomad for multi-host scheduling. OCI tools can build or run compatible images, but the host still supplies the FreeBSD kernel. Before adopting an image, check its filesystem assumptions, required kernel interfaces, and entrypoint behavior. Keep image construction, jail configuration, persistent data, and scheduling as explicit layers so a tool upgrade does not silently change all of them at once.

For simple deployments, a versioned jail definition and a small update script may be easier to reason about than a scheduler. For a fleet, test placement, health checks, host loss, and rescheduling before calling the system highly available. The [FreeBSD OCI overview](https://people.freebsd.org/~dch/posts/2024-12-04-freebsd-containers/), [FreeBSD Foundation introduction](https://freebsdfoundation.org/blog/oci-containers-on-freebsd/), and [Pot and Nomad orchestration paper](https://papers.freebsd.org/2020/fosdem/pizzamig-orchestrating_jails_with_nomad_and_pot/) are useful implementation references.

Jail managers such as Bastille and AppJail simplify repeatable creation and lifecycle operations. Pot adds an image-oriented model suited to building and orchestrating jail-based workloads, including integration with schedulers such as Nomad. These tools solve overlapping problems, so choose one based on the workflow you need rather than layering managers without a clear boundary.

## Keep images and configuration reproducible

Define the jail release, packages, configuration, and persistent mounts as code. A rebuilt jail should not depend on undocumented changes made after its first boot. Keep data outside the image and provide a way to update the base without losing application state.

OCI-compatible tools such as Buildah and Podman can build or consume OCI images on FreeBSD, but compatibility is not identical to Linux containers. FreeBSD jails still use the FreeBSD kernel; an OCI image supplies a filesystem and metadata, not a Linux kernel. Validate the image's expected system calls, filesystem layout, and entrypoint before relying on it.

## Add a scheduler only when needed

Nomad can schedule workloads across hosts and can integrate with jail-oriented drivers. A scheduler introduces a control plane, service discovery, health checks, and failure behavior that the operator must maintain. Start with a single-host jail manager for a small lab; move to multi-host orchestration when placement, rescheduling, or service discovery is a real need.

Keep the scheduler's privileges narrow. Its client should be able to create and supervise the intended workload, not administer the entire host without constraint. Test node loss, image update, and persistent volume behavior before calling the deployment resilient.
