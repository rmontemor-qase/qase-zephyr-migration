# Zephyr Enterprise groups and this migrator

## What the migrator uses (default)

`GET {server}/flex/services/rest/latest/user/filter?includeDashboardUser=true`

Each user object may include **`groupSet`**: internal groups (for example QA, Guest) with fields such as `id`, `name`, `disabled`. The migration step **`groups.create`** + **`groups.from_user_group_sets`** (default `true`) creates one Qase SCIM group per distinct Zephyr group and adds users who were mapped to Qase authors in the user-mapping step.

## LDAP / Crowd directory groups (SmartBear v3 API)

Documented by SmartBear for synchronizing directory groups (not the same shape as per-user `groupSet`):

- **Search:** `GET {server}/flex/services/rest/v3/externalGroup/search?name={substring}&pagesize={n}`  
  Omit `name` or leave it empty to return up to `pagesize` groups (see vendor docs).

In this repository, `ZephyrEnterpriseService.search_external_groups(name, pagesize)` performs that GET. The automatic migration does **not** create Qase groups from this list alone (membership is not on the user object in the same way); use it for custom scripts or future extensions.

## Qase side

Groups are created with the **SCIM** API (`qase.scim_token`, optional `qase.scim_host`), same as the [qase-testrail-migration](https://github.com/rmontemor-qase/qase-testrail-migration) pattern: `create_group`, then `add_user_to_group` per member.

The first successfully created group id is stored in **`mappings.group_id`** for optional use when creating Qase projects (`create_project`).
