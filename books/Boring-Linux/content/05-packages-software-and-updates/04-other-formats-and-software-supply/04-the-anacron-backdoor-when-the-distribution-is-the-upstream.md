# The anacron Backdoor: When the Distribution Is the Upstream

On 24 December 2026, Google Security disclosed a deliberate backdoor in Debian's `anacron` package, tracked as CVE-2026-159651. anacron is the small scheduler that runs daily, weekly and monthly jobs a machine missed while it was switched off (see [Timers, Cron and Anacron](../../06-services-systemd-and-scheduled-work/03-unit-configuration-and-activation/03-timers-cron-and-anacron.md)), and it runs as root. The backdoored versions, 2.3-46 through 2.3-53, had been in Debian testing and unstable for about a year, had flowed into Kali Linux rolling, and shipped by default in the Ubuntu 26.10 desktop. Debian 12 and 13 and Ubuntu's LTS releases were never affected. No exploitation has been reported, and the payload the backdoor was built to run remains unknown.

This chapter is not really about anacron. It is about a supply-chain shape every Linux operator should recognise: a quiet package where the distribution *is* effectively the upstream, a plausible feature request, a large patch from the requester, and malicious code hidden inside a part of the diff nobody reads closely — an error message.

## How it got in

The original anacron project has been quiet for years, so Debian's packaging repository is where the code actually lives and evolves; derivatives import from there. In November 2025 a contributor filed a Debian bug asking anacron to verify the hashes of its job scripts — a reasonable-sounding integrity feature — and then supplied the implementation. The change, merged in December 2025, added hash-checking support across several files. Buried in it was the trap.

That sequence is worth memorising because it inverts the usual review instinct. A security-flavoured feature ("check hashes before running scripts") lowers reviewers' guard precisely where it should raise it: new code that parses configuration, handles hashes and decides what executes as root is exactly where a backdoor wants to live. The requester writing the fix is normal in open source and usually healthy; here it meant the person who framed the problem also controlled the shape of the solution, with no independent design review in between.

## How it hid

The mechanism, as disclosed on oss-security, has three parts:

1. **The key was printed in the help text.** The patch added an error-message table in `readtab.c`. One entry, presented as an example of the new hash format, contained a base64 string that decodes to a SHA-256 digest — the fingerprint of one specific 4 KB payload. Example strings in error messages are the least-reviewed bytes in any diff.
2. **A trigger file in `/tmp`.** The modified code checks whether a particular `/tmp/anacron-XXXXXXX` file exists and is exactly 4 KB. If its contents hash to the embedded digest, anacron builds a supposed "mailer command" out of the file and executes it — as root, since that is how anacron runs. Only that one payload works; the hash locks the backdoor to its author's stager.
3. **Log suppression.** Small changes in `main.c` stop the injected job from appearing in anacron's own log output, so the normal "what ran last night?" check shows nothing.

Note what is *not* here: no network listener, no obfuscated binary blob, no test failures. The code was in plain C in a public repository for a year. It survived because the package is small, unglamorous and rarely audited, and because each individual piece — an error string, a hash check, a mailer command — looks like the feature it pretends to be. Google's researchers found it during an audit of Debian packages, reported it privately to Debian's security team on 23 December 2026, and published the next day. Debian reverted the change in version 2.3-53.1; Ubuntu fixed 26.10 in 2.3-50ubuntu1.1 (USN-9926-1) on 25 December, and Kali picked up the clean package the same day.

## Who was actually exposed

Exposure followed the fast-moving edge of the Debian family, not the stable core:

| Release | anacron | Status |
|---|---|---|
| Debian testing / unstable | 2.3-46 to 2.3-53 | Affected; fixed in 2.3-53.1 |
| Ubuntu 26.10 desktop | 2.3-50ubuntu1 | Affected, installed by default; fixed in 2.3-50ubuntu1.1 |
| Kali rolling | 2.3-53 | Affected; fixed package 2.3-53.1 |
| Debian 12 / 13, Ubuntu LTS | 2.3-36 / 2.3-43 and older | Not affected |

Two operational details matter. First, triggering needs local access — someone must place the exact 4 KB payload in `/tmp` — so this is a local privilege-escalation backdoor (CVSS 7.0), not a remote hole; its value to an attacker is turning any low-privilege foothold, or any other bug that writes a file, into root. Second, version comparison alone can mislead: Ubuntu's fixed 2.3-50ubuntu1.1 sits numerically *inside* the affected range, so check the full version string against your distribution's advisory rather than a scanner's range check.

## What to check on your machines

```bash
dpkg-query -W anacron
apt-cache policy anacron
```

If anacron is not installed, this does not apply. If the version is below 2.3-46, you are clear. If it falls in the affected range for your release, upgrade and confirm you land on the fixed build:

```bash
sudo apt update && sudo apt install --only-upgrade anacron
```

Then hunt, knowing the limits of hunting: look for `/tmp/anacron-*` files (follow-up analysis notes the trigger file grows past 4,096 bytes once used, as mail headers are appended), and review root-run activity around boot. But an empty `/tmp` proves little — the attacker owns the trigger file and can delete it, the backdoor hides its job from anacron's logs, and updating does not tell you whether it was ever used. If a machine ran an affected version *and* had untrusted local users or services, treat "no evidence found" as exactly that, not as clearance. That judgement call — when a patched backdoor still warrants a rebuild — is the same one as for any root-level compromise; see [Security Updates and Maintenance Windows](../03-updates-and-kernel-lifecycle/01-security-updates-and-maintenance-windows.md).

## Lessons that generalise

- **Know which of your packages have no real upstream.** When a distribution's packaging repo is the de facto upstream, its review process is the only review there is, and derivatives inherit whatever it merges. Small, root-running, rarely-audited utilities are the soft target — the same profile as the xz Utils backdoor.
- **Review security features harder, not softer.** Code that checks hashes, verifies signatures or parses trust decisions is high-value hiding space. Ask who requested the feature, who wrote it, and whether anyone independent reviewed the parts that decide what executes.
- **Read the boring bytes.** Error messages, example strings, test fixtures and generated files are where a constant can hide in plain sight. A base64 blob in help text should always have an explanation a reviewer can verify.
- **Stable versus rolling is a security posture, not just a freshness choice.** Debian stable and Ubuntu LTS users were untouched because the code never reached them; testing, rolling and interim-release users carried it for a year. That is the trade you are making on developer workstations and test fleets — price it in, and keep at least the machines that hold credentials on the boring side of the line. This book's bias is in its title for a reason.
- **Reproducibility would not have saved you.** A reproducible build proves the binary matches the source; here the source itself was malicious. Provenance and review are separate controls from build determinism — see [Source Builds, Local Packages and Reproducibility](02-source-builds-local-packages-and-reproducibility.md).

> [!WARNING]
> "No exploitation reported" and "payload unknown" together mean the risk cannot be closed by patching alone on machines that ran affected versions with untrusted local access. Patch everywhere; rebuild where the exposure and the machine's value justify it.

## Sources

- Charlie Schaezlein (Google Security), "backdoor in upstream anacron since Dec 2025", oss-security, 24 December 2026: <https://www.openwall.com/lists/oss-security/2026/12/24/12>
- Salvatore Bonaccorso (Debian Security Team), reply on oss-security, 24 December 2026 (revert and 2.3-53.1 release): <https://www.openwall.com/lists/oss-security/2026/12/24/20>
- Tenable, "CVE-2026-159651: anacron backdoor FAQ (Debian, Kali, Ubuntu)", 25 December 2026: <https://www.tenable.com/blog/cve-2026-159651-frequently-asked-questions-about-the-anacron-supply-chain-backdoor>
