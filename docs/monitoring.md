# Monitoring and centralised logs

## Built-in observability

- `GET /api/health` reports the app version, selected search-provider mode, optional AI/ranker configuration, database directory availability and number of configured retailer domains. It does not expose secrets.
- The browser Work Monitor starts open, can be minimised into a movable bubble, and displays the request pipeline stages. It reports statuses from the server-side job queue rather than simply animating a guessed sequence. The image step is vision-model product identification and visible-text extraction; it is not a dedicated optical-character-recognition engine or reverse-image index.
- Python writes stage transitions to stdout with a timestamp, severity, logger name, job identifier, stage and state. Prompt text is deliberately not written to the stage log. The Java ranker logs only service startup and request counts.
- Docker health checks and Kubernetes readiness/liveness probes use the health endpoints.

## ELK / Elastic stack adapter concept

The service emits plain structured key-value text to stdout so Filebeat or Fluent Bit can collect it from the host/container runtime. A simple Logstash grok filter for the Python timestamp/level/logger prefix can start with:

```text
%{TIMESTAMP_ISO8601:timestamp} %{LOGLEVEL:level} %{DATA:logger} %{GREEDYDATA:message}
```

Parse `job=`, `stage=`, and `state=` from `message` into fields. Add retention, alert thresholds, dashboards and access controls in the team's Elastic Stack. Do not ingest prompts, uploaded image contents, API keys or personal data. For a production system, use JSON logs with a centrally defined schema, metrics/traces, dashboards, and explicit retention limits instead of relying only on line parsing.

This ZIP does not claim to deploy ELK itself: the course environment must provide the Elastic/Logstash/Beats services, credentials, storage and retention policy.


## CPU and memory limits (cgroups)

The Kubernetes manifests set CPU/memory `requests` and `limits` for both the Flask application and Java ranker. On standard Linux Kubernetes nodes, the container runtime and kubelet enforce these limits using Linux cgroups (the exact implementation depends on whether the node uses cgroup v1 or v2). The limits are conservative starting values for a classroom demonstration, not results from a capacity benchmark. For a report, capture `kubectl describe pod`, container restart counts, and resource usage under a repeatable test workload; tune limits only from measurements. Docker Desktop similarly runs Linux containers inside a managed Linux VM, so the host OS and Docker Desktop resource settings also matter.
