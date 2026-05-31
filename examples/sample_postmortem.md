# 🔥 Incident Postmortem: Database Connection Pool Exhaustion — Production API

**Incident ID:** INC-20240115-0001
**Generated:** 2024-01-16 09:30 UTC
**Status:** Post-Incident Review Complete

---

## Executive Summary

On January 15, 2024, a database connection leak introduced in payment-service v2.3.1 caused the PostgreSQL connection pool to exhaust over 45 minutes, resulting in a 47% API error rate that affected approximately 12,500 users for 55 minutes of active degradation. The root cause was PR #847 removing the `finally` block responsible for closing database connections on `psycopg2.OperationalError` exceptions, which was not caught in staging due to an insufficiently sized connection pool and a 15-minute canary window.

---

## Incident Details

- **Date:** 2024-01-15
- **Duration:** 2 hours 15 minutes (13:45 UTC deployment → 16:45 UTC monitoring window end)
- **Severity:** P1
- **Incident ID:** INC-20240115-0001
- **Services Affected:** user-api, payment-service, notification-service
- **Responders:** Jane Smith (SRE on-call), Bob Chen (Payment Service lead), Maria Torres (DBA)

---

## Impact Assessment

- **Users Affected:** ~12,500 (users attempting payments or profile updates during the window)
- **Business Impact:** $45,000 estimated revenue impact based on transaction volume delta vs. 7-day baseline
- **SLO Breach:** Yes — Payment API availability SLO (99.95% monthly) breached; monthly availability dropped to 99.82%
- **Error Rate Peak:** 47% at 15:15 UTC (all errors: `ECONNREFUSED` from payment-service to `postgres:5432`)
- **Duration of User Impact:** 14:30 UTC – 15:25 UTC (55 minutes of active degradation)

---

## Incident Timeline

- `13:45 UTC` — payment-service v2.3.1 deployed to production via automated CI/CD pipeline [Deployment Bot]
- `~14:15 UTC` — PostgreSQL active connections reach 180/200 (90% pool utilization) — no alert configured [Undetected]
- `~14:28 UTC` — PostgreSQL connection pool reaches 200/200 (100%) — new connection requests begin queuing and timing out [Undetected]
- `14:30 UTC` — PagerDuty alert fires: user-api error rate > 10% (threshold: 5% sustained over 3 minutes) [Automated monitoring]
- `14:35 UTC` — On-call engineer acknowledges PagerDuty alert; incident channel #inc-20240115 opened [Jane Smith (SRE)]
- `14:40 UTC` — Error logs reviewed — all errors are `ECONNREFUSED` from payment-service to `postgres:5432`; recent deployments checked [Jane Smith (SRE)]
- `14:45 UTC` — payment-service v2.3.1 deployment at 13:45 identified as likely culprit; service owner Bob Chen paged [Jane Smith (SRE)]
- `14:52 UTC` — DBA joins incident; confirms connection pool at 100%; identifies 47 leaked idle connections from payment-service workers [Maria Torres (DBA)]
- `14:58 UTC` — Code diff for PR #847 reviewed — `finally` block closing DB connections removed in retry decorator refactor [Bob Chen (Payment Service lead)]
- `15:00 UTC` — Decision made to roll back payment-service to v2.3.0; rollback command executed [Bob Chen, Jane Smith]
- `15:08 UTC` — payment-service v2.3.0 rollback complete; new connection leaks stop [Deployment Bot]
- `15:12 UTC` — Leaked connections begin timing out and closing; pool utilization declining [Automated]
- `15:25 UTC` — Connection pool stabilizes at 45/200 (22%); user-api error rate drops below 1% [Automated monitoring]
- `15:30 UTC` — Incident declared resolved; 30-minute monitoring watch initiated [Jane Smith (SRE)]
- `16:45 UTC` — Post-incident monitoring window ends; no recurrence; incident closed [Jane Smith (SRE)]

---

## Root Cause Analysis

**Proximate cause:** The PostgreSQL connection pool in payment-service was exhausted, causing all new connection attempts to time out or be rejected, which propagated as `ECONNREFUSED` errors through user-api and notification-service.

**Root cause:** PR #847 refactored the payment processing pipeline to add retry logic via a new `@retry_on_transient_error` decorator. The decorator wrapped the database session lifecycle, but the refactor inadvertently removed the `finally: conn.close()` block that previously ensured connections were returned to the pool on `psycopg2.OperationalError` exceptions. Under normal production load (~3 payment requests/second), connections leaked at approximately 10 connections/minute. With a pool size of 200, exhaustion took ~45 minutes from deployment.

The regression was not caught in staging because the staging environment's connection pool is configured at 20 connections (vs. 200 in production), and the canary deployment ran for only 15 minutes with ~10% of production traffic. At staging load, the pool would have required approximately 3 hours to exhaust — far beyond the canary observation window. No automated test validated connection lifecycle behavior under the retry decorator.

---

## Contributing Factors

- No Prometheus alert configured for PostgreSQL connection pool utilization; the pool reached 100% without triggering any page, giving a 45-minute silent failure window
- Deployment was executed during an active promotional campaign (13:00–17:00 UTC), compressing time between leak start and pool exhaustion from ~3 hours under normal load to 45 minutes
- Staging connection pool (20) is not proportional to production (200); resource limit configurations should be expressed as a percentage of production values, not absolute minimums
- 15-minute canary soak time is insufficient for slow-developing resource leaks; no minimum soak time policy exists for PRs touching connection lifecycle code
- CI pipeline had no static analysis rule to detect unclosed database connection objects or validate that `finally` blocks exist for resource-managing try/except constructs
- payment-service `/health` endpoint returned HTTP 200 even when DB pool utilization exceeded 95%, giving a false healthy signal to load balancers and monitoring
- No circuit breaker between user-api and payment-service; once payment-service degraded, cascading `ECONNREFUSED` errors propagated to user-api and surfaced to end users

---

## Detection & Response

- **Detection Method:** PagerDuty alert — `user-api error rate > 10%` for 3 consecutive minutes (configured on the API gateway error rate metric)
- **Time to Detect (TTD):** 45 minutes (deployment at 13:45, first alert at 14:30)
- **Time to Acknowledge (TTA):** 5 minutes (alert at 14:30, acknowledged at 14:35)
- **Time to Mitigate (TTM):** 55 minutes from first alert (alert at 14:30, pool stabilizing by 15:25)
- **Response Summary:** The on-call SRE correlated error logs with the recent deployment within 10 minutes of alerting, escalated to the service owner and DBA, confirmed the connection leak via `pg_stat_activity` within 22 minutes, and initiated rollback within 30 minutes. Post-rollback, leaked connections timed out naturally over 17 minutes without requiring a database restart.

---

## What Went Well

- PagerDuty on-call rotation functioned correctly; the on-call engineer acknowledged within 5 minutes during business hours and established an incident channel immediately
- Runbooks for database connectivity issues were current and helped the DBA identify the pool exhaustion pattern within 7 minutes of joining the incident
- The deployment pipeline preserved rollback artifacts; rollback to v2.3.0 was completed in under 8 minutes with a single CLI command — no manual steps required
- Incident channel communication was clear and real-time: all decisions, hypotheses, and findings were posted to #inc-20240115, enabling efficient post-incident review
- Error messages in payment-service logs (`ECONNREFUSED to postgres:5432`) were descriptive enough to point investigators directly to the database connection layer within minutes

---

## What Could Be Improved

- **No connection pool utilization alerting:** Add a Prometheus alert `pgpool_connection_utilization > 0.80 for 2m` on all services using PostgreSQL; this would have fired 10–15 minutes before exhaustion with sufficient lead time to investigate
- **Staging connection pool not proportional to production:** Increase the staging pool to at least 50% of production (100 connections) and document that resource limits must be expressed as percentages, not absolute values; add a PR check that flags absolute connection pool values below 50% of production config
- **Canary soak time has no minimum policy for resource-managing code:** Establish a minimum 30-minute canary soak time for PRs that touch database session lifecycle, connection pools, file handles, or thread management; enforce this via a label-based CI gate
- **No static analysis for resource leaks:** Add `flake8-bugbear` (B017, B023) and a custom AST check to the CI pipeline to flag `try/except` blocks that acquire a connection-like resource without a corresponding `finally: *.close()` or `with` statement
- **Health endpoint does not reflect true readiness:** Add a DB pool utilization check to payment-service's `/health` endpoint that returns HTTP `503 Service Unavailable` when pool utilization exceeds 85%, enabling load balancers to stop routing traffic before errors surface to users

---

## Action Items

| Description | Owner | Due Date | Priority |
|---|---|---|---|
| Add Prometheus alert: DB connection pool utilization > 80% for 2 minutes across all PostgreSQL-backed services | Maria Torres (DBA) | 2024-01-18 | P0 |
| Ship payment-service v2.3.2 fixing connection leak: wrap all DB sessions in context managers; add regression test for retry decorator connection lifecycle | Bob Chen | 2024-01-18 | P0 |
| Add `flake8-bugbear` and custom DB resource leak AST check to CI pipeline; block PRs that open connections outside a `with` block or `try/finally` | Platform team | 2024-01-22 | P1 |
| Enforce minimum 30-minute canary soak for PRs labelled `db-connection-lifecycle` via CI gate | Platform team | 2024-01-22 | P1 |
| Increase staging PostgreSQL connection pool to 100 (50% of production) and document resource-limit proportionality policy in engineering handbook | Maria Torres (DBA) | 2024-01-22 | P1 |
| Add DB pool utilization check to payment-service `/health` endpoint; return 503 when utilization > 85% | Bob Chen | 2024-01-22 | P1 |
| Implement circuit breaker (`pybreaker`) on user-api → payment-service calls; open circuit at 25% error rate over 30 seconds | Jane Smith (SRE) | 2024-02-14 | P2 |
| Document PostgreSQL connection pool sizing guidelines and canary policies in SRE runbooks | Jane Smith (SRE) | 2024-02-14 | P2 |
| Schedule quarterly architecture review of connection pool management across all data-layer services | Engineering leadership | 2024-02-14 | P2 |

---

## Lessons Learned

1. **Canary deployments require soak times calibrated to failure mode velocity, not convenience.** A 15-minute canary is a false safety net for failures that develop over hours. Each service should document the expected time-to-failure for its most common risk patterns (e.g., resource leaks, memory growth), and CI should enforce a minimum soak time for code touching those patterns. Speed of deployment is not a virtue if it bypasses the signal that makes rollbacks safe.

2. **Staging parity is a reliability investment with a measurable ROI.** The cost of running a staging environment at 50% of production resource limits is orders of magnitude less than a single P1 incident. When staging resource limits are configured as absolute minimums rather than production percentages, they silently lose their ability to reproduce production failure modes. Treat staging configuration drift as a reliability risk, not a cost optimization.

3. **Health checks must reflect actual service readiness, not process liveness.** A service process that returns HTTP 200 on `/health` while its connection pool is 95% full is not healthy — it is a time bomb. Health checks should be opinionated: they exist to allow load balancers and orchestrators to pull traffic before errors surface to users. Every service should include checks for its critical downstream resource pools (DB connections, thread pools, cache connectivity) as part of its health contract.

4. **Observability gaps are silent risk accumulation.** The 45-minute TTD in this incident was entirely attributable to the absence of a single alert on a single metric. Every shared resource should have a utilization metric, a capacity alert, and a documented runbook entry before the service ships to production. Teams should treat the absence of these as an open incident risk, not a future backlog item.

5. **Static analysis for resource lifecycle correctness belongs in CI, not code review.** Code review is unreliable at catching resource leaks because reviewers focus on logic, not lifecycle. A `finally` block disappearing in a refactor is invisible in a large diff. AST-level checks are cheap, deterministic, and never distracted. Invest in custom lint rules for patterns that have caused incidents — the payback period is typically one avoided P1.

---

*Generated by [incident-postmortem-generator](https://github.com/yourusername/incident-postmortem-generator)*
