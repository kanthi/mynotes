# Lesson 34 — Configuration and Software Files with SCP and SFTP

## Why this matters on the exam

CCNA 200-301 v2.0 explicitly replaces legacy cleartext TFTP/FTP file transfers with **SCP** and **SFTP** over SSH (TCP 22) for backing up configs and upgrading IOS XE images safely.

## Where files live

Inspect storage on Cisco IOS XE with `show file systems` and `dir flash:`:
- **`flash:` (or `bootflash:`):** Stores IOS XE `.bin` / `.pkg` software images, `vlan.dat`, and local backup configs.
- **`nvram:`:** Stores `startup-config`.
- **`system:`:** Holds `running-config` in RAM.

## Four protocols

| Protocol | Transport & Port | Encrypted? | Auth | Verdict |
|---|---|---|---|---|
| **TFTP** | UDP 69 | **No** (cleartext) | None | Legacy lab/PXE only; avoid in production |
| **FTP** | TCP 21 / 20 | **No** (cleartext) | Username/password | Legacy; exposes credentials & configs |
| **SCP** | **TCP 22 (SSH)** | **Yes** | SSH user/key | **Recommended** for IOS XE automation & backups |
| **SFTP** | **TCP 22 (SSH)** | **Yes** | SSH user/key | **Recommended** for interactive/resumable transfers |

## Client or server?

- **Router as SCP/SFTP Client (most common):** You sit on `HQ-R1#` and pull/push files from a central jump server (`copy running-config scp://...`).
- **Router as SCP Server:** Enable `ip scp server enable` (requires `aaa new-model` and `aaa authorization exec default local` or TACACS+) so Ansible or an admin laptop can push images directly onto `flash:` from outside.

## Back up and restore

Back up `running-config` securely over SCP:
```cisco
HQ-R1# copy running-config scp://netadmin@10.10.30.15/backups/HQ-R1.cfg
```
Restore or merge from SCP (or copy to `startup-config` and reload for a clean full replacement):
```cisco
HQ-R1# copy scp://netadmin@10.10.30.15/backups/HQ-R1.cfg startup-config
HQ-R1# reload
```
*(Remember: `copy ... running-config` **merges** lines—it does not delete existing commands! Use `configure replace flash:backup.cfg` or copy to `startup-config` + reload for an exact rollback.)*

## A software upgrade

Follow a disciplined 5-step upgrade checklist:
1. **Check free space:** `dir flash:` (ensure enough MB for the new `.bin` image).
2. **Transfer securely:** `copy scp://netadmin@10.10.30.15/c9300-iosxe.17.12.bin flash:` (or `sftp://`).
3. **Verify cryptographic checksum (CRITICAL!):**
   ```cisco
   HQ-R1# verify /sha512 flash:c9300-iosxe.17.12.bin
   ```
   Compare the output hash character-for-character against Cisco's published SHA-512 hash!
4. **Set boot variable and save:**
   ```cisco
   HQ-R1(config)# boot system flash:c9300-iosxe.17.12.bin
   HQ-R1(config)# end
   HQ-R1# copy running-config startup-config
   HQ-R1# show boot
   ```
5. **Reload and verify:** `reload`, then check `show version`.

## Troubleshoot

- **Transfer fails immediately:** Check `ip ssh version 2`, TCP 22 reachability, and ACLs.
- **Not enough space on `flash:`:** Remove old unused images (`delete flash:old-image.bin` or `install remove inactive` on Catalyst 9000).
- **Checksum mismatch:** Never reload! Delete the corrupted file and re-transfer.

### Use case: the night with the wrong checksum

During a 2 AM upgrade on `HQ-R1`, the SCP transfer finishes at 100%, but `verify /sha512` returns a different hash than Cisco's release page because the jump host's disk filled up mid-download. Catching the mismatch before `reload` saves NetCo from a bricked edge router stuck in ROMMON.

## Summary

Always use SCP or SFTP over SSH (TCP 22) for config backups and IOS XE image transfers, verify SHA-512 hashes before updating `boot system`, and remember that `copy ... running-config` merges rather than replaces.

## Key Takeaways

- **SCP and SFTP** both run encrypted over **TCP 22 (SSH)**; avoid cleartext TFTP/FTP for configs containing secrets.
- Always run **`verify /sha512`** (or `/md5`) on every uploaded IOS XE image before reloading.
- `copy <src> running-config` **merges**; `configure replace` or `copy <src> startup-config` + `reload` performs a clean replacement.

## Exercise

### Exercise 34 — Prepare a software upgrade

1. In Packet Tracer, connect `HQ-R1` to `FileServer (10.10.30.15)` and check available storage on `HQ-R1` with `show flash:`.
2. Back up `running-config` to `FileServer` (use `copy running-config tftp:` if Packet Tracer's simulated server lacks SCP, and also practice the exact IOS XE `copy running-config scp://...` and `verify /md5` syntax).
3. Verify the boot variable with `show boot` and `show version`.

## Quiz

### Quiz 34 — Secure file transfer

1. Which TCP port do both **SCP** and **SFTP** use by default?
   - A. UDP 69
   - B. TCP 21
   - C. TCP 22
   - D. TCP 443
2. What critical step must you perform immediately after copying a new IOS XE `.bin` image to `flash:` and before reloading?
   - A. `erase startup-config`
   - B. Verify the image hash (`verify /sha512` or `verify /md5`) against Cisco's published checksum
   - C. Disable SSH
   - D. Run `clear ip route *`
3. What happens when you run `copy scp://server/backup.cfg running-config` on a live router?
   - A. It wipes the running config and replaces it completely
   - B. It merges commands from `backup.cfg` into the current `running-config` without removing extra existing lines
   - C. It only updates NVRAM
   - D. It automatically reboots the router
4. Which command lets an external Ansible host push files directly to a Cisco IOS XE router over SCP?
   - A. `ip scp server enable`
   - B. `tftp-server flash:`
   - C. `ip http server`
   - D. `service password-encryption`

### Quiz 34 — Answer key and explanations

1. **C** — Both SCP and SFTP run inside encrypted SSH on TCP port 22.
2. **B** — Verifying the SHA-512/MD5 hash prevents booting a corrupted image into ROMMON.
3. **B** — Copying into `running-config` merges lines; use `configure replace` or copy to `startup-config` + reload for a clean rollback.
4. **A** — `ip scp server enable` activates the IOS XE SCP server daemon.
