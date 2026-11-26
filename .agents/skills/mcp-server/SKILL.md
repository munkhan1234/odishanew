---

description: Set up the Liferay MCP server, manage CLI session restart ordering, and diagnose MCP specific failure modes (transport version switch, connection lifecycle, auth split, 204 false alarms, token limit exceeded). Use when the user asks to enable or set up MCP, when an MCP tool call returns errors, or before performing content/page/object operations where MCP is preferred over raw REST.
name: mcp-server

---

# MCP Server

**MCP (Model Context Protocol)** is the AI agent integration standard that lets AI tools call Liferay APIs directly without manual REST auth setup.

> Available on recent DXP quarterly releases (gated by feature flag `LPD-63311`, marked `beta`). Verify against your DXP version before relying on it.

## When to Invoke

- "Enable MCP", "set up the MCP server"
- An MCP tool call returns errors
- Before content, page, or object operations where MCP is preferred over raw REST

## Setup

### Enable the Feature Flag

Enable `LPD-63311` in the active configuration. Use `.agents/skills/feature-flags/SKILL.md` for the per environment mechanism (Tomcat / Docker prebuilt / Docker custom) and the env var encoding scheme.

### Enable the Instance Setting (2026.Q3+)

On 2026.Q3, where MCP became a release feature, the flag is only the first gate. **Control Panel → Instance Settings → Platform → MCP Server → Enabled** must also be checked and saved. Until it is, `/o/mcp` returns a plain Liferay 404 page, not a JSON-RPC error, with the flag on and the module active. Verified live on 2026.q3.2 (2026-09-04), matching `https://learn.liferay.com/w/dxp/ai/using-liferay-as-an-mcp-server`.

The toggle is a classic session-authenticated admin screen, outside what Basic auth can reach, so ask the user to set it in their browser. None of the flag state sources in `.agents/rules/feature-flags-catalog.md` reflect it.

**A `200` elsewhere proves nothing about the transport.** `/o/mcp-server/v1.0/openapi.json` and `/o/mcp/server-profiles` come from the same module and answer whether or not the toggle is on. Only an `initialize` call on `/o/mcp` tests the transport.

### Restart the CLI Session

Most CLI based agents load MCP configuration at startup only and cannot pick up new settings midsession. Prompt the user to exit and restart their agent session **before starting the Liferay server** — so the restart costs nothing while the server is still down.

The CLI session restart kills any running Liferay server. If `blade server start` runs before the restart, the restart will tear the server down — forcing a second cold boot cycle. Liferay cold boot is several minutes. Complete the CLI restart before running `blade server start`.

### Endpoint URL by DXP Version

- DXP 2025.Q4: `http://localhost:${PORT}/o/mcp/sse`
- DXP 2026.Q1 and later: `http://localhost:${PORT}/o/mcp`

### Authentication

Basic auth with base64-encoded credentials. Default: `test@liferay.com` / `test`. Update in your MCP client config if credentials differ.

### Codex MCP Client Setup

Codex supports remote Streamable HTTP MCP servers through its CLI, IDE extension, and ChatGPT desktop app, and shares MCP configuration across those clients. In the IDE extension, open the gear menu, select MCP servers, add a server, choose Streamable HTTP, enter the URL, and save. In the CLI, use `codex mcp add <server-name> --url <server-url>`; use `codex mcp list` to check configured servers, or `/mcp` in the CLI TUI to view active servers. The documented configuration file is `~/.codex/config.toml` (or a trusted project's `.codex/config.toml`). Codex documents `http_headers` and `bearer_token_env_var` for HTTP authentication. Choose the mechanism that matches the Liferay server's configured authentication, and keep credentials out of version-controlled project configuration. See the [Codex MCP documentation](https://learn.chatgpt.com/docs/extend/mcp) for current setup options and authentication fields.

For Liferay, first use the endpoint URL and transport for the DXP release above. The server's required authentication must match the local Liferay setup; this skill does not prescribe a Codex credential encoding. Do not copy Claude Code configuration into Codex.

### Connection Check

Use your MCP client's built in connection test. If it returns 401/403, stop and ask the user for updated credentials — do not edit these rule files.

To probe from a shell, send a real JSON-RPC `initialize`. A `HEAD` or bare `GET` cannot succeed. With the server up, a request with no credentials returns `401` with `WWW-Authenticate: Bearer realm="mcp", resource_metadata=".../.well-known/oauth-protected-resource/mcp"`, and a `404` page means a gate is still closed (2026.q3.2):

```bash
curl \
	--data '{"id": 1, "jsonrpc": "2.0", "method": "initialize", "params": {"capabilities": {}, "clientInfo": {"name": "probe", "version": "0"}, "protocolVersion": "2025-06-18"}}' \
	--header "Accept: application/json, text/event-stream" \
	--header "Content-Type: application/json" \
	--request POST \
	--silent \
	--url "http://localhost:${PORT}/o/mcp" \
	--user "test@liferay.com:test" \
	--write-out '\n%{http_code}\n'
```

A `serverInfo` block in the response means the transport is up (verified 2026.q3.2: `"Java SDK MCP Server"` 0.15.0, protocol `2025-06-18`).

Behind a proxy or tunnel, the `401`'s `resource_metadata` URL is built from `web.server.host` **plus the local port** (e.g. `https://<tunnel-host>:8080/o/.well-known/…`). An OAuth-capable MCP client that follows it cannot reach it, so configure such clients with Basic auth or an explicit token.

## MCP First Workflow

When MCP is available, always attempt operations via MCP before reaching for headless REST. MCP bypasses the complex auth dance (session cookies, `p_auth`, SAP policies, Basic Auth verifier).

**Fallback policy**: only fall back to REST APIs if MCP has been configured correctly and is still returning errors. "Not yet configured" is not a valid fallback condition — configure it first. When falling back, document why before pivoting to REST — this prevents silently sliding into REST auth debugging.

## Patterns and Gotchas

### The Tool Surface Differs by Release — List It, Don't Assume `call-http-endpoint`

The `call-http-endpoint` / `get-openapi` tools named throughout this pack are **not** what 2026.q3.2 exposes. There, `tools/list` returns a four-tool discovery chain:

1. `getToolSetsPage` lists the tool sets, one per Headless module (e.g. `object-admin-v1.0`).
2. `getToolSetToolSetNameToolSummariesPage` lists a set's operations.
3. `getToolSetToolSetNameTool` returns one operation's schema.
4. `postToolSetToolSetNameToolInvoke` invokes it.

Verified live on 2026.q3.2: walking the chain to `getObjectDefinitionsPage` returned the same definitions as the direct REST call. The server is stateless Streamable HTTP (no `Mcp-Session-Id` carried between calls) and accepts Basic auth or an OAuth 2.0 Bearer token.

Before relying on any tool name in this pack, run `tools/list` once per session and map the names. Where this pack says `call-http-endpoint`, use the equivalent invoke step. The gotchas below were recorded against the flat surface; revalidate them on a chain release.

### DXP 2026.Q1+: Streamable HTTP Transport Required

The Liferay MCP server on DXP 2026.Q1 and later requires the **Streamable HTTP** transport. MCP clients configured to use SSE will show "Disconnected" even when the server is running and the endpoint URL is correct. Check your MCP client configuration and ensure it is using Streamable HTTP, not SSE.

### Session Restart Required After Any Config Change

CLI sessions load MCP server config once at startup. Any change — including initial setup, endpoint URL updates, or auth credential changes — will not be visible until you exit and restart the session. This applies whether the change was made before or during the session.

After restarting, verify the MCP server entry appears in your client's server list before starting Liferay. A disconnected or failed status is expected and acceptable at this point — the server is not running yet. If the entry is absent entirely, recheck the MCP configuration before proceeding.

If the server shows as connected but lists zero tools, check whether your agent provides a reconnect or refresh option for MCP servers — this can recover a dropped midsession connection without a full restart. This does **not** apply to newly added or changed server config — those always require a full restart.

### 204 No Content Responses Are False Alarms

The MCP `call-http-endpoint` tool throws `MCP error -32603: text must not be null` when an endpoint returns 204 No Content. This is a tool limitation, not an API failure — the operation most likely succeeded.

**Affected operations include**: publishing a page specification, checking out a CT collection, and any other endpoint that intentionally returns no response body.

**Workaround**: after a 204 MCP error, follow up with a GET to confirm the operation succeeded before assuming failure or retrying.

### Endpoint Discovery With `get-openapi`

`get-openapi` enumerates Liferay's headless API surface from the live instance's OpenAPI specs. Use it before answering "is there an endpoint for X?" questions, before debugging a call whose expected behavior is uncertain, or before composing any POST/PATCH payload. The live specs are the source of truth — Liferay's hosted documentation is known to lag, and GET response structure does not equal POST/PATCH request structure.

The spec has known gaps: several fields required at runtime are marked optional (see `manage-pages` → "`headless-admin-site` Schema Gotchas" for the documented exceptions in that API). Treat the spec as the discovery surface, not the final word, and cross check against the per skill gotchas when working with `headless-admin-site`, `headless-delivery`, or `object-admin`.

### Large OpenAPI Specs Exceed the Token Limit

`get-openapi` on large APIs (e.g., `headless-delivery`, `headless-admin-site`) exceeds the MCP tool's token limit. The tool saves the output to a temp file rather than returning it inline.

**Workaround**: use a targeted `grep` on the saved temp file to extract only the relevant schema sections rather than attempting to read the full output.

### `object-admin` Write Responses Are Unfiltered and Very Large

`call-http-endpoint` returns the response verbatim — there is no `fields` projection and no way to trim it from the call. On `object-admin`, every definition create, update, and **publish** echoes the complete `ObjectDefinition`: all six system fields (`creator`, `createDate`, `externalReferenceCode`, `id`, `modifiedDate`, `status`), every custom field with its full settings, plus `actions`, `objectRelationships`, and the embedded relationship `objectField`. A single publish on a modest object runs several hundred lines, and a build of two related objects can spend more context on echoed responses than on the actual work.

The `fields` query parameter helps on **GET** (`?fields=id,name,status`) but is ignored on POST bodies.

**Prefer MCP for reads and discovery; drop to `curl | jq` for `object-admin` writes**, projecting just the confirmation you need:

```bash
curl \
	--request POST \
	--silent \
	--url "http://localhost:${PORT}/o/object-admin/v1.0/object-definitions/<id>/publish" \
	--user "test@liferay.com:test" \
	| jq '{id, name, active, status: .status.label, restContextPath}'
```

This is a context budget concern, not a correctness one — the MCP path works. It matters most in long multiobject builds, where the flood arrives early and crowds out later steps.

### MCP Connection Lifecycle (Server Restart Drops the Connection)

The MCP client connection drops when the Liferay server stops, restarts, or crashes and does NOT autoreconnect. Recovery requires the user to manually trigger reconnect in their agent — the agent cannot trigger reconnection via Bash, MCP, or any other tool. After any Liferay restart cycle completes, prompt the user to reconnect the MCP server in their agent (each agent has its own reconnect command; e.g., a slash command, a UI button, or a settings refresh) and wait for their reply before making MCP tool calls.

### Claude Code-Specific Troubleshooting (Not Applicable to Codex)

The following Windows troubleshooting applies only to Claude Code and its `~/.claude.json` project cache. It does not apply to Codex; use Codex's own MCP settings and troubleshooting documentation for Codex client issues.

If every MCP call returns 403 as anonymous Guest while the credentials, the flag, and a raw curl `initialize` all check out, check `~/.claude.json` before suspecting Liferay. Its `projects` map can hold **two entries for the same folder**, differing only in drive letter case (`C:/...` vs `c:/...`). Only one entry's cached `mcpServers` block carries the `Authorization` header; the other is a stale snapshot without `headers`. Editing `.mcp.json`, `/mcp` reconnect, and remove/re-add touch only the entry the current session resolved to.

Find every `projects` key matching the folder case-insensitively, and diff their `mcpServers`. Fix or delete the stale sibling, then fully restart the CLI. Observed with Claude Code 2.1.226 on Windows (2026-08-24). "It works in another workspace" is a strong hint.

### MCP/REST Auth Split — Handshake Succeeds Without BasicAuth Verifier

The MCP connection handshake succeeds without `BasicAuthHeaderAuthVerifier` configured. Tools appear in the agent's tool list and the connection looks healthy. But `call-http-endpoint` invokes the same `/o/*` endpoints as direct REST and is subject to the same verifier rules — without it, every tool call returns 403. If first login bootstrap is confirmed complete and 403s persist, add the BasicAuth verifier (dev only) per `.agents/skills/workspace-init/SKILL.md` → "Tomcat" setup.

### First Login 403 Trap (Fresh Liferay Instances)

If MCP connects and tools appear but every `call-http-endpoint` returns 403, the default admin has not completed first login bootstrap. On a fresh instance, `headless-delivery` endpoints return JSON 404 while admin APIs return XML 403 — both are auth failures, not routing or SAP issues. Complete first login bootstrap per `.agents/skills/workspace-init/SKILL.md` → "First Login Bootstrap" before retrying. If the bundle has already booted, syncing `portal-ext.properties` now will not help — the flags are in the database and only the manual login clears them.

## Success Signal

TODO / inferred — verify against a running bundle. The Connection Check above (the MCP server appears in the client's tool list and a `call-http-endpoint` call returns a non-403 response) is the observable completion check; confirm on a live bundle.
