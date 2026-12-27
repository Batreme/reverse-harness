import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

REVERSE_HARNESS_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = REVERSE_HARNESS_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from reverse_harness.prompt_composer import (
    DEFAULT_COMPOSER_DB_PATH,
    HERO_ARCHETYPES,
    LAYOUT_ARCHETYPES,
    NOISY_RAW_ACCENTS,
    _classify_beziers,
    _compute_outer_fence,
    _harmonize_palette,
    _normalize_type_scales,
    _parse_bezier_tuple,
    _sanitize_brand_leaks,
    _sanitize_container_max,
    _sanitize_css_length,
    _sanitize_font_stack,
    _sanitize_radii,
    _select_creative_palette,
    compose_master_prompt,
    hex_luma,
    index_behavioral_profiles,
    parse_user_brief,
    retrieve_references,
    validate_composed_prompt,
    wcag_contrast,
)


def _write_fake_target(
    wiki_dir: Path,
    raw_dir: Path,
    slug: str,
    title: str,
    url: str,
    bg_hex: str,
    ink_hex: str,
    accent_hex: str,
    summary: str,
    scroll_libs: list[str],
    display_font: str = "Newsreader Hero",
    body_font: str = "__figtree_6417dc",
    accent_source: str = "computed",
    sec5_extra: str = "",
    keyframes_count: int = 6,
    visible_text_sample: str = "Authentic handcrafted studio showcase with detailed project outcomes and navigation.",
    extra_bp_lines: str = "",
    extra_fm: str = "",
) -> None:
    tdir = wiki_dir / slug
    adir = tdir / "assets"
    adir.mkdir(parents=True, exist_ok=True)
    (adir / "desktop-journey.webp").write_bytes(b"RIFF\x00\x00\x00\x00WEBP")
    (adir / "mobile-journey.webp").write_bytes(b"RIFF\x00\x00\x00\x00WEBP")

    bp = f"""---
title: "UI Prompt Blueprint: {slug}"
status: analyzed
capture: live
capture_tier: tier1_fast
capture_mode: behavioral_journey_v2
asset_format: webp
{extra_fm}archetype: "{'Light' if hex_luma(bg_hex) >= 110 else 'Dark'}-Substrate Editorial System"
---

# UI Design System & Master Generation Blueprint: {slug}

> **{title}** ({url}) — {summary}

## 2. Spatial Architecture & Modular Grid Mathematics
- **Master Container Bounds**: `96rem`
- **Canvas Lateral Padding & Spacing**: `.125rem` lateral canvas padding with `20px` grid gap
- **Border Radius Scale**: `20px`, `6px`, `9999px`, `3.35544e+07px`, `var(--bad-radius)`.

## 3. Color System, Materiality & Atmospheric Lighting
| Semantic Role | Ground-Truth Value | Extracted Live / CSS Source |
|---|---|---|
| **Primary Canvas Substrate** | `{bg_hex}` | computed |
| **Primary Typography Ink** | `{ink_hex}` | computed |
| **Elevated Surface / Card Substrate** | `#56b6c2` | computed |
| **Interactive Accent / Highlight** | `{accent_hex}` | {accent_source} |
| **Secondary / Muted Copy** | `#9a9a9a` | computed |
| **Structural Hairline Border** | `{accent_hex}` | computed |

## 4. Typographic Scale & Editorial Hierarchy
- **Display Typography**: `{display_font}`.
- **Primary Body Stack**: `{body_font}`.
- **Technical / Metadata Stack**: `JetBrains Mono`.
- **Hero Display (`H1`)**: live computed `h1` (`font-size: 72px`, `font-weight: 500`).
- **Section Heading (`H2`)**: live computed `h2` (`font-size: 40px`, `font-weight: 900`).
- **Body Copy**: live computed `body` (`font-size: 16px`, `font-weight: 400`).

## 5. Choreographed Motion & Interaction Physics
- **Extracted Timing Functions**: `cubic-bezier(.4,0,1,1)`, `cubic-bezier(0.22, 1, 0.36, 1)`.
{sec5_extra}
{extra_bp_lines}
"""
    (tdir / "prompt-blueprint.md").write_text(bp, encoding="utf-8")

    rdir = raw_dir / slug
    rdir.mkdir(parents=True, exist_ok=True)
    beh = {
        "capture_mode": "behavioral_journey_v2",
        "url": url,
        "scroll_driver": "native",
        "scroll_libs": scroll_libs,
        "max_scroll_height": 5400 if keyframes_count > 1 else 900,
        "max_scroll_y_reached": 4500 if keyframes_count > 1 else 0,
        "desktop_keyframes": [{"step": i + 1, "scrollY": i * 800, "scrollPct": i * 16, "activeLandmark": f"Section {i + 1}"} for i in range(keyframes_count)],
        "mobile_keyframes": [{"step": 1}, {"step": 2}, {"step": 3}],
        "ui_probes": {
            "nav_probe": {"triggered": True},
            "hover_probes": [
                {
                    "role": "primary_cta",
                    "changed": True,
                    "diffs": {
                        "backgroundColor": {"from": bg_hex, "to": accent_hex},
                        "borderColor": {"from": bg_hex, "to": accent_hex},
                    },
                    "transitionDuration": "0.25s",
                    "transitionTimingFunction": "ease",
                }
            ],
            "interactive_probe": {"triggered": True},
            "theme_probe": {"changed": False},
        },
        "subpages": [
            {"url": f"{url.rstrip('/')}/work", "category": "listing", "transition_type": "MPA"},
            {"url": f"{url.rstrip('/')}/about", "category": "about", "transition_type": "MPA"},
        ],
    }
    (rdir / "behavior.json").write_text(json.dumps(beh), encoding="utf-8")
    comp = {
        "effectiveBgHex": bg_hex,
        "visibleTextSample": visible_text_sample,
        "domMetrics": {"visibleTextLen": len(visible_text_sample)},
        "rootVars": {"--brand-bg": bg_hex, "--brand-ink": ink_hex},
    }
    (rdir / "computed_styles.json").write_text(json.dumps(comp), encoding="utf-8")


class TestUIPromptComposer(unittest.TestCase):
    def test_parse_user_brief_word_boundaries_negation_motion_tiers_and_engines(self):
        # Word boundaries: "ai" must NOT fire on "waiter"/"paint"; "lightweight" must NOT trigger light polarity
        intent_waiter = parse_user_brief("a lightweight waiter app to maintain paint inventory")
        self.assertNotIn("ai-tech", intent_waiter.verticals)
        self.assertIsNone(intent_waiter.polarity)

        # Negation: "not dark" must NOT trigger dark polarity
        intent_neg = parse_user_brief("modern design studio website, not dark, no webgl")
        self.assertNotEqual(intent_neg.polarity, "dark")
        self.assertFalse(intent_neg.wants_webgl)

        # Minimal aesthetic vs explicit zero motion decoupling:
        # "minimal editorial luxury" -> motion_level="minimal" (zero parallax) + motion_tier="refined" + framer-motion!
        intent_ceramics = parse_user_brief("Minimal editorial light luxury e-commerce storefront for handmade ceramics")
        self.assertEqual(intent_ceramics.motion_level, "minimal")
        self.assertEqual(intent_ceramics.motion_tier, "refined")
        self.assertEqual(intent_ceramics.motion_engine, "framer-motion")

        # Explicit "zero motion" / "calm static site" -> motion_tier="none" + css-minimal!
        intent_zero = parse_user_brief("calm static site, zero motion")
        self.assertEqual(intent_zero.motion_level, "minimal")
        self.assertEqual(intent_zero.motion_tier, "none")
        self.assertEqual(intent_zero.motion_engine, "css-minimal")

        # Explicit "subtle motion" -> refined
        intent_subtle = parse_user_brief("minimal, subtle motion portfolio")
        self.assertEqual(intent_subtle.motion_level, "minimal")
        self.assertEqual(intent_subtle.motion_tier, "refined")

        # "vue" word-boundary fix
        self.assertIsNone(parse_user_brief("revue editorial magazine").stack)
        self.assertIn("Vue", parse_user_brief("editorial magazine in Vue").stack or "")

        # Standard briefs & Framer Motion default + R3F WebGL engine
        intent_studio = parse_user_brief("I want to create cool, modern, light, motion hero app for my design studio")
        self.assertEqual(intent_studio.polarity, "light")
        self.assertEqual(intent_studio.motion_level, "high")
        self.assertEqual(intent_studio.motion_tier, "expressive")
        self.assertEqual(intent_studio.motion_engine, "framer-motion")
        self.assertEqual(intent_studio.hero_style, "choreographed-motion-hero")
        self.assertIn(intent_studio.hero_archetype, HERO_ARCHETYPES)
        self.assertIn(intent_studio.layout_archetype, LAYOUT_ARCHETYPES)
        self.assertIn("design-studio", intent_studio.verticals)
        self.assertIsNone(intent_studio.stack)

        intent_ai = parse_user_brief("Build a dark obsidian WebGL 3D AI robotics platform in Next.js")
        self.assertEqual(intent_ai.polarity, "dark")
        self.assertTrue(intent_ai.wants_webgl)
        self.assertEqual(intent_ai.motion_tier, "cinematic")
        self.assertEqual(intent_ai.motion_engine, "r3f-framer")
        self.assertEqual(intent_ai.hero_style, "webgl-interactive-hero")
        self.assertEqual(intent_ai.hero_archetype, "webgl-spatial-cockpit")
        self.assertEqual(intent_ai.layout_archetype, "spatial-webgl-cockpit")
        self.assertIn("ai-tech", intent_ai.verticals)
        self.assertIn("Next.js", intent_ai.stack or "")

        # Explicit GSAP brief selects gsap-lenis; Astro/SvelteKit selects non-React engine
        self.assertEqual(parse_user_brief("kinetic agency site with GSAP and Lenis").motion_engine, "gsap-lenis")
        self.assertEqual(parse_user_brief("motion studio in Astro").motion_engine, "gsap-lenis")
        self.assertEqual(parse_user_brief("design studio", motion_engine_override="framer-lenis").motion_engine, "framer-lenis")
        with self.assertRaises(ValueError):
            parse_user_brief("design studio", motion_engine_override="unknown-engine")

    def test_wcag_contrast_radii_container_fonts_beziers_accents_and_fencing(self):
        # WCAG contrast harmonization fixes low-contrast yellow/blue accents and muted text
        pal = _harmonize_palette("#f5f5f5", "#111111", "#56b6c2", "#9a9a9a", "#007bff", "#f1c40f", avoid_garish_accent=True)
        self.assertGreaterEqual(wcag_contrast(pal["ink_hex"], pal["bg_hex"]), 4.5)
        self.assertGreaterEqual(wcag_contrast(pal["muted_hex"], pal["bg_hex"]), 4.5)
        self.assertGreaterEqual(wcag_contrast(pal["muted_hex"], pal["surface_hex"]), 4.5)
        self.assertGreaterEqual(wcag_contrast(pal["accent_hex"], pal["bg_hex"]), 3.0)
        self.assertGreaterEqual(wcag_contrast(pal["focus_ring"], pal["bg_hex"]), 3.0)
        self.assertNotEqual(pal["surface_hex"], "#56b6c2")
        self.assertNotEqual(pal["border_hex"], "#007bff")

        # Creative palette rejects raw #ff0000 WooCommerce/error red & electric blue on ceramics!
        ceramics_intent = parse_user_brief("Minimal editorial light luxury e-commerce storefront for handmade stoneware ceramics")
        ceramics_refs = [
            {"polarity": "light", "bg_hex": "#ffffff", "ink_hex": "#000000", "surface_hex": "#ffffff", "muted_hex": "#767676", "border_hex": "#e5e5e5", "accent_hex": "#2e5fdc", "accent_source": "computed"},
            {"polarity": "light", "bg_hex": "#f5f4f4", "ink_hex": "#1a1a1a", "surface_hex": "#ffffff", "muted_hex": "#767676", "border_hex": "#d5d8dc", "accent_hex": "#ff0000", "accent_source": ".woocommerce a.remove"},
        ]
        cpal, _ = _select_creative_palette(ceramics_refs, ceramics_intent)
        self.assertNotIn(cpal["accent_hex"], NOISY_RAW_ACCENTS)
        self.assertNotEqual(cpal["accent_hex"], "#2e5fdc")
        self.assertNotEqual(cpal["bg_hex"], "#ffffff")  # Warm bone linen lift for ceramics
        self.assertGreaterEqual(wcag_contrast(cpal["ink_hex"], cpal["bg_hex"]), 4.5)
        self.assertGreaterEqual(wcag_contrast(cpal["accent_hex"], cpal["bg_hex"]), 3.0)

        # Ascending radii without pill text in sm/md
        radii, has_pill = _sanitize_radii(["20px", "6px", "9999px", "3.35544e+07px", "var(--r)"])
        self.assertEqual(radii, ["6px", "20px"])
        self.assertTrue(has_pill)

        # Container max clamped <= 1440px
        self.assertEqual(_sanitize_container_max("96rem"), "1440px")
        self.assertEqual(_sanitize_container_max("none"), "1320px")
        self.assertEqual(_sanitize_css_length(".125rem", min_px=16.0, fallback="24px"), "24px")

        # Font sanitization cleans hashed/proprietary/emoji names & never quotes CSS generics
        self.assertIn("Newsreader", _sanitize_font_stack("Newsreader Hero", role="display"))
        self.assertIn("serif", _sanitize_font_stack("Newsreader Hero", role="display"))
        self.assertIn("Figtree", _sanitize_font_stack("__figtree_6417dc", role="body"))
        self.assertIn("sans-serif", _sanitize_font_stack("__figtree_6417dc", role="body"))
        self.assertIn("Instrument Sans", _sanitize_font_stack("wfont_12345", role="body"))
        self.assertNotIn("emoji", _sanitize_font_stack("Apple Color Emoji", role="display").lower())
        self.assertNotIn("'ui-monospace'", _sanitize_font_stack("ui-monospace, SFMono-Regular, monospace", role="mono"))
        self.assertNotIn("HelveticaNowDisplay", _sanitize_font_stack("HelveticaNowDisplay", role="display"))
        self.assertNotIn("Elios", _sanitize_font_stack("Elios", role="body"))

        # Near-black #000000 canvas lifts #010101 surface & border to visible separation
        dark_pal = _harmonize_palette("#000000", "#ffffff", "#010101", "#010101", "#010101", "#ff5c00")
        self.assertGreaterEqual(abs(hex_luma(dark_pal["surface_hex"]) - hex_luma("#000000")), 10.0)
        self.assertGreaterEqual(abs(hex_luma(dark_pal["border_hex"]) - hex_luma("#000000")), 22.0)

        # Distinct vertical font pairings across contrasting verticals
        self.assertNotEqual(
            _sanitize_font_stack("UnknownDisplay", role="display", vertical="design-studio"),
            _sanitize_font_stack("UnknownDisplay", role="display", vertical="ai-tech"),
        )
        self.assertNotEqual(
            _sanitize_font_stack("UnknownDisplay", role="display", vertical="architecture"),
            _sanitize_font_stack("UnknownDisplay", role="display", vertical="saas"),
        )
        self.assertIn("serif", _sanitize_font_stack("Plus Jakarta Sans", role="display", vertical="ecommerce", mood_keywords=["luxury", "editorial"]))

        # Bezier classification & Framer Motion tuple conversion
        p_calm, _ = _classify_beziers(["cubic-bezier(.795,-.035,0,1)"], allow_overshoot=False)
        self.assertNotIn("-.035", p_calm)
        self.assertEqual(_parse_bezier_tuple("cubic-bezier(0.22, 1, 0.36, 1)"), "[0.22, 1, 0.36, 1]")
        self.assertEqual(_sanitize_css_length("56px", min_px=12.0, max_px=32.0, fallback="24px"), "24px")

        prim, rev = _classify_beziers(["cubic-bezier(.4,0,1,1)", "cubic-bezier(0.34, -0.5, 0.64, 1.4)", "cubic-bezier(0.22, 1, 0.36, 1)"])
        self.assertEqual(rev, "cubic-bezier(0.22, 1, 0.36, 1)")
        prim_ov, rev_ov = _classify_beziers(["cubic-bezier(0.34, -0.5, 0.64, 1.4)"], allow_overshoot=False)
        self.assertNotIn("-0.5", prim_ov)
        self.assertNotIn("-0.5", rev_ov)

        lux_disp = _sanitize_font_stack("PP Neue Montreal", "display", vertical="ecommerce", mood_keywords=["luxury", "editorial"])
        self.assertIn("Instrument Serif", lux_disp)
        h1, h2, _ = _normalize_type_scales("font-size: 12px; font-weight: 500", "font-size: 40px; font-weight: 900", "font-size: 16px")
        self.assertIn("font-weight: 500", h2)
        self.assertIn("clamp(28px,", h2)
        self.assertIn("68px", h1)
        # Display serif font normalizes stray weight 300 to clean 400
        h1_serif, _, _ = _normalize_type_scales("font-size: 86px; font-weight: 300", "font-size: 44px; font-weight: 300", "font-size: 16px", display_font="'Instrument Serif', Georgia, serif")
        self.assertIn("font-weight: 400", h1_serif)

        # Sanitizer removes brand without mangling user brief words; dynamic fence
        refs = [{"slug": "www-anduril-com", "url": "https://www.anduril.com/", "title": "Anduril Industries"}]
        sanitized = _sanitize_brand_leaks("Built like anduril.com and Anduril Industries", refs, user_brief="robotics platform")
        self.assertNotIn("anduril", sanitized.lower())
        self.assertNotIn("[reference-pattern]", sanitized)
        self.assertEqual(_compute_outer_fence("contains ```` four ticks"), "`````")

    def test_isolated_fixture_index_r4_1_roundtrip_low_signal_filter_and_creative_synthesis(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wiki_dir = root / "wiki" / "targets"
            raw_dir = root / "raw"
            db_path = root / "prompt_composer.sqlite"
            _write_fake_target(
                wiki_dir, raw_dir, "alpha-studio-com", "Alpha Creative", "https://alpha-studio.com",
                "#f5f4f0", "#111111", "#ff0000", "Light brand and motion design studio with kinetic work",
                ["Lenis"], display_font="PP Neue Montreal", body_font="__figtree_6417dc",
                accent_source=".woocommerce a.remove",
                sec5_extra="- **Runtime Interaction Engine**: Integrates Framer Motion Layout Physics.",
            )
            _write_fake_target(
                wiki_dir, raw_dir, "beta-ceramics-com", "Beta Ceramics", "https://beta-ceramics.com",
                "#ffffff", "#1a1a1a", "#2e5fdc", "Minimal light stoneware ceramics e-commerce storefront", [],
                display_font="PP Neue Montreal", body_font="BrandonText",
            )
            _write_fake_target(
                wiki_dir, raw_dir, "delta-arch-ch", "Delta Architects", "https://delta-arch.ch",
                "#f7f6f2", "#171814", "#8b5e3c", "Swiss architectural practice and spatial design studio", ["Lenis"],
                display_font="Newsreader Hero", body_font="Work Sans",
            )
            _write_fake_target(
                wiki_dir, raw_dir, "gamma-dark-ai", "Gamma Robotics", "https://gamma-dark.ai",
                "#000000", "#f5f5f7", "#ff3535", "Dark obsidian AI robotics hardware platform", ["Three.js / WebGL"],
                display_font="HelveticaNowDisplay", body_font="Elios",
                accent_source=".errorMessage",
            )
            # Preloader-stuck low-signal target AND capture_quality_note-flagged target must be gated out!
            _write_fake_target(
                wiki_dir, raw_dir, "stuck-preloader-xyz", "Click Anywhere To Enter", "https://stuck-preloader.xyz",
                "#ffffff", "#000000", "#0000ee", "CLICK ANYWHERE TO ENTER WITH SOUND", [],
                keyframes_count=1, visible_text_sample="CLICK ANYWHERE TO ENTER WITH SOUND",
            )
            _write_fake_target(
                wiki_dir, raw_dir, "blank-hero-flagged", "Blank Hero Studio", "https://blank-hero-flagged.com",
                "#ffffff", "#111111", "#1d4ed8", "Light design studio with blank hero frame", ["Lenis"],
                extra_fm='capture_quality_note: "desktop hero step-01 frame low-signal/fade-in (std=0.0)"\n',
            )

            stats = index_behavioral_profiles(wiki_targets_dir=wiki_dir, raw_dir=raw_dir, db_path=db_path)
            self.assertEqual(stats["indexed"], 6)
            self.assertEqual(stats["light"], 5)
            self.assertEqual(stats["dark"], 1)
            self.assertEqual(stats["low_signal_flagged"], 2)

            # Verify R4-1 SQLite round-trip: raw font preserved in DB + Section 5 Framer Motion fused!
            conn = sqlite3.connect(str(db_path))
            row = conn.execute("SELECT profile_json FROM target_profiles WHERE slug='alpha-studio-com'").fetchone()
            conn.close()
            alpha_prof = json.loads(row[0])
            self.assertEqual(alpha_prof["display_font"], "PP Neue Montreal")
            self.assertIn("Framer Motion", alpha_prof["scroll_libs"])

            # Low-signal preloader & capture_quality_note targets are excluded from top-3 light retrieval
            light_refs = retrieve_references("light design studio with motion", top_k=3, db_path=db_path)
            self.assertNotIn("stuck-preloader-xyz", [r["slug"] for r in light_refs])
            self.assertNotIn("blank-hero-flagged", [r["slug"] for r in light_refs])

            # Hard polarity lock raises when insufficient dark targets exist
            with self.assertRaises(ValueError):
                retrieve_references("dark obsidian AI platform", top_k=2, db_path=db_path)

            # Minimal luxury ceramics brief: refined Framer Motion, warm linen bg, terracotta accent (not #2e5fdc),
            # Instrument Serif (from R4-1 dynamic sanitization of PP Neue Montreal), zero heavy parallax, no Tailwind leak
            res = compose_master_prompt(
                "Minimal editorial light luxury e-commerce storefront for handmade stoneware ceramics",
                top_k=2, db_path=db_path, wiki_targets_dir=wiki_dir, playbooks_dir=root / "none",
            )
            self.assertTrue(res["validation"]["ok"], res["validation"]["issues"])
            fp = res["fenced_prompt"]
            self.assertEqual(res["intent"]["motion_tier"], "refined")
            self.assertEqual(res["intent"]["layout_archetype"], "luxury-atelier-commerce")
            self.assertIn("ATELIER PRODUCT SPOTLIGHT HERO", fp)
            self.assertIn("Instrument Serif", fp)
            self.assertIn("MotionConfig", fp)
            self.assertIn("layoutId", fp)
            self.assertIn("AnimatePresence", fp)
            self.assertIn("Signature Interactive Centerpiece", fp)
            self.assertNotIn("#2e5fdc", fp)
            self.assertNotIn("#ff0000", fp)
            self.assertNotIn("full-bleed kinetic visual moments", fp)
            self.assertNotIn("±5% vertical travel", fp)
            self.assertNotIn("backgroundColor", fp)
            self.assertNotIn("aspect-[3/4]", fp)  # stack-agnostic uses CSS aspect-ratio

            # Next.js dark WebGL brief: r3f-framer, 0-1200ms timeline, useScroll/useTransform, non-error accent
            res_next = compose_master_prompt(
                "Dark obsidian WebGL 3D AI robotics platform in Next.js",
                top_k=1, db_path=db_path, wiki_targets_dir=wiki_dir, playbooks_dir=root / "none",
            )
            self.assertTrue(res_next["validation"]["ok"], res_next["validation"]["issues"])
            fp_next = res_next["fenced_prompt"]
            self.assertEqual(res_next["intent"]["motion_engine"], "r3f-framer")
            self.assertIn("0ms–120ms", fp_next)
            self.assertIn("useScroll", fp_next)
            self.assertIn("useTransform", fp_next)
            self.assertIn("Client-side soft route transitions", fp_next)
            self.assertNotIn("#ff3535", fp_next)  # Error accent replaced with clean phosphor accent

            # Architecture brief: 0px tectonic corners, dual Grid <-> Tabular index, Newsreader
            res_arch = compose_master_prompt(
                "Austere Swiss architectural practice with dual elevation grid and tabular index in Next.js",
                top_k=2, db_path=db_path, wiki_targets_dir=wiki_dir, playbooks_dir=root / "none",
            )
            self.assertTrue(res_arch["validation"]["ok"], res_arch["validation"]["issues"])
            self.assertEqual(res_arch["intent"]["layout_archetype"], "tectonic-architectural-grid")
            self.assertIn("--radius-sm: 0px;", res_arch["fenced_prompt"])
            self.assertIn("mix-blend-mode: difference", res_arch["fenced_prompt"])

            # Distinct layout archetypes across contrasting verticals
            self.assertEqual(
                len({res["intent"]["layout_archetype"], res_next["intent"]["layout_archetype"], res_arch["intent"]["layout_archetype"]}),
                3,
            )

            # Live-site feedback: useReducedMotion pairing, refined hero calibration, optical-frame scrim
            self.assertIn("useReducedMotion", fp)
            self.assertIn("delay: 0, duration: 0.15", fp)
            self.assertIn("delayChildren: 0.18", fp)
            self.assertIn('y: "44%"', fp)
            self.assertIn("top gradient scrim", res_arch["fenced_prompt"])
            self.assertIn("useReducedMotion", res_next["fenced_prompt"])
            self.assertIn('y: "105%"', res_next["fenced_prompt"])

        # Explicit zero-motion brief enforces css-minimal without Framer Motion boilerplate
            res_zero = compose_master_prompt(
                "Calm static design studio website, zero motion",
                top_k=2, db_path=db_path, wiki_targets_dir=wiki_dir, playbooks_dir=root / "none",
            )
            self.assertTrue(res_zero["validation"]["ok"], res_zero["validation"]["issues"])
            self.assertEqual(res_zero["intent"]["motion_tier"], "none")
            self.assertEqual(res_zero["intent"]["motion_engine"], "css-minimal")

            # PR Review regressions: css-minimal override clamps tier/level; css-scroll & gsap-lenis emit zero Framer/GSAP leaks
            res_min_override = compose_master_prompt(
                "Modern light design studio with dynamic hero",
                motion_engine="css-minimal",
                top_k=2, db_path=db_path, wiki_targets_dir=wiki_dir, playbooks_dir=root / "none",
            )
            self.assertTrue(res_min_override["validation"]["ok"], res_min_override["validation"]["issues"])
            self.assertEqual(res_min_override["intent"]["motion_tier"], "none")
            self.assertEqual(res_min_override["intent"]["motion_level"], "minimal")
            for bad_tok in ("MotionConfig", "useMotionValue", "useScroll", "AnimatePresence", "layoutId", "ScrollTrigger", "gsap"):
                self.assertNotIn(bad_tok.lower(), res_min_override["fenced_prompt"].lower())

            res_astro_min = compose_master_prompt(
                "Minimal editorial light studio website in Astro",
                top_k=2, db_path=db_path, wiki_targets_dir=wiki_dir, playbooks_dir=root / "none",
            )
            self.assertTrue(res_astro_min["validation"]["ok"], res_astro_min["validation"]["issues"])
            self.assertEqual(res_astro_min["intent"]["motion_engine"], "css-scroll")
            self.assertIn("animation-timeline", res_astro_min["fenced_prompt"])
            for bad_tok in ("MotionConfig", "useMotionValue", "useScroll", "AnimatePresence", "layoutId", "ScrollTrigger", "gsap"):
                self.assertNotIn(bad_tok.lower(), res_astro_min["fenced_prompt"].lower())

            res_gsap = compose_master_prompt(
                "Modern light design studio with GSAP and Lenis",
                top_k=2, db_path=db_path, wiki_targets_dir=wiki_dir, playbooks_dir=root / "none",
            )
            self.assertTrue(res_gsap["validation"]["ok"], res_gsap["validation"]["issues"])
            self.assertEqual(res_gsap["intent"]["motion_engine"], "gsap-lenis")
            self.assertIn("gsap.matchMedia()", res_gsap["fenced_prompt"])
            self.assertIn("ScrollTrigger", res_gsap["fenced_prompt"])
            for bad_tok in ("MotionConfig", "useMotionValue", "useScroll", "AnimatePresence", "layoutId"):
                self.assertNotIn(bad_tok, res_gsap["fenced_prompt"])

    def test_pr_review_regressions_palette_fonts_empty_brief_and_validator(self):
        # Empty / whitespace-only brief raises ValueError
        for empty_b in ("", "   \n\t  "):
            with self.assertRaises(ValueError):
                parse_user_brief(empty_b)

        # Multi-family font stack falls through unknown first family to recognized fallback
        resolved = _sanitize_font_stack("CustomUnknownBrand, 'Space Grotesk', sans-serif", role="display", vertical="design-studio")
        self.assertIn("Space Grotesk", resolved)

        # _harmonize_palette on mid-luma chromatic & neutral backgrounds passes all WCAG AA + surface/border invariants
        for bg_hex in ("#ff2f11", "#f3670e", "#707070"):
            with self.subTest(bg_hex=bg_hex):
                pal = _harmonize_palette(bg_hex, "#ffffff", bg_hex, "#888888", bg_hex, "#00ff00")
                self.assertGreaterEqual(wcag_contrast(pal["ink_hex"], pal["bg_hex"]), 4.5)
                self.assertGreaterEqual(wcag_contrast(pal["ink_hex"], pal["surface_hex"]), 4.5)
                self.assertGreaterEqual(wcag_contrast(pal["muted_hex"], pal["bg_hex"]), 4.5)
                self.assertGreaterEqual(wcag_contrast(pal["muted_hex"], pal["surface_hex"]), 4.5)
                self.assertGreaterEqual(wcag_contrast(pal["accent_hex"], pal["bg_hex"]), 3.0)
                self.assertGreaterEqual(wcag_contrast(pal["focus_ring"], pal["bg_hex"]), 3.0)
                self.assertGreaterEqual(abs(hex_luma(pal["surface_hex"]) - hex_luma(pal["bg_hex"])), 8.0)
                self.assertGreaterEqual(abs(hex_luma(pal["border_hex"]) - hex_luma(pal["bg_hex"])), 18.0)
                self.assertGreaterEqual(wcag_contrast(pal["border_hex"], pal["bg_hex"]), 1.28)

        # Validator rejects leaked GSAP/Framer tokens in css-scroll and css-minimal prompts
        fake_css_scroll = {
            "brief": "minimal Astro studio",
            "intent": {
                "polarity": "light",
                "motion_level": "minimal",
                "motion_tier": "refined",
                "motion_engine": "css-scroll",
                "raw_brief": "minimal Astro studio",
                "stack": "Astro",
            },
            "references": [],
            "fenced_prompt": (
                "## 1. Visual Persona\n"
                "Signature Interactive Centerpiece with 0ms–950ms entry, gsap.matchMedia(), ScrollTrigger, "
                "and <MotionConfig reducedMotion=\"user\"> with layoutId.\n"
                ":root {\n"
                "  --canvas-bg: #f6f4f0;\n"
                "  --surface-elevated: #ece9e3;\n"
                "  --ink-primary: #141413;\n"
                "  --ink-muted: #575652;\n"
                "  --accent-primary: #2d5a4c;\n"
                "  --focus-ring: #2d5a4c;\n"
                "  --hairline-border: #cfcbc2;\n"
                "  --radius-sm: 4px;\n"
                "  --radius-md: 8px;\n"
                "  --container-max: 1320px;\n"
                "}\n"
            ),
        }
        val = validate_composed_prompt(fake_css_scroll)
        self.assertFalse(val["ok"])
        joined = "\n".join(val["issues"])
        self.assertIn("GSAP/ScrollTrigger token", joined)
        self.assertIn("Framer Motion primitive", joined)

    def test_validator_catches_all_part_a_hard_fails(self):
        fake = {
            "brief": "light studio",
            "intent": {
                "polarity": "light",
                "motion_level": "high",
                "motion_tier": "expressive",
                "motion_engine": "framer-motion",
                "raw_brief": "light studio",
                "stack": None,
            },
            "references": [{"slug": "example-studio-com", "url": "https://example-studio.com", "title": "Example Studio"}],
            "fenced_prompt": (
                "## 1. Visual Persona\n"
                "Modern clean interface for example-studio-com with Lorem ipsum and [reference-pattern] aspect-[4/3].\n"
                ":root {\n"
                "  --canvas-bg: #ffffff;\n"
                "  --surface-elevated: #f5f5f5;\n"
                "  --ink-primary: #cccccc;\n"
                "  --ink-muted: #dddddd;\n"
                "  --accent-primary: #ff0000;\n"
                "  --focus-ring: #f1c40f;\n"
                "  --radius-sm: 20px;\n"
                "  --radius-md: 8px;\n"
                "  --container-max: 96rem;\n"
                "}\n"
            ),
        }
        val = validate_composed_prompt(fake)
        self.assertFalse(val["ok"])
        joined = "\n".join(val["issues"])
        self.assertIn("WCAG AA failure", joined)
        self.assertIn("WCAG non-text failure", joined)
        self.assertIn("Noisy raw browser/error accent", joined)
        self.assertIn("Inverted radius tokens", joined)
        self.assertIn("exceeds 1440px", joined)
        self.assertIn("[reference-pattern]", joined)
        self.assertIn("AI-slop", joined)
        self.assertIn("Missing required Framer Motion primitive", joined)
        self.assertIn("Missing staged hero entry timeline", joined)
        self.assertIn("Tailwind utility class leaked", joined)
        self.assertIn("Signature Interactive Centerpiece", joined)

    @unittest.skipUnless(DEFAULT_COMPOSER_DB_PATH.exists(), "Live prompt_composer.sqlite not built")
    def test_compose_four_diverse_briefs_against_live_index(self):
        briefs = [
            ("Create a cool, modern, light, dynamic motion hero app for my brand & motion design studio in Next.js with Framer Motion", "light", "asymmetric-kinetic-studio"),
            ("Dark obsidian WebGL 3D interactive showcase for an autonomous robotics hardware company in Next.js", "dark", "spatial-webgl-cockpit"),
            ("Minimal editorial light luxury e-commerce storefront for handmade stoneware ceramics in Next.js", "light", "luxury-atelier-commerce"),
            ("Austere Swiss architectural practice & spatial R&D portfolio with dual elevation grid and tabular project index in Next.js", None, "tectonic-architectural-grid"),
        ]
        seen_layouts = set()
        seen_display_fonts = set()
        for brief, expected_polarity, expected_layout in briefs:
            with self.subTest(brief=brief):
                res = compose_master_prompt(brief=brief, top_k=4)
                val = res["validation"]
                self.assertTrue(val["ok"], f"Validation failed for '{brief}': {val['issues']}")
                self.assertEqual(len(res["references"]), 4)
                self.assertEqual(res["intent"]["layout_archetype"], expected_layout)
                seen_layouts.add(expected_layout)
                primary = res["references"][0]
                for ref in res["references"]:
                    if expected_polarity:
                        self.assertEqual(ref["polarity"], expected_polarity)
                    else:
                        self.assertEqual(ref["polarity"], primary["polarity"])
                self.assertFalse(primary["is_shallow"], f"Primary ref {primary['slug']} should not be shallow")
                # Extract display font from fenced prompt
                fp = res["fenced_prompt"]
                for line in fp.splitlines():
                    if "--font-display:" in line:
                        seen_display_fonts.add(line.strip())
                self.assertIn("MotionConfig", fp)
                self.assertIn("Signature Interactive Centerpiece", fp)
                self.assertIn("0ms–", fp)
        self.assertEqual(len(seen_layouts), 4)
        self.assertGreaterEqual(len(seen_display_fonts), 3)


if __name__ == "__main__":
    unittest.main()
