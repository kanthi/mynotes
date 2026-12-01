---
title: 'Chapter 3: Licensing'
---

# Chapter 3: Licensing

Software without an explicit license is **all rights reserved** by default—even if its source code is posted publicly on GitHub. Free and Open Source Software (**FOSS**) licenses grant legal permission to use, study, modify, and redistribute software under clear terms.

## Public Domain vs. Permissive vs. Copyleft

| Category | Examples | Key Condition | Commercial Use? |
|----------|----------|---------------|-----------------|
| **Public Domain / Dedication** | CC0, Unlicense | Waives copyright where legally permitted | Yes |
| **Permissive FOSS** | **MIT**, **BSD-2/3-Clause**, **Apache-2.0** | Retain copyright notice & disclaimer; Apache-2.0 adds an explicit patent grant | Yes (may be combined into proprietary products) |
| **Weak Copyleft** | **LGPLv3**, **MPL-2.0** | Modifications to the library/file itself must stay open; linking applications may stay proprietary | Yes |
| **Strong Copyleft** | **GPLv2** (Linux kernel), **GPLv3** (Bash, GCC), **AGPLv3** | Derivative works distributed (or served over a network for AGPLv3) must also be licensed under the same GPL | Yes (you may sell GPL software, but must supply source to recipients) |

## GPLv2 vs. GPLv3 and License Compatibility

- **GPLv3** added explicit patent retaliation clauses and **anti-tivoization** rules (preventing hardware vendors from locking out user-modified firmware on consumer devices), while the **Linux kernel** intentionally remained **GPLv2-only**.
- **License compatibility** governs whether code from two licenses can be linked into one binary:
  - **MIT / BSD-3-Clause -> GPLv2 or GPLv3:** Compatible (permissive code can be included in GPL projects).
  - **Apache-2.0 -> GPLv3:** Compatible; **Apache-2.0 -> GPLv2-only:** Incompatible (due to patent/indemnification clauses).
  - **GPLv2-only + GPLv3:** Incompatible unless the GPLv2 code specifies "or any later version" (`GPL-2.0-or-later`).

## Inspecting Licenses on a Linux Host

On Debian and Ubuntu, every installed package records its exact license under `/usr/share/doc/<package>/copyright`:

```bash
head -n 25 /usr/share/doc/bash/copyright
```
