# Ingress and Gateway API

The [advanced Ingress routing guide](https://medium.com/@tushar.jadhav29/kubernetes-ingress-advanced-routing-deep-dive-with-diagrams-production-patterns-57204ce40092) is a worked reference for domain routing, TLS, and controller-specific traffic rules.

## Migrate ingress controllers in stages

When moving from an NGINX Ingress controller to an Istio Gateway, first inventory annotations and controller-specific behavior. Translate one low-risk route, compare TLS termination, timeouts, rewrites, authentication, and health checks, then test both failure and rollback paths before shifting the rest. Gateway API resources can clarify which team owns listeners and routes, but the selected implementation still determines which features actually work.

The [NGINX-to-Istio migration on AKS](https://medium.com/@sridharcloud/migrating-from-nginx-to-istio-ingress-gateway-on-aks-d983565f4d7f) is a case study in this staged approach. Evaluate Cilium and eBPF as a networking choice against current team skills, observability, and support needs; a faster dataplane is not automatically a better fit for every cluster.

Ingress controllers and Gateway API implementations provide HTTP routing into a cluster. The resource describes intent; the controller configures a proxy or load balancer that performs the actual routing.

## Select a controller by its lifecycle

An Ingress resource is useful when the controller and feature set are stable for the cluster. Gateway API separates infrastructure ownership from route ownership more explicitly and supports richer attachment and policy models. Both require a controller that implements the API version and features you use.

If replacing one controller with another, inventory annotations, TLS behavior, rewrite rules, timeouts, authentication, and custom policies. Translate one application at a time and compare the rendered configuration and health checks before moving production traffic.

## Keep TLS and DNS explicit

Decide where certificates are issued and renewed, where TLS terminates, and whether traffic is re-encrypted upstream. Store private keys in a secret mechanism with restricted RBAC. DNS records must point at the intended load-balancer address and be updated when that address changes.

For a homelab, a software load balancer may advertise service addresses on the local network. Confirm that the LAN supports the chosen address-advertisement method and that no other device claims the same address. Document the external and internal routing path so debugging does not stop at a healthy controller Pod.
