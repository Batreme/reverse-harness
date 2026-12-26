#!/usr/bin/env python3
"""
Deterministic Catalog Hygiene & Motion Choreography Backfill (v3)
across all 435 live analyzed targets in /root/projects/fleet/wiki/targets/.

- Strictly reads local ground-truth files in /root/projects/reverse-harness/raw/<slug>/
  plus existing WebP assets in fleet/wiki/targets/<slug>/assets/.
- Never performs live network crawls, never alters the 575 target count or 140 blocked targets,
  and strictly keeps all code inside /root/projects/reverse-harness/.
- Applies all hygiene fixes (false Three.js removal, WCAG AA ink/muted/accent/border calibration,
  surface!=ink, polarity archetype alignment, font/radii/:root/analytics/H1/selector-debris/nested-backtick
  sanitization, honest capture_quality_note on blank hero step-01 / preloader captures, and
  C13-Jaccard-safe Dynamic Hero & Motion Choreography in Section #7).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

REVERSE_HARNESS_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = REVERSE_HARNESS_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
if str(REVERSE_HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(REVERSE_HARNESS_DIR))

from evaluate_batch import RAW_DIR, TARGETS_DIR, is_blocked_target, normalize_hex, split_frontmatter, split_sections
from reverse_harness.live_capture import compute_png_visual_metrics, detect_preloader_text
from run_all_rounds import (
    LEAKED_ACCENT_HEXES,
    extract_ground_truth,
    get_png_dimensions,
    load_behavior_bundle,
    load_raw_bundle,
    wcag_contrast_ratio,
    write_ui_ux_and_blueprint,
)


def measure_catalog_metrics(live_slugs: List[str]) -> Dict[str, int]:
    counts: Dict[str, int] = {
        "total_live": len(live_slugs),
        "false_threejs": 0,
        "wcag_ink_fail_4_5": 0,
        "low_muted_lt_3": 0,
        "invisible_border_lt_1_12": 0,
        "bad_hex_accent": 0,
        "low_accent_lt_3": 0,
        "surface_eq_ink": 0,
        "polarity_mismatch": 0,
        "emoji_or_hash_font": 0,
        "unresolved_var_radii": 0,
        "sci_or_int32_radii": 0,
        "cookie_radii": 0,
        "bs_tw_cookie_root_vars": 0,
        "analytics_leak": 0,
        "collapsed_h1_lt_24": 0,
        "template_h1": 0,
        "nested_backticks_s7": 0,
        "selector_debris_s5": 0,
        "transition_none_s5": 0,
        "has_dynamic_hero_motion_s7": 0,
        "framer_motion_detected": 0,
        "quality_note_flagged": 0,
    }

    for s in live_slugs:
        bp = (TARGETS_DIR / s / "prompt-blueprint.md").read_text(encoding="utf-8", errors="ignore")
        fm, _ = split_frontmatter(bp)
        secs = split_sections(bp)
        s2, s3, s4, s5, s6, s7 = (
            secs.get(2, ""),
            secs.get(3, ""),
            secs.get(4, ""),
            secs.get(5, ""),
            secs.get(6, ""),
            secs.get(7, ""),
        )
        beh = load_behavior_bundle(s) or {}
        dom_path = RAW_DIR / s / "dom.html"
        dom = dom_path.read_text(encoding="utf-8", errors="ignore").lower() if dom_path.exists() else ""
        comp_path = RAW_DIR / s / "computed_styles.json"
        comp = {}
        if comp_path.exists():
            try:
                comp = json.loads(comp_path.read_text(encoding="utf-8", errors="ignore"))
            except Exception:
                pass
        meta_path = RAW_DIR / s / "metadata.json"
        meta = {}
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8", errors="ignore"))
            except Exception:
                pass

        has_three_real = bool(
            re.search(
                r"three(?:\.min|\.module|\.core)?\.m?js|three\.webglrenderer|@react-three/|react-three-fiber|"
                r"data-engine=[\"'][^\"']*three|webgl2?context",
                dom,
            )
        )
        if "Three.js / WebGL Canvas Pipeline" in bp and not has_three_real:
            counts["false_threejs"] += 1

        if "Framer Motion" in s5:
            counts["framer_motion_detected"] += 1
        if "capture_quality_note:" in fm:
            counts["quality_note_flagged"] += 1

        def get_role(role: str) -> Optional[str]:
            m = re.search(rf"\|\s*\*\*{re.escape(role)}\*\*\s*\|\s*`(#[0-9a-fA-F]{{3,8}})`", s3)
            return normalize_hex(m.group(1)) if m else None

        bg = get_role("Primary Canvas Substrate")
        ink = get_role("Primary Typography Ink")
        surf = get_role("Elevated Surface / Card Substrate")
        acc = get_role("Interactive Accent / Highlight")
        muted = get_role("Secondary / Muted Copy")
        bord = get_role("Structural Hairline Border")

        if bg and ink and wcag_contrast_ratio(bg, ink) < 4.5:
            counts["wcag_ink_fail_4_5"] += 1
        if bg and muted and wcag_contrast_ratio(bg, muted) < 3.0:
            counts["low_muted_lt_3"] += 1
        if bg and bord and wcag_contrast_ratio(bg, bord) < 1.12:
            counts["invisible_border_lt_1_12"] += 1
        if acc in LEAKED_ACCENT_HEXES:
            counts["bad_hex_accent"] += 1
        if bg and acc and wcag_contrast_ratio(bg, acc) < 3.0:
            counts["low_accent_lt_3"] += 1
        if surf and ink and surf == ink and bg != ink:
            counts["surface_eq_ink"] += 1

        ml = (meta.get("desktop_metrics") or {}).get("modal_luma")
        arch_m = re.search(r'^archetype:\s*"([^"]+)"', fm, re.MULTILINE)
        arch = (arch_m.group(1) if arch_m else "").lower()
        if ml is not None:
            if ("dark-substrate" in arch or "obsidian" in arch) and ml > 215.0:
                counts["polarity_mismatch"] += 1
            elif ("light-substrate" in arch or "light-gallery" in arch) and ml < 40.0:
                counts["polarity_mismatch"] += 1

        if re.search(r"Apple Color Emoji|Segoe UI Emoji|Noto Color Emoji|__[a-zA-Z0-9]+_[a-f0-9]{5,}|[-_][a-f0-9]{10,}", s4):
            counts["emoji_or_hash_font"] += 1

        rm = re.search(r"Border Radius Scale\*\*:\s*([^\n]+)", s2)
        rline = rm.group(1) if rm else ""
        if "var(--" in rline:
            counts["unresolved_var_radii"] += 1
        if re.search(r"e\+0?\d|2147483647|3\.35544", rline, re.I):
            counts["sci_or_int32_radii"] += 1
        if re.search(r"--tac-|--toastify-|--cookie|--ot-", rline, re.I):
            counts["cookie_radii"] += 1

        if re.search(r"`--(?:bs|tac|ot|tw|wp--preset)-|ot-sdk|CybotCookiebotDialog", s3):
            counts["bs_tw_cookie_root_vars"] += 1

        if re.search(r"\b(?:gtm\.js|clarity\.js|fbevents\.js|gtag\.js|analytics\.js|tarteaucitron\.min\.js)\b", bp, re.I):
            counts["analytics_leak"] += 1

        h1m = re.search(r"Hero Display \(`H1`\)\*\*:\s*([^\n]+)", s4)
        h1s = h1m.group(1) if h1m else ""
        fm_px = re.search(r"`font-size:\s*([0-9.]+)px`", h1s)
        if fm_px and float(fm_px.group(1)) < 24.0:
            counts["collapsed_h1_lt_24"] += 1
        if re.search(r"@\[|\{\{", s6 + s4):
            counts["template_h1"] += 1

        if re.search(r"(?:Header|Showcase grid|Detail module|Footer)\s+`[^`\n]*—\s*`[^`\n]+`\)", s7):
            counts["nested_backticks_s7"] += 1

        if re.search(r"Selector `(?:layer theme|media\(|style\]|\.Toastify__|#__framer-editorbar|[^`]*\.\.\.)", s5):
            counts["selector_debris_s5"] += 1
        if re.search(r"`transition:\s*(?:none|0s)\b", s5, re.I):
            counts["transition_none_s5"] += 1

        if "Dynamic Hero Entry Choreography" in s7 and "0ms–900ms" in s7:
            counts["has_dynamic_hero_motion_s7"] += 1

    return counts


def compute_quality_note(slug: str, computed: dict) -> Optional[str]:
    notes: List[str] = []
    adir = TARGETS_DIR / slug / "assets"
    d1 = adir / "desktop-step-01.webp"
    m1 = adir / "mobile-step-01.webp"
    if d1.exists():
        dm = compute_png_visual_metrics(d1, top_fold_height=900)
        if dm.get("valid") and dm["gray_std"] < 8.0 and dm["edge_density"] < 0.003:
            notes.append(f"desktop hero step-01 frame low-signal/fade-in (std={dm['gray_std']})")
    if m1.exists():
        mm = compute_png_visual_metrics(m1, top_fold_height=844)
        if mm.get("valid") and mm["gray_std"] < 8.0 and mm["edge_density"] < 0.003:
            notes.append(f"mobile hero step-01 frame low-signal/fade-in (std={mm['gray_std']})")
    vis_sample = str((computed or {}).get("visibleTextSample") or "")
    vis_len = ((computed or {}).get("domMetrics") or {}).get("visibleTextLen")
    pre_hit = detect_preloader_text(vis_sample, vis_len)
    if pre_hit:
        notes.append(f"preloader text observed during capture ({pre_hit})")
    if not notes:
        return None
    return "; ".join(notes)


def main() -> None:
    parser = argparse.ArgumentParser(description="Deterministic catalog v3 hygiene & motion backfill")
    parser.add_argument("--slugs", type=str, default=None, help="Optional comma-separated subset of slugs")
    parser.add_argument("--dry-run", action="store_true", help="Only measure metrics without writing files")
    args = parser.parse_args()

    all_dirs = sorted(p.name for p in TARGETS_DIR.iterdir() if p.is_dir())
    live_slugs = [s for s in all_dirs if not is_blocked_target(s)]
    if args.slugs:
        wanted = {s.strip() for s in args.slugs.split(",") if s.strip()}
        live_slugs = [s for s in live_slugs if s in wanted]

    t0 = time.time()
    before = measure_catalog_metrics(live_slugs)
    print(f"=== BEFORE BACKFILL ({len(live_slugs)} live targets) ===")
    for k, v in before.items():
        print(f"  {k}: {v}")

    if args.dry_run:
        return

    updated = 0
    errors: List[str] = []
    for idx, slug in enumerate(live_slugs, 1):
        try:
            meta, computed, dom_text, full_css, soup = load_raw_bundle(slug)
            behavior = load_behavior_bundle(slug)
            adir = TARGETS_DIR / slug / "assets"
            if behavior is not None:
                d_asset = adir / "desktop-journey.webp"
                m_asset = adir / "mobile-journey.webp"
            else:
                d_asset = adir / "desktop.png"
                m_asset = adir / "mobile.png"
            d_dims = get_png_dimensions(d_asset)
            m_dims = get_png_dimensions(m_asset)

            # Ensure desktop modal_luma is available for polarity archetype alignment
            dm = meta.get("desktop_metrics") or {}
            if "modal_luma" not in dm and d_asset.exists():
                d_m = compute_png_visual_metrics(d_asset, top_fold_height=828 if behavior else 900)
                if d_m.get("valid"):
                    meta = dict(meta)
                    meta["desktop_metrics"] = d_m

            q_note = compute_quality_note(slug, computed)
            info = extract_ground_truth(slug, meta, computed, dom_text, full_css, soup, behavior=behavior)
            write_ui_ux_and_blueprint(slug, info, meta, d_dims, m_dims, behavior=behavior, quality_note=q_note)
            updated += 1
            if idx % 50 == 0 or idx == len(live_slugs):
                print(f"  [backfill] {idx}/{len(live_slugs)} updated ({time.time() - t0:.1f}s)", flush=True)
        except Exception as exc:
            errors.append(f"{slug}: {exc}")

    after = measure_catalog_metrics(live_slugs)
    print(f"\n=== AFTER BACKFILL ({updated}/{len(live_slugs)} updated in {time.time() - t0:.1f}s, errors={len(errors)}) ===")
    for k in before:
        print(f"  {k:28s}: {before[k]:4d} -> {after[k]:4d}")
    if errors:
        print("ERRORS:")
        for e in errors[:20]:
            print(" ", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
