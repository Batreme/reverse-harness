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
    _harmonize_surface_and_border,
    _normalize_type_scales,
    _sanitize_brand_leaks,
    _sanitize_css_length,
    _sanitize_radii,
    compose_master_prompt,
    hex_luma,
    index_behavioral_profiles,
    parse_user_brief,
    retrieve_references,
    validate_composed_prompt,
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
archetype: "{'Light' if hex_luma(bg_hex) >= 110 else 'Dark'}-Substrate System"
---

# UI Design System & Master Generation Blueprint: {slug}

> **{title}** ({url}) — {summary}

## 2. Spatial Architecture & Modular Grid Mathematics
- **Master Container Bounds**: `1320px`
- **Canvas Lateral Padding & Spacing**: `24px` lateral canvas padding with `20px` grid gap
- **Border Radius Scale**: `4px`, `12px`, `3.35544e+07px`, `var(--bad-radius)`.

## 3. Color System, Materiality & Atmospheric Lighting
| Semantic Role | Ground-Truth Value | Extracted Live / CSS Source |
|---|---|---|
| **Primary Canvas Substrate** | `{bg_hex}` | computed |
| **Primary Typography Ink** | `{ink_hex}` | computed |
| **Elevated Surface / Card Substrate** | `#56b6c2` | computed |
| **Interactive Accent / Highlight** | `{accent_hex}` | computed |
| **Secondary / Muted Copy** | `#666666` | computed |
| **Structural Hairline Border** | `{accent_hex}` | computed |

## 4. Typographic Scale & Editorial Hierarchy
- **Display Typography**: `Space Grotesk`.
- **Primary Body Stack**: `Inter`.
- **Technical / Metadata Stack**: `JetBrains Mono`.
- **Hero Display (`H1`)**: live computed `h1` (`font-size: 72px`, `font-weight: 600`).
- **Section Heading (`H2`)**: live computed `h2` (`font-size: 40px`, `font-weight: 500`).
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
                    "diffs": {"backgroundColor": {"from": bg_hex, "to": accent_hex}},
                    "transitionDuration": "0.25s",
                    "transitionTimingFunction": "ease",
                }
            ],
            "interactive_probe": {"triggered": True},
            "theme_probe": {"changed": False},
        },
        "subpages": [
            {"url": f"{url.rstrip('/')}/work", "category": "listing", "transition_type": "SPA"},
            {"url": f"{url.rstrip('/')}/about", "category": "about", "transition_type": "SPA"},
        ],
    }
    (rdir / "behavior.json").write_text(json.dumps(beh), encoding="utf-8")


class TestUIPromptComposer(unittest.TestCase):
    def test_parse_user_brief_word_boundaries_and_negation(self):
        # F2: "ai" must NOT fire on "waiter" or "paint" or "maintain"
        intent_waiter = parse_user_brief("a lightweight waiter app to maintain paint inventory")
        self.assertNotIn("ai-tech", intent_waiter.verticals)
        self.assertIsNone(intent_waiter.polarity)  # "lightweight" must NOT trigger light polarity

        # F3: negation "not dark" must NOT produce polarity='dark'
        intent_neg = parse_user_brief("modern studio website, not dark, no webgl")
        self.assertNotEqual(intent_neg.polarity, "dark")
        self.assertFalse(intent_neg.wants_webgl)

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

    def test_token_sanitization_harmonization_beziers_and_fencing(self):
        # F6: radii & length clamping
        self.assertEqual(_sanitize_css_length(".125rem", min_px=16.0, fallback="24px"), "24px")
        self.assertEqual(_sanitize_css_length("var(--pad)", min_px=16.0, fallback="24px"), "24px")
        self.assertEqual(_sanitize_css_length("20px", min_px=16.0, fallback="24px"), "20px")
        radii = _sanitize_radii(["3.35544e+07px", "var(--radius-card)", "50%", "8px", "9999px"])
        self.assertEqual(radii, ["8px", "9999px (pill)"])

        # F8: saturated surface & accent-colored hairline are harmonized to low-chroma neutrals
        surf, bord = _harmonize_surface_and_border("#ffffff", "#111111", "#56b6c2", "#007bff", "#007bff")
        self.assertNotEqual(surf, "#56b6c2")
        self.assertNotEqual(bord, "#007bff")

        # F10: ease-in (.4,0,1,1) rejected for reveals
        prim, rev = _classify_beziers(["cubic-bezier(.4,0,1,1)", "cubic-bezier(0.22, 1, 0.36, 1)"])
        self.assertEqual(rev, "cubic-bezier(0.22, 1, 0.36, 1)")
        self.assertNotIn("(.4,0,1,1)", prim)

        # F11: normalized type scales enforce H1 > H2 > Body
        h1, h2, body = _normalize_type_scales("font-size: 28px", "font-size: 28px", "font-size: 16px")
        self.assertIn("clamp(", h1)
        self.assertIn("clamp(", h2)
        self.assertNotEqual(h1, h2)

        # F13 & F14: brand leak sanitization + dynamic fence
        refs = [{"slug": "www-anduril-com", "url": "https://www.anduril.com/", "title": "Anduril Industries"}]
        sanitized = _sanitize_brand_leaks("Built like anduril.com and Anduril Industries", refs)
        self.assertNotIn("anduril", sanitized.lower())
        self.assertEqual(_compute_outer_fence("contains ```` four ticks"), "`````")

    def test_isolated_fixture_index_polarity_lock_and_wireframes(self):
        # F12 + F4 + F5: self-contained fixture (works on clean CI without prebuilt DB)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wiki_dir = root / "wiki" / "targets"
            raw_dir = root / "raw"
            db_path = root / "prompt_composer.sqlite"
            _write_fake_target(
                wiki_dir, raw_dir, "alpha-studio-com", "Alpha Creative", "https://alpha-studio.com",
                "#ffffff", "#111111", "#2563eb", "Light editorial design studio with GSAP motion", ["GSAP", "Lenis"],
            )
            _write_fake_target(
                wiki_dir, raw_dir, "beta-ceramics-com", "Beta Ceramics", "https://beta-ceramics.com",
                "#faf9f6", "#1a1a1a", "#8b5e3c", "Minimal editorial light ceramics e-commerce storefront", [],
            )
            _write_fake_target(
                wiki_dir, raw_dir, "gamma-dark-ai", "Gamma Robotics", "https://gamma-dark.ai",
                "#0a0a0c", "#f5f5f7", "#38bdf8", "Dark obsidian AI robotics hardware platform", ["Three.js / WebGL"],
            )
            stats = index_behavioral_profiles(wiki_targets_dir=wiki_dir, raw_dir=raw_dir, db_path=db_path)
            self.assertEqual(stats["indexed"], 3)
            self.assertEqual(stats["light"], 2)
            self.assertEqual(stats["dark"], 1)

            # Hard polarity lock: requesting 2 dark refs when only 1 exists raises ValueError
            with self.assertRaises(ValueError):
                retrieve_references("dark obsidian AI platform", top_k=2, db_path=db_path)

            # E-commerce brief produces e-commerce wireframe (PLP/PDP/Bag), not studio Work template
            res = compose_master_prompt(
                "Minimal editorial light ceramics e-commerce storefront",
                top_k=2, db_path=db_path, wiki_targets_dir=wiki_dir, playbooks_dir=root / "none",
            )
            self.assertTrue(res["validation"]["ok"], res["validation"]["issues"])
            self.assertIn("PRODUCT LISTING GRID", res["fenced_prompt"])
            self.assertIn("| Logo · Shop · About · Bag", res["fenced_prompt"])
            self.assertNotIn("backgroundColor", res["fenced_prompt"])
            self.assertNotIn("#56b6c2", res["fenced_prompt"])  # F8 harmonized away

    def test_validator_catches_slop_and_brand_leak(self):
        fake = {
            "brief": "light studio",
            "intent": {"polarity": "light"},
            "references": [{"slug": "example-studio-com", "url": "https://example-studio.com", "title": "Example Studio"}],
            "fenced_prompt": (
                "## 1. Visual Persona\n"
                "Modern clean interface for example-studio-com with Lorem ipsum.\n"
                ":root { --canvas-bg: #050505; }\n"
            ),
        }
        val = validate_composed_prompt(fake)
        self.assertFalse(val["ok"])
        joined = "\n".join(val["issues"])
        self.assertIn("Polarity violation", joined)
        self.assertIn("AI-slop", joined)
        self.assertIn("Leaked reference brand/domain", joined)

    @unittest.skipUnless(DEFAULT_COMPOSER_DB_PATH.exists(), "Live prompt_composer.sqlite not built")
    def test_compose_benchmark_briefs_against_live_index(self):
        briefs = [
            ("I want to create cool, modern, light, motion hero app for my design studio", "light"),
            ("Dark obsidian WebGL 3D interactive showcase for an AI robotics hardware company", "dark"),
            ("Minimal editorial light luxury e-commerce storefront for handmade ceramics", "light"),
        ]
        for brief, expected_polarity in briefs:
            with self.subTest(brief=brief):
                res = compose_master_prompt(brief=brief, top_k=4)
                val = res["validation"]
                self.assertTrue(val["ok"], f"Validation failed for '{brief}': {val['issues']}")
                self.assertEqual(len(res["references"]), 4)
                # F4: ALL 4 references must match requested polarity!
                for ref in res["references"]:
                    self.assertEqual(ref["polarity"], expected_polarity)
                primary = res["references"][0]
                self.assertFalse(primary["is_shallow"], f"Primary ref {primary['slug']} should not be shallow")
                if expected_polarity == "light":
                    self.assertGreaterEqual(hex_luma(primary["bg_hex"]), 110.0)
                else:
                    self.assertLess(hex_luma(primary["bg_hex"]), 110.0)


if __name__ == "__main__":
    unittest.main()
