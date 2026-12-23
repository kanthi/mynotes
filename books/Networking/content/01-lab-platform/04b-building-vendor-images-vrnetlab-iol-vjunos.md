---
title: "Building Vendor Lab Images with vrnetlab: Cisco IOL and Juniper vJunos-router"
---

# Building Vendor Lab Images with vrnetlab: Cisco IOL and Juniper vJunos-router

Container-native network operating systems such as Arista cEOS or Nokia SR Linux ship as ready-to-import container filesystems—one `docker import` or registry pull and Containerlab can boot them in seconds. Commercial router platforms from Cisco and Juniper rarely work that way. Cisco's **IOS on Linux (IOL / IOL-L2)** ships as a compressed archive inside a multi-gigabyte Cisco Modeling Labs (CML) reference ISO, while Juniper's **vJunos-router** ships as a 3.8 GB KVM `qcow2` virtual machine disk.

Before `netlab` or Containerlab can orchestrate those platforms alongside container-native nodes, you have to package them into Docker images using **[vrnetlab](https://github.com/srl-labs/vrnetlab)** (the `srl-labs` fork maintained for Containerlab).

## How vrnetlab Packages Different Platform Types

`vrnetlab` provides a per-vendor directory containing a `Makefile`, `Dockerfile`, and launcher scripts. Drop the vendor artifact into the right folder, run `make`, and `vrnetlab` produces a tagged container image that Containerlab can wire into virtual Ethernet links.

Despite sharing the same workflow, Cisco IOL and Juniper vJunos-router represent opposite ends of the runtime spectrum:

| Platform | Underlying Runtime | Host Requirement | Typical SSH Ready Time | Footprint |
| :--- | :--- | :--- | :--- | :--- |
| **Cisco IOL / IOL-L2** | Native Linux IOS XE process (no hypervisor) | Standard Linux Docker host | ~20–30 s | ~620–720 MB image; low RAM |
| **Juniper vJunos-router** | Full KVM/QEMU VM wrapped in a container | Bare-metal `/dev/kvm` (4 vCPUs, 5 GB RAM per node) | ~100–120 s | ~3.8 GB qcow2; 100 Mbps lab cap |

Clone the `srl-labs/vrnetlab` repository once and reuse the same checkout for all vendor image builds:

```bash
git clone https://github.com/srl-labs/vrnetlab.git ~/images/vrnetlab
```

## Packaging Cisco IOL and IOL-L2

> [!IMPORTANT]
> **Licensing boundary**: Cisco distributes IOL and IOL-L2 inside the Cisco Modeling Labs (CML) reference platform ISO, and Cisco's CML documentation restricts those images to use within CML. Running them under Containerlab is outside CML's stated license scope. Verify your organization's entitlement before building; if IOL is off-limits, every multi-vendor lab pattern in this book also works with container-native platforms such as FRR, SR Linux, or cEOS.

### 1. Obtain and Verify the Reference Platform ISO

The CML Free tier provides the reference platform bundle (`refplat-<date>-free-iso.zip`, ~3.0 GB) without requiring you to install CML itself. Unpack the archive into a staging directory:

```bash
mkdir -p ~/images/cml && cd ~/images/cml
unzip ~/refplat-20260409-free-iso.zip
```

The bundle ships with Cisco's release signing certificate (`.pem`), detached `.signature` file, and `cisco_x509_verify_release.py3`. Always verify the certificate chain and SHA-512 signature before extracting binaries:

```bash
./cisco_x509_verify_release.py3 \
  -e CML-IMG-REL-CCO_RELEASE.pem \
  -i refplat-20260409-free.iso \
  -s refplat-20260409-free.iso.signature \
  -v dgst -sha512 --failExpiredCerts
```

### 2. Extract IOL Without Root Using `osirrox`

All CML reference images live under `/virl-base-images/` inside the ISO. Rather than loop-mounting the ISO as `root`, inspect and extract the router (`iol-xe-*`) and Layer 2 switch (`ioll2-xe-*`) directories with `osirrox` (from the `xorriso` package):

```bash
# Inspect available images inside the ISO
osirrox -indev refplat-20260409-free.iso -ls /virl-base-images

# Extract the router and L2 switch directories (skip the serial variant)
osirrox -indev refplat-20260409-free.iso \
  -extract /virl-base-images/iol-xe-17-18-02 iol-xe-17-18-02 \
  -extract /virl-base-images/ioll2-xe-17-18-02 ioll2-xe-17-18-02
```

Each extracted folder contains a `.tar.gz` archive (~80–100 MB) and a small CML YAML definition. Only the `.tar.gz` archive is needed for `vrnetlab`.

> [!NOTE]
> Older CML 2.9 (and earlier) reference ISOs ship IOL as an uncompressed binary (`x86_64_crb_linux-adventerprisek9-ms`) rather than a `.tar.gz`. For those builds, rename the binary to `cisco_iol-<version>.bin` (or `cisco_iol-L2-<version>.bin` for the switch image) before placing it in `vrnetlab/cisco/iol/` so the `Makefile` can parse the version tag.

### 3. Build Both Images with `vrnetlab`

Copy the `.tar.gz` archives into `vrnetlab/cisco/iol/` **without renaming them**—the `Makefile` derives the Docker tag directly from the filename—and run `make`:

```bash
cp ~/images/cml/iol-xe-17-18-02/iol-xe-17-18-02.tar.gz \
   ~/images/cml/ioll2-xe-17-18-02/ioll2-xe-17-18-02.tar.gz \
   ~/images/vrnetlab/cisco/iol/

cd ~/images/vrnetlab/cisco/iol
make
```

A single `make` invocation loops over every archive in the directory and builds both `vrnetlab/cisco_iol:<version>` and `vrnetlab/cisco_iol:L2-<version>`:

```bash
docker images vrnetlab/cisco_iol
```

### 4. Register Custom Image Tags in `netlab`

`netlab` ships with default image version strings that frequently lag behind the newest CML reference ISO. Check what `netlab` expects first:

```bash
netlab show images -d iol
```

Avoid using `docker tag` to spoof an older version string—the next `netlab` upgrade will break that workaround. Instead, record your actual built tags in `~/.netlab.yml` using `netlab defaults --user`:

```bash
netlab defaults --user --yes devices.iol.clab.image=vrnetlab/cisco_iol:17.18.02
netlab defaults --user --yes devices.ioll2.clab.image=vrnetlab/cisco_iol:L2-17.18.02
```

Every `netlab` topology you launch under your user account now selects your local tags automatically.

## Packaging Juniper vJunos-router

Juniper provides **vJunos-router** free for non-production lab use (one Routing Engine and one FPC, rate-limited to 100 Mbps across all interfaces). Unlike IOL, it runs as a full KVM virtual machine inside the container.

### 1. Verify Bare-Metal KVM Support

Before downloading the ~3.8 GB `qcow2` disk from Juniper's support portal (`support.juniper.net/support/downloads/?p=vjunos-router`), confirm that `/dev/kvm` is present and check whether the host is bare metal (Juniper does not support nested virtualization for vJunos-router):

```bash
ls -l /dev/kvm
systemd-detect-virt   # Returns "none" on bare metal
```

Download the KVM `qcow2` image (for example, `vJunos-router-26.2R1.7.qcow2`) and verify its SHA-256 checksum against Juniper's published digest.

### 2. The AMD `svm` Patch Trap (and Auditing Before Running)

On Intel hosts (`vmx` CPU flag), the downloaded `qcow2` works as-is. On AMD Ryzen, Threadripper, and EPYC hosts, however, `/home/pfe/junos/start-junos.sh` inside the disk image only checks `/proc/cpuinfo` for `vmx` and ignores AMD's `svm` flag—causing the VM to refuse to boot.

`vrnetlab`'s default `Makefile` target for `vJunos-router` works around this by pulling `ghcr.io/birbnetworks/vjunos-amd-enable:latest` and running it with `--cap-add SYS_ADMIN`, `--device /dev/kvm`, and a read-write bind mount of your `qcow2` image. Rather than blindly granting elevated host privileges to a mutable `:latest` tag from a third-party registry, clone the small repository, audit the single `virt-edit` line, build it locally, and verify the resulting change with `virt-cat` (from `guestfs-tools`):

```bash
# Audit and build the patcher locally
git clone https://github.com/birbnetworks/vjunos-amd-enable.git
cd vjunos-amd-enable
docker build -t vjunos-amd-enable:local .

# Patch the qcow2 image locally
docker run --rm --cap-add SYS_ADMIN --device /dev/kvm \
  -v "$(pwd)/vJunos-router-26.2R1.7.qcow2:/vJunos.qcow2:rw" \
  vjunos-amd-enable:local

# Confirm start-junos.sh now checks both vmx and svm
virt-cat -a vJunos-router-26.2R1.7.qcow2 /home/pfe/junos/start-junos.sh | grep CPU_FLAG=
```

Expected output:

```text
CPU_FLAG=$(cat /proc/cpuinfo | grep -ci "vmx\|svm")
```

### 3. Build Without Re-Triggering the Remote Patcher

Copy the verified `qcow2` into `vrnetlab/juniper/vjunos-router/` and run `make docker-image` (instead of bare `make`) so `vrnetlab` skips the upstream `enable-amd-svm-on-images` pull target:

```bash
cp vJunos-router-26.2R1.7.qcow2 ~/images/vrnetlab/juniper/vjunos-router/
cd ~/images/vrnetlab/juniper/vjunos-router
make docker-image
```

Register the resulting tag in `~/.netlab.yml`:

```bash
netlab defaults --user --yes devices.vjunos-router.clab.image=vrnetlab/juniper_vjunos-router:26.2R1.7
```

## Validating All Three Vendors in One `netlab` Topology

Once `vrnetlab/cisco_iol`, `vrnetlab/cisco_iol:L2-*`, `vrnetlab/juniper_vjunos-router`, and Arista `ceos` are registered in `~/.netlab.yml`, verify them together in a single four-node OSPF and BGP topology:

```yaml
# topology.yml
provider: clab
module: [ ospf, bgp ]

bgp:
  as: 65001

nodes:
  r1:
    device: iol
  sw1:
    device: ioll2
    module: [ vlan ]
  r2:
    device: vjunos-router
  r3:
    device: eos
    bgp.as: 65002

links:
  - r1:
    sw1:
  - sw1:
    r2:
  - r2:
    r3:
```

Launch, wait for `netlab` to push initial OSPF/BGP configurations once each node answers SSH, verify routing tables across vendors, and tear down cleanly:

```bash
netlab up
netlab connect r1 --show "ip route"
netlab connect r2 --show "route"
netlab connect r3 --show "ip bgp summary"
netlab down --cleanup
```

Expect `iol` and `eos` to reach SSH in under 30 seconds while `vjunos-router` takes roughly 1.5–2 minutes to finish booting its Routing Engine and forwarding plane.

## Related Chapters

- [Containerlab Fundamentals](03-containerlab-fundamentals.md) — Core Containerlab workflow and topology syntax.
- [Netlab Fundamentals](03b-netlab-fundamentals.md) — Abstracting vendor device configs and multi-vendor provisioning with `netlab`.
- [Free Image Matrix & Resources](04-free-image-matrix.md) — Comparing free, container-native, and VM-based NOS images.
- [Cisco Catalyst 9800-CL in Containerlab](04c-cisco-catalyst-9800-cl-containerlab.md) — Adapting a custom `vrnetlab` launcher for an unsupported IOS XE appliance.

## Additional Resources

- [Labs as Code, Part 3: Build Cisco IOL and Juniper vJunos Images for netlab (RouterJockey)](https://routerjockey.com/labs-as-code-part-3/) — Original step-by-step build walkthrough and verification notes.
- [srl-labs/vrnetlab](https://github.com/srl-labs/vrnetlab) — Upstream container-packaging Makefiles and launchers for Containerlab.
