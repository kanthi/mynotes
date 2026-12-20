# PF, WireGuard, and address planning

## Add addresses without losing the management path

Additional IPv4 or IPv6 addresses should be tied to the correct interface and configured persistently through the host's network configuration. Before changing a remote VPS, confirm the provider's gateway and prefix model, add the new address in a way that preserves the current SSH route, and keep console access available for recovery. Validate both route selection and firewall rules after the change; an address that responds locally may still be unreachable from the intended network.

The [FreeBSD VPS address guide](https://blog.radwebhosting.com/guide-to-configuring-additional-ip-addresses-in-freebsd-vps/) is the source reference for this operational checklist.

FreeBSD can serve as a router or a multi-homed host, but routing and firewall policy should be designed together. Write down interfaces, routes, address ownership, and the path management traffic takes before applying rules remotely.

## Addressing and routes

Use `ifconfig` and `netstat -rn` to inspect interface state and routing. Additional IPv4 or IPv6 addresses need explicit interface configuration and a return route from upstream networks. For a VPS, verify provider-specific gateway and prefix behavior before applying a generic host configuration.

Keep address allocation in a small table or source-controlled inventory. Duplicate addresses and asymmetric routes often look like firewall faults, so verify neighbor discovery, gateway reachability, and route selection first.

## Filter with PF

PF rules should express a default-deny policy, allow required management access, and then open only the services the host provides. Load and inspect a candidate ruleset before replacing the active one. Use anchors to separate host, jail, and service policy where that makes ownership clearer.

For remote firewall changes, schedule a rollback or keep an out-of-band console. A syntactically valid ruleset can still block the SSH session needed to repair it.

## WireGuard as a private path

![FreeBSD WireGuard gateway and PF filtering](../../images/diagram-freebsd-pf-wireguard-gateway.svg)

WireGuard peers are defined by keys and allowed IP ranges. Keep private keys readable only by the service account or root, restrict peer routes to the intended networks, and verify both handshake state and actual traffic flow. A successful handshake does not prove that forwarding, firewall, or DNS configuration is correct.

## Use a FreeBSD host as a WireGuard gateway

A small FreeBSD gateway can terminate WireGuard peers, forward both IPv4 and IPv6, and apply DNS-based filtering for clients whose traffic uses it. Plan forwarding and firewall rules together, verify that allowed routes do not accidentally bypass the tunnel, and decide whether all traffic or only DNS should traverse the VPN. Keep block-list updates scheduled and review the source and format of each list before loading it into filtering rules. The [FreeBSD WireGuard, IPv6, and ad-blocking guide](https://freebsdfoundation.org/our-work/journal/browser-based-edition/networking-10th-anniversary/make-your-own-vpn-freebsd-wireguard-ipv6-and-ad-blocking-included/) walks through one such setup.

Vector Packet Processing (VPP) is a user-space packet-processing framework aimed at high-throughput routing and network functions. Porting or running it on FreeBSD involves more than installing a package: validate supported interfaces, drivers, CPU pinning, and the path used to move packets between the kernel and user space. Treat the [VPP on FreeBSD discussion](https://www.linkedin.com/pulse/vpp-freebsd-part-1-pim-van-pelt-akrlf/) as a porting and performance exploration, and benchmark on the actual hardware before choosing it for a router.
