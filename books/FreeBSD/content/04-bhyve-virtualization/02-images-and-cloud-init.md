# Images and cloud-init

## Find images that match the target provider

Cloud images differ in disk format, boot mode, and the metadata mechanism they expect. Before importing one, verify the publisher, checksum, release, and provider compatibility, then test first boot and console recovery. The [BSD cloud image directory](https://bsd-cloud-image.org/) is a discovery resource; confirm each image's current provenance and support status before using it for a production host.

## Treat cloud support as a platform integration

FreeBSD can run in cloud environments, but image formats alone do not guarantee a usable instance. The provider must support the guest's boot path, console, network devices, metadata source, and storage drivers. When evaluating a platform, test the complete lifecycle: create from a clean image, inject SSH keys and network configuration, reboot, resize if needed, and recover through the provider console. Supporting FreeBSD also means testing updates and reporting regressions upstream rather than assuming Linux defaults will transfer directly.

For personal or small deployments, an official VM image or a reviewed installation script can shorten setup. Verify image provenance and checksums, inspect what an install script will erase, and keep a console recovery path before writing to a disk. The [cloud support discussion](https://www.daemonology.net/blog/2025-11-08-How-to-support-FreeBSD-on-your-cloud.html) and [one-command installer walkthrough](https://vermaden.wordpress.com/2024/11/10/install-freebsd-with-one-command/) inform this checklist.

## Check cloud-init modules and data sources

Cloud-init behavior depends on the modules enabled in its boot stages and on the data source that can read instance metadata or user data. When a setting appears to be ignored, inspect the installed configuration and logs before changing the image: the relevant module may not be enabled, or the platform's data source may not be available. Keep first-boot identity, SSH keys, and network setup in a controlled bootstrap path, then hand ongoing configuration to Ansible or another management system.

Test the image on the same hypervisor or cloud API that will use it. The [FreeBSD cloud-init notes](https://people.freebsd.org/~dch/posts/2024-07-25-cloudinit/) and [cloud image preparation walkthrough](https://community.ops.io/jmarhee/preparing-a-freebsd-cloud-image-with-cloud-init-22lh) informed this checklist.

Reusable images make VM provisioning faster, but they need unique identity and first-boot configuration. Keep the source image immutable and place per-instance changes in cloud-init or another explicit provisioning layer.

## Prepare a clean image

Use a supported FreeBSD cloud image or build one from a documented image pipeline. Before cloning, remove machine-specific identifiers and stale host keys as the image process requires. Keep checksums and provenance beside the image so an unexpected replacement is detectable.

Cloud-init support varies by image and platform. Verify which datasource is available and which modules the image enables. Test user creation, SSH keys, hostname, network configuration, package setup, and reboot behavior before basing a fleet on the template.

## Make provisioning idempotent

Separate image creation from guest configuration. The image should provide a predictable base; cloud-init or Ansible should configure the instance-specific state. Avoid copying private keys into the image. Store secrets in a dedicated secret channel, not user-data that may be retained in guest metadata.

For a lab, a one-command install script can be convenient, but it must show what it changes and allow recovery if a mirror or network request fails. For remote hosts, keep a console or rescue route available while testing network and boot changes.
