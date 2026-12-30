# Lesson 43 — Prompting Generative AI for Network Operations

## Why this matters on the exam

CCNA 200-301 v2.0 tests practical prompt engineering for NetOps: structuring clear prompts, using zero-shot/few-shot/chain-of-thought techniques, and—critically—**sanitizing sensitive data** before pasting configs or logs into external AI tools.

## Why the prompt decides

Vague prompts ("my OSPF isn't working, fix it") produce generic checklists. Structured prompts that supply exact platform, IOS XE version, sanitized `show` output, and constraints yield pinpoint, verifiable answers.

## The five parts

Build NetOps prompts with five explicit elements:
1. **Role:** *"You are a senior Cisco IOS XE network engineer."*
2. **Context:** Platform (`Catalyst 9300`, `IOS XE 17.12`), topology summary, and sanitized `show` output.
3. **Task:** Exact action (*"Identify why OSPF neighbor `10.254.1.1` is stuck in `EXSTART`"*).
4. **Constraints:** *"Do not change Area IDs; preserve existing VLANs; prefer non-disruptive `show` verification first."*
5. **Output Format:** *"Return: (1) root cause, (2) exact IOS XE commands, (3) verification commands."*

## Before and after

- **Weak prompt:** *"Write an ACL for my cameras."*
- **Strong prompt:** *"Acting as a Cisco IOS XE engineer, write a named extended IPv4 ACL `IOT-IN` for `interface vlan 40` (`198.51.100.0/24` sanitized). Permit TCP 554 to `198.51.100.60`, UDP 53 and 123 to `198.51.100.10`, deny all other traffic with logging, and include the exact `ip access-group` placement and `show` verification commands."*

## Techniques

- **Zero-shot:** Direct instruction with no examples (good for standard syntax or summaries).
- **Few-shot:** Provide 1–2 examples of your desired format (e.g., showing NetCo's exact YAML inventory schema or naming convention) so the model mirrors your style accurately.
- **Step-by-step reasoning (Chain-of-Thought):** Ask the model to *"walk through the packet hop-by-hop and check mask, gateway, and ACL line order before concluding"*—reduces logic errors on multi-hop troubleshooting.
- **Iterative refinement:** Start with read-only diagnosis, paste back the actual `show` output, then ask for the minimal remediation.

## Which data may go in?

**NEVER paste sensitive or confidential production data** into a public or unapproved consumer AI tool:
- Passwords, `enable secret` hashes, Type 7 strings, SNMP community strings, TACACS+/RADIUS shared keys, IPsec PSKs, private TLS/SSH keys
- Public IP addresses, real customer names, internal domain names, hostnames revealing physical locations/security posture, or PII from packet captures

### Sanitize
Before prompting, scrub configs automatically (or manually):
- Replace secrets/keys with `<REDACTED_SECRET>`.
- Replace public IPs with RFC 5737 documentation ranges (`192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`) and private IPs with dummy subnets if policy requires.
- Strip banners, employee usernames, and serial numbers.

## Check the answer

Never copy-paste AI output straight into production SSH! Validate in **Packet Tracer / CML-Free** first, check every `no` / `add` / wildcard mask by hand, and verify with `show` commands.

### Use case: the night with the chatbot

At 1 AM during an outage, an engineer copies `show running-config` verbatim—including `tacacs-server key`, `snmp-server community`, and public IPsec peer IPs—into a free public web chatbot. Even though the outage gets fixed, security compliance treats the paste as a **credential exposure incident**, forcing an emergency rotation of every TACACS+, SNMP, and IPsec key across all 45 NetCo devices. Always sanitize first (or use an enterprise zero-data-retention AI workspace).

## Summary

Great NetOps prompts combine five structured parts (Role, Context, Task, Constraints, Format) with strict pre-prompt data sanitization and lab verification before production use.

## Key Takeaways

- Five prompt parts: **Role, Context, Task, Constraints, Output Format**.
- **Sanitize first:** Strip all passwords, hashes, SNMP strings, PSKs, private keys, and real public IPs/PII before using external AI.
- Use **few-shot** examples to enforce exact naming/YAML conventions and **step-by-step reasoning** for complex packet/ACL traces.

## Exercise

### Exercise 43 — Write a good and safe prompt

Take this raw router snippet:
```cisco
hostname HQ-R1-NYC-PROD
enable secret 9 $9$xYzAbC1234567890
tacacs-server key SuperSecretProdKey99
interface g0/1
 ip address 198.18.22.14 255.255.255.252
```
1. Produce a **sanitized** version safe for an external AI prompt (using `<REDACTED>` and RFC 5737 `203.0.113.2/30`).
2. Write a 5-part prompt asking an AI assistant to generate a safe `MGMT-SSH` standard ACL and `line vty` hardening snippet for IOS XE, with explicit verification commands.

## Quiz

### Quiz 43 — Prompting for network operations

1. Which item MUST be removed or redacted before pasting a router configuration into a public generative AI tool?
   - A. `interface GigabitEthernet0/0`
   - B. `enable secret` hashes, TACACS+ keys, SNMP communities, and real public IPs
   - C. `spanning-tree mode rapid-pvst`
   - D. `no ip domain-lookup`
2. Which prompting technique supplies 1–2 sample outputs (such as your company's exact Ansible YAML structure) to guide the model's formatting?
   - A. Zero-shot prompting
   - B. Few-shot prompting
   - C. Broadcast flooding
   - D. Split tunneling
3. What is the safest way to handle an IOS XE configuration block generated by an AI assistant?
   - A. Paste it directly into production core switches immediately
   - B. Review every command, test in a lab (Packet Tracer/CML), check side effects, and verify with `show` commands
   - C. Disable `copy running-config startup-config`
   - D. Trust it whenever the explanation sounds confident
4. Why is specifying **Constraints** (e.g., *"IOS XE 17.12 only; do not disrupt existing VLANs"*) important in a NetOps prompt?
   - A. It makes the AI run faster on the switch CPU
   - B. It prevents deprecated syntax, wrong-platform commands, and destructive config overwrites
   - C. It encrypts the prompt automatically
   - D. It enables SNMPv3

### Quiz 43 — Answer key and explanations

1. **B** — Secrets, hashes, keys, SNMP strings, and real public/identifying infrastructure data must always be sanitized.
2. **B** — Few-shot prompting demonstrates the exact target pattern with concrete examples.
3. **B** — Human review plus lab testing catches hallucinated syntax, wrong wildcards, and missing keywords like `add`.
4. **B** — Clear platform and safety constraints dramatically narrow the output to accurate, non-disruptive commands.
