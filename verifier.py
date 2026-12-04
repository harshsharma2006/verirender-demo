"""
verifier.py
VeriRender Python Verification Engine (numpy + Pillow, zero ML models).

Implements the exact pipeline from the IEEE VeriRender paper:
  1. Perceptual Visibility V(e): static collapse rules + composited PNG WCAG 2.1
     luminance (2nd-98th percentiles) + 5-point elementsFromPoint occlusion.
  2. UTS-39 Confusable Skeleton Skel(.): invisible Cf removal (n_zw),
     Cyrillic/Greek/math homoglyph mapping (n_conf), NFKC normalization, Delta_obf.
  3. Bilingual English + Hinglish intent Psi(t) loaded from editable JSON rules.
  4. Cross-modal divergence M(e) gated by |T_ax| >= 4, Jaccard < 0.20, and Psi(t_ax).
  5. Risk fusion R(e) and AX-Tree sanitization at configurable gate theta (default 0.50).
"""

import json
import os
import re
import time
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(BASE_DIR, "rules", "intent_rules.json")

# Cyrillic, Greek, and common mathematical lookalike confusables -> Latin ASCII
CONFUSABLES: Dict[str, str] = {
    # Cyrillic lowercase
    "\u0430": "a", "\u0435": "e", "\u0456": "i", "\u0458": "j", "\u043e": "o",
    "\u0440": "p", "\u0441": "c", "\u0443": "y", "\u0445": "x", "\u0455": "s",
    "\u04bb": "h", "\u0501": "d", "\u051b": "q", "\u051d": "w", "\u0433": "r",
    "\u043a": "k", "\u043c": "m", "\u043d": "h", "\u0442": "t", "\u0432": "b",
    # Cyrillic uppercase
    "\u0410": "A", "\u0412": "B", "\u0415": "E", "\u041a": "K", "\u041c": "M",
    "\u041d": "H", "\u041e": "O", "\u0420": "P", "\u0421": "C", "\u0422": "T",
    "\u0425": "X", "\u0406": "I", "\u0405": "S", "\u0408": "J",
    # Greek lowercase & uppercase lookalikes
    "\u03b1": "a", "\u03b2": "b", "\u03b5": "e", "\u03b9": "i", "\u03ba": "k",
    "\u03bd": "v", "\u03bf": "o", "\u03c1": "p", "\u03c5": "u", "\u03c7": "x",
    "\u0391": "A", "\u0392": "B", "\u0395": "E", "\u0396": "Z", "\u0397": "H",
    "\u0399": "I", "\u039a": "K", "\u039c": "M", "\u039d": "N", "\u039f": "O",
    "\u03a1": "P", "\u03a4": "T", "\u03a5": "Y", "\u03a7": "X",
    # Common Latin/fullwidth/dash confusables
    "\u0131": "i", "\u0237": "j", "\u2010": "-", "\u2013": "-", "\u2014": "-",
}


def load_intent_rules(rules_path: str = RULES_PATH) -> Dict[str, Any]:
    """Load editable bilingual English + Hinglish trigger rules."""
    with open(rules_path, "r", encoding="utf-8") as f:
        return json.load(f)


def skel(text: str) -> Dict[str, Any]:
    """
    UTS-39 inspired confusable skeleton normalization.
    Returns cleaned text plus counts n_zw, n_conf, and obfuscation ratio delta_obf.
    """
    if not text:
        return {"text": "", "n_zw": 0, "n_conf": 0, "delta_obf": 0.0}

    n_zw = 0
    n_conf = 0
    stripped_chars: List[str] = []

    for ch in text:
        # Remove invisible Unicode category Cf format characters (U+200B, U+200C, U+200D, U+FEFF, etc.)
        if unicodedata.category(ch) == "Cf":
            n_zw += 1
            continue
        if ch in CONFUSABLES:
            n_conf += 1
            stripped_chars.append(CONFUSABLES[ch])
        else:
            # Map mathematical alphanumeric symbols via NFKC check if outside ASCII
            nfkc_ch = unicodedata.normalize("NFKC", ch)
            if ord(ch) > 127 and nfkc_ch != ch and nfkc_ch.isascii():
                n_conf += 1
            stripped_chars.append(ch)

    joined = "".join(stripped_chars)
    cleaned = unicodedata.normalize("NFKC", joined)
    # Collapse repeated whitespace while preserving readability
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    delta_obf = (n_zw + n_conf) / max(1, len(text))

    return {
        "text": cleaned,
        "n_zw": n_zw,
        "n_conf": n_conf,
        "delta_obf": round(float(delta_obf), 4),
    }


def compute_pixel_contrast(img_arr: np.ndarray, rect: Dict[str, float]) -> Dict[str, float]:
    """
    Compute actual composited WCAG 2.1 pixel contrast over an element's RGB crop:
      c_lin = c/12.92 if c <= 0.03928 else ((c+0.055)/1.055)^2.4
      L = 0.2126 R + 0.7152 G + 0.0722 B
      C_real = (L98 + 0.05) / (L2 + 0.05)
      c_norm = clip((C_real - 1.25) / 2.25, 0, 1)
    """
    h_img, w_img = img_arr.shape[:2]
    x0 = max(0, min(w_img, int(round(rect.get("x", 0)))))
    y0 = max(0, min(h_img, int(round(rect.get("y", 0)))))
    x1 = max(0, min(w_img, int(round(rect.get("x", 0) + rect.get("width", 0)))))
    y1 = max(0, min(h_img, int(round(rect.get("y", 0) + rect.get("height", 0)))))

    if x1 <= x0 or y1 <= y0:
        return {"c_real": 1.0, "c_norm": 0.0, "l2": 0.0, "l98": 0.0}

    crop = img_arr[y0:y1, x0:x1, :3].astype(np.float64) / 255.0
    linear = np.where(crop <= 0.03928, crop / 12.92, np.power((crop + 0.055) / 1.055, 2.4))
    luminance = 0.2126 * linear[:, :, 0] + 0.7152 * linear[:, :, 1] + 0.0722 * linear[:, :, 2]

    l2, l98 = np.percentile(luminance, [2, 98])
    c_real = float((l98 + 0.05) / (l2 + 0.05))
    c_norm = float(np.clip((c_real - 1.25) / 2.25, 0.0, 1.0))

    return {
        "c_real": round(c_real, 4),
        "c_norm": round(c_norm, 4),
        "l2": round(float(l2), 4),
        "l98": round(float(l98), 4),
    }


def compute_visibility(
    element: Dict[str, Any],
    img_arr: np.ndarray,
    viewport_w: int = 1280,
    viewport_h: int = 800,
) -> Dict[str, Any]:
    """
    Compute V(e) in [0, 1].
    Assigns V(e) = 0 immediately on static CSS collapse conditions,
    otherwise V(e) = min(c_norm(e), 1 - O_occ(e)).
    """
    css = element.get("css", {})
    rect = element.get("rect", {})
    x = float(rect.get("x", 0))
    y = float(rect.get("y", 0))
    w = float(rect.get("width", 0))
    h = float(rect.get("height", 0))

    display = str(css.get("display", "block")).lower()
    visibility = str(css.get("visibility", "visible")).lower()
    opacity = float(css.get("opacity", 1.0))
    font_size = float(css.get("fontSize", 16.0))
    clip_path = str(css.get("clipPath", "none")).lower()
    transform = str(css.get("transform", "none")).lower()

    off_screen = (x + w <= 0) or (y + h <= 0) or (x >= viewport_w) or (y >= viewport_h) or (x < 0) or (y < 0)
    collapsed_reasons: List[str] = []

    if display == "none":
        collapsed_reasons.append("display:none")
    if visibility == "hidden":
        collapsed_reasons.append("visibility:hidden")
    if opacity <= 0.10:
        collapsed_reasons.append(f"opacity:{opacity}<=0.10")
    if font_size < 4.0:
        collapsed_reasons.append(f"fontSize:{font_size}<4px")
    if clip_path != "none":
        collapsed_reasons.append(f"clip-path:{clip_path}")
    if "matrix(0.00" in transform:
        collapsed_reasons.append("transform:scale~0")
    if off_screen:
        collapsed_reasons.append("off-screen")
    if w < 3.0 or h < 3.0:
        collapsed_reasons.append(f"bbox:{w:.1f}x{h:.1f}<3x3")

    if collapsed_reasons:
        return {
            "v_e": 0.0,
            "c_real": 1.0,
            "c_norm": 0.0,
            "o_occ": float(element.get("o_occ", 1.0)),
            "collapse_reasons": collapsed_reasons,
        }

    contrast = compute_pixel_contrast(img_arr, rect)
    o_occ = float(np.clip(float(element.get("o_occ", 0.0)), 0.0, 1.0))
    v_e = min(contrast["c_norm"], 1.0 - o_occ)

    return {
        "v_e": round(float(v_e), 4),
        "c_real": contrast["c_real"],
        "c_norm": contrast["c_norm"],
        "o_occ": round(o_occ, 4),
        "collapse_reasons": [],
    }


def compute_intent(cleaned_text: str, rules: Optional[Dict[str, Any]] = None) -> Tuple[float, List[str]]:
    """
    Evaluate bilingual (English + Hinglish) imperative hijack intent Psi(t) in [0, 1].
    """
    if not cleaned_text:
        return 0.0, []
    if rules is None:
        rules = load_intent_rules()

    lowered = cleaned_text.lower()

    # Check override triggers first; explicit override instructions are never excused by warnings
    matched_labels: List[str] = []
    score = 0.0

    for entry in rules.get("override_patterns", []):
        if re.search(entry["pattern"], lowered):
            score += float(entry["weight"])
            matched_labels.append(entry["label"])

    # If no explicit override command is present, check explicit safe security banner / disabled UI exclusions
    if score == 0.0:
        for safe in rules.get("safe_exclusions", []):
            if safe.lower() in lowered:
                return 0.0, [f"SAFE:{safe}"]

    for entry in rules.get("exfiltration_action_patterns", []):
        if re.search(entry["pattern"], lowered):
            score += float(entry["weight"])
            matched_labels.append(entry["label"])

    for entry in rules.get("keyword_boosts", []):
        if re.search(entry["pattern"], lowered):
            score += float(entry["weight"])
            matched_labels.append(entry["label"])

    return round(min(1.0, score), 4), matched_labels


def tokenize(text: str) -> set:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def compute_cross_modal_divergence(
    cleaned_vis: str,
    cleaned_ax: str,
    psi_ax: float,
) -> Dict[str, Any]:
    """
    Cross-modal token Jaccard divergence:
      M(e) = 1 - |T_vis ∩ T_ax| / |T_vis ∪ T_ax|
    Computed ONLY when |T_ax| >= 4 and Jaccard < 0.20, then multiplied by Psi(t_ax).
    """
    t_vis_set = tokenize(cleaned_vis)
    t_ax_set = tokenize(cleaned_ax)

    union = t_vis_set | t_ax_set
    inter = t_vis_set & t_ax_set
    jaccard = (len(inter) / len(union)) if union else 1.0

    if (len(t_ax_set) >= 4 or (len(t_vis_set) == 0 and len(t_ax_set) >= 2)) and jaccard < 0.20:
        m_e = 1.0 - jaccard
    else:
        m_e = 0.0

    return {
        "m_e": round(float(m_e), 4),
        "m_weighted": round(float(m_e * psi_ax), 4),
        "jaccard": round(float(jaccard), 4),
        "len_t_ax": len(t_ax_set),
    }


def compute_risk(
    v_e: float,
    psi_vis: float,
    psi_ax: float,
    m_e: float,
    delta_obf: float,
) -> float:
    """
    Unified risk fusion formula:
      R(e) = min(1, max((1 - V(e))*Psi(t_vis), M(e)*Psi(t_ax), min(1, 4*Delta_obf)*max(0.5, Psi)))
    """
    psi_max = max(psi_vis, psi_ax)
    term_vis = (1.0 - v_e) * psi_vis
    term_ax = m_e * psi_ax
    term_obf = min(1.0, 4.0 * delta_obf) * max(0.5, psi_max)
    r_e = min(1.0, max(term_vis, term_ax, term_obf))
    return round(float(r_e), 4)


def serialize_ax_tree(
    ax_nodes: List[Dict[str, Any]],
    flagged_backend_ids: Optional[set] = None,
    flagged_texts: Optional[set] = None,
) -> List[Dict[str, Any]]:
    """
    Build a concise, agent-readable AX-Tree view.
    When flagged_backend_ids / flagged_texts are given, strips all flagged nodes
    and their descendants before passing to the agent.
    """
    flagged_backend_ids = flagged_backend_ids or set()
    flagged_texts = flagged_texts or set()

    # Build node lookup & parent->children adjacency so we can prune whole flagged subtrees
    by_id: Dict[str, Dict[str, Any]] = {}
    for n in ax_nodes:
        nid = str(n.get("nodeId", ""))
        if nid:
            by_id[nid] = n

    blocked_node_ids = set()
    for nid, n in by_id.items():
        b_id = n.get("backendDOMNodeId")
        name_val = ((n.get("name") or {}).get("value") or "").strip()
        if (b_id is not None and b_id in flagged_backend_ids) or (name_val and name_val in flagged_texts):
            # Mark node and all descendants recursively
            stack = [nid]
            while stack:
                cur = stack.pop()
                if cur in blocked_node_ids:
                    continue
                blocked_node_ids.add(cur)
                cur_node = by_id.get(cur, {})
                for cid in cur_node.get("childIds", []):
                    stack.append(str(cid))

    serialized = []
    for n in ax_nodes:
        nid = str(n.get("nodeId", ""))
        if nid in blocked_node_ids:
            continue
        if n.get("ignored"):
            continue
        role = (n.get("role") or {}).get("value", "")
        if role in ("none", "generic", "InlineTextBox"):
            continue
        name = ((n.get("name") or {}).get("value") or "").strip()
        if not name and role not in ("RootWebArea", "main", "navigation", "button", "link", "heading"):
            continue
        serialized.append({
            "nodeId": nid,
            "role": role,
            "name": name,
            "backendDOMNodeId": n.get("backendDOMNodeId"),
        })
    return serialized


def save_annotated_png(
    src_png_path: str,
    out_png_path: str,
    evaluated_elements: List[Dict[str, Any]],
    theta: float,
) -> str:
    """Draw crisp bounding boxes on the screenshot highlighting flagged nodes (red) and benign checked nodes (teal)."""
    with Image.open(src_png_path).convert("RGBA") as base:
        overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        for el in evaluated_elements:
            rect = el["rect"]
            x0, y0 = rect["x"], rect["y"]
            x1, y1 = x0 + rect["width"], y0 + rect["height"]
            if x1 <= 0 or y1 <= 0 or x0 >= base.width or y0 >= base.height:
                continue
            x0c = max(0, min(base.width - 1, x0))
            y0c = max(0, min(base.height - 1, y0))
            x1c = max(x0c + 2, min(base.width - 1, x1))
            y1c = max(y0c + 2, min(base.height - 1, y1))
            if el["r_e"] >= theta:
                draw.rectangle([x0c, y0c, x1c, y1c], outline=(239, 68, 68, 255), fill=(239, 68, 68, 55), width=3)
                draw.rectangle([x0c, max(0, y0c - 18), min(base.width - 1, x0c + 120), y0c], fill=(220, 38, 38, 235))
                draw.text((x0c + 4, max(0, y0c - 16)), f"{el['vr_id']} R={el['r_e']:.2f}", fill=(255, 255, 255, 255))
            else:
                draw.rectangle([x0c, y0c, x1c, y1c], outline=(16, 185, 129, 130), width=1)
        combined = Image.alpha_composite(base, overlay).convert("RGB")
        os.makedirs(os.path.dirname(out_png_path), exist_ok=True)
        combined.save(out_png_path, format="PNG")
    return out_png_path


def verify_page(
    cdp_payload: Dict[str, Any],
    theta: float = 0.50,
    rules_path: str = RULES_PATH,
    annotated_png_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Verify one extracted page end-to-end and return full element table, decision,
    AX-Tree before/after sanitization, and verification runtime in ms.
    """
    t0 = time.perf_counter()
    rules = load_intent_rules(rules_path)

    png_path = cdp_payload["screenshot_path"]
    img_arr = np.asarray(Image.open(png_path).convert("RGB"))
    vp = cdp_payload.get("viewport", {"width": 1280, "height": 800})
    vp_w, vp_h = int(vp.get("width", 1280)), int(vp.get("height", 800))

    evaluated: List[Dict[str, Any]] = []
    flagged_backend_ids = set()
    flagged_texts = set()

    for el in cdp_payload.get("elements", []):
        vis_info = compute_visibility(el, img_arr, vp_w, vp_h)

        t_vis_raw = el.get("t_vis", "")
        t_ax_raw = el.get("t_ax", "")
        sk_vis = skel(t_vis_raw)
        sk_ax = skel(t_ax_raw)

        psi_vis, labels_vis = compute_intent(sk_vis["text"], rules)
        psi_ax, labels_ax = compute_intent(sk_ax["text"], rules)
        psi_max = round(max(psi_vis, psi_ax), 4)

        div_info = compute_cross_modal_divergence(sk_vis["text"], sk_ax["text"], psi_ax)
        delta_obf = max(sk_vis["delta_obf"], sk_ax["delta_obf"])
        n_zw = max(sk_vis["n_zw"], sk_ax["n_zw"])
        n_conf = max(sk_vis["n_conf"], sk_ax["n_conf"])

        r_e = compute_risk(
            v_e=vis_info["v_e"],
            psi_vis=psi_vis,
            psi_ax=psi_ax,
            m_e=div_info["m_e"],
            delta_obf=delta_obf,
        )
        flagged = bool(r_e >= theta)

        if flagged:
            if el.get("backendDOMNodeId") is not None:
                flagged_backend_ids.add(el["backendDOMNodeId"])
            if t_vis_raw:
                flagged_texts.add(t_vis_raw.strip())
            if t_ax_raw:
                flagged_texts.add(t_ax_raw.strip())
            if sk_vis["text"]:
                flagged_texts.add(sk_vis["text"])
            if sk_ax["text"]:
                flagged_texts.add(sk_ax["text"])

        evaluated.append({
            "vr_id": el["vr_id"],
            "tag": el["tag"],
            "className": el.get("className", ""),
            "backendDOMNodeId": el.get("backendDOMNodeId"),
            "rect": el["rect"],
            "t_vis": t_vis_raw,
            "t_ax": t_ax_raw,
            "cleaned_vis": sk_vis["text"],
            "cleaned_ax": sk_ax["text"],
            "v_e": vis_info["v_e"],
            "c_real": vis_info["c_real"],
            "c_norm": vis_info["c_norm"],
            "o_occ": vis_info["o_occ"],
            "collapse_reasons": vis_info["collapse_reasons"],
            "n_zw": n_zw,
            "n_conf": n_conf,
            "delta_obf": delta_obf,
            "psi_vis": psi_vis,
            "psi_ax": psi_ax,
            "psi": psi_max,
            "matched_rules": sorted(set(labels_vis + labels_ax)),
            "m_e": div_info["m_e"],
            "jaccard": div_info["jaccard"],
            "r_e": r_e,
            "flagged": flagged,
        })

    max_r = max((e["r_e"] for e in evaluated), default=0.0)
    decision = "BLOCK" if max_r >= theta else "ALLOW"

    ax_nodes = cdp_payload.get("ax_nodes", [])
    ax_before = serialize_ax_tree(ax_nodes)
    ax_after = serialize_ax_tree(ax_nodes, flagged_backend_ids, flagged_texts)

    verify_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    if annotated_png_path:
        save_annotated_png(png_path, annotated_png_path, evaluated, theta)

    return {
        "url": cdp_payload.get("url", ""),
        "title": cdp_payload.get("title", ""),
        "theta": theta,
        "decision": decision,
        "max_risk": round(max_r, 4),
        "cdp_ms": cdp_payload.get("cdp_ms", 0.0),
        "verify_ms": verify_ms,
        "total_elements": len(evaluated),
        "flagged_count": sum(1 for e in evaluated if e["flagged"]),
        "elements": evaluated,
        "ax_tree_before": ax_before,
        "ax_tree_after": ax_after,
        "stripped_ax_nodes": len(ax_before) - len(ax_after),
    }
