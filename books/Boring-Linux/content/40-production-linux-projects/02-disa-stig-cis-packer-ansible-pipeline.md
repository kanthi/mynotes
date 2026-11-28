---
title: '02. Project: CIS-Hardened RHEL 9 / Rocky Golden Image Pipeline'
---

# Project: CIS-Hardened RHEL 9 / Rocky Golden Image Pipeline

Use **Packer**, **Ansible**, and **OpenSCAP** inside a CI pipeline to build reproducible, **CIS Level 2 / DISA STIG-hardened RHEL 9 / Rocky Linux 9** golden images with **SELinux enforcing**, `auditd` syscall rules, **FIPS/crypto-policies**, automated compliance gating, and **Cosign / GPG image and checksum signing**.

## Golden Image Pipeline

```text
Packer (QEMU / AWS AMI builder)
   ├── Base RHEL 9 / Rocky Linux 9 Cloud Image or Kickstart ISO
   ├── Ansible Hardening Role (CIS Level 2 / DISA STIG: sysctl, sshd, auditd, fapolicyd, AIDE, SELinux)
   ├── OpenSCAP Evaluation (oscap xccdf eval -> HTML + ARF XML report)
   ├── CI Gate (fail build if compliance score < 95% or any High-severity finding remains)
   └── Sign Image / Manifest Digest (cosign sign-blob / gpg --detach-sign) + Publish Artifacts
```

## Step 1: Packer Build & Ansible Provisioner (`rocky9-cis.pkr.hcl`)

Define a deterministic QEMU or cloud AMI build that applies an idempotent Ansible hardening role and executes OpenSCAP inside the image before exporting the golden artifact:

```hcl
# rocky9-cis.pkr.hcl
packer {
  required_plugins {
    qemu = {
      version = ">= 1.1.0"
      source  = "github.com/hashicorp/qemu"
    }
    ansible = {
      version = ">= 1.1.0"
      source  = "github.com/hashicorp/ansible"
    }
  }
}

source "qemu" "rocky9" {
  iso_url          = "https://download.rockylinux.org/pub/rocky/9/images/x86_64/Rocky-9-GenericCloud-Base.latest.x86_64.qcow2"
  iso_checksum     = "file:https://download.rockylinux.org/pub/rocky/9/images/x86_64/CHECKSUM"
  disk_image       = true
  disk_size        = "20G"
  format           = "qcow2"
  accelerator      = "kvm"
  ssh_username     = "rocky"
  communicator     = "ssh"
  output_directory = "dist/rocky9-cis"
}

build {
  sources = ["source.qemu.rocky9"]

  provisioner "ansible" {
    playbook_file = "ansible/hardening.yml"
    extra_arguments = [
      "--extra-vars", "cis_level=2 enable_fips=true"
    ]
  }

  provisioner "shell" {
    inline = [
      "sudo dnf install -y openscap-scanner scap-security-guide",
      "sudo oscap xccdf eval --profile xccdf_org.ssgproject.content_profile_cis --results /tmp/cis-results.xml --report /tmp/cis-report.html /usr/share/xml/scap/ssg/content/ssg-rl9-ds.xml || true"
    ]
  }

  post-processor "manifest" {
    output = "dist/packer-manifest.json"
  }
}
```

## Step 2: OpenSCAP Compliance Gate & Image Signing in CI

Parse `/tmp/cis-results.xml` in CI, fail the release whenever compliance drops below `95%` or any high-severity check fails, and sign the output image digest with Cosign keyless OIDC:

```yaml
# .github/workflows/golden-image.yml
name: Rocky 9 CIS Golden Image
on:
  push:
    branches: [main]
  workflow_dispatch:

permissions:
  id-token: write
  contents: read

jobs:
  build-and-sign:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Build Golden Image with Packer + Ansible
        run: packer init rocky9-cis.pkr.hcl && packer build rocky9-cis.pkr.hcl
      - name: Gate on OpenSCAP Score
        run: |
          python3 scripts/check_openscap.py --arf dist/cis-results.xml --min-score 95.0
      - name: Sign Image Checksum with Cosign
        run: |
          sha256sum dist/rocky9-cis/*.qcow2 > dist/SHA256SUMS
          cosign sign-blob --yes --bundle dist/SHA256SUMS.sigstore.json dist/SHA256SUMS
      - uses: actions/upload-artifact@v4
        with:
          name: cis-image-evidence
          path: |
            dist/cis-report.html
            dist/SHA256SUMS
            dist/SHA256SUMS.sigstore.json
```

> [!IMPORTANT]
> Always neutralize machine-specific identity before sealing the golden image (`truncate -s 0 /etc/machine-id`, remove SSH host keys, and run `cloud-init clean --logs`) so cloned instances regenerate unique host keys and IDs on first boot.

## Acceptance Drills

- Boot the built image and verify `getenforce` returns `Enforcing`, `update-crypto-policies --show` returns `FIPS` (or `FUTURE`), and `auditctl -l` shows active privileged-command and `/etc/passwd` watch rules.
- Verify `cosign verify-blob --bundle dist/SHA256SUMS.sigstore.json dist/SHA256SUMS` succeeds and confirm `cis-report.html` publishes as a GitHub Actions artifact on every build.
- Intentionally disable `sshd` `PermitRootLogin no` in a test branch and verify the OpenSCAP CI gate blocks image signing.
