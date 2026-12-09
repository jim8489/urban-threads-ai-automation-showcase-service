# Patch 5–7 Operations Runbook

## Scope and runtime boundaries

Patch 5–7 completes the integration maintenance, operations alerting and operational hardening layer for the Urban Threads reference implementation. The Automation API remains the owner of integration configuration, health history, alerts and platform usage. The Urban Threads API remains the source of truth for store, inventory, CRM, ERP and shipping records. Cross-service reads and writes continue through authenticated API contracts only.

All sample records remain synthetic. The implementation does not enable real payments, courier dispatch, accounting postings or external email/SMS delivery. The production startup guard is intentionally retained.

## Release sequence

1. Back up the repository and confirm Patch 1–4 are applied. The Patch 5–7 installer checks for `PATCH234_APPLY_MANIFEST.json` and the expected Alembic revision chain.
2. Run the installer with `--check`. Resolve every compatibility error before using `--apply`.
3. Apply Patch 5–7. Review `PATCH567_APPLY_MANIFEST.json` and the timestamped backup directory printed by the installer.
4. Only after all seven patches are installed, run the coordinated validation plan in the project release checklist.
5. Apply the Automation API Alembic migrations during a planned maintenance window. Do not run `docker compose down -v`; the database volumes are persistent application data.
6. Rebuild the Automation API and start the optional `automation-integration-monitor` worker using the root Compose file, the existing backend overlay and `infrastructure/docker/docker-compose.patch567.yml`.
7. Confirm `/health/live`, `/health/ready`, `/health/metrics`, console operations overview, alert listing and integration health history.

## Monitoring worker

The worker probes non-disabled tenant integrations using the registered connector adapter and the connector's configured health endpoint. It records only status, duration and a safe error code; it never stores credentials, upstream response bodies or full URLs. A single worker replica is recommended for the local demonstration. Connector checks use the existing URL allowlist and connector request timeout controls.

Default settings are conservative and can be changed in the process environment:

- `INTEGRATION_HEALTH_CHECK_INTERVAL_SECONDS=300`
- `INTEGRATION_HEALTH_CHECK_TIMEOUT_SECONDS=10`
- `INTEGRATION_HEALTH_CHECK_BATCH_SIZE=50`
- `OPERATIONS_ALERT_FAILURE_THRESHOLD=3`
- `OPERATIONS_USAGE_WARNING_PERCENT=80`

The worker must be monitored as a process. If it is stopped, existing data and alerts remain available, but periodic health checks and alert reconciliation stop.

## Alerts and operations

Alerts are deduplicated by organization and a stable fingerprint. The monitor reconciles alerts from consecutive connector failures, failed/dead-letter webhook records, dead-letter workflow runs and persisted usage counters with quota snapshots. Usage alerts are created only when a real `limit_snapshot` is present; the system does not invent a budget or currency cost. Organization admins can acknowledge or resolve an alert; both actions create audit records.

A manual connector test is an authenticated, CSRF-protected admin action. Disabling an integration prevents normal connector use. The tenant AI setting remains the tenant-level control; `AI_GLOBAL_KILL_SWITCH=true` is the global emergency stop and takes effect after the Automation API process is restarted or its configuration is reloaded through the deployment mechanism.

## Correlation and metrics

Each Automation API HTTP request receives a validated or generated `X-Request-ID`. Handled responses return the identifier; it is included in the safe request log, persisted with operator audit events, and forwarded by the registered HTTP connector adapters to the connected business API. Unhandled exceptions are logged with the same identifier before the framework returns its server-error response. Structured request logs include the correlation ID, method, normalized route template (or a generic marker for unmatched routes), status class and duration only. Request/latency metrics returned by `/health/metrics` are process-local, bounded-window measurements. They are suitable for local diagnostics, not durable monitoring, alert delivery or multi-process aggregation. A hosted deployment must forward logs and metrics to an independently operated monitoring system.

## Backup, restore and rollback

- Back up both PostgreSQL databases independently before a release. Never assume a single database dump represents both systems.
- Keep backup files outside the repository and protect them with access controls and encryption.
- Perform a restore rehearsal against an isolated database before a hosted pilot. Verify tenant data, source documents, connector metadata and integration alert history.
- If application code must be rolled back, stop the new worker, roll back the application release and use a reviewed Alembic downgrade only when the previous application version is compatible with the downgraded schema.
- Do not downgrade while newer application code is still running. Do not remove or recreate named database volumes as a rollback method.
- Preserve `PATCH567_APPLY_MANIFEST.json` and the backup directory until the release is accepted.

## Production gate

This patch does not certify the project for production. Before real customer data or a hosted client rollout, complete the security and acceptance checklist, MFA/role validation, external log/metrics integration, restore rehearsal, alert routing, provider privacy review, secret-manager configuration, TLS/WAF and egress controls, traffic/load tests, incident contacts and rollback rehearsal. The FastAPI production guard remains in place until the full review is completed.
