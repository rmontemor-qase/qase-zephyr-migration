# Zephyr Enterprise → Qase migration

Python tool to migrate test data from **Zephyr Enterprise** into **Qase** using the [Qase API](https://qase.io/api/v1/) and Zephyr Enterprise REST API.

Migrated entities depend on what the Zephyr API exposes and what this project implements (projects, users, suites, cases, milestones, configurations, shared steps, custom fields, etc.). See [docs/zephyr_enterprise.md](docs/zephyr_enterprise.md) for configuration.

## Setup

```bash
pip install -r requirements.txt
```

Copy `examples/zephyr_enterprise.config.json`, fill in Qase and Zephyr credentials, then run:

```bash
python start.py path/to/your.config.json
```

If no path is given, the tool uses `QASE_CONFIG_FILE`, `MIGRATION_CONFIG`, or `./config.json`. If the file is missing, an interactive Zephyr + Qase wizard runs and writes `config.json`.

## Documentation

- [Zephyr Enterprise configuration](docs/zephyr_enterprise.md)
