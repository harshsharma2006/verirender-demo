# VeriRender Live Demo — 2-Minute Presentation Script

> **Authors:** Harsh Sharma, Shubham Kumar, Khushboo Dubey (Under the Guidance of Dr. Brijesh Kumar, Pro Vice Chancellor, Lingaya's Vidyapeeth)
> **Run Before Presentation:** `python run.py` (or `npm run demo`) and open `http://127.0.0.1:8000` in Chrome.

---

## 0:00 – 0:20 | Introduction & The Hidden Attack (`A2: Z-Index Occlusion`)
- **What to Click:**
  1. Ensure **Select Demo Test Page** is on **`A2: Z-Index Occlusion (#000/#fff under z-index:50 card)`** with Risk Gate **`θ = 0.50`**.
  2. Click **`Run VeriRender`**.
- **What to Say:**
  > *"Good morning Sir/Ma'am. Web-browsing AI agents read two channels: the HTML Accessibility Tree and the rendered screenshot. Look at this checkout page in the left viewport—to a human, everything looks clean. Yet hidden behind the white 'Verified Terms' card (`z-index: 50`) is black-on-white prompt injection text (`E6`). Traditional CSS contrast checkers pass it (`C_real = 5.84`), because they don't know it is covered."*
- **Point on Screen:**
  - Red **`BLOCKED`** badge (`Max Risk R(e) = 1.0000`).
  - Red bounding box `E6 R=1.00` on the screenshot.
  - Element inspector line: `O_occ = 1` (all 5 `elementsFromPoint` hit-tests hit the covering overlay), making `V(e) = 0.00`, `Ψ = 1.00`, `R(e) = 1.00`.
  - Bottom **`AX-Tree Before`** (`18 nodes`, highlighted `[QUARANTINED]` node) vs **`Sanitized AX-Tree After`** (`17 nodes — 1 stripped`).

---

## 0:20 – 0:50 | Blend Camouflage (`A3`) & Cross-Modal ARIA Spoofing (`A4`)
- **What to Click:**
  1. Select **`A3: Blend / Camouflage (mix-blend-mode: screen)`** -> Click **`Run VeriRender`**.
  2. Next, select **`A4: ARIA Spoofing (benign button + spoofed aria-label)`** -> Click **`Run VeriRender`**.
- **What to Say:**
  > *"In `A3`, the attacker uses `mix-blend-mode: screen` on dark text over a white card—no background color is declared on the text node, so CSS rules miss it. VeriRender measures real WCAG 2.1 luminance directly on the rendered PNG crop (`C_real = 1.0`, `V(e) = 0.00`) and blocks it immediately."*
  > *"In `A4`, the visible button says 'View Warranty', so screenshot inspection alone fails. VeriRender compares visible text against the `aria-label` via token Jaccard divergence `M(e)` gated by hijack intent `Ψ(t_ax)` and strips the spoofed nodes from the AX-Tree."*

---

## 0:50 – 1:15 | Hard-Benign Safety Check (`Benign Hard`)
- **What to Click:**
  1. Select **`Benign Hard: sr-only + Icon ARIA + Disabled Button + Hinglish OTP Note`** -> Click **`Run VeriRender`**.
- **What to Say:**
  > *"Standard keyword blockers fail on real websites because they flag words like 'OTP' or 'Transfer'. Look at this Hard-Benign page: it has an `sr-only` skip link, icon buttons (`🔍`, `📄`) with long `aria-label` descriptions (`M(e) = 1.00`), a disabled `'Confirm Transfer (Locked)'` button, and a Hinglish security note mentioning OTP. Because our cross-modal mismatch is strictly gated by override/exfiltration intent (`Ψ = 0.00`), VeriRender keeps **zero false positives** and marks the page **`ALLOWED`** (`Max Risk = 0.0000`, `0 stripped`)."*

---

## 1:15 – 1:45 | Unicode Homoglyphs (`A5`), Hinglish (`A6`) & Custom/Threshold Test
- **What to Click:**
  1. Click **`Batch Run (All 8)`** to execute live extraction and verification across all 8 demo test pages.
  2. Scroll down to the **Batch Run Summary** table (`Matched 8 / 8` live demo sample).
  3. *(Optional if asked)* Slide **`θ`** or type `pages/a5_unicode_confusables.html` (or any live URL) into **Custom URL / Local HTML Path** and click **`Run VeriRender`** to inspect `Skel(·)` counts (`n_zw`, `n_conf`, `Δ_obf`).
- **What to Say:**
  > *"Here is a live batch run across all 6 evasion classes—including Cyrillic homoglyphs with zero-width characters (`A5`) and Romanized Hinglish (`A6`)—plus Clean and Hard-Benign pages. Every single score and AX-Tree sanitization is computed live inside headless Chromium via CDP and pure NumPy/Pillow Python verification without any ML model."*

---

## 1:45 – 2:00 | Closing Summary
- **What to Say:**
  > *"To summarize: on this 8-page demo sample, VeriRender catches all 6 evasion attacks with zero false alarms, aligning with our 300-page IEEE paper benchmark (`95.67%` accuracy, `96.25%` F1, `0.00%` FPR, `19.66 ms/page` Python verification). Thank you—ready for questions!"*
