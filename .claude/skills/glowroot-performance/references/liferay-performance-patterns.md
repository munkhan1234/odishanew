# Liferay Performance Patterns — Symptom to Root Cause

Sources: Fabian Bouché's "Liferay DB Troubleshooting" workshop, "Introduction
to Glowroot" and DEVCON "Performance Monitoring — Glowroot" decks;
learn.liferay.com "Using Glowroot with Liferay" articles. Thresholds below are
heuristics, not product limits — compare against a known-normal baseline
(another environment, an earlier window, or a reference site) before calling
something abnormal.

## Where time can be lost (the persistence stack, top to bottom)

| Layer | Typical failure | Glowroot signal |
| --- | --- | --- |
| Application (controllers, REST/GraphQL, schedulers, background tasks, message bus) | Logic issuing too many SQL queries; arbitrary cache invalidation | High query `executionCount` per transaction; cache `HeapEntries` drops / `CacheRemovals` spikes |
| Service layer (Local services, permission checkers, AOP/transactions) | Custom expensive permission logic; bad transaction boundaries | Profile hotspots in permission checkers; `ResourcePermission` query counts; long `hibernate commit` timers |
| Persistence (Hibernate, DynamicQuery, finders, custom SQL) | Hyper-complex SQL; non-cacheable custom SQL | High avg time per query, high avg rows |
| Portal cache (entity/finder cache, JGroups in cluster) | Undersized cache → repeated SQL | Cache miss %, evictions; same SELECT by primary key repeated |
| Connection pool (Hikari) | Undersized, timeouts, leaks, dropped connections | `ThreadsAwaitingConnection > 0`, `jdbc get connection` timer, Active never returns to baseline |
| JDBC driver | Bugs | Errors in error traces |
| RDBMS | Missing indices, I/O bottleneck, lost connections | High avg query time with low rows; uniformly slow queries; connection errors |

## "Normal" in Liferay

Some queries are *expected* to be frequent and cheap (≈ 1 ms, 1 row) on any
busy portal: `COUNT(*)` on `ResourcePermission` and `PortletPreferences`,
lookups on `DLFileEntry`/`DLFileVersion`, `AMImageEntry`,
`PortletPreferenceValue`, `AssetEntry`, `JournalArticle`, `Layout` (avg rows
can be ~100 for layout trees), `FriendlyURLEntryLocalization`,
`FragmentEntryLink` (tens of rows per page), `LayoutPageTemplateEntry`,
`AssetDisplayPageEntry`, `DDMFieldAttribute`. High counts of these alone are
not a finding. Questions to ask instead:

- Is the query **legitimate** for what the page does? Unexpected writes on a
  GET, or a query whose `executionCount` equals the number of items rendered
  (N+1), are findings.
- Is its **response time** abnormal versus its usual ~0.5–2 ms?
- Is it **custom/unusual** SQL (custom finders, custom SQL, Object entry
  filtering)?
- Is the **average row count** unexpected (large result sets → memory and
  allocation)?

## Patterns

### N+1 queries
Several distinct queries share the **same `executionCount`** (e.g. 312 each)
inside one trace, often with the same 1-row result: one query per rendered
item. Look at the profile for the loop (fragment rendering, Collection
Display, a custom element's backend, a permission check per row). Fix: batch
fetch, cache, or move the per-item work out of the render path.

### Writes on a read path
`UPDATE`/`INSERT` in a GET transaction (e.g. `UPDATE FragmentEntryLink ... lastPropagationDate`
repeated per fragment on page view) costs time *and* takes row locks — under
concurrency it turns into lock waits and `StaleObjectStateException`. Report
it even when the page is fast.

Worked example (dxp-2026.q3.2, 2026-10-01, hypothesis not yet confirmed): the
first GET of a content page after startup ran 312 × `UPDATE FragmentEntryLink
... lastPropagationDate` plus 4 other queries 312 times each. The trace's main
thread profile put 80% of samples under
`FragmentCollectionContributorRegistryImpl$FragmentCollectionContributorServiceTrackerCustomizer.addingService`
→ `_updateFragmentEntryLinks` (lazy opening of the fragment-contributor
service tracker, iterating companies). This reads as a one-time warm-up, not a
per-view cost. To confirm: request the same page again and check that
`get_transaction_queries` no longer shows the UPDATE. Always tell "cold first
request" from "every request" before reporting an N+1.

### Permission checks
Large share of time under permission checkers / `ResourcePermission` and
`ResourceBlock`/role queries — common with custom permission logic, many
roles, or many entries rendered per page. Count queries per rendered item.

### Cache sizing / invalidation
The same `SELECT ... WHERE <pk> = ?` repeated across requests, entity cache
hit % low, evictions high → cache too small. Sudden misses after a deploy or
an admin action → cache clear (cluster: check JGroups invalidation volume).

### Liferay Objects
Object entry list/filter/sort (Headless API, Data Sets, Collection Displays,
layouts) runs as **SQL against the object tables**, unlike most core entities
which go through Elasticsearch. Object tables have minimal indices, and an
object spans two tables (main + `_x` extension) unpredictably — large entry
counts make filters/sorts slow. Look for slow queries on `O_<companyId>_<Name>`
tables with high rows examined. Mitigation: tactical DB indices on filtered
columns (see LPD-56481), narrower filters, pagination.

### Fast-growing tables
`Audit_AuditEvent`, `UserNotificationEvent` (workflow-heavy portals),
`OAuth2Authorization`, `SamlSp*`, and `User_` at 6+ digits (cascades into
`Group_`, `LayoutSet`, `ResourcePermission`). Symptom: queries on these grow
slower over time with stable traffic. Remedy: cleanup policies, alternative
audit sinks.

### Connection pool
- Starvation: `ThreadsAwaitingConnection > 0`; `jdbc get connection` timer
  non-trivial; Active pinned at max. Causes: long transactions, slow DB,
  pool smaller than concurrent DB-using requests.
- Leak: Active connections rising and never returning to baseline — custom
  code borrowing connections without try-with-resources.
- Dropped connections (DB/firewall idle timeout): intermittent connection
  errors after idle periods → lower `maxLifetime` (~15 min).
- Sizing in containers: DB `max_connections` must cover pool size × pods,
  including rolling updates (connections can double during the rollout) and
  horizontal scaling.
- DBCP2 silently replacing Hikari: check the MBean tree — no `com.zaxxer.hikari`
  beans means Hikari is not in use.

### Transactional concurrency
- `LockAcquisitionException` / deadlock: long transactions (staging,
  publication, background tasks) or hot rows updated often (e.g. `DLFileRank`).
  Liferay uses MVCC and avoids `SELECT FOR UPDATE`; custom SQL may not. Take
  thread dumps (all nodes in a cluster) while it happens — two transactions
  each waiting for the other.
- `StaleObjectStateException` / `OptimisticLockException`: an update with a
  stale `mvccVersion`. Thread dumps do not help (the competing write already
  happened). Check update rate and transaction duration, cache invalidation
  and DB replication latency, and external writers (backups, ETL, replication,
  an admin shell session). Classic custom-code bug: calling
  `updateXYZ(...)` and continuing with the old entity instead of the returned
  one.

### Synchronous external work inside the transaction
`ModelListener`/`ServiceWrapper` or Object Actions calling an external system
synchronously keep the DB transaction (and its connection, and its locks)
open for the duration of the remote call. Signal: a service call (outbound
HTTP) nested inside `hibernate commit`/the service timer, waited time ≫ CPU
time. Fix: `TransactionCommitCallbackUtil`, async processing, respond fast and
compensate on failure (eventual consistency).

### Thread contention
High *blocked* time in thread stats, `BLOCKED` leaves in the profile on the
same monitor → `synchronized` hotspot (class loading, a shared static
cache, logging). Correlate with HTTP thread busy count.

### CPU and memory
- CPU-bound transaction: CPU time ≈ total time; profile leaves RUNNABLE in
  application code (template rendering, JSON serialization, regex, sorting).
- GC: `CollectionTime` rising fast, heap near max → allocation pressure; check
  `totalAllocatedBytes` per transaction and queries with large avg rows. The
  JVM usually does not return memory to the OS — high RSS alone is not a leak.
- Under CPU saturation, everything looks slow; do not attribute it to the
  query that happened to be open (see SKILL.md step 2).

### Client side and outside the JVM
Glowroot only sees the JVM. If server time is low but users see slowness,
look at the browser (DevTools Performance: script execution, heavy rendering),
CDN/WAF/proxy, network, and JMeter itself (a local JMeter under high load is
its own bottleneck).

## Measurement discipline

- Rank by total time (count × avg), then confirm with profiles.
- Test at low CPU (~10%) to isolate time loss that is not caused by resource
  shortage; only then scale load up to study saturation behavior.
- Report sample counts with profile percentages.
- Re-measure after every change, same window length, same scenario.
