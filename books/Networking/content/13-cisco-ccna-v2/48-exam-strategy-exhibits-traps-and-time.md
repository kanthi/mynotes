# Lesson 48 — Exam Strategy: Exhibits, Traps and Time

## Why this matters on the exam

Many candidates know the networking material yet still fail by 30 points because they mismanage the 120-minute clock, miss a single word in a question stem, or forget to save a simulation lab config.

## What you know about the exam

- **Length:** **120 minutes** (~100–120 items, including 3–4 live CLI simulation labs).
- **No going back:** On Cisco exams, once you click **Next**, **you cannot return to previous questions**. Commit cleanly and move forward!
- **Scoring:** Passing score is typically ~825/1000 (scaled). Partial credit applies to multi-task simulation labs—always complete and save (`copy run start`) every task you know!

## The method for exhibit questions

1. **Read the question stem FIRST** (last sentence of the prompt) before staring at a huge `show running-config` exhibit—know exactly what you are hunting for.
2. **Check the obvious traps in 5 seconds:**
   - Interface `administratively down` or `down/down`?
   - Missing `ip routing` or `ipv6 unicast-routing`?
   - Missing `add` on `allowed vlan` or mismatched native VLAN?
   - Shadowed ACL line or wrong direction (`in` vs. `out`)?
   - Longest Prefix Match vs. Administrative Distance?
3. **Eliminate 2 wrong answers immediately**, then compare the remaining 2 word-for-word against the exhibit.

### Try it out
Prompt: *"Which interface will R1 use to forward a packet to `10.20.10.135`?"*
Don't read the whole `show running-config`—jump straight to `show ip route`, list every route matching `10.20.10.135`, and pick the **longest prefix** (`/25` beats `/24` beats `/16` beats `/0`). Done in 15 seconds.

## The time

Budget your 120 minutes intentionally:
- **Multiple-choice / drag-and-drop (~100 questions):** ~**45–55 seconds** each (~80–85 minutes total).
- **CLI Simulation Labs (3–4 labs):** **7–9 minutes** each (~28–32 minutes total). Never spend 20 minutes debugging one sub-task—get 80% working, run **`copy running-config startup-config`**, and move on!
- **Checkpoints:**
  - At **60 minutes left:** you should be around **question 50–55**.
  - At **30 minutes left:** you should be around **question 75–85**.

## The memory sheet

Before clicking **Start Exam**, use the 5-minute tutorial screen to jot a compact **cheat grid** on your erasable whiteboard:
1. **Subnetting Magic Number row:** `/25=.128 (126)` · `/26=.192 (62)` · `/27=.224 (30)` · `/28=.240 (14)` · `/29=.248 (6)` · `/30=.252 (2)`
2. **Powers of 2:** `128, 64, 32, 16, 8, 4, 2, 1`
3. **Default ADs:** `C=0, S=1, eBGP=20, EIGRP=90, OSPF=110, IS-IS=115, RIP=120, iBGP=200`
4. **Syslog 0–7:** `E-A-C-E-W-N-I-D` (0 Emergency → 7 Debug)
5. **Ports:** `SSH/SCP/SFTP 22`, `DNS 53`, `DHCP 67/68`, `NTP 123`, `SNMP 161/162`, `Syslog 514`, `TACACS+ 49`, `RADIUS 1812/1813`, `CAPWAP 5246/5247`

## Traps in the wording

- **"Choose TWO" / "Choose THREE":** Always check the exact count required before clicking Next.
- **"MOST likely" / "FIRST step":** Two answers may be technically true—pick the one that happens *first* or solves the *root* cause with minimal disruption.
- **"Which command is MISSING?" vs. "Which command CAUSED the fault?"** Read negatives (`NOT`, `EXCEPT`, `LEAST`) twice.
- **Simulation labs:** Always run **`copy running-config startup-config`** on **every** device you touched before clicking Next!

### Use case: question 60 with ten minutes left

You hit a tough STP exhibit at question 60 with 10 minutes remaining and 12 questions left. Instead of burning 5 minutes trying to verify every tie-breaker, eliminate the two impossible options in 20 seconds, pick your strongest candidate, and preserve 45 seconds per question for the final 12—picking up 9 easy points instead of timing out blank!

## Summary

Disciplined pacing, a 60-second whiteboard memory sheet, stem-first exhibit reading, and saving every lab config turn preparation into a first-attempt pass.

## Key Takeaways

- You **cannot go back** on Cisco exams—never leave a question blank and pace ~50 s per MCQ, ~8 min per sim lab.
- Write your **Subnetting / AD / Syslog / Ports** cheat sheet on the whiteboard during the pre-exam tutorial.
- Always run **`copy running-config startup-config`** in every CLI simulation lab!

## Exercise

### Exercise 48 — Build your 90-second memory sheet

1. Set a 90-second timer and write your complete CCNA memory sheet from memory on a blank sheet of paper (Magic Numbers `/25–/30`, powers of 2, ADs, Syslog 0–7, key TCP/UDP ports, RFC 1918 + IPv6 prefixes).
2. Check every number for accuracy and repeat once more until you can write it cleanly in under 60 seconds.

## Quiz

### Quiz 48 — Exam technique

1. On the live CCNA 200-301 v2.0 exam, can you flag a difficult question and return to it after finishing the rest of the exam?
   - A. Yes, at any time
   - B. No — Cisco exams move strictly forward with no return to previous items
   - C. Only for simulation labs
   - D. Only during the last 10 minutes
2. What must you remember to do on every configured router or switch before leaving a CCNA CLI simulation lab?
   - A. Run `reload`
   - B. Run `copy running-config startup-config` (or `wr`)
   - C. Run `erase startup-config`
   - D. Disable SSH
3. What is the fastest strategy when facing a long `show running-config` exhibit question?
   - A. Read every line from line 1 to line 200 before reading the question
   - B. Read the question stem first so you know the exact line, IP, or feature to inspect
   - C. Guess immediately without reading the exhibit
   - D. Copy the exhibit onto your whiteboard
4. Roughly how much time should you budget for each CLI simulation lab during the 120-minute exam?
   - A. 1 minute
   - B. 7–9 minutes
   - C. 25–30 minutes
   - D. 45 minutes

### Quiz 48 — Answer key and explanations

1. **B** — Cisco's exam engine does not permit navigating backward; commit to your best answer and manage your clock forward.
2. **B** — Always save configs to NVRAM (`copy running-config startup-config`) so grading scripts see your persisted configuration.
3. **B** — Reading the stem first lets you jump straight to the relevant interface, route, or ACL stanza.
4. **B** — 7–9 minutes per lab keeps ~80–85 minutes free for the ~100 multiple-choice and drag-and-drop items.
