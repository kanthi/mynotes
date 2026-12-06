# A kubectl troubleshooting workflow

For interview practice, explain the evidence behind a diagnosis: identify the resource owner, follow events and logs, distinguish scheduling from readiness failure, and state how you would recover without losing data. This is more useful than reciting commands without context. The [Kubernetes interview preparation guide](https://medium.com/beyond-localhost/the-complete-kubernetes-interview-preparation-guide-048e712aca5a) provides scenario prompts for that practice.

## Diagnose from the outer symptom inward

Start by confirming the active context and namespace so commands target the intended cluster. Inspect the affected resource, its events, and its owner chain; for a failing Pod, compare `describe`, current logs, and `logs --previous` before changing a manifest. Check selectors and endpoints when a Service has no backends, and check node conditions and resource pressure when Pods remain pending. Change one variable at a time and preserve the event timeline before it expires.

Useful command-line shortcuts should make context visible, not conceal it. A shell prompt that shows the current context and namespace can prevent mistakes, while aliases should remain easy to expand and inspect. The [kubectl workflow tips](https://freedium-mirror.cfd/medium.com/@badawekoo/10-practical-ways-to-make-kubernetes-easier-with-kubectl-fc3bb67c0998) and [local debugging discussion](https://freedium-mirror.cfd/blog.devops.dev/mastering-kubernetes-debugging-from-basic-concepts-to-advanced-gitops-integration-1a85c6f1cba7) are references for improving this routine.

## Use dashboards and AI as navigation aids

A cluster dashboard such as Headlamp can make namespaces, workloads, and events easier to browse, but its Kubernetes identity should have only the read or write permissions the operator needs. Keep `kubectl` and the API's own status as the source of truth when a dashboard view is stale or incomplete.

AI-assisted diagnosis can help summarize events and suggest likely causes, but cluster output may contain credentials, internal hostnames, or customer data. Redact before sharing it with an external service, verify suggested commands, and never grant an assistant unrestricted write access as a shortcut for incident response. The [Headlamp overview](https://medium.com/curious-devs-corner/visualize-your-kubernetes-cluster-with-headlamp-a-modern-dashboard-for-devops-teams-6331683bffe2) and [AI-assisted debugging discussion](https://medium.com/kotaicode/stop-debugging-kubernetes-manually-let-ai-find-the-root-cause-b03295ce7ad5) are examples of these tools.

When a workload fails, move from the owning object to its dependencies. Check the current context and namespace first; many confusing incidents begin with commands pointed at the wrong cluster.

## Follow status and events

Start with `kubectl get` for the Deployment, Pods, Service, and Endpoints or EndpointSlices. Use `kubectl describe` to inspect conditions, scheduling decisions, and recent events. Events are short-lived in many clusters, so collect them early when investigating a transient failure.

If a Pod is not ready, inspect its container state and logs:

```sh
kubectl get pods -n app -o wide
kubectl describe pod -n app POD
kubectl logs -n app POD --all-containers
```

For a restarted container, use `kubectl logs --previous`. For a node scheduling issue, compare resource requests, taints, node selectors, and available capacity. For image pull failures, check the image name, registry access, and image-pull credentials.

## Trace a request path

For a connection failure, verify the Pod is ready, the Service selector matches its labels, and the Service port maps to the application port. Then inspect DNS, ingress or Gateway configuration, network policies, and the CNI dataplane. A healthy Pod does not prove that clients can reach it.

Use a temporary debug container or ephemeral Pod only with approved images and permissions. Avoid installing tools into a production image just for one investigation. Save the commands and observations in an incident note so the next failure starts with known evidence.

## Observe the cluster as one system

Start with Kubernetes events, pod conditions, and container logs, then correlate them with node and application metrics. A Grafana dashboard is useful when it groups control-plane and workload signals around the same time range; panels without alert thresholds or ownership tend to become decoration. For common failures, compare desired and actual state, inspect recent events, and check resource pressure before restarting a workload. Restarts can hide the evidence without fixing scheduling, image, configuration, or dependency problems.

For observability setup examples, see [integrating Kubernetes into Grafana](https://ledinhcuong99.medium.com/integrate-k8s-to-grafana-dashboard-9a9e7182fa0c) and the [Kubernetes interview guide's troubleshooting scenarios](https://medium.com/beyond-localhost/the-complete-kubernetes-interview-preparation-guide-048e712aca5a).
