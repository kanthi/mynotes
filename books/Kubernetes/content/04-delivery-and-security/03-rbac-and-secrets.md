# RBAC and secrets

## Harden the workload and its control-plane access

Cluster security is layered. Keep API access private or tightly filtered, give human and automation identities only the verbs they need, and avoid privileged Pods unless the workload truly needs host access. Set a non-root user, read-only root filesystem, dropped capabilities, seccomp profile, and resource limits where the image supports them. Use NetworkPolicies to express which workloads may communicate, then verify that the installed CNI enforces them.

Pin production images by digest and use a trusted registry path with scanning and provenance checks. A scan does not prove that an image is safe, but it gives the team a repeatable way to detect known issues before rollout. The [cluster security guide](https://freedium-mirror.cfd/medium.com/devsecops-community/securing-kubernetes-clusters-learn-before-hackers-teach-you-22228784556f) and [Kubernetes Secret overview](https://freedium-mirror.cfd/aws.plainenglish.io/kubernetes-secret-c29eaa9764f2) are further reading for these controls.

## Synchronize external secrets with an explicit rotation path

An External Secrets controller can read values from Vault or another secret manager and create Kubernetes Secret objects for workloads. Restrict its provider identity to the exact paths it needs, and bind each ExternalSecret to the narrowest namespace and service account possible. Decide how often values are refreshed, how the application reloads them, and whether a provider outage should keep the last value or block new Pods. Base64 encoding in a Secret is not encryption; protect the API datastore and cluster backups as well.

Vault can also run inside Kubernetes, but then the cluster and Vault form a coupled recovery problem. Document unseal or auto-unseal, storage, backup, authentication, and disaster-recovery steps before putting production credentials there. The [External Secrets with Vault walkthrough](https://medium.com/curious-devs-corner/external-secrets-operator-with-vault-in-kubernetes-0598efd209e9) and [Vault-on-Kubernetes example](https://medium.com/curious-devs-corner/installing-vault-on-kubernetes-with-helm-chart-40f129400fc6) are deployment case studies.

Kubernetes RBAC controls which authenticated identities can perform actions on API resources. Start from the smallest set of verbs and resources needed by a person, controller, or workload. Avoid cluster-admin service accounts for routine automation.

## Scope permissions

Use Roles and RoleBindings for namespace-scoped access where possible. ClusterRoles can define reusable permissions, but binding one cluster-wide increases the blast radius. Review the effective permissions with `kubectl auth can-i` and remove bindings that are no longer used.

For a concrete review, start from a human or service identity and list the API groups, resources, namespaces, and verbs it actually needs. Prefer namespace Roles for application teams, reserve cluster-wide bindings for platform operations, and test both allowed and denied actions. The [RBAC practical guide](https://medium.com/write-a-catalyst/kubernetes-rbac-explained-complete-beginner-to-advanced-guide-with-practical-examples-354b9a7e3ac3) illustrates this permission model.

Workload identity should be short-lived and tied to the service account. Do not mount a service account token into Pods that do not call the Kubernetes API. For external cloud resources, use the provider's workload identity mechanism rather than static credentials when available.

## Keep secrets out of ordinary manifests

Kubernetes Secret objects are base64-encoded by default, not encrypted merely because they are called Secrets. Enable encryption at rest, restrict API access, and prevent secret values from appearing in logs or Git. Mount only the keys a container needs.

Vault integrations and External Secrets Operator can fetch data from an external secret store and materialize it for workloads. They add controllers and identity configuration that must be maintained. Define rotation behavior and what happens when the secret provider is unavailable. Test that rotated values reach the application without exposing them in rendered manifests.
