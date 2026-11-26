# Glowroot MCP Tools

The MCP server is part of the Liferay fork of Glowroot, not of upstream
Glowroot. Latest release: https://github.com/fabian-bouche-liferay/glowroot/releases
— this card describes one build; newer releases may fix the defects below or
add tools, so re-run `tools/list` and compare.

Confirmed live on glowroot `0.14.8-beta.6-SNAPSHOT`, build 2026-10-01 13:16
UTC (Liferay-modified, embedded collector) on `dxp-2026.q3.2`. Endpoint
`http://localhost:4000/o/glowroot/mcp`, JSON-RPC 2.0, stateless, `Origin`
checked (foreign origin → 403). Results in `result.structuredContent` (also
serialized in `content[].text`); errors set `isError: true` with a message.
No `outputSchema` (deliberately: a hand-written schema would drift and make
clients reject responses). Write tools are annotated `readOnlyHint: false`,
destructive ones `destructiveHint: true`.

## Catalog

| Purpose | Tools |
| --- | --- |
| Discovery | `list_agents`, `list_transaction_types`, `get_transaction_config`, `list_plugins` |
| Ranking | `get_transaction_summaries`, `get_transaction_overview`, `get_transaction_percentiles` (`valueMillis`/`valueNanos`), `get_transaction_throughput`, `get_error_summary` |
| SQL / remote | `get_transaction_queries` (omit `transactionName` = whole type), `get_full_query_text`, `get_transaction_service_calls` |
| Traces | `list_traces` (`errorsOnly`, `durationMillisLow/High`), `get_trace` (incl. `entryLimitExceeded`, `entryCount`, profile sample counts), `get_trace_entries` (`kind`, `minDurationMillis`, `messageContains`, `aggregate`, `offset`, `limit` default 100), `get_trace_queries` (resolved text) |
| Profiles | `get_transaction_profile` (`include`/`exclude` arrays, `auxiliary`), `get_trace_profile` (`auxiliary`); both: `topFrames`, `hotPathMinPercent`, `collapseFramePrefixes`, `raw` |
| JVM live | `get_thread_dump` (`maxStackDepth`, `includeOtherThreads`; transactions with trace ids, deadlock cycles), `read_mbean_values`, `get_heap_histogram` (pauses the JVM) |
| Gauges | `list_gauges`, `get_gauge_values` (`gaugeNames`, `aroundTraceId` + `windowMinutes`), `list_gauge_configs`, `search_mbeans`, `get_mbean_attributes`, `create_gauge` (`attributes`, `counterAttributes`), `delete_gauge` (`version`) |
| Instrumentation | `list_instrumentations` (`jvmOutOfSync`), `search_classes`, `search_methods`, `get_method_signatures`, `create_instrumentation` (`dryRun`), `delete_instrumentation` (`versions[]`), `apply_instrumentation_changes` (re-weave) |
| Thresholds | `set_slow_trace_threshold` (default, or override per type/name/user; `removeOverride`) |

Gauge names in `get_gauge_values` are `<objectName>:<attribute>` as listed by
`list_gauges` (field `name`), e.g.
`com.zaxxer.hikari:type=Pool (HikariPool-1):ActiveConnections`.

## Known defects (iteration 2) and workarounds

| Defect | Workaround |
| --- | --- |
| `get_trace_entries` does not flag trace truncation (2000-entry cap); `aggregate` undercounts (188 vs 312) | Check `get_trace` → `entryLimitExceeded`; use `get_trace_queries` for counts |
| Profile summaries: `topFramesInclusive` filled with the Tomcat/filter trunk at 100%; hot path can be 150+ frames; 25–30 KB | Read `hotPath` and `topFramesSelf`; or `raw: true` → `scripts/profile_hotspots.py` |
| Stale `version` on delete → `500 ... OptimisticLockException` | `list_gauge_configs` / `list_instrumentations` again, retry with the current version |
| Unknown MBean in `read_mbean_values` → raw 500 and a server-side ERROR log | `search_mbeans` first |
| `dryRun` does not validate template placeholders vs arity, nor report how many classes a pattern hits | Check signatures yourself; avoid wide interfaces / `*` methods |
| Pattern `domain:key=value,*` gauges log `unexpected mbean object name` warnings | Target named MBeans |
| Default 60-min window: boundary bucket in `transactionCounts` but not in `mergedAggregate` | Pass explicit `from`/`to` |
| Unknown gauge name → empty series, no warning | Copy names from `list_gauges` |
| `set_slow_trace_threshold` says "must be positive" but accepts 0 for an override | 0 works for overrides |

## Backend API fallback

The UI's JSON API under `<base>/backend/...` remains available (same origin,
no auth) for anything the tools miss: `transaction/profile`,
`trace/main-thread-profile`, `trace/queries` (`sharedQueryTexts`),
`jvm/thread-dump`, `jvm/mbean-tree`, `config/*`. Kebab-case query params;
`auxiliary` is required on profile endpoints; never pass empty
`include=`/`exclude=` (returns an empty tree). In Git Bash, prefix commands
whose arguments contain `=/` with `MSYS_NO_PATHCONV=1`.
