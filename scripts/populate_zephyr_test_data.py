#!/usr/bin/env python3
"""Populate the Zephyr Enterprise sandbox with varied test data for migration testing.

Reverse-engineered against the local Zephyr Enterprise instance. Reads the same
config.json the migrator uses (zephyr_enterprise.api.host / token).

Currently builds (reliably-cracked endpoints):
  * a dedicated project + release + repository root
  * a DEEP nested folder hierarchy (configurable depth/breadth)
  * SCALE: many test cases spread across folders
  * CONTENT VARIETY per case: HTML/rich text, tables, unicode, special chars,
    very long text, empty/plain; varied priority; custom-field VALUES on the
    existing all-project text field.

Run:  venv/bin/python scripts/populate_zephyr_test_data.py
Env overrides: STRESS_PROJECT_ID (reuse a project), STRESS_CASES (total cases).
"""
import json
import os
import sys

import requests

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from src.support.config_manager import ConfigManager  # noqa: E402


def _norm(base: str) -> str:
    b = (base or "").strip().rstrip("/")
    for suf in ("/flex/html5/index.html", "/flex/html5/", "/flex/html5"):
        if b.lower().endswith(suf):
            b = b[: -len(suf)].rstrip("/")
            break
    return b


class Zephyr:
    def __init__(self, base, token):
        self.base = _norm(base) + "/flex/services/rest/latest/"
        self.h = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}

    def _req(self, method, path, body=None):
        r = requests.request(method, self.base + path, headers=self.h,
                             data=json.dumps(body) if body is not None else None, timeout=60)
        if r.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
        return r.json() if (r.content or b"").strip() else {}

    def get(self, p): return self._req("GET", p)
    def post(self, p, b): return self._req("POST", p, b)

    # --- creates (reverse-engineered) ---
    def create_project(self, name, description="", start=1781600000000):
        self.post("project", {"name": name, "description": description,
                              "startDate": start, "status": "1"})
        # create response shape varies; look the project up by name
        rows = self.get("project")
        rows = rows if isinstance(rows, list) else rows.get("results", [])
        for p in rows:
            if isinstance(p, dict) and p.get("name") == name:
                return p["id"]
        raise RuntimeError(f"project {name!r} not found after create")

    def create_release(self, project_id, name, start=1781600000000):
        return self.post("release", {"name": name, "description": "", "startDate": start,
                                     "projectId": project_id, "status": 0})

    def create_folder(self, name, release_id, parent_id=None, description=""):
        body = {"name": name, "type": "Phase", "description": description, "releaseId": release_id}
        if parent_id is not None:
            body["parentId"] = parent_id
        return self.post("testcasetree", body)

    def create_case(self, tree_id, name, description="", priority=2, custom=None):
        tc = {"name": name, "description": description, "priority": priority}
        if custom:
            tc["customProperties"] = custom
        return self.post("testcase", {"tcrCatalogTreeId": tree_id, "testcase": tc})

    def create_cycle(self, release_id, name, start=1781600000000, end=1789600000000):
        return self.post("cycle", {"name": name, "startDate": start, "endDate": end,
                                   "status": 0, "releaseId": release_id})

    def create_phase(self, cycle_id, folder_tree_id, name, start=1781600000000, end=1789600000000):
        # Creating a phase from a repository folder auto-schedules executions for its cases.
        return self.post(f"cycle/{cycle_id}/phase", {"name": name, "tcrCatalogTreeId": folder_tree_id,
                         "cycleId": cycle_id, "startDate": start, "endDate": end, "freeForm": False})

    def phase_executions(self, cycle_id, phase_id):
        d = self.get(f"execution?cycleId={cycle_id}&cyclePhaseId={phase_id}")
        return d if isinstance(d, list) else d.get("results", [])

    # --- attachments (reverse-engineered) ---
    # NB: this ZE 8.6 REST endpoint only LINKS an attachment record; the file
    # BYTES must already live in the server's temp-upload dir (referenced by
    # ``tempPath``). The bytes-upload servlet was not crack-able over the REST
    # API, so these are METADATA-ONLY records: they exercise the migrator's
    # attachment LISTING + per-attachment iteration + the download path, but the
    # download returns HTTP 500 (no bytes) — which the migrator now fast-fails
    # (``download_flex_asset``), so a broken attachment can't stall the run.
    def create_attachment(self, testcase_id, name, content_type="text/plain"):
        return self.post(
            f"attachment?type=testcase&itemId={int(testcase_id)}",
            {"itemId": int(testcase_id), "itemType": "testcase",
             "name": name, "contentType": content_type, "tempPath": name},
        )

    def all_tree_node_ids(self, release_id):
        """All phase-tree node ids under a release (root + nested folders)."""
        d = self.get(f"testcasetree/phases/{release_id}")
        ids = []
        def walk(n):
            if isinstance(n, dict):
                if n.get("id"):
                    ids.append(int(n["id"]))
                for v in n.values():
                    walk(v)
            elif isinstance(n, list):
                for x in n:
                    walk(x)
        walk(d)
        return ids

    def list_case_tc_ids(self, tree_id):
        """testcase.id values for the cases directly under one tree node."""
        d = self.get(f"testcase/tree/{tree_id}?offset=0&pagesize=1000")
        rows = d if isinstance(d, list) else d.get("results", d.get("data", []))
        out = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            tc = r.get("testcase") or {}
            tcid = tc.get("id") if isinstance(tc, dict) else None
            tcid = tcid if tcid is not None else r.get("id")
            if tcid is not None:
                out.append(int(tcid))
        return out

    def set_execution_status(self, exec_id, status):
        # Best-effort: this Zephyr accepts the PUT (200) but result-status may not persist
        # without the exact ExecutionModificationRequest schema. Executions still import
        # (as untested) regardless. Zephyr status ids: 1=pass 2=fail 3=wip 4=blocked 0=unexecuted.
        try:
            self._req("PUT", f"execution/{exec_id}", {"id": exec_id, "status": status, "notes": ""})
        except Exception:
            pass


# ---- content variety generators ----
LONG = ("Lorem ipsum dolor sit amet, consectetur adipiscing elit. " * 60).strip()
HTML_TABLE = (
    "<p>Steps to reproduce:</p><table border='1'><tr><th>Step</th><th>Expected</th></tr>"
    "<tr><td>Open app</td><td>Loads &lt;2s</td></tr><tr><td>Login</td><td>Dashboard shown</td></tr></table>"
    "<p>Note: <strong>bold</strong>, <em>italic</em>, <a href='https://qase.io'>link</a>.</p>"
)
# NB: this Zephyr instance rejects 4-byte UTF-8 (emoji/CJK) on testcase create
# (500 "Unable to create testcase"), so keep to accents/quotes/symbols.
UNICODE = "Ünïcödé café naïve — “smart quotes” ‘curly’ – symbols: <>&\"'%$#@ ©®™ £€¥"
SPECIAL = "Edge chars: line1\nline2\ttabbed  | pipe & ampersand < > {curly} [bracket]"

CONTENT = [
    ("plain", "Plain text description, nothing fancy."),
    ("html_table", HTML_TABLE),
    ("unicode", UNICODE),
    ("special", SPECIAL),
    ("long", LONG),
    ("empty", ""),
]


def main():
    cfg = ConfigManager(config_file=os.path.join(HERE, "config.json"))
    cfg.load_config()
    z = Zephyr(cfg.get("zephyr_enterprise.api.host"), cfg.get("zephyr_enterprise.api.token"))

    total_cases = int(os.environ.get("STRESS_CASES", "250"))
    name = os.environ.get("STRESS_PROJECT_NAME", "Migration Stress Test")
    # Attach-only: skip folder/case/execution creation and just add attachment
    # records to an EXISTING project (requires STRESS_PROJECT_ID). Useful for
    # adding attachment load to an already-populated stress project.
    attach_only = os.environ.get("STRESS_ATTACH_ONLY", "0") != "0"

    # Self-contained: reuse a project via STRESS_PROJECT_ID, else create a fresh one.
    env_pid = os.environ.get("STRESS_PROJECT_ID")
    if env_pid:
        project_id = int(env_pid)
        release_id = z.get(f"release/project/{project_id}")[0]["id"]
        root_id = int(os.environ.get("STRESS_ROOT_ID", "0"))
    else:
        project_id = z.create_project(name)
        # a new Zephyr project auto-creates a default release — reuse it
        rels = z.get(f"release/project/{project_id}")
        rels = rels if isinstance(rels, list) else [rels]
        rels = [r for r in rels if isinstance(r, dict) and r.get("id")]
        release_id = rels[0]["id"] if rels else z.create_release(project_id, "Release 1.0")["id"]
        root_id = z.create_folder("Test Repository", release_id)["id"]
    print(f"project_id={project_id} release_id={release_id} root_id={root_id} target={total_cases} cases"
          f"{' [ATTACH-ONLY]' if attach_only else ''}")

    # deep nested hierarchy: 3 top areas, each 2 children, each 2 grandchildren (4 levels incl root)
    folders = []
    for a in () if attach_only else ("Authentication", "Checkout", "API"):
        fa = z.create_folder(a, release_id, parent_id=root_id)["id"]
        folders.append(fa)
        for b in ("Positive", "Negative"):
            fb = z.create_folder(f"{a} / {b}", release_id, parent_id=fa)["id"]
            folders.append(fb)
            for c in ("Smoke", "Regression"):
                fc = z.create_folder(f"{a} / {b} / {c}", release_id, parent_id=fb)["id"]
                folders.append(fc)
    print(f"created {len(folders)} nested folders (4 levels deep)")

    # scale: distribute cases across the leaf folders, cycling content variety
    made = 0
    if not attach_only:
        for i in range(total_cases):
            tree = folders[i % len(folders)]
            kind, desc = CONTENT[i % len(CONTENT)]
            priority = (i % 3) + 1  # 1/2/3
            # TODO(custom-field values): customProperties / flattened zcf_* keys do NOT
            # persist on testcase create (saved as {}). Needs a separate update endpoint.
            title = f"Stress Case {i:04d} [{kind}]"
            try:
                z.create_case(tree, title, description=desc, priority=priority)
                made += 1
            except Exception as e:
                print(f"  case {i} failed: {e}")
            if made % 50 == 0 and made:
                print(f"  ... {made}/{total_cases} cases")
        print(f"cases: created {made}/{total_cases} across {len(folders)} folders in project {project_id}")

    # --- Attachments: metadata-only records to stress listing/iteration at scale ---
    # See Zephyr.create_attachment for why these have no real bytes. Walks the
    # phase tree (works whether the project was just created or reused via env).
    if os.environ.get("STRESS_ATTACH", "1") != "0":
        per_case = int(os.environ.get("STRESS_ATTACH_PER_CASE", "3"))
        kinds = [
            ("notes.txt", "text/plain"),
            ("screenshot.png", "image/png"),
            ("report.pdf", "application/pdf"),
            ("payload.json", "application/json"),
            ("results.csv", "text/csv"),
            ("trace.log", "text/plain"),
        ]
        node_ids = sorted(set(z.all_tree_node_ids(release_id)))
        att_made = 0
        seen_tc = set()
        for nid in node_ids:
            try:
                tc_ids = z.list_case_tc_ids(nid)
            except Exception as e:
                print(f"  list cases failed for node {nid}: {e}")
                continue
            for tcid in tc_ids:
                if tcid in seen_tc:
                    continue
                seen_tc.add(tcid)
                for k in range(per_case):
                    nm, ct = kinds[k % len(kinds)]
                    try:
                        z.create_attachment(tcid, f"tc{tcid}_{k:02d}_{nm}", ct)
                        att_made += 1
                    except Exception as e:
                        print(f"  attach fail tc={tcid} k={k}: {e}")
            if att_made and att_made % 100 == 0:
                print(f"  ... {att_made} attachment records")
        print(f"attachments: created {att_made} metadata record(s) "
              f"({per_case}/case) across {len(seen_tc)} case(s) — METADATA ONLY (no bytes)")

    # --- Executions: cycle -> phases (from folders) -> auto-scheduled executions -> statuses ---
    if not attach_only and os.environ.get("STRESS_EXECUTIONS", "1") != "0":
        cycle = z.create_cycle(release_id, "Sprint 1")
        cycle_id = cycle["id"]
        statuses = [1, 2, 3, 4, 0]  # pass / fail / wip / blocked / unexecuted
        phase_folders = folders[:5]  # link a handful of folders as phases
        total_exec = 0
        for n, fid in enumerate(phase_folders):
            phase = z.create_phase(cycle_id, fid, f"Phase {n + 1}")
            pid = phase["id"]
            execs = z.phase_executions(cycle_id, pid)
            for j, ex in enumerate(execs):
                exid = ex.get("id")
                if exid is not None:
                    z.set_execution_status(exid, statuses[j % len(statuses)])
                    total_exec += 1
            print(f"  phase {n + 1} (folder {fid}): {len(execs)} executions scheduled")
        print(f"executions: cycle {cycle_id}, {len(phase_folders)} phases, ~{total_exec} executions "
              f"(statuses set best-effort — verify via migration)")
    print(f"DONE: project {project_id} populated")


if __name__ == "__main__":
    main()
