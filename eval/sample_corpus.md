# CloudPulse Engineering & Operations Handbook

## 1. Platform Overview and SLA Commitments
CloudPulse is a real-time observability platform built for distributed microservices. Our production ingestion tier runs across three AWS availability zones in `us-east-1` and `eu-central-1`, processing an average of 4.2 billion telemetry events per day. Enterprise customers receive a contractual 99.95% monthly uptime SLA, while Pro tier customers receive a 99.9% uptime target. Planned maintenance windows occur on the first Sunday of each month between 02:00 and 04:00 UTC and are excluded from SLA calculations only when announced at least 72 hours in advance.

Incident severity levels are strictly classified from SEV-1 to SEV-4. A SEV-1 incident indicates complete unavailability of ingestion or alerting for more than 5% of active tenants, requiring an initial engineering response within 10 minutes and executive status updates every 30 minutes. A SEV-2 incident covers degraded query latency exceeding 8 seconds at the 95th percentile and requires response within 30 minutes. SEV-3 and SEV-4 incidents are triaged during standard business hours (09:00–18:00 UTC).

Customer SLA credits are issued automatically on the subsequent monthly invoice whenever monthly availability drops below threshold: a 10% credit applies between 99.90% and 99.949% on Enterprise, a 25% credit applies between 99.0% and 99.89%, and a 50% credit applies if availability falls below 99.0%. Service status updates are published to `status.cloudpulse.io` via an isolated static failover bucket hosted in Cloudflare R2 so incident communication remains reachable even during regional AWS outages.

## 2. Data Ingestion, Retention, and Compression
Telemetry payloads enter via gRPC on port 4317 or HTTPS JSON on port 4318 using OpenTelemetry schemas. Maximum single-batch payload size is capped at 4 MB uncompressed; requests exceeding 4 MB receive HTTP `413 Payload Too Large`. Incoming spans are buffered in Apache Kafka with a 48-hour replay retention window before being written as Zstandard-compressed Parquet segments to object storage.

Retention defaults depend on subscription plan and signal type:
- Metrics: 13 months on Enterprise, 90 days on Pro, and 14 days on Starter.
- Structured Logs: 90 days on Enterprise, 30 days on Pro, and 7 days on Starter.
- Distributed Traces: 30 days on Enterprise, 14 days on Pro, and 3 days on Starter.

All PII fields matching credit card patterns, Social Security Numbers, or bearer authorization headers are automatically redacted at the edge collector before Kafka persistence using deterministic SHA-256 tokenization with a tenant-scoped salt rotated every 180 days. Collectors also enforce cardinality guardrails: any metric series exceeding 50,000 unique label combinations per tenant per hour is throttled and flagged in the `cloudpulse_dropped_series_total` internal audit counter.

## 3. Query Engine, Storage Tiering, and Caching
The CloudPulse Query Engine separates hot, warm, and cold analytical tiers. The most recent 48 hours of metrics and logs reside on NVMe-backed ClickHouse shards for sub-second interactive filtering. Data older than 48 hours and up to 30 days is served from warm EBS-backed ClickHouse replicas with bloom-filter secondary indices on `trace_id`, `service.name`, and `http.status_code`. Historical segments older than 30 days are queried lazily from S3 Parquet files using ephemeral DuckDB worker pools that scale horizontally from 2 to 40 pods based on queue depth.

To protect shared cluster stability, individual PromQL and LogQL queries are bounded by strict execution limits:
- Maximum query lookback range per request: 90 days on Enterprise, 30 days on Pro, and 7 days on Starter.
- Maximum scanned rows per query: 500 million rows before returning HTTP `422 Unprocessable Entity` with a suggestion to narrow time bounds or add indexed filters.
- Query result caching: identical deterministic dashboard queries aligned to 60-second step intervals are cached in Redis for 45 seconds, achieving an average 68% cache hit ratio across executive overview boards.

## 4. Authentication, Rate Limits, and API Quotas
Service-to-service API requests require an `X-CloudPulse-Key` header paired with a short-lived JWT signed using EdDSA (Ed25519). API tokens expire automatically after 90 days if unused and must be rotated immediately upon team member offboarding. Multi-factor authentication via WebAuthn hardware keys or TOTP is mandatory for all dashboard administrators.

API rate limits are enforced at the Envoy edge gateway using a token bucket algorithm:
- Ingestion endpoint (`/v2/ingest`): 25,000 requests per minute per tenant on Enterprise, 5,000 on Pro, and 500 on Starter.
- Query endpoint (`/v2/query`): 600 queries per minute per tenant on Enterprise, 120 on Pro, and 30 on Starter.
- Alert configuration endpoint (`/v2/alerts`): 60 mutations per minute across all tiers.

When a client exceeds its quota, Envoy returns HTTP `429 Too Many Requests` along with a `Retry-After` header indicating seconds until token replenishment. Burst traffic up to 1.5x the sustained rate is permitted for up to 15 seconds. Tenant administrators can configure IP allowlists in CIDR notation, and all administrative key creations, deletions, and role changes are streamed immutably to an append-only audit log retained for 7 years.

## 5. Alerting Engine, Routing, and Noise Reduction
Alert rules are evaluated every 30 seconds by stateless evaluator workers partitioned by tenant hash. Each alert rule supports a `for` duration (minimum 1 minute, maximum 24 hours) to avoid firing on transient spikes. When an alert transitions from `PENDING` to `FIRING`, notifications are dispatched asynchronously via PagerDuty, Opsgenie, Slack webhooks, or signed HTTPS webhooks (`X-CloudPulse-Signature` using HMAC-SHA256).

To prevent alert storms during cascading failures, the Alerting Engine applies two deduplication layers:
1. Fingerprint grouping by `alertname`, `cluster`, and `service` within a 5-minute aggregation window.
2. Parent-child inhibition rules: when a `NodeDown` or `RegionUnreachable` alert fires, downstream `PodCrashLooping` and `HighLatency` alerts for the same cluster are automatically suppressed until the root alert resolves.

Webhook delivery retries use exponential backoff starting at 2 seconds up to 5 attempts over 10 minutes; persistently failing endpoints after 20 consecutive failures are automatically paused and reported to the tenant's billing contact email.

## 6. Deployment Pipeline and Rollback Policy
All backend services are packaged as multi-stage distroless Docker images and deployed to Amazon EKS via ArgoCD GitOps manifests. Every pull request must pass unit tests, integration tests against ephemeral LocalStack containers, and a container vulnerability scan via Trivy blocking any CRITICAL CVEs.

Production rollouts follow a mandatory canary progression:
1. Deploy to 5% of production pods and observe error rate and p99 latency for 15 minutes.
2. Promote to 25% of pods for 20 minutes if HTTP 5xx rate stays below 0.2%.
3. Promote to 100% only after synthetic end-to-end health checks pass consecutively for 10 minutes.

Automatic rollback triggers immediately via Argo Rollouts if HTTP 5xx errors exceed 0.5% over any 3-minute window or if pod OOMKills occur twice within 5 minutes. Manual rollbacks can also be executed by on-call engineers using the `cpctl rollback --service <name> --revision <n>` CLI command. Database schema migrations are strictly forward-compatible expand-and-contract changes executed as pre-sync Kubernetes Jobs, and destructive column drops are prohibited until two full release cycles after code references are removed.

## 7. Security Compliance, Encryption, and Disaster Recovery
CloudPulse maintains SOC 2 Type II and ISO 27001 certifications audited annually by an independent third-party assessor. All customer telemetry data at rest in S3, EBS, and RDS PostgreSQL metadata stores is encrypted using AES-256-GCM with customer-managed AWS KMS keys (CMKs) available as an Enterprise add-on. Data in transit across all internal service meshes is encrypted via mutual TLS (mTLS) enforced by Istio with 24-hour rotating X.509 certificates.

Disaster recovery targets are tested quarterly through automated Chaos Engineering game days:
- Recovery Point Objective (RPO): 5 minutes for configuration metadata in Aurora Global Database, and 15 minutes for buffered ingestion telemetry via cross-region S3 replication.
- Recovery Time Objective (RTO): 30 minutes for full control-plane failover from `us-east-1` to `us-west-2`.

Backup snapshots are immutable using AWS S3 Object Lock in Compliance mode for 35 days, ensuring ransomware or accidental administrative deletion cannot purge recovery points.

## 8. On-Call Rotation, Postmortems, and Budget Alerts
Engineering teams follow a primary-and-secondary weekly on-call rotation starting every Tuesday at 16:00 UTC. Engineers receive a flat $450 weekly standby stipend plus 1.5x hourly compensation for active incident response outside local working hours. After any SEV-1 or SEV-2 incident, the incident commander must publish a blameless postmortem within 48 hours of resolution, including a timeline, root cause analysis using the "5 Whys" method, and at least two tracked remediation action items with target completion dates.

Cloud infrastructure spend is monitored daily using FinOps anomaly rules. Any single microservice whose daily AWS cost increases by more than 20% week-over-week or exceeds $2,500 in a 24-hour period triggers an automated Slack alert in `#infra-finops` and requires owner justification within one business day. Monthly engineering capacity reviews compare p95 CPU saturation against committed Reserved Instance and Savings Plan coverage, targeting at least 78% compute commitment utilization across production EKS node groups.

## 9. SDKs, Developer Tooling, and Telemetry Sampling
CloudPulse publishes official instrumentation SDKs for Go (`cloudpulse-go`), Python (`cloudpulse-py`), TypeScript (`@cloudpulse/sdk`), and Rust (`cloudpulse-rs`). All SDKs wrap standard OpenTelemetry exporters and inject W3C `traceparent` headers automatically across HTTP and gRPC boundaries.

To manage ingestion costs on high-throughput services, CloudPulse supports both head-based and tail-based sampling:
- Head-based sampling defaults to 10% (`0.10`) for healthy `2xx` HTTP requests while preserving 100% of requests with `5xx` status codes or latency above 1,500 ms.
- Tail-based sampling runs inside stateful OpenTelemetry gateway collectors with a 30-second trace assembly buffer, allowing dynamic retention of error traces even when the root span initially appeared healthy.

Developers testing locally can run `cpctl dev-collector --port 4317` to inspect spans in an interactive terminal UI without sending traffic to CloudPulse Cloud or consuming tenant quota.

## 10. Multi-Region Federation and Cross-Cluster Queries
Global Enterprise deployments span multiple CloudPulse regions (`us-east-1`, `eu-central-1`, and `ap-southeast-1`) without replicating raw telemetry across borders. Each regional control plane maintains local data residency to satisfy GDPR and SOC 2 regional isolation mandates, while a lightweight federated query coordinator dispatches scatter-gather subqueries over mTLS WireGuard tunnels when a dashboard requests a global view.

Cross-region federated queries enforce a strict 12-second per-region timeout (`FEDERATED_REGION_TIMEOUT_MS=12000`). If one region fails to respond within 12 seconds, the coordinator returns partial results accompanied by a `X-CloudPulse-Partial-Regions` response header listing any timed-out region identifiers rather than failing the entire dashboard panel. Global aggregate histograms merge quantile sketches using DDSketch with relative accuracy parameter `alpha=0.01`, keeping cross-region network payload overhead under 64 KB per panel query.

## 11. Edge Collector Architecture and Backpressure Handling
The `cloudpulse-agent` daemon runs as a Kubernetes DaemonSet with a default memory limit of 256 MiB and CPU limit of 500 millicores per node. It tails container stdout logs from `/var/log/pods` via `inotify` file descriptors and scrapes Prometheus `/metrics` endpoints every 15 seconds. Checkpoint offsets are persisted to `/var/lib/cloudpulse/checkpoints.sqlite` every 5 seconds so pod restarts resume cleanly without duplicating or dropping log lines.

Under downstream Kafka saturation or transient network partitions, the edge collector activates a two-stage backpressure buffer:
1. In-memory ring queue holding up to 32 MB of compressed Protobuf batches.
2. Spill-to-disk WAL queue in `/var/lib/cloudpulse/spool` capped at 2 GB per node using FIFO eviction once disk saturation exceeds 85%.

When the collector enters disk-spill mode, it emits a `collector_spool_active=1` heartbeat metric and throttles low-priority `DEBUG` log streams first while preserving `ERROR` and `WARN` records.

## 12. Billing, Metering, and Overage Guardrails
CloudPulse usage billing is metered hourly across three independent dimensions:
- Ingested volume: measured in uncompressed gigabytes per month (`$0.45/GB` on Pro, `$0.30/GB` on Enterprise).
- Active custom metric series: billed per 1,000 unique monthly active time series beyond the plan's included baseline (`10,000` series included on Starter, `100,000` on Pro, `1,000,000` on Enterprise).
- Retention extension add-ons: billed per TB-month of Zstandard-compressed Parquet stored beyond default tier retention.

To protect customers from unexpected billing spikes caused by runaway debug logging or high-cardinality label explosions, workspace owners can configure hard daily ingestion caps in the Billing Console. When a tenant reaches 80% of its daily cap, CloudPulse sends warning notifications to billing contacts and Slack; at 100% saturation, non-critical `INFO` and `DEBUG` ingestion returns HTTP `429` with reason code `DAILY_CAP_EXCEEDED` while `SEV-1` synthetic health probes and `ERROR` logs remain exempted up to a 15% safety buffer.

## 13. Standard Incident Runbooks and Escalation Matrix
During an active SEV-1 outage, the Primary On-Call Engineer assumes the Incident Commander (IC) role until an Engineering Manager relieves them or the incident resolves. The IC creates a dedicated Slack channel named `#inc-YYYYMMDD-<short-slug>` and assigns a Communications Lead to update `status.cloudpulse.io` every 30 minutes.

Runbook RB-104 covers ClickHouse shard lag exceeding 90 seconds:
1. Inspect Kafka consumer lag using `cpctl kafka lag --group clickhouse-sink`.
2. Verify NVMe disk utilization on affected ClickHouse pods; if disk usage exceeds 88%, trigger emergency TTL compaction via `cpctl storage compact --tier hot`.
3. Scale the `clickhouse-ingestor` Deployment from 6 to 12 replicas and monitor consumer lag recovery for 10 minutes.
4. If lag continues growing due to a malformed tenant payload, temporarily isolate the offending `tenant_id` into the dead-letter topic `dlq.telemetry.v2` and notify the assigned Technical Account Manager.

Runbook RB-209 covers Envoy Gateway 5xx spikes caused by expired Ed25519 JWKS verification keys: verify key rotation sync on `auth-key-distributor` pods, force a JWKS cache refresh via `cpctl auth refresh-jwks`, and confirm error rates return below 0.1% across all availability zones.
