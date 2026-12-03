---
title: 'Troubleshooting: Security Issues'
---

# Troubleshooting: Security Issues

Security controls in a Linux distribution fail across five distinct layers: capabilities and sandboxing, Mandatory Access Control (SELinux/AppArmor), network filtering (`nftables`/eBPF), verified boot and disk encryption (Secure Boot/TPM2/LUKS), and binary hardening. Effective triage isolates which layer rejected the operation before changing any policy.

## Triage Decision Matrix

Start by identifying the exact symptom and querying the kernel subsystem responsible for enforcing that boundary:

| Symptom | Primary Suspect Layer | First Diagnostic Command |
| :--- | :--- | :--- |
| `EPERM` on privileged syscall as root/service | Capabilities / `NoNewPrivs` / `seccomp` | `cat /proc/<pid>/status \| grep -E 'Cap\|Seccomp\|NoNewPrivs'` |
| `EACCES` despite `0644`/`0755` DAC permissions | SELinux or AppArmor MAC | `ausearch -m avc -ts recent` or `dmesg -T \| grep apparmor` |
| Silent packet drop (`tcpdump` sees nothing) | XDP / eBPF ingress or `nftables` | `bpftool net list` and `nft monitor trace` |
| Boot halts before `init` or prompts for recovery key | Secure Boot / TPM2 PCR / LUKS2 | `mokutil --sb-state`, `tpm2_pcrread`, `cryptsetup luksDump` |
| `SIGABRT` (`*** buffer overflow detected ***`) or `SIGILL` | `_FORTIFY_SOURCE=3` or CET/BTI mismatch | `coredumpctl info` / `readelf -n <binary>` |

## Capabilities, Namespaces, and Seccomp Denials

When a `systemd` service or container fails with `Operation not permitted` (`EPERM`) even though it runs as UID 0, inspect its effective and bounding capability sets along with `NoNewPrivs` and `Seccomp` mode:

```bash
# Inspect live capability masks and seccomp state for PID 1234
grep -E '^(Uid|Gid|NoNewPrivs|CapInh|CapPrm|CapEff|CapBnd|CapAmb|Seccomp):' /proc/1234/status

# Decode a hex capability mask (e.g., 0000000000000400) into human-readable names
capsh --decode=0000000000000400
```

Common `systemd` unit sandboxing conflicts:

- **`NoNewPrivs=yes` blocking `setuid` helpers**: Directives like `ProtectSystem=strict`, `PrivateDevices=yes`, or `SystemCallFilter=` implicitly enable `NoNewPrivs=yes`. Any helper binary inside that unit relying on `setuid` (`sudo`, `mount`, `ping` without `CAP_NET_RAW` ambient) fails with `EPERM`. Grant only the required capability via `AmbientCapabilities=CAP_NET_BIND_SERVICE` instead of disabling sandboxing.
- **`Seccomp=2` (filter mode) killing or returning `EPERM`**: Check `journalctl -k` or `ausearch -m seccomp -ts recent` for `SECCOMP` audit records showing the exact `syscall=` number. Translate the syscall number on the target architecture with `ausyscall <num>`.

> [!TIP]
> To test whether a `systemd` unit's sandboxing causes a failure without guessing, run `systemd-analyze security <unit>.service` to list active restrictions, and use `strace -f -e trace=%file,%process,capset,prctl <cmd>` in a staging environment to pinpoint the failing syscall.

## Mandatory Access Control: SELinux and AppArmor

When standard UNIX `rwx` permissions allow access (`ls -l` looks correct) but the kernel returns `Permission denied` (`EACCES`), check the active LSM.

### SELinux Diagnostics

```bash
# Check enforcement mode (Enforcing, Permissive, Disabled)
getenforce

# Query recent AVC denials from auditd
ausearch -m avc,user_avc -ts recent

# Verify file contexts against policy (mismatched labels cause most denials)
matchpathcon -V /var/lib/myservice/*
```

If files were copied with `mv` or extracted from a tarball without preserving `security.selinux` extended attributes, restore labels with `restorecon -Rv /var/lib/myservice` before touching policy.

> [!CAUTION]
> Never blindly pipe `ausearch` output into `audit2allow -M myfix && semodule -i myfix.pp`. `audit2allow` generates rules for *everything* denied—including symptoms of a mislabeled directory or a compromised process. Always read the `.te` file first and fix file labels (`semanage fcontext` + `restorecon`) or booleans (`setsebool -P`) before writing custom policy modules.

### AppArmor Diagnostics

```bash
# List loaded profiles and whether they are enforce or complain mode
aa-status

# Inspect kernel audit log for DENIED events
journalctl -k --grep='apparmor="DENIED"' --since "15 minutes ago"

# Temporarily switch a single profile to complain mode to collect all denials
aa-complain /etc/apparmor.d/usr.sbin.nginx
```

Review denials with `aa-logprof`, update the profile in `/etc/apparmor.d/`, and switch back with `aa-enforce`.

## `nftables` and eBPF Network Filtering

### Tracing `nftables` Packet Drops

When traffic disappears inside Netfilter, attach a temporary trace rule to a high-priority `prerouting` or `input` chain instead of guessing which rule matched:

```bash
# Add a temporary trace chain (filter by source IP or port to avoid flooding)
nft add table inet debug_trace
nft 'add chain inet debug_trace prerouting { type filter hook prerouting priority -350; }'
nft add rule inet debug_trace prerouting ip saddr 10.20.1.50 tcp dport 443 meta nftrace set 1

# Stream live packet verdicts (rule handle, verdict, and chain)
nft monitor trace

# Remove the trace table immediately after diagnosis
nft delete table inet debug_trace
```

If `nft monitor trace` shows packets entering `prerouting` and `input` but `ct state invalid drop` triggers, inspect connection tracking state with `conntrack -E` and check `/proc/sys/net/netfilter/nf_conntrack_count` against `nf_conntrack_max`. Asymmetric routing (SYN arrives on `eth0`, SYN-ACK leaves `eth1`) also marks packets `invalid` unless `net.ipv4.conf.all.rp_filter` and conntrack are aligned.

### Debugging eBPF and XDP Drops

If `tcpdump -i eth0` shows **zero** packets while an external sender transmits, an XDP program is dropping frames in the NIC driver before `sk_buff` allocation:

```bash
# List all XDP and tcx programs attached to network interfaces
bpftool net list

# Dump all loaded eBPF programs and their IDs
bpftool prog list

# Inspect maps (e.g., drop counters or blocklists) for a specific program
bpftool map list
bpftool map dump id <map_id>
```

If an eBPF program fails to load on a distribution kernel update, verify that `CONFIG_DEBUG_INFO_BTF=y` is enabled in `/boot/config-$(uname -r)` and inspect verifier rejection logs by loading with `bpftool -d prog load ...`. See [Network Security: nftables and eBPF](05-network-security-nftables-ebpf.md) for XDP verifier constraints.

## Secure Boot, TPM2, and LUKS2 Failures

### Secure Boot Verification Chain

When firmware refuses to boot a kernel or shim (`Security Violation` / `Verification failed`):

```bash
# Check Secure Boot state from userspace
mokutil --sb-state

# Verify PE/COFF Authenticode signatures on shim, GRUB, and kernel/UKI
sbverify --list /boot/efi/EFI/distro/vmlinuz.efi

# Check enrolled Machine Owner Keys (MOK)
mokutil --list-enrolled
```

If `sbverify` reports `No signature table present` or an untrusted signer, re-sign the UKI/kernel with `sbsign` using the distribution or MOK key, or enroll the public `.der` certificate via `mokutil --import`. See [Secure Boot and Chain of Trust](03-secure-boot-and-chain-of-trust.md).

### TPM2 Auto-Unlock Dropping to Passphrase Prompt

When `systemd-cryptenroll` fails to unseal a LUKS2 volume after a kernel, initramfs, or firmware update, the TPM2 PCR values no longer match the sealed policy:

```bash
# Inspect LUKS2 keyslots and TPM2 token metadata
cryptsetup luksDump /dev/nvme0n1p3

# Read current SHA-256 PCR banks
tpm2_pcrread sha256:0,7,9,11
```

- **PCR 7 changed**: Secure Boot state or DB/DBX/MokList certificates changed (common after `fwupd` `dbx` updates).
- **PCR 9 or 11 changed**: Kernel, initramfs, or kernel command line changed. In production, bind `systemd-cryptenroll` to **PCR 7** (Secure Boot policy) plus **PCR 11** via signed PCR policies (`systemd-pcrlock` or `ukify` `--pcr-public-key`), rather than raw PCR 9 hashes that break on every kernel upgrade. See [Full-Disk Encryption with LUKS](04-full-disk-encryption-luks.md).

## Hardening and Runtime Binary Failures

When hardened binaries crash immediately after a toolchain or package rebuild:

- **`*** buffer overflow detected ***: terminated` (`SIGABRT`)**: `_FORTIFY_SOURCE=3` caught an out-of-bounds write or dynamic buffer size mismatch. Capture the backtrace with `coredumpctl debug` and inspect the offending `memcpy`/`snprintf` call site.
- **`SIGILL` or `#CP` (`Control Protection`) fault**: A binary compiled with `-fcf-protection=full` (x86_64) or `-mbranch-protection=standard` (AArch64) jumped to an indirect target lacking `endbr64` / `bti`, or executed an instruction unsupported by the target CPU baseline (e.g., AVX2 compiled into a generic `x86-64-v2` package). Inspect ELF notes with `readelf -n <binary>`.
- **Symbol resolution failures under Full RELRO (`-Wl,-z,now`)**: Because all PLT symbols resolve at `dlopen()`/startup instead of lazily on first call, a missing optional shared library symbol aborts startup immediately. Diagnose with `LD_DEBUG=bindings,files <binary>`. See [Hardening the Build Process](06-hardening-the-build-process.md).
