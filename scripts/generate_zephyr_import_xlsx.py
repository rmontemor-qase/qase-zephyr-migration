#!/usr/bin/env python3
"""Generate Zephyr Enterprise test case import .xlsx (400 cases, multi-row steps).

Columns **A–G** only, matching a minimal Excel map:

  A Folder, B Name, C Test Step, D Expected Result, E Alt Id, F TestData, G Priority

Use discriminator **By testcase name change**; repeat **Name** (and folder / alt id /
testdata / priority) on every step row so Zephyr does not treat step rows as new
cases or drop mapped fields.

**Folder (A):** map as hierarchy column when using “Import with hierarchy”, or
leave unmapped.

Starting row in the import map should skip this header row (usually **2**).
"""

import random
from pathlib import Path
from typing import Optional, Tuple

from openpyxl import Workbook

random.seed(20260327)

HEADERS = [
    "Folder",
    "Name",
    "Test Step",
    "Expected Result",
    "Alt Id",
    "TestData",
    "Priority",
]

COL = {h: i + 1 for i, h in enumerate(HEADERS)}

PRIORITIES = ("High", "Medium", "Low")

FOLDER_TEMPLATES = [
    ("Authentication", "Login", "Valid"),
    ("Authentication", "Login", "Invalid"),
    ("Authentication", "SSO", None),
    ("API", "REST", "CRUD"),
    ("API", "REST", "Errors"),
    ("API", "GraphQL", None),
    ("UI", "Checkout", "HappyPath"),
    ("UI", "Checkout", "EdgeCases"),
    ("UI", "Profile", None),
    ("Reporting", "Exports", None),
    ("Reporting", "Dashboards", "Widgets"),
    ("Mobile", "iOS", "Push"),
    ("Mobile", "Android", "Offline"),
    ("Integrations", "Webhooks", None),
    ("Integrations", "OAuth", "TokenRefresh"),
    ("Data", "Migration", "Validation"),
    ("Data", "ETL", None),
    ("Security", "XSS", None),
    ("Security", "CSRF", "Forms"),
    ("Performance", "Load", None),
]


def folder_path(template_idx: int) -> str:
    a, b, c = FOLDER_TEMPLATES[template_idx % len(FOLDER_TEMPLATES)]
    if c:
        return f"{a}/{b}/{c}"
    return f"{a}/{b}"


def alt_id(n: int) -> str:
    return f"ALT-{n:03d}"


def build_name(i: int) -> str:
    if i % 47 == 0:
        return (
            f"TC-{i:03d} Verify end-to-end enterprise checkout with tiered discounts, "
            f"gift cards, split payments, tax jurisdictions, and post-purchase email "
            f"receipt validation including unicode SKU handling (café, 测试) — extended"
        )
    if i % 61 == 0:
        return f"TC-{i:03d} " + "Regression — ".join(
            [f"module-{k} flow validation" for k in range(1, 9)]
        )
    return f"TC-{i:03d} Sample test case {i}"


def build_testdata(i: int) -> Optional[str]:
    if i % 37 == 0:
        return None
    return f"username=user{i}@example.com; timeout=30s"


def step_content(case_num: int, step_idx: int, total: int) -> Tuple[str, str]:
    step = (
        f"Step {step_idx}/{total}: Execute action for case {case_num} "
        f"(sub-step {step_idx})."
    )
    expected = (
        f"System responds OK; state consistent after step {step_idx}. "
        f"Verify UI message or API status 2xx."
    )
    if case_num % 53 == 0:
        step += ' Special chars in step: & < > "quotes" € line2\nnext line.'
    if case_num % 59 == 0:
        expected += " Unicode check: naïve, 北京."
    return step, expected


def main() -> Path:
    out = Path(__file__).resolve().parent.parent / "zephyr_import_400.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Zephyr Import"

    for c, h in enumerate(HEADERS, start=1):
        ws.cell(row=1, column=c, value=h)

    row = 2
    for i in range(1, 401):
        n_steps = random.randint(2, 5)
        folder = folder_path(i - 1)
        name = build_name(i)
        alt = alt_id(i)
        td = build_testdata(i)
        pri = PRIORITIES[i % 3]

        for s in range(1, n_steps + 1):
            step, exp = step_content(i, s, n_steps)
            ws.cell(row=row, column=COL["Folder"], value=folder)
            ws.cell(row=row, column=COL["Name"], value=name)
            ws.cell(row=row, column=COL["Alt Id"], value=alt)
            ws.cell(row=row, column=COL["TestData"], value=td)
            ws.cell(row=row, column=COL["Priority"], value=pri)
            ws.cell(row=row, column=COL["Test Step"], value=step)
            ws.cell(row=row, column=COL["Expected Result"], value=exp)
            row += 1

    wb.save(out)
    return out


if __name__ == "__main__":
    path = main()
    print(path)
