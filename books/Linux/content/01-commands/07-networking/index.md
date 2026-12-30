---
title: Intro
---

# Intro

Configure and diagnose connectivity: addresses and routes (`ip`), sockets (`ss`), DNS, HTTP clients, SSH/file transfer, VPNs (`wg`), firewalls, benchmarking (`iperf3`), and packet capture. Prefer modern tools (`ip`/`ss`/`nft`) over legacy ones.

## Commands in this part

| Command | Role |
|---------|------|
| [`ip`](01-ip.md) | ip (from iproute2) configures and displays interfaces, addresses, routes, neighbors, rules, and tunnels. |
| [`ss`](02-ss.md) | ss (socket statistics) inspects TCP/UDP/UNIX sockets. |
| [`ping`](03-ping.md) | ping sends ICMP Echo Request packets and reports whether a host answers with Echo Reply, plus round-trip time (RTT). |
| [`traceroute`](04-traceroute.md) | traceroute maps the path packets take toward a destination by sending probes with increasing TTL and reading ICMP… |
| [`mtr`](05-mtr.md) | mtr (My Traceroute) combines continuous ping and traceroute: it probes each hop on the path and updates loss and… |
| [`dig`](06-dig.md) | dig (Domain Information Groper) queries DNS servers and prints detailed answers. |
| [`host`](07-host.md) | host is a simple DNS lookup utility from BIND tools. |
| [`nslookup`](08-nslookup.md) | nslookup queries DNS name servers interactively or non-interactively. |
| [`doggo`](09-doggo.md) | doggo is a modern command-line DNS client with colorful, human-friendly output. |
| [`resolvectl`](10-resolvectl.md) | resolvectl manages and queries systemd-resolved: DNS servers, search/route domains, LLMNR/mDNS, DNSSEC/DoT status,… |
| [`curl`](11-curl.md) | curl transfers data to/from URLs. |
| [`wget`](12-wget.md) | wget is a non-interactive downloader for HTTP(S), FTP, and related protocols. |
| [`ssh`](13-ssh.md) | ssh (OpenSSH client) creates encrypted sessions to a remote host for shell access, command execution, port… |
| [`scp`](14-scp.md) | scp (secure copy) copies files to or from a remote host over SSH. |
| [`rsync`](15-rsync.md) | rsync synchronizes files and directories locally or over a remote shell (almost always SSH). |
| [`nc`](16-nc.md) | nc (netcat) is a Swiss-army TCP/UDP tool: open connections, listen for inbound sockets, scan ports simply, and pipe… |
| [`tcpdump`](17-tcpdump.md) | tcpdump captures and displays packets on a network interface. |
| [`nmap`](18-nmap.md) | The nmap (Network Mapper) is a powerful open-source tool for network exploration, security scanning, and auditing. |
| [`openssl`](19-openssl.md) | openssl is a Swiss-army toolkit for TLS/SSL, X.509 certificates, keys, digests, and simple encrypted files. |
| [`nmcli`](20-nmcli.md) | nmcli is the CLI for NetworkManager. |
| [`ufw`](21-ufw.md) | ufw (Uncomplicated Firewall) is Ubuntu’s friendly frontend to netfilter. |
| [`nft`](22-nft.md) | nft is the userspace CLI for nftables, the modern Linux packet-filtering framework that replaces legacy iptables… |
| [`iptables`](23-iptables.md) | iptables configures IPv4 packet filtering/NAT via netfilter. |
| [`ifconfig`](24-ifconfig.md) | ifconfig configures and displays network interfaces from the legacy net-tools package. |
| [`netstat`](25-netstat.md) | netstat displays network connections, listening sockets, routing tables, and interface statistics from the legacy… |
| [`ftp`](26-ftp.md) | ftp is the classic interactive client for the File Transfer Protocol. |
| [`telnet`](27-telnet.md) | telnet is a historic remote terminal protocol client. |
| [`ssh-keygen`](28-ssh-keygen.md) | ssh-keygen creates and manages SSH key pairs, fingerprints host keys, and can update known_hosts. |
| [`ssh-copy-id`](29-ssh-copy-id.md) | ssh-copy-id installs your public key on a remote account’s ~/.ssh/authorized_keys with safer permissions than… |
| [`sftp`](30-sftp.md) | sftp is the interactive SSH file-transfer client (SFTP subsystem). |
| [`ethtool`](31-ethtool.md) | ethtool queries and controls Ethernet NIC settings: link speed/duplex, offloads, ring parameters, and driver info. |
| [`firewall-cmd`](32-firewall-cmd.md) | firewall-cmd is the client for firewalld, the dynamic firewall manager on Fedora, RHEL, CentOS Stream, and many… |
| [ssh-agent / ssh-add](33-ssh-agent.md) | ssh-agent holds decrypted private keys in memory; ssh-add loads, lists, locks, and removes those identities. |
| [Certificate renewal audit](34-cert-renewal-audit.md) | Read real certificate lifetimes, ask the CA when to renew (ACME ARI), and find renewal schedules and alerts that hard-code a 90-day lifetime before 64-day (2027) and 45-day (2028) certificates arrive. |
| [poll, epoll and io_uring](35-poll-epoll-io-uring.md) | poll vs epoll vs io_uring |
| [`iperf3`](36-iperf3.md) | iperf3 benchmarks raw TCP/UDP network throughput, parallel streams, jitter, and packet loss between hosts. |
| [`wg` / `wg-quick`](37-wg.md) | Configures and inspects WireGuard VPN interfaces, Curve25519 keys, and peer handshakes. |

## Suggested starting points

1. Local stack: `ip`, `ss`, `nmcli`/`resolvectl` as appropriate.
2. Path & speed checks: `ping`, `traceroute`/`mtr`, `iperf3`, then `dig`/`host` for DNS.
3. HTTP and APIs: `curl` (and `wget` for simple downloads).
4. Remote admin & VPNs: `ssh`, keys via `ssh-keygen`/`ssh-copy-id`/`ssh-agent`, files via `scp`/`sftp`/`rsync`, tunnels via `wg`.
5. Firewalls: `ufw` (Ubuntu), `firewall-cmd` (firewalld), or `nft`/`iptables`.
6. Deep debug: `tcpdump`, `nmap`, `openssl`, `ethtool`.
7. TLS certificates that renew themselves: the certificate renewal audit (ARI, fraction-of-lifetime alerts, deploy hooks).

## Related parts

- System monitoring — correlate with host load (`nethogs`)
- Security — host hardening beyond the firewall
- Services and runtime — network targets and sockets

Continue with the individual command pages in this part.
