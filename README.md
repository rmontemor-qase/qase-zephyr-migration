# Zephyr Enterprise → Qase migration

Python tool to migrate test data from **Zephyr Enterprise** into **Qase** using the [Qase API v1](https://qase.io/api/v1/) and the [Zephyr Enterprise API](https://zephyrenterprisev3.docs.apiary.io/).

Depending on your Zephyr server and configuration, the migrator can handle projects, users, suites, cases, milestones, configurations, shared steps, custom fields, attachments, and runs (executions as Qase test runs with results).

---

## How to use

### 1. Install dependencies

Python 3.11+ is recommended.

```bash
pip install -r requirements.txt
```

### 2. Configure

Copy `examples/config.example.json` to **`config.json`** in the project root and fill in your values. `config.json` is gitignored so tokens are not committed.

Minimal shape:

```json
{
    "qase": {
        "api_token": "<QASE_API_TOKEN>",
        "host": "qase.io",
        "ssl": true,
        "enterprise": false
    },
    "zephyr_enterprise": {
        "api": {
            "host": "https://zephyr.example.com",
            "token": "<ZEPHYR_ENTERPRISE_API_TOKEN>"
        }
    },
    "projects": {
        "import": [],
        "status": "all"
    }
}
```

**Qase**

| Key | Description |
|-----|-------------|
| `qase.host` | API hostname (e.g. `qase.io`). |
| `qase.api_token` | API token. |
| `qase.ssl` | If `true`, use `https` for Qase requests. |
| `qase.enterprise` | Enterprise hostname pattern when applicable. |
| `qase.scim_token` | Optional; SCIM user provisioning (required with `users.create`). |
| `qase.scim_host` | Optional; SCIM API hostname only (e.g. `qase.io`). Defaults to `qase.host` if omitted. |
| `qase.request_max_retries` / `qase.request_retry_backoff_sec` | Optional; transient HTTP retries (see `config.example.json`). |

**Users (optional)**

| Key | Description |
|-----|-------------|
| `users.migrate` | If `false`, skip the user-mapping step entirely (default `true`). |
| `users.default` | Qase user id used when a Zephyr user does not match an author in Qase. |
| `users.create` | If `true`, create missing users via SCIM (requires `qase.scim_token`). You are prompted to type `yes` before any users are created. |
| `users.inactive` | If `true`, include inactive Zephyr users when creating in Qase via SCIM. |

**Groups (optional, requires `qase.scim_token`)**

| Key | Description |
|-----|-------------|
| `groups.create` | If `true`, create Qase groups via SCIM after user mapping. |
| `groups.from_user_group_sets` | If `true` (default), one Qase group per Zephyr group found on each user’s `groupSet` from `GET user/filter` (members = mapped Qase users). If no `groupSet` data, falls back to `groups.name`. |
| `groups.name` | Single “root” migration group name (used when `groupSet` is empty or when `from_user_group_sets` is `false`). Members are users in the SCIM `active_ids` list from the user step. |
| `groups.name_prefix` | Optional string prepended to each group title created from `groupSet`. |

**Zephyr Enterprise: where groups come from**

1. **Internal groups on users (default path):** `GET …/user/filter?includeDashboardUser=true` returns users with a `groupSet` array (`id`, `name`, etc.). The migrator unions members and creates matching groups in Qase.
2. **LDAP/Crowd directory groups:** SmartBear documents `GET {server}/flex/services/rest/v3/externalGroup/search?name=&pagesize=` (optional `name` substring). This repo exposes it as `ZephyrEnterpriseService.search_external_groups` for custom tooling; the migrator does not import LDAP-only groups without membership on users.

**Zephyr Enterprise API**

| Key | Description |
|-----|-------------|
| `zephyr_enterprise.api.host` | Server root only (no `/flex/html5` UI path). |
| `zephyr_enterprise.api.token` | API token. |
| *(HTTP timeouts)* | Fixed in code (`ZephyrEnterpriseApiClient`): **30s** connect and **120s** read for most calls; small `attachment/list` JSON uses a **45s** read cap with **2** retries (not configurable via `config.json`). |
| *(attachments)* | Case files are resolved by calling the standard v3 `.../flex/services/rest/v3/attachment?...` endpoint (same as the UI), then merging legacy `latest/attachment/list` URLs — not configurable. |

**Projects**

| Key | Description |
|-----|-------------|
| `projects.import` | List of project names to migrate, or `[]` for all (with `status`). |
| `projects.status` | `all`, `active`, or `archived`. |

### 3. Run

```bash
python start.py
```

You can pass another config path as the first argument, or set `QASE_CONFIG_FILE` / `MIGRATION_CONFIG`. If no config file is found, an interactive wizard can create `config.json`.

---

## Case attachments (what runs and why it can feel slow)

For each test case, attachment handling typically runs **in order**:

1. **Zephyr** — `GET {host}/flex/services/rest/v3/attachment?itemid=…&type=testcase` (and related types), then legacy `GET …/attachment/list?…` if needed. Slow runs are often waiting on these small JSON calls until the read timeout. Individual files larger than **32 MiB** are skipped (logged as a warning) so the migrator does not buffer huge downloads or hit upload limits.
2. **Zephyr** — For each file: `GET {host}/flex/download?…fileId=…` (binary).
3. **Qase** — Upload attachments, then case bulk payloads include attachment hashes.

This is blocking I/O, not an infinite loop. Attachment-list requests use a shorter read timeout than large binary downloads so one slow JSON endpoint cannot stall the whole run.

**Performance:** Suite batches prefetch `attachment/list` calls **in parallel** (fixed **16** threads on the Zephyr HTTP pool — network-bound work, not tied to CPU count). Per-case file downloads can run in parallel on that pool; Qase uploads stay sequential for rate limits.

---

## Zephyr → Qase case fields

**Priority** and **case status** map using option titles and slugs from Qase **system fields** (loaded during the Fields step), so values like Zephyr `High` can match Qase after normalization.

| Zephyr (concept / JSON hints) | Qase bulk field | How it is set |
|------------------------------|-----------------|---------------|
| Summary / Name | `title` | `testcase.name` |
| Description | `description` | Several description keys on testcase + node; HTML stripped to plain text |
| Preconditions | `preconditions` | `preCondition`, `preConditions`, … |
| Postconditions | `postconditions` | `postCondition`, … |
| Test steps | `steps` | `manualTestSteps`, `testSteps`, `steps`, … |
| Expected result (no structured steps) | `steps` | Tree payloads often omit steps; `GET testcase/{id}` when `fetch_zephyr_detail_for_steps` is on. Fallback: `externalId` split on `;`, or one step from a single value unless `zephyr_external_id_only_when_semicolon` is true. |
| Priority | `priority` | Matched to Qase **system** priorities by id or name when possible. If Zephyr uses different numeric ids or labels, add optional maps under `migration` (see table below: `zephyr_priority_id_to_qase_id`, `zephyr_priority_aliases`). |
| Status | `status` | `status` / `statusName` or `stateFlag` via `zephyr_state_flag_to_qase_status_slug`. |
| Component / module | `suite_id` | Zephyr folder / tree → suite map from suite import |
| Labels / tags | `tags` | `tags`, `labels`, `labelNames` |
| Created by | `author_id` | `creatorId`, `writerId`, `lastUpdaterId` (via user map) |
| Created / updated | `created_at` / `updated_at` | `createDatetime`, `lastModifiedOn` |

---

## Runs import (Zephyr executions → Qase runs)

Executions are usually fetched per release via **`advancesearch?entitytype=execution&releaseid=…`** (configurable). After bulk results are uploaded, runs that should be **completed** are finalized with **`POST /v1/run/{code}/{id}/complete`** (Qase expects this separate from create-time flags). Completion calls for a release are run **in parallel** after all bulks for that release.

**Performance tips:** With `runs.zephyr_run_group_by` set to **`release`**, the importer skips `GET cycle/release/...` (only needed for cycle/phase titles). Raising **`runs.page_size`** or **`runs.advancesearch_max_results`** cuts Zephyr paging round-trips on large execution sets (if your server accepts larger pages). **`runs.qase_parallel_run_groups`** controls how many Qase runs are created + bulk-uploaded **at the same time** (default **8**); lower it if you hit Qase rate limits or odd client errors.

| Key | Description |
|-----|-------------|
| `runs.qase_parallel_run_groups` | Max concurrent Qase `create_run` + bulk results per release (default **8**, max **64**). Set **1** to force strictly sequential uploads. |
| `runs.zephyr_execution_fetch` | Default `advancesearch`; other modes may be available for specific servers. |
| `runs.zephyr_run_group_by` | Default `cycle_phase`; groups executions into multiple Qase runs per release. Use `release` for one run per release and faster import when you do not need cycle/phase in titles. |
| `runs.page_size` | Page size for execution fetch (default 100). |
| `runs.advancesearch_max_results` | Optional; overrides the advancesearch page size (minimum 1). If unset, uses `max(page_size, 100)` per page. |
| `runs.created_after` | Optional Unix timestamp; filter executions before import. |
| `runs.zephyr_untested_execution_status_ids` | Optional list of raw Zephyr execution status ids that mean “not executed yet” for completion logic. |
| `runs.log_zephyr_executions` | Log raw execution JSON for debugging. |
| `runs.advancesearch_word` / `runs.advancesearch_append_zql_word` | Advanced search / ZQL tuning for your Zephyr version. |

---

## `migration` block (cases and tuning)

`config.example.json` lists the options most people need. The table below documents **all** supported keys; omitted keys use the built-in defaults (same behavior as before).

| Key | Purpose |
|-----|---------|
| `log_zephyr_case_samples_total` | Log truncated JSON for the first N cases per project (`0` = off). Default `3` if omitted. |
| `log_fetch_testcase_detail_with_samples` | For each sample, also log `GET testcase/{id}`. |
| `log_probe_attachment_api_on_samples` | Probe attachment list URLs on samples (default off; some servers are slow). |
| `enrich_case_from_zephyr_detail` | Merge missing fields from detail for every case (extra API calls). |
| `zephyr_attachment_list_always_fetch` | Always hit attachment list APIs even when tree suggests none. |
| `zephyr_attachment_extended_list_probe` | Extra list URL probes. |
| `zephyr_merge_inline_attachment_hashes_into_case` | Merge inline-download hashes into case `attachments` (default off). |
| `zephyr_supplement_case_attachments_from_embedded` | When list is empty or file only in HTML, still attach hash (default on). |
| `zephyr_attachment_field_level_type_heuristic` | Heuristic for field-level vs case-level attachments (default off). |
| `zephyr_case_attachment_list_all_as_case_level` | Treat successful list rows as case-level attachments (default on). |
| `zephyr_skip_case_attachment_if_inline` | Dedupe case attachments already inlined in text (default on). |
| `qase_case_steps_type` | `steps_type` for bulk cases (default `classic`). |
| `qase_bulk_inject_steps_type_with_attachments` | Inject `steps_type` when `attachments` is non-empty (default on). |
| `qase_bulk_inject_steps_type_always` | Set `steps_type` on every bulk row (default on). |
| `qase_bulk_hydrate_case_ids` | Resolve case ids via `GET /case` when bulk response omits ids (default on). |
| `fetch_zephyr_detail_for_steps` | Parallel `GET testcase/...` before import (default on). |
| `zephyr_external_id_as_expected_steps` | Derive steps from `externalId` when no step list (default on). |
| `zephyr_external_id_only_when_semicolon` | Only split `externalId` on `;` (default off). |
| `zephyr_priority_id_to_qase_id` | When Zephyr’s **numeric** priority id (e.g. `5`) is not the same as Qase’s priority id, map each Zephyr id to the Qase id, e.g. `"5": 2`. Omit unless ids disagree. |
| `zephyr_state_flag_to_qase_status_slug` | Map `stateFlag` to Qase status slug (e.g. `0` → `actual`, `1` → `draft`). |
| `zephyr_priority_aliases` | When Zephyr sends a **name** (e.g. `"Major"`) that still does not match Qase after normalization, map that string to a Qase priority **numeric id**, e.g. `"Major": 3`. Omit unless needed. |
| `zephyr_requirement_ids_as_tags` | Append `req:<id>` tags from `requirementIds` (default off). |
| `zephyr_qase_case_id_in_request` | Bulk request compatibility / mapping for case ids (default on). |

---

## Logs and stats

The migrator writes logs under `logs/` and can produce stats under `stats/` (see your `Logger` / stats configuration). Inspect logs when tuning `migration` or `runs` options for a new Zephyr server.
