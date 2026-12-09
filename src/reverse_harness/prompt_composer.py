"""
Grounded UI Prompt Composer (`ui-prompt-composer`).

Indexes all verified live `behavioral_journey_v2` target blueprints, `behavior.json`
telemetry, and `computed_styles.json` tokens into a hybrid SQLite + `sqlite-vec`
profile store, retrieves the top-K matching real-world references for any natural-language
user brief, and synthesizes a coherent, self-contained, zero-AI-slop Master Generation
Prompt tailored to the user's app (with WCAG contrast verification and zero third-party
brand/domain leakage).
"""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import struct
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import sqlite_vec
from fastembed import TextEmbedding

from reverse_harness.config import (
    DEFAULT_FLEET_WIKI_DIR,
    DEFAULT_RAW_DIR,
    DEFAULT_STORAGE_DIR,
)

DEFAULT_COMPOSER_DB_PATH = DEFAULT_STORAGE_DIR / "prompt_composer.sqlite"
DEFAULT_PLAYBOOKS_DIR = DEFAULT_FLEET_WIKI_DIR.parent / "playbooks"

_EMBED_MODEL: Optional[TextEmbedding] = None

# Vertical keyword taxonomy (domain-specific phrases; compiled with word-boundary regexes)
VERTICAL_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "design-studio": (
        "design studio", "creative studio", "brand studio", "branding studio", "digital studio",
        "design agency", "creative agency", "brand agency", "art direction", "branding",
        "graphic design", "motion design", "interaction design", "product design", "web design",
        "visual identity", "design practice",
    ),
    "agency": (
        "agency", "digital agency", "creative agency", "consultancy", "collective",
        "client work", "case study", "case studies", "selected work", "creative direction",
    ),
    "photography": (
        "photography", "photographer", "film", "cinema", "cinematography", "director",
        "35mm", "editorial photo", "photo gallery", "lookbook", "video production",
    ),
    "architecture": (
        "architecture", "architect", "architectural", "interior design", "spatial design",
        "real estate", "residence", "urban", "furniture", "industrial design",
    ),
    "ecommerce": (
        "ecommerce", "e-commerce", "online store", "storefront", "shop", "boutique",
        "product catalog", "merch", "cart", "apparel", "jewelry", "skincare", "beverage",
        "ceramics", "pottery", "handmade", "goods", "homeware",
    ),
    "saas": (
        "saas", "platform", "software", "dashboard", "workflow", "workspace", "analytics",
        "developer", "api", "cloud", "enterprise", "fintech", "productivity",
    ),
    "ai-tech": (
        "ai", "artificial intelligence", "llm", "autonomous", "robotics", "defense",
        "aerospace", "hardware", "quantum", "machine learning", "neural", "web3", "crypto",
    ),
    "portfolio": (
        "portfolio", "personal site", "freelance", "creative developer", "creative engineer",
        "selected projects", "resume", "cv",
    ),
    "editorial": (
        "magazine", "journal", "publication", "newspaper", "essay", "storytelling",
        "archive", "book", "press",
    ),
    "fashion": (
        "fashion", "streetwear", "couture", "runway", "garment", "clothing", "eyewear",
    ),
    "food-hospitality": (
        "restaurant", "hotel", "hospitality", "cafe", "coffee", "wine", "bakery", "culinary",
        "travel", "resort", "wellness", "spa", "pilates", "barre", "yoga",
    ),
    "culture-art": (
        "museum", "exhibition", "artist", "sculpture", "music", "band", "festival",
        "theater", "concert", "nonprofit", "foundation",
    ),
}

VERTICAL_LABELS: Dict[str, str] = {
    "design-studio": "Design Studio",
    "agency": "Creative Agency",
    "photography": "Photography & Film",
    "architecture": "Architecture & Spatial",
    "ecommerce": "E-Commerce",
    "saas": "SaaS & Platform",
    "ai-tech": "AI/Tech",
    "portfolio": "Portfolio",
    "editorial": "Editorial",
    "fashion": "Fashion & Luxury",
    "food-hospitality": "Food & Hospitality",
    "culture-art": "Culture & Art",
}

LIGHT_KEYWORDS = (
    "light", "light mode", "bright", "white", "off-white", "bone", "ivory", "paper",
    "airy", "clean white", "light-substrate", "daylight", "alabaster",
)
DARK_KEYWORDS = (
    "dark", "dark mode", "obsidian", "noir", "black", "midnight", "pitch-black",
    "pitch black", "cyberpunk", "neon", "moody dark", "charcoal", "night",
)
# S3: Drop bare "motion"/"dynamic"/"scroll"/"animated" so "minimal/subtle/zero motion" isn't hijacked
HIGH_MOTION_KEYWORDS = (
    "motion hero", "kinetic", "gsap", "lenis", "scroll-driven", "parallax",
    "interactive hero", "fluid motion", "choreographed", "3d", "webgl", "three.js", "shader",
)
MINIMAL_MOTION_PHRASES = (
    "zero motion", "no motion", "no animation", "subtle motion", "minimal motion",
    "minimalist", "minimal", "static", "calm", "austere", "quiet", "still",
)
WEBGL_KEYWORDS = (
    "webgl", "three.js", "threejs", "3d", "shader", "glsl", "canvas hero", "interactive 3d",
)
STACK_PATTERNS: List[Tuple[str, str]] = [
    (r"\bnext\.?js\b", "Next.js (App Router) + TypeScript + Tailwind CSS"),
    (r"\bastro\b", "Astro + TypeScript + Tailwind CSS"),
    (r"\bsvelte(?:kit)?\b", "SvelteKit + TypeScript + CSS Custom Properties"),
    (r"\b(?:vue|nuxt)\b", "Nuxt / Vue 3 + TypeScript + Tailwind CSS"),
    (r"\breact\b", "React + TypeScript + Tailwind CSS"),
    (r"\bvanilla\s+(?:html|js)|plain\s+html\b", "Semantic HTML5 + Modern CSS + Vanilla ES2022 JS"),
]

BANNED_SLOP_PHRASES = (
    "modern clean interface",
    "sleek and intuitive",
    "vibrant gradient",
    "lorem ipsum",
    "stunning user experience",
    "cutting-edge solution",
    "elevate your brand",
)

COMMON_SLUG_WORDS = {
    "studio", "design", "agency", "digital", "creative", "works", "house", "group",
    "media", "labs", "world", "space", "cloud", "global", "interactive", "online",
    "about", "index", "store", "brand", "collective", "gallery", "project", "projects",
    "luxury", "minimal", "editorial", "modern", "classic", "ceramics", "robotics",
    "hardware", "platform", "software", "motion", "portfolio", "archive", "craft",
}

# Known open-source / Google Fonts / system stacks with safe CSS fallbacks (S6/H4/N6)
KNOWN_FONT_FALLBACKS: Dict[str, str] = {
    "inter": "'Inter', system-ui, -apple-system, sans-serif",
    "inter tight": "'Inter Tight', system-ui, -apple-system, sans-serif",
    "instrument sans": "'Instrument Sans', system-ui, -apple-system, sans-serif",
    "bricolage grotesque": "'Bricolage Grotesque', system-ui, sans-serif",
    "familjen grotesk": "'Familjen Grotesk', system-ui, sans-serif",
    "space grotesk": "'Space Grotesk', system-ui, -apple-system, sans-serif",
    "plus jakarta sans": "'Plus Jakarta Sans', system-ui, -apple-system, sans-serif",
    "dm sans": "'DM Sans', system-ui, -apple-system, sans-serif",
    "archivo": "'Archivo', system-ui, -apple-system, sans-serif",
    "manrope": "'Manrope', system-ui, -apple-system, sans-serif",
    "syne": "'Syne', system-ui, sans-serif",
    "sora": "'Sora', system-ui, sans-serif",
    "figtree": "'Figtree', system-ui, -apple-system, sans-serif",
    "work sans": "'Work Sans', system-ui, -apple-system, sans-serif",
    "open sans": "'Open Sans', system-ui, -apple-system, sans-serif",
    "montserrat": "'Montserrat', system-ui, sans-serif",
    "outfit": "'Outfit', system-ui, sans-serif",
    "newsreader": "'Newsreader', Georgia, 'Times New Roman', serif",
    "playfair display": "'Playfair Display', Georgia, serif",
    "cormorant garamond": "'Cormorant Garamond', Georgia, serif",
    "instrument serif": "'Instrument Serif', Georgia, serif",
    "fraunces": "'Fraunces', Georgia, serif",
    "libre baskerville": "'Libre Baskerville', Georgia, serif",
    "jetbrains mono": "'JetBrains Mono', ui-monospace, SFMono-Regular, monospace",
    "ibm plex mono": "'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace",
    "space mono": "'Space Mono', ui-monospace, SFMono-Regular, monospace",
    "fira code": "'Fira Code', ui-monospace, SFMono-Regular, monospace",
    "martian mono": "'Martian Mono', ui-monospace, SFMono-Regular, monospace",
    "sfmono-regular": "ui-monospace, SFMono-Regular, Menlo, monospace",
}

VERTICAL_DEFAULT_FONTS: Dict[str, Dict[str, str]] = {
    "design-studio": {
        "display": "'Bricolage Grotesque', system-ui, sans-serif",
        "body": "'Instrument Sans', system-ui, -apple-system, sans-serif",
        "mono": "'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace",
    },
    "agency": {
        "display": "'Familjen Grotesk', system-ui, sans-serif",
        "body": "'DM Sans', system-ui, -apple-system, sans-serif",
        "mono": "'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace",
    },
    "ai-tech": {
        "display": "'Archivo', system-ui, sans-serif",
        "body": "'Inter Tight', system-ui, -apple-system, sans-serif",
        "mono": "'JetBrains Mono', ui-monospace, SFMono-Regular, monospace",
    },
    "saas": {
        "display": "'Sora', system-ui, sans-serif",
        "body": "'Manrope', system-ui, -apple-system, sans-serif",
        "mono": "'JetBrains Mono', ui-monospace, SFMono-Regular, monospace",
    },
    "ecommerce": {
        "display": "'Instrument Serif', Georgia, serif",
        "body": "'DM Sans', system-ui, -apple-system, sans-serif",
        "mono": "'Space Mono', ui-monospace, SFMono-Regular, monospace",
    },
    "fashion": {
        "display": "'Cormorant Garamond', Georgia, serif",
        "body": "'Plus Jakarta Sans', system-ui, -apple-system, sans-serif",
        "mono": "'Space Mono', ui-monospace, SFMono-Regular, monospace",
    },
    "photography": {
        "display": "'Fraunces', Georgia, serif",
        "body": "'Instrument Sans', system-ui, -apple-system, sans-serif",
        "mono": "'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace",
    },
    "architecture": {
        "display": "'Newsreader', Georgia, 'Times New Roman', serif",
        "body": "'Work Sans', system-ui, -apple-system, sans-serif",
        "mono": "'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace",
    },
}

PROPRIETARY_FONT_MAP: Dict[str, str] = {
    "newsreader hero": "newsreader",
    "brandontext": "plus jakarta sans",
    "brandon text": "plus jakarta sans",
    "brandon grotesque": "plus jakarta sans",
    "neue haas grotesk": "inter",
    "neue montreal": "plus jakarta sans",
    "pp neue montreal": "plus jakarta sans",
    "suisse intl": "inter",
    "apercu": "dm sans",
    "gt america": "inter",
    "circular": "plus jakarta sans",
    "sohne": "inter",
    "roobert": "manrope",
    "aeonik": "space grotesk",
    "editorial new": "instrument serif",
    "pp editorial new": "instrument serif",
}

HOVER_ROLE_LABELS: Dict[str, str] = {
    "primary_cta": "Primary Button",
    "card": "Showcase Card",
    "showcase_card": "Showcase Card",
    "nav_link": "Navigation Link",
    "cta": "Primary Action",
}


def _compile_word_patterns(words: Tuple[str, ...]) -> List[re.Pattern[str]]:
    return [re.compile(rf"(?<!\w){re.escape(w)}(?!\w)", re.I) for w in words]


_VERTICAL_PATTERNS: Dict[str, List[re.Pattern[str]]] = {
    k: _compile_word_patterns(v) for k, v in VERTICAL_KEYWORDS.items()
}
_LIGHT_PATTERNS = _compile_word_patterns(LIGHT_KEYWORDS)
_DARK_PATTERNS = _compile_word_patterns(DARK_KEYWORDS)
_HIGH_MOTION_PATTERNS = _compile_word_patterns(HIGH_MOTION_KEYWORDS)
_MINIMAL_MOTION_PATTERNS = _compile_word_patterns(MINIMAL_MOTION_PHRASES)
_WEBGL_PATTERNS = _compile_word_patterns(WEBGL_KEYWORDS)
_NEGATION_RE = re.compile(
    r"\b(?:no|not|without|avoid|never|anti)[-\s]+(?:a\s+|an\s+|the\s+|any\s+)?[\w-]+(?:\s+mode)?\b",
    re.I,
)


@dataclass
class BriefIntent:
    raw_brief: str
    polarity: Optional[str] = None          # "light" | "dark" | None
    motion_level: str = "medium"            # "high" | "medium" | "minimal"
    wants_webgl: bool = False
    verticals: List[str] = field(default_factory=list)
    hero_style: str = "editorial-hero"
    stack: Optional[str] = None             # None = stack-agnostic
    app_concept: str = ""
    mood_keywords: List[str] = field(default_factory=list)


def get_embed_model() -> TextEmbedding:
    global _EMBED_MODEL
    if _EMBED_MODEL is None:
        _EMBED_MODEL = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")
    return _EMBED_MODEL


def pack_vector(vector: List[float]) -> bytes:
    return struct.pack(f"{len(vector)}f", *vector)


def _hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    h = (hex_color or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) == 8:
        h = h[:6]
    if len(h) != 6 or not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        return (128, 128, 128)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"


def _mix_hex(hex_a: str, hex_b: str, weight_b: float) -> str:
    ra, ga, ba = _hex_to_rgb(hex_a)
    rb, gb, bb = _hex_to_rgb(hex_b)
    w = max(0.0, min(1.0, weight_b))
    return _rgb_to_hex(
        int(round(ra * (1 - w) + rb * w)),
        int(round(ga * (1 - w) + gb * w)),
        int(round(ba * (1 - w) + bb * w)),
    )


def _hex_chroma(hex_color: str) -> int:
    r, g, b = _hex_to_rgb(hex_color)
    return max(r, g, b) - min(r, g, b)


def _is_neon_purple_or_garish_yellow(hex_color: str) -> bool:
    r, g, b = _hex_to_rgb(hex_color)
    chroma = max(r, g, b) - min(r, g, b)
    if chroma < 70:
        return False
    # Neon purple/violet (high R & B, low G) or garish saturated yellow (high R & G, low B)
    is_purple = (b >= 140 and r >= 100 and g <= 100)
    is_yellow = (r >= 210 and g >= 180 and b <= 80)
    return is_purple or is_yellow


def hex_luma(hex_color: str) -> float:
    r, g, b = _hex_to_rgb(hex_color)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _relative_luminance(hex_color: str) -> float:
    def _lin(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = _hex_to_rgb(hex_color)
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def wcag_contrast(hex_a: str, hex_b: str) -> float:
    """Exact WCAG 2.1 sRGB contrast ratio (1.0 .. 21.0)."""
    la = _relative_luminance(hex_a)
    lb = _relative_luminance(hex_b)
    hi, lo = max(la, lb), min(la, lb)
    return round((hi + 0.05) / (lo + 0.05), 2)


def _ensure_min_contrast(
    fg_hex: str,
    backgrounds: List[str],
    target_ink: str,
    min_ratio: float,
) -> str:
    """S1/S2/H2/N2: Mix fg_hex toward target_ink until it meets min_ratio against all backgrounds."""
    cur = fg_hex.lower()
    if all(wcag_contrast(cur, bg) >= min_ratio for bg in backgrounds):
        return cur
    for step in range(1, 21):
        cand = _mix_hex(cur, target_ink, step / 20.0)
        if all(wcag_contrast(cand, bg) >= min_ratio for bg in backgrounds):
            return cand
    return target_ink.lower()


def _harmonize_palette(
    bg_hex: str,
    ink_hex: str,
    surface_hex: str,
    muted_hex: str,
    border_hex: str,
    accent_hex: str,
    avoid_garish_accent: bool = False,
) -> Dict[str, str]:
    """
    S1/S2/S7/H2/N2/F8: Harmonize palette tokens with strict WCAG 2.1 contrast guarantees:
    - ink_hex >= 4.5:1 against bg & surface
    - muted_hex >= 4.5:1 against bg & surface (low-chroma neutral)
    - accent_hex >= 3.0:1 against bg & surface (and avoids neon purple/garish yellow when requested)
    - focus_ring >= 3.0:1 against bg & surface
    - surface_hex & border_hex are low-chroma neutrals coherent with bg_hex
    """
    bg = bg_hex.lower()
    is_light = hex_luma(bg) >= 110.0
    fallback_ink = "#111111" if is_light else "#f5f5f7"

    ink = _ensure_min_contrast(ink_hex, [bg], fallback_ink, 7.0)
    if wcag_contrast(ink, bg) < 4.5:
        ink = fallback_ink

    # Surface: low-chroma subtle lift from bg with minimum separation (R2-3 / H3)
    bg_luma = hex_luma(bg)
    surf = surface_hex.lower()
    if (
        _hex_chroma(surf) > 32
        or abs(hex_luma(surf) - bg_luma) > 48
        or abs(hex_luma(surf) - bg_luma) < 10
        or surf == accent_hex.lower()
    ):
        surf = _mix_hex(bg, ink, 0.05 if is_light else 0.08)
    ink = _ensure_min_contrast(ink, [bg, surf], fallback_ink, 4.5)

    # Border: low-chroma hairline distinct from bg & accent with visible separation (R2-3 / H3)
    bord = border_hex.lower()
    if (
        _hex_chroma(bord) > 28
        or abs(hex_luma(bord) - bg_luma) > 85
        or abs(hex_luma(bord) - bg_luma) < 22
        or wcag_contrast(bord, bg) < 1.28
        or bord == accent_hex.lower()
        or bord == bg
    ):
        bord = _mix_hex(bg, ink, 0.16 if is_light else 0.22)

    # Muted: low-chroma secondary ink meeting WCAG AA >= 4.5:1 on both bg and surface
    muted = muted_hex.lower()
    if _hex_chroma(muted) > 40 or not all(wcag_contrast(muted, b) >= 4.5 for b in (bg, surf)):
        base_muted = _mix_hex(bg, ink, 0.58)
        muted = _ensure_min_contrast(base_muted, [bg, surf], ink, 4.5)

    # Accent: avoid neon-purple/garish-yellow contradiction when inappropriate; ensure >= 3.0:1
    acc = accent_hex.lower()
    if avoid_garish_accent and _is_neon_purple_or_garish_yellow(acc):
        acc = "#2d5a4c" if is_light else "#38bdf8"
    acc = _ensure_min_contrast(acc, [bg, surf], ink, 3.0)

    focus_ring = acc if all(wcag_contrast(acc, b) >= 3.0 for b in (bg, surf)) else ink
    return {
        "bg_hex": bg,
        "surface_hex": surf,
        "ink_hex": ink,
        "muted_hex": muted,
        "border_hex": bord,
        "accent_hex": acc,
        "focus_ring": focus_ring,
    }


def _sanitize_css_length(val: str, min_px: float = 16.0, max_px: float = 128.0, fallback: str = "24px") -> str:
    """R2-5: Normalize all length tokens consistently to px (zero mixed rem/px)."""
    v = (val or "").strip()
    if not v or "var(" in v or "e+" in v.lower() or "e-" in v.lower():
        return fallback
    m = re.fullmatch(r"([0-9]*\.?[0-9]+)(px|rem)", v, re.I)
    if not m:
        return fallback
    num = float(m.group(1))
    unit = m.group(2).lower()
    px = num * 16.0 if unit == "rem" else num
    if px < min_px or px > max_px:
        return fallback
    return f"{int(round(px))}px"


def _sanitize_container_max(val: str, fallback: str = "1320px") -> str:
    """S9: Clamp container_max strictly to [960px..1440px] so it never exceeds the 1440px desktop spec."""
    v = (val or "").strip()
    if not v or "var(" in v or "%" in v or v.lower() == "none":
        return fallback
    m = re.fullmatch(r"([0-9]*\.?[0-9]+)(px|rem)", v, re.I)
    if not m:
        return fallback
    num = float(m.group(1))
    px = num * 16.0 if m.group(2).lower() == "rem" else num
    if px < 960.0:
        return fallback
    clamped = int(round(min(1440.0, px)))
    return f"{clamped}px"


def _sanitize_radii(raw_radii: List[str]) -> Tuple[List[str], bool]:
    """
    H1/N3/S5: Parse numeric px/rem radii, exclude pill (>=999px) from sm/md,
    sort ascending numerically by px so --radius-sm <= --radius-md, and return
    (clean_css_radii, has_pill).
    """
    numeric: List[Tuple[float, str]] = []
    has_pill = False
    for r in raw_radii:
        v = (r or "").strip()
        if not v or "var(" in v or "%" in v or "e+" in v.lower() or "e-" in v.lower():
            continue
        m = re.fullmatch(r"([0-9]*\.?[0-9]+)(px|rem)", v, re.I)
        if not m:
            continue
        num = float(m.group(1))
        unit = m.group(2).lower()
        px = num * 16.0 if unit == "rem" else num
        if px >= 999:
            has_pill = True
        elif 0 <= px <= 32:
            tok = f"{int(round(px))}px"
            numeric.append((px, tok))
    numeric.sort(key=lambda x: x[0])
    seen = set()
    ordered: List[str] = []
    for _, tok in numeric:
        if tok not in seen:
            seen.add(tok)
            ordered.append(tok)
    if not ordered:
        ordered = ["4px", "12px"]
    elif len(ordered) == 1:
        px0 = float(re.match(r"([0-9.]+)", ordered[0]).group(1))
        ordered.append(f"{min(24, int(round(px0)) + 8)}px")
    else:
        # R3-6: Keep sm/md ratio coherent (avoid jarring 3px vs 20px jump)
        p0 = float(re.match(r"([0-9.]+)", ordered[0]).group(1))
        p1 = float(re.match(r"([0-9.]+)", ordered[1]).group(1))
        if p0 > 0 and (p1 / p0) > 4.0:
            ordered[1] = f"{min(16, max(8, int(round(p0 * 3))))}px"
    return ordered[:2], has_pill


CSS_GENERIC_FAMILIES = {
    "sans-serif", "serif", "monospace", "system-ui", "ui-sans-serif", "ui-serif",
    "ui-monospace", "ui-rounded", "cursive", "fantasy", "emoji", "math", "fangsong",
}
BANNED_FONT_SUBSTRINGS = (
    "emoji", "symbol", "wingding", "webding", "dingbat", "icomoon", "fontawesome",
    "material icons", "dashicons", "wfont", "bodyfont", "paragraph",
)


def _sanitize_font_stack(
    raw_font: str,
    role: str = "body",
    vertical: str = "",
    mood_keywords: Optional[List[str]] = None,
) -> str:
    """
    R2-1/R2-2/H2/R3-1: Strict allowlist font stack sanitizer with vertical/mood-aware pairing:
    - Rejects emoji, symbol, dingbat, icon, and scraped junk fonts
    - Never quotes CSS generic keywords (ui-monospace, system-ui, serif, sans-serif, monospace)
    - Maps proprietary/unknown @font-face names to vertical-appropriate Google Fonts equivalents
      (avoiding collapsing every brief to generic Space Grotesk + Inter + JetBrains Mono)
    """
    v_defaults = VERTICAL_DEFAULT_FONTS.get(vertical) or {
        "display": "'Bricolage Grotesque', system-ui, sans-serif",
        "body": "'Instrument Sans', system-ui, -apple-system, sans-serif",
        "mono": "'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace",
    }
    moods = set(mood_keywords or [])
    if role == "display" and (moods & {"luxury", "editorial"}) and vertical in ("ecommerce", "fashion", "editorial", "architecture", "photography"):
        v_defaults = dict(v_defaults)
        v_defaults["display"] = KNOWN_FONT_FALLBACKS["instrument serif"]

    raw = (raw_font or "").strip()
    if not raw or "not declared" in raw.lower():
        return v_defaults.get(role, v_defaults["body"])

    for candidate in raw.split(","):
        first = candidate.strip().strip("'\"")
        first = re.sub(r"^__+", "", first)
        first = re.sub(r"[_-][0-9a-fA-F]{6,}$", "", first)
        first = re.sub(r"\s+", " ", first).strip()
        low = first.lower()
        if not first or len(first) < 3:
            continue
        if any(bad in low for bad in BANNED_FONT_SUBSTRINGS) or re.fullmatch(r"[\w]*font\d*", low):
            continue
        if low in CSS_GENERIC_FAMILIES:
            if role == "mono" or "mono" in low:
                return v_defaults["mono"]
            continue
        if low in PROPRIETARY_FONT_MAP:
            low = PROPRIETARY_FONT_MAP[low]
        if low in KNOWN_FONT_FALLBACKS:
            # If brief explicitly asks for luxury/editorial serif on ecommerce/fashion and scraped font is plain sans, elevate display
            if role == "display" and (moods & {"luxury", "editorial"}) and vertical in ("ecommerce", "fashion") and "serif" not in KNOWN_FONT_FALLBACKS[low].replace("sans-serif", ""):
                return v_defaults["display"]
            return KNOWN_FONT_FALLBACKS[low]
        if role == "mono" or "mono" in low or "code" in low:
            return v_defaults["mono"]
        if any(k in low for k in ("serif", "garamond", "baskerville", "georgia", "playfair", "caslon", "bodoni", "fraunces")):
            return KNOWN_FONT_FALLBACKS["newsreader"]
        return v_defaults.get(role, v_defaults["body"])

    return v_defaults.get(role, v_defaults["body"])


def _classify_beziers(raw_beziers: List[str], allow_overshoot: bool = False) -> Tuple[str, str]:
    """F10/R3-3: Classify cubic-bezier curves; reject ease-in for reveals and negative-y overshoot unless requested."""
    ease_out: List[str] = []
    ease_in_out: List[str] = []
    for b in raw_beziers:
        m = re.match(
            r"cubic-bezier\(\s*([0-9.-]+)\s*,\s*([0-9.-]+)\s*,\s*([0-9.-]+)\s*,\s*([0-9.-]+)\s*\)",
            b.strip(),
        )
        if not m:
            continue
        x1, y1, x2, y2 = (float(m.group(i)) for i in range(1, 5))
        if not allow_overshoot and (y1 < 0.0 or y1 > 1.0 or y2 < 0.0 or y2 > 1.0):
            continue
        if y1 <= 0.15 and x2 >= 0.85:
            continue
        if x1 <= 0.35 and x2 <= 0.45 and y2 >= 0.85:
            ease_out.append(b.strip())
        elif x1 >= 0.35 and x2 <= 0.75:
            ease_in_out.append(b.strip())
    reveal_b = ease_out[0] if ease_out else "cubic-bezier(0.22, 1, 0.36, 1)"
    primary_b = ease_in_out[0] if ease_in_out else (ease_out[1] if len(ease_out) > 1 else "cubic-bezier(0.16, 1, 0.3, 1)")
    return primary_b, reveal_b


def _camel_to_kebab(prop: str) -> str:
    return re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", prop).lower()


def _parse_px_size(spec_str: str) -> Optional[float]:
    m = re.search(r"font-size:\s*([0-9]*\.?[0-9]+)(px|rem)", spec_str or "", re.I)
    if not m:
        return None
    v = float(m.group(1))
    return v * 16.0 if m.group(2).lower() == "rem" else v


def _normalize_type_scales(h1_raw: str, h2_raw: str, body_raw: str) -> Tuple[str, str, str]:
    """F11/R2-5: Normalize measured H1/H2/Body with editorial display floors (ignoring <36px eyebrow H1s)."""
    raw_h1 = _parse_px_size(h1_raw) or 64.0
    raw_h2 = _parse_px_size(h2_raw) or 36.0
    body_px = _parse_px_size(body_raw) or 16.0

    body_px = max(14.0, min(20.0, body_px))
    h2_px = max(36.0, min(56.0, raw_h2 if raw_h2 >= 28.0 else 36.0))
    h1_px = max(56.0, h2_px + 18.0, min(112.0, raw_h1 if raw_h1 >= 36.0 else 68.0))

    def _extract_weight(raw: str, default: int) -> int:
        mw = re.search(r"font-weight:\s*(\d{3})", raw or "")
        return int(mw.group(1)) if mw else default

    h1_w = _extract_weight(h1_raw, 500)
    h2_w = min(h1_w, _extract_weight(h2_raw, 500))
    body_w = _extract_weight(body_raw, 400)

    h1_min = max(32, int(round(h1_px * 0.55)))
    h2_min = max(28, int(round(h2_px * 0.65)))
    h1_out = f"`clamp({h1_min}px, 5.2vw, {int(round(h1_px))}px)`, `line-height: 1.04`, `font-weight: {h1_w}`, `letter-spacing: -0.03em`"
    h2_out = f"`clamp({h2_min}px, 3vw, {int(round(h2_px))}px)`, `line-height: 1.15`, `font-weight: {h2_w}`, `letter-spacing: -0.015em`"
    body_out = f"`{int(round(body_px))}px`, `line-height: 1.55`, `font-weight: {body_w}`, measure `56ch`–`68ch`"
    return h1_out, h2_out, body_out


def _split_frontmatter(text: str) -> Tuple[str, str]:
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not m:
        return "", text
    return m.group(1), m.group(2)


def _infer_verticals(text: str) -> List[str]:
    """F2/H3/N1: Word-boundary regex matching on domain-specific vertical keywords."""
    cleaned = _NEGATION_RE.sub(" ", text or "")
    matched: List[Tuple[int, str]] = []
    for vert, pats in _VERTICAL_PATTERNS.items():
        hits = sum(1 for p in pats if p.search(cleaned))
        if hits > 0:
            matched.append((hits, vert))
    matched.sort(key=lambda x: (-x[0], x[1]))
    return [v for _, v in matched[:4]]


def _extract_palette_role(bp_text: str, role_label: str, default_hex: str) -> str:
    m = re.search(
        rf"\|\s*\*\*{re.escape(role_label)}\*\*\s*\|\s*`(#[0-9a-fA-F]{{3,8}})`",
        bp_text,
    )
    return m.group(1).lower() if m else default_hex


def extract_target_profile(
    slug: str,
    wiki_targets_dir: Path = DEFAULT_FLEET_WIKI_DIR,
    raw_dir: Path = DEFAULT_RAW_DIR,
) -> Optional[Dict[str, Any]]:
    """
    Extract a structured design & behavioral profile from a single live
    `behavioral_journey_v2` target. Returns None for blocked/incomplete targets.
    """
    tdir = wiki_targets_dir / slug
    bp_path = tdir / "prompt-blueprint.md"
    if not bp_path.exists():
        return None
    bp_txt = bp_path.read_text(encoding="utf-8", errors="ignore")
    fm, body = _split_frontmatter(bp_txt)

    if re.search(r"^status:\s*blocked\b", fm, re.M):
        return None
    if not re.search(r"^capture_mode:\s*behavioral_journey_v2\b", fm, re.M):
        return None

    assets_dir = tdir / "assets"
    if not (assets_dir / "desktop-journey.webp").exists() or not (assets_dir / "mobile-journey.webp").exists():
        return None

    beh_path = raw_dir / slug / "behavior.json"
    behavior: Dict[str, Any] = {}
    if beh_path.exists():
        try:
            behavior = json.loads(beh_path.read_text(encoding="utf-8", errors="ignore"))
        except (OSError, ValueError):
            behavior = {}

    arch_m = re.search(r'^archetype:\s*"([^"]+)"', fm, re.M)
    archetype = arch_m.group(1) if arch_m else "Source-Grounded Design System"
    tier_m = re.search(r"^capture_tier:\s*(\S+)", fm, re.M)
    capture_tier = tier_m.group(1) if tier_m else "tier1_fast"

    url = behavior.get("url") or ""
    title = slug
    summary = ""
    bq_m = re.search(r"^>\s*\*\*([^*]+)\*\*\s*\((https?://[^)]+)\)\s*[—-]\s*(.+)$", body, re.M)
    if bq_m:
        title = bq_m.group(1).strip()
        url = url or bq_m.group(2).strip()
        summary = bq_m.group(3).strip()

    bg_hex = _extract_palette_role(bp_txt, "Primary Canvas Substrate", "#ffffff")
    ink_hex = _extract_palette_role(bp_txt, "Primary Typography Ink", "#111111")
    surface_hex = _extract_palette_role(bp_txt, "Elevated Surface / Card Substrate", "#f5f5f5")
    accent_hex = _extract_palette_role(bp_txt, "Interactive Accent / Highlight", "#111111")
    muted_hex = _extract_palette_role(bp_txt, "Secondary / Muted Copy", "#666666")
    border_hex = _extract_palette_role(bp_txt, "Structural Hairline Border", "#d4d4d8")
    polarity = "dark" if hex_luma(bg_hex) < 110.0 else "light"

    disp_m = re.search(r"-\s*\*\*Display Typography\*\*:\s*`([^`]+)`", bp_txt)
    body_m = re.search(r"-\s*\*\*Primary Body Stack\*\*:\s*`([^`]+)`", bp_txt)
    mono_m = re.search(r"-\s*\*\*Technical / Metadata Stack\*\*:\s*`([^`]+)`", bp_txt)
    # Store raw scraped font names so compose_master_prompt() applies vertical/mood-aware sanitization dynamically (R4-1)
    display_font = disp_m.group(1).strip() if disp_m else ""
    body_font = body_m.group(1).strip() if body_m else ""
    mono_font = mono_m.group(1).strip() if mono_m else ""

    h1_m = re.search(r"-\s*\*\*Hero Display \(`H1`\)\*\*:\s*(.+)", bp_txt)
    h2_m = re.search(r"-\s*\*\*Section Heading \(`H2`\)\*\*:\s*(.+)", bp_txt)
    p_m = re.search(r"-\s*\*\*Body Copy\*\*:\s*(.+)", bp_txt)
    h1_scale = h1_m.group(1).strip() if h1_m else "font-size: 64px"
    h2_scale = h2_m.group(1).strip() if h2_m else "font-size: 36px"
    body_scale = p_m.group(1).strip() if p_m else "font-size: 16px"

    cmax_m = re.search(r"-\s*\*\*Master Container Bounds\*\*:\s*`([^`]+)`", bp_txt)
    pad_m = re.search(r"-\s*\*\*Canvas Lateral Padding & Spacing\*\*:\s*`([^`]+)` lateral canvas padding with `([^`]+)` grid gap", bp_txt)
    rad_m = re.search(r"-\s*\*\*Border Radius Scale\*\*:\s*(.+)", bp_txt)
    container_max = _sanitize_container_max(cmax_m.group(1).strip() if cmax_m else "1320px")
    grid_pad = _sanitize_css_length(pad_m.group(1).strip() if pad_m else "24px", min_px=16.0, max_px=64.0, fallback="24px")
    grid_gap = _sanitize_css_length(pad_m.group(2).strip() if pad_m else "24px", min_px=12.0, max_px=32.0, fallback="24px")
    radii, has_pill_radius = _sanitize_radii(re.findall(r"`([^`]+)`", rad_m.group(1)) if rad_m else [])

    beziers = list(dict.fromkeys(re.findall(r"cubic-bezier\([^)]+\)", bp_txt)))[:4] or ["cubic-bezier(0.22, 1, 0.36, 1)"]
    # N1: Derive scroll_libs & has_webgl strictly from runtime behavior.json telemetry + capture_tier
    scroll_driver = behavior.get("scroll_driver") or "native"
    scroll_libs = list(behavior.get("scroll_libs") or [])
    has_webgl = capture_tier == "tier2_webgl" or any(
        "webgl" in l.lower() or "three" in l.lower() for l in scroll_libs
    )

    desk_kfs = behavior.get("desktop_keyframes") or []
    mob_kfs = behavior.get("mobile_keyframes") or []
    max_h = int(behavior.get("max_scroll_height") or 900)
    max_y = int(behavior.get("max_scroll_y_reached") or 0)
    eff_max_h = min(max_h, 14400 + 900)
    scroll_coverage = round(min(1.0, (max_y + 900) / max(1, eff_max_h)), 3) if max_h > 0 else 1.0
    is_shallow = bool(max_h > 2500 and scroll_coverage < 0.60 and len(desk_kfs) < 3)

    probes = behavior.get("ui_probes") or {}
    nav_p = probes.get("nav_probe") or {}
    inter_p = probes.get("interactive_probe") or {}
    theme_p = probes.get("theme_probe") or {}
    hover_diffs = []
    for hp in (probes.get("hover_probes") or []):
        if hp.get("changed") and hp.get("diffs"):
            hover_diffs.append({
                "role": hp.get("role", "cta"),
                "props": [_camel_to_kebab(k) for k in hp["diffs"].keys()],
                "duration": hp.get("transitionDuration", "0.25s"),
                "easing": hp.get("transitionTimingFunction", "ease"),
            })

    subpages = behavior.get("subpages") or []
    subpage_paths: List[Dict[str, str]] = []
    transition_type = "direct"
    for sp in subpages:
        raw_u = sp.get("url") or sp.get("final_url") or ""
        p = urlparse(raw_u).path if raw_u else f"/{sp.get('route_slug', 'page')}"
        subpage_paths.append({
            "path": p if p.startswith("/") else f"/{p}",
            "category": sp.get("category", "other"),
            "transition": sp.get("transition_type", "direct"),
        })
        if sp.get("transition_type") in ("SPA", "MPA") and transition_type == "direct":
            transition_type = sp["transition_type"]

    # H1/R2-1: Never assign "design-studio" or "portfolio" as fallback to unmatched sites
    vertical_tags = _infer_verticals(f"{slug.replace('-', ' ')} {title} {summary}")
    if not vertical_tags:
        vertical_tags = ["general"]

    embed_text = (
        f"Target: {title}. Polarity: {polarity} mode ({bg_hex} canvas, {ink_hex} ink, {accent_hex} accent). "
        f"Verticals: {', '.join(vertical_tags)}. Summary: {summary}. "
        f"Typography: display {display_font}, body {body_font}. "
        f"Motion & Scroll: {scroll_driver} driver, libs {', '.join(scroll_libs) or 'CSS transitions'}, "
        f"beziers {', '.join(beziers[:2])}, {len(desk_kfs)} desktop keyframes covering {int(scroll_coverage * 100)}%. "
        f"Interactive: nav_drawer={bool(nav_p.get('triggered'))}, hover_diffs={len(hover_diffs)}, "
        f"interactive_controls={bool(inter_p.get('triggered'))}, subpages={len(subpage_paths)} ({transition_type})."
    )

    return {
        "slug": slug,
        "url": url,
        "title": title,
        "archetype": archetype,
        "summary": summary,
        "capture_tier": capture_tier,
        "polarity": polarity,
        "bg_hex": bg_hex,
        "ink_hex": ink_hex,
        "surface_hex": surface_hex,
        "accent_hex": accent_hex,
        "muted_hex": muted_hex,
        "border_hex": border_hex,
        "display_font": display_font,
        "body_font": body_font,
        "mono_font": mono_font,
        "h1_scale": h1_scale,
        "h2_scale": h2_scale,
        "body_scale": body_scale,
        "container_max": container_max,
        "grid_pad": grid_pad,
        "grid_gap": grid_gap,
        "radii": radii,
        "has_pill_radius": has_pill_radius,
        "beziers": beziers,
        "scroll_driver": scroll_driver,
        "scroll_libs": scroll_libs,
        "has_webgl": has_webgl,
        "max_scroll_height": max_h,
        "max_scroll_y_reached": max_y,
        "desktop_keyframes_count": len(desk_kfs),
        "mobile_keyframes_count": len(mob_kfs),
        "scroll_coverage": scroll_coverage,
        "is_shallow": is_shallow,
        "nav_triggered": bool(nav_p.get("triggered")),
        "hover_diffs": hover_diffs,
        "interactive_triggered": bool(inter_p.get("triggered")),
        "theme_changed": bool(theme_p.get("changed")),
        "subpage_paths": subpage_paths,
        "transition_type": transition_type,
        "vertical_tags": vertical_tags,
        "embed_text": embed_text,
    }


def get_composer_db(db_path: Path = DEFAULT_COMPOSER_DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.enable_load_extension(False)
    with conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS target_profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slug TEXT UNIQUE NOT NULL,
                polarity TEXT NOT NULL,
                is_shallow INTEGER NOT NULL,
                has_webgl INTEGER NOT NULL,
                desktop_keyframes INTEGER NOT NULL,
                scroll_coverage REAL NOT NULL,
                verticals_json TEXT NOT NULL,
                scroll_libs_json TEXT NOT NULL,
                profile_json TEXT NOT NULL,
                indexed_at TEXT NOT NULL
            );
        """)
        conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS vec_profiles USING vec0(
                id INTEGER PRIMARY KEY,
                embedding float[384]
            );
        """)
    return conn


def index_behavioral_profiles(
    wiki_targets_dir: Path = DEFAULT_FLEET_WIKI_DIR,
    raw_dir: Path = DEFAULT_RAW_DIR,
    db_path: Path = DEFAULT_COMPOSER_DB_PATH,
) -> Dict[str, int]:
    """Rebuild the SQLite + sqlite-vec prompt-composer index strictly from live behavioral_journey_v2 targets."""
    model = get_embed_model()
    slugs = sorted([p.name for p in wiki_targets_dir.iterdir() if p.is_dir() and not p.name.startswith(".")])
    profiles: List[Dict[str, Any]] = []
    skipped = 0
    for s in slugs:
        prof = extract_target_profile(s, wiki_targets_dir=wiki_targets_dir, raw_dir=raw_dir)
        if prof is None:
            skipped += 1
        else:
            profiles.append(prof)

    texts = [p["embed_text"] for p in profiles]
    embeddings = list(model.embed(texts)) if texts else []
    now_iso = datetime.now(timezone.utc).isoformat()

    with contextlib.closing(get_composer_db(db_path)) as conn:
        with conn:
            conn.execute("DELETE FROM vec_profiles")
            conn.execute("DELETE FROM target_profiles")
            for prof, emb in zip(profiles, embeddings):
                cur = conn.execute(
                    """
                    INSERT INTO target_profiles (
                        slug, polarity, is_shallow, has_webgl, desktop_keyframes,
                        scroll_coverage, verticals_json, scroll_libs_json, profile_json, indexed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        prof["slug"],
                        prof["polarity"],
                        1 if prof["is_shallow"] else 0,
                        1 if prof["has_webgl"] else 0,
                        prof["desktop_keyframes_count"],
                        prof["scroll_coverage"],
                        json.dumps(prof["vertical_tags"]),
                        json.dumps(prof["scroll_libs"]),
                        json.dumps(prof),
                        now_iso,
                    ),
                )
                pid = cur.lastrowid
                conn.execute(
                    "INSERT INTO vec_profiles(id, embedding) VALUES (?, ?)",
                    (pid, pack_vector(list(emb))),
                )

    light_cnt = sum(1 for p in profiles if p["polarity"] == "light")
    dark_cnt = sum(1 for p in profiles if p["polarity"] == "dark")
    return {
        "indexed": len(profiles),
        "skipped_blocked": skipped,
        "light": light_cnt,
        "dark": dark_cnt,
    }


def parse_user_brief(brief: str, stack_override: Optional[str] = None) -> BriefIntent:
    """F2/F3/S3/S13: Word-boundary + negation-aware intent decomposition."""
    single_line = re.sub(r"\s+", " ", (brief or "")).strip()
    cleaned = _NEGATION_RE.sub(" ", single_line)

    has_light = any(p.search(cleaned) for p in _LIGHT_PATTERNS)
    has_dark = any(p.search(cleaned) for p in _DARK_PATTERNS)
    polarity: Optional[str] = None
    if has_light and not has_dark:
        polarity = "light"
    elif has_dark and not has_light:
        polarity = "dark"
    elif has_light and has_dark:
        light_hits = sum(1 for p in _LIGHT_PATTERNS if p.search(cleaned))
        dark_hits = sum(1 for p in _DARK_PATTERNS if p.search(cleaned))
        polarity = "light" if light_hits >= dark_hits else "dark"

    wants_webgl = any(p.search(cleaned) for p in _WEBGL_PATTERNS)
    explicit_minimal_motion = bool(re.search(r"\b(?:zero|no|subtle|minimal|calm|quiet)\s+motion\b", single_line, re.I))
    min_motion = explicit_minimal_motion or any(p.search(cleaned) for p in _MINIMAL_MOTION_PATTERNS)
    high_motion = (not explicit_minimal_motion) and (any(p.search(cleaned) for p in _HIGH_MOTION_PATTERNS) or wants_webgl)
    motion_level = "minimal" if (explicit_minimal_motion or (min_motion and not high_motion)) else ("high" if high_motion else "medium")

    verticals = _infer_verticals(single_line)
    if not verticals:
        verticals = ["design-studio"]

    if wants_webgl:
        hero_style = "webgl-interactive-hero"
    elif motion_level == "high":
        hero_style = "choreographed-motion-hero"
    elif "ecommerce" in verticals or re.search(r"\b(?:shop|store|storefront)\b", cleaned, re.I):
        hero_style = "editorial-product-hero"
    else:
        hero_style = "editorial-architectural-hero"

    stack: Optional[str] = stack_override.strip() if stack_override else None
    if not stack:
        for pat, label in STACK_PATTERNS:
            if re.search(pat, single_line, re.I):
                stack = label
                break

    mood_pool = (
        "cool", "modern", "minimal", "editorial", "luxury", "brutalist", "cinematic",
        "playful", "avant-garde", "architectural", "bold", "tactile", "futuristic", "clean",
    )
    mood_keywords = [m for m in mood_pool if re.search(rf"(?<!\w){re.escape(m)}(?!\w)", cleaned, re.I)]

    return BriefIntent(
        raw_brief=single_line,
        polarity=polarity,
        motion_level=motion_level,
        wants_webgl=wants_webgl,
        verticals=verticals,
        hero_style=hero_style,
        stack=stack,
        app_concept=single_line,
        mood_keywords=mood_keywords,
    )


def _score_candidate(profile: Dict[str, Any], distance: float, intent: BriefIntent) -> Tuple[float, List[str]]:
    """H3/N1/S7/F9: Hybrid re-ranking prioritizing primary vertical, polarity, motion alignment, and aesthetic coherence."""
    sim = max(0.0, 1.0 - float(distance))
    score = sim
    reasons: List[str] = [f"semantic={sim:.2f}"]

    if intent.polarity:
        if profile["polarity"] == intent.polarity:
            score += 0.35
            reasons.append(f"polarity={intent.polarity}(+0.35)")
        else:
            score -= 0.55
            reasons.append("polarity-mismatch(-0.55)")

    p_verts = set(profile.get("vertical_tags") or [])
    primary_v = intent.verticals[0] if intent.verticals else ""
    if primary_v and primary_v in p_verts:
        score += 0.30
        reasons.append(f"primary-vertical={primary_v}(+0.30)")
    extra_overlap = (set(intent.verticals[1:]) & p_verts) if len(intent.verticals) > 1 else set()
    if extra_overlap:
        score += 0.10
        reasons.append(f"secondary-vertical={','.join(sorted(extra_overlap))}(+0.10)")

    # R3-2: Mood-keyword alignment bonus against target title & summary
    if intent.mood_keywords:
        hay = f"{profile.get('title', '')} {profile.get('summary', '')}".lower()
        mood_hits = sum(1 for mk in intent.mood_keywords if re.search(rf"(?<!\w){re.escape(mk)}(?!\w)", hay))
        if mood_hits > 0:
            mb = min(0.14, 0.08 + 0.03 * (mood_hits - 1))
            score += mb
            reasons.append(f"mood({mood_hits},+{mb:.2f})")

    # S7: Penalize garish/neon accents when brief asks for minimal/luxury/editorial
    if set(intent.mood_keywords) & {"minimal", "luxury", "editorial", "architectural"}:
        if _is_neon_purple_or_garish_yellow(profile.get("accent_hex", "")):
            score -= 0.18
            reasons.append("accent-clash(-0.18)")

    libs = profile.get("scroll_libs") or []
    has_scroll_motion_libs = any(
        any(k in lib.lower() for k in ("gsap", "lenis", "framer", "locomotive", "scrolltrigger", "swiper"))
        for lib in libs
    )
    if intent.motion_level == "high":
        if has_scroll_motion_libs:
            score += 0.18
            reasons.append("motion-libs(+0.18)")
        if profile.get("hover_diffs"):
            score += 0.08
            reasons.append("hover-physics(+0.08)")
        if profile.get("nav_triggered") or profile.get("interactive_triggered"):
            score += 0.06
            reasons.append("interactive-states(+0.06)")
    elif intent.motion_level == "minimal" and profile.get("has_webgl"):
        score -= 0.25
        reasons.append("webgl-penalty-minimal(-0.25)")

    if intent.wants_webgl and profile.get("has_webgl"):
        score += 0.28
        reasons.append("webgl(+0.28)")
    elif not intent.wants_webgl and profile.get("has_webgl"):
        score -= 0.10
        reasons.append("unrequested-webgl(-0.10)")

    kfs = int(profile.get("desktop_keyframes_count") or 0)
    cov = float(profile.get("scroll_coverage") or 0.0)
    if profile.get("is_shallow"):
        score -= 0.35
        reasons.append("shallow-warn(-0.35)")
    elif kfs >= 5 and cov >= 0.70:
        score += 0.16
        reasons.append(f"deep-journey({kfs}kf/{int(cov*100)}%,+0.16)")
    elif kfs >= 3:
        score += 0.07
        reasons.append(f"multi-frame({kfs}kf,+0.07)")

    if len(profile.get("subpage_paths") or []) >= 2:
        score += 0.07
        reasons.append("multi-page(+0.07)")

    return round(score, 4), reasons


def select_matching_playbooks(
    intent: BriefIntent,
    playbooks_dir: Path = DEFAULT_PLAYBOOKS_DIR,
) -> List[Dict[str, Any]]:
    """Select relevant Fleet wiki playbooks and distill 2-3 concrete architectural principles (N5)."""
    mapping = [
        ("agency-and-ecommerce-patterns.md", {"design-studio", "agency", "ecommerce", "fashion", "portfolio"}),
        ("architectural-and-spatial-patterns.md", {"architecture", "photography", "editorial", "food-hospitality", "culture-art"}),
        ("tech-and-experimental-patterns.md", {"saas", "ai-tech"}),
    ]
    meta_skip = ("when to apply", "overview", "introduction", "checklist", "summary", "references", "how to use")
    primary_v = intent.verticals[0] if intent.verticals else ""
    selected: List[Dict[str, Any]] = []
    vset = set(intent.verticals)
    for fname, tags in mapping:
        p = playbooks_dir / fname
        if not p.exists():
            continue
        if (vset & tags) or (intent.wants_webgl and "tech-and-experimental" in fname):
            txt = p.read_text(encoding="utf-8", errors="ignore")
            first_h = fname
            principles: List[str] = []
            for line in txt.splitlines():
                if line.startswith("# ") and first_h == fname:
                    first_h = line[2:].strip()
                elif line.startswith("### ") and len(principles) < 2:
                    cleaned_h = re.sub(r"^###\s*[\d.)\s]*", "", line).strip()
                    low_h = cleaned_h.lower()
                    if any(m in low_h for m in meta_skip):
                        continue
                    # R2-4: Never leak e-commerce headings into non-ecommerce briefs or agency headings into ecommerce
                    if primary_v not in ("ecommerce", "fashion") and any(k in low_h for k in ("e-commerce", "ecommerce", "checkout", "cart")):
                        continue
                    if primary_v in ("ecommerce", "fashion") and "creative agency" in low_h:
                        continue
                    principles.append(cleaned_h)
            selected.append({
                "file": fname,
                "rel_path": f"wiki/playbooks/{fname}",
                "title": first_h,
                "principles": principles,
            })
    if not selected and (playbooks_dir / "agency-and-ecommerce-patterns.md").exists():
        selected.append({
            "file": "agency-and-ecommerce-patterns.md",
            "rel_path": "wiki/playbooks/agency-and-ecommerce-patterns.md",
            "title": "Agency & E-Commerce Design Patterns",
            "principles": ["Modular Grid & Asymmetric Framing", "Disciplined Typographic Scale"],
        })
    return selected[:2]


def retrieve_references(
    brief: str,
    intent: Optional[BriefIntent] = None,
    top_k: int = 4,
    db_path: Path = DEFAULT_COMPOSER_DB_PATH,
) -> List[Dict[str, Any]]:
    """F4/N8: Retrieve and hybrid-rerank top-K live references with hard polarity filtering across full catalog."""
    if top_k < 1:
        raise ValueError("top_k must be >= 1")
    if intent is None:
        intent = parse_user_brief(brief)
    if not db_path.exists():
        raise FileNotFoundError(f"Prompt composer index not found at {db_path}. Run 'reverse-harness index-prompts' first.")

    model = get_embed_model()
    query_text = (
        f"{intent.raw_brief}. Polarity: {intent.polarity or 'any'}. "
        f"Verticals: {', '.join(intent.verticals)}. "
        f"Hero: {intent.hero_style}. Motion: {intent.motion_level}."
    )
    qvec = pack_vector(list(list(model.embed([query_text]))[0]))

    with contextlib.closing(get_composer_db(db_path)) as conn:
        total_rows = int(conn.execute("SELECT COUNT(*) FROM target_profiles").fetchone()[0])
        k_fetch = min(max(total_rows, 1), 2000)
        rows = conn.execute(
            """
            SELECT p.profile_json, v.distance
            FROM vec_profiles v
            JOIN target_profiles p ON p.id = v.id
            WHERE v.embedding MATCH ? AND k = ?
            ORDER BY v.distance ASC
            """,
            (qvec, k_fetch),
        ).fetchall()

    scored: List[Tuple[float, List[str], Dict[str, Any]]] = []
    for prof_json, dist in rows:
        prof = json.loads(prof_json)
        if intent.polarity and prof.get("polarity") != intent.polarity:
            continue
        sc, reasons = _score_candidate(prof, float(dist), intent)
        scored.append((sc, reasons, prof))

    if len(scored) < top_k:
        raise ValueError(
            f"Insufficient matching live references for polarity={intent.polarity!r}: found {len(scored)}, required {top_k}."
        )

    scored.sort(key=lambda x: (-x[0], x[2]["slug"]))

    chosen: List[Dict[str, Any]] = []
    seen_slugs = set()
    for sc, reasons, prof in scored:
        if prof["slug"] in seen_slugs:
            continue
        seen_slugs.add(prof["slug"])
        entry = dict(prof)
        entry["match_score"] = sc
        entry["match_reasons"] = reasons
        entry["assigned_role"] = "Reference"
        chosen.append(entry)
        if len(chosen) >= top_k:
            break

    return chosen


def _brand_leak_tokens(refs: List[Dict[str, Any]], exclude_text: str = "") -> List[str]:
    """F13/S10/N7: Collect reference brand/domain tokens while excluding words present in the user's own brief."""
    user_words = set(re.findall(r"[a-z0-9]+", (exclude_text or "").lower()))
    tokens: List[str] = []
    for r in refs:
        slug = (r.get("slug") or "").strip()
        url = (r.get("url") or "").strip()
        title = (r.get("title") or "").strip()
        host = urlparse(url).netloc.lower() if url else ""
        bare_host = host[4:] if host.startswith("www.") else host
        primary_label = bare_host.split(".")[0] if bare_host else ""
        for tok in (url, host, bare_host, slug):
            if tok and len(tok) >= 4 and tok.lower() not in user_words:
                tokens.append(tok)
        if primary_label and len(primary_label) >= 4 and primary_label not in COMMON_SLUG_WORDS and primary_label not in user_words:
            tokens.append(primary_label)
        if title and len(title) >= 5 and title.lower() not in COMMON_SLUG_WORDS and title.lower() not in user_words:
            # Skip multi-word generic titles made entirely of common/user words
            twords = set(re.findall(r"[a-z0-9]+", title.lower()))
            if not twords.issubset(COMMON_SLUG_WORDS | user_words):
                tokens.append(title)
    return sorted(set(tokens), key=lambda x: -len(x))


def _sanitize_brand_leaks(text: str, refs: List[Dict[str, Any]], user_brief: str = "") -> str:
    """S10/H8/N7: Sanitize blueprint-derived text without ever mangling words from the user's own brief."""
    out = text
    for tok in _brand_leak_tokens(refs, exclude_text=user_brief):
        out = re.sub(rf"(?<!\w){re.escape(tok)}(?!\w)", "", out, flags=re.I)
    return out


def _build_default_routes(intent: BriefIntent) -> List[Tuple[str, str]]:
    vset = set(intent.verticals)
    if vset & {"ecommerce", "fashion"}:
        return [
            ("/", "Editorial Product Hero, Featured Collection & Materiality Story"),
            ("/shop", "Filterable Product Listing (PLP) with Category Chips & Quick-View Hover"),
            ("/shop/[slug]", "Product Detail Page (PDP) with Gallery, Specs & Sticky Purchase Bar"),
            ("/about", "Craftsmanship Process, Sustainability Notes & Studio Contact"),
        ]
    if vset & {"saas", "ai-tech"}:
        return [
            ("/", "Interactive 3D / Kinetic Product Hero, System Architecture & Live Telemetry"),
            ("/platform", "Hardware/Software Capabilities, Interactive Spec Tabs & Benchmarks"),
            ("/deployments", "Case Studies, Technical Metrics & Integration Diagrams"),
            ("/about", "Engineering Manifesto, Team & Enterprise Contact"),
        ]
    if "photography" in vset:
        return [
            ("/", "Full-Bleed Visual Hero, Curated Index & Kinetic Scroll Strip"),
            ("/archive", "Asymmetric Contact Sheet with Medium & Year Filters"),
            ("/projects/[slug]", "Editorial Case Study with Full-Height Sequence & Credits"),
            ("/about", "Biography, Exhibitions, Selected Clients & Representation"),
        ]
    return [
        ("/", "Choreographed Motion Hero, Selected Work Showcase & Studio Manifesto"),
        ("/work", "Filterable Case Study Index with Hover Reveal & Asymmetric Grid"),
        ("/work/[slug]", "Immersive Case Study Detail with Outcomes, Visuals & Next-Project Rail"),
        ("/about", "Studio Ethos, Capabilities, Team & Direct Inquiry"),
    ]


def _build_vertical_wireframe(
    intent: BriefIntent,
    bg_hex: str,
    ink_hex: str,
    surface_hex: str,
    container_max: str,
    grid_gap: str,
) -> str:
    """F5/N4: Domain-matched Desktop (1440px) & Mobile (390px) ASCII wireframes with dynamic box width (zero truncation)."""
    vset = set(intent.verticals)
    if vset & {"ecommerce", "fashion"}:
        d_rows = [
            ["DESKTOP (1440px) — FIXED HEADER (64px) | Logo · Shop · About · Bag"],
            [
                f"[0%-18%]  EDITORIAL PRODUCT HERO (bg: {bg_hex}, ink: {ink_hex})",
                "          Featured Piece + Headline + Single Primary Shop CTA",
            ],
            [
                f"[18%-55%] PRODUCT LISTING GRID (max-w: {container_max}, gap: {grid_gap})",
                "          +------------------------------+  +------------------------+",
                "          | Product Card 01 (Price)      |  | Product Card 02 (Add)  |",
                "          +------------------------------+  +------------------------+",
            ],
            [
                "[55%-82%] PDP PREVIEW & CRAFT (Gallery | Sticky Specs + Buy Bar)",
                "          Full-Height Detail Photos      | Dimensions, Craft & CTA",
            ],
            [f"[82%-100%] CTA BAND + STRUCTURAL FOOTER (surface: {surface_hex})"],
        ]
        m_rows = [
            "MOBILE (390px) — Bar + [Bag]",
            "Editorial Product Hero (90svh)",
            "Filter Chips + 1-Col Grid",
            "PDP Gallery + Sticky Buy Bar",
            "Craftsmanship Notes & Footer",
        ]
    elif vset & {"saas", "ai-tech"}:
        d_rows = [
            ["DESKTOP (1440px) — FIXED HEADER (64px) | Logo · Platform · Specs"],
            [
                f"[0%-18%]  {'WEBGL 3D' if intent.wants_webgl else 'KINETIC'} SYSTEM HERO (bg: {bg_hex}, ink: {ink_hex})",
                "          Interactive System Stage + Telemetry HUD + Primary CTA",
            ],
            [
                f"[18%-52%] CAPABILITIES & TELEMETRY (max-w: {container_max}, gap: {grid_gap})",
                "          +------------------------------+  +------------------------+",
                "          | Subsystem Module 01 (Specs)  |  | Subsystem 02 (Metrics) |",
                "          +------------------------------+  +------------------------+",
            ],
            [
                "[52%-82%] ARCHITECTURE & BENCHMARKS (Sticky Rail | Spec Tabs)",
                "          System Diagram / 3D Viewer     | Latency, API & Specs",
            ],
            [f"[82%-100%] CTA BAND + STRUCTURAL FOOTER (surface: {surface_hex})"],
        ]
        m_rows = [
            "MOBILE (390px) — Bar + [Menu]",
            "System Hero + Canvas Frame",
            "Capabilities (1-col cards)",
            "Collapsible Spec Tabs",
            "Enterprise CTA & Footer",
        ]
    elif "photography" in vset:
        d_rows = [
            ["DESKTOP (1440px) — FIXED HEADER (64px) | Name · Archive · About"],
            [
                f"[0%-18%]  FULL-BLEED VISUAL HERO (bg: {bg_hex}, ink: {ink_hex})",
                "          Edge-to-Edge Frame + Minimal Title + Index Counter",
            ],
            [
                f"[18%-55%] ASYMMETRIC CONTACT SHEET (max-w: {container_max}, gap: {grid_gap})",
                "          +------------------------------+  +------------------------+",
                "          | Series 01 (35mm / Plate)     |  | Series 02 (Editorial)  |",
                "          +------------------------------+  +------------------------+",
            ],
            [
                "[55%-82%] EXHIBITION ARCHIVE & CREDITS (Sticky Year | Preview)",
                "          Chronological Index Table      | Active Frame Preview",
            ],
            [f"[82%-100%] CTA BAND + STRUCTURAL FOOTER (surface: {surface_hex})"],
        ]
        m_rows = [
            "MOBILE (390px) — Name + [Menu]",
            "Full-Bleed Visual Hero (92svh)",
            "1-Col Editorial Plate Stream",
            "Archive Index List & Bio",
            "Representation & Footer",
        ]
    else:
        hero_tag = "MOTION HERO STAGE" if intent.motion_level == "high" else "EDITORIAL HERO STAGE"
        d_rows = [
            ["DESKTOP (1440px) — FIXED HEADER (64px) | Logo · Work · About"],
            [
                f"[0%-18%]  {hero_tag} (100svh, bg: {bg_hex}, ink: {ink_hex})",
                "          Oversized Display H1 + Visual Canvas + Scroll Cue",
            ],
            [
                f"[18%-52%] ASYMMETRIC CASE STUDY GRID (max-w: {container_max}, gap: {grid_gap})",
                "          +------------------------------+  +------------------------+",
                "          | Selected Case Study 01       |  | Selected Case Study 02 |",
                "          +------------------------------+  +------------------------+",
            ],
            [
                "[52%-82%] STUDIO MANIFESTO & CAPABILITIES (Sticky Index | List)",
                "          Sticky Chapter Counter         | Disciplines & Outcomes",
            ],
            [f"[82%-100%] CTA BAND + STRUCTURAL FOOTER (surface: {surface_hex})"],
        ]
        m_rows = [
            "MOBILE (390px) — Bar + [Menu]",
            "Hero Stage (stacked, 92svh)",
            "Selected Work (1-col stack)",
            "Capabilities Accordion / List",
            "Inquiry CTA & Footer",
        ]

    # N4: Dynamic box width so zero lines ever truncate
    d_width = max(70, max(len(line) for block in d_rows for line in block))
    m_width = max(32, max(len(line) for line in m_rows))

    d_out = ["┌" + "─" * (d_width + 2) + "┐"]
    for bi, block in enumerate(d_rows):
        if bi > 0:
            d_out.append("├" + "─" * (d_width + 2) + "┤")
        for line in block:
            d_out.append(f"│ {line:<{d_width}s} │")
    d_out.append("└" + "─" * (d_width + 2) + "┘")

    m_out = [
        "┌" + "─" * (m_width + 2) + "┐",
        f"│ {m_rows[0]:<{m_width}s} │",
        "├" + "─" * (m_width + 2) + "┤",
        *[f"│ {line:<{m_width}s} │" for line in m_rows[1:]],
        "└" + "─" * (m_width + 2) + "┘",
    ]
    return "\n".join(d_out) + "\n\n" + "\n".join(m_out)


def _compute_outer_fence(content: str) -> str:
    runs = re.findall(r"`+", content)
    max_run = max((len(r) for r in runs), default=3)
    return "`" * max(4, max_run + 1)


def compose_master_prompt(
    brief: str,
    stack: Optional[str] = None,
    top_k: int = 4,
    db_path: Path = DEFAULT_COMPOSER_DB_PATH,
    wiki_targets_dir: Path = DEFAULT_FLEET_WIKI_DIR,
    playbooks_dir: Path = DEFAULT_PLAYBOOKS_DIR,
) -> Dict[str, Any]:
    """
    End-to-end grounded prompt synthesis with strict WCAG contrast enforcement,
    sanitized tokens, motion-level adaptation, playbook distillation, and zero brand leakage.
    """
    intent = parse_user_brief(brief, stack_override=stack)
    refs = retrieve_references(brief, intent=intent, top_k=top_k, db_path=db_path)
    playbooks = select_matching_playbooks(intent, playbooks_dir=playbooks_dir)

    primary = refs[0]
    motion_ref = next(
        (r for r in refs[1:] if any(k in " ".join(r.get("scroll_libs") or []).lower() for k in ("gsap", "lenis", "framer"))),
        refs[min(1, len(refs) - 1)],
    )
    inter_ref = next(
        (r for r in refs if r["slug"] not in {primary["slug"], motion_ref["slug"]} and (r.get("hover_diffs") or r.get("nav_triggered") or r.get("subpage_paths"))),
        refs[min(2, len(refs) - 1)],
    )

    # H7/S8: Align provenance table roles strictly with the actual references used
    for r in refs:
        if r["slug"] == primary["slug"]:
            r["assigned_role"] = "Primary Visual & Token Anchor"
        elif r["slug"] == motion_ref["slug"]:
            r["assigned_role"] = "Motion & Easing Reference"
        elif r["slug"] == inter_ref["slug"]:
            r["assigned_role"] = "Interactive & Route Reference"
        else:
            r["assigned_role"] = "Supporting Editorial Reference"

    # S1/S2/S7/H2/N2: Harmonize palette with strict WCAG contrast enforcement
    avoid_garish = not any(k in intent.raw_brief.lower() for k in ("purple", "cyberpunk", "neon", "yellow"))
    pal = _harmonize_palette(
        bg_hex=primary["bg_hex"],
        ink_hex=primary["ink_hex"],
        surface_hex=primary["surface_hex"],
        muted_hex=primary["muted_hex"],
        border_hex=primary["border_hex"],
        accent_hex=primary["accent_hex"],
        avoid_garish_accent=avoid_garish,
    )
    bg_hex = pal["bg_hex"]
    ink_hex = pal["ink_hex"]
    surface_hex = pal["surface_hex"]
    muted_hex = pal["muted_hex"]
    border_hex = pal["border_hex"]
    accent_hex = pal["accent_hex"]
    focus_ring = pal["focus_ring"]
    polarity_label = "Light-Substrate" if primary["polarity"] == "light" else "Dark-Substrate"

    # S6/H4/N6/R3-1: Sanitized font stacks with vertical/mood-aware loadable pairings
    primary_v = intent.verticals[0] if intent.verticals else "design-studio"
    disp_font = _sanitize_font_stack(primary["display_font"], role="display", vertical=primary_v, mood_keywords=intent.mood_keywords)
    body_font = _sanitize_font_stack(primary["body_font"], role="body", vertical=primary_v, mood_keywords=intent.mood_keywords)
    mono_font = _sanitize_font_stack(primary["mono_font"], role="mono", vertical=primary_v, mood_keywords=intent.mood_keywords)
    h1_contract, h2_contract, body_contract = _normalize_type_scales(
        primary["h1_scale"], primary["h2_scale"], primary["body_scale"]
    )

    # F10/R3-3: Classify easing curves (ease-out for reveals, reject negative-y overshoot unless playful/bouncy)
    allow_overshoot = any(k in intent.raw_brief.lower() for k in ("bouncy", "spring", "playful"))
    raw_beziers = list(dict.fromkeys((motion_ref.get("beziers") or []) + (primary.get("beziers") or [])))
    primary_bezier, reveal_bezier = _classify_beziers(raw_beziers, allow_overshoot=allow_overshoot)

    # F9/N5: Motion libraries gated on wants_webgl & motion_level
    raw_libs = list(dict.fromkeys((motion_ref.get("scroll_libs") or []) + (primary.get("scroll_libs") or [])))
    if not intent.wants_webgl:
        raw_libs = [l for l in raw_libs if "webgl" not in l.lower() and "three" not in l.lower()]
    if intent.motion_level == "minimal":
        motion_libs_str = "Native CSS transitions only (no scroll-hijacking or parallax libraries)"
    elif raw_libs:
        motion_libs_str = ", ".join(raw_libs[:3])
    elif intent.motion_level == "high":
        motion_libs_str = "Lenis Smooth Scroll, GSAP + ScrollTrigger"
    else:
        motion_libs_str = "Native CSS transitions + IntersectionObserver"

    # S12/F10: Clean human-readable hover role names, kebab-case props, >=2 props per rule, >=2 specs
    def _clean_css_list(val: str) -> str:
        parts = [p.strip() for p in re.split(r",\s*(?![^()]*\))", (val or "").strip()) if p.strip()]
        deduped = list(dict.fromkeys(parts))
        return ", ".join(deduped[:2]) if deduped else val

    hover_specs: List[str] = []
    seen_hover_roles = set()
    for r in refs:
        for hd in (r.get("hover_diffs") or []):
            role_key = hd.get("role", "cta")
            role_label = HOVER_ROLE_LABELS.get(role_key, role_key.replace("_", " ").title())
            if role_label in seen_hover_roles:
                continue
            props_list = [
                p for p in dict.fromkeys(_camel_to_kebab(k) for k in (hd.get("props") or []))
                if p != "box-shadow"
            ]
            if len(props_list) < 2:
                continue
            seen_hover_roles.add(role_label)
            dur = _clean_css_list(hd.get("duration", "0.25s"))
            raw_ease = _clean_css_list(hd.get("easing", primary_bezier))
            ease = primary_bezier if raw_ease.lower() in ("ease", "ease-in", "ease-out", "ease-in-out", "linear", "") else raw_ease
            hover_specs.append(
                f"  - **{role_label}**: Animate `{', '.join(props_list)}` over `{dur}` using `{ease}` (zero layout shift)."
            )
            if len(hover_specs) >= 3:
                break
        if len(hover_specs) >= 3:
            break
    if "Primary Button" not in seen_hover_roles and len(hover_specs) < 2:
        hover_specs.append(
            f"  - **Primary Button**: Animate `background-color`, `color`, and `border-color` over `0.24s` using `{primary_bezier}`."
        )
    if len(hover_specs) < 2:
        hover_specs.append(
            f"  - **Showcase Card**: Subtle hairline border highlight (`{focus_ring}`) and smooth `opacity` / `transform` emphasis over `0.32s` using `{reveal_bezier}`."
        )

    # H1/N3/S5/S9: Valid ascending CSS radii (no pill text in :root!), clamped container_max <= 1440px
    container_max = _sanitize_container_max(primary["container_max"])
    grid_pad = _sanitize_css_length(primary["grid_pad"], min_px=16.0, max_px=64.0, fallback="24px")
    grid_gap = _sanitize_css_length(primary["grid_gap"], min_px=12.0, max_px=32.0, fallback="24px")
    radii, has_pill_from_list = _sanitize_radii(primary.get("radii") or [])
    has_pill = bool(primary.get("has_pill_radius") or has_pill_from_list)
    r_sm, r_md = radii[0], radii[1]
    max_r_px = float(re.match(r"([0-9.]+)", r_md).group(1)) * (16.0 if r_md.endswith("rem") else 1.0)
    radius_character = "sharp, architectural" if max_r_px <= 8 else ("balanced, disciplined" if max_r_px <= 16 else "soft, tactile")

    root_lines = [
        f"  --canvas-bg: {bg_hex};",
        f"  --surface-elevated: {surface_hex};",
        f"  --ink-primary: {ink_hex};",
        f"  --ink-muted: {muted_hex};",
        f"  --accent-primary: {accent_hex};",
        f"  --focus-ring: {focus_ring};",
        f"  --hairline-border: {border_hex};",
        f"  --font-display: {disp_font};",
        f"  --font-body: {body_font};",
        f"  --font-mono: {mono_font};",
        f"  --container-max: {container_max};",
        f"  --grid-gap: {grid_gap};",
        f"  --canvas-pad: {grid_pad};",
        f"  --radius-sm: {r_sm};",
        f"  --radius-md: {r_md};",
    ]
    if has_pill:
        root_lines.append("  --radius-pill: 9999px;")
    root_lines.extend([
        f"  --ease-primary: {primary_bezier};",
        f"  --ease-reveal: {reveal_bezier};",
    ])
    root_vars_block = "\n".join(root_lines)
    radii_doc = f"`{r_sm}` (`--radius-sm`), `{r_md}` (`--radius-md`)" + (", `9999px` (`--radius-pill`)" if has_pill else "")

    # H6/N5: Align nav_transition with intent.stack
    routes = _build_default_routes(intent)
    routes_md = "\n".join(f"  - **`{path}`**: {desc}" for path, desc in routes)
    if intent.stack and any(k in intent.stack.lower() for k in ("next.js", "react", "svelte", "nuxt", "vue")):
        nav_transition = "Client-side soft route transitions preserving the global header/footer shell"
    else:
        raw_tr = inter_ref.get("transition_type", "SPA")
        nav_transition = (
            "SPA / soft route cross-fade preserving the global shell"
            if raw_tr in ("SPA", "direct")
            else "Multi-page transitions with View Transitions API cross-fade"
        )

    # S4/S8/H5/N5: Viewport-multiple pacing + motion_level branching (no parallax/kinetic copy when minimal!)
    ref_vh_mult = max(4, min(10, int(round(int(motion_ref.get("max_scroll_height") or 5400) / 900.0))))
    if intent.motion_level == "minimal":
        vp_span = f"~{min(6, max(4, ref_vh_mult))} viewports"
        rhythm_line = (
            f"**Measured Editorial Rhythm**: Alternate generous negative-space framing with tightly bounded "
            f"typography blocks (`max-width: {container_max}`) and hairline dividers (`1px solid {border_hex}`) so hierarchy reads cleanly without motion clutter."
        )
        mid_motion_block = (
            f"  - Calm section transitions using subtle opacity fades (`0.22s {reveal_bezier}`) triggered once at `15%` intersection — zero scroll-jacking, zero parallax, and zero large translate sweeps.\n"
            f"  - Clean sticky section navigation rail paired with a crisp `1px` reading-progress rule (`{focus_ring}`)."
        )
    else:
        vp_span = f"~{max(5, ref_vh_mult)} viewports"
        rhythm_line = (
            f"**Tactile Grid & Rhythm**: Alternate full-bleed kinetic visual moments with tightly bounded "
            f"editorial typography blocks (`max-width: {container_max}`) so each vertical chapter has distinct pacing."
        )
        mid_motion_block = (
            f"  - Staggered reveal of showcase items (`opacity: 0 -> 1`, `translateY(24px) -> 0`, stagger `0.08s`, curve `{reveal_bezier}`) triggered once at `20%` viewport intersection.\n"
            f"  - Sticky left-rail chapter indicator during the capabilities/editorial band, paired with a `1px` progress indicator (`{focus_ring}`).\n"
            f"  - Subtle media parallax (`±5%` vertical travel inside `overflow: hidden` frames) using compositor-only `transform: translate3d(...)`."
        )

    hero_directive = {
        "choreographed-motion-hero": (
            f"Full-viewport (`100svh`) choreographed motion hero: masked display headline line-by-line reveal "
            f"(`translateY(105%) -> 0` over `0.8s` with `{reveal_bezier}`), ambient kinetic visual/media stage "
            f"responding smoothly to initial scroll (`0% -> 18%`), and a crisp single-row fixed header "
            f"(`height: 64px`, hairline bottom border `{border_hex}` appearing after `scrollY > 40px`)."
        ),
        "webgl-interactive-hero": (
            f"Full-viewport (`100svh`) interactive WebGL/Canvas hero stage with pointer-reactive shader/mesh "
            f"and deterministic high-contrast typography overlay (`{ink_hex}` on `{bg_hex}`), gracefully falling back "
            f"to a high-craft CSS/SVG composition when WebGL or reduced-motion is active."
        ),
        "editorial-product-hero": (
            f"Asymmetric editorial product hero (`min-height: 88svh`) pairing oversized display typography with a "
            f"high-resolution hero product frame, tactile hairline framing (`1px solid {border_hex}`), and a single high-contrast primary CTA."
        ),
        "editorial-architectural-hero": (
            f"Precision architectural hero (`min-height: 88svh`) anchored by generous negative space, crisp "
            f"modular grid guides, and oversized display typography (`--font-display`)."
        ),
    }[intent.hero_style]

    # R3-4: Imperative, domain-matched playbook directives (never raw meta headings)
    vertical_playbook_directives: Dict[str, str] = {
        "design-studio": "Enforce asymmetric editorial grids with high-contrast typographic hierarchy and aspect-ratio-locked case-study media.",
        "agency": "Balance kinetic showcase pacing with crisp capability tables, hairline framing, and instant inquiry conversion paths.",
        "ecommerce": "Keep product discovery filters, variant selection, and sticky purchase actions synchronized with zero layout shift.",
        "fashion": "Frame editorial lookbook photography with generous negative space, crisp 1px hairlines, and frictionless size/bag drawers.",
        "ai-tech": "Segregate interactive WebGL/canvas pointer layers from crisp HUD typography, technical specs, and deterministic telemetry overlays.",
        "saas": "Pair clear product-architecture visuals with keyboard-accessible interactive tabs, tabular-num metrics, and uncluttered density.",
        "photography": "Prioritize edge-to-edge visual framing, restrained captions, and chronological archive indexes without heavy UI chrome.",
        "architecture": "Use strict modular grid elevation lines, generous margins, and restrained serif/monoline typographic annotations.",
    }
    directive = vertical_playbook_directives.get(primary_v, "")
    playbook_mandate = f"\n  - **Domain Playbook Discipline**: {directive}" if (playbooks and directive) else ""

    # N5: Stack-agnostic CSS aspect-ratio unless Tailwind is explicitly in intent.stack
    use_tailwind = bool(intent.stack and "tailwind" in intent.stack.lower())
    aspect_spec = "`aspect-[4/3]` / `aspect-[16/10]`" if use_tailwind else "`aspect-ratio: 4 / 3` / `16 / 10`"

    if intent.stack:
        stack_block = (
            f"- **Target Implementation Stack**: Build with **{intent.stack}**.\n"
            f"- **Motion Engine**: Integrate `{motion_libs_str}` with a global `prefers-reduced-motion: reduce` guard that disables smooth-scroll hijacking and collapses transforms to clean opacity fades."
        )
    else:
        stack_block = (
            f"- **Target Implementation Stack**: Stack-agnostic — implement cleanly in the user's chosen frontend framework (e.g., React/Next.js, Astro, SvelteKit, or semantic HTML/CSS/JS) preserving the exact `:root` token contract, grid geometry, and easing curves above.\n"
            f"- **Motion Engine**: Wire `{motion_libs_str}` with a mandatory `prefers-reduced-motion: reduce` guard."
        )

    typo_line = (
        f"Single-family editorial system using `{disp_font}` across display and body copy (differentiated strictly by scale, weight, and tracking), paired with `{mono_font}` for technical indices, captions, and metadata."
        if disp_font == body_font
        else f"Display stack `{disp_font}` paired with `{body_font}` for readable body copy and `{mono_font}` for technical indices, captions, and metadata."
    )

    vertical_display = ", ".join(VERTICAL_LABELS.get(v, v.replace("-", " ").title()) for v in intent.verticals[:2])
    hero_display = intent.hero_style.replace("-", " ").title().replace("Webgl", "WebGL")
    wireframe_block = _build_vertical_wireframe(
        intent, bg_hex, ink_hex, surface_hex, container_max, grid_gap
    )

    # S10/H8/N7: Sanitize blueprint-derived body first, then insert user brief untouched via sentinel
    brief_sentinel = "__USER_BRIEF_SENTINEL__"
    raw_fenced = f"""# Master Zero-Shot Frontend Generation Prompt

> **User Brief**: {brief_sentinel}
> **Synthesized Design Archetype**: {polarity_label} · {vertical_display} · {hero_display}

## 1. Visual Persona, Brand Positioning & Anti-AI-Slop Mandates
- **Original Identity**: Create an original, cohesive brand identity and authentic domain-specific copy tailored strictly to the user's brief (`{brief_sentinel}`). Never use Latin placeholder copy or third-party brand names.
- **Anti-AI-Slop Mandates**:
  - **Zero generic SaaS clichés**: No purple-blue hero gradients, no soft floating 3-column feature cards with drop shadows, no generic stock icons, and no unmotivated glassmorphism blobs.
  - **Chromatic Discipline**: Enforce strict `{polarity_label.lower()}` polarity (`{bg_hex}` primary canvas, `{ink_hex}` primary ink, `{surface_hex}` elevated surface, `{accent_hex}` interactive accent, `{focus_ring}` high-contrast focus ring) with `1px solid {border_hex}` structural hairlines instead of heavy box-shadows.
  - {rhythm_line}{playbook_mandate}

## 2. Harmonized Design Token Contract (`:root`)
```css
:root {{
{root_vars_block}
}}
```
- **Semantic Color Contract (WCAG 2.1 Verified)**:
  - Primary Canvas Substrate: `{bg_hex}`
  - Elevated Surface / Secondary Panel: `{surface_hex}`
  - Primary Typography Ink: `{ink_hex}` (`{wcag_contrast(ink_hex, bg_hex):.2f}:1` vs canvas — WCAG AA/AAA)
  - Secondary / Muted Copy: `{muted_hex}` (`{wcag_contrast(muted_hex, bg_hex):.2f}:1` vs canvas — WCAG AA)
  - Interactive Accent: `{accent_hex}` (`{wcag_contrast(accent_hex, bg_hex):.2f}:1` vs canvas)
  - Focus Ring & Progress Indicator: `{focus_ring}` (`{wcag_contrast(focus_ring, bg_hex):.2f}:1` vs canvas)
  - Structural Hairline Border: `{border_hex}`
- **Corner Radius Scale**: {radii_doc} — keep radii {radius_character} and consistent across cards, buttons, and media frames.

## 3. Typography & Editorial Hierarchy Contract
- **Font Pairing**: {typo_line}
- **Type Scale & Rhythm**:
  - **Hero Display (`H1`)**: {h1_contract}
  - **Section Heading (`H2`)**: {h2_contract}
  - **Body Copy (`p`)**: {body_contract}
  - **Index / Metadata (`mono` / `label`)**: `0.75rem`–`0.8125rem`, uppercase or tabular-nums (`font-variant-numeric: tabular-nums`), `0.06em` tracking, `{muted_hex}`.

## 4. Spatial Grid, Viewport Geometry & Responsive Reflow (`1440px` → `390px`)
- **Desktop (`1440×900`)**: `max-width: {container_max}`, lateral padding `{grid_pad}`, modular 12-column CSS Grid with `gap: {grid_gap}`.
- **Mobile (`390×844`)**: Single-column fluid stack, `16px`–`20px` lateral padding, touch targets `>= 44×44px`, full-screen or slide-over nav drawer triggered from a compact fixed top bar.

### Structural Layout Schematic (Desktop `1440px` & Mobile `390px`)
```
{wireframe_block}
```

## 5. Top-to-Bottom Scroll Choreography & Motion Physics
- **Scroll Architecture**: Vertical progression spanning `{vp_span}` across distinct content bands using `{motion_libs_str}` (motion intensity: `{intent.motion_level}`).
- **Hero Stage (`0% → 18%`)**: {hero_directive}
- **Mid-Page Chapters (`18% → 82%`)**:
{mid_motion_block}
- **Footer Arrival (`82% → 100%`)**: Clean deceleration into a high-contrast closing CTA band and architectural multi-column footer (`surface: {surface_hex}`, hairline top divider `{border_hex}`).
- **Primary Easing Curves**: `{reveal_bezier}` (hero & section reveals — ease-out deceleration), `{primary_bezier}` (interactive controls & state transitions).

## 6. Interactive Micro-Physics & Component States
- **Navigation Drawer / Menu**: Fixed top bar with desktop inline links + accessible mobile/full-screen menu toggle. Opening animates a crisp curtain/fade (`0.3s {reveal_bezier}`), traps focus, and closes reliably via `Escape`, close button, or backdrop click.
- **Measured Hover Physics**:
{chr(10).join(hover_specs)}
- **Interactive Controls**: Include tactile tab/filter switching with animated underline/pill indicator and keyboard arrow/Enter accessibility; zero jarring full-page reflows.

## 7. Multi-Page Route Architecture & Transitions
- **Navigation Transition Pattern**: `{nav_transition}` — preserve the global header/footer shell and design tokens across routes with smooth `220ms–350ms` transitions.
- **Core Routes to Scaffold**:
{routes_md}

## 8. Technical Deliverables & Implementation Constraints
{stack_block}
- **Performance & Accessibility**: Lazy-load below-the-fold media with explicit aspect ratios ({aspect_spec}) to prevent CLS, keep all interactive elements keyboard-focusable with visible `{focus_ring}` focus rings (`>= 3:1` contrast), and animate only compositor-friendly properties (`transform`, `opacity`, `clip-path`).
- **Verification Checklist**: Confirm `1440×900` desktop and `390×844` mobile layouts have zero horizontal overflow, clean vertical progression from Hero (`0%`) to Footer (`100%`), working nav drawer + Escape close, and exact adherence to the `:root` palette and typography contract above."""

    fenced_prompt = _sanitize_brand_leaks(raw_fenced, refs, user_brief=intent.raw_brief).replace(
        brief_sentinel, intent.raw_brief
    )
    outer_fence = _compute_outer_fence(fenced_prompt)

    ref_rows = []
    for i, r in enumerate(refs, 1):
        s = r["slug"]
        rel_bp = f"wiki/targets/{s}/prompt-blueprint.md"
        rel_dj = f"wiki/targets/{s}/assets/desktop-journey.webp"
        rel_mj = f"wiki/targets/{s}/assets/mobile-journey.webp"
        libs_txt = ", ".join(r.get("scroll_libs") or []) or "CSS"
        ref_rows.append(
            f"| {i} | `{s}` | {r['assigned_role']} | `{r['polarity']}` (`{r['bg_hex']}` / `{r['accent_hex']}`) | "
            f"`{r['desktop_keyframes_count']} kf` ({int(r['scroll_coverage']*100)}%) · {libs_txt} | "
            f"`{r['match_score']:.2f}` | [Blueprint]({rel_bp}) · [Desktop WebP]({rel_dj}) · [Mobile WebP]({rel_mj}) |"
        )
    pb_links = ", ".join(f"[{pb['title']}]({pb['rel_path']})" for pb in playbooks) or "None"
    conf_note = (
        f"\n> **Reference Match Confidence**: Moderate (`top_score={primary['match_score']:.2f} < 1.25`) — use references for structural layout and responsive rhythm while tailoring brand mood directly to the user brief."
        if float(primary.get("match_score") or 0.0) < 1.25
        else ""
    )

    full_markdown = f"""# Composed UI Generation Prompt

> **User Brief**: {intent.raw_brief}  
> **Parsed Intent**: polarity=`{intent.polarity or 'auto'}`, motion=`{intent.motion_level}`, hero=`{intent.hero_style}`, verticals=`{', '.join(intent.verticals)}`, stack=`{intent.stack or 'stack-agnostic'}`  
> **Matched Playbooks**: {pb_links}  
> **Note**: Reference links below are relative to the `fleet/` repository root. Attach `desktop-journey.webp` and `mobile-journey.webp` when invoking a multimodal coding model.{conf_note}

## Grounded Reference Inspirations (Verified Live `behavioral_journey_v2` Catalog)

| # | Reference Target | Synthesis Role | Polarity & Tokens | Scroll & Motion | Score | Visual & Blueprint Links |
| :-: | :--- | :--- | :--- | :--- | :-: | :--- |
{chr(10).join(ref_rows)}

---

## Master Generation Prompt (Copy-Paste Ready)

{outer_fence}markdown
{fenced_prompt}
{outer_fence}
"""

    result = {
        "brief": intent.raw_brief,
        "intent": asdict(intent),
        "references": refs,
        "playbooks": playbooks,
        "fenced_prompt": fenced_prompt,
        "markdown": full_markdown,
    }
    result["validation"] = validate_composed_prompt(result, wiki_targets_dir=wiki_targets_dir)
    return result


def validate_composed_prompt(
    result: Dict[str, Any],
    wiki_targets_dir: Path = DEFAULT_FLEET_WIKI_DIR,
) -> Dict[str, Any]:
    """
    S1/S2/S5/S9/S10/S11/H1/N2/N3/N4: Comprehensive deterministic quality gate:
    - All 8 sections, >= 100 lines, valid :root CSS syntax, cubic-bezier(), 1440px/390px specs
    - Strict polarity luma match
    - Strict WCAG 2.1 contrast checks (ink >= 4.5:1, muted >= 4.5:1 on bg & surface, focus_ring >= 3.0:1)
    - Ascending valid CSS radii (--radius-sm <= --radius-md, zero "(pill)" in :root)
    - Container max-width <= 1440px
    - Minimal-motion consistency (zero parallax/kinetic sweeps when motion_level == "minimal")
    - Zero generic AI-slop phrases, zero "[reference-pattern]" placeholders, zero leaked reference brand/domain tokens
    - All cited reference desktop/mobile WebP filmstrips exist on disk
    """
    issues: List[str] = []
    fenced = result.get("fenced_prompt") or ""
    intent = result.get("intent") or {}
    refs = result.get("references") or []
    user_brief = intent.get("raw_brief") or result.get("brief") or ""

    lines = fenced.splitlines()
    if len(lines) < 100:
        issues.append(f"Composed prompt too short ({len(lines)} lines < 100)")

    required_headings = [
        "## 1. Visual Persona",
        "## 2. Harmonized Design Token Contract",
        "## 3. Typography & Editorial Hierarchy Contract",
        "## 4. Spatial Grid, Viewport Geometry & Responsive Reflow",
        "## 5. Top-to-Bottom Scroll Choreography & Motion Physics",
        "## 6. Interactive Micro-Physics & Component States",
        "## 7. Multi-Page Route Architecture & Transitions",
        "## 8. Technical Deliverables & Implementation Constraints",
    ]
    for h in required_headings:
        if h not in fenced:
            issues.append(f"Missing required section heading: {h}")

    if ":root {" not in fenced:
        issues.append("Missing :root CSS token contract")
    if "cubic-bezier(" not in fenced:
        issues.append("Missing concrete cubic-bezier() easing curve")
    if "1440" not in fenced or "390" not in fenced:
        issues.append("Missing explicit 1440px desktop / 390px mobile responsive specs")
    if "[reference-pattern]" in fenced:
        issues.append("Unsanitized '[reference-pattern]' placeholder leaked into fenced prompt")

    # Parse :root tokens for strict CSS, polarity, WCAG contrast, radii, and container checks
    def _root_val(name: str) -> Optional[str]:
        m = re.search(rf"^\s*{re.escape(name)}:\s*([^;\n]+);", fenced, re.M)
        return m.group(1).strip() if m else None

    bg_val = _root_val("--canvas-bg")
    surf_val = _root_val("--surface-elevated")
    ink_val = _root_val("--ink-primary")
    muted_val = _root_val("--ink-muted")
    focus_val = _root_val("--focus-ring")
    r_sm_val = _root_val("--radius-sm")
    r_md_val = _root_val("--radius-md")
    cmax_val = _root_val("--container-max")

    req_pol = intent.get("polarity")
    if req_pol and bg_val:
        luma = hex_luma(bg_val)
        if req_pol == "light" and luma < 110.0:
            issues.append(f"Polarity violation: user requested light mode, got dark canvas {bg_val} (luma={luma:.1f})")
        elif req_pol == "dark" and luma >= 110.0:
            issues.append(f"Polarity violation: user requested dark mode, got light canvas {bg_val} (luma={luma:.1f})")

    if bg_val and ink_val and wcag_contrast(ink_val, bg_val) < 4.5:
        issues.append(f"WCAG AA failure: --ink-primary {ink_val} on {bg_val} = {wcag_contrast(ink_val, bg_val)}:1 (<4.5:1)")
    if bg_val and muted_val and wcag_contrast(muted_val, bg_val) < 4.5:
        issues.append(f"WCAG AA failure: --ink-muted {muted_val} on {bg_val} = {wcag_contrast(muted_val, bg_val)}:1 (<4.5:1)")
    if surf_val and muted_val and wcag_contrast(muted_val, surf_val) < 4.5:
        issues.append(f"WCAG AA failure: --ink-muted {muted_val} on surface {surf_val} = {wcag_contrast(muted_val, surf_val)}:1 (<4.5:1)")
    if bg_val and focus_val and wcag_contrast(focus_val, bg_val) < 3.0:
        issues.append(f"WCAG non-text failure: --focus-ring {focus_val} on {bg_val} = {wcag_contrast(focus_val, bg_val)}:1 (<3.0:1)")
    if bg_val and surf_val and abs(hex_luma(surf_val) - hex_luma(bg_val)) < 8.0:
        issues.append(f"Invisible surface lift: --surface-elevated ({surf_val}) too close to --canvas-bg ({bg_val})")
    bord_val = _root_val("--hairline-border")
    if bg_val and bord_val and abs(hex_luma(bord_val) - hex_luma(bg_val)) < 18.0:
        issues.append(f"Invisible hairline border: --hairline-border ({bord_val}) too close to --canvas-bg ({bg_val})")

    # R2-1/R2-2: Validate font tokens (no emoji/symbol fonts, no quoted CSS generic families)
    for ftok in ("--font-display", "--font-body", "--font-mono"):
        fval = _root_val(ftok) or ""
        if any(bad in fval.lower() for bad in BANNED_FONT_SUBSTRINGS):
            issues.append(f"Banned emoji/icon font in {ftok}: {fval}")
        for gen in CSS_GENERIC_FAMILIES:
            if f"'{gen}'" in fval.lower() or f'"{gen}"' in fval.lower():
                issues.append(f"Quoted CSS generic keyword '{gen}' in {ftok}: {fval}")

    if r_sm_val and r_md_val:
        if "(" in r_sm_val or "(" in r_md_val:
            issues.append(f"Invalid CSS radius syntax in :root: sm={r_sm_val}, md={r_md_val}")
        else:
            sm_m = re.fullmatch(r"([0-9.]+)(px|rem)", r_sm_val)
            md_m = re.fullmatch(r"([0-9.]+)(px|rem)", r_md_val)
            if sm_m and md_m:
                sm_px = float(sm_m.group(1)) * (16.0 if sm_m.group(2) == "rem" else 1.0)
                md_px = float(md_m.group(1)) * (16.0 if md_m.group(2) == "rem" else 1.0)
                if sm_px > md_px:
                    issues.append(f"Inverted radius tokens: --radius-sm ({r_sm_val}) > --radius-md ({r_md_val})")

    if cmax_val:
        cm = re.fullmatch(r"([0-9.]+)(px|rem)", cmax_val)
        if not cm:
            issues.append(f"Invalid --container-max CSS length: {cmax_val}")
        else:
            cpx = float(cm.group(1)) * (16.0 if cm.group(2) == "rem" else 1.0)
            if cpx > 1440.0:
                issues.append(f"--container-max ({cmax_val}) exceeds 1440px desktop viewport")

    # Minimal-motion consistency check
    low_fenced = fenced.lower()
    if intent.get("motion_level") == "minimal":
        if "±5% vertical travel" in low_fenced or "full-bleed kinetic visual moments" in low_fenced:
            issues.append("Minimal-motion brief contains contradictory parallax/kinetic directives")

    for phrase in BANNED_SLOP_PHRASES:
        if phrase in low_fenced:
            issues.append(f"Generic AI-slop phrase detected: '{phrase}'")

    for tok in _brand_leak_tokens(refs, exclude_text=user_brief):
        if re.search(rf"(?<!\w){re.escape(tok)}(?!\w)", fenced, re.I):
            issues.append(f"Leaked reference brand/domain token inside fenced prompt: {tok}")

    for r in refs:
        s = r.get("slug", "")
        ad = wiki_targets_dir / s / "assets"
        if not (ad / "desktop-journey.webp").exists() or not (ad / "mobile-journey.webp").exists():
            issues.append(f"Cited reference missing WebP filmstrips on disk: {s}")

    return {
        "ok": len(issues) == 0,
        "line_count": len(lines),
        "reference_count": len(refs),
        "issues": issues,
    }
