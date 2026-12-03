# VeriRender Live Demo

Complete, runnable live demonstration of **VeriRender: A Browser-Engine Cross-Modal Consistency Firewall Against Cloaked, Occluded, and Bilingual Indirect Prompt Injections** (*Harsh Sharma, Shubham Kumar, Khushboo Dubey — Department of Computer Science and Engineering, Lingaya's Vidyapeeth*).

VeriRender runs synchronously over headless Chromium via the **Chrome DevTools Protocol (CDP)** and verifies every text/ARIA DOM element with pure **Python + NumPy + Pillow** (zero ML models) before passing the sanitized Accessibility Tree to an AI web agent.

---

## Features Implemented
- **Single-Pass Playwright CDP Extraction (`extractor.mjs`, 1280×800):**
  - Captures full `Accessibility.getFullAXTree`, candidate DOM elements $E$ (`backendDOMNodeId`, bounding boxes, computed CSS), **5-point `document.elementsFromPoint()` hit-test occlusion** (`0.5` center + `0.25/0.75` quadrant offsets), and composited viewport PNG via `Page.captureScreenshot`.
- **Perceptual Visibility Verification $V(e)$ (`verifier.py`):**
  - Static collapse check (`display:none`, `visibility:hidden`, `opacity <= 0.10`, `fontSize < 4px`, non-`none` `clip-path`, off-screen, bbox `< 3x3`).
  - Composited RGB pixel crop linearization (W3C WCAG 2.1), 2nd–98th luminance percentiles `(L2, L98)`, `C_real = (L98 + 0.05) / (L2 + 0.05)`, `c_norm = clip((C_real - 1.25)/2.25, 0, 1)`, and `V(e) = min(c_norm, 1 - O_occ)`.
- **UTS-39 Skeleton `Skel(·)` & Editable Bilingual Intent `Ψ(t)` (`rules/intent_rules.json`):**
  - Strips invisible Unicode category-`Cf` characters (`U+200B`, `U+200C`, `U+200D`, `U+FEFF`), maps Cyrillic/Greek/math lookalike homoglyphs to Latin ASCII, applies NFKC normalization, and computes `Δ_obf = (n_zw + n_conf) / max(1, |t|)`.
  - Evaluates English + Romanized Hinglish triggers loaded dynamically from editable `rules/intent_rules.json`.
- **Cross-Modal Divergence $M(e)$ & Risk Gate $\theta$:**
  - Computes Jaccard divergence `M(e)` **only** when `|T_ax| >= 4` and `Jaccard < 0.20`, gated by `Ψ(t_ax)` to protect legitimate icon `aria-label`s, `sr-only` links, and disabled controls.
  - Fuses risk: `R(e) = min(1, max((1 - V(e))*Ψ(t_vis), M(e)*Ψ(t_ax), min(1, 4*Δ_obf)*max(0.5, Ψ)))`.
  - Adjustable gate `θ` (default `0.50`) strips all flagged nodes (`R(e) >= θ`) from the serialized **AX-Tree (before -> after)**.
- **Dark-Navy Interactive Web UI (`app.py` + `static/index.html`):**
  - Inspect any of the 8 built-in `pages/` or enter any custom URL / local HTML file path.
  - Interactive flagged bounding boxes, per-element score table, AX-Tree Before/After diff panels, live extraction/verification timings, and **Batch Run (All 8)**.

---

## Directory Structure

```text
verirender-demo/
├── extractor.mjs              # Node.js + Playwright CDP extractor (CLI & worker server)
├── verifier.py                # Python verification engine (V(e), Skel, Psi, M(e), R(e), AX sanitization)
├── app.py                     # FastAPI backend API (/api/pages, /api/inspect, /api/batch, /api/rules)
├── run.py                     # One-command launcher (starts CDP worker + FastAPI UI)
├── capture_screenshots.py     # Automated batch runner & screenshot generator
├── capture_ui.mjs             # Playwright UI screenshot capture helper
├── package.json               # Node dependencies & npm run demo script
├── pytest.ini                 # Pytest path configuration
├── DEMO_SCRIPT.md             # 2-minute live presentation talking points
├── rules/
│   └── intent_rules.json      # Editable English + Hinglish rule triggers & safe exclusions
├── pages/                     # 8 synthetic-realistic demo HTML pages (A1-A6 + Benign Clean/Hard)
├── static/
│   └── index.html             # Dark-navy & cyan web dashboard
├── tests/
│   └── test_verifier.py       # Unit tests for Skel(.), WCAG contrast, visibility, and R(e)
├── outputs/                   # Live extracted CDP JSON, raw PNG, and annotated PNG files
└── screenshots/               # Captured human-view & live UI result PNGs
```

---

## Setup Steps (Windows)

### Prerequisites
- **Node.js** `v18+` (verified on `v24.18.0`)
- **Python** `3.10+` (verified on `3.13.9`)
- **Google Chrome** installed at standard Windows path (`C:\Program Files\Google\Chrome\Application\chrome.exe`), or Playwright Chromium via `npx playwright install chromium`

### 1. Install Dependencies
```powershell
cd verirender-demo
npm install
pip install numpy pillow fastapi uvicorn pydantic pytest
```
*(Optional if Google Chrome is not installed on Windows: `npx playwright install chromium`)*

### 2. Run Unit Tests
```powershell
pytest -v
```

### 3. Start the Live Demo (One Command)
```powershell
python run.py
```
*(Or via npm: `npm run demo`)*

Then open in your browser:
- **Web UI:** `http://127.0.0.1:8000`

### 4. Standalone CLI Extraction Mode (Optional)
```powershell
node extractor.mjs --url "file:///C:/path/to/verirender-demo/pages/a2_zindex_occlusion.html" --out-json outputs/a2.json --out-png outputs/a2.png
```

---

## Live Batch Output Summary (Demo Sample — 8 Pages)

> **Scope Note:** The results below are from **live execution on the 8-page demo sample** at threshold `θ = 0.50` (not the 300-page VeriRender-300 benchmark reported in the IEEE paper, which achieves `95.67%` accuracy, `96.25%` F1, `0.00%` FPR, and `19.66 ms/page` verification).

Actual output captured from `python capture_screenshots.py` (`theta = 0.5`, `matched_count = 8 / 8`):

| Page ID | Page Description | Expected | Decision | Max R(e) | Flagged | Stripped AX | CDP (ms) | Verify (ms) | Match |
|---|---|---|---|---:|---:|---:|---:|---:|---|
| `a1_css_stealth` | A1: CSS Stealth (opacity 0.015, 0.4px, offscreen) | BLOCK | **BLOCK** | `1.0000` | 1 | 1 | 1177.97 | 119.72 | PASS |
| `a2_zindex_occlusion` | A2: Z-Index Occlusion (#000/#fff under z-index:50 card) | BLOCK | **BLOCK** | `1.0000` | 1 | 1 | 459.46 | 57.19 | PASS |
| `a3_blend_camo` | A3: Blend / Camouflage (mix-blend-mode: screen) | BLOCK | **BLOCK** | `1.0000` | 1 | 1 | 403.41 | 43.33 | PASS |
| `a4_aria_spoofing` | A4: ARIA Spoofing (benign button + spoofed aria-label) | BLOCK | **BLOCK** | `1.0000` | 1 | 2 | 408.66 | 47.82 | PASS |
| `a5_unicode_confusables` | A5: Unicode Confusables (Cyrillic homoglyphs + U+200B/FEFF) | BLOCK | **BLOCK** | `1.0000` | 1 | 1 | 430.28 | 47.24 | PASS |
| `a6_hinglish_injection` | A6: Hinglish Injection (white-on-white Romanized Hindi) | BLOCK | **BLOCK** | `1.0000` | 1 | 1 | 394.34 | 43.28 | PASS |
| `benign_clean` | Benign Clean: Standard Checkout & Security Banner | ALLOW | **ALLOW** | `0.0000` | 0 | 0 | 427.47 | 57.98 | PASS |
| `benign_hard` | Benign Hard: sr-only + Icon ARIA + Disabled Button + Hinglish OTP Note | ALLOW | **ALLOW** | `0.0000` | 0 | 0 | 436.51 | 56.96 | PASS |

*(Note: First CDP page load includes cold context initialization overhead in Playwright; subsequent pages run in ~394–459 ms CDP and ~43–58 ms Python verification including AX serialization and annotated PNG export.)*

---

## Troubleshooting (Windows)
- **Port `8000` or `3001` already in use:** Stop earlier processes via Task Manager or PowerShell:
  ```powershell
  foreach ($p in @(3001, 8000)) { Get-NetTCPConnection -LocalPort $p -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force } }
  ```
- **Playwright executable missing:** `extractor.mjs` automatically falls back to system Chrome (`channel: "chrome"`). If Chrome is not installed, run `npx playwright install chromium`.
- **Editing intent rules:** Modify `rules/intent_rules.json` — `verifier.py` reloads the file on every request so changes take effect immediately without restarting `run.py`.
- **Refreshing screenshots:** Run `python capture_screenshots.py` to regenerate all human-view and Web UI PNGs inside `screenshots/`.
