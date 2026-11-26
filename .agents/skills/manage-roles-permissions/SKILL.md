---

description: Create roles, assign permissions on objects and pages, and manage site memberships via Headless Admin User and object collaborators APIs. Use when the user asks to add a role, grant permissions, make a page private, or control who can view or edit an object's entries. Requires feature flag LPD-17564 for per entry object permissions.
name: manage-roles-permissions

---

# Manage Roles and Permissions

Create roles and assign the minimum required permissions for objects, pages, and sites.

## When to Invoke

- "Create a Reader role", "add a role that can only view Books"
- "Grant edit permissions on this object to Site Members"
- "Make this page visible only to authenticated users"
- "Give the Sales role permission to add and update Orders"
- Called by `build-site` during the roles and ACL phase

## Prerequisites

Feature flag `LPD-17564` is required for the object collaborators API (per object definition permissions). Verify via `feature-flags` skill.

## Workflow

### Create a Role

```bash
curl \
	--data '{
		"name": "<RoleName>",
		"roleType": "regular",
		"name_i18n": {"en_US": "<Role Display Name>"}
	}' \
	--header "Content-Type: application/json" \
	--request POST \
	--silent \
	--url "http://localhost:${PORT}/o/headless-admin-user/v1.0/roles" \
	--user "test@liferay.com:test"
```

`roleType` values:

| Value | Scope |
| --- | --- |
| `regular` | Portal wide; applies across all sites |
| `site` | Site scoped; membership and permissions are site specific |
| `organization` | Organization scoped |

Save the returned `id` as `<role-id>`.

### Assign Users to a Role

```bash
# Assign a user account to a regular role

curl \
	--request POST \
	--silent \
	--url "http://localhost:${PORT}/o/headless-admin-user/v1.0/roles/<role-id>/association/user-account/<user-id>" \
	--user "test@liferay.com:test"
```

For site scoped role assignment, use the role association endpoint scoped to the site (there is **no** `/sites/{id}/site-members` endpoint). The site is addressed by its numeric `<site-id>` here:

```bash
curl \
	--request POST \
	--silent \
	--url "http://localhost:${PORT}/o/headless-admin-user/v1.0/roles/<role-id>/association/user-account/<user-id>/site/<site-id>" \
	--user "test@liferay.com:test"
```

### Grant Permissions on an Object Definition

Object level permissions control which roles can create, view, update, or delete entries for that object definition.

> **There is no REST endpoint for this on 2026.q3.2.** `BaseObjectDefinitionResourceImpl` in `object-admin` exposes no `/permissions` method at all (verified in the bundle's bytecode), so `PUT /o/object-admin/v1.0/object-definitions/<id>/permissions` cannot work. Grant object level permissions in the initializer tree with `resource-permissions.json` (the next section and `.agents/rules/site-initializer-format.md`), or in Control Panel → Objects → [Object] → Permissions.

Common `actionIds` for object definitions:

| Action ID | Meaning |
| --- | --- |
| `ADD_OBJECT_ENTRY` | Create entries |
| `VIEW` | View the object in site and admin UI |
| `PERMISSIONS` | Manage permissions on this object |

### Public Form: Let Guest Create Without Reading

An object registers **two** resource names and the action decides which to grant on — `ADD_OBJECT_ENTRY` is **not** on the `[$OBJECT_DEFINITION_CLASS_NAME:…$]` resource, and granting it there silently does nothing. `.agents/rules/guest-access.md` has the table and the `guest-unsupported` set; it is always loaded, so read it there rather than guessing here.

For an anonymous registration, enquiry, or application form, grant creation on the private object and viewing only on the public one. In the initializer tree (`resource-permissions.json`, see `.agents/rules/site-initializer-format.md` for the `scope` integers):

```json
[
	{
		"actionIds": ["ADD_OBJECT_ENTRY"],
		"primKey": "0",
		"resourceName": "com.liferay.object#[$OBJECT_DEFINITION_ID:<PrivateObject>$]",
		"roleName": "Guest",
		"scope": "1"
	},
	{
		"actionIds": ["VIEW"],
		"primKey": "0",
		"resourceName": "[$OBJECT_DEFINITION_CLASS_NAME:<PublicObject>$]",
		"roleName": "Guest",
		"scope": "1"
	}
]
```

Do **not** add `VIEW` on the object that receives submissions. Those rows hold whatever the visitor typed — names, emails, addresses — and `VIEW` at company scope publishes all of them to anonymous users. Write only is the correct posture for a public form, and it is why any count or aggregate over that object has to be denormalized onto the public object rather than computed in the browser (see `manage-pages` → "Mapping Limits").

### Grant Permissions on Object Entries (Requires LPD-17564)

Per entry permissions are managed via the object collaborators API. Ensure `LPD-17564` is enabled before calling.

The entry `/permissions` PUT — like the Vulcan `/permissions` PUTs generally — takes a **bare JSON array** of Vulcan `Permission` items — `actionIds`, `roleExternalReferenceCode`, `roleName`, `roleType`. The DTO has **no `roleId`** field, and a `{"permissions": [...]}` wrapper returns `400 "Unable to map JSON path"` (verified live on 2026.q3.2, and the `Permission` class in the bundle carries exactly those four fields). Copy the field values from a `GET` on the same endpoint.

The PUT is a **full replace**: read the current grants first and re-send every role that should keep access — Owner and administrator roles included — or they are silently dropped.

```bash
curl \
	--data '[
		{
			"actionIds": ["VIEW", "UPDATE"],
			"roleExternalReferenceCode": "<role-erc>",
			"roleName": "<role-name>",
			"roleType": "regular"
		}
	]' \
	--header "Content-Type: application/json" \
	--request PUT \
	--silent \
	--url "http://localhost:${PORT}/o/c/<pluralLabel>/<entry-id>/permissions" \
	--user "test@liferay.com:test"
```

Common `actionIds` for object entries:

| Action ID | Meaning |
| --- | --- |
| `VIEW` | Read the entry |
| `UPDATE` | Edit the entry |
| `DELETE` | Delete the entry |
| `PERMISSIONS` | Manage permissions on this entry |

### Depot Roles (Spaces and Asset Libraries)

A Space or asset library has its own role type, `roleType: depot` (`role_.type_` 5). Two of these roles are given implicitly by `DepotRoleContributor` (verified on 2026.q3.5):

| Role | ERC | Who gets it |
| --- | --- | --- |
| Asset Library Member | `L_ASSET_LIBRARY_MEMBER` | Members of the library or Space itself |
| Asset Library Connected Site Member | `L_ASSET_LIBRARY_CONNECTED_SITE_MEMBER` | Members of any Site the library is connected to, **including members only through a user group** (the user bag counts inherited groups) |

Grant the second one on items and folders to say "whoever belongs to the connected Site", with the same bare `Permission[]` body (`"roleType": "depot"`).

**A custom role limited to one Space (verified on 2026.q3.2, 2026-10-15):**

1. `POST /o/headless-admin-user/v1.0/roles` with `"roleType": "depot"` and `rolePermissions` at **`scope: 3`**, `primaryKey: "0"`. Scope 3 grants apply only in Spaces where the user holds the role. For one structure: `com.liferay.depot.model.DepotEntry` `VIEW`, `com.liferay.object#<definitionId>` `ADD_OBJECT_ENTRY`, and `<definition className>` (`com.liferay.object.model.ObjectDefinition#XXXX`) `VIEW`/`UPDATE`.
2. Make the user a member: `PUT /o/headless-asset-library/v1.0/asset-libraries/<space-erc>/user-accounts/<user-erc>` with body `{}`.
3. Assign the role there: `PUT …/asset-libraries/<space-erc>/user-accounts/<user-erc>/roles` with a `Role[]` body. **Each item must carry `name`.** `[{"externalReferenceCode": …}]` alone answers `200` and assigns nothing, and `[{"id": …}]` answers `404`. Send `[{"externalReferenceCode": "<erc>", "name": "<Role Name>", "roleType": "depot"}]`, then read the roles back with `GET` on the same path. Space entries also start with a `User` VIEW grant, which opens them to every signed-in user, so a restricted audience means a full replace without it (`manage-cms`, "Permissions on Entries, Folders and Files").

### Grant Permissions on a Site Page

Page level permissions control visibility and edit access.

Same body shape as for object entries: a bare `Permission[]` array, which is what `putSiteSitePagePermissionsPage` declares in the 2026.q3.2 bytecode. Same full replace semantics.

```bash
curl \
	--data '[
		{
			"actionIds": ["VIEW"],
			"roleExternalReferenceCode": "<guest-role-erc>",
			"roleName": "Guest",
			"roleType": "regular"
		},
		{
			"actionIds": ["VIEW", "UPDATE"],
			"roleExternalReferenceCode": "<role-erc>",
			"roleName": "<role-name>",
			"roleType": "regular"
		}
	]' \
	--header "Content-Type: application/json" \
	--request PUT \
	--silent \
	--url "http://localhost:${PORT}/o/headless-admin-site/v1.0/sites/<site-erc>/site-pages/<page-erc>/permissions" \
	--user "test@liferay.com:test"
```

To make a page visible only to authenticated users, remove the VIEW permission from the Guest role. To make it fully private, also remove it from the User role and grant VIEW only to the target role.

### Verify Roles and Permissions

```bash
# List roles

curl \
	--silent \
	--url "http://localhost:${PORT}/o/headless-admin-user/v1.0/roles" \
	--user "test@liferay.com:test" \
	| jq '[.items[] | {id, name, roleType}]'

# Check permissions on an object entry (object definitions have no /permissions endpoint)

curl \
	--silent \
	--url "http://localhost:${PORT}/o/c/<pluralLabel>/<entry-id>/permissions" \
	--user "test@liferay.com:test" \
	| jq '.items'
```

**Checking a user's roles client-side: they are scoped, not flat.** `GET /o/headless-admin-user/v1.0/my-user-account` returns roles split across `roleBriefs` (regular), `accountBriefs[].roleBriefs`, `organizationBriefs[].roleBriefs`, `siteBriefs[].roleBriefs`, and `userGroupBriefs[].roleBriefs`. Code that checks only the top-level `roleBriefs` misses every account/site/org role — flatten all five before testing for a role name. Also note a plain account **member** shows an empty `accountBriefs[].roleBriefs` (membership is implicit, not a role).

## Permission Design Principles

- Assign the minimum set of `actionIds` that satisfies the workflow requirement.
- Use site roles (not regular roles) for permissions that should vary per site.
- The Guest role represents unauthenticated visitors. Remove VIEW from Guest to require login.
- The User role represents any authenticated user. Remove VIEW from User and grant to a specific role to restrict access.

## Creating Users via API — Clear Password and Terms Flags

When creating user accounts through the Headless Admin User API, explicitly clear the password reset and terms of use flags. Otherwise the new user's subsequent REST calls return silent 403s until they complete the password reset and terms acceptance prompts through the UI:

```json
{
	"agreedToTermsOfUse": true,
	"passwordReset": false
}
```

Include both fields on the create payload where supported. **Caveat:** `agreedToTermsOfUse` and `passwordReset` are not part of the headless `UserAccount` DTO: on 2026.q3.2 the create returns `400 "The properties [passwordReset,agreedToTermsOfUse] are unknown"`, and a user created over REST must change the password at first login. Verify against the OpenAPI spec (`get-openapi` MCP tool, or `GET /o/headless-admin-user/v1.0/openapi.json`) before relying on them. Even with `passwords.default.policy.change.required=false`, a user created over REST with a `password` was sent to `/c/portal/update_password` (then terms of use) at first browser sign-in on 2026.q3.2 (2026-10-15). A browser test with such a user must complete those steps. The reliable way to avoid the first login 403 trap is the preboot bootstrap (`terms.of.use.required=false`, `passwords.default.policy.change.required=false`) covered in `workspace-init`.

## Success Signal

TODO / inferred — verify against a running bundle. The Verify Roles and Permissions step above (role listed; granted `actionIds` present; a user holding only that role is allowed the granted actions and denied the rest) is the observable completion check; confirm on a live bundle.