# Patch 5–7 Security and Reliability Acceptance

This checklist is a test plan, not a claim of certification or production readiness.

## Authorization and tenant isolation

- [ ] An organization member can read only their own operations overview, alerts and integration health history.
- [ ] A member without administrator privileges cannot run a manual health check, acknowledge an alert or resolve an alert.
- [ ] Alert and health-history lookups always filter by both organization ID and resource ID.
- [ ] Cross-tenant IDs return a safe not-found response and do not disclose whether another tenant owns the record.
- [ ] Mutating browser requests enforce the configured exact CORS origin and CSRF policy.

## Connector and webhook controls

- [ ] Health checks resolve an existing operator-approved connector; no API request accepts an arbitrary destination URL.
- [ ] Redirects remain disabled; response size and timeouts remain bounded by the existing connector implementation.
- [ ] A connector failure stores only a safe error code, duration and status. It never stores tokens, request headers, response bodies or exception text.
- [ ] Disabled connectors are not probed and cannot be used for normal business operations.
- [ ] Repeated failures produce one deduplicated alert; recovery resolves the matching alert.
- [ ] Duplicate webhook delivery and dead-letter state continue to be deduplicated by the existing provider event and idempotency constraints.

## Budget and alert behavior

- [ ] Usage alerts are based only on persisted `UsageCounter.limit_snapshot` values.
- [ ] A missing, zero or unlimited quota does not produce an invented percentage or cost alert.
- [ ] Alert acknowledgement and resolution are attributed to the authenticated user in the audit log.
- [ ] Alert status transitions and repeated alert occurrences do not create duplicate fingerprints for the same organization/source.

## Observability and data minimization

- [ ] A safe `X-Request-ID` is preserved; invalid or oversized values are replaced with a generated ID.
- [ ] Handled HTTP responses include `X-Request-ID`; unhandled exception logs carry the same request ID. Unmatched routes use a generic marker rather than raw path segments.
- [ ] Logs omit query strings, cookies, authorization headers, request bodies, secrets and personal data.
- [ ] `/health/metrics` reports bounded process-local counters and latency percentiles only; do not expose tenant labels, paths containing IDs or credentials.
- [ ] Readiness fails when the Automation database cannot be reached.
- [ ] Global and tenant AI disable controls are verified in the real request path, not merely displayed in the console.

## Reliability and release

- [ ] Worker restart does not lose persisted health checks or alert lifecycle state.
- [ ] A health-check timeout produces a bounded unhealthy result and does not block the whole monitoring cycle.
- [ ] A dead-letter webhook/workflow creates an alert and a clean source state resolves it on the next reconciliation.
- [ ] Alert and health-history queries remain tenant scoped under pagination/limit variation.
- [ ] PostgreSQL migration upgrade and downgrade are rehearsed against disposable test databases.
- [ ] The two database backups are independently restored and verified.
- [ ] The rollback procedure is exercised without deleting Docker volumes.
- [ ] The production startup guard remains enabled until every pilot readiness gate is approved.
