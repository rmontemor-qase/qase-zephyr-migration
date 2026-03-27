# Qase Zephyr Enterprise Migration Tool

This script helps you to migrate your test cases from Zephyr Enterprise to Qase. It's written in Python 3.11 and uses [Qase API](https://qase.io/api/v1/) and [Zephyr Enterprise API](https://zephyrenterprisev3.docs.apiary.io/).

## How to use

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure

Create a new config file from the example or use template:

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

Required fields to fill:

- `qase.host` — Qase API hostname (e.g. `qase.io`)
- `qase.api_token` — Qase API token
- `qase.scim_token` (optional) — SCIM token if you use SCIM user provisioning
- `qase.ssl` — if `true`, use `https` for Qase requests
- `zephyr_enterprise.api.host` — Zephyr server root only (no `/flex/html5` UI path)
- `zephyr_enterprise.api.token` — Zephyr Enterprise API token

Or you can copy the example config file from `examples/zephyr_enterprise.config.json` and fill it with your data.

### 3. Run

```bash
python start.py
```
