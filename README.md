# Zephyr Enterprise to Qase Migration

This script migrates data from **Zephyr Enterprise** into **Qase**.

It is built for Zephyr Enterprise only. It uses Enterprise endpoints such as
`/flex/services/rest/latest/...`, `/flex/services/rest/v3/attachment`, and
`/flex/download`. It does **not** support Zephyr Squad or Zephyr Scale without a
separate source adapter, because those products use different APIs and data
models.

## What It Migrates

The migrator can import:

- Qase projects from Zephyr Enterprise projects.
- Zephyr folders/tree nodes as Qase suites.
- Test cases, including descriptions, preconditions, postconditions, priorities,
  statuses, tags, authors, timestamps, custom fields, and test steps.
- Case attachments, including inline files embedded in rich-text fields.
- Test runs from Zephyr executions.
- Test results, comments, elapsed time, authors, statuses, and result
  attachments.
- Users and groups, when enabled and when SCIM credentials are provided.

Shared steps are not imported because Zephyr Enterprise does not expose them as a
separate shared-step feature in the same way Qase does.

## Before You Run

Make sure you have:

- Python 3.11 or newer.
- A Qase API token.
- A Zephyr Enterprise API token.
- Network access from your machine to both Qase and Zephyr Enterprise.

## Install

From the repository root:

```bash
pip install -r requirements.txt
```

If you use a virtual environment:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## Configure

Copy `config.example.json` to `config.json` and fill in the values.

`config.json` is ignored by git so real tokens are not committed.

Minimal example:

```json
{
    "qase": {
        "api_token": "<QASE_API_TOKEN>",
        "host": "qase.io",
        "ssl": true,
        "scim_token": "<QASE_SCIM_TOKEN_OPTIONAL>",
        "scim_host": "qase.io"
    },
    "users": {
        "migrate": true,
        "default": 1,
        "create": false,
        "inactive": false
    },
    "groups": {
        "create": false,
        "name": "Zephyr Migration",
        "name_prefix": "",
        "from_user_group_sets": true
    },
    "zephyr_enterprise": {
        "api": {
            "host": "<ZEPHYR_ENTERPRISE_HOST>",
            "token": "<ZEPHYR_ENTERPRISE_TOKEN>"
        }
    },
    "projects": {
        "import": [],
        "status": "all"
    }
}
```

### Qase Settings

- `qase.api_token`: Qase API token.
- `qase.host`: Qase host, usually `qase.io`. If you use a different Qase host(dedicated cluster),
  put it here.
- `qase.ssl`: Use `true` for HTTPS.
- `qase.scim_token`: Optional. Required only if `users.create` or
  `groups.create` is enabled.
- `qase.scim_host`: Optional SCIM hostname. If omitted, the script uses
  `qase.host`.

### Zephyr Enterprise Settings

- `zephyr_enterprise.api.host`: Zephyr server root only, for example
  `https://zephyr.example.com`. Do not include `/flex/html5`.
- `zephyr_enterprise.api.token`: Zephyr Enterprise API token.

The script automatically calls Enterprise REST paths under
`/flex/services/rest/latest/` and selected v3 endpoints where needed.

### Project Settings

- `projects.import`: List of Zephyr project names to migrate. Use `[]` to
  migrate every project that matches `projects.status`.
- `projects.status`: `all`, `active`, or `archived`.

Example for one project:

```json
"projects": {
    "import": ["Sample Project"],
    "status": "all"
}
```

### Users And Groups

If `users.migrate` is `true`, the script builds a Zephyr user to Qase user map.
When a Zephyr author cannot be matched, it uses `users.default`.

If `users.create` is `true`, missing Qase users can be created through SCIM.
This requires `qase.scim_token`.

If `groups.create` is `true`, the script creates Qase groups through SCIM. By
default it builds groups from Zephyr users' `groupSet` values returned by
`GET /user/filter?includeDashboardUser=true`.

## Run

From the repository root:

```bash
python start.py
```

With a virtual environment:

```bash
venv/bin/python start.py
```

You can also pass a config file path:

```bash
python start.py path/to/config.json
```

Or set one of these environment variables:

```bash
QASE_CONFIG_FILE=path/to/config.json python start.py
MIGRATION_CONFIG=path/to/config.json python start.py
```

## Migration Order

The importer runs in this order:

1. Users and user mappings.
2. Qase projects.
3. Attachment setup.
4. Custom fields.
5. Project data in parallel:
   - configurations,
   - milestones,
   - suites,
   - test cases,
   - test runs and results.

Logs are written under `logs/`. Stats are written under `stats/`.

## Test Cases And Steps

Test cases are loaded from the Zephyr Enterprise test case tree.

The script imports common case fields:

- title,
- description,
- preconditions,
- postconditions,
- priority,
- status,
- suite,
- tags,
- author,
- created and updated dates,
- custom fields,
- attachments,
- steps.

Manual steps are fetched from the dedicated Zephyr Enterprise endpoint:

```text
GET /flex/services/rest/latest/testcase/{testcase_id}/teststep
```

The script uses the inner Zephyr `testcase.id`, not the tree-node id. This is
important for versioned cases. On some Zephyr builds, the tree-node id returns
empty data while the testcase id returns the real steps.

Step fields are mapped as:

- Zephyr `step` to Qase step action.
- Zephyr `data` to Qase test data.
- Zephyr `result` to Qase expected result.

If a case has no structured steps, the script can fall back to deriving steps
from `externalId` when Zephyr provides it.

## Attachments

The script migrates both case attachments and result attachments.

Case attachments are discovered through Zephyr Enterprise attachment endpoints,
including:

```text
GET /flex/services/rest/v3/attachment?itemid={id}&type=testcase
GET /flex/services/rest/latest/attachment/list?...
```

Files are downloaded from:

```text
GET /flex/download?...fileId={file_id}
```

Result attachments are fetched only for executions that report
`attachmentCount > 0`. They use:

```text
GET /flex/services/rest/v3/attachment?itemid={execution_id}&type=releaseTestSchedule
```

The `releaseTestSchedule` value is case-sensitive in Zephyr Enterprise.

Attachments larger than 32 MiB are skipped and logged. Files are deduplicated
where possible before upload to Qase.

## Test Runs And Results

Zephyr executions are imported as Qase test runs with results.

Executions are usually fetched through:

```text
GET /flex/services/rest/latest/advancesearch?entitytype=execution&releaseid=...
```

Results are bulk uploaded to Qase. After results are uploaded, the script
completes Qase runs that should be completed.

Some Zephyr statuses intentionally do not create a Qase result row:

- Zephyr WIP status is treated as Qase in progress.
- Zephyr Unexecuted statuses `0` and `5` are treated as Qase untested.

Those cases remain untested in the Qase run UI, and the Qase run stays in
progress instead of being completed.

## Performance Notes

Most work is network I/O. The script uses thread pools to fetch Zephyr data,
download files, and upload data to Qase.

Attachment listing can be the slowest part on some Zephyr servers. This is
normal when the server takes time to answer small attachment-list requests. The
script uses shorter timeouts for those calls so a slow list endpoint does not
block the entire run for too long.

If a run feels slow, check the newest file under `logs/`. The logs include suite
ids, testcase ids, attachment counts, and timing for many Zephyr calls.

## Defaults And Advanced Options

The example config is intentionally small. Most behavior uses built-in defaults.

You usually do not need a `migration` block or a `runs` block in `config.json`.
Only add advanced options when debugging a specific Zephyr server or tuning a
large import.

Useful advanced options include:

- `runs.zephyr_run_group_by`: Default groups runs by cycle/phase. Use `release`
  if you want one Qase run per Zephyr release.
- `runs.page_size`: Page size for execution fetching.
- `runs.qase_parallel_run_groups`: Number of Qase runs uploaded in parallel.
- `runs.log_zephyr_executions`: Logs raw execution JSON for debugging.
- `migration.log_zephyr_case_samples_total`: Logs sample case JSON.
- `migration.fetch_zephyr_detail_for_steps`: Fetches testcase detail before case
  import. Default is on.
- `migration.fetch_zephyr_testcase_teststep`: Fetches manual steps from
  `/testcase/{id}/teststep`. Default is on.

Leave these out unless you know why you need them.

## Troubleshooting

If authentication fails, verify the Qase token, Zephyr token, and host values.
For Zephyr, the host must be the server root, not the UI path.

If no projects are imported, check `projects.import`. Project names must match
Zephyr project names exactly unless the list is empty.

If users are not matched, check `users.default`. The script will use that Qase
user id for unmapped Zephyr authors.

If attachments are missing, check the logs for attachment-list warnings,
skipped files over 32 MiB, and Zephyr `attachmentCount` messages.

If steps are missing, check whether the log contains the testcase teststep
prefetch message. The script expects Zephyr to return steps from
`/testcase/{id}/teststep`.

If result attachments are missing, confirm the execution rows report
`attachmentCount > 0`. The script avoids attachment calls for executions that
say they have no files.

## Product Scope

This repository is for **Zephyr Enterprise to Qase** migrations.

It is not a general Zephyr migrator. Zephyr Squad and Zephyr Scale require
different source integrations. The Qase destination code can be reused, but the
Zephyr-facing API client, repository, and entity importers would need to be
implemented separately.
