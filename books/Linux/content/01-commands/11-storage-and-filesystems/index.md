---
title: Intro
---

# Intro

Block devices, partitions, filesystems, mounts, LVM, encryption, integrity checks, and space usage. Destructive tools (`mkfs`, `dd`, `wipefs`, `cryptsetup luksFormat`, `mkswap`) always need identity double-checks.

## Commands in this part

| Command | Role |
|---------|------|
| [`lsblk`](01-lsblk.md) | lsblk lists block devices (disks, partitions, LVM logical volumes, loop devices, ROM) as a tree. |
| [`blkid`](02-blkid.md) | blkid probes block devices for filesystem, RAID, and crypto signatures and prints tags such as TYPE, UUID, and LABEL. |
| [`findmnt`](03-findmnt.md) | findmnt lists or searches mounted filesystems in tree or table form. |
| [`fdisk`](04-fdisk.md) | fdisk creates and edits DOS/MBR and GPT partition tables on block devices. |
| [`mkfs`](05-mkfs.md) | mkfs builds a filesystem on a block device (partition, LV, loop file). |
| [`fsck`](06-fsck.md) | fsck checks and optionally repairs filesystems. |
| [`mount`](07-mount.md) | mount attaches a filesystem (block device, network share, bind path, tmpfs, …) onto a directory in the single Linux… |
| [`umount`](08-umount.md) | umount detaches a mounted filesystem from the directory tree. |
| [`dd`](09-dd.md) | dd copies and converts data at the block level. |
| [`sync`](10-sync.md) | sync flushes filesystem buffers: dirty page cache and pending metadata are written to storage. |
| [`losetup`](11-losetup.md) | losetup associates regular files with loop devices (/dev/loopN) so the kernel can treat an image file like a block… |
| [`duf`](12-duf.md) | duf is a modern, colorful disk usage / free space viewer — a friendlier alternative to df -h. |
| [`dust`](13-dust.md) | dust is a modern du alternative that shows disk usage as a readable tree/bars, helping you find large directories… |
| [`parted`](14-parted.md) | parted creates and modifies partition tables (GPT/MSDOS) on block devices. |
| [`wipefs`](15-wipefs.md) | wipefs probes and can erase filesystem, RAID, or partition-table signatures from a device without zeroing the entire… |
| [`smartctl`](16-smartctl.md) | smartctl (from smartmontools) queries disk S.M.A.R.T. |
| [`pvs`](17-pvs.md) | pvs reports LVM physical volumes (PVs) — disks or partitions initialized with pvcreate and used by volume groups. |
| [`vgs`](18-vgs.md) | vgs reports LVM volume groups (VGs): how physical volumes are pooled and how much space is free for logical volumes. |
| [`lvs`](19-lvs.md) | lvs reports LVM logical volumes (LVs) — the block devices you usually format and mount (/dev/VG/LV or… |
| [`cryptsetup`](20-cryptsetup.md) | cryptsetup manages LUKS (and other) disk encryption: format, open, close, and resize encrypted block devices. |
| [`resize2fs`](21-resize2fs.md) | resize2fs grows or shrinks ext2/ext3/ext4 filesystems. |
| [`tune2fs`](22-tune2fs.md) | tune2fs adjusts tunable parameters on ext2/ext3/ext4 filesystems: labels, UUID, mount-count checks, reserved blocks,… |
| [`ncdu`](23-ncdu.md) | ncdu (NCurses Disk Usage) is an interactive du for finding what consumes space. |
| [`RWF_DONTCACHE`](24-rwf-dontcache.md) | RWF_DONTCACHE is the preadv2/pwritev2/io_uring flag for uncached buffered I/O: bulk reads and writes that do not flood the page cache (XFS 6.15+, ext4 6.17+, NFS 6.18+, block devices 7.3+). |
| [`io_uring`](25-io-uring.md) | io_uring is the shared-ring asynchronous I/O interface: batch many reads and writes into one syscall, tag completions, and fall back when `kernel.io_uring_disabled` or seccomp blocks it. |
| [I/O schedulers](26-io-schedulers-mq-deadline-kyber-bfq.md) | I/O Schedulers: none, mq-deadline, kyber, bfq |
| [tmpfs scratch space](27-tmpfs-scratch-space.md) | tmpfs as Scratch Space (/dev/shm) |
| [io_uring basics](28-io-uring-basics.md) | io_uring Basics without the Ceremony |
| [bind mounts and propagation](29-bind-mounts-and-propagation.md) | Bind mounts and mount propagation: shared, slave, private, unbindable |
| [`btrfs`](30-btrfs.md) | btrfs manages Btrfs subvolumes, snapshots, online checksum scrubs, and true CoW space usage. |
| [`xfs_info` / `xfs_repair`](31-xfs.md) | XFS tools for inspecting geometry, growing mounted XFS volumes (`xfs_growfs`), and repairing unmounted XFS disks. |
| [`fstrim`](32-fstrim.md) | fstrim discards unused blocks on mounted SSDs, NVMe drives, and thin-provisioned VM volumes. |
| [`mkswap` / `swapon`](33-swap.md) | Initialize, activate, prioritize, and deactivate swap partitions or swap files. |

## Suggested starting points

1. See devices: `lsblk`, `blkid`, `findmnt`.
2. Partition: `parted`/`fdisk`, then `mkfs`, `mount`/`umount`.
3. Check/repair & resize: `fsck` / `resize2fs` / `tune2fs` (ext*), `xfs_growfs` / `xfs_repair` (XFS), `btrfs` (Btrfs).
4. LVM trio: `pvs`, `vgs`, `lvs`.
5. Encryption & swap: `cryptsetup`, `mkswap`/`swapon`.
6. Space & SSD maintenance: `duf`/`dust`/`ncdu`, `fstrim`; health: `smartctl`.
7. Bulk I/O & async I/O: `RWF_DONTCACHE` and `io_uring`.

## Related parts

- Files and paths — `df`/`du` at the path layer
- Hardware — `nvme`, `hdparm`, and DMI
- Security — labels on mounted data

Continue with the individual command pages in this part.
