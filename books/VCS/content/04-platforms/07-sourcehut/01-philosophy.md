---
title: SourceHut Philosophy
---

# SourceHut Philosophy

SourceHut is built around a deliberate set of constraints: **email-first collaboration**, **minimalist tooling**, **zero client-side JavaScript**, and **strict resistance to platform lock-in**. Understanding why these constraints exist explains both SourceHut's strengths in systems engineering communities and why its workflow feels unfamiliar to developers raised on web-only pull requests.

## Email as the Universal Collaboration Bus

Web pull requests require every participant to hold an account on the same forge, use the same web UI, and accept that discussion history lives in a proprietary database. Email, by contrast, is federated and asynchronous by design:

- **No account required to contribute**: Any developer with an email client and `git send-email` can submit a patch series to a `lists.sr.ht` mailing list without registering on SourceHut.
- **Editor-native review**: Maintainers read patches in `aerc`, `neomutt`, or Emacs `notmuch`, quote specific diff hunks inline, and apply accepted series directly with `git am` or `b4 am`.
- **Offline resilience**: You can fetch an entire week of mailing list traffic, review patches on a flight, queue replies locally, and flush them over SMTP when reconnected.

> [!TIP]
> Modern tooling removes much of the historical friction of email workflows. In 2025–2026, `b4` handles retrieving full patch threads, checking `Reviewed-by` trailers, and applying multi-patch series, while `hut send` simplifies submitting patches without manually configuring `msmtp` or `git send-email` SMTP credentials.

## Radical Minimalism and Sub-50ms Latency

SourceHut treats software bloat as a reliability bug. By avoiding heavy frontend frameworks, WebSocket multiplexers, and microservice sprawl for cosmetic features:

- **Zero algorithmic feeds or gamification**: There are no contribution heatmaps, star counts, trending pages, or engagement notifications designed to keep users inside a browser tab.
- **Keyboard- and CLI-first ergonomics**: Operations that require clicking through nested web forms on other forges—creating a repo, submitting a build, replying to a ticket—map directly to `hut` CLI subcommands or GraphQL calls.
- **Accessibility by default**: Plain semantic HTML ensures screen readers, high-contrast terminal browsers, and low-bandwidth connections receive first-class support without special "lite" modes.

## Open Source Sustainability Without Dark Patterns

Every component of the SourceHut suite is free and open-source software (primarily AGPLv3/GPLv3 for server services and MIT/BSD for client libraries). Its business model relies on transparent paid hosting subscriptions rather than:
- Selling behavioral telemetry or training proprietary AI models on private repositories.
- Gating basic security features (such as SSO, audit logs, or branch protections) behind enterprise-only tiers.
- Locking users into proprietary CI/CD runners or artifact registries.

Self-hosting the full suite—or just the components you need—is documented and supported, ensuring hosted users always retain a credible exit path.

## Trade-Offs and Friction Points

SourceHut's philosophy intentionally optimizes for **maintainer throughput and protocol longevity** over **first-time contributor convenience**:

| Design Choice | Benefit | Cost / Friction |
| :--- | :--- | :--- |
| Email patch workflow | Offline review, federated participation, plain-text archives | Contributors must configure `git send-email` or `hut`, and corporate email relays often mangle whitespace or block SMTP |
| Zero JavaScript | Fast, accessible, auditable, no XSS surface | No inline web diff-commenting UI or drag-and-drop issue boards |
| Minimalist scope | Low operational complexity, predictable behavior | No built-in container registry, vulnerability scanner, or sprint planning dashboards |

For teams whose contributors already live in terminals, mailers, and Git CLI workflows—such as Linux kernel subsystems, BSD/Alpine packaging, compilers, and infrastructure tools—these trade-offs are a net win. For organizations onboarding junior developers or non-technical stakeholders who expect browser-based drag-and-drop workflows, the friction is substantial.
