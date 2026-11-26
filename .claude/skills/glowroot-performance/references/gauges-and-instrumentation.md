# Gauges and Instrumentation Catalog

## Session ledger (cleanup)

Glowroot configs have no tag field, so the only record of what this session
changed is the `version` each write returns. Keep a ledger in the
conversation (and in the final report) — one line per change:

```
gauge            com.zaxxer.hikari:type=Pool (HikariPool-1)              24c1953…  keep?
instrumentation  FragmentCollectionContributorRegistryImpl#_updateFragmentEntryLinks timer  d4e772b…  applied
threshold        Web / /web/site/page override 0 ms                       —         remove
```

- A gauge created by merge (`addedAttributes`) changes the version of a
  pre-existing gauge — note the *old* attribute list so it can be restored
  (delete the merged gauge, re-create the original).
- `unchanged: true` = nothing was created; do not log it.
- At the end: `delete_gauge` / `delete_instrumentation` (+
  `apply_instrumentation_changes` with confirmation) /
  `set_slow_trace_threshold … removeOverride: true`, unless the user keeps
  them. A delete with a stale version fails with `OptimisticLockException` —
  re-list and retry.

## Liferay gauge presets

Not configured by default; confirm once with the user, then create. Check the
object names first with `search_mbeans` (pool name, connector port and
context vary per bundle).

```json
{"mbeanObjectName": "com.zaxxer.hikari:type=Pool (HikariPool-1)",
 "attributes": ["ActiveConnections", "IdleConnections", "ThreadsAwaitingConnection", "TotalConnections"]}

{"mbeanObjectName": "Catalina:type=ThreadPool,name=\"http-nio-8080\"",
 "attributes": ["currentThreadsBusy", "currentThreadCount", "connectionCount"]}

{"mbeanObjectName": "Catalina:type=Manager,host=localhost,context=/",
 "attributes": ["activeSessions", "rejectedSessions", "expiredSessions", "sessionCounter"],
 "counterAttributes": ["sessionCounter"]}

{"mbeanObjectName": "java.lang:type=Threading",
 "attributes": ["ThreadCount", "PeakThreadCount"]}
```

Static limits (`maxThreads`, Hikari `maximumPoolSize` in
`com.zaxxer.hikari:type=PoolConfig (HikariPool-1)`) are read once with
`read_mbean_values`, not captured as gauges. Cache gauges: only for the
entity/finder caches the hot queries point to, one named cache per gauge,
e.g.

```json
{"mbeanObjectName": "org.ehcache:type=CacheStatistics,CacheManager=MULTI_VM_PORTAL_CACHE_MANAGER,name=com.liferay.portal.kernel.dao.orm.EntityCache.com.liferay.fragment.model.impl.FragmentEntryLinkImpl",
 "attributes": ["CacheHitPercentage", "CacheMisses", "CacheEvictions", "HeapEntries"],
 "counterAttributes": ["CacheMisses", "CacheEvictions"]}
```

## Gauges

Default gauges on this bundle (confirmed via `list_gauge_configs`, 2026-10-01):

| MBean object name | Attributes |
| --- | --- |
| `java.lang:type=GarbageCollector,name=*` | `CollectionCount`, `CollectionTime` (counters) |
| `java.lang:type=Memory` | `HeapMemoryUsage.used` |
| `java.lang:type=MemoryPool,name=*` | `Usage.used` (Metaspace, Old Gen, Eden, CodeHeap…) |
| `java.lang:type=OperatingSystem` | `ProcessCpuLoad`, `SystemCpuLoad`, `FreePhysicalMemorySize` |

Gauge names used by `get_gauge_values` are `<objectName>:<attribute>`, e.g.
`java.lang:type=OperatingSystem:ProcessCpuLoad` (CPU loads are 0–1 ratios).
Check the exact names with `list_gauges`.

MBeans worth knowing (object names and attribute lists confirmed with
`get_mbean_attributes` on dxp-2026.q3.2):

| Purpose | MBean object name | Attributes |
| --- | --- | --- |
| DB connection pool | `com.zaxxer.hikari:type=Pool (HikariPool-1)` | `ActiveConnections`, `IdleConnections`, `ThreadsAwaitingConnection`, `TotalConnections` |
| Pool configuration (read once, not a gauge) | `com.zaxxer.hikari:type=PoolConfig (HikariPool-1)` | maximumPoolSize, connectionTimeout, maxLifetime… |
| HTTP worker threads | `Catalina:type=ThreadPool,name="http-nio-8080"` (port from `server.xml`) | `currentThreadsBusy`, `currentThreadCount`, `maxThreads`, `connectionCount`, `maxConnections` |
| Tomcat sessions | `Catalina:type=Manager,*` (ROOT is `context=/,host=localhost`) | `activeSessions`, `maxActive`, `sessionCreateRate`, `sessionExpireRate`, `expiredSessions`, `rejectedSessions`, `sessionAverageAliveTime` |
| Portal caches (Ehcache 3) | `org.ehcache:type=CacheStatistics,CacheManager=MULTI_VM_PORTAL_CACHE_MANAGER,name=<cache>` (also `SINGLE_VM_PORTAL_CACHE_MANAGER`) | `CacheHitPercentage`, `CacheHits`, `CacheMisses`, `CacheEvictions`, `CacheExpirations`, `CachePuts`, `CacheRemovals`, `HeapEntries` |
| Thread count / leaks | `java.lang:type=Threading` | `ThreadCount`, `PeakThreadCount`, `DaemonThreadCount` |

Notes:

- This DXP line exposes **Ehcache 3** (`org.ehcache:`) — older Liferay used
  `net.sf.ehcache:type=CacheStatistics,...`. Check the MBean tree; don't
  copy object names across versions.
- Entity caches are named
  `com.liferay.portal.kernel.dao.orm.EntityCache.<ModelImpl class>` (e.g.
  `...EntityCache.com.liferay.portal.model.impl.UserImpl`); finder caches
  `com.liferay.portal.kernel.dao.orm.FinderCache.<...>`. Pick the caches of
  the entities that appear in the hot queries rather than all 200+.
- A property-list pattern (`org.ehcache:type=CacheStatistics,*`) is accepted
  but creates one series per cache (205 here) and makes the server log
  `unexpected mbean object name` warnings. Prefer a few targeted caches.
  `name=*` patterns on `java.lang` beans are fine.
- `ThreadsAwaitingConnection` is the single most important pool signal: any
  sustained non-zero value means requests are queuing for a DB connection.

## Instrumentation

Capture kinds: `timer`, `trace-entry`, `transaction` (UI: "Timer", "Trace
entry", "Transaction"). `methodParameterTypes: [".."]` = any signature. An
interface or superclass instruments every implementation.

The JSON below uses Glowroot's config field names, which are also the
argument names of `create_instrumentation` — pass them as-is, with
`dryRun: true` first. Templates accept `{{0}}`, `{{0.id}}`, `{{this.class.simpleName}}`,
`{{_}}` (return value), `{{methodName}}`.

### Templates

Timer (cheapest — "how much time does M cost inside existing requests?"):

```json
{
  "className": "com.acme.portal.service.impl.FooLocalServiceImpl",
  "methodName": "computeScore",
  "methodParameterTypes": [".."],
  "captureKind": "timer",
  "timerName": "foo compute score"
}
```

Trace entry (per call, with arguments, visible in slow traces):

```json
{
  "className": "com.acme.portal.service.impl.FooLocalServiceImpl",
  "methodName": "computeScore",
  "methodParameterTypes": ["long"],
  "captureKind": "trace-entry",
  "timerName": "foo compute score",
  "traceEntryMessageTemplate": "foo compute score {{0}}",
  "traceEntryStackThresholdMillis": 500
}
```

`{{0}}`, `{{1}}` = arguments; `{{this.class.name}}`, `{{_}}` = return value.
`traceEntryStackThresholdMillis` captures a stack trace for entries slower
than the threshold — useful to find *who* calls a slow method.

### Liferay recipes (from liferay.dev, "Glowroot background task performance monitoring")

```json
[
  {
    "className": "com.liferay.portal.kernel.backgroundtask.BackgroundTaskExecutor",
    "methodName": "execute",
    "methodParameterTypes": [".."],
    "captureKind": "transaction",
    "transactionType": "Background Task",
    "transactionNameTemplate": "Execute background task {{this.class.name}}",
    "transactionSlowThresholdMillis": 1000,
    "alreadyInTransactionBehavior": "capture-new-transaction"
  },
  {
    "className": "com.liferay.batch.engine.BatchEngineImportTaskExecutor",
    "methodName": "execute",
    "methodParameterTypes": [".."],
    "captureKind": "transaction",
    "transactionType": "Background Task",
    "transactionNameTemplate": "execute batch engine import {{this.class.name}}",
    "alreadyInTransactionBehavior": "capture-new-transaction"
  },
  {
    "className": "com.liferay.portal.kernel.search.BaseIndexer",
    "methodName": "doReindex",
    "methodParameterTypes": [".."],
    "captureKind": "transaction",
    "transactionType": "Indexing",
    "transactionNameTemplate": "Index {{this.class.name}}",
    "transactionSlowThresholdMillis": 0,
    "alreadyInTransactionBehavior": "capture-trace-entry"
  },
  {
    "className": "com.liferay.portal.kernel.upgrade.UpgradeProcess",
    "methodName": "upgrade",
    "methodParameterTypes": [],
    "captureKind": "transaction",
    "transactionType": "Upgrade",
    "transactionNameTemplate": "Upgrade {{this.class.name}}",
    "transactionSlowThresholdMillis": 0,
    "alreadyInTransactionBehavior": "capture-new-transaction"
  }
]
```

- `alreadyInTransactionBehavior`: `capture-new-transaction` isolates nested
  work as its own transaction; `capture-trace-entry` nests it inside the
  enclosing one (keeps reindex steps under the background task).
- `transactionSlowThresholdMillis: 0` keeps a trace for every execution —
  good for rare, long operations; too noisy for frequent ones.
- Other useful targets (verify the class exists on the target release with
  `backend/config/matching-class-names` first): `ModelListener`
  implementations and `ServiceWrapper`s of the custom modules (transaction
  boundaries, synchronous external calls), `MessageListener.receive`
  (message bus consumers), Object Action executors, scheduler jobs.

### Plugins

- **Liferay FreeMarker Templates Plugin** (Configuration → Plugins): INFO =
  aggregate timing; DEBUG = each template transformation becomes its own
  transaction of type `FreeMarker Templates` (more overhead); TRACE = adds
  script detail. Fragment rendering is instrumented on
  `FreeMarkerFragmentEntryProcessor.processFragmentEntryLinkHTML`. Ship the
  plugin jar (`com.liferay.glowroot.plugin.freemarker.jar`) in the agent's
  `plugins/` directory; check it is listed by `backend/config/plugins`.
- Built-in: JDBC, servlet, JAX-RS, HTTP clients, Elasticsearch, logger,
  executor, Quartz, Hibernate…
