---

description: Back a Liferay Object with an external data source using the Object Entry Manager CET pattern. Use when the user wants to connect an object to an external REST API, database, or SaaS system rather than storing data in Liferay's own database.
name: integrate-external-data

---

# Integrate External Data

The Object Entry Manager pattern lets Liferay Objects delegate storage and retrieval to a microservice. Object CRUD calls proxy to the external service; Liferay UI, workflows, and permissions all work transparently.

## When to Invoke

- "Connect this object to our Salesforce data"
- "Back this object with an external REST API"
- "I want Liferay to display records from an external system"
- Called by `manage-objects` when an object must be stored outside Liferay

## Architecture

```
Browser / Portal UI
        │
        ▼
Liferay Object (storageType: <cet-key>)
        │  delegates CRUD
        ▼
objectEntryManager CET  ←→  External REST API / DB
```

The CET implements an HTTP server that handles five operations Liferay calls:

| Liferay Call | CET Endpoint |
| --- | --- |
| Create entry | `POST /` |
| Read entry | `GET /<id>` |
| Update entry | `PUT /<id>` |
| Delete entry | `DELETE /<id>` |
| List entries (paged) | `GET /` with `?page=&pageSize=&filter=` |

## Workflow

> **There is no `ext-Service` storage type.** On 2026.q3.2 the built in values are `default`, `salesforce`, and `sugarcrm` (`ObjectDefinitionConstants`); the string `ext-Service` appears nowhere in the object bundles. A deployed `objectEntryManager` CET registers **its own yaml key** as a storage type: `FunctionObjectEntryManagerFactory` sets `storage.type` to the configuration's ERC, the factory PID suffix. So deploy the CET **first**, then create the object with `"storageType": "<cet-key>"`. This mapping is read from bytecode and has not been run end to end; the deployed CET does register `FunctionObjectEntryManagerConfiguration~<cet-key>` with `resourcePath`, `oAuth2ApplicationExternalReferenceCode`, and a computed `baseURL` (`${portalURL}/o/<cet>`).

> **Every non-blank `storageType` needs feature flag `LPS-135430`.** Without it, `POST /object-definitions` fails with `400 ObjectDefinitionStorageTypeException` and no log line, for any value — the CET key, `salesforce`, even `"default"` (verified live on 2026.q3.2; `ObjectDefinitionResourceImpl.postObjectDefinition` checks the flag). Enable it through `feature-flags` before creating the object, and omit `storageType` for ordinary objects.

### Scaffold the `objectEntryManager` CET

Call `scaffold-client-extension` with type `objectEntryManager`. The CET is a microservice that Liferay calls inbound.

Minimum `client-extension.yaml` entries — the handler plus its `oAuthApplicationUserAgent` companion, which carries the service address like every microservice CET (`.agents/rules/client-extension-types.md`):

```yaml
<workspace-id>-entry-manager:
  name: <Name> Entry Manager
  oAuth2ApplicationExternalReferenceCode: <workspace-id>-oauth
  resourcePath: /object/entry/manager
  type: objectEntryManager

<workspace-id>-oauth:
  .serviceAddress: localhost:<microservice-port>
  .serviceScheme: http
  name: <Name> OAuth
  scopes:
    - Liferay.Headless.Object.everything
  type: oAuthApplicationUserAgent
```

`oAuth2ApplicationExternalReferenceCode` and `resourcePath` are the only two keys `FunctionObjectEntryManagerConfiguration` reads (2026.q3.2 bytecode). `baseURL`, `oAuthApplicationHeadlessServerExternalReferenceCode`, and `objectDefinitionRestContextPath`, shown here in earlier versions, are read by nothing in the object bundles or in the workspace plugin 17.1.5. In Docker, put `host.docker.internal:<port>` in `.serviceAddress`.

### Define the Object on the CET's Storage Type

```bash
curl \
	--data '{
		"label": {"en_US": "<Label>"},
		"name": "<Name>",
		"pluralLabel": {"en_US": "<PluralLabel>"},
		"scope": "company",
		"storageType": "<workspace-id>-entry-manager"
	}' \
	--header "Content-Type: application/json" \
	--request POST \
	--silent \
	--url "http://localhost:${PORT}/o/object-admin/v1.0/object-definitions" \
	--user "test@liferay.com:test"
```

Use `"storageType": "salesforce"` instead for the native Salesforce integration, which needs no CET (and flag `LPS-135430`, see `.agents/rules/feature-flags-catalog.md`).

### Implement the Microservice

The microservice must respond to the five endpoints above. Use any stack (Spring Boot, Node.js, Python). The request and response bodies follow the Liferay Headless delivery envelope:

```json
// GET / — list response

{
  "actions": {},
  "facets": [],
  "items": [{...}],
  "lastPage": 1,
  "page": 1,
  "pageSize": 20,
  "totalCount": 1
}

// POST / — single item response

{
  "id": 123,
  "<fieldName>": "<value>",
  ...
}
```

Liferay sends the `X-Liferay-Token` header with each call for the CET to verify authenticity.

### Wire OAuth

Call `setup-oauth` to add the companion `oAuthApplicationHeadlessServer` entry to `client-extension.yaml`. The entry manager needs scopes to call back into Liferay when it must resolve related objects or write audit entries.

Minimum scope: `Liferay.Headless.Object.everything`. Add `Liferay.Object.Admin.REST.everything` if the entry manager needs to inspect or modify the object definition itself.

### Deploy

Run `deploy-and-verify` from the client extension root. Then start the microservice separately on the port declared in `baseURL`.

### Verify

```bash
# Create an entry — should proxy to the external system

curl \
	--data '{"<fieldName>": "test"}' \
	--header "Content-Type: application/json" \
	--request POST \
	--silent \
	--url "http://localhost:${PORT}/o/c/<pluralLabel>" \
	--user "test@liferay.com:test"

# List entries — should return data from the external system

curl \
	--silent \
	--url "http://localhost:${PORT}/o/c/<pluralLabel>" \
	--user "test@liferay.com:test"
```

Check the microservice logs to confirm Liferay forwarded the calls. If entries appear empty, the microservice's list response format may not match the expected envelope (see **Implement the Microservice**).

### Troubleshoot

| Symptom | Check |
| --- | --- |
| 500 on entry creation | Microservice unreachable at `baseURL`; check network and port |
| 401 from microservice | `X-Liferay-Token` validation failing; verify the token algorithm |
| CET not linked to object | `objectDefinitionRestContextPath` must match exactly; redeploy after fix |
| Empty list from Liferay | Microservice returns nonenvelope JSON; wrap in the Headless page envelope |

## Success Signal

TODO / inferred — verify against a running bundle. The `### Verify` step above (POST then GET on `/o/c/<pluralLabel>` return external system records; microservice logs show forwarded CRUD calls) is the observable completion check; confirm on a live bundle.