---
title: 'The P-256 CA Deadline: Distrust Dates, P-384 as an Interim, and Checking Your Chain'
---

# The P-256 CA Deadline: Distrust Dates, P-384 as an Interim, and Checking Your Chain

## Learning goals

- State the February and March 2027 dates on which Windows, Chrome, Apple, and Edge stop trusting certificate chains that contain a P-256 CA key
- Explain why the deadline is about CA keys in the chain, not only your leaf certificate, and why P-384 is an interim step rather than post-quantum security
- Check a served chain for P-256 CA keys with `openssl`, including chains you did not issue yourself
- Separate the two post-quantum migrations — key agreement and certificates/signatures — and know which one this deadline belongs to
- Plan the reissue so a managed certificate, a custom certificate, and an origin certificate are each handled before the earliest date that applies to them

## Thesis

In December 2026 the post-quantum migration acquired a hard edge. On 2 December 2026 the US government called on organisations to upgrade expeditiously to post-quantum cryptography in response to newly disclosed weaknesses in classical cryptography, and root programmes followed with dates: Windows distrusts P-256 CA certificates on **23 February 2027**, and Chrome, Apple, and Microsoft Edge reject any certificate chain containing a P-256 CA key on **15 March 2027**. Cloudflare, writing on 11 December 2026, said it would reissue every Cloudflare-managed visitor-facing certificate that chains to a P-256 CA key onto P-384 chains by **15 January 2027** — over a hundred million certificates, reissued early rather than at renewal — and that customers who upload their own certificates must replace P-256 CA chains themselves before 23 February 2027.

Two distinctions decide whether you are ready. First, the rule targets **CA keys in the chain**: a leaf with a strong key still fails if an intermediate or root above it uses P-256. Second, **P-384 is not post-quantum**. It is a longer classical elliptic curve, chosen as an interim security margin while browsers learn to trust post-quantum certificates — the Merkle Tree Certificate work in [Merkle Tree Certificates](20-merkle-tree-certificates.md) is that longer-term answer, with public issuance planned for early 2027. Meeting the deadline keeps you trusted; it does not finish the migration.

## Two migrations, one deadline

Post-quantum TLS is two separate upgrades that share a handshake:

| Component | What it protects | Status in December 2026 |
|-----------|------------------|-------------------------|
| Key agreement (encryption) | Confidentiality of the session; recorded traffic against harvest-now-decrypt-later | Deployable now: TLS 1.3 with the hybrid group X25519MLKEM768. Cloudflare reported over 70% of browser traffic to its network already using post-quantum encryption |
| Certificates and signatures (authentication) | Proof of who is at each end; resistance to impersonation | No browser or OS root store yet trusts a public post-quantum CA. Interim step: replace P-256 CA keys with P-384 before the distrust dates |

The February/March 2027 dates belong to the second row. They do not require you to serve a post-quantum certificate — none can be publicly trusted yet — but they do require every CA key above your leaf to be off P-256. Meanwhile the first row is already in your control: post-quantum encryption needs TLS 1.3, so a minimum TLS version below 1.3, or a TLS-terminating middlebox that cannot negotiate X25519MLKEM768, silently keeps you classical. TLS 1.3 also prevents downgrade of a connection that could have negotiated post-quantum key agreement, which is why enabling 1.3 is the floor even before you consider turning older versions away.

## What exactly gets rejected

Read the rule as a chain property, not a certificate property:

- **Any** CA certificate in the presented chain whose key uses P-256 makes the chain fail in the enforcing clients, even if your leaf uses P-384, RSA, or Ed25519.
- The leaf's own key is not the stated target. Cloudflare chose to move leaf keys from P-256 to P-384 as well, but the root-programme requirement is about CA keys.
- Cross-signs matter. A chain can often be built more than one way; if the path your server presents goes through a P-256 intermediate, that is the path clients judge. This is the same path-building trap as in [X.509 Path Building Traps](20c-x509-path-building-name-constraints.md): what you serve, in what order, decides the result.
- Managed and custom certificates differ. If a provider manages your visitor-facing certificate, it may reissue for you, as Cloudflare is doing by 15 January 2027. If you upload your own chain — to a CDN, a load balancer, or a server — nobody reissues it for you, and 23 February 2027 is your date.
- Origin certificates are a separate connection. Behind a CDN there are two TLS connections, visitor-to-edge and edge-to-origin, each with its own chain and its own migration. Fixing the public chain says nothing about the origin chain.

## Checking your chain

Do not guess from the leaf. Fetch the chain the server actually presents and inspect every certificate's public key algorithm. With OpenSSL:

```bash
openssl s_client -connect example.com:443 -servername example.com \
  -showcerts </dev/null 2>/dev/null \
  | awk '/BEGIN CERTIFICATE/,/END CERTIFICATE/' > chain.pem

# Split and report subject, issuer, and key type for each certificate
csplit -s -f cert- -z chain.pem '/-----BEGIN CERTIFICATE-----/' '{*}' 2>/dev/null
for f in cert-*; do
  [ -s "$f" ] || continue
  echo "== $f"
  openssl x509 -in "$f" -noout -subject -issuer
  openssl x509 -in "$f" -noout -text | grep -E 'Public Key Algorithm|NIST CURVE|Public-Key:'
done
```

You are looking for elliptic-curve CA certificates — every certificate except the first, which is normally the leaf — whose curve is P-256 (`prime256v1`). A P-384 intermediate reports `NIST CURVE: P-384`; an RSA intermediate reports a key size instead. Run this against every public hostname, not one representative: different hostnames often present different chains, especially where custom certificates, older load balancers, or regional endpoints are involved. Certificate inventories and expiry monitors that record only the leaf will miss the intermediate that fails you, so record the whole chain.

The same check applies offline to a chain file you are about to upload. Verify before deployment, then verify again from outside after deployment, because the chain a server presents is the only one clients see.

## Planning the reissue

Work backwards from the earliest date that applies to each chain:

1. **Inventory chains, not certificates.** For each hostname and each TLS connection (visitor-facing and origin), record leaf and intermediates with their key types, who manages them, and when they renew.
2. **Classify by owner.** Provider-managed chains: confirm the provider's reissue date in writing and verify the new chain after it. Self-managed chains with a P-256 CA anywhere above the leaf: schedule reissue onto a P-384 (or otherwise compliant) chain well before 23 February 2027.
3. **Expect a CPU cost.** P-384 ECDSA signing is substantially more expensive than P-256. Cloudflare reported optimising BoringSSL's P-384 implementation to 14× its generic speed before reissuing at its scale. At ordinary scale the cost is a capacity question, not a blocker: measure handshake CPU on your terminators after the change, especially on small instances and appliances.
4. **Test the clients you actually have.** Older clients, embedded stacks, and middleboxes that parse certificates are the usual casualties of chain changes. Stage the new chain, watch handshake failure rates by client, and keep the old chain ready to restore until the deadline forces the issue — after which restoring it is no longer an option in enforcing clients.
5. **Do the encryption half too.** Confirm TLS 1.3 is enabled everywhere the chain is served and that X25519MLKEM768 negotiates end to end, including through load balancers and inspection boxes:

```bash
openssl s_client -connect example.com:443 -servername example.com \
  -groups X25519MLKEM768 -brief </dev/null
```

A `Negotiated TLS1.3 group: X25519MLKEM768` line means that endpoint is ready for post-quantum encryption. (This needs an OpenSSL build that supports the group, such as OpenSSL 3.5 or later.)

6. **Track the real finish line.** P-384 buys margin until post-quantum certificates can be publicly trusted, expected to begin in early 2027. Keep [Merkle Tree Certificates](20-merkle-tree-certificates.md) and your CA's issuance plans on the roadmap; the next chain change should be planned, not forced. Issuance-side controls in [Who May Issue Your Certificate](20b-caa-acme-and-revocation.md) — CAA records and ACME automation — are what make repeated reissue cheap enough to do on a deadline.

## Case

A platform team fronted forty hostnames with a CDN using provider-managed certificates, and assumed the provider's January reissue covered them. Their inventory, done chain by chain, found three exceptions: two hostnames with custom certificates uploaded years earlier for a partner integration, chaining to a P-256 intermediate; and an origin load balancer presenting a chain from a private CA whose intermediate was also P-256. The custom certificates were reissued onto P-384 chains in January. The private CA took longer — its intermediate had to be re-keyed and redistributed to every relying party — which is why starting from the chain inventory, rather than the renewal calendar, mattered. The provider-managed hostnames needed no action, but the team verified each presented chain after the provider's reissue date instead of trusting the announcement.

## Trap

**"Our leaf is P-384, so we are fine."** The deadline judges CA keys in the chain. A P-384 leaf under a P-256 intermediate fails.

**"P-384 means post-quantum."** It does not. P-384 is classical elliptic-curve cryptography with a longer key, an interim margin until post-quantum certificates are trusted.

**"The CDN handles TLS."** The CDN handles the visitor-facing connection, and only the certificates it manages. Custom uploads and the origin connection remain yours.

**"Renewal will fix it."** Renewal reissues on the CA's current chain, which may still be P-256, and renewal dates may fall after 23 February 2027. Cloudflare reissued early precisely because waiting for renewal was too slow.

**"Encryption is post-quantum, so authentication is too."** X25519MLKEM768 protects confidentiality today; certificate authentication remains classical until post-quantum CAs are trusted. Both halves need tracking, separately.

## Boring rule

Inventory the whole presented chain for every hostname, name an owner and a date for each P-256 CA key in it, and verify the new chain from outside after every reissue.

## Try this

1. Run the chain check above against three hostnames you operate and tabulate leaf and intermediate key types. Note any chain you cannot explain.
2. For one hostname, build the alternative chain your CA offers (for example a different intermediate) and check whether it avoids P-256; note what server configuration change presenting it would take.
3. Test X25519MLKEM768 negotiation against the same hostnames and record which terminators fail; trace whether the failure is the server, a load balancer, or a middlebox.
4. Write the reissue plan for your estate backwards from 23 February 2027, with the provider-managed, custom, and origin chains as separate lines.

## Verification

- Dates and the managed-versus-custom distinction are from Cloudflare's 11 December 2026 post, which links the Chrome, Windows, and Apple root-programme advisories: Windows distrust on 23 February 2027, Chrome/Apple/Edge rejection on 15 March 2027, Cloudflare-managed reissue complete by 15 January 2027.
- The `openssl` commands are the standard chain-inspection and group-negotiation checks; run them against your own hostnames, as results depend on the chain each server presents.

## Sources

- Cloudflare, *Ahead of the deadline: how Cloudflare is upgrading your domain's cryptography* (11 December 2026): <https://blog.cloudflare.com/pq-your-domain/>
- Cloudflare, *Building a post-quantum certificate authority with Merkle Tree Certificates*: <https://blog.cloudflare.com/pq-ca-with-mtcs>
