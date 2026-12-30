# Layer 4 Load Balancing and Health Checks

A TCP connection to the virtual address succeeds, yet every second request stalls. A load balancer can establish a connection to both backends even when only one can serve useful work. Start with a prediction about what each check actually exercises.

## Compare observations from the same client path

| Observation | What it demonstrates | What remains open |
| --- | --- | --- |
| A connection to the virtual address succeeds | A listener answered | Whether any backend completed a request |
| A direct TCP connection to each backend succeeds | Both listeners accept connections from the test host | Whether either process can serve a response |
| One backend times out on a small application request | The failure follows that backend under the tested conditions | Whether a dependency, overload or configuration caused it |

Use a harmless request that resembles normal traffic. Keep the hostname, protocol and deadline constant when comparing the pool with individual backends. Reuse of one persistent connection may keep all requests on one backend, so test fresh connections too.

## Work through the transition

Suppose probes start every five seconds and two consecutive failures remove a backend from rotation. The probe at second 0 succeeds. The backend fails just afterward. Immediate failures at seconds 5 and 10 cause removal at second 10. A two-second timeout on each attempt moves those observations to seconds 7 and 12 if the starts stay fixed. A scheduler that waits five seconds after completion behaves differently.

Record the last successful probe, first failure, change in pool membership and last failed client request. Existing connections can outlive removal from new connection selection. Repeat with every backend unavailable and document what the client actually receives.

## Compare NGINX stream balancing with HAProxy

For TCP services, NGINX's stream module can distribute connections without terminating the application protocol. Choose a balancing method that matches the service: round robin spreads new connections simply, least connections responds to uneven session lengths, and a stable hash can keep a client near the same backend. Configure health checks or a clear failure-detection strategy and test what happens when every backend is unavailable. A load balancer still needs redundancy, monitoring, and a plan for preserving client identity. The [NGINX Layer 4 walkthrough](https://medium.com/@u.mair/creating-a-layer-4-load-balancer-with-nginx-93607f5d623d) demonstrates stream proxy configuration.

HAProxy offers another route for TCP or HTTP balancing and can combine backend checks with TLS termination. On a VPS with a single routed address, understand whether the provider expects a routed `/32`, a private bridge, or an additional interface before applying a generic Ubuntu guide. The [HAProxy Ubuntu example](https://medium.com/@fitservers/how-to-install-and-configure-haproxy-as-a-load-balancer-on-ubuntu-24-04-6ef6055bcdd2) is an installation reference; the network topology determines whether that configuration will work in a particular host.
