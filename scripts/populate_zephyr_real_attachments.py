#!/usr/bin/env python3
"""Populate Zephyr Enterprise test cases with REAL (downloadable) attachments.

Unlike the metadata-only records `populate_zephyr_test_data.py` creates, these have
actual bytes so the migrator's full transfer path is exercised:
  Zephyr list -> Zephyr download (action=download) -> upload to Qase.

How it works (reverse-engineered against ZE 8.6 in the local `zephyr` Docker
container — see CLAUDE.md "Zephyr WRITE API"):
  1. POST /flex/services/rest/latest/attachment (JSON) creates the attachment
     RECORD and returns {id, refId}. (tempPath must be non-null or it 500s.)
  2. The actual file bytes are NOT uploadable over the REST API, so we place them
     directly in the container's permanent store at:
         zephyrdata/attachment/testcase/seq-{SEQ}/{tcId}/{attachmentId}
     where SEQ = str(tcId) right-padded with '0' to >=4 chars (872->8720, 1159->1159).
  3. Download via /flex/download?action=download&fileId={refId} then returns the bytes.

Requires Docker access to the Zephyr container (default name `zephyr`).

Run:  venv/bin/python scripts/populate_zephyr_real_attachments.py
Env:  STRESS_REAL_ATTACH (total attachments, default 100)
      STRESS_PROJECT_ID (default 7 = Migration Stress Test)
      STRESS_ZEPHYR_CONTAINER (default 'zephyr')
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import zlib

import requests

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from src.support.config_manager import ConfigManager  # noqa: E402

CONTAINER = os.environ.get("STRESS_ZEPHYR_CONTAINER", "zephyr")
STORE = "/usr/local/zephyr/zephyrdata/attachment/testcase"
STAGE = "/tmp/zreal/testcase"  # local host staging tree, mirrors STORE layout

# --- real file generators (stdlib only, no Pillow) ---
def _png(w: int, h: int, seed: int) -> bytes:
    """A genuinely valid 8-bit RGB PNG with a deterministic gradient/pattern."""
    def chunk(typ: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + typ + data
                + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF))
    raw = bytearray()
    for y in range(h):
        raw.append(0)  # filter type 0 (None) per scanline
        for x in range(w):
            raw += bytes((
                (x + seed) & 0xFF,
                (y * 2 + seed) & 0xFF,
                ((x * y) >> 3 ^ seed) & 0xFF,
            ))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)  # RGB, 8-bit
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + chunk(b"IEND", b""))


def _bmp(w: int, h: int, seed: int) -> bytes:
    """A valid uncompressed 24-bit BMP (larger, good for transfer-size variety)."""
    row_raw = w * 3
    pad = (4 - row_raw % 4) % 4
    rows = bytearray()
    for y in range(h - 1, -1, -1):  # BMP rows are bottom-up
        for x in range(w):
            rows += bytes(((x * y + seed) & 0xFF, (y + seed) & 0xFF, (x + seed) & 0xFF))  # BGR
        rows += b"\x00" * pad
    pixels = bytes(rows)
    dib = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, len(pixels), 2835, 2835, 0, 0)
    offset = 14 + 40
    fhdr = b"BM" + struct.pack("<IHHI", offset + len(pixels), 0, 0, offset)
    return fhdr + dib + pixels


def _text(size: int, label: str) -> bytes:
    return (f"{label}\n".encode() + (f"{label} line — lorem ipsum dolor sit amet. ".encode()
            * (size // 48 + 1)))[:size]


def _pdf(label: str) -> bytes:
    """A minimal but structurally-valid single-page PDF."""
    body = (f"BT /F1 18 Tf 72 720 Td ({label}) Tj ET").encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(body)).encode() + b" >>\nstream\n" + body + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, start=1):
        offsets.append(len(out))
        out += str(i).encode() + b" 0 obj\n" + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 " + str(len(objs) + 1).encode() + b"\n0000000000 65535 f \n"
    for off in offsets:
        out += ("%010d 00000 n \n" % off).encode()
    out += (b"trailer\n<< /Size " + str(len(objs) + 1).encode() + b" /Root 1 0 R >>\nstartxref\n"
            + str(xref).encode() + b"\n%%EOF")
    return bytes(out)


# (name, contentType, generator) — real files: REAL images (PNG/BMP), valid PDF, text/csv/log.
KINDS = [
    ("screenshot.png", "image/png", lambda i: _png(160, 120, i)),
    ("diagram.png", "image/png", lambda i: _png(240, 180, i * 7 + 3)),
    ("photo.bmp", "image/bmp", lambda i: _bmp(200, 150, i * 5 + 11)),
    ("report.pdf", "application/pdf", lambda i: _pdf(f"Migration report #{i}")),
    ("results.csv", "text/csv", lambda i: _text(8_000, f"id,name,status,run_{i}")),
    ("evidence.txt", "text/plain", lambda i: _text(2_000, f"evidence {i}")),
    ("trace.log", "text/plain", lambda i: _text(60_000, f"trace {i}")),
]


def _norm(base: str) -> str:
    b = (base or "").strip().rstrip("/")
    for suf in ("/flex/html5/index.html", "/flex/html5/", "/flex/html5"):
        if b.lower().endswith(suf):
            return b[: -len(suf)].rstrip("/")
    return b


def seq_for(tc_id: int) -> str:
    s = str(int(tc_id))
    return s if len(s) >= 4 else s + "0" * (4 - len(s))


def make_bytes(kind, idx: int) -> bytes:
    return kind[2](idx)


def docker(*args: str, input_bytes: bytes = None):
    return subprocess.run(["docker", *args], input=input_bytes, capture_output=True, check=True)


def main():
    cfg = ConfigManager(config_file=os.path.join(HERE, "config.json"))
    cfg.load_config()
    base = _norm(cfg.get("zephyr_enterprise.api.host")) + "/flex/services/rest/latest/"
    dl_base = _norm(cfg.get("zephyr_enterprise.api.host"))
    token = cfg.get("zephyr_enterprise.api.token")
    h = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}

    total = int(os.environ.get("STRESS_REAL_ATTACH", "100"))
    project_id = int(os.environ.get("STRESS_PROJECT_ID", "7"))

    # Collect testcase ids by walking the project's release phase tree.
    rel = requests.get(f"{base}release/project/{project_id}", headers=h, timeout=60).json()
    release_id = (rel[0] if isinstance(rel, list) else rel)["id"]
    tree = requests.get(f"{base}testcasetree/phases/{release_id}", headers=h, timeout=60).json()
    node_ids = []

    def walk(n):
        if isinstance(n, dict):
            if n.get("id"):
                node_ids.append(int(n["id"]))
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for x in n:
                walk(x)

    walk(tree)
    tc_ids = []
    seen = set()
    for nid in sorted(set(node_ids)):
        d = requests.get(f"{base}testcase/tree/{nid}?offset=0&pagesize=1000", headers=h, timeout=60).json()
        rows = d if isinstance(d, list) else d.get("results", d.get("data", []))
        for r in rows:
            if not isinstance(r, dict):
                continue
            tc = r.get("testcase") or {}
            tcid = tc.get("id") if isinstance(tc, dict) else None
            tcid = tcid if tcid is not None else r.get("id")
            if tcid is not None and int(tcid) not in seen:
                seen.add(int(tcid))
                tc_ids.append(int(tcid))
    if not tc_ids:
        sys.exit(f"no testcases found in project {project_id}")
    print(f"project {project_id} release {release_id}: {len(tc_ids)} testcase(s); creating {total} real attachment(s)")

    # Fresh local staging tree.
    if os.path.isdir("/tmp/zreal"):
        shutil.rmtree("/tmp/zreal")
    placed = []  # (refId, rel_path_for_verify)
    made = 0
    for i in range(total):
        tc = tc_ids[i % len(tc_ids)]
        kind = KINDS[i % len(KINDS)]
        name = f"real_{i:04d}_{kind[0]}"
        body = {"itemId": tc, "itemType": "testcase", "name": name,
                "contentType": kind[1], "tempPath": name}
        try:
            resp = requests.post(f"{base}attachment?type=testcase&itemId={tc}", headers=h,
                                 data=json.dumps(body), timeout=60)
            resp.raise_for_status()
            rec = resp.json()
        except Exception as e:
            print(f"  create record failed (tc {tc}, #{i}): {e}")
            continue
        aid, refid = rec.get("id"), rec.get("refId")
        if aid is None:
            print(f"  no attachment id for tc {tc} #{i}")
            continue
        d = os.path.join(STAGE, f"seq-{seq_for(tc)}", str(tc))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, str(aid)), "wb") as f:
            f.write(make_bytes(kind, i))
        placed.append((refid, tc, aid))
        made += 1
        if made % 25 == 0:
            print(f"  ... {made}/{total} records created + staged")

    if not placed:
        sys.exit("nothing staged")

    # Copy the whole staged tree into the container in one shot, then fix perms.
    print(f"copying {made} file(s) into container {CONTAINER}...")
    docker("cp", f"{STAGE}/.", f"{CONTAINER}:{STORE}/")
    docker("exec", CONTAINER, "sh", "-c", f"chmod -R u+rw,g+r {STORE} 2>/dev/null; true")

    # Verify a sample actually downloads.
    ok = 0
    for refid, tc, aid in placed[:5]:
        r = requests.get(f"{dl_base}/flex/download?action=download&fileId={refid}", headers={"Authorization": "Bearer " + token}, timeout=60)
        if r.status_code == 200 and r.content:
            ok += 1
    print(f"verify: {ok}/5 sample attachments download OK ({len(r.content) if 'r' in dir() else 0} bytes last)")
    print(f"DONE: {made} REAL attachment(s) on project {project_id} (download via action=download)")


if __name__ == "__main__":
    main()
