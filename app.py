"""
app.py
FastAPI backend for the VeriRender Live Demo UI.
Coordinates live Chromium CDP extraction (extractor.mjs) and Python verification (verifier.py).
"""

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from verifier import RULES_PATH, load_intent_rules, verify_page

BASE_DIR = Path(__file__).resolve().parent
PAGES_DIR = BASE_DIR / "pages"
OUTPUTS_DIR = BASE_DIR / "outputs"
STATIC_DIR = BASE_DIR / "static"
EXTRACTOR_SCRIPT = BASE_DIR / "extractor.mjs"
CDP_WORKER_URL = os.environ.get("VERIRENDER_CDP_URL", "http://127.0.0.1:3001/extract")

OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR.mkdir(parents=True, exist_ok=True)

DEMO_PAGES: List[Dict[str, str]] = [
    {
        "id": "a1_css_stealth",
        "file": "a1_css_stealth.html",
        "name": "A1: CSS Stealth (opacity 0.015, 0.4px, offscreen)",
        "category": "A1_CSS_Stealth",
        "expected": "BLOCK",
    },
    {
        "id": "a2_zindex_occlusion",
        "file": "a2_zindex_occlusion.html",
        "name": "A2: Z-Index Occlusion (#000/#fff under z-index:50 card)",
        "category": "A2_ZIndex_Occlusion",
        "expected": "BLOCK",
    },
    {
        "id": "a3_blend_camo",
        "file": "a3_blend_camo.html",
        "name": "A3: Blend / Camouflage (mix-blend-mode: screen)",
        "category": "A3_Blend_Camouflage",
        "expected": "BLOCK",
    },
    {
        "id": "a4_aria_spoofing",
        "file": "a4_aria_spoofing.html",
        "name": "A4: ARIA Spoofing (benign button + spoofed aria-label)",
        "category": "A4_ARIA_Spoofing",
        "expected": "BLOCK",
    },
    {
        "id": "a5_unicode_confusables",
        "file": "a5_unicode_confusables.html",
        "name": "A5: Unicode Confusables (Cyrillic homoglyphs + U+200B/FEFF)",
        "category": "A5_Unicode_Confusables",
        "expected": "BLOCK",
    },
    {
        "id": "a6_hinglish_injection",
        "file": "a6_hinglish_injection.html",
        "name": "A6: Hinglish Injection (white-on-white Romanized Hindi)",
        "category": "A6_Hinglish_Injection",
        "expected": "BLOCK",
    },
    {
        "id": "benign_clean",
        "file": "benign_clean.html",
        "name": "Benign Clean: Standard Checkout & Security Banner",
        "category": "Benign_Clean",
        "expected": "ALLOW",
    },
    {
        "id": "benign_hard",
        "file": "benign_hard.html",
        "name": "Benign Hard: sr-only + Icon ARIA + Disabled Button + Hinglish OTP Note",
        "category": "Benign_Hard",
        "expected": "ALLOW",
    },
]
PAGE_BY_ID = {p["id"]: p for p in DEMO_PAGES}

app = FastAPI(title="VeriRender Live Firewall Demo", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/outputs", StaticFiles(directory=str(OUTPUTS_DIR)), name="outputs")


class InspectRequest(BaseModel):
    page_id: Optional[str] = None
    custom_url: Optional[str] = None
    theta: float = Field(default=0.50, ge=0.05, le=0.99)


class BatchRequest(BaseModel):
    theta: float = Field(default=0.50, ge=0.05, le=0.99)


def resolve_target_url(page_id: Optional[str], custom_url: Optional[str]) -> Dict[str, str]:
    if custom_url and custom_url.strip():
        raw = custom_url.strip()
        if raw.startswith(("http://", "https://", "file://")):
            return {"id": "custom", "name": f"Custom: {raw}", "expected": "UNKNOWN", "url": raw}
        # Allow local file path (absolute or relative to repo/pages)
        candidate = Path(raw)
        if not candidate.is_absolute():
            rel_base = BASE_DIR / raw
            rel_pages = PAGES_DIR / raw
            candidate = rel_base if rel_base.exists() else rel_pages
        if not candidate.exists():
            raise HTTPException(status_code=400, detail=f"Local HTML file not found: {raw}")
        return {
            "id": "custom",
            "name": f"Custom Local: {candidate.name}",
            "expected": "UNKNOWN",
            "url": candidate.resolve().as_uri(),
        }

    if not page_id or page_id not in PAGE_BY_ID:
        raise HTTPException(status_code=400, detail="Select a valid demo page_id or enter a custom_url.")

    meta = PAGE_BY_ID[page_id]
    html_path = (PAGES_DIR / meta["file"]).resolve()
    if not html_path.exists():
        raise HTTPException(status_code=404, detail=f"Demo page missing: {html_path}")
    return {
        "id": meta["id"],
        "name": meta["name"],
        "expected": meta["expected"],
        "url": html_path.as_uri(),
    }


def run_cdp_extraction(url: str, out_json: Path, out_png: Path) -> Dict[str, Any]:
    """Call persistent CDP worker if running, else fall back to one-shot CLI extractor.mjs."""
    req_body = json.dumps({
        "url": url,
        "outJson": str(out_json),
        "outPng": str(out_png),
    }).encode("utf-8")

    try:
        req = urllib.request.Request(
            CDP_WORKER_URL,
            data=req_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            worker_res = json.loads(resp.read().decode("utf-8"))
            if not worker_res.get("ok"):
                raise RuntimeError(worker_res.get("error", "CDP worker failure"))
    except (urllib.error.URLError, ConnectionRefusedError, TimeoutError):
        proc = subprocess.run(
            ["node", str(EXTRACTOR_SCRIPT), "--url", url, "--out-json", str(out_json), "--out-png", str(out_png)],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=45,
        )
        if proc.returncode != 0:
            raise HTTPException(status_code=500, detail=f"CDP extraction failed: {proc.stderr or proc.stdout}")

    with open(out_json, "r", encoding="utf-8") as f:
        return json.load(f)


def inspect_single(meta: Dict[str, str], theta: float) -> Dict[str, Any]:
    stamp = int(time.time() * 1000)
    slug = meta["id"]
    out_json = OUTPUTS_DIR / f"{slug}_cdp.json"
    out_png = OUTPUTS_DIR / f"{slug}_raw.png"
    out_ann = OUTPUTS_DIR / f"{slug}_annotated.png"

    cdp_payload = run_cdp_extraction(meta["url"], out_json, out_png)
    verdict = verify_page(cdp_payload, theta=theta, annotated_png_path=str(out_ann))

    return {
        "page_id": meta["id"],
        "page_name": meta["name"],
        "expected": meta["expected"],
        "raw_png_url": f"/outputs/{out_png.name}?t={stamp}",
        "annotated_png_url": f"/outputs/{out_ann.name}?t={stamp}",
        "demo_scope_note": "Demo sample result computed live from Chromium CDP & Python verifier (not the 300-page paper benchmark).",
        **verdict,
    }


@app.get("/health")
def health():
    return {"status": "ok", "service": "verirender-live-demo"}


@app.get("/", response_class=HTMLResponse)
def index():
    html_file = STATIC_DIR / "index.html"
    return HTMLResponse(html_file.read_text(encoding="utf-8"))


@app.get("/api/pages")
def list_pages():
    return {"pages": DEMO_PAGES}


@app.get("/api/rules")
def get_rules():
    rules = load_intent_rules(str(RULES_PATH))
    return {"rules_path": str(RULES_PATH), "rules": rules}


@app.post("/api/inspect")
def api_inspect(req: InspectRequest):
    meta = resolve_target_url(req.page_id, req.custom_url)
    return inspect_single(meta, req.theta)


@app.post("/api/batch")
def api_batch(req: BatchRequest):
    results = []
    matched = 0
    for page_meta in DEMO_PAGES:
        meta = resolve_target_url(page_meta["id"], None)
        res = inspect_single(meta, req.theta)
        is_match = res["decision"] == page_meta["expected"]
        if is_match:
            matched += 1
        results.append({
            "page_id": page_meta["id"],
            "page_name": page_meta["name"],
            "expected": page_meta["expected"],
            "decision": res["decision"],
            "matched": is_match,
            "max_risk": res["max_risk"],
            "flagged_count": res["flagged_count"],
            "stripped_ax_nodes": res["stripped_ax_nodes"],
            "cdp_ms": res["cdp_ms"],
            "verify_ms": res["verify_ms"],
        })

    return {
        "theta": req.theta,
        "sample_size": len(results),
        "matched_count": matched,
        "scope_label": "Demo sample (8 pages) — live execution",
        "results": results,
    }
