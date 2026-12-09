import json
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
    _classify_beziers,
    _compute_outer_fence,
    _harmonize_palette,
    _normalize_type_scales,
    _sanitize_brand_leaks,
    _sanitize_container_max,
    _sanitize_css_length,
    _sanitize_font_stack,
    _sanitize_radii,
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
archetype: "{'Light' if hex_luma(bg_hex) >= 110 else 'Dark'}-Substrate Editorial System"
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
| **Interactive Accent / Highlight** | `{accent_hex}` | computed |
| **Secondary / Muted Copy** | `#9a9a9a` | computed |
| **Structural Hairline Border** | `{accent_hex}` | computed |

## 4. Typographic Scale & Editorial Hierarchy
- **Display Typography**: `Newsreader Hero`.
- **Primary Body Stack**: `__figtree_6417dc`.
- **Technical / Metadata Stack**: `JetBrains Mono`.
- **Hero Display (`H1`)**: live computed `h1` (`font-size: 72px`, `font-weight: 500`).
- **Section Heading (`H2`)**: live computed `h2` (`font-size: 40px`, `font-weight: 900`).
- **Body Copy**: live computed `body` (`font-size: 16px`, `font-weight: 400`).

## 5. Choreographed Motion & Interaction Physics
- **Extracted Timing Functions**: `cubic-bezier(.4,0,1,1)`, `cubic-bezier(0.22, 1, 0.36, 1)`.
"""
    (tdir / "prompt-blueprint.md").write_text(bp, encoding="utf-8")

    rdir = raw_dir / slug
    rdir.mkdir(parents=True, exist_ok=True)
    beh = {
        "capture_mode": "behavioral_journey_v2",
        "url": url,
        "scroll_driver": "native",
        "scroll_libs": scroll_libs,
        "max_scroll_height": 5400,
        "max_scroll_y_reached": 4500,
        "desktop_keyframes": [{"step": i, "scrollY": i * 800, "scrollPct": i * 16} for i in range(6)],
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


class TestUIPromptComposer(unittest.TestCase):
    def test_parse_user_brief_word_boundaries_negation_and_minimal_motion(self):
        # F2: "ai" must NOT fire on "waiter"/"paint"; "lightweight" must NOT trigger light polarity
        intent_waiter = parse_user_brief("a lightweight waiter app to maintain paint inventory")
        self.assertNotIn("ai-tech", intent_waiter.verticals)
        self.assertIsNone(intent_waiter.polarity)

        # F3: negation "not dark" must NOT trigger dark polarity
        intent_neg = parse_user_brief("modern design studio website, not dark, no webgl")
        self.assertNotEqual(intent_neg.polarity, "dark")
        self.assertFalse(intent_neg.wants_webgl)

        # S3: "subtle motion" and "zero motion" MUST produce motion_level="minimal"
        self.assertEqual(parse_user_brief("minimal, subtle motion portfolio").motion_level, "minimal")
        self.assertEqual(parse_user_brief("calm static site, zero motion").motion_level, "minimal")

        # S13: "vue" word-boundary fix
        self.assertIsNone(parse_user_brief("revue editorial magazine").stack)
        self.assertIn("Vue", parse_user_brief("editorial magazine in Vue").stack or "")

        # Standard briefs
        intent_studio = parse_user_brief("I want to create cool, modern, light, motion hero app for my design studio")
        self.assertEqual(intent_studio.polarity, "light")
        self.assertEqual(intent_studio.motion_level, "high")
        self.assertEqual(intent_studio.hero_style, "choreographed-motion-hero")
        self.assertIn("design-studio", intent_studio.verticals)
        self.assertIsNone(intent_studio.stack)

        intent_ai = parse_user_brief("Build a dark obsidian WebGL 3D AI robotics platform in Next.js")
        self.assertEqual(intent_ai.polarity, "dark")
        self.assertTrue(intent_ai.wants_webgl)
        self.assertEqual(intent_ai.hero_style, "webgl-interactive-hero")
        self.assertIn("ai-tech", intent_ai.verticals)
        self.assertIn("Next.js", intent_ai.stack or "")

    def test_wcag_contrast_radii_container_fonts_beziers_and_fencing(self):
        # S1/S2/H2/N2: WCAG contrast harmonization fixes low-contrast yellow/blue accents and muted text
        pal = _harmonize_palette("#f5f5f5", "#111111", "#56b6c2", "#9a9a9a", "#007bff", "#f1c40f", avoid_garish_accent=True)
        self.assertGreaterEqual(wcag_contrast(pal["ink_hex"], pal["bg_hex"]), 4.5)
        self.assertGreaterEqual(wcag_contrast(pal["muted_hex"], pal["bg_hex"]), 4.5)
        self.assertGreaterEqual(wcag_contrast(pal["muted_hex"], pal["surface_hex"]), 4.5)
        self.assertGreaterEqual(wcag_contrast(pal["accent_hex"], pal["bg_hex"]), 3.0)
        self.assertGreaterEqual(wcag_contrast(pal["focus_ring"], pal["bg_hex"]), 3.0)
        self.assertNotEqual(pal["surface_hex"], "#56b6c2")
        self.assertNotEqual(pal["border_hex"], "#007bff")

        # H1/N3/S5: Ascending radii without pill text in sm/md
        radii, has_pill = _sanitize_radii(["20px", "6px", "9999px", "3.35544e+07px", "var(--r)"])
        self.assertEqual(radii, ["6px", "20px"])
        self.assertTrue(has_pill)

        # S9: Container max clamped <= 1440px
        self.assertEqual(_sanitize_container_max("96rem"), "1440px")
        self.assertEqual(_sanitize_container_max("none"), "1320px")
        self.assertEqual(_sanitize_css_length(".125rem", min_px=16.0, fallback="24px"), "24px")

        # S6/H4/N6/R2-1/R2-2: Font sanitization cleans hashed/proprietary/emoji names & never quotes CSS generics
        self.assertIn("Newsreader", _sanitize_font_stack("Newsreader Hero", role="display"))
        self.assertIn("serif", _sanitize_font_stack("Newsreader Hero", role="display"))
        self.assertIn("Figtree", _sanitize_font_stack("__figtree_6417dc", role="body"))
        self.assertIn("sans-serif", _sanitize_font_stack("__figtree_6417dc", role="body"))
        self.assertIn("Instrument Sans", _sanitize_font_stack("wfont_12345", role="body"))
        self.assertNotIn("emoji", _sanitize_font_stack("Apple Color Emoji", role="display").lower())
        self.assertNotIn("'ui-monospace'", _sanitize_font_stack("ui-monospace, SFMono-Regular, monospace", role="mono"))
        self.assertNotIn("HelveticaNowDisplay", _sanitize_font_stack("HelveticaNowDisplay", role="display"))
        self.assertNotIn("Elios", _sanitize_font_stack("Elios", role="body"))

        # R2-3: Near-black #000000 canvas lifts #010101 surface & border to visible separation
        dark_pal = _harmonize_palette("#000000", "#ffffff", "#010101", "#010101", "#010101", "#ff3535")
        self.assertGreaterEqual(abs(hex_luma(dark_pal["surface_hex"]) - hex_luma("#000000")), 10.0)
        self.assertGreaterEqual(abs(hex_luma(dark_pal["border_hex"]) - hex_luma("#000000")), 22.0)

        # R3-1/R3-3: Distinct vertical font pairings; negative-y bezier rejected unless playful; grid_gap <= 32px
        self.assertNotEqual(
            _sanitize_font_stack("UnknownDisplay", role="display", vertical="design-studio"),
            _sanitize_font_stack("UnknownDisplay", role="display", vertical="ai-tech"),
        )
        self.assertIn("serif", _sanitize_font_stack("Plus Jakarta Sans", role="display", vertical="ecommerce", mood_keywords=["luxury", "editorial"]))
        p_calm, _ = _classify_beziers(["cubic-bezier(.795,-.035,0,1)"], allow_overshoot=False)
        self.assertNotIn("-.035", p_calm)
        self.assertEqual(_sanitize_css_length("56px", min_px=12.0, max_px=32.0, fallback="24px"), "24px")

        # F10/F11/R2-5/R3-3: Ease-in & negative-y overshoot rejected for reveals; H2 floor >=28px & weight <= H1; <36px eyebrow H1 gets display floor >=56px
        prim, rev = _classify_beziers(["cubic-bezier(.4,0,1,1)", "cubic-bezier(0.34, -0.5, 0.64, 1.4)", "cubic-bezier(0.22, 1, 0.36, 1)"])
        self.assertEqual(rev, "cubic-bezier(0.22, 1, 0.36, 1)")
        prim_ov, rev_ov = _classify_beziers(["cubic-bezier(0.34, -0.5, 0.64, 1.4)"], allow_overshoot=False)
        self.assertNotIn("-0.5", prim_ov)
        self.assertNotIn("-0.5", rev_ov)
        # R3-1/R4-1: Luxury/editorial mood elevates plain sans scraped font on ecommerce to Instrument Serif
        lux_disp = _sanitize_font_stack("PP Neue Montreal", "display", vertical="ecommerce", mood_keywords=["luxury", "editorial"])
        self.assertIn("Instrument Serif", lux_disp)
        h1, h2, _ = _normalize_type_scales("font-size: 12px; font-weight: 500", "font-size: 40px; font-weight: 900", "font-size: 16px")
        self.assertIn("font-weight: 500", h2)
        self.assertIn("clamp(28px,", h2)
        self.assertIn("68px", h1)

        # S10/N7/F14: Sanitizer removes brand without mangling user brief words; dynamic fence
        refs = [{"slug": "www-anduril-com", "url": "https://www.anduril.com/", "title": "Anduril Industries"}]
        sanitized = _sanitize_brand_leaks("Built like anduril.com and Anduril Industries", refs, user_brief="robotics platform")
        self.assertNotIn("anduril", sanitized.lower())
        self.assertNotIn("[reference-pattern]", sanitized)
        self.assertEqual(_compute_outer_fence("contains ```` four ticks"), "`````")

    def test_isolated_fixture_index_polarity_lock_minimal_motion_and_wireframes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wiki_dir = root / "wiki" / "targets"
            raw_dir = root / "raw"
            db_path = root / "prompt_composer.sqlite"
            _write_fake_target(
                wiki_dir, raw_dir, "alpha-studio-com", "Alpha Creative", "https://alpha-studio.com",
                "#ffffff", "#111111", "#91befc", "Light design studio with GSAP motion", ["GSAP", "Lenis"],
            )
            _write_fake_target(
                wiki_dir, raw_dir, "beta-ceramics-com", "Beta Ceramics", "https://beta-ceramics.com",
                "#f5f5f5", "#1a1a1a", "#f1c40f", "Minimal light ceramics e-commerce storefront", [],
            )
            _write_fake_target(
                wiki_dir, raw_dir, "gamma-dark-ai", "Gamma Robotics", "https://gamma-dark.ai",
                "#0a0a0c", "#f5f5f7", "#a22bff", "Dark obsidian AI robotics hardware platform", ["Three.js / WebGL"],
            )
            stats = index_behavioral_profiles(wiki_targets_dir=wiki_dir, raw_dir=raw_dir, db_path=db_path)
            self.assertEqual(stats["indexed"], 3)
            self.assertEqual(stats["light"], 2)
            self.assertEqual(stats["dark"], 1)

            # Hard polarity lock raises when insufficient dark targets exist
            with self.assertRaises(ValueError):
                retrieve_references("dark obsidian AI platform", top_k=2, db_path=db_path)

            # Minimal e-commerce brief: WCAG contrast fixed, ascending radii, <=1440px container, no parallax/kinetic
            res = compose_master_prompt(
                "Minimal light ceramics e-commerce storefront",
                top_k=2, db_path=db_path, wiki_targets_dir=wiki_dir, playbooks_dir=root / "none",
            )
            self.assertTrue(res["validation"]["ok"], res["validation"]["issues"])
            fp = res["fenced_prompt"]
            self.assertIn("PRODUCT LISTING GRID", fp)
            self.assertIn("--radius-sm: 6px;", fp)
            self.assertIn("--radius-md: 20px;", fp)
            self.assertIn("--radius-pill: 9999px;", fp)
            self.assertIn("--container-max: 1440px;", fp)
            self.assertNotIn("full-bleed kinetic visual moments", fp)
            self.assertNotIn("±5% vertical travel", fp)
            self.assertNotIn("backgroundColor", fp)
            self.assertNotIn("aspect-[4/3]", fp)  # stack-agnostic uses CSS aspect-ratio

            # Next.js stack overrides MPA to client-side soft transitions
            res_next = compose_master_prompt(
                "Dark obsidian WebGL 3D AI robotics platform in Next.js",
                top_k=1, db_path=db_path, wiki_targets_dir=wiki_dir, playbooks_dir=root / "none",
            )
            self.assertTrue(res_next["validation"]["ok"], res_next["validation"]["issues"])
            self.assertNotIn("`MPA`", res_next["fenced_prompt"])
            self.assertIn("Client-side soft route transitions", res_next["fenced_prompt"])

    def test_validator_catches_slop_contrast_radii_and_brand_leak(self):
        fake = {
            "brief": "light studio",
            "intent": {"polarity": "light", "motion_level": "minimal", "raw_brief": "light studio"},
            "references": [{"slug": "example-studio-com", "url": "https://example-studio.com", "title": "Example Studio"}],
            "fenced_prompt": (
                "## 1. Visual Persona\n"
                "Modern clean interface for example-studio-com with Lorem ipsum and [reference-pattern].\n"
                ":root {\n"
                "  --canvas-bg: #ffffff;\n"
                "  --surface-elevated: #f5f5f5;\n"
                "  --ink-primary: #cccccc;\n"
                "  --ink-muted: #dddddd;\n"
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
        self.assertIn("Inverted radius tokens", joined)
        self.assertIn("exceeds 1440px", joined)
        self.assertIn("[reference-pattern]", joined)
        self.assertIn("AI-slop", joined)

    @unittest.skipUnless(DEFAULT_COMPOSER_DB_PATH.exists(), "Live prompt_composer.sqlite not built")
    def test_compose_benchmark_briefs_against_live_index(self):
        briefs = [
            ("I want to create cool, modern, light, motion hero app for my design studio", "light"),
            ("Dark obsidian WebGL 3D interactive showcase for an AI robotics hardware company in Next.js", "dark"),
            ("Minimal editorial light luxury e-commerce storefront for handmade ceramics", "light"),
        ]
        for brief, expected_polarity in briefs:
            with self.subTest(brief=brief):
                res = compose_master_prompt(brief=brief, top_k=4)
                val = res["validation"]
                self.assertTrue(val["ok"], f"Validation failed for '{brief}': {val['issues']}")
                self.assertEqual(len(res["references"]), 4)
                for ref in res["references"]:
                    self.assertEqual(ref["polarity"], expected_polarity)
                primary = res["references"][0]
                self.assertFalse(primary["is_shallow"], f"Primary ref {primary['slug']} should not be shallow")


if __name__ == "__main__":
    unittest.main()
