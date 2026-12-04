"""
Grounded UI Prompt Composer (`ui-prompt-composer`).

Indexes all verified live `behavioral_journey_v2` target blueprints, `behavior.json`
telemetry, and `computed_styles.json` tokens into a hybrid SQLite + `sqlite-vec`
profile store, retrieves the top-K matching real-world references for any natural-language
user brief, and synthesizes a coherent, self-contained, zero-AI-slop Master Generation
Prompt tailored to the user's app (with zero third-party brand/domain leakage).
"""

from __future__ import annotations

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

# Vertical keyword taxonomy (compiled with word-boundary regexes so "ai" never matches "waiter"/"paint")
VERTICAL_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "design-studio": (
        "design studio", "creative studio", "brand studio", "branding studio", "digital studio",
        "design agency", "creative agency", "brand agency", "studio", "identity", "art direction",
        "typography", "graphic design", "motion design", "interaction design", "product design",
    ),
    "agency": (
        "agency", "digital agency", "creative agency", "branding", "consultancy", "collective",
        "client work", "case study", "case studies", "selected work",
    ),
    "photography": (
        "photography", "photographer", "film", "cinema", "cinematography", "director",
        "35mm", "editorial photo", "gallery", "visuals", "lookbook", "video production",
    ),
    "architecture": (
        "architecture", "architect", "architectural", "interior", "spatial", "real estate",
        "building", "residence", "property", "urban", "furniture", "industrial design",
    ),
    "ecommerce": (
        "ecommerce", "e-commerce", "shop", "store", "storefront", "product", "products", "catalog",
        "boutique", "merch", "cart", "collection", "apparel", "jewelry", "skincare", "beverage", "ceramics",
    ),
    "saas": (
        "saas", "platform", "software", "dashboard", "workflow", "workspace", "analytics",
        "developer", "api", "cloud", "enterprise", "fintech", "productivity", "tool",
    ),
    "ai-tech": (
        "ai", "artificial intelligence", "llm", "agent", "autonomous", "robotics", "defense",
        "aerospace", "hardware", "quantum", "machine learning", "neural", "tech", "web3", "crypto",
    ),
    "portfolio": (
        "portfolio", "personal site", "freelance", "creative developer", "engineer", "designer",
        "selected projects", "resume", "cv",
    ),
    "editorial": (
        "editorial", "magazine", "journal", "publication", "news", "essay", "storytelling",
        "archive", "culture", "book", "press",
    ),
    "fashion": (
        "fashion", "streetwear", "luxury", "couture", "runway", "garment", "clothing", "wear",
    ),
    "food-hospitality": (
        "restaurant", "hotel", "hospitality", "cafe", "coffee", "wine", "bakery", "culinary",
        "travel", "resort", "wellness", "spa",
    ),
    "culture-art": (
        "museum", "exhibition", "art", "artist", "sculpture", "music", "band", "festival",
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
    "airy", "clean white", "light-substrate", "daylight", "minimal light", "alabaster",
)
DARK_KEYWORDS = (
    "dark", "dark mode", "obsidian", "noir", "black", "midnight", "pitch-black",
    "pitch black", "cyberpunk", "neon", "moody dark", "charcoal", "night",
)
HIGH_MOTION_KEYWORDS = (
    "motion", "motion hero", "kinetic", "animated", "animation", "gsap", "lenis",
    "scroll", "scroll-driven", "parallax", "interactive hero", "fluid motion",
    "choreographed", "3d", "webgl", "three.js", "shader", "dynamic",
)
MINIMAL_MOTION_KEYWORDS = (
    "minimal", "minimalist", "static", "no animation", "calm", "austere", "quiet", "zero motion", "still",
)
WEBGL_KEYWORDS = (
    "webgl", "three.js", "threejs", "3d", "shader", "glsl", "canvas hero", "interactive 3d",
)
STACK_PATTERNS: List[Tuple[str, str]] = [
    (r"\bnext\.?js\b", "Next.js (App Router) + TypeScript + Tailwind CSS"),
    (r"\bastro\b", "Astro + TypeScript + Tailwind CSS"),
    (r"\bsvelte(?:kit)?\b", "SvelteKit + TypeScript + CSS Custom Properties"),
    (r"\bvue|nuxt\b", "Nuxt / Vue 3 + TypeScript + Tailwind CSS"),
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
}


def _compile_word_patterns(words: Tuple[str, ...]) -> List[re.Pattern[str]]:
    return [re.compile(rf"(?<!\w){re.escape(w)}(?!\w)", re.I) for w in words]


_VERTICAL_PATTERNS: Dict[str, List[re.Pattern[str]]] = {
    k: _compile_word_patterns(v) for k, v in VERTICAL_KEYWORDS.items()
}
_LIGHT_PATTERNS = _compile_word_patterns(LIGHT_KEYWORDS)
_DARK_PATTERNS = _compile_word_patterns(DARK_KEYWORDS)
_HIGH_MOTION_PATTERNS = _compile_word_patterns(HIGH_MOTION_KEYWORDS)
_MINIMAL_MOTION_PATTERNS = _compile_word_patterns(MINIMAL_MOTION_KEYWORDS)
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


def hex_luma(hex_color: str) -> float:
    r, g, b = _hex_to_rgb(hex_color)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _harmonize_surface_and_border(
    bg_hex: str,
    ink_hex: str,
    surface_hex: str,
    border_hex: str,
    accent_hex: str,
) -> Tuple[str, str]:
    """
    F8: Ensure elevated surface & hairline border are low-chroma neutrals coherent
    with bg_hex (never saturated teal surfaces or accent-blue hairlines).
    """
    bg_luma = hex_luma(bg_hex)
    surf_luma = hex_luma(surface_hex)
    if _hex_chroma(surface_hex) > 36 or abs(surf_luma - bg_luma) > 55 or surface_hex.lower() == accent_hex.lower():
        surface_hex = _mix_hex(bg_hex, ink_hex, 0.05 if bg_luma >= 110 else 0.08)

    bord_luma = hex_luma(border_hex)
    if (
        _hex_chroma(border_hex) > 32
        or abs(bord_luma - bg_luma) > 95
        or border_hex.lower() == accent_hex.lower()
        or border_hex.lower() == bg_hex.lower()
    ):
        border_hex = _mix_hex(bg_hex, ink_hex, 0.14 if bg_luma >= 110 else 0.18)

    return surface_hex.lower(), border_hex.lower()


def _sanitize_css_length(val: str, min_px: float = 16.0, fallback: str = "24px") -> str:
    """F6: Validate numeric px/rem length and clamp to >= min_px."""
    v = (val or "").strip()
    if not v or "var(" in v or "e+" in v.lower() or "e-" in v.lower():
        return fallback
    m = re.fullmatch(r"([0-9]*\.?[0-9]+)(px|rem)", v, re.I)
    if not m:
        return fallback
    num = float(m.group(1))
    unit = m.group(2).lower()
    px = num * 16.0 if unit == "rem" else num
    if px < min_px or px > 256.0:
        return fallback
    return f"{int(round(px))}px" if unit == "px" else f"{num:g}rem"


def _sanitize_radii(raw_radii: List[str]) -> List[str]:
    """F6: Keep only valid numeric px/rem border radii (<= 64px or pill); drop var(), %, sci-notation."""
    clean: List[str] = []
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
            tok = "9999px (pill)"
        elif 0 <= px <= 64:
            tok = f"{int(round(px))}px" if unit == "px" else f"{num:g}rem"
        else:
            continue
        if tok not in clean:
            clean.append(tok)
    return clean[:4] or ["0px", "8px", "9999px (pill)"]


def _classify_beziers(raw_beziers: List[str]) -> Tuple[str, str]:
    """
    F10: Classify cubic-bezier(x1, y1, x2, y2) curves by shape so ease-in curves
    like (.4, 0, 1, 1) are never used for hero/entrance reveals.
    Returns (primary_interactive_bezier, reveal_ease_out_bezier).
    """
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
        # Reject pure ease-in (starts flat y1<=0.15 and ends steep x2>=0.85)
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
    """F11: Normalize measured H1/H2/Body into clean, non-contradictory scale contracts ensuring H1 > H2 > Body."""
    h1_px = _parse_px_size(h1_raw) or 64.0
    h2_px = _parse_px_size(h2_raw) or 36.0
    body_px = _parse_px_size(body_raw) or 16.0

    # Clamp to realistic editorial bounds and enforce strict H1 > H2 > Body hierarchy
    body_px = max(14.0, min(20.0, body_px))
    h2_px = max(body_px + 10.0, min(56.0, h2_px))
    h1_px = max(h2_px + 14.0, min(112.0, h1_px))

    def _extract_weight(raw: str, default: str) -> str:
        mw = re.search(r"font-weight:\s*(\d{3})", raw or "")
        return mw.group(1) if mw else default

    h1_w = int(_extract_weight(h1_raw, "500"))
    h2_w = min(h1_w, int(_extract_weight(h2_raw, "500")))
    body_w = int(_extract_weight(body_raw, "400"))

    h1_min = max(32, int(round(h1_px * 0.55)))
    h2_min = max(22, int(round(h2_px * 0.65)))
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
    """F2: Word-boundary regex matching so 'ai' never fires on 'waiter'/'paint'."""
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
        except Exception:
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
    display_font = disp_m.group(1).strip() if disp_m else "Inter, system-ui, sans-serif"
    body_font = body_m.group(1).strip() if body_m else display_font
    mono_font = mono_m.group(1).strip() if mono_m else "ui-monospace, SFMono-Regular, monospace"

    h1_m = re.search(r"-\s*\*\*Hero Display \(`H1`\)\*\*:\s*(.+)", bp_txt)
    h2_m = re.search(r"-\s*\*\*Section Heading \(`H2`\)\*\*:\s*(.+)", bp_txt)
    p_m = re.search(r"-\s*\*\*Body Copy\*\*:\s*(.+)", bp_txt)
    h1_scale = h1_m.group(1).strip() if h1_m else "font-size: 64px"
    h2_scale = h2_m.group(1).strip() if h2_m else "font-size: 36px"
    body_scale = p_m.group(1).strip() if p_m else "font-size: 16px"

    cmax_m = re.search(r"-\s*\*\*Master Container Bounds\*\*:\s*`([^`]+)`", bp_txt)
    pad_m = re.search(r"-\s*\*\*Canvas Lateral Padding & Spacing\*\*:\s*`([^`]+)` lateral canvas padding with `([^`]+)` grid gap", bp_txt)
    rad_m = re.search(r"-\s*\*\*Border Radius Scale\*\*:\s*(.+)", bp_txt)
    container_max = cmax_m.group(1).strip() if cmax_m else "1320px"
    grid_pad = _sanitize_css_length(pad_m.group(1).strip() if pad_m else "24px", min_px=16.0, fallback="24px")
    grid_gap = _sanitize_css_length(pad_m.group(2).strip() if pad_m else "24px", min_px=12.0, fallback="24px")
    radii = _sanitize_radii(re.findall(r"`([^`]+)`", rad_m.group(1)) if rad_m else [])

    beziers = list(dict.fromkeys(re.findall(r"cubic-bezier\([^)]+\)", bp_txt)))[:4] or ["cubic-bezier(0.22, 1, 0.36, 1)"]
    scroll_driver = behavior.get("scroll_driver") or "native"
    scroll_libs = list(behavior.get("scroll_libs") or [])
    if "GSAP" in bp_txt and not any("gsap" in l.lower() for l in scroll_libs):
        scroll_libs.append("GSAP")
    if "Lenis" in bp_txt and not any("lenis" in l.lower() for l in scroll_libs):
        scroll_libs.append("Lenis")
    if ("Three.js" in bp_txt or "WebGL" in archetype) and not any("three" in l.lower() or "webgl" in l.lower() for l in scroll_libs):
        scroll_libs.append("Three.js / WebGL")
    has_webgl = capture_tier == "tier2_webgl" or any("webgl" in l.lower() or "three" in l.lower() for l in scroll_libs)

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

    vertical_tags = _infer_verticals(f"{slug.replace('-', ' ')} {title} {summary} {archetype}")
    if not vertical_tags:
        vertical_tags = ["design-studio" if has_webgl or scroll_libs else "editorial"]

    embed_text = (
        f"Target: {title}. Archetype: {archetype}. Polarity: {polarity} mode ({bg_hex} canvas, {ink_hex} ink, {accent_hex} accent). "
        f"Verticals: {', '.join(vertical_tags)}. Summary: {summary}. "
        f"Typography: display {display_font}, body {body_font}. "
        f"Motion & Scroll: {scroll_driver} driver, libs {', '.join(scroll_libs) or 'CSS transitions'}, "
        f"beziers {', '.join(beziers[:2])}, {len(desk_kfs)} desktop keyframes covering {int(scroll_coverage * 100)}% of {max_h}px. "
        f"Interactive: nav_drawer={bool(nav_p.get('triggered'))}, hover_diffs={len(hover_diffs)}, "
        f"interactive_controls={bool(inter_p.get('triggered'))}, theme_toggle={bool(theme_p.get('changed'))}, "
        f"subpages={len(subpage_paths)} ({transition_type})."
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
    conn.enable_load_extension(False)  # F18: disable extension loading immediately after sqlite_vec loads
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
    conn = get_composer_db(db_path)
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

    conn.close()
    light_cnt = sum(1 for p in profiles if p["polarity"] == "light")
    dark_cnt = sum(1 for p in profiles if p["polarity"] == "dark")
    return {
        "indexed": len(profiles),
        "skipped_blocked": skipped,
        "light": light_cnt,
        "dark": dark_cnt,
    }


def parse_user_brief(brief: str, stack_override: Optional[str] = None) -> BriefIntent:
    """F2/F3/F14: Deterministically decompose a user brief using word-boundary regexes and negation stripping."""
    single_line = re.sub(r"\s+", " ", (brief or "")).strip()
    cleaned = _NEGATION_RE.sub(" ", single_line)

    # Polarity detection (count family presence once, negation stripped)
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
    high_motion = any(p.search(cleaned) for p in _HIGH_MOTION_PATTERNS) or wants_webgl
    min_motion = any(p.search(cleaned) for p in _MINIMAL_MOTION_PATTERNS)
    motion_level = "minimal" if (min_motion and not high_motion) else ("high" if high_motion else "medium")

    verticals = _infer_verticals(single_line)
    if not verticals:
        verticals = ["design-studio"]

    if wants_webgl:
        hero_style = "webgl-interactive-hero"
    elif (re.search(r"\bmotion\b", cleaned, re.I) and re.search(r"\bhero\b", cleaned, re.I)) or high_motion:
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
    """F9: Transparent hybrid re-ranking combining vector similarity + structured design facets."""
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

    overlap = set(intent.verticals) & set(profile.get("vertical_tags") or [])
    if overlap:
        bonus = min(0.36, 0.24 + 0.06 * (len(overlap) - 1))
        score += bonus
        reasons.append(f"vertical={','.join(sorted(overlap))}(+{bonus:.2f})")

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
        score += 0.24
        reasons.append("webgl(+0.24)")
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
) -> List[Dict[str, str]]:
    mapping = [
        ("agency-and-ecommerce-patterns.md", {"design-studio", "agency", "ecommerce", "fashion", "portfolio"}),
        ("architectural-and-spatial-patterns.md", {"architecture", "photography", "editorial", "food-hospitality", "culture-art"}),
        ("tech-and-experimental-patterns.md", {"saas", "ai-tech"}),
    ]
    selected: List[Dict[str, str]] = []
    vset = set(intent.verticals)
    for fname, tags in mapping:
        p = playbooks_dir / fname
        if not p.exists():
            continue
        if (vset & tags) or (intent.wants_webgl and "tech-and-experimental" in fname):
            first_h = ""
            for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("# "):
                    first_h = line[2:].strip()
                    break
            selected.append({"file": fname, "rel_path": f"wiki/playbooks/{fname}", "title": first_h or fname})
    if not selected and (playbooks_dir / "agency-and-ecommerce-patterns.md").exists():
        selected.append({
            "file": "agency-and-ecommerce-patterns.md",
            "rel_path": "wiki/playbooks/agency-and-ecommerce-patterns.md",
            "title": "Agency & E-Commerce Design Patterns",
        })
    return selected[:2]


def retrieve_references(
    brief: str,
    intent: Optional[BriefIntent] = None,
    top_k: int = 4,
    db_path: Path = DEFAULT_COMPOSER_DB_PATH,
) -> List[Dict[str, Any]]:
    """F4: Retrieve and hybrid-rerank top-K live references with hard polarity filtering when polarity is requested."""
    if intent is None:
        intent = parse_user_brief(brief)
    if not db_path.exists():
        raise FileNotFoundError(f"Prompt composer index not found at {db_path}. Run 'reverse-harness index-prompts' first.")

    conn = get_composer_db(db_path)
    model = get_embed_model()

    query_text = (
        f"{intent.raw_brief}. Polarity: {intent.polarity or 'any'}. "
        f"Verticals: {', '.join(intent.verticals)}. "
        f"Hero: {intent.hero_style}. Motion: {intent.motion_level}."
    )
    qvec = pack_vector(list(list(model.embed([query_text]))[0]))

    total_rows = int(conn.execute("SELECT COUNT(*) FROM target_profiles").fetchone()[0])
    k_fetch = min(max(total_rows, 1), max(120, top_k * 20))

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
    conn.close()

    scored: List[Tuple[float, List[str], Dict[str, Any]]] = []
    for prof_json, dist in rows:
        prof = json.loads(prof_json)
        # F4: Hard polarity filter when user explicitly requested light or dark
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
    role_names = [
        "Primary Visual & Token Anchor",
        "Motion & Scroll Choreography Reference",
        "Multi-Page & Interactive Reference",
        "Secondary Editorial & Layout Reference",
    ]
    for sc, reasons, prof in scored:
        if prof["slug"] in seen_slugs:
            continue
        seen_slugs.add(prof["slug"])
        idx = len(chosen)
        entry = dict(prof)
        entry["match_score"] = sc
        entry["match_reasons"] = reasons
        entry["assigned_role"] = role_names[idx] if idx < len(role_names) else f"Reference #{idx + 1}"
        chosen.append(entry)
        if len(chosen) >= top_k:
            break

    return chosen


def _brand_leak_tokens(refs: List[Dict[str, Any]]) -> List[str]:
    """F13: Collect slugs, hosts (with & without www.), titles, and distinctive slug tokens."""
    tokens: List[str] = []
    for r in refs:
        slug = (r.get("slug") or "").strip()
        url = (r.get("url") or "").strip()
        title = (r.get("title") or "").strip()
        host = urlparse(url).netloc.lower() if url else ""
        bare_host = host[4:] if host.startswith("www.") else host
        for tok in (url, host, bare_host, slug):
            if tok and len(tok) >= 4:
                tokens.append(tok)
        if title and len(title) >= 5 and title.lower() not in COMMON_SLUG_WORDS:
            tokens.append(title)
        for part in re.split(r"[-_]+", slug.lower()):
            if len(part) >= 6 and part not in COMMON_SLUG_WORDS and part not in ("com", "org", "net", "studio"):
                tokens.append(part)
    # Longest first so partial replacements don't mangle longer tokens
    return sorted(set(tokens), key=lambda x: -len(x))


def _sanitize_brand_leaks(text: str, refs: List[Dict[str, Any]]) -> str:
    out = text
    for tok in _brand_leak_tokens(refs):
        out = re.sub(rf"(?<!\w){re.escape(tok)}(?!\w)", "[reference-pattern]", out, flags=re.I)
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
    """F5: Generate domain-matched Desktop (1440px) & Mobile (390px) ASCII wireframes."""
    def _b(text: str, width: int = 70) -> str:
        return f"│ {text[:width]:<{width}s} │"

    def _m(text: str, width: int = 32) -> str:
        return f"│ {text[:width]:<{width}s} │"

    vset = set(intent.verticals)
    if vset & {"ecommerce", "fashion"}:
        nav = "DESKTOP (1440px) — FIXED HEADER (64px) | Logo · Shop · About · Bag"
        hero = f"[0%-18%]  EDITORIAL PRODUCT HERO (bg: {bg_hex}, ink: {ink_hex})"
        hero_sub = "          Featured Piece + Headline + Single Primary Shop CTA"
        sec2 = f"[18%-50%] PRODUCT LISTING GRID (max-w: {container_max}, gap: {grid_gap})"
        c1, c2 = "Product Card 01 (Price)", "Product Card 02 (Add)"
        sec3 = "[50%-80%] PDP PREVIEW & CRAFT (Gallery | Sticky Specs + Buy Bar)"
        sec3_sub = "          Full-Height Detail Photos      | Dimensions, Craft & CTA"
        mob_lines = [
            "MOBILE (390px) — Bar + [Bag]",
            "Editorial Product Hero (90svh)",
            "Filter Chips + 1-Col Grid",
            "PDP Gallery + Sticky Buy Bar",
            "Craftsmanship Notes & Footer",
        ]
    elif vset & {"saas", "ai-tech"}:
        nav = "DESKTOP (1440px) — FIXED HEADER (64px) | Logo · Platform · Specs"
        hero = f"[0%-18%]  {'WEBGL 3D' if intent.wants_webgl else 'KINETIC'} SYSTEM HERO (bg: {bg_hex}, ink: {ink_hex})"
        hero_sub = "          Interactive System Stage + Telemetry HUD + Primary CTA"
        sec2 = f"[18%-50%] CAPABILITIES & TELEMETRY (max-w: {container_max}, gap: {grid_gap})"
        c1, c2 = "Subsystem Module 01 (Specs)", "Subsystem 02 (Metrics)"
        sec3 = "[50%-80%] ARCHITECTURE & BENCHMARKS (Sticky Rail | Spec Tabs)"
        sec3_sub = "          System Diagram / 3D Viewer     | Latency, API & Specs"
        mob_lines = [
            "MOBILE (390px) — Bar + [Menu]",
            "System Hero + Canvas Frame",
            "Capabilities (1-col cards)",
            "Collapsible Spec Tabs",
            "Enterprise CTA & Footer",
        ]
    elif "photography" in vset:
        nav = "DESKTOP (1440px) — FIXED HEADER (64px) | Name · Archive · About · Info"
        hero = f"[0%-18%]  FULL-BLEED VISUAL HERO (bg: {bg_hex}, ink: {ink_hex})"
        hero_sub = "          Edge-to-Edge Frame + Minimal Title + Index Counter (01/06)"
        sec2 = f"[18%-50%] ASYMMETRIC CONTACT SHEET (max-w: {container_max}, gap: {grid_gap})"
        c1, c2 = "Series 01 (35mm / Plate)", "Series 02 (Editorial)"
        sec3 = "[50%-80%] EXHIBITION ARCHIVE & CREDITS (Sticky Year | Hover Preview)"
        sec3_sub = "          Chronological Index Table      | Active Frame Preview"
        mob_lines = [
            "MOBILE (390px) — Name + [Menu]",
            "Full-Bleed Visual Hero (92svh)",
            "1-Col Editorial Plate Stream",
            "Archive Index List & Bio",
            "Representation & Footer",
        ]
    else:
        nav = "DESKTOP (1440px) — FIXED HEADER (64px) | Logo · Work · About · Inquiry"
        hero = f"[0%-18%]  MOTION HERO STAGE (100svh, bg: {bg_hex}, ink: {ink_hex})"
        hero_sub = "          Oversized Display H1 + Kinetic Visual Canvas + Scroll Cue"
        sec2 = f"[18%-50%] ASYMMETRIC CASE STUDY GRID (max-w: {container_max}, gap: {grid_gap})"
        c1, c2 = "Selected Case Study 01", "Selected Case Study 02"
        sec3 = "[50%-80%] STUDIO MANIFESTO & CAPABILITIES (Sticky Index | Scroll Details)"
        sec3_sub = "          Sticky Chapter Counter (01/04) | Disciplines & Outcomes"
        mob_lines = [
            "MOBILE (390px) — Bar + [Menu]",
            "Motion Hero (stacked, 92svh)",
            "Selected Work (1-col stack)",
            "Capabilities Accordion / List",
            "Inquiry CTA & Footer",
        ]

    desktop_box = "\n".join([
        "┌" + "─" * 72 + "┐",
        _b(nav),
        "├" + "─" * 72 + "┤",
        _b(hero),
        _b(hero_sub),
        "├" + "─" * 72 + "┤",
        _b(sec2),
        _b("          +------------------------------+  +------------------------+"),
        _b(f"          | {c1:<28s} |  | {c2:<22s} |"),
        _b("          +------------------------------+  +------------------------+"),
        "├" + "─" * 72 + "┤",
        _b(sec3),
        _b(sec3_sub),
        "├" + "─" * 72 + "┤",
        _b(f"[80%-100%] CTA BAND + STRUCTURAL FOOTER (surface: {surface_hex})"),
        "└" + "─" * 72 + "┘",
    ])
    mobile_box = "\n".join([
        "┌" + "─" * 34 + "┐",
        _m(mob_lines[0]),
        "├" + "─" * 34 + "┤",
        *[_m(line) for line in mob_lines[1:]],
        "└" + "─" * 34 + "┘",
    ])
    return f"{desktop_box}\n\n{mobile_box}"


def _compute_outer_fence(content: str) -> str:
    """F14: Compute a Markdown backtick fence strictly longer than any backtick run inside content."""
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
    End-to-end grounded prompt synthesis:
    1. Parse brief -> BriefIntent (word-boundary + negation aware)
    2. Retrieve top-K live behavioral_journey_v2 references (hard polarity filter) + playbooks
    3. Synthesize a coherent, original, zero-slop Master Generation Prompt (8 sections)
    4. Validate with deterministic quality checks
    """
    intent = parse_user_brief(brief, stack_override=stack)
    refs = retrieve_references(brief, intent=intent, top_k=top_k, db_path=db_path)
    playbooks = select_matching_playbooks(intent, playbooks_dir=playbooks_dir)

    primary = refs[0]
    motion_ref = next(
        (r for r in refs if any(k in " ".join(r.get("scroll_libs") or []).lower() for k in ("gsap", "lenis", "framer"))),
        refs[min(1, len(refs) - 1)],
    )
    inter_ref = next(
        (r for r in refs if r.get("hover_diffs") or r.get("nav_triggered") or r.get("subpage_paths")),
        refs[min(2, len(refs) - 1)],
    )

    # F8: Harmonize palette strictly from primary anchor + sanity-check surface & hairline border
    bg_hex = primary["bg_hex"]
    ink_hex = primary["ink_hex"]
    accent_hex = primary["accent_hex"]
    muted_hex = primary["muted_hex"]
    surface_hex, border_hex = _harmonize_surface_and_border(
        bg_hex, ink_hex, primary["surface_hex"], primary["border_hex"], accent_hex
    )
    polarity_label = "Light-Substrate" if primary["polarity"] == "light" else "Dark-Substrate"

    disp_font = primary["display_font"]
    body_font = primary["body_font"]
    mono_font = primary["mono_font"]
    h1_contract, h2_contract, body_contract = _normalize_type_scales(
        primary["h1_scale"], primary["h2_scale"], primary["body_scale"]
    )

    # F10: Classify easing curves (reject ease-in for reveals!)
    raw_beziers = list(dict.fromkeys((motion_ref.get("beziers") or []) + (primary.get("beziers") or [])))
    primary_bezier, reveal_bezier = _classify_beziers(raw_beziers)

    # F9: Filter motion_libs — exclude WebGL/Three.js unless user wants WebGL; respect minimal motion
    raw_libs = list(dict.fromkeys((motion_ref.get("scroll_libs") or []) + (primary.get("scroll_libs") or [])))
    if not intent.wants_webgl:
        raw_libs = [l for l in raw_libs if "webgl" not in l.lower() and "three" not in l.lower()]
    if intent.motion_level == "minimal":
        motion_libs_str = "Native CSS transitions + IntersectionObserver (restrained micro-motion only)"
    elif raw_libs:
        motion_libs_str = ", ".join(raw_libs[:3])
    elif intent.motion_level == "high":
        motion_libs_str = "Lenis Smooth Scroll, GSAP + ScrollTrigger"
    else:
        motion_libs_str = "Native CSS transitions + IntersectionObserver"

    # F10: Deduplicated kebab-case hover specs, guaranteed >= 2 entries
    def _clean_css_list(val: str) -> str:
        parts = [p.strip() for p in re.split(r",\s*(?![^()]*\))", (val or "").strip()) if p.strip()]
        deduped = list(dict.fromkeys(parts))
        return ", ".join(deduped[:2]) if deduped else val

    hover_specs: List[str] = []
    seen_hover_roles = set()
    for r in refs:
        for hd in (r.get("hover_diffs") or []):
            role = hd.get("role", "cta")
            if role in seen_hover_roles:
                continue
            seen_hover_roles.add(role)
            props = ", ".join(_camel_to_kebab(p) for p in hd["props"])
            dur = _clean_css_list(hd.get("duration", "0.25s"))
            ease = _clean_css_list(hd.get("easing", primary_bezier))
            hover_specs.append(
                f"  - **`{role}`**: Animate `{props}` over `{dur}` using `{ease}` (no abrupt layout shift)."
            )
            if len(hover_specs) >= 3:
                break
        if len(hover_specs) >= 3:
            break
    if "primary_cta" not in seen_hover_roles and len(hover_specs) < 2:
        hover_specs.append(
            f"  - **`primary_cta`**: Animate `transform`, `background-color`, and `color` over `0.28s` using `{primary_bezier}`."
        )
    if len(hover_specs) < 2:
        hover_specs.append(
            f"  - **`showcase_card`**: Subtle media scale (`scale(1.03)`) inside `overflow: hidden` frame + hairline border highlight over `0.4s` using `{reveal_bezier}`."
        )

    # F6/F7: Clean, strictly harmonized :root token contract (zero noisy Tailwind/oklch/duplicate passthroughs)
    grid_pad = _sanitize_css_length(primary["grid_pad"], min_px=16.0, fallback="24px")
    grid_gap = _sanitize_css_length(primary["grid_gap"], min_px=12.0, fallback="24px")
    radii = _sanitize_radii(primary.get("radii") or [])[:2]
    radii_str = ", ".join(f"`{r}`" for r in radii)

    root_vars_block = "\n".join([
        f"  --canvas-bg: {bg_hex};",
        f"  --surface-elevated: {surface_hex};",
        f"  --ink-primary: {ink_hex};",
        f"  --ink-muted: {muted_hex};",
        f"  --accent-primary: {accent_hex};",
        f"  --hairline-border: {border_hex};",
        f"  --container-max: {primary['container_max']};",
        f"  --grid-gap: {grid_gap};",
        f"  --canvas-pad: {grid_pad};",
        f"  --radius-sm: {radii[0]};",
        f"  --radius-md: {radii[min(1, len(radii) - 1)]};",
        f"  --ease-primary: {primary_bezier};",
        f"  --ease-reveal: {reveal_bezier};",
    ])

    routes = _build_default_routes(intent)
    routes_md = "\n".join(f"  - **`{path}`**: {desc}" for path, desc in routes)
    nav_transition = inter_ref.get("transition_type", "SPA")
    if nav_transition == "direct":
        nav_transition = "SPA with smooth route-exit/enter curtain or cross-fade"

    target_doc_h = max(3600, min(9600, int(motion_ref.get("max_scroll_height") or 5400)))
    hero_directive = {
        "choreographed-motion-hero": (
            f"Full-viewport (`100svh`) choreographed motion hero: masked display headline line-by-line reveal "
            f"(`translateY(110%) -> 0` over `0.85s` with `{reveal_bezier}`), ambient kinetic visual/media stage "
            f"that responds smoothly to scroll progress (`0% -> 18%`), and a crisp single-row fixed header "
            f"(`height: 64px`, hairline bottom border `{border_hex}` appearing after `scrollY > 40px`)."
        ),
        "webgl-interactive-hero": (
            f"Full-viewport (`100svh`) interactive WebGL/Canvas hero stage with pointer-reactive shader/mesh "
            f"and deterministic high-contrast typography overlay (`{ink_hex}` on `{bg_hex}`), gracefully falling back "
            f"to a high-craft CSS/SVG composition when WebGL or reduced-motion is active."
        ),
        "editorial-product-hero": (
            f"Asymmetric editorial product hero (`100svh` max) pairing oversized display typography with a "
            f"high-resolution hero product frame, tactile hairline framing (`1px solid {border_hex}`), and a single high-contrast primary CTA."
        ),
        "editorial-architectural-hero": (
            f"Precision architectural hero (`min-height: 92svh`) anchored by generous negative space, crisp "
            f"modular grid guides, oversized display typography (`{disp_font}`), and restrained scroll-linked parallax."
        ),
    }[intent.hero_style]

    if intent.stack:
        stack_block = (
            f"- **Target Implementation Stack**: Build with **{intent.stack}**.\n"
            f"- **Motion Engine**: Integrate `{motion_libs_str}` with a global `prefers-reduced-motion: reduce` guard that disables smooth-scroll hijacking and collapses transforms to clean opacity fades."
        )
    else:
        stack_block = (
            f"- **Target Implementation Stack**: Stack-agnostic — implement cleanly in the user's chosen frontend framework (e.g., React/Next.js + Tailwind CSS, Astro, or semantic HTML/CSS/JS) preserving the exact `:root` token contract, grid geometry, and easing curves above.\n"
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
        intent, bg_hex, ink_hex, surface_hex, primary["container_max"], grid_gap
    )

    fenced_prompt = f"""# Master Zero-Shot Frontend Generation Prompt

> **User Brief**: {intent.raw_brief}
> **Synthesized Design Archetype**: {polarity_label} · {vertical_display} · {hero_display}

## 1. Visual Persona, Brand Positioning & Anti-AI-Slop Mandates
- **Original Identity**: Create an original, cohesive brand identity and authentic domain-specific copy tailored strictly to the user's brief (`{intent.raw_brief}`). Never use Latin placeholder copy or third-party brand names.
- **Anti-AI-Slop Mandates**:
  - **Zero generic SaaS clichés**: No purple-blue hero gradients, no soft floating 3-column feature cards with drop shadows, no generic stock icons, and no unmotivated glassmorphism blobs.
  - **Chromatic Discipline**: Enforce strict `{polarity_label.lower()}` polarity (`{bg_hex}` primary canvas, `{ink_hex}` primary ink, `{surface_hex}` elevated surface, `{accent_hex}` restrained interactive accent) with `1px solid {border_hex}` structural hairlines instead of heavy box-shadows.
  - **Tactile Grid & Rhythm**: Alternate full-bleed kinetic visual moments with tightly bounded editorial typography blocks (`max-width: {primary['container_max']}`) so every scroll chapter has distinct visual pacing.

## 2. Harmonized Design Token Contract (`:root`)
```css
:root {{
{root_vars_block}
}}
```
- **Semantic Color Contract**:
  - Primary Canvas Substrate: `{bg_hex}`
  - Elevated Surface / Secondary Panel: `{surface_hex}`
  - Primary Typography Ink: `{ink_hex}` (minimum WCAG AA contrast against `{bg_hex}`)
  - Secondary / Muted Copy: `{muted_hex}`
  - Interactive Accent / Focus State: `{accent_hex}`
  - Structural Hairline Border: `{border_hex}`
- **Corner Radius Scale**: {radii_str} (keep radii sharp and consistent across cards, buttons, and media frames).

## 3. Typography & Editorial Hierarchy Contract
- **Font Pairing**: {typo_line}
- **Type Scale & Rhythm**:
  - **Hero Display (`H1`)**: {h1_contract}
  - **Section Heading (`H2`)**: {h2_contract}
  - **Body Copy (`p`)**: {body_contract}
  - **Index / Metadata (`mono` / `label`)**: `0.75rem`–`0.8125rem`, uppercase or tabular-nums (`font-variant-numeric: tabular-nums`), `0.06em` tracking, `{muted_hex}`.

## 4. Spatial Grid, Viewport Geometry & Responsive Reflow (`1440px` → `390px`)
- **Desktop (`1440×900`)**: `max-width: {primary['container_max']}`, lateral padding `{grid_pad}`, modular 12-column CSS Grid with `gap: {grid_gap}`.
- **Mobile (`390×844`)**: Single-column fluid stack, `16px`–`20px` lateral padding, touch targets `>= 44×44px`, full-screen or slide-over nav drawer triggered from a compact fixed top bar.

### Structural Layout Schematic (Desktop `1440px` & Mobile `390px`)
```
{wireframe_block}
```

## 5. Top-to-Bottom Scroll Choreography & Motion Physics
- **Scroll Architecture**: Smooth vertical progression spanning `~{target_doc_h}px` across **5–7 distinct viewport chapters** using `{motion_libs_str}` (driver strategy: `{motion_ref['scroll_driver']}`).
- **Hero Stage (`0% → 18%`)**: {hero_directive}
- **Mid-Page Chapters (`18% → 80%`)**:
  - Staggered reveal of showcase items (`opacity: 0 -> 1`, `translateY(28px) -> 0`, stagger `0.08s`, curve `{reveal_bezier}`) triggered once at `20%` viewport intersection.
  - Sticky left-rail index / chapter counter (`01 / 04`) during the editorial/specs band, paired with hairline progress indicator (`1px`, `{accent_hex}`).
  - Subtle image parallax (`±6%` vertical travel inside `overflow: hidden` media containers) with zero scroll-jank (`transform: translate3d(...)` only).
- **Footer Arrival (`80% → 100%`)**: Clean deceleration into a high-contrast closing CTA band and architectural multi-column footer (`surface: {surface_hex}`, hairline top divider `{border_hex}`).
- **Primary Easing Curves**: `{reveal_bezier}` (hero & scroll reveals — ease-out deceleration), `{primary_bezier}` (interactive controls & state transitions).

## 6. Interactive Micro-Physics & Component States
- **Navigation Drawer / Menu**: Fixed top bar with desktop inline links + accessible mobile/full-screen menu toggle. Opening animates a crisp curtain/fade (`0.35s {reveal_bezier}`), traps focus, and closes reliably via `Escape`, close button, or backdrop click.
- **Measured Hover Physics**:
{chr(10).join(hover_specs)}
- **Interactive Controls**: Include tactile tab/filter switching with animated underline/pill indicator and keyboard arrow/Enter accessibility; zero jarring full-page reflows.

## 7. Multi-Page Route Architecture & Transitions
- **Navigation Transition Pattern**: `{nav_transition}` — preserve the global header/footer shell and design tokens across routes with smooth `250ms–400ms` exit/enter transitions.
- **Core Routes to Scaffold**:
{routes_md}

## 8. Technical Deliverables & Implementation Constraints
{stack_block}
- **Performance & Accessibility**: Lazy-load below-the-fold media with explicit aspect ratios (`aspect-[4/3]`, `aspect-[16/10]`) to prevent CLS, keep all interactive elements keyboard-focusable with visible `{accent_hex}` focus rings, and animate only compositor-friendly properties (`transform`, `opacity`, `clip-path`).
- **Verification Checklist**: Confirm `1440×900` desktop and `390×844` mobile layouts have zero horizontal overflow, clean scroll progression from Hero (`0%`) to Footer (`100%`), working nav drawer + Escape close, and exact adherence to the `:root` palette and typography contract above."""

    fenced_prompt = _sanitize_brand_leaks(fenced_prompt, refs)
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

    full_markdown = f"""# Composed UI Generation Prompt

> **User Brief**: {intent.raw_brief}  
> **Parsed Intent**: polarity=`{intent.polarity or 'auto'}`, motion=`{intent.motion_level}`, hero=`{intent.hero_style}`, verticals=`{', '.join(intent.verticals)}`, stack=`{intent.stack or 'stack-agnostic'}`  
> **Matched Playbooks**: {pb_links}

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
    Deterministic quality gate for synthesized UI prompts:
    - Verifies polarity match (bg_hex luma matches requested light/dark polarity)
    - Verifies zero leaked reference brand names/domains/slugs inside fenced prompt
    - Verifies zero generic AI-slop phrases
    - Verifies all 8 required sections, >= 100 lines, valid :root tokens, hexes, cubic-bezier
    - Verifies all cited reference desktop/mobile WebP filmstrips exist on disk
    """
    issues: List[str] = []
    fenced = result.get("fenced_prompt") or ""
    intent = result.get("intent") or {}
    refs = result.get("references") or []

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

    req_pol = intent.get("polarity")
    bg_m = re.search(r"--canvas-bg:\s*(#[0-9a-fA-F]{3,8})", fenced)
    if req_pol and bg_m:
        luma = hex_luma(bg_m.group(1))
        if req_pol == "light" and luma < 110.0:
            issues.append(f"Polarity violation: user requested light mode, got dark canvas {bg_m.group(1)} (luma={luma:.1f})")
        elif req_pol == "dark" and luma >= 110.0:
            issues.append(f"Polarity violation: user requested dark mode, got light canvas {bg_m.group(1)} (luma={luma:.1f})")

    low_fenced = fenced.lower()
    for phrase in BANNED_SLOP_PHRASES:
        if phrase in low_fenced:
            issues.append(f"Generic AI-slop phrase detected: '{phrase}'")

    for tok in _brand_leak_tokens(refs):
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
