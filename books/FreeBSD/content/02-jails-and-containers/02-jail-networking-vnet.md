# Jail networking with VNET

## Connect jails through explicit virtual networks

VNET jails can attach to `epair` interfaces and bridges, giving each jail its own address and route table. A useful multi-tier layout keeps database replication on a private bridge, application-to-database traffic on a separate internal segment, and only the reverse proxy on the public interface. Write down the interface-to-jail mapping and firewall path before adding more hosts; otherwise a working lab can become difficult to debug when routes overlap.

Start with static addresses and one simple bridge, verify connectivity from both sides, then add routing or a load balancer. If TLS or application traffic crosses a less trusted segment, protect it at the application or tunnel layer rather than relying on a private address alone. The [two-host VNET network example](https://blog.uxtly.com/freebsd-jails-network-setup) demonstrates this segmented pattern.

Jails can share the host network stack or receive a virtual network stack of their own. Shared networking is simple and efficient, while VNET gives a jail its own interfaces, addresses, routes, and firewall context.

## Shared-stack addressing

With shared networking, the host owns the interfaces and routes. A jail can be assigned one or more addresses on a host interface. This works for straightforward services, but port conflicts and per-jail routing policy need careful planning because the network stack is shared.

## VNET with epair and bridge

![FreeBSD VNET jail networking with epair and if_bridge](../../images/diagram-freebsd-vnet-jail-networking.svg)

A common VNET pattern connects an `epair` pair between a jail and a host bridge. The host side joins the bridge; the jail side is moved into the jail and renamed as an interface such as `vnet0`. Addressing can be assigned statically or by DHCP, and the host can route or NAT traffic as required.

Plan interface names and bridge membership before creating many jails. Make startup order explicit so the interface exists before the jail service starts. A jail that boots without its expected interface can appear healthy while having no useful network access.

## Route and filter deliberately

If the host routes between jail networks, enable forwarding deliberately and constrain traffic with PF or the selected firewall. Avoid bridging untrusted workloads directly onto the home LAN. Document which addresses are reachable from outside, which services are exposed, and how return traffic is routed.

Test the path from both ends: inspect the jail's routes and sockets, then connect from an authorized client. Packet captures on the host bridge and jail interface help locate the point where traffic stops.
