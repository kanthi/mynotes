---
title: LDAP and Directory Services
---
# LDAP and Directory Services

On-premises and air-gapped Git platforms commonly delegate authentication and group membership to an existing directory service—Active Directory (AD), OpenLDAP, or FreeIPA—via LDAP. While cloud-native deployments increasingly favor SAML 2.0 or OIDC paired with SCIM, LDAP remains essential where internal network boundaries or legacy identity infrastructure govern access.

## Bind Mechanics and Transport Security

A Git forge authenticates against an LDAP directory in two steps using a dedicated read-only **bind account**:

1. **Service Bind & Search**: The forge binds as `cn=git-svc,ou=Services,dc=example,dc=com` and searches for the user's Distinguished Name (DN) matching a filter (for example, `(sAMAccountName=alice)` or `(uid=alice)`).
2. **User Bind**: The forge opens a new bind with the resolved user DN and the user-supplied password. If the directory accepts the bind, authentication succeeds.

```text
Git Forge ──(1. Service Bind: bind_dn + bind_pw)──▶ LDAP Directory
Git Forge ──(2. Search: uid=alice -> full DN)────▶ LDAP Directory
Git Forge ──(3. User Bind: user_dn + user_pw)────▶ LDAP Directory (200 OK / 49 Invalid)
```

> [!CAUTION]
> Never use unencrypted LDAP on port `389` without StartTLS. Both the service bind password and every user's plaintext password traverse the wire in cleartext. Always enforce **LDAPS (port `636`)** or **StartTLS** with full CA certificate verification.

## Active Directory Filters and Nested Groups

A common pitfall in directory integration is ignoring account-status flags and nested group memberships. In Active Directory, disabled accounts remain in the directory and will match naive filters like `(sAMAccountName=*)`.

To exclude disabled AD accounts and resolve nested security groups in a single query, use AD's bitwise matching rule (`1.2.840.113556.1.4.803`) and `LDAP_MATCHING_RULE_IN_CHAIN` (`1.2.840.113556.1.4.1941`):

```text
# User filter: match active users only (bit 2 of userAccountControl is NOT set)
(&(objectClass=person)(sAMAccountName=%s)(!(userAccountControl:1.2.840.113556.1.4.803:=2)))

# Group membership filter: resolve transitive (nested) AD group membership
(&(objectClass=user)(memberOf:1.2.840.113556.1.4.1941:=cn=vcs-admins,ou=Groups,dc=example,dc=com))
```

In OpenLDAP or FreeIPA (`posixGroup` / `memberOf` overlay), group lookups typically query `(memberOf=cn=vcs-devs,cn=groups,cn=accounts,dc=example,dc=com)` or match `memberUid` against the user's `uid`.

## Testing Directory Queries Before Configuring the Forge

Always validate TLS trust, bind credentials, and search filters from the Git server host using `ldapsearch` before applying them to Forgejo, GitLab, or GHES:

```bash
# Verify LDAPS connection, CA trust, and active-user filter against Active Directory
LDAPTLS_CACERT=/etc/ssl/certs/corp-root-ca.pem \
ldapsearch -x -H ldaps://ad.internal.example:636 \
  -D "cn=git-svc,ou=Services,dc=internal,dc=example" \
  -W \
  -b "ou=Engineering,dc=internal,dc=example" \
  "(&(objectClass=person)(sAMAccountName=alice)(!(userAccountControl:1.2.840.113556.1.4.803:=2)))" \
  dn mail memberOf
```

If `ldapsearch` returns `Can't contact LDAP server (-1)`, inspect TLS certificate SANs and CA chain trust (`openssl s_client -connect ad.internal.example:636 -showcerts`) rather than disabling certificate verification.

## Lifecycle Sync and Credential Revocation

LDAP authentication only runs during interactive logins or HTTP Basic Auth requests. It does **not** run on every `git push` over SSH. If an employee leaves the company and their AD account is disabled, their uploaded SSH keys and Personal Access Tokens remain valid unless the Git forge runs a **periodic LDAP sync** that transitions missing or disabled directory accounts to `blocked` or `suspended`.

- Configure the LDAP sync interval to run every **15 to 60 minutes** (or trigger it from your HR offboarding pipeline).
- Verify that your forge's sync job explicitly suspends users who fail the `userAccountControl` filter rather than leaving them active until their next web login.

## Common Failure Modes

- **Missing `userAccountControl` Bitmask**: Disabled AD accounts cannot log into the web UI, but if the LDAP sync query lacks `!(userAccountControl:1.2.840.113556.1.4.803:=2)`, the forge never marks the account suspended, leaving SSH keys and PATs active indefinitely.
- **Unindexed Search Filters**: Broad wildcard filters or deep `LDAP_MATCHING_RULE_IN_CHAIN` queries across tens of thousands of objects can exhaust directory worker threads and time out Git HTTP clones. Scope `base_dn` to the narrowest Organizational Unit (OU) that contains your users.
- **Multi-Domain Referral Loops**: Querying port `389`/`636` against a multi-domain AD forest returns LDAP referrals to child domains that the Git server cannot reach or authenticate against. Target the **Global Catalog** ports (`3268` / `3269` for LDAPS) or disable referral chasing in the forge config.
- **Expired LDAPS Certificates**: Silent AD domain controller certificate rotation breaks all Git logins if the forge pins an intermediate cert instead of the internal Root CA.
