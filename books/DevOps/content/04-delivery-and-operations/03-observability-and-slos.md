# Metrics, logs, and SLOs

Observability connects system behavior to decisions. Metrics show trends and alert conditions, logs provide event details, and traces follow requests across service boundaries. Collecting data without retention, ownership, or a response path creates cost without much reliability.

## Define service objectives

An SLI measures a user-visible property such as successful request rate or latency. An SLO sets a target over a time window, and an error budget makes the allowed unreliability explicit. Choose indicators that reflect what users experience rather than internal component health alone.

Prometheus can collect time-series metrics, while Grafana can render dashboards and alerts across data sources. Keep label cardinality bounded and make alerts actionable. An alert should state the service impact, the threshold, and a link to the next diagnostic step.

## Correlate telemetry

Centralized logs help when containers move or hosts fail. Loki is one option for label-oriented log storage; other systems may fit different search and retention needs. Scrub secrets and personal data, and set a retention policy that matches incident and compliance needs.

OpenTelemetry can standardize instrumentation and send traces, metrics, and logs to collectors. Propagate trace context through dependencies, sample intentionally, and test the pipeline during load. For SLO burn-rate alerts, combine windows so a brief spike does not page the team while a sustained failure is noticed quickly.

Review dashboards after incidents. Remove panels that do not help explain or act on a failure.
