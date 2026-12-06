# Metrics, logs, and traces

## Make dashboards answer a specific question

Connect Grafana to the metrics or logs backend the team already operates, then build panels around questions such as which nodes are saturated or which workload is restarting. Avoid dashboards that duplicate every metric without an owner or a response path. Use a read-only identity for visualization and keep alert rules with the monitoring configuration where they can be reviewed.

An eBPF-based observer can collect network and workload signals without adding a sidecar to every Pod, but it still relies on kernel capabilities and a compatible agent. Measure data volume and overhead, confirm which events are visible, and keep a troubleshooting path for nodes where the program cannot attach. A local clipping on eBPF-based Kubernetes monitoring informed this note; its vendor and version details should be checked against the current project documentation.

## Join application traces to cluster telemetry

Cluster metrics tell me where pressure is building; traces and application metrics help explain its effect on users. An APM agent can connect requests to services and dependencies, but it should use a scoped credential and redact sensitive attributes. Prefer a consistent trace context and a small set of useful service-level indicators over collecting every possible metric.

Logs need the same ownership and retention choices. Shipping container output centrally helps after a Pod disappears, but the collector, storage, and query layer need capacity limits and access controls. The [Kubernetes logging and monitoring guide](https://freedium-mirror.cfd/aws.plainenglish.io/kubernetes-logging-and-monitoring-complete-guide-2ce9d4bdba80) and [Datadog APM setup example](https://amanpathakdevops.medium.com/kubernetes-datadog-apm-setup-in-10-minutes-monitor-your-cluster-like-a-pro-b98c60de879f) illustrate telemetry paths; confirm current agent instructions against the vendor docs before rollout.

## Keep the telemetry stack proportional

Prometheus and Alertmanager are a flexible starting point for custom signals and alert rules; a commercial APM agent or a general-purpose monitor such as Zabbix may fit better when the team already operates that platform. Decide which layer owns collection and alerting before deploying multiple agents that scrape the same targets or page on duplicate conditions. A lab can use OpenTelemetry's demo services to learn trace propagation, but production alerts should come from the real application's service-level indicators.

For any chosen stack, check retention, data volume, and access control before adding dashboards. A dashboard that shows CPU and memory does not explain why a request is slow; correlate application traces, dependency latency, and cluster events. The [Prometheus and Alertmanager setup](https://medium.com/@muppedaanvesh/a-hands-on-guide-setting-up-prometheus-and-alertmanager-in-kubernetes-with-custom-alerts-%EF%B8%8F-f9c6d37b27ca), [Zabbix Kubernetes monitoring example](https://medium.com/devsecops-community/zabbix-kubernetes-monitoring-and-logging-in-the-smart-cost-saving-way-bf3e91892afb), and [OpenTelemetry demo](https://opentelemetry.io/docs/demo/) are useful comparison material.

## Use Metrics Server for a quick resource snapshot

Metrics Server collects recent CPU and memory measurements from node agents and exposes them through the Kubernetes resource metrics API. Once it is healthy, `kubectl top nodes` and `kubectl top pods -A` provide a fast view of current consumption. These readings help with triage and resource requests, but they are short-lived samples rather than a historical monitoring database; use Prometheus or another time-series system for trends, alerting, and capacity analysis.

If the API is unavailable, check the Metrics Server deployment and logs, API aggregation, and kubelet connectivity and certificate configuration before assuming the cluster has no metrics. The [Metrics Server practice exercise](https://medium.com/codetodeploy/kubernetes-monitoring-practice-test-monitor-cluster-components-with-metrics-server-cka-guide-55f0a9ebd982) informed this troubleshooting path.

Monitoring should answer operational questions: is the API available, are Pods becoming ready, is a node under pressure, and did a release increase errors or latency? A large dashboard collection is not useful if nobody knows what action its alerts require.

## Start with service and platform signals

Prometheus-compatible metrics provide a familiar interface for cluster and application telemetry. Track request rate, error rate, latency, saturation, restarts, pending Pods, and node capacity. Keep label cardinality bounded; user IDs and arbitrary request values do not belong in metric labels.

Grafana dashboards can present signals from Prometheus-compatible stores, but each dashboard should map to a question or runbook. Alert on conditions that need a response and include the affected service, time window, and next diagnostic step.

## Collect logs and traces with ownership

Centralized logs help when Pods are rescheduled or nodes fail. Choose a retention period and storage budget, and avoid logging credentials or entire payloads. Loki, OpenSearch, and other systems have different indexing and query trade-offs; select for actual search needs.

OpenTelemetry can standardize instrumentation and export traces and metrics through a collector. Propagate trace context across service boundaries and sample according to the debugging value and cost. Do not assume a demo application or agent can replace production instrumentation.

## Separate observation from control

Monitoring tools should not need cluster-admin simply to read metrics. Use read-only credentials and restrict dashboards to authorized users. Keep telemetry available during incidents by ensuring the monitoring stack is not dependent on the exact workload it is meant to diagnose.

## eBPF as an observability source

eBPF can expose kernel-level network and process signals without putting an application library in every service. In Kubernetes, this can help explain flows and latency across workloads, but it does not replace application metrics, traces, or useful logs. Choose signals that answer an operational question, check the kernel and agent requirements, and account for the cost and access scope of privileged node agents. The remaining decision is whether its reduced instrumentation overhead justifies its kernel requirements and operational complexity; validate tool and feature claims against current project documentation.

One eBPF monitoring case study attributes a sudden latency increase to monitoring agents consuming CPU even as application traffic held steady. The practical lesson is to include telemetry overhead in the diagnosis: compare application latency with node CPU, agent and sidecar resource use, and network signals before adding another exporter or collector. Use kernel-level visibility to reduce blind spots only when the added data can answer a specific question.
