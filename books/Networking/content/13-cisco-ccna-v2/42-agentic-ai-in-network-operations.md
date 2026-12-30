# Lesson 42 — Agentic AI in Network Operations

## Why this matters on the exam

Domain 5 (*AI, and Network Operations and Management*, 10%) is the signature addition to **CCNA 200-301 v2.0**. You must distinguish LLMs, Generative AI, RAG, and Agentic AI, understand operational guardrails, and always verify AI outputs against live CLI evidence.

## Four terms

| Term | Plain-English Definition in NetOps |
|---|---|
| **LLM (Large Language Model)** | Probabilistic neural network trained on vast text/code to predict next tokens (e.g., explains OSPF or drafts IOS syntax, but has no live access to your switches by itself). |
| **Generative AI** | AI systems that generate new content—configs, Python/Ansible scripts, incident summaries, or troubleshooting hypotheses—from prompts. |
| **RAG (Retrieval-Augmented Generation)** | Grounding an LLM by retrieving relevant internal docs (NetCo runbooks, topology YAML, golden configs) and injecting them into context before answering—dramatically reducing hallucinations. |
| **Agentic AI (AI Agent)** | An LLM equipped with **tools, memory, and multi-step planning** that can autonomously gather telemetry (`show` commands, syslog, NetBox), reason across steps, propose remediations, and—only where authorized—execute bounded actions. |

## From chatbot to agent

- **Chatbot (Single-turn):** You paste `show ip ospf neighbor` manually → it suggests possible causes.
- **Agentic Workflow (Multi-step loop):** Alert fires ("Branch-1 unreachable") → Agent queries monitoring API → runs read-only `show ip ospf neighbor` and `show interfaces` via SSH/RESTCONF → correlates a recent syslog interface flap → drafts a root-cause ticket + proposed fix → **pauses for human approval** before any config change.

## Borders for an agent

Safe NetOps AI deployments enforce strict **guardrails**:
1. **Least privilege / Read-only by default:** Give diagnostic agents read-only (`show`) credentials; never give unrestricted `privilege 15` write access to production core routers.
2. **Human-in-the-loop (HITL):** Require explicit engineer approval before executing any state-changing command (`write`, ACL edits, BGP/OSPF changes).
3. **Scoped blast radius:** Restrict agents to lab/staging environments or bounded single-port actions with automated rollback checks.
4. **Full audit logging:** Log every prompt, tool call, and command output under a dedicated service identity via TACACS+/Syslog.

## What it is good for

- **High-value, low-risk uses:** Correlating 500 lines of syslog, summarizing `show tech-support` or config diffs, translating IOS syntax to Ansible YAML, drafting change-window checklists, and generating regex/Jinja2 templates.
- **High-risk uses (never blindly trust):** Live production cutovers without verification, subtle IOS XE platform-specific bug/license limits, or unverified subnet/wildcard math (LLMs can still miscalculate binary or invent nonexistent IOS keywords!).

## Check a statement

Whenever an AI assistant outputs a CLI command or root-cause claim, verify **three things**:
1. **Syntax exists on your IOS XE version:** Test with `?` in Packet Tracer/CML-Free—LLMs sometimes hallucinate plausible-looking flags.
2. **Evidence matches live state:** Run the `show` command yourself; confirm the interface, VLAN, or IP actually belongs to the blamed device.
3. **Side effects checked:** Would applying the fix drop SSH (like missing `add` on `allowed vlan` or missing `permit` on an ACL)?

### Use case: the assistant blames the wrong switch

An AI triage agent reads a ticket ("VLAN 10 users on Floor 2 have no DHCP") and a partial log snippet, then confidently recommends adding `ip helper-address` on `HQ-ACC1` (a Layer 2 access switch!). A CCNA-trained engineer immediately catches two flaws: (1) `HQ-ACC1` is L2 and doesn't route VLAN 10—`HQ-DIST1`'s `interface vlan 10` is the gateway, and (2) `show ip dhcp snooping` on `HQ-ACC1` reveals the real root cause: uplink `G0/1` lost `ip dhcp snooping trust`.

## Summary

Agentic AI accelerates NetOps triage, correlation, and config drafting, but requires RAG grounding, read-only boundaries, human-in-the-loop approvals, and independent CLI verification.

## Key Takeaways

- **RAG** grounds AI in your real runbooks/docs; **Agentic AI** adds tool calling and multi-step execution loops.
- Always enforce **read-only default access**, **human-in-the-loop approval**, and **audit logging** for AI agents.
- Treat every AI diagnosis as a **hypothesis**—verify on the live device CLI before changing production.

## Exercise

### Exercise 42 — Check the report of an AI agent

Review this AI-generated remediation for a NetCo router `HQ-R1`:
> *"To add VLAN 50 to trunk `G0/1` and allow OSPF over it, run: `interface g0/1`, `switchport trunk allowed vlan 50`, `router ospf 1`, `no passive-interface g0/1`."*
1. Identify **two dangerous errors** in the AI's recommendation (missing `add` wipes all existing VLANs on the trunk; `G0/1` on a switch vs. router—L2 switch trunks don't run `no passive-interface` directly unless it's an SVI/routed port).
2. Write the corrected, safe IOS XE commands and the verification `show` commands you would run before and after.

## Quiz

### Quiz 42 — Agentic AI in network operations

1. What distinguishes **Agentic AI** from a standard standalone LLM chatbot?
   - A. Agentic AI never makes mistakes
   - B. Agentic AI can invoke external tools (telemetry APIs, read-only CLI, ticketing) across multi-step reasoning loops
   - C. Agentic AI replaces OSPF and STP
   - D. Agentic AI does not use prompts
2. What is the primary purpose of **RAG (Retrieval-Augmented Generation)** in NetOps?
   - A. Encrypting SSH sessions
   - B. Grounding AI responses in up-to-date internal runbooks, topology docs, and vendor manuals to reduce hallucinations
   - C. Calculating STP path cost
   - D. Compressing Syslog packets
3. Which operational guardrail is essential before allowing an AI agent to propose configuration changes on production routers?
   - A. Give the agent unrestricted `privilege 15` write access with no logging
   - B. Keep the agent read-only for diagnostics and require **human-in-the-loop approval** (plus lab/diff validation) for any write action
   - C. Disable TACACS+ accounting
   - D. Turn off `startup-config` saves
4. An AI assistant suggests running `switchport trunk allowed vlan 40` to add VLAN 40 to an active production uplink. Why must you reject this command?
   - A. VLAN 40 is reserved by Cisco
   - B. Omitting `add` overwrites the existing allowed VLAN list and causes an immediate outage
   - C. Trunks cannot carry VLAN 40
   - D. It disables SSHv2

### Quiz 42 — Answer key and explanations

1. **B** — Agents pair an LLM with tool calling, state/memory, and bounded multi-step workflows.
2. **B** — RAG retrieves verified internal/vendor documents into the prompt context so the model relies on facts rather than guesswork.
3. **B** — Least privilege (read-only triage) + human-in-the-loop approval prevents autonomous outages.
4. **B** — Classic hallucination/omission trap: always verify `switchport trunk allowed vlan add 40`.
