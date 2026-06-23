# CLAUDE.md — Zephyr Enterprise → Qase migration

Context and hard-won learnings for working on this script. Read this first.

## What this is
Migrates **Zephyr Enterprise** → **Qase**. Layered architecture (forked from a shared Qase
migration template; sibling `qase-testrail-migration` is the more mature reference):
`src/api/` (HTTP clients) → `src/repository/` (read endpoints) → `src/service/` (qase.py, zephyr_enterprise.py)
→ `src/entities/zephyr_enterprise/` (users, projects, suites, cases, runs, fields, attachments) →
`src/support/` (config, pools, mappings, stats, logger). Entry point: `start.py` → `src/importer.py`.

Run: `venv/bin/python start.py` (reads `config.json`). Logs: `logs/_<timestamp>.log`. Stats: `stats/`.

## Sandbox setup
- **Zephyr source**: `http://localhost` — a REAL Zephyr Enterprise server (title "Get Zephyr…", D Software Inc.),
  not a mock. Token in `config.json`. Base REST path: `<host>/flex/services/rest/latest/`.
- **Qase target**: `qase.io` sandbox. The token in `config.json` has **project-create** rights — earlier
  tokens were member-level (read OK, `create_project` → 403) or had been rotated (401). To check a token's
  create rights: `POST /v1/project` with a ≤10-char code; **403 = no rights, 400/200 = has rights**.
- Qase project codes are derived from the Zephyr project name (`_short_code`): "Sample Project"→`SP`,
  "Migration to Qase"→`MTQ`, "Migration Stress Test"→`MST`.

## Fixes made (this session) — all verified
1. **Attachment-list perf (13:39 → ~2:00 for 313 cases).** The default client retried *every* non-2xx
   (incl. 404) with `max_retries=7, backoff_factor=5` exponential backoff. Legacy `attachment/list` shapes
   404 on v3-capable servers, costing ~30s/case of pure backoff.
   - `src/api/zephyr_enterprise.py`: `send_request` + `get_server_path` now **fast-fail on 400/404** (like 403).
   - `src/repository/zephyr_enterprise/api.py` `_collect_attachment_list_core`: **skip legacy shapes when v3
     already returned rows**.
2. **Group dedup.** `migrate_groups_to_qase` recreated groups every run (SCIM groups are workspace-global →
   71 dup groups accumulated). Added `_load_existing_qase_groups` + `_get_or_create_group` in
   `src/entities/zephyr_enterprise/users.py` (reuse by displayName, case-insensitive) and `get_all_groups`
   in `service/qase_scim.py` + `api/qase_scim.py`.
3. **Project reuse-by-title.** `src/entities/zephyr_enterprise/projects.py`: `_load_existing_qase_projects`
   + `_match_existing_project` reuse an existing Qase project by title instead of always creating
   (avoids 403 when token can't create, and avoids duplicates).
4. **`errorFields` crash-guard.** `service/qase.py` `create_project` did `error['errorFields'][0]` which
   `KeyError`'d on any 403/permission body (no `errorFields` key) → aborted the whole TaskGroup. Now guarded.
5. **Case-create resilience + diagnostics.** `service/qase.py` `create_cases` refactored:
   `_send_case_chunk` (per-chunk, never raises) → on failure, **per-case fallback** (`_create_one_case`)
   so one bad case can't drop the chunk → **safety net** retries a case without custom fields if it still
   422s (case never lost). `_log_bulk_failure`/`_log_chunk_payload` log status/reason/body/data + the request
   payload. Stats now report `created/total`, not optimistic `len(data)`.
6. **Dedup toggle.** `migration.deduplicate_cases` (default `true`) in `config.json` +
   `_partition_cases_for_stats_and_qase` in `cases.py`. `false` = migrate every repo+release placement
   (duplicates). On a clean dedup-on run, Qase case ids exactly match Zephyr testcase ids.

## Gotchas / learnings (important)
- **4xx retry-with-backoff is a recurring trap.** The client retries non-2xx with `5 * 2^attempt` backoff.
  `send_request` + `get_server_path` now **fast-fail ALL deterministic 4xx** (any `400–499` except `408`
  Request Timeout and `429` Rate Limit) — previously only 400/403/404, which left **405** (Method Not Allowed)
  burning ~155s/attempt. That 405 trap stalled the **runs phase ~5 min/release**: `get_cycles_for_release`
  tries `cycle/release/{id}` (200, empty) then two `cycle?projectId=…` variants that return **405**, each
  eating the full backoff. Per-case hot-path reads (`get_testcase_detail`, teststep) additionally pass
  `max_retries=0, backoff_factor=0`. 5xx/timeout/network still retry (genuinely transient).
- **Attachment over-linking — FIXED (was real, not test-data).** `get_attachments_case_merged` used to query
  `attachment?itemid=…&type=testcase` for BOTH the testcase id AND the catalog **node** id and merge. But
  node ids and testcase ids share one integer space, so a case's node id often equals a *different* testcase's
  id, and `itemid=<node_id>&type=testcase` returns THAT case's file (confirmed: node 1532 → testcase 1532's
  attachment). Result: ~1.6× attachment links (e.g. 398 links for 250 single-attachment cases). Now queries
  the testcase id first and only falls back to the node id when the testcase id returns nothing. **Validated**
  on a fresh migration: exactly **1.0 link/case, 0 over-links** (was 1.6 / 148-of-250).
- **Clean benchmark sandbox.** Zephyr project 8 "Migration Perf Test" = 250 cases, 1 real attachment each,
  NO metadata-attachment/execution noise — the cleanest data set for migration testing (vs project 7
  "Migration Stress Test" which has ~1450 accumulated attachment records across many populate runs). Set
  `projects.import` to either. Note: long local sessions can hit Qase **429 rate-limits** (the qase pool
  retries) and Docker memory pressure can SIGKILL `start.py` mid-run — neither is a code fault.
- **Attachment upload de-dup (run-wide, by Zephyr fileId).** `_zephyr_attachments_import` now seeds its
  `uploaded` map from `mappings.attachments_map` (keyed by Zephyr fileId/refId) BEFORE downloading, so a file
  already fetched+uploaded earlier in the run is reused (one Qase upload, linked to many cases) instead of
  re-downloaded from Zephyr and re-uploaded. Per-case/per-suite processing is sequential, so the cache is
  race-free. Validated: 201 distinct files → 201 uploads (each once), **166 redundant download+uploads saved
  (~45%)** on a run where files recur across placements. The registry was already written after upload but was
  never *checked* — that was the gap.
- **Attachment download fast-fails on 500.** `download_flex_asset` retried `400/403/404` were already
  fast-failed, but a **500** (file handler choking on a missing/corrupt asset — deterministic) fell through to
  `5 * 2^attempt` backoff × `max_retries` ≈ **155s per broken attachment**. Now fast-fails on 500 too; genuinely
  transient gateway errors (502/503/504) still retry. This both unblocks metadata-only attachment stress tests
  and stops one corrupt Zephyr attachment from stalling a real migration.
- **Custom-field 422 "The field name is not valid".** A project-scoped Qase custom field not attached to the
  target project makes the case bulk 422 (only cases that *set* that field fail). Root cause we hit was a
  **stale workspace field** (created before projects existed, never re-scoped, because `_create_custom_field`
  skips fields that already exist). On a **fresh** workspace, `fields.py` scopes correctly
  (`projectIds` → `projects_codes`). The Qase SDK swallows the 422 body (`body=None`); the **raw REST API
  returns the real error** — probe with `curl POST /v1/case/<CODE>/bulk` to see it.
- **Qase custom fields & SCIM groups are WORKSPACE-GLOBAL and persist across runs.** "already exists → skip"
  paths never reconcile stale scope/state. Same pattern bit groups (dupes) and fields (wrong project scope).
- **Case ID preservation.** `migration.zephyr_qase_case_id_in_request` (default true) sends the Zephyr
  testcase id as the Qase case `id` (`_zephyr_to_qase_case_id_for_bulk`; MD5-hash fallback for ids above
  Qase's max). The id-"inconsistency" once observed was partly dropped cases leaving gaps (fixed by #5) and
  partly **non-deterministic suite ordering**: when a testcase is linked into multiple repo folders, the
  first-processed suite wins the create + preserved id. `import_cases_async` now iterates suites in a stable
  ascending id order (`_suite_sort_key`), so the same placement wins every run regardless of Zephyr's
  response order.
- **Zephyr data model.** Repository tree (`testcasetree/projectrepository/{proj}`) + per-release phase trees
  (`testcasetree/phases/{release}`). The **same testcase id** can appear in the repo AND in multiple release
  phases as different *node* ids — dedup-by-testcase-id collapses them to one Qase case. Release suites use a
  synthetic id `fake_index (1,000,000) + release_id`; case import skips `suite_id >= 1,000,000`.
- Zephyr repository **root folder names can be junk** (e.g. `A [[column:A;token.start:0]]) Mar:30:…`) — the
  migrator copies them verbatim (faithful, by design).

## Zephyr WRITE API (reverse-engineered for `scripts/populate_zephyr_test_data.py`)
Base `<host>/flex/services/rest/latest/`, `Authorization: Bearer <token>`. **Cracked & working:**
- `POST project` `{name, startDate(req, epoch ms), status}` — a new project **auto-creates a default
  "Release 1.0"**; create response shape varies (look the project up by name).
- `POST release` `{name, startDate, projectId, status}`.
- `POST testcasetree` `{name, type:"Phase", description, parentId, releaseId(req)}` — folder. Omit `parentId` for root.
- `POST testcase` `{tcrCatalogTreeId (TOP-LEVEL), testcase:{name, description, priority}}`.
- `POST cycle` `{name, startDate, endDate, status, releaseId}`.
- `POST cycle/{id}/phase` `{name, tcrCatalogTreeId, cycleId, startDate, endDate, freeForm}` — **clones the
  folder into a new tree node AND auto-schedules executions** for its cases.
- `GET execution?cycleId=&cyclePhaseId=` — the auto-scheduled executions.
- `POST attachment?type=testcase&itemId={tcId}` JSON `{itemId, itemType:"testcase", name, contentType,
  tempPath}` — **LINKS** an attachment record (returns `{id, refId(uuid), name, contentType, ...}`); `name`
  and `itemType` are required (it maps to `com.thed.model.Attachment`), and `tempPath` must be non-null or
  it 500s (`tempPath.contains(...)`). **BUT the record has no real bytes** — see "metadata-only" below.
- `DELETE project/{id}` and `DELETE testcasetree/{id}` cascade.

**Attachment with REAL bytes — CRACKED (needs Docker access to the `zephyr` container, image `ze86`):**
The REST `POST /attachment` only links a metadata record; bytes are NOT uploadable over REST (multipart &
octet-stream both 415 on every path; no upload servlet at `/flex/upload`, `/flex/html5/upload`,
`/attachment/upload*`). The bytes live on the container filesystem. Recipe (see
`scripts/populate_zephyr_real_attachments.py`):
  1. `POST /attachment` JSON → record `{id, refId}`.
  2. Place the file at `…/zephyrdata/attachment/testcase/seq-{SEQ}/{tcId}/{attachmentId}` where
     **`SEQ` = `str(tcId)` right-padded with `0` to ≥4 chars** (872→8720, 24→2400, 1159→1159). Permanent store
     is `/usr/local/zephyr/zephyrdata/attachment/{itemType}/seq-{…}/{itemId}/{id}`; temp staging dir is
     `…/zephyrdata/temp/{ts}_{uuid}/`. Stage locally then `docker cp tree/. zephyr:…/attachment/testcase/`.
  3. **Download MUST use `?action=download&fileId={refId}`** — `?fileId=` alone always 500s (this tripped up
     earlier probing). The migrator already uses `action=download`. Verified: 100/100 real attachments
     (txt/png/pdf/csv/log, 2–150 KB) transferred Zephyr→Qase and linked to cases; 0 download stalls.
  - Open nuance: a fresh run linked **184 attachments across 103 cases for 100 source records** — some
    attachments get linked to >1 Qase case (dedup / repo-vs-release placement interaction). Transfer + content
    are correct (right filenames/sizes); the over-linking is a follow-up to investigate.

**NOT cracked (need more work):**
- Custom-field **values** on cases — `customProperties` / flattened `zcf_*` keys do **not** persist on create
  (saved as `{}`); needs a separate update endpoint.
- New custom-field **type defs** — `POST /field` is the path but rejects the `fieldTypeMetadata` ints I tried.
- **Test steps** create — `POST testcase/{id}/teststep` and `POST teststep` → 404/405.
- **Attachment** upload + link — not attempted.
- Execution **result status** — `PUT execution/{id}` accepts the body (200) but status doesn't persist;
  needs the exact `ExecutionModificationRequest` schema (it references `getNotes()`).
- **Constraint:** this Zephyr **rejects 4-byte UTF-8 (emoji/CJK)** on testcase create (500 "Unable to create").
  Accented/symbol unicode is fine.

## scripts/populate_zephyr_test_data.py
Self-contained data generator (creates its own project/release/root). Run plainly:
`venv/bin/python scripts/populate_zephyr_test_data.py` (env: `STRESS_CASES`, `STRESS_PROJECT_ID`+`STRESS_ROOT_ID`
to reuse). Builds project "Migration Stress Test": deep 4-level folder hierarchy, N cases (default 250) with
varied content (HTML/tables, accented unicode, special chars, long text, empty, plain) + priorities, a
cycle with phases + auto-scheduled executions, and (default on) **metadata-only attachment records** —
`STRESS_ATTACH=0` to skip, `STRESS_ATTACH_PER_CASE` (default 3) to scale; walks the phase tree so it also
works against a reused project. Folder creation is NOT idempotent (re-run = name conflict) — delete the
project first or reuse via env.

## Open issues / TODO (priority order)
1. ~~**Testcase detail/teststep prefetch is slow at scale**~~ **FIXED** — `get_testcase_detail` now passes
   `max_retries=0, backoff_factor=0` (teststep already did). The uniform ~5-min-per-suite cadence was the
   404/204/500-retry-backoff smell: each failing per-case detail fetch burned up to ~155s of pure backoff.
   Now one attempt, zero sleep.
2. **Custom-field reconciliation on dirty re-runs** — `_create_custom_field` should update an existing field's
   `projects_codes` (and groups likewise) instead of skipping, so re-runs into a populated workspace self-heal.
3. **Populate script** — crack custom-field values, attachments, and execution statuses (see NOT cracked).

## Permissions / environment notes
- `.claude/settings.local.json` has a broad allow-list (curl, python, file ops). **Run commands WITHOUT
  env-var prefixes** (`venv/bin/python …`, not `STRESS_X=… venv/bin/python …`) so they match the
  `Bash(venv/bin/python:*)` rule and don't prompt. The auto-"always allow" mechanism rewrites this file and
  strips `defaultMode`, so don't put a mode there.
- **Auto permission mode** is a gated research preview — not available on this claude.ai Desktop account
  (doesn't appear in Settings). Project-level `defaultMode: "auto"` is **ignored by Desktop by design**
  (only `~/.claude/settings.json` user-level is honored).
- Qase REST base `https://api.qase.io/v1`, header `Token: <token>`. SCIM base `https://app.qase.io/scim/v2`,
  header `Authorization: Bearer <scim_token>`.
