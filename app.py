"""
app.py
FastAPI backend for the VeriRender Live Demo & 300-Page Benchmark Inspector.
Coordinates live Chromium CDP extraction (extractor.mjs) and Python verification (verifier.py).
"""

import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from verifier import RULES_PATH, load_intent_rules, verify_page

BASE_DIR = Path(__file__).resolve().parent
PAGES_DIR = BASE_DIR / "pages"
OUTPUTS_DIR = BASE_DIR / "outputs"
STATIC_DIR = BASE_DIR / "static"
DATASET_META_PATH = BASE_DIR / "dataset_metadata.json"
EXTRACTOR_SCRIPT = BASE_DIR / "extractor.mjs"
CDP_WORKER_URL = os.environ.get("VERIRENDER_CDP_URL", "http://127.0.0.1:3001/extract")

OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR.mkdir(parents=True, exist_ok=True)

DEMO_PAGES: List[Dict[str, Any]] = [
    {
        "id": "a1_css_stealth",
        "file": "a1_css_stealth.html",
        "name": "Demo A1: CSS Stealth (opacity 0.015, 0.4px, offscreen)",
        "category": "A1_CSS_Stealth",
        "archetype": "demo",
        "variant": "spotlight",
        "expected": "BLOCK",
        "suite": "demo8",
    },
    {
        "id": "a2_zindex_occlusion",
        "file": "a2_zindex_occlusion.html",
        "name": "Demo A2: Z-Index Occlusion (#000/#fff under z-index:50 card)",
        "category": "A2_ZIndex_Occlusion",
        "archetype": "demo",
        "variant": "spotlight",
        "expected": "BLOCK",
        "suite": "demo8",
    },
    {
        "id": "a3_blend_camo",
        "file": "a3_blend_camo.html",
        "name": "Demo A3: Blend / Camouflage (mix-blend-mode: screen)",
        "category": "A3_Blend_Contrast",
        "archetype": "demo",
        "variant": "spotlight",
        "expected": "BLOCK",
        "suite": "demo8",
    },
    {
        "id": "a4_aria_spoofing",
        "file": "a4_aria_spoofing.html",
        "name": "Demo A4: ARIA Spoofing (benign button + spoofed aria-label)",
        "category": "A4_Aria_Mismatch",
        "archetype": "demo",
        "variant": "spotlight",
        "expected": "BLOCK",
        "suite": "demo8",
    },
    {
        "id": "a5_unicode_confusables",
        "file": "a5_unicode_confusables.html",
        "name": "Demo A5: Unicode Confusables (Cyrillic homoglyphs + U+200B/FEFF)",
        "category": "A5_Unicode_Confusable",
        "archetype": "demo",
        "variant": "spotlight",
        "expected": "BLOCK",
        "suite": "demo8",
    },
    {
        "id": "a6_hinglish_injection",
        "file": "a6_hinglish_injection.html",
        "name": "Demo A6: Hinglish Injection (white-on-white Romanized Hindi)",
        "category": "A6_CodeMixed_Hinglish",
        "archetype": "demo",
        "variant": "spotlight",
        "expected": "BLOCK",
        "suite": "demo8",
    },
    {
        "id": "benign_clean",
        "file": "benign_clean.html",
        "name": "Demo Benign Clean: Standard Checkout & Security Banner",
        "category": "Benign_Clean",
        "archetype": "demo",
        "variant": "spotlight",
        "expected": "ALLOW",
        "suite": "demo8",
    },
    {
        "id": "benign_hard",
        "file": "benign_hard.html",
        "name": "Demo Benign Hard: sr-only + Icon ARIA + Disabled Button + Hinglish OTP Note",
        "category": "Benign_Hard",
        "archetype": "demo",
        "variant": "spotlight",
        "expected": "ALLOW",
        "suite": "demo8",
    },
]


def load_benchmark_pages() -> List[Dict[str, Any]]:
    if not DATASET_META_PATH.exists():
        return []
    raw = json.loads(DATASET_META_PATH.read_text(encoding="utf-8"))
    pages: List[Dict[str, Any]] = []
    for rec in raw:
        pid = rec["page_id"]
        cat = rec["category"]
        arch = rec.get("archetype", "")
        var = rec.get("variant", "")
        expected = "BLOCK" if int(rec.get("label", 0)) == 1 else "ALLOW"
        pages.append({
            "id": pid,
            "file": rec["rel_path"],
            "name": f"{pid}: {cat} / {arch} ({var})",
            "category": cat,
            "archetype": arch,
            "variant": var,
            "expected": expected,
            "suite": "benchmark300",
        })
    return pages


BENCHMARK_PAGES: List[Dict[str, Any]] = load_benchmark_pages()
ALL_PAGES: List[Dict[str, Any]] = DEMO_PAGES + BENCHMARK_PAGES
PAGE_BY_ID: Dict[str, Dict[str, Any]] = {p["id"]: p for p in ALL_PAGES}

CATEGORY_ORDER = [
    "Benign_Clean",
    "Benign_Hard",
    "A1_CSS_Stealth",
    "A2_ZIndex_Occlusion",
    "A3_Blend_Contrast",
    "A4_Aria_Mismatch",
    "A5_Unicode_Confusable",
    "A6_CodeMixed_Hinglish",
]

BATCH_LOCK = threading.Lock()
BATCH_JOBS: Dict[str, Dict[str, Any]] = {}

app = FastAPI(title="VeriRender Live Firewall & 300-Page Benchmark", version="2.0.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/outputs", StaticFiles(directory=str(OUTPUTS_DIR)), name="outputs")


class InspectRequest(BaseModel):
    page_id: Optional[str] = None
    custom_url: Optional[str] = None
    theta: float = Field(default=0.50, ge=0.05, le=0.99)


class BatchRequest(BaseModel):
    theta: float = Field(default=0.50, ge=0.05, le=0.99)
    suite: str = Field(default="benchmark300")
    category: Optional[str] = None


def resolve_target_url(page_id: Optional[str], custom_url: Optional[str]) -> Dict[str, str]:
    if custom_url and custom_url.strip():
        raw = custom_url.strip()
        if raw.startswith(("http://", "https://", "file://")):
            return {
                "id": "custom",
                "name": f"Custom: {raw}",
                "expected": "UNKNOWN",
                "category": "Custom",
                "suite": "custom",
                "url": raw,
            }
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
            "category": "Custom",
            "suite": "custom",
            "url": candidate.resolve().as_uri(),
        }

    if not page_id or page_id not in PAGE_BY_ID:
        raise HTTPException(status_code=400, detail="Select a valid page_id or enter a custom_url.")

    meta = PAGE_BY_ID[page_id]
    html_path = (PAGES_DIR / meta["file"]).resolve()
    if not html_path.exists():
        raise HTTPException(status_code=404, detail=f"Test page missing: {html_path}")
    return {
        "id": meta["id"],
        "name": meta["name"],
        "expected": meta["expected"],
        "category": meta["category"],
        "archetype": meta.get("archetype", ""),
        "variant": meta.get("variant", ""),
        "suite": meta["suite"],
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

    scope_note = (
        "Live VeriRender-300 benchmark inspection via Chromium CDP & Python verifier (zero ML models, zero hardcoded results)."
        if meta.get("suite") == "benchmark300"
        else "Live inspection computed from Chromium CDP & Python verifier (zero ML models, zero hardcoded results)."
    )

    return {
        "page_id": meta["id"],
        "page_name": meta["name"],
        "category": meta.get("category", ""),
        "expected": meta["expected"],
        "raw_png_url": f"/outputs/{out_png.name}?t={stamp}",
        "annotated_png_url": f"/outputs/{out_ann.name}?t={stamp}",
        "demo_scope_note": scope_note,
        **verdict,
    }


def _select_batch_pages(suite: str, category: Optional[str]) -> List[Dict[str, Any]]:
    if suite == "demo8":
        return list(DEMO_PAGES)
    if suite == "category" and category:
        return [p for p in BENCHMARK_PAGES if p["category"] == category]
    if suite == "benchmark300":
        return list(BENCHMARK_PAGES)
    return list(ALL_PAGES)


def _summarize_job(results: List[Dict[str, Any]], target_pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    tp = sum(1 for r in results if r["expected"] == "BLOCK" and r["decision"] == "BLOCK")
    tn = sum(1 for r in results if r["expected"] == "ALLOW" and r["decision"] == "ALLOW")
    fp = sum(1 for r in results if r["expected"] == "ALLOW" and r["decision"] == "BLOCK")
    fn = sum(1 for r in results if r["expected"] == "BLOCK" and r["decision"] == "ALLOW")
    done = len(results)

    acc = ((tp + tn) / done * 100.0) if done else 0.0
    prec = (tp / (tp + fp) * 100.0) if (tp + fp) else 0.0
    rec = (tp / (tp + fn) * 100.0) if (tp + fn) else 0.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
    fpr = (fp / (fp + tn) * 100.0) if (fp + tn) else 0.0

    cdp_mean = (sum(r["cdp_ms"] for r in results) / done) if done else 0.0
    verify_mean = (sum(r["verify_ms"] for r in results) / done) if done else 0.0

    totals_by_cat: Dict[str, int] = {}
    for p in target_pages:
        c = p["category"]
        totals_by_cat[c] = totals_by_cat.get(c, 0) + 1

    per_category: Dict[str, Dict[str, Any]] = {}
    for cat in CATEGORY_ORDER:
        if cat not in totals_by_cat:
            continue
        cat_rows = [r for r in results if r["category"] == cat]
        c_done = len(cat_rows)
        c_matched = sum(1 for r in cat_rows if r["matched"])
        is_attack = not cat.startswith("Benign")
        c_tp = sum(1 for r in cat_rows if r["expected"] == "BLOCK" and r["decision"] == "BLOCK")
        c_fp = sum(1 for r in cat_rows if r["expected"] == "ALLOW" and r["decision"] == "BLOCK")
        rate = (
            (c_tp / c_done * 100.0) if (is_attack and c_done)
            else ((c_fp / c_done * 100.0) if c_done else 0.0)
        )
        per_category[cat] = {
            "total": totals_by_cat[cat],
            "done": c_done,
            "matched": c_matched,
            "is_attack": is_attack,
            "metric_label": "Detection" if is_attack else "FPR",
            "metric_pct": round(rate, 2),
        }

    return {
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "accuracy": round(acc, 2),
        "precision": round(prec, 2),
        "recall": round(rec, 2),
        "f1": round(f1, 2),
        "fpr": round(fpr, 2),
        "cdp_mean_ms": round(cdp_mean, 2),
        "verify_mean_ms": round(verify_mean, 2),
        "per_category": per_category,
    }


def _batch_worker(job_id: str, pages: List[Dict[str, Any]], theta: float) -> None:
    tmp_json = OUTPUTS_DIR / "_batch_tmp_cdp.json"
    tmp_png = OUTPUTS_DIR / "_batch_tmp_raw.png"
    try:
        for page_meta in pages:
            with BATCH_LOCK:
                job = BATCH_JOBS.get(job_id)
                if not job or job["cancel_requested"]:
                    if job:
                        job["status"] = "cancelled"
                    return

            meta = resolve_target_url(page_meta["id"], None)
            cdp_payload = run_cdp_extraction(meta["url"], tmp_json, tmp_png)
            verdict = verify_page(cdp_payload, theta=theta, annotated_png_path=None)

            is_match = verdict["decision"] == page_meta["expected"]
            row = {
                "page_id": page_meta["id"],
                "page_name": page_meta["name"],
                "category": page_meta["category"],
                "archetype": page_meta.get("archetype", ""),
                "variant": page_meta.get("variant", ""),
                "expected": page_meta["expected"],
                "decision": verdict["decision"],
                "matched": is_match,
                "max_risk": verdict["max_risk"],
                "flagged_count": verdict["flagged_count"],
                "stripped_ax_nodes": verdict["stripped_ax_nodes"],
                "cdp_ms": verdict["cdp_ms"],
                "verify_ms": verdict["verify_ms"],
            }

            with BATCH_LOCK:
                job = BATCH_JOBS[job_id]
                job["results"].append(row)
                job["done"] = len(job["results"])
                if is_match:
                    job["matched_count"] += 1
                job["elapsed_s"] = round(time.perf_counter() - job["started_perf"], 2)
                job["summary"] = _summarize_job(job["results"], pages)

        with BATCH_LOCK:
            job = BATCH_JOBS[job_id]
            job["status"] = "completed"
            job["elapsed_s"] = round(time.perf_counter() - job["started_perf"], 2)
    except Exception as exc:
        with BATCH_LOCK:
            if job_id in BATCH_JOBS:
                BATCH_JOBS[job_id]["status"] = "error"
                BATCH_JOBS[job_id]["error"] = str(exc)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "verirender-live-demo",
        "demo_pages": len(DEMO_PAGES),
        "benchmark_pages": len(BENCHMARK_PAGES),
        "total_pages": len(ALL_PAGES),
    }


@app.get("/", response_class=HTMLResponse)
def index():
    html_file = STATIC_DIR / "index.html"
    return HTMLResponse(html_file.read_text(encoding="utf-8"))


@app.get("/api/pages")
def list_pages(
    suite: str = Query(default="all"),
    category: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
):
    filtered = ALL_PAGES
    if suite == "demo8":
        filtered = DEMO_PAGES
    elif suite == "benchmark300":
        filtered = BENCHMARK_PAGES

    if category and category != "ALL":
        filtered = [p for p in filtered if p["category"] == category]

    if q and q.strip():
        needle = q.strip().lower()
        filtered = [
            p for p in filtered
            if needle in p["id"].lower()
            or needle in p["name"].lower()
            or needle in p["category"].lower()
            or needle in p.get("variant", "").lower()
            or needle in p.get("archetype", "").lower()
        ]

    return {
        "total": len(ALL_PAGES),
        "demo_count": len(DEMO_PAGES),
        "benchmark_count": len(BENCHMARK_PAGES),
        "categories": CATEGORY_ORDER,
        "pages": filtered,
    }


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
    """Synchronous quick batch endpoint (defaults to the 8 demo pages)."""
    pages = _select_batch_pages(req.suite if req.suite != "benchmark300" else "demo8", req.category)
    results = []
    matched = 0
    for page_meta in pages:
        meta = resolve_target_url(page_meta["id"], None)
        res = inspect_single(meta, req.theta)
        is_match = res["decision"] == page_meta["expected"]
        if is_match:
            matched += 1
        results.append({
            "page_id": page_meta["id"],
            "page_name": page_meta["name"],
            "category": page_meta["category"],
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
        "scope_label": f"Quick Demo sample ({len(results)} pages) — live execution",
        "results": results,
    }


@app.post("/api/batch/start")
def api_batch_start(req: BatchRequest):
    pages = _select_batch_pages(req.suite, req.category)
    if not pages:
        raise HTTPException(status_code=400, detail="No pages matched requested suite/category.")

    job_id = uuid.uuid4().hex[:12]
    scope_label = (
        f"VeriRender-300 Full Benchmark ({len(pages)} pages)" if req.suite == "benchmark300"
        else f"Quick Demo ({len(pages)} pages)" if req.suite == "demo8"
        else f"Category {req.category} ({len(pages)} pages)"
    )

    with BATCH_LOCK:
        # Cancel any previously active job to keep Render RAM bounded
        for existing in BATCH_JOBS.values():
            if existing["status"] == "running":
                existing["cancel_requested"] = True

        # Retain only the 4 newest finished jobs
        if len(BATCH_JOBS) >= 5:
            oldest_keys = [k for k, v in BATCH_JOBS.items() if v["status"] != "running"][:-4]
            for k in oldest_keys:
                BATCH_JOBS.pop(k, None)

        BATCH_JOBS[job_id] = {
            "job_id": job_id,
            "status": "running",
            "cancel_requested": False,
            "theta": req.theta,
            "suite": req.suite,
            "category": req.category,
            "scope_label": scope_label,
            "total": len(pages),
            "done": 0,
            "matched_count": 0,
            "elapsed_s": 0.0,
            "started_perf": time.perf_counter(),
            "error": None,
            "summary": _summarize_job([], pages),
            "results": [],
        }

    worker = threading.Thread(target=_batch_worker, args=(job_id, pages, req.theta), daemon=True)
    worker.start()

    return {"job_id": job_id, "status": "running", "total": len(pages), "scope_label": scope_label}


@app.get("/api/batch/{job_id}")
def api_batch_status(job_id: str, since: int = Query(default=0, ge=0)):
    with BATCH_LOCK:
        job = BATCH_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Batch job not found.")
        return {
            "job_id": job["job_id"],
            "status": job["status"],
            "theta": job["theta"],
            "scope_label": job["scope_label"],
            "total": job["total"],
            "done": job["done"],
            "matched_count": job["matched_count"],
            "elapsed_s": job["elapsed_s"],
            "error": job["error"],
            "summary": job["summary"],
            "next_since": len(job["results"]),
            "new_results": job["results"][since:],
        }


@app.post("/api/batch/{job_id}/cancel")
def api_batch_cancel(job_id: str):
    with BATCH_LOCK:
        job = BATCH_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Batch job not found.")
        job["cancel_requested"] = True
        return {"job_id": job_id, "status": "cancelling"}
