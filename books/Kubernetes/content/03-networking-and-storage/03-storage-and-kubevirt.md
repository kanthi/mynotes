# Volumes, CSI, and KubeVirt

## Use KubeVirt when virtual machines need cluster placement

KubeVirt can place VMs alongside Pods and makes Kubernetes storage, networking, policy, and scheduling available to them. A useful case is a development or test fleet that needs many repeatable guest environments or large-scale failure simulation. It adds VM controllers, image imports, persistent disks, and guest lifecycle work to the cluster, so it is a poor fit when a separate hypervisor already solves the problem simply.

Cloudflare describes using KubeVirt for multi-tenant development environments, kernel and network testing, and failure simulations. Their [KubeVirt deployment case study](https://blog.cloudflare.com/leveraging-kubernetes-virtual-machines-with-kubevirt/) is an example of a workload that benefits from the integration.

## Model a multi-service home stack as separate workloads

A home media or automation stack is a useful lab for learning namespace boundaries, persistent claims, Secrets, and internal Services. Give each application only the data it needs, make download and library paths explicit, and separate internet-facing access from internal service traffic. A chart that works on one machine still needs backup, restore, and upgrade tests before it can be considered dependable.

The [media-stack deployment guide](https://blog.devops.dev/the-ultimate-arr-stack-guide-for-kubernetes-radarr-jackett-qbittorrent-part-1-f372f9a83316) is an example of the storage and service relationships to inspect.

## Compare storage by behavior, not product labels

When choosing a cluster storage system, compare the failure domain, attach semantics, read/write mode, latency, expansion, snapshots, and recovery path. A replicated block system, distributed filesystem, and cloud-provider disk can all satisfy a PVC while behaving very differently during a node or zone loss. Run a benchmark that matches the application and test restore; a product's advertised throughput is not a substitute for that exercise.

The [cloud-native storage overview](https://freedium-mirror.cfd/medium.com/devops-ai-decoded/top-7-cloud-native-storage-solutions-for-kubernetes-in-2026-90b40071da16) is useful as a shortlist, but make the decision from current project support and the team's operating capacity.

## Distinguish temporary, projected, and durable data

`emptyDir` gives containers in a Pod shared scratch space that disappears with the Pod. Projected volumes assemble configuration and identity inputs such as ConfigMaps, Secrets, and service-account data. A PVC requests storage with a lifecycle that can outlive one Pod. Choose among them based on whether the data must survive rescheduling, not based only on which volume is easiest to mount.

For every durable claim, record its storage class, access behavior, backup method, and restore target. Do not assume a volume snapshot is application-consistent or independent of the underlying storage failure. The [Kubernetes volume guide](https://freedium-mirror.cfd/medium.com/beyond-localhost/kubernetes-volumes-explained-the-complete-guide-to-persistent-ephemeral-projected-csi-storage-384f8c8e9d39) covers the major volume classes and CSI use cases.

## Follow a KubeVirt disk from image to guest

For an imported VM image, trace each stage: the DataVolume request, the importer or clone operation, the target PVC, and the guest's disk attachment. A stuck VM often reflects an unbound claim, missing storage class, incompatible volume mode, or import failure rather than a bootloader problem inside the guest. Check the DataVolume conditions and PVC events before changing the VM definition.

Choose a cloud-native storage provider by its access mode, topology behavior, recovery tools, and operational burden. Block storage, shared filesystems, and distributed storage solve different problems; compare them with the workload's durability and latency needs, and test node loss plus restore. The [KubeVirt storage internals walkthrough](https://freedium-mirror.cfd/blogs.learningdevops.com/kubevirt-storage-internals-how-cdi-datavolumes-and-pvcs-wire-up-to-a-running-vm-d4de5d7d6c14) follows this request path.

Persistent storage in Kubernetes is assembled from PersistentVolumeClaims, PersistentVolumes, StorageClasses, and a storage provider. The CSI driver performs attach, mount, and volume lifecycle operations; the application still owns data consistency and backup requirements.

## Match access mode and lifecycle

Choose a StorageClass based on durability, latency, topology, and the workload's access pattern. A `ReadWriteOnce` volume is typically attached to one node at a time; it does not automatically mean one Pod. Confirm the behavior of the provider before designing failover around an access mode.

StatefulSets can provide stable identities and volume claims, but they do not replace database replication or backup. Test detach, reattach, node loss, and restore. A snapshot stored in the same failure domain is not a complete backup.

## KubeVirt is a separate workload model

KubeVirt runs virtual machines as Kubernetes-managed resources. Its data-import components can populate PVCs from images or external sources, while the storage class and network still determine the VM's operational behavior. Confirm the VM disk format, import status, boot mode, and PVC binding before troubleshooting the guest OS.

Do not add virtual machines to a cluster merely to make the platform more comprehensive. Use KubeVirt when Kubernetes-based lifecycle and scheduling provide a concrete benefit. For a simple lab VM, a conventional hypervisor may be easier to operate.

A Cloudflare engineering case describes using Kubernetes-managed VMs for development and test workloads, including reproducing scale and failure scenarios. The pattern is most compelling when a team already operates Kubernetes and wants VM lifecycle alongside containers; it does not remove the need to size the virtualization nodes, isolate tenants, and plan VM storage and network recovery. See [Cloudflare's KubeVirt experience](https://blog.cloudflare.com/leveraging-kubernetes-virtual-machines-with-kubevirt/).
