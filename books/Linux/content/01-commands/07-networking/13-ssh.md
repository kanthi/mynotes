# ssh

## Overview
`ssh` (OpenSSH client) creates encrypted sessions to a remote host for shell access, command execution, port forwarding, and tunneling. Pair with `scp`/`sftp`/`rsync` for files.

## Syntax
```bash
ssh [options] [user@]host [command]
ssh -J jump user@host
```

## Common Options
| Option | Description |
|--------|-------------|
| `-i key` | Private key identity file |
| `-p port` | Remote port (default 22) |
| `-L` / `-R` / `-D` | Local / remote / dynamic port forwards |
| `-N` | No remote command (forward only) |
| `-f` | Background after auth |
| `-A` | Agent forwarding (use sparingly) |
| `-J host` | ProxyJump |
| `-o Opt=Val` | Config override |
| `-v` / `-vv` | Debug auth/connection |
| `-t` | Force TTY |
| `-C` | Compression |

## Key Use Cases
1. Remote administration
2. Run one-shot remote commands
3. Port forwards to private services
4. Jump-host (bastion) workflows

## Safety
- Prefer keys over passwords; disable agent forwarding except when required.
- Verify host keys on first connect; investigate changed key warnings (possible MITM).
- Do not forward agent (`-A`) to untrusted hosts.

## Examples with Explanations
### Login
```bash
ssh alice@server.example.com
ssh -i ~/.ssh/id_ed25519 alice@server.example.com
```

### Remote command
```bash
ssh alice@server 'hostname; uptime'
```

### Custom port / options
```bash
ssh -p 2222 -o ConnectTimeout=5 alice@server
```

### ProxyJump via bastion
```bash
ssh -J bastion.example.com alice@internal.example.com
# config equivalent: ProxyJump bastion.example.com
```

### Local port forward (remote DB to local)
```bash
ssh -N -L 5432:127.0.0.1:5432 alice@server
# then connect local clients to localhost:5432
```

### Dynamic SOCKS proxy
```bash
ssh -N -D 1080 alice@server
```

### Config file (~/.ssh/config)
```bash
Host prod
  HostName 203.0.113.10
  User deploy
  IdentityFile ~/.ssh/prod_ed25519
  ForwardAgent no
```
```bash
ssh prod
```

### Verbose auth debug
```bash
ssh -vv alice@server
```

## Common Usage Patterns
### Copy key (once)
```bash
ssh-copy-id -i ~/.ssh/id_ed25519.pub alice@server
```

### Escape sequence (client)
`Enter ~ .` disconnects a wedged session; `Enter ~ ?` lists escapes.

## Notes & Pitfalls
- `user@host` defaults user to local username if omitted.
- Global known hosts: `~/.ssh/known_hosts`.
- Multiplexing: `ControlMaster` / `ControlPath` speeds repeated connections.

## Related Commands
- `scp` / `sftp` — file copy
- `rsync -e ssh` — efficient sync
- `ssh-keygen` — key pairs
- `sshd` / `sshd_config` — server side

## Additional Resources
- `man ssh`, `man ssh_config`

## Treat SSH as a secure transport toolkit

SSH can carry more than an interactive shell: `scp` and `sftp` transfer files, local and remote forwards carry TCP connections, `-D` exposes a SOCKS proxy, and connection multiplexing lets several commands reuse one authenticated session. Use forwarding only for a specific, permitted path and bind the local listener narrowly when it should not be available to other users. Bastion policies can constrain forwarding destinations, and `ControlMaster` sockets should have protected paths and sensible lifetimes. See the [visual forwarding guide](https://ittavern.com/visual-guide-to-ssh-tunneling-and-port-forwarding/), [developer tunnel patterns](https://medium.com/@bektiaw/ssh-tunneling-the-underrated-superpower-every-developer-should-know-e1399bf7e9ea), and [SSH toolbox overview](https://medium.com/githubdaily/ssh-is-more-than-remote-login-its-an-encrypted-communication-toolbox-758386a3274a).

## Use SSH certificates for managed fleets

An SSH certificate authority signs user or host public keys, allowing clients and servers to trust a small set of CA keys instead of maintaining every key in every `authorized_keys` or `known_hosts` file. Limit certificates by principal, validity period, and extensions; keep signing keys offline or protected; and plan revocation with key revocation lists. Host certificates can prevent the first-connection trust prompt from becoming a habit of accepting unknown keys. The [SSH certificates guide](https://jpmens.net/2026/04/03/ssh-certificates-the-better-ssh-experience/) walks through host and user CA configuration.

For user keys, Ed25519 is a compact modern default where all clients support it. RSA remains useful for older interoperability requirements; choose a supported key size and modern signature algorithm rather than assuming file size reflects security. The [Ed25519 versus RSA comparison](https://medium.com/@u.mair/ed25519-vs-rsa-why-modern-ssh-uses-smaller-keys-e954b5ccddb6) explains the practical tradeoffs.

## Keep remote access observable and recoverable

For an internet-facing SSH service, remove unused authentication paths, restrict administrative access where possible, keep OpenSSH patched, and review authentication logs for unexpected users, source networks, and repeated failures. Passwordless key login improves both security and automation, but key enrollment and revocation need an owner and a documented process. Do not forward an agent through an untrusted host: a compromised remote machine may use the forwarded agent to request signatures during that session. Keep a second administrative path available before tightening `sshd` settings.

A login alert is useful as a signal only if it reports the account, source, and time and reaches a monitored destination. Alerts complement journal or auth-log review; they do not replace it. Sources with operational examples include [SSH key authentication](https://freedium-mirror.cfd/https://blog.devops.dev/passwordless-ssh-login-using-ssh-key-authentication-11c8d0f0cb63), [SSH and tmux operations](https://freedium-mirror.cfd/piedpay.medium.com/ssh-tmux-the-ultimate-guide-to-linux-operations-65d16ad732d6), [why agent forwarding is risky](https://freedium-mirror.cfd/https://medium.com/@bornaly/why-i-always-disable-ssh-agent-forwarding-on-linux-and-how-attackers-steal-their-keys-through-it-52c52573fa2f), and [emailing an administrator about a new SSH login](https://freedium-mirror.cfd/lovethepenguin.com/stop-intruders-in-their-tracks-get-an-email-every-time-someone-logs-in-via-ssh-603a97d1a7e2).
