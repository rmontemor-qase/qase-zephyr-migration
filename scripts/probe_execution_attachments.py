"""Probe Zephyr Enterprise attachment endpoints for result files.

Reads credentials from ``config.json``, advancesearches executions for each release named in
``projects.import``, picks one execution that Zephyr's own ``attachmentCount`` says has files,
and then hits a broad menu of attachment endpoints (v3 and legacy, every plausible ``itemType``
casing, plus several per-id URL shapes) to see which one — if any — actually returns rows.

Run from the repo root:

    python3 scripts/probe_execution_attachments.py

No config mutation, no uploads. Output is a plain text report you can paste back.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

import requests

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config.json")


def _load_cfg() -> dict:
    with open(os.path.abspath(CONFIG_PATH), "r", encoding="utf-8") as f:
        return json.load(f)


def _normalize_base(url: str) -> str:
    u = (url or "").strip().rstrip("/")
    lower = u.lower()
    for suffix in ("/flex/html5/index.html", "/flex/html5/", "/flex/html5"):
        if lower.endswith(suffix):
            u = u[: -len(suffix)].rstrip("/")
            break
    if not u.endswith("/"):
        u += "/"
    return u


class Client:
    def __init__(self, base_url: str, token: str) -> None:
        self.base = _normalize_base(base_url)
        self.legacy = self.base + "flex/services/rest/latest/"
        self.v3 = self.base + "flex/services/rest/v3/"
        self.headers = {
            "Authorization": "Bearer " + (token or ""),
            "Content-Type": "application/json",
            "Accept": "application/json, */*",
        }
        self.timeout = (15, 45)

    def get(self, url: str) -> Tuple[int, Any]:
        try:
            r = requests.get(url, headers=self.headers, timeout=self.timeout)
        except requests.exceptions.RequestException as e:
            return -1, f"REQUEST_ERROR: {e}"
        status = r.status_code
        if not (r.content or b"").strip():
            return status, None
        try:
            return status, r.json()
        except ValueError:
            return status, (r.text or "")[:400]


def _flatten_advancesearch(raw: Any) -> List[dict]:
    if raw is None:
        return []
    if isinstance(raw, list):
        if raw and isinstance(raw[0], dict) and "results" in raw[0]:
            out: List[dict] = []
            for chunk in raw:
                out.extend([r for r in (chunk.get("results") or []) if isinstance(r, dict)])
            return out
        return [r for r in raw if isinstance(r, dict)]
    if isinstance(raw, dict):
        for k in ("results", "data", "rows", "entities"):
            v = raw.get(k)
            if isinstance(v, list):
                return [r for r in v if isinstance(r, dict)]
    return []


def _execution_reported_count(ex: dict) -> int:
    best = 0
    for src in (ex, ex.get("lastTestResult") or {}, ex.get("testResult") or {}):
        if not isinstance(src, dict):
            continue
        for key in ("attachmentCount", "attachmentsCount", "attachment_count"):
            try:
                n = int(src.get(key) or 0)
            except (TypeError, ValueError):
                continue
            if n > best:
                best = n
    return best


def _collect_ids(ex: dict) -> Dict[str, int]:
    """Every numeric id we can pull from an execution row, so we can probe each."""
    ids: Dict[str, int] = {}

    def put(label: str, val: Any) -> None:
        try:
            iv = int(val)
        except (TypeError, ValueError):
            return
        if iv > 0 and label not in ids:
            ids[label] = iv

    put("execution.id", ex.get("id"))
    put("releaseTestScheduleId", ex.get("releaseTestScheduleId"))
    put("testerId", ex.get("testerId"))
    put("cyclePhaseId", ex.get("cyclePhaseId"))

    tcr = ex.get("tcrTreeTestcase") if isinstance(ex.get("tcrTreeTestcase"), dict) else {}
    put("tcrTreeTestcase.id", tcr.get("id"))
    tc = tcr.get("testcase") if isinstance(tcr.get("testcase"), dict) else {}
    put("tcrTreeTestcase.testcase.id", tc.get("id"))
    put("tcrTreeTestcase.testcase.testcaseId", tc.get("testcaseId"))

    ltr = ex.get("lastTestResult") if isinstance(ex.get("lastTestResult"), dict) else {}
    put("lastTestResult.id", ltr.get("id"))
    put("lastTestResult.releaseTestScheduleId", ltr.get("releaseTestScheduleId"))

    tr = ex.get("testResult") if isinstance(ex.get("testResult"), dict) else {}
    put("testResult.id", tr.get("id"))

    return ids


ITEM_TYPES = (
    "execution", "EXECUTION",
    "releaseTestSchedule", "release_test_schedule", "releasetestschedule",
    "ReleaseTestSchedule", "RELEASE_TEST_SCHEDULE",
    "testResult", "testresult", "test_result", "TestResult", "TEST_RESULT",
    "testcase", "TESTCASE",
    "schedule", "SCHEDULE",
    "phase", "cyclephase", "cyclePhase",
)


def probe_attachments_for_ids(client: Client, ids: Dict[str, int]) -> List[str]:
    """Hit v3 + legacy attachment endpoints for every (id, itemType) combo and report hits."""
    findings: List[str] = []

    def record(tag: str, url: str, status: int, payload: Any) -> None:
        rows = 0
        if isinstance(payload, list):
            rows = len(payload)
        elif isinstance(payload, dict):
            for key in ("attachments", "data", "results", "items", "genericAttachments",
                         "attachmentList", "rows", "values"):
                v = payload.get(key)
                if isinstance(v, list):
                    rows = len(v)
                    break
        mark = "HIT " if status == 200 and rows > 0 else ("ok  " if status == 200 else "----")
        findings.append(f"  {mark} status={status:>4}  rows={rows:<3}  {tag}  {url}")

    for label, iid in ids.items():
        for it in ITEM_TYPES:
            url = f"{client.v3}attachment?itemid={iid}&type={urllib.parse.quote(it)}"
            status, payload = client.get(url)
            record(f"v3       id={label}({iid}) type={it}", url, status, payload)

        for it in ITEM_TYPES:
            for shape in (
                f"attachment/list?itemId={iid}&itemType={urllib.parse.quote(it)}",
                f"attachment/list?itemType={urllib.parse.quote(it)}&itemId={iid}",
            ):
                url = client.legacy + shape
                status, payload = client.get(url)
                record(f"legacy   id={label}({iid}) type={it}", url, status, payload)

        for shape in (
            f"execution/{iid}",
            f"execution/{iid}/attachment",
            f"execution/{iid}/attachments",
            f"testresult/{iid}",
            f"testresult/{iid}/attachment",
            f"testresult/{iid}/attachments",
            f"testresult/getlist/{iid}",
            f"releaseTestSchedule/{iid}",
            f"releaseTestSchedule/{iid}/attachment",
        ):
            url = client.legacy + shape
            status, payload = client.get(url)
            record(f"entity   id={label}({iid})", url, status, payload)

    return findings


def main() -> int:
    cfg = _load_cfg()
    ze = cfg.get("zephyr_enterprise", {}).get("api", {})
    token = ze.get("token")
    host = ze.get("host")
    if not host or not token:
        print("zephyr_enterprise.api.host / token missing in config.json", file=sys.stderr)
        return 2

    client = Client(host, token)
    print(f"Zephyr base: {client.base}")

    projects_raw = client.get(client.legacy + "project/lite")
    if projects_raw[0] != 200 or not isinstance(projects_raw[1], (list, dict)):
        print(f"Failed to list projects: status={projects_raw[0]} body={projects_raw[1]!r}")
        return 2
    projects = projects_raw[1] if isinstance(projects_raw[1], list) else projects_raw[1].get("results") or []
    wanted_names = set(cfg.get("projects", {}).get("import") or [])
    targets = [p for p in projects if isinstance(p, dict) and (p.get("name") in wanted_names)]
    if not targets:
        print(f"No projects in config matched server names. Server returned: {[p.get('name') for p in projects if isinstance(p, dict)]}")
        targets = [p for p in projects if isinstance(p, dict)][:1]

    for p in targets:
        pname = p.get("name")
        pid = p.get("id")
        print(f"\n=== Project {pname!r} (id={pid}) ===")
        rel_status, releases_raw = client.get(client.legacy + f"release/project/{pid}")
        releases = releases_raw if isinstance(releases_raw, list) else (
            releases_raw.get("results") if isinstance(releases_raw, dict) else []
        ) or []
        for rel in releases:
            if not isinstance(rel, dict):
                continue
            rname = rel.get("name")
            rid = rel.get("id")
            print(f"\n--- Release {rname!r} (id={rid}) ---")

            # Match src/repository/zephyr_enterprise/api.py::search_executions_advancesearch —
            # Zephyr often returns 0 rows when ``&word=*`` is appended, so try plain first, then
            # fall back to the ``zql=false&word=*`` shape only if needed.
            ex_url = client.legacy + f"advancesearch?entitytype=execution&releaseid={rid}&firstresult=0&maxresults=100"
            status, raw = client.get(ex_url)
            rows = _flatten_advancesearch(raw) if status == 200 else []
            if status == 200 and not rows:
                ex_url_alt = ex_url + "&zql=false&word=*"
                status, raw = client.get(ex_url_alt)
                rows = _flatten_advancesearch(raw) if status == 200 else []
                print(f"  advancesearch: status={status}, rows={len(rows)} (fallback zql=false&word=*)")
            else:
                print(f"  advancesearch: status={status}, rows={len(rows)}")

            if not rows:
                continue

            enriched = [(r, _execution_reported_count(r)) for r in rows]
            total = sum(c for _, c in enriched)
            with_count = [r for r, c in enriched if c > 0]
            print(f"  reported attachmentCount: total={total}, executions with count>0: {len(with_count)}")

            target = with_count[0] if with_count else enriched[0][0]
            ids = _collect_ids(target)
            rc = _execution_reported_count(target)
            print(f"  picked execution: id={target.get('id')} reported={rc} ids_to_probe={ids}")

            findings = probe_attachments_for_ids(client, ids)
            hits = [ln for ln in findings if ln.lstrip().startswith("HIT")]
            print(f"  probed {len(findings)} endpoint(s); {len(hits)} hit(s)")
            for ln in hits:
                print(ln)
            if not hits:
                print("  --- full probe log (truncated 60 lines) ---")
                for ln in findings[:60]:
                    print(ln)

    return 0


if __name__ == "__main__":
    sys.exit(main())
