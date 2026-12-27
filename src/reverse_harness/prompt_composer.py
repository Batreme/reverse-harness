"""
Grounded UI Prompt Composer (`ui-prompt-composer`) — Motion & Creative Remix Edition.

Indexes all verified live `behavioral_journey_v2` target blueprints, `behavior.json`
telemetry, and `computed_styles.json` tokens into a hybrid SQLite + `sqlite-vec`
profile store, filters/down-ranks low-signal or polluted captures, retrieves the
top-K matching real-world references for any natural-language user brief, and
synthesizes a coherent, original, zero-AI-slop Master Generation Prompt tailored
to the user's app — complete with:
  - Dynamic Hero Choreography (`0ms -> 1200ms` staged timeline, 6 hero archetypes,
    masked kinetic typography, interactive focal stage, scroll exit, mobile/reduced-motion)
  - Idiomatic Framer Motion (`motion/react`) & multi-stack motion physics (calibrated
    springs, typed `variants`, `useScroll`+`useTransform`+`useSpring`, `layoutId`,
    `<AnimatePresence mode="wait">`, `whileInView` `once: true, amount: 0.2`,
    `<MotionConfig reducedMotion="user">`, GPU compositor mandates)
  - 4-Slot Multi-Reference Creative Remix Engine (warm materiality substrates,
    error-free domain-coherent accents, 12-vertical typography pairings, 8 distinct
    spatial layout archetypes, real playbook recipe distillation, and a bespoke
    Signature Interactive Centerpiece — never cloning a single reference)
  - Strict WCAG 2.1 contrast verification, zero brand/domain leakage, and deterministic
    Part A quality validation.
"""

from __future__ import annotations

import contextlib
import hashlib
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

VALID_MOTION_ENGINES = (
    "framer-motion",
    "framer-lenis",
    "r3f-framer",
    "gsap-lenis",
    "css-scroll",
    "css-minimal",
)

HERO_ARCHETYPES = (
    "kinetic-editorial-stage",
    "dual-tone-split-hero",
    "webgl-spatial-cockpit",
    "atelier-product-spotlight",
    "full-bleed-optical-frame",
    "interactive-telemetry-stage",
)

LAYOUT_ARCHETYPES = (
    "asymmetric-kinetic-studio",
    "dual-tone-atelier-split",
    "spatial-webgl-cockpit",
    "floating-dock-gallery",
    "luxury-atelier-commerce",
    "tectonic-architectural-grid",
    "interactive-saas-workbench",
    "pinned-narrative-showcase",
)

# Vertical keyword taxonomy (domain-specific phrases; compiled with word-boundary regexes)
VERTICAL_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "design-studio": (
        "design studio", "creative studio", "brand studio", "branding studio", "digital studio",
        "design agency", "creative agency", "brand agency", "art direction", "branding",
        "graphic design", "motion design", "interaction design", "product design", "web design",
        "visual identity", "design practice", "brand identity", "typography studio", "type foundry",
    ),
    "agency": (
        "agency", "digital agency", "creative agency", "consultancy", "collective",
        "client work", "case study", "case studies", "selected work", "creative direction",
        "production studio", "advertising", "brand strategy", "communications",
    ),
    "photography": (
        "photography", "photographer", "film", "cinema", "cinematography", "director",
        "35mm", "editorial photo", "photo gallery", "lookbook", "video production",
        "filmmaker", "documentary", "still photography", "visual artist",
    ),
    "architecture": (
        "architecture", "architect", "architects", "architectural", "interior design",
        "interiors", "spatial design", "real estate", "residence", "residences", "urban",
        "furniture", "industrial design", "pavilion", "building design", "landscape design",
        "masterplan", "structural engineering",
    ),
    "ecommerce": (
        "ecommerce", "e-commerce", "online store", "storefront", "shop", "boutique",
        "product catalog", "merch", "cart", "apparel", "jewelry", "skincare", "beverage",
        "ceramics", "stoneware", "pottery", "handmade", "goods", "homeware", "fragrance",
        "watches", "eyewear", "cosmetics", "collection", "atelier",
    ),
    "saas": (
        "saas", "platform", "software", "dashboard", "workflow", "workspace", "analytics",
        "developer", "devtools", "api", "cloud", "enterprise", "fintech", "productivity",
        "infrastructure", "observability", "automation", "crm", "billing", "database",
    ),
    "ai-tech": (
        "ai", "artificial intelligence", "llm", "autonomous", "robotics", "defense",
        "aerospace", "hardware", "quantum", "machine learning", "neural", "web3", "crypto",
        "biotech", "semiconductor", "compute", "drone", "telemetry", "sensor",
    ),
    "portfolio": (
        "portfolio", "personal site", "freelance", "creative developer", "creative engineer",
        "selected projects", "resume", "cv", "independent designer", "solo designer",
    ),
    "editorial": (
        "magazine", "journal", "publication", "newspaper", "essay", "storytelling",
        "archive", "book", "press", "monograph", "publishing", "editorial platform",
    ),
    "fashion": (
        "fashion", "streetwear", "couture", "runway", "garment", "clothing", "eyewear",
        "knitwear", "tailoring", "menswear", "womenswear", "ready-to-wear", "luxury fashion",
    ),
    "food-hospitality": (
        "restaurant", "hotel", "hospitality", "cafe", "coffee", "wine", "winery", "bakery",
        "culinary", "travel", "resort", "wellness", "spa", "pilates", "barre", "yoga",
        "bistro", "dining", "roastery", "brewery", "spirits",
    ),
    "culture-art": (
        "museum", "exhibition", "artist", "sculpture", "music", "band", "festival",
        "theater", "theatre", "concert", "nonprofit", "foundation", "gallery", "cultural",
        "symphony", "opera", "biennale", "art space",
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
    "airy", "clean white", "light-substrate", "daylight", "alabaster", "linen", "washi",
    "sandstone", "warm paper",
)
DARK_KEYWORDS = (
    "dark", "dark mode", "obsidian", "noir", "black", "midnight", "pitch-black",
    "pitch black", "cyberpunk", "neon", "moody dark", "charcoal", "night", "carbon",
)
HIGH_MOTION_KEYWORDS = (
    "motion hero", "dynamic hero", "animated hero", "hero motion", "hero animation",
    "kinetic", "gsap", "lenis",
    "scroll-driven", "scroll choreography", "parallax", "interactive hero",
    "interactive showcase", "fluid motion", "choreographed", "magnetic",
    "spring physics", "micro-interactions", "3d", "webgl", "three.js", "shader",
)
MINIMAL_MOTION_PHRASES = (
    "zero motion", "no motion", "no animation", "subtle motion", "minimal motion",
    "minimalist", "minimal", "static", "calm", "austere", "quiet", "still",
)
EXPLICIT_ZERO_MOTION_RE = re.compile(
    r"\b(?:zero|no|without|disable|motionless)\s+(?:motion|animation|animations)\b"
    r"|\bstatic\s+(?:site|page|website|portfolio|storefront)\b"
    r"|\bcalm\s+static\b",
    re.I,
)
EXPLICIT_SUBTLE_MOTION_RE = re.compile(
    r"\b(?:subtle|minimal|calm|quiet|gentle|restrained)\s+motion\b",
    re.I,
)
WEBGL_KEYWORDS = (
    "webgl", "three.js", "threejs", "r3f", "react three fiber", "3d", "shader",
    "glsl", "canvas hero", "interactive 3d",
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
    "elevate your workflow",
    "seamless digital experience",
)

COMMON_SLUG_WORDS = {
    "studio", "design", "agency", "digital", "creative", "works", "house", "group",
    "media", "labs", "world", "space", "cloud", "global", "interactive", "online",
    "about", "index", "store", "brand", "collective", "gallery", "project", "projects",
    "luxury", "minimal", "editorial", "modern", "classic", "ceramics", "robotics",
    "hardware", "platform", "software", "motion", "portfolio", "archive", "craft",
    "architecture", "spatial", "stoneware", "atelier", "swiss", "practice", "commerce",
}

# Raw browser/error/Bootstrap/cookie/platform-default hexes that must NOT leak as brand accents unless requested
NOISY_RAW_ACCENTS = {
    "#ff0000", "#f00", "#0000ff", "#00f", "#0000ee", "#0d6efd",
    "#008300", "#00ff00", "#ff00ff", "#ff3535", "#dc3545", "#198754",
    "#0082f3", "#1990c6", "#0038ff", "#007bff", "#0091f2", "#0099ff",
}
NOISY_ACCENT_SOURCE_RE = re.compile(
    r"error|invalid|danger|alert|remove|delete|visited|warning|woocommerce|toastify|cookie|consent|bootstrap|\bbs\b",
    re.I,
)
PRELOADER_TEXT_RE = re.compile(
    r"click\s+anywhere\s+to\s+(?:enter|boot|start|continue)|enter\s+with\s+sound|"
    r"loading\s+experience|please\s+wait\s*\.\.\.|initializing\s+experience",
    re.I,
)

# Known open-source / Google Fonts / system stacks with safe CSS fallbacks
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
    "barlow": "'Barlow', system-ui, sans-serif",
    "newsreader": "'Newsreader', Georgia, 'Times New Roman', serif",
    "playfair display": "'Playfair Display', Georgia, serif",
    "cormorant garamond": "'Cormorant Garamond', Georgia, serif",
    "instrument serif": "'Instrument Serif', Georgia, serif",
    "fraunces": "'Fraunces', Georgia, serif",
    "libre baskerville": "'Libre Baskerville', Georgia, serif",
    "bodoni moda": "'Bodoni Moda', Georgia, serif",
    "jetbrains mono": "'JetBrains Mono', ui-monospace, SFMono-Regular, monospace",
    "ibm plex mono": "'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace",
    "space mono": "'Space Mono', ui-monospace, SFMono-Regular, monospace",
    "fira code": "'Fira Code', ui-monospace, SFMono-Regular, monospace",
    "martian mono": "'Martian Mono', ui-monospace, SFMono-Regular, monospace",
    "cutive mono": "'Cutive Mono', ui-monospace, SFMono-Regular, monospace",
    "sfmono-regular": "ui-monospace, SFMono-Regular, Menlo, monospace",
}

# Distinct, loadable Google Fonts pairings across all 12 verticals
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
        "body": "'Plus Jakarta Sans', system-ui, -apple-system, sans-serif",
        "mono": "'Space Mono', ui-monospace, SFMono-Regular, monospace",
    },
    "fashion": {
        "display": "'Cormorant Garamond', Georgia, serif",
        "body": "'DM Sans', system-ui, -apple-system, sans-serif",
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
    "portfolio": {
        "display": "'Space Grotesk', system-ui, -apple-system, sans-serif",
        "body": "'Figtree', system-ui, -apple-system, sans-serif",
        "mono": "'Martian Mono', ui-monospace, SFMono-Regular, monospace",
    },
    "editorial": {
        "display": "'Libre Baskerville', Georgia, serif",
        "body": "'Inter', system-ui, -apple-system, sans-serif",
        "mono": "'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace",
    },
    "food-hospitality": {
        "display": "'Playfair Display', Georgia, serif",
        "body": "'DM Sans', system-ui, -apple-system, sans-serif",
        "mono": "'Space Mono', ui-monospace, SFMono-Regular, monospace",
    },
    "culture-art": {
        "display": "'Syne', system-ui, sans-serif",
        "body": "'Instrument Sans', system-ui, -apple-system, sans-serif",
        "mono": "'Space Mono', ui-monospace, SFMono-Regular, monospace",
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
    "ivypresto-headline": "instrument serif",
    "neue-haas-unica": "instrument sans",
    "helveticanowdisplay": "archivo",
}

HOVER_ROLE_LABELS: Dict[str, str] = {
    "primary_cta": "Primary Button",
    "card": "Showcase Card",
    "first_card": "Showcase Card",
    "showcase_card": "Showcase Card",
    "nav_link": "Navigation Link",
    "cta": "Primary Action",
}

# Domain-coherent materiality accents used when scraped accents are noisy/error/clashing
DOMAIN_MATERIAL_ACCENTS: Dict[str, Dict[str, str]] = {
    "ecommerce": {"light": "#9e472d", "dark": "#e08b63"},       # Fired terracotta / warm copper
    "fashion": {"light": "#6b3e2e", "dark": "#d4a373"},         # Espresso saddle / raw brass
    "architecture": {"light": "#8b5e3c", "dark": "#c9a66b"},    # Burnt umber / anodized brass
    "design-studio": {"light": "#c93b20", "dark": "#ff6b4a"},   # Editorial vermilion
    "agency": {"light": "#1e40af", "dark": "#60a5fa"},          # Swiss studio cobalt
    "ai-tech": {"light": "#0f5132", "dark": "#ff5c00"},         # Precision emerald / phosphor orange
    "saas": {"light": "#1d4ed8", "dark": "#38bdf8"},            # Crisp product cobalt / telemetry cyan
    "photography": {"light": "#7c2d12", "dark": "#e5a93c"},     # Darkroom amber / warm ochre
    "editorial": {"light": "#881337", "dark": "#f472b6"},       # Oxblood print ink / editorial rose
    "food-hospitality": {"light": "#2f5a47", "dark": "#86efac"}, # Botanical olive / sage
    "culture-art": {"light": "#9a3412", "dark": "#fb923c"},     # Gallery rust / exhibition amber
    "portfolio": {"light": "#1f5c4a", "dark": "#34d399"},       # Deep forest / phosphor mint
}

# Structured high-craft playbook recipes distilled from Fleet wiki/playbooks/*.md (zero brand names!)
PLAYBOOK_PATTERN_RECIPES: Dict[str, Dict[str, List[str]]] = {
    "agency-and-ecommerce-patterns.md": {
        "design-studio": [
            "Enforce asymmetric multi-column framing with strict aspect-ratio-locked case-study frames (`2 / 1` widescreen reel or `4 / 3` plates) and tactile surface warmth instead of flat pure white `#ffffff`.",
            "Support deep project inspection via a `55vw` slide-over detail drawer or clean dedicated route so visitors inspect outcomes without losing index context.",
            "Prevent repeat-visit intro fatigue by recording a `sessionStorage` flag so intro choreography plays once per session.",
        ],
        "agency": [
            "Pair fluid viewport-clamped gutters (`clamp(16px, 3vw, 44px)`) with a floating pill dock or hairline fixed header respecting mobile `env(safe-area-inset-*)` offsets.",
            "Balance kinetic showcase pacing with crisp capability tables, 1px hairline dividers, and instant low-friction inquiry triggers.",
        ],
        "ecommerce": [
            "Enforce strict portrait product framing (`aspect-ratio: 3 / 4` with `object-fit: cover`) across every catalog card so grid rhythm never shifts regardless of imagery.",
            "Use a tactile warm paper/bone substrate instead of sterile `#ffffff`, paired with synchronized filter chips, variant selectors, and a native `<dialog>` or animated slide-over bag drawer with body scroll locking.",
        ],
        "fashion": [
            "Lock all lookbook & garment frames to strict `3 / 4` vertical ratios with hover secondary-angle crossfades and zero layout shift.",
            "Implement safe-area-aware slide-over size/bag drawers with cross-tab cart persistence (`localStorage` sync).",
        ],
        "portfolio": [
            "Use either a floating bottom pill navigation dock or hairline top bar paired with an asymmetric selected-work index and interactive hover preview frame.",
        ],
    },
    "architectural-and-spatial-patterns.md": {
        "architecture": [
            "Treat the viewport as a tectonic drawing board: strict `0px` orthogonal corners, fractional-opacity `1px` hairlines, modular 12-column grid math (`--grid-col-width`), and generous vertical section pauses.",
            "Provide a Dual-Mode Project Archive switcher (`[Elevation Grid]` ↔ `[Tabular Spec Index]`) with strict lifecycle status taxonomy (`Delivered`, `In Construction`, `Competition`, `R&D`) and monospace coordinates/area (`m²`).",
            "Use a transparent fixed optical header (`mix-blend-mode: difference`) over full-bleed elevation imagery so navigation inverts cleanly across light/dark plates.",
        ],
        "photography": [
            "Prioritize edge-to-edge optical plates under a transparent `mix-blend-mode: difference` floating header with minimal monospace plate counters (`01 / 08`), medium tags, and zero heavy UI chrome.",
            "Combine asymmetric contact-sheet grids with a chronological tabular archive featuring instant hover frame previews.",
        ],
        "editorial": [
            "Use stepped container widths (narrow `62ch` reading column inside a wide editorial grid) with hairline register dividers and subtle horizontal scroll-progress rules.",
        ],
        "food-hospitality": [
            "Anchor the page in warm physical materiality (linen/plaster substrates, tactile serif headers, generous negative space) with frictionless booking/reservation drawers.",
        ],
        "culture-art": [
            "Combine full-bleed exhibition posters with structured chronological schedules, sharp typographic hierarchy, and clean dual-view archive filtering.",
        ],
    },
    "tech-and-experimental-patterns.md": {
        "ai-tech": [
            "Enforce multi-plane spatial cockpit layering: `z-0` interactive WebGL/Canvas stage, `z-10 pointer-events-none` dense monospace telemetry HUD with corner registration reticles, and `z-20 pointer-events-auto` tactile control nodes so DOM wrappers never block canvas interaction.",
            "Use deep carbon/obsidian substrates punctuated by restrained high-voltage phosphor accents (`< 5%` surface area) and tight hardware radii (`2px–4px`, rejecting bubbly `16px` SaaS cards).",
            "Decouple 3D/shader assets behind progressive lazy loading with a crisp deterministic 2D/SVG fallback when WebGL or reduced motion is active.",
        ],
        "saas": [
            "Replace generic feature-card grids with a hairline-bordered system architecture workbench, live stateful interactive tabs, and `font-variant-numeric: tabular-nums` latency/metric readouts.",
            "Keep interactive controls razor-crisp with keyboard-accessible tab/filter indicators and zero unmotivated glassmorphism blobs.",
        ],
    },
    "motion-and-hero-choreography.md": {
        "default": [
            "Choreograph the Hero entrance across a disciplined `0ms → 1200ms` timeline (substrate/hairlines → header/eyebrow → masked line-stagger `H1` → focal media/stage → CTA/telemetry → ambient-to-scroll handoff) with zero LCP-blocking preloaders.",
            "Calibrate spring physics to aesthetic tone (`stiffness`/`damping`/`mass` without cartoon bounce), animate strictly compositor-only properties (`transform`, `opacity`, `clip-path`), gate magnetic/pointer physics on `(hover: hover) and (pointer: fine)`, and wrap the application in `<MotionConfig reducedMotion=\"user\">`.",
        ],
        "non_framer": [
            "Choreograph the Hero entrance across a disciplined `0ms → 1200ms` timeline (substrate/hairlines → header/eyebrow → masked line-stagger `H1` → focal media/stage → CTA/telemetry → ambient-to-scroll handoff) with zero LCP-blocking preloaders.",
            "Calibrate easing curves to aesthetic tone (without cartoon overshoot), animate strictly compositor-only properties (`transform`, `opacity`, `clip-path`), gate magnetic/pointer physics on `(hover: hover) and (pointer: fine)`, and honor `@media (prefers-reduced-motion: reduce)` globally.",
        ],
    },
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
    motion_level: str = "medium"            # Backward-compat: "high" | "medium" | "minimal"
    motion_tier: str = "expressive"         # "none" | "refined" | "expressive" | "cinematic"
    motion_engine: str = "framer-motion"    # "framer-motion" | "framer-lenis" | "r3f-framer" | "gsap-lenis" | "css-scroll" | "css-minimal"
    wants_webgl: bool = False
    verticals: List[str] = field(default_factory=list)
    hero_style: str = "editorial-architectural-hero"
    hero_archetype: str = "kinetic-editorial-stage"
    layout_archetype: str = "asymmetric-kinetic-studio"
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
    is_purple = (b >= 140 and r >= 100 and g <= 100)
    is_yellow = (r >= 210 and g >= 180 and b <= 80)
    return is_purple or is_yellow


def _is_electric_blue(hex_color: str) -> bool:
    r, g, b = _hex_to_rgb(hex_color)
    return b >= 150 and (b - r) >= 75


def _is_neon_pink_or_candy_red(hex_color: str) -> bool:
    r, g, b = _hex_to_rgb(hex_color)
    return r >= 220 and g <= 65 and (b <= 95 or b >= 120)


def _is_noisy_raw_accent(hex_color: str, accent_source: str = "") -> bool:
    hx = (hex_color or "").strip().lower()
    if hx in NOISY_RAW_ACCENTS:
        return True
    if accent_source and NOISY_ACCENT_SOURCE_RE.search(accent_source):
        return True
    return False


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
    """Mix fg_hex toward target_ink until it meets min_ratio against all backgrounds."""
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
    Harmonize palette tokens with strict WCAG 2.1 contrast guarantees:
    - ink_hex >= 4.5:1 against bg & surface (targeting >= 7.0:1)
    - muted_hex >= 4.5:1 against bg & surface (low-chroma neutral)
    - accent_hex >= 3.0:1 against bg & surface (filtering neon-purple/garish-yellow when requested)
    - focus_ring >= 3.0:1 against bg & surface
    - surface_hex & border_hex are low-chroma neutrals coherent with bg_hex with visible separation
    """
    bg = bg_hex.lower()
    bg_luma = hex_luma(bg)
    is_light = bg_luma >= 110.0

    # Choose fallback_ink by highest WCAG contrast so mid-luma chromatic backgrounds
    # (e.g. #ff2f11, #707070) always achieve >= 4.5:1 AA contrast.
    dark_cand = "#111111" if wcag_contrast("#111111", bg) >= 4.5 else "#000000"
    light_cand = "#f5f5f7" if wcag_contrast("#f5f5f7", bg) >= 4.5 else "#ffffff"
    dark_c = wcag_contrast(dark_cand, bg)
    light_c = wcag_contrast(light_cand, bg)
    if dark_c >= light_c:
        fallback_ink = dark_cand
        extreme_ink = "#000000"
        away_hex = "#ffffff"
    else:
        fallback_ink = light_cand
        extreme_ink = "#ffffff"
        away_hex = "#000000"

    ink = _ensure_min_contrast(ink_hex, [bg], fallback_ink, 7.0)
    if wcag_contrast(ink, bg) < 4.5:
        ink = _ensure_min_contrast(fallback_ink, [bg], extreme_ink, 4.5)

    surf = surface_hex.lower()
    if (
        _hex_chroma(surf) > 32
        or abs(hex_luma(surf) - bg_luma) > 48
        or abs(hex_luma(surf) - bg_luma) < 10
        or wcag_contrast(ink, surf) < 4.5
        or surf == accent_hex.lower()
        or surf == ink
    ):
        # Prefer subtle lift toward ink when contrast holds; otherwise step away from ink
        # (preserving >= 10 luma separation while maintaining >= 4.5:1 WCAG AA ink contrast).
        surf_picked = None
        for target_dir in (ink, away_hex):
            for t in (0.05 if is_light else 0.08, 0.08, 0.11, 0.15, 0.20, 0.26):
                cand = _mix_hex(bg, target_dir, t)
                if (
                    cand != bg
                    and cand != ink
                    and abs(hex_luma(cand) - bg_luma) >= 10
                    and wcag_contrast(extreme_ink, cand) >= 4.5
                ):
                    if wcag_contrast(ink, cand) >= 4.5 or target_dir == away_hex:
                        surf_picked = cand
                        break
            if surf_picked:
                break
        surf = surf_picked or _mix_hex(bg, away_hex, 0.14)

    ink = _ensure_min_contrast(ink, [bg, surf], fallback_ink, 4.5)
    if not all(wcag_contrast(ink, b) >= 4.5 for b in (bg, surf)):
        ink = _ensure_min_contrast(ink, [bg, surf], extreme_ink, 4.5)

    bord = border_hex.lower()
    if (
        _hex_chroma(bord) > 28
        or abs(hex_luma(bord) - bg_luma) > 85
        or abs(hex_luma(bord) - bg_luma) < 22
        or wcag_contrast(bord, bg) < 1.28
        or bord == accent_hex.lower()
        or bord == bg
    ):
        bord_picked = None
        steps = (0.16, 0.20, 0.24, 0.28, 0.34, 0.42, 0.50) if is_light else (0.22, 0.26, 0.30, 0.36, 0.44, 0.52)
        for target_dir in (ink, extreme_ink, away_hex):
            for t in steps:
                cand = _mix_hex(bg, target_dir, t)
                if cand != bg and abs(hex_luma(cand) - bg_luma) >= 22.0 and wcag_contrast(cand, bg) >= 1.28:
                    bord_picked = cand
                    break
            if bord_picked:
                break
        bord = bord_picked or _mix_hex(bg, extreme_ink, 0.35)

    muted = muted_hex.lower()
    if (
        _hex_chroma(muted) > 40
        or abs(hex_luma(muted) - hex_luma(ink)) < 32
        or not all(wcag_contrast(muted, b) >= 4.5 for b in (bg, surf))
    ):
        base_muted = _mix_hex(bg, ink, 0.58)
        muted = _ensure_min_contrast(base_muted, [bg, surf], ink, 4.5)
        if not all(wcag_contrast(muted, b) >= 4.5 for b in (bg, surf)):
            muted = _ensure_min_contrast(muted, [bg, surf], extreme_ink, 4.5)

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


def _select_creative_palette(
    refs: List[Dict[str, Any]],
    intent: BriefIntent,
) -> Tuple[Dict[str, str], str]:
    """
    4-Slot Creative Palette Synthesizer:
    - Anchors polarity in primary ref, enriches sterile pure-white/pitch-black substrates
      with physical materiality when aligned with brief & playbooks
    - Scans refs[0..3] for a non-error, domain-coherent accent (rejecting #ff0000/#0000ee/
      #0d6efd/#008300/error-selector leaks and electric blue on organic craft domains)
    - Falls back to curated domain-materiality accent when all scraped accents are noisy
    - Enforces strict WCAG 2.1 contrast invariants across all tokens
    Returns (harmonized_palette_dict, palette_provenance_note).
    """
    primary = refs[0]
    low_brief = intent.raw_brief.lower()
    primary_v = intent.verticals[0] if intent.verticals else "design-studio"
    is_light = primary["polarity"] == "light"
    avoid_garish = not any(k in low_brief for k in ("purple", "cyberpunk", "neon", "yellow"))
    user_wants_raw_primary = bool(re.search(r"\b(?:pure\s+red|primary\s+red|bright\s+red|electric\s+blue|cobalt\s+blue)\b", low_brief))
    user_wants_pure_white = bool(re.search(r"\b(?:pure\s+white|stark\s+white|#ffffff)\b", low_brief))
    user_wants_pitch_black = bool(re.search(r"\b(?:pitch[\s-]?black|#000000)\b", low_brief))

    bg_hex = (primary.get("bg_hex") or ("#f6f4f0" if is_light else "#08090d")).lower()
    surface_hex = (primary.get("surface_hex") or ("#ffffff" if is_light else "#14161d")).lower()
    ink_hex = (primary.get("ink_hex") or ("#141413" if is_light else "#f4f4f6")).lower()
    muted_hex = (primary.get("muted_hex") or ("#5c5b58" if is_light else "#9a9da8")).lower()
    border_hex = (primary.get("border_hex") or ("#d6d2c9" if is_light else "#2d303a")).lower()

    # Warm materiality lift for sterile #ffffff on editorial/craft/architectural/studio briefs
    warm_craft_cue = bool(
        re.search(r"\b(?:ceramics|stoneware|pottery|handmade|linen|atelier|craft|luxury|editorial|washi|sandstone|architect|architecture|hospitality|wine|coffee|furniture)\b", low_brief)
        or primary_v in ("ecommerce", "fashion", "architecture", "editorial", "food-hospitality", "photography")
    )
    if is_light and bg_hex in ("#ffffff", "#fff") and not user_wants_pure_white:
        if re.search(r"\b(?:ceramics|stoneware|pottery|linen|handmade|atelier|luxury)\b", low_brief) or primary_v in ("ecommerce", "fashion", "food-hospitality"):
            bg_hex = "#f6f3ee"     # Warm bone linen paper
            surface_hex = "#ffffff"
            ink_hex = "#171614"    # Sumi drafting ink
            border_hex = "#d6cfc4"
        elif primary_v == "architecture" or "swiss" in low_brief or "austere" in low_brief:
            bg_hex = "#f7f6f2"     # Warm washi plaster
            surface_hex = "#edeae2"
            ink_hex = "#171814"
            border_hex = "#cac6bc"
        elif warm_craft_cue or primary_v in ("design-studio", "agency", "portfolio"):
            bg_hex = "#f5f4f0"     # Gallery off-white
            surface_hex = "#ffffff"
            ink_hex = "#161615"
            border_hex = "#d5d3cc"

    # Obsidian atmospheric lift for flat #000000 on dark tech/studio unless pitch-black requested
    if not is_light and bg_hex in ("#000000", "#000") and not user_wants_pitch_black:
        if primary_v in ("ai-tech", "saas") or "obsidian" in low_brief:
            bg_hex = "#06080d"     # Deep obsidian carbon
            surface_hex = "#12151f"
            border_hex = "#2d3343"
        else:
            bg_hex = "#0b0b0e"
            surface_hex = "#16171d"
            border_hex = "#32343e"

    # Organic/warm-craft briefs should not inherit jarring electric SaaS blue
    organic_craft_brief = bool(
        re.search(r"\b(?:ceramics|stoneware|pottery|handmade|clay|linen|wood|organic|botanical|craft|bakery|coffee|wine|architect|architecture|luxury)\b", low_brief)
        or primary_v in ("ecommerce", "fashion", "food-hospitality", "architecture")
    )

    chosen_accent: Optional[str] = None
    accent_note = "harmonized from retrieved catalog references"
    for idx, ref in enumerate(refs):
        cand = (ref.get("accent_hex") or "").strip().lower()
        cand_src = ref.get("accent_source") or ""
        if not cand or not re.fullmatch(r"#[0-9a-f]{6}", cand):
            continue
        if not user_wants_raw_primary and _is_noisy_raw_accent(cand, cand_src):
            continue
        if avoid_garish and _is_neon_purple_or_garish_yellow(cand):
            continue
        if organic_craft_brief and (_is_electric_blue(cand) or _is_neon_pink_or_candy_red(cand)):
            continue
        if _hex_chroma(cand) < 28:
            continue
        chosen_accent = cand
        accent_note = f"synthesized from reference slot #{idx + 1} (WCAG-verified)"
        break

    if not chosen_accent:
        dom_map = DOMAIN_MATERIAL_ACCENTS.get(primary_v, DOMAIN_MATERIAL_ACCENTS["design-studio"])
        chosen_accent = dom_map["light" if is_light else "dark"]
        # Sub-domain materiality refinement
        if is_light and re.search(r"\b(?:ceramics|stoneware|pottery|clay|terracotta)\b", low_brief):
            chosen_accent = "#9e472d"  # Kiln terracotta
        elif is_light and re.search(r"\b(?:botanical|tea|matcha|wellness|organic|forest)\b", low_brief):
            chosen_accent = "#2f5a47"  # Moss green
        elif not is_light and re.search(r"\b(?:robotics|aerospace|defense|hardware|autonomous)\b", low_brief):
            chosen_accent = "#ff5c00"  # Safety phosphor orange
        elif not is_light and re.search(r"\b(?:quantum|neural|cloud|developer|fintech|analytics)\b", low_brief):
            chosen_accent = "#38bdf8"  # Telemetry cyan
        accent_note = "domain-materiality synthesized (replacing scraped error/default hex)"

    pal = _harmonize_palette(
        bg_hex=bg_hex,
        ink_hex=ink_hex,
        surface_hex=surface_hex,
        muted_hex=muted_hex,
        border_hex=border_hex,
        accent_hex=chosen_accent,
        avoid_garish_accent=avoid_garish,
    )
    return pal, accent_note


def _sanitize_css_length(val: str, min_px: float = 16.0, max_px: float = 128.0, fallback: str = "24px") -> str:
    """Normalize all length tokens consistently to px (zero mixed rem/px)."""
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
    """Clamp container_max strictly to [960px..1440px] so it never exceeds 1440px desktop."""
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
    Parse numeric px/rem radii, exclude pill (>=999px) from sm/md,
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
    Strict allowlist font stack sanitizer with vertical/mood-aware pairing:
    - Rejects emoji, symbol, dingbat, icon, and scraped junk fonts
    - Never quotes CSS generic keywords (ui-monospace, system-ui, serif, sans-serif, monospace)
    - Maps proprietary/unknown @font-face names to vertical-appropriate Google Fonts equivalents
    """
    v_defaults = dict(
        VERTICAL_DEFAULT_FONTS.get(vertical)
        or {
            "display": "'Bricolage Grotesque', system-ui, sans-serif",
            "body": "'Instrument Sans', system-ui, -apple-system, sans-serif",
            "mono": "'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace",
        }
    )
    moods = set(mood_keywords or [])
    if role == "display":
        if (moods & {"luxury", "editorial"}) and vertical in ("ecommerce", "fashion", "editorial", "architecture", "photography"):
            v_defaults["display"] = KNOWN_FONT_FALLBACKS["instrument serif"]
        elif "brutalist" in moods:
            v_defaults["display"] = KNOWN_FONT_FALLBACKS["syne"]
        elif "swiss" in moods or ("austere" in moods and vertical == "architecture"):
            v_defaults["display"] = KNOWN_FONT_FALLBACKS["newsreader"]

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
            cand_stack = KNOWN_FONT_FALLBACKS[low]
            cand_is_serif = _is_serif_stack(cand_stack)
            default_is_serif = _is_serif_stack(v_defaults["display"])
            if role == "display":
                if (moods & {"luxury", "editorial"}) and vertical in ("ecommerce", "fashion") and not cand_is_serif:
                    return v_defaults["display"]
                # Keep kinetic grotesk display for modern/motion design-studio & agency unless editorial/luxury requested
                if vertical in ("design-studio", "agency", "ai-tech", "saas") and cand_is_serif and not (moods & {"luxury", "editorial", "classic"}):
                    return v_defaults["display"]
                # Preserve distinctive vertical serif voices (Fraunces for photography, Libre Baskerville for editorial, Newsreader for architecture)
                if vertical in ("photography", "editorial", "architecture") and default_is_serif and low == "instrument serif" and "instrument serif" not in raw.lower():
                    return v_defaults["display"]
                # Prefer technical display stack (Archivo / Space Grotesk) over plain body sans for ai-tech hardware/robotics
                if vertical == "ai-tech" and low in ("dm sans", "inter", "open sans", "work sans", "plus jakarta sans"):
                    return v_defaults["display"]
            if role == "mono" and low == "sfmono-regular":
                return v_defaults["mono"]
            return cand_stack
        if role == "mono" or "mono" in low or "code" in low:
            return v_defaults["mono"]
        if any(k in low for k in ("serif", "garamond", "baskerville", "georgia", "playfair", "caslon", "bodoni", "fraunces")):
            return v_defaults["display"] if (role == "display" and _is_serif_stack(v_defaults["display"])) else KNOWN_FONT_FALLBACKS["newsreader"]

    return v_defaults.get(role, v_defaults["body"])


def _classify_beziers(raw_beziers: List[str], allow_overshoot: bool = False) -> Tuple[str, str]:
    """Classify cubic-bezier curves; reject ease-in for reveals, deprioritize generic (0,0,.2,1), and reject negative-y overshoot unless requested."""
    expressive_ease_out: List[str] = []
    generic_ease_out: List[str] = []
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
            is_generic_default = (
                (x1 == 0.0 and y1 == 0.0 and abs(x2 - 0.2) < 0.02)
                or (abs(x1 - 0.25) < 0.01 and abs(y1 - 0.1) < 0.01 and abs(x2 - 0.25) < 0.01 and abs(y2 - 1.0) < 0.01)
            )
            if is_generic_default:
                generic_ease_out.append(b.strip())
            else:
                expressive_ease_out.append(b.strip())
        elif x1 >= 0.35 and x2 <= 0.75 and y2 >= 0.75:
            ease_in_out.append(b.strip())
    ease_out = expressive_ease_out or generic_ease_out
    reveal_b = expressive_ease_out[0] if expressive_ease_out else "cubic-bezier(0.22, 1, 0.36, 1)"
    primary_b = ease_in_out[0] if ease_in_out else (ease_out[1] if len(ease_out) > 1 else "cubic-bezier(0.16, 1, 0.3, 1)")
    return primary_b, reveal_b


def _parse_bezier_tuple(bezier_str: str) -> str:
    """Convert `cubic-bezier(0.22, 1, 0.36, 1)` to Framer Motion tuple `[0.22, 1, 0.36, 1]`."""
    m = re.match(
        r"cubic-bezier\(\s*([0-9.-]+)\s*,\s*([0-9.-]+)\s*,\s*([0-9.-]+)\s*,\s*([0-9.-]+)\s*\)",
        (bezier_str or "").strip(),
    )
    if not m:
        return "[0.22, 1, 0.36, 1]"
    nums = []
    for i in range(1, 5):
        v = float(m.group(i))
        nums.append(str(int(v)) if v.is_integer() else f"{v:g}")
    return f"[{', '.join(nums)}]"


def _camel_to_kebab(prop: str) -> str:
    return re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", prop).lower()


def _parse_px_size(spec_str: str) -> Optional[float]:
    m = re.search(r"font-size:\s*([0-9]*\.?[0-9]+)(px|rem)", spec_str or "", re.I)
    if not m:
        return None
    v = float(m.group(1))
    return v * 16.0 if m.group(2).lower() == "rem" else v


def _is_serif_stack(font_stack: str) -> bool:
    return "serif" in (font_stack or "").lower().replace("sans-serif", "")


def _normalize_type_scales(
    h1_raw: str,
    h2_raw: str,
    body_raw: str,
    display_font: str = "",
) -> Tuple[str, str, str]:
    """Normalize measured H1/H2/Body with editorial display floors and font-appropriate weights."""
    raw_h1 = _parse_px_size(h1_raw) or 64.0
    raw_h2 = _parse_px_size(h2_raw) or 36.0
    body_px = _parse_px_size(body_raw) or 16.0

    # Normalize body font-size floor to >=16px when scraped body is tiny (<15px) and lock body weight to 400
    body_px = 16.0 if body_px < 15.0 else max(15.0, min(19.0, body_px))
    h2_px = max(36.0, min(56.0, raw_h2 if raw_h2 >= 28.0 else 36.0))
    h1_px = max(56.0, h2_px + 18.0, min(112.0, raw_h1 if raw_h1 >= 36.0 else 68.0))

    def _extract_weight(raw: str, default: int) -> int:
        mw = re.search(r"font-weight:\s*(\d{3})", raw or "")
        return int(mw.group(1)) if mw else default

    h1_w = _extract_weight(h1_raw, 500)
    if display_font:
        if _is_serif_stack(display_font):
            h1_w = 400
        elif h1_w < 400:
            h1_w = 500
        elif h1_w > 700:
            h1_w = 700
    h2_w = min(h1_w, _extract_weight(h2_raw, 500))
    if display_font and _is_serif_stack(display_font):
        h2_w = 400
    elif h2_w < 400:
        h2_w = 500
    body_w = 400

    h1_min = max(32, int(round(h1_px * 0.55)))
    h2_min = max(28, int(round(h2_px * 0.65)))
    h1_out = f"`clamp({h1_min}px, 5.2vw, {int(round(h1_px))}px)`, `line-height: 1.04`, `font-weight: {h1_w}`, `letter-spacing: -0.03em`"
    h2_out = f"`clamp({h2_min}px, 3vw, {int(round(h2_px))}px)`, `line-height: 1.15`, `font-weight: {h2_w}`, `letter-spacing: -0.015em`"
    body_out = f"`{int(round(body_px))}px`, `line-height: 1.55`, `font-weight: {body_w}`, measure `56ch`–`68ch`"
    return h1_out, h2_out, body_out


def _build_h3_scale(h2_raw: str, body_raw: str, display_font: str = "") -> str:
    raw_h2 = _parse_px_size(h2_raw) or 36.0
    body_px = _parse_px_size(body_raw) or 16.0
    h3_max = max(22, min(30, int(round(max(raw_h2 * 0.62, body_px * 1.45)))))
    h3_min = max(19, int(round(h3_max * 0.82)))
    h3_w = 400 if _is_serif_stack(display_font) else 500
    return f"`clamp({h3_min}px, 1.8vw, {h3_max}px)`, `line-height: 1.25`, `font-weight: {h3_w}`, `letter-spacing: -0.01em`"


def _split_frontmatter(text: str) -> Tuple[str, str]:
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not m:
        return "", text
    return m.group(1), m.group(2)


def _infer_verticals(text: str) -> List[str]:
    """Word-boundary regex matching on domain-specific vertical keywords."""
    cleaned = _NEGATION_RE.sub(" ", text or "")
    matched: List[Tuple[int, str]] = []
    for vert, pats in _VERTICAL_PATTERNS.items():
        hits = sum(1 for p in pats if p.search(cleaned))
        if hits > 0:
            matched.append((hits, vert))
    matched.sort(key=lambda x: (-x[0], x[1]))
    return [v for _, v in matched[:4]]


def _extract_palette_role(bp_text: str, role_label: str, default_hex: str) -> Tuple[str, str]:
    m = re.search(
        rf"\|\s*\*\*{re.escape(role_label)}\*\*\s*\|\s*`(#[0-9a-fA-F]{{3,8}})`\s*\|\s*([^|\n]+)\|",
        bp_text,
    )
    if m:
        return m.group(1).lower(), m.group(2).strip()
    m2 = re.search(
        rf"\|\s*\*\*{re.escape(role_label)}\*\*\s*\|\s*`(#[0-9a-fA-F]{{3,8}})`",
        bp_text,
    )
    return (m2.group(1).lower(), "") if m2 else (default_hex, "")


def extract_target_profile(
    slug: str,
    wiki_targets_dir: Path = DEFAULT_FLEET_WIKI_DIR,
    raw_dir: Path = DEFAULT_RAW_DIR,
) -> Optional[Dict[str, Any]]:
    """
    Extract a structured design, behavioral & quality profile from a single live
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

    comp_path = raw_dir / slug / "computed_styles.json"
    computed: Dict[str, Any] = {}
    if comp_path.exists():
        try:
            computed = json.loads(comp_path.read_text(encoding="utf-8", errors="ignore"))
        except (OSError, ValueError):
            computed = {}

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

    bg_hex, _ = _extract_palette_role(bp_txt, "Primary Canvas Substrate", "#ffffff")
    ink_hex, _ = _extract_palette_role(bp_txt, "Primary Typography Ink", "#111111")
    surface_hex, _ = _extract_palette_role(bp_txt, "Elevated Surface / Card Substrate", "#f5f5f5")
    accent_hex, accent_source = _extract_palette_role(bp_txt, "Interactive Accent / Highlight", "#111111")
    muted_hex, _ = _extract_palette_role(bp_txt, "Secondary / Muted Copy", "#666666")
    border_hex, _ = _extract_palette_role(bp_txt, "Structural Hairline Border", "#d4d4d8")
    polarity = "dark" if hex_luma(bg_hex) < 110.0 else "light"

    disp_m = re.search(r"-\s*\*\*Display Typography\*\*:\s*`([^`]+)`", bp_txt)
    body_m = re.search(r"-\s*\*\*Primary Body Stack\*\*:\s*`([^`]+)`", bp_txt)
    mono_m = re.search(r"-\s*\*\*Technical / Metadata Stack\*\*:\s*`([^`]+)`", bp_txt)
    # Keep raw scraped font names so compose_master_prompt() applies vertical/mood-aware sanitization dynamically (R4-1)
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

    # Derive WebGL strictly from runtime behavior.json + capture_tier (never false-positive "three" prose!)
    # Fuse verified Framer Motion signals from Section 5 / computed_styles rootVars
    scroll_driver = behavior.get("scroll_driver") or "native"
    scroll_libs = list(dict.fromkeys(behavior.get("scroll_libs") or []))
    has_webgl = capture_tier == "tier2_webgl" or any(
        "webgl" in l.lower() or "three" in l.lower() for l in scroll_libs
    )
    has_framer_signal = (
        any("framer" in l.lower() for l in scroll_libs)
        or "Framer Motion Layout Physics" in bp_txt
        or bool(re.search(r"--framer-|data-framer-", bp_txt))
        or any("framer" in k.lower() for k in (computed.get("rootVars") or {}).keys())
    )
    if has_framer_signal and not any("framer" in l.lower() for l in scroll_libs):
        scroll_libs.append("Framer Motion")

    desk_kfs = behavior.get("desktop_keyframes") or []
    mob_kfs = behavior.get("mobile_keyframes") or []
    max_h = int(behavior.get("max_scroll_height") or 900)
    max_y = int(behavior.get("max_scroll_y_reached") or 0)
    eff_max_h = min(max_h, 14400 + 900)
    scroll_coverage = round(min(1.0, (max_y + 900) / max(1, eff_max_h)), 3) if max_h > 0 else 1.0
    is_shallow = bool(max_h > 2500 and scroll_coverage < 0.60 and len(desk_kfs) < 3)
    scroll_stuck_y0 = bool(max_h > 2200 and max_y == 0)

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

    # Quality & pollution audit signals (incorporating #39/#41/#43/#44 findings)
    vis_sample = str(computed.get("visibleTextSample") or "")
    dm = computed.get("domMetrics") or {}
    vis_text_len = int(dm.get("visibleTextLen") if isinstance(dm.get("visibleTextLen"), int) else (len(vis_sample) if vis_sample else 300))
    has_fallback_nav = "Overview · Index · Archive" in bp_txt
    has_fallback_heading = "Featured Work & Interactive Showcase" in bp_txt
    has_preloader_text = bool(PRELOADER_TEXT_RE.search(f"{title} {summary} {vis_sample[:400]}"))
    root_vars_keys = list((computed.get("rootVars") or {}).keys())
    bs_or_cookie_vars = sum(
        1 for k in root_vars_keys
        if k.startswith(("--bs-", "--wp--", "--tac-", "--toastify-", "--ot-"))
    )
    cookie_polluted = bool(
        (len(root_vars_keys) >= 6 and bs_or_cookie_vars / max(1, len(root_vars_keys)) >= 0.5)
        or "CybotCookiebotDialog" in bp_txt
        or "ot-sdk" in bp_txt
    )
    has_capture_quality_note = bool(re.search(r"^capture_quality_note:\s*\S+", fm, re.M))
    is_low_signal = bool(
        has_capture_quality_note
        or (has_preloader_text and len(desk_kfs) <= 1)
        or (vis_text_len < 60 and not has_webgl and len(desk_kfs) <= 1)
    )
    quality_penalty = 0.0
    if is_low_signal:
        quality_penalty += 0.50
    elif len(desk_kfs) <= 1:
        quality_penalty += 0.16
    if scroll_stuck_y0:
        quality_penalty += 0.18
    if cookie_polluted:
        quality_penalty += 0.18
    if has_fallback_nav and has_fallback_heading:
        quality_penalty += 0.14
    elif has_fallback_nav:
        quality_penalty += 0.06
    if _is_noisy_raw_accent(accent_hex, accent_source):
        quality_penalty += 0.05

    # Richer vertical classification: inspect slug + title + summary + DOM/keyframe headings + subpages
    kf_landmarks = " ".join(str(kf.get("activeLandmark") or "") for kf in desk_kfs[:6])
    sp_paths_txt = " ".join(sp.get("path", "") for sp in subpage_paths[:4]).replace("/", " ").replace("-", " ")
    h1_text_m = re.search(r"H1:\s*([^\n|]+)", bp_txt)
    h1_text = h1_text_m.group(1).strip() if h1_text_m else ""
    vertical_corpus = f"{slug.replace('-', ' ')} {title} {summary} {h1_text} {kf_landmarks} {sp_paths_txt}"
    vertical_tags = _infer_verticals(vertical_corpus)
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
        "accent_source": accent_source,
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
        "is_low_signal": is_low_signal,
        "quality_penalty": round(quality_penalty, 3),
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
    low_sig_cnt = sum(1 for p in profiles if p.get("is_low_signal"))
    general_cnt = sum(1 for p in profiles if p.get("vertical_tags") == ["general"])
    return {
        "indexed": len(profiles),
        "skipped_blocked": skipped,
        "light": light_cnt,
        "dark": dark_cnt,
        "low_signal_flagged": low_sig_cnt,
        "general_only": general_cnt,
    }


def _select_hero_and_layout_archetype(
    verticals: List[str],
    wants_webgl: bool,
    motion_tier: str,
    mood_keywords: List[str],
    raw_brief: str,
) -> Tuple[str, str]:
    """Select a crisp, domain-tailored (hero_archetype, layout_archetype) pair from 6 hero × 8 layout archetypes."""
    vset = set(verticals)
    primary_v = verticals[0] if verticals else "design-studio"
    moods = set(mood_keywords)
    low = (raw_brief or "").lower()
    digest = int(hashlib.sha256(low.encode("utf-8")).hexdigest()[:8], 16)

    if wants_webgl:
        return "webgl-spatial-cockpit", "spatial-webgl-cockpit"

    if primary_v == "architecture" or ("architecture" in vset and any(k in low for k in ("elevation", "tabular", "swiss", "spatial", "tectonic", "architect"))):
        hero = "dual-tone-split-hero" if "split" in low else "full-bleed-optical-frame"
        return hero, "tectonic-architectural-grid"

    if primary_v in ("ecommerce", "fashion") or re.search(r"\b(?:shop|store|storefront|ceramics|stoneware|boutique)\b", low):
        return "atelier-product-spotlight", "luxury-atelier-commerce"

    if primary_v == "ai-tech":
        return "webgl-spatial-cockpit", "spatial-webgl-cockpit"

    if primary_v == "saas" or re.search(r"\b(?:dashboard|workbench|devtools|api|saas|platform)\b", low):
        return "interactive-telemetry-stage", "interactive-saas-workbench"

    if primary_v in ("photography", "culture-art"):
        return "full-bleed-optical-frame", "floating-dock-gallery"

    if primary_v == "editorial" or ("editorial" in moods and primary_v not in ("design-studio", "agency")):
        if motion_tier == "none":
            return "dual-tone-split-hero", "dual-tone-atelier-split"
        return "dual-tone-split-hero", "pinned-narrative-showcase"

    # Design studio / agency / portfolio / hospitality: diversify cleanly by mood + brief cues
    if motion_tier == "none":
        return "dual-tone-split-hero", "dual-tone-atelier-split"
    if "split" in low or "dual" in low or ("editorial" in moods and motion_tier == "refined"):
        return "dual-tone-split-hero", "dual-tone-atelier-split"
    if "dock" in low or "gallery" in low or primary_v == "portfolio":
        return "kinetic-editorial-stage", "floating-dock-gallery"
    if "story" in low or "manifesto" in low or "scroll" in low and "pinned" in low:
        return "kinetic-editorial-stage", "pinned-narrative-showcase"

    studio_options = [
        ("kinetic-editorial-stage", "asymmetric-kinetic-studio"),
        ("dual-tone-split-hero", "dual-tone-atelier-split"),
        ("kinetic-editorial-stage", "pinned-narrative-showcase"),
    ]
    if motion_tier in ("expressive", "cinematic") and any(k in low for k in ("motion hero", "dynamic hero", "design studio", "brand")):
        return "kinetic-editorial-stage", "asymmetric-kinetic-studio"
    return studio_options[digest % len(studio_options)]


def parse_user_brief(
    brief: str,
    stack_override: Optional[str] = None,
    motion_engine_override: Optional[str] = None,
) -> BriefIntent:
    """Word-boundary + negation-aware intent decomposition with 4-tier motion & motion_engine selection."""
    single_line = re.sub(r"\s+", " ", (brief or "")).strip()
    if not single_line:
        raise ValueError("User brief must not be empty.")
    cleaned = _NEGATION_RE.sub(" ", single_line)
    low_line = single_line.lower()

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
    explicit_zero_motion = bool(EXPLICIT_ZERO_MOTION_RE.search(single_line))
    explicit_subtle_motion = bool(EXPLICIT_SUBTLE_MOTION_RE.search(single_line))
    has_minimal_aesthetic = any(p.search(cleaned) for p in _MINIMAL_MOTION_PATTERNS)
    high_motion = (
        not explicit_zero_motion
        and not explicit_subtle_motion
        and (any(p.search(cleaned) for p in _HIGH_MOTION_PATTERNS) or wants_webgl)
    )

    if explicit_zero_motion:
        motion_level = "minimal"
        motion_tier = "none"
    elif explicit_subtle_motion:
        motion_level = "minimal"
        motion_tier = "refined"
    elif high_motion:
        motion_level = "high"
        if wants_webgl or any(k in low_line for k in ("cinematic", "lenis", "scroll choreography", "immersive", "3d", "webgl")):
            motion_tier = "cinematic"
        else:
            motion_tier = "expressive"
    elif has_minimal_aesthetic:
        # Decouple minimalist visual aesthetic from dead zero-motion:
        # keep motion_level="minimal" (zero parallax/scroll-jacking) while enabling refined damped micro-physics!
        motion_level = "minimal"
        motion_tier = "refined"
    else:
        motion_level = "medium"
        motion_tier = "expressive"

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
        "playful", "avant-garde", "architectural", "bold", "tactile", "futuristic",
        "clean", "austere", "swiss", "quiet", "warm", "technical",
    )
    mood_keywords = [m for m in mood_pool if re.search(rf"(?<!\w){re.escape(m)}(?!\w)", cleaned, re.I)]

    # Select motion_engine
    if motion_engine_override:
        me = motion_engine_override.strip().lower()
        if me not in VALID_MOTION_ENGINES:
            raise ValueError(f"Unsupported motion_engine {motion_engine_override!r}. Choose from: {', '.join(VALID_MOTION_ENGINES)}")
        motion_engine = me
        if motion_engine == "css-minimal":
            motion_tier = "none"
            motion_level = "minimal"
            if hero_style == "choreographed-motion-hero":
                hero_style = "editorial-product-hero" if ("ecommerce" in verticals) else "editorial-architectural-hero"
    elif motion_tier == "none":
        motion_engine = "css-minimal"
    elif re.search(r"\bgsap\b|\bscrolltrigger\b", low_line) and not re.search(r"\bframer\b|motion/react", low_line):
        motion_engine = "gsap-lenis"
    elif stack and any(k in stack.lower() for k in ("astro", "svelte", "vue", "nuxt", "html5")):
        motion_engine = "gsap-lenis" if motion_tier in ("expressive", "cinematic") else "css-scroll"
    elif wants_webgl:
        motion_engine = "r3f-framer"
    elif motion_tier == "cinematic" or re.search(r"\blenis\b", low_line):
        motion_engine = "framer-lenis"
    else:
        motion_engine = "framer-motion"

    hero_archetype, layout_archetype = _select_hero_and_layout_archetype(
        verticals=verticals,
        wants_webgl=wants_webgl,
        motion_tier=motion_tier,
        mood_keywords=mood_keywords,
        raw_brief=single_line,
    )

    return BriefIntent(
        raw_brief=single_line,
        polarity=polarity,
        motion_level=motion_level,
        motion_tier=motion_tier,
        motion_engine=motion_engine,
        wants_webgl=wants_webgl,
        verticals=verticals,
        hero_style=hero_style,
        hero_archetype=hero_archetype,
        layout_archetype=layout_archetype,
        stack=stack,
        app_concept=single_line,
        mood_keywords=mood_keywords,
    )


NOVELTY_PLAYFUL_RE = re.compile(
    r"\b(?:candy|ring\s*pop|sweets|gummy|lollipop|toys|cartoon|meme|comic|kids|arcade|soda|popcorn|ice\s*cream)\b",
    re.I,
)
AGENCY_MARKETING_RE = re.compile(
    r"\b(?:marketing\s+agency|shopify\s+agency|digital\s+agency|web\s+agency|creative\s+agency|brand\s+agency|full[- ]service\s+agency|e-?commerce\s+agency)\b",
    re.I,
)
HARDWARE_ROBOTICS_RE = re.compile(
    r"\b(?:robotics|autonomous|hardware|defense|aerospace|drone|actuator|lidar|sensor|industrial\s+systems|subterranean|seapower)\b",
    re.I,
)
CRAFT_LUXURY_STORE_RE = re.compile(
    r"\b(?:ceramics|stoneware|pottery|jewelry|jewellery|watches|watchmaker|knitwear|leather|atelier|handcrafted|handmade|linen|homeware|furniture|fragrance|eyewear|skincare|objects)\b",
    re.I,
)
SAAS_ONBOARDING_RE = re.compile(
    r"\b(?:onboarding|product\s+tour|in-app|pop-?up|banner|checklist|crm|helpdesk|marketing\s+automation|newsletter)\b",
    re.I,
)


def _score_candidate(profile: Dict[str, Any], distance: float, intent: BriefIntent) -> Tuple[float, List[str]]:
    """Hybrid re-ranking prioritizing vertical, domain fidelity, polarity, motion alignment, depth, and capture quality."""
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
        score += 0.32
        reasons.append(f"primary-vertical={primary_v}(+0.32)")
    extra_overlap = (set(intent.verticals[1:]) & p_verts) if len(intent.verticals) > 1 else set()
    if extra_overlap:
        score += 0.10
        reasons.append(f"secondary-vertical={','.join(sorted(extra_overlap))}(+0.10)")

    hay = f"{profile.get('slug', '').replace('-', ' ')} {profile.get('title', '')} {profile.get('summary', '')}".lower()
    low_brief = intent.raw_brief.lower()

    # Penalize agency/marketing sites when brief is a product storefront or hardware/architecture company (not an agency)
    brief_wants_agency = bool(set(intent.verticals) & {"agency", "design-studio"})
    cand_is_agency = ("agency" in p_verts) or bool(AGENCY_MARKETING_RE.search(hay))
    if not brief_wants_agency and primary_v in ("ecommerce", "fashion", "ai-tech", "saas", "architecture") and cand_is_agency:
        score -= 0.38
        reasons.append("agency-mismatch(-0.38)")

    # Penalize novelty/candy/playful brands when brief asks for luxury/editorial/minimal/austere craft
    if set(intent.mood_keywords) & {"minimal", "luxury", "editorial", "architectural", "austere", "quiet"}:
        if NOVELTY_PLAYFUL_RE.search(hay):
            score -= 0.45
            reasons.append("tone-clash-novelty(-0.45)")
        if _is_neon_purple_or_garish_yellow(profile.get("accent_hex", "")):
            score -= 0.18
            reasons.append("accent-clash(-0.18)")

    # Precision sub-domain alignment: robotics/hardware vs SaaS onboarding; luxury craft storefronts
    if HARDWARE_ROBOTICS_RE.search(low_brief):
        if HARDWARE_ROBOTICS_RE.search(hay):
            score += 0.22
            reasons.append("hardware-domain(+0.22)")
        elif SAAS_ONBOARDING_RE.search(hay):
            score -= 0.22
            reasons.append("saas-onboarding-mismatch(-0.22)")
    if primary_v in ("ecommerce", "fashion") and CRAFT_LUXURY_STORE_RE.search(low_brief):
        if CRAFT_LUXURY_STORE_RE.search(hay):
            score += 0.16
            reasons.append("craft-storefront(+0.16)")

    if intent.mood_keywords:
        mood_hits = sum(1 for mk in intent.mood_keywords if re.search(rf"(?<!\w){re.escape(mk)}(?!\w)", hay))
        if mood_hits > 0:
            mb = min(0.14, 0.08 + 0.03 * (mood_hits - 1))
            score += mb
            reasons.append(f"mood({mood_hits},+{mb:.2f})")

    libs = profile.get("scroll_libs") or []
    libs_low = " ".join(libs).lower()
    has_scroll_motion_libs = any(
        k in libs_low for k in ("gsap", "lenis", "framer", "locomotive", "scrolltrigger", "swiper")
    )
    has_framer = "framer" in libs_low
    if intent.motion_tier in ("expressive", "cinematic"):
        if has_scroll_motion_libs:
            score += 0.16
            reasons.append("motion-libs(+0.16)")
        if "framer" in intent.motion_engine and has_framer:
            score += 0.07
            reasons.append("framer-motion(+0.07)")
        if profile.get("hover_diffs"):
            score += 0.08
            reasons.append("hover-physics(+0.08)")
        if profile.get("nav_triggered") or profile.get("interactive_triggered"):
            score += 0.06
            reasons.append("interactive-states(+0.06)")
    elif intent.motion_tier == "none" and profile.get("has_webgl"):
        score -= 0.25
        reasons.append("webgl-penalty-none(-0.25)")
    elif intent.motion_tier == "refined":
        if profile.get("has_webgl") and not intent.wants_webgl:
            score -= 0.18
            reasons.append("webgl-penalty-refined(-0.18)")
        if profile.get("hover_diffs"):
            score += 0.06
            reasons.append("refined-hover(+0.06)")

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

    q_pen = float(profile.get("quality_penalty") or 0.0)
    if q_pen > 0.0:
        score -= q_pen
        reasons.append(f"quality-penalty(-{q_pen:.2f})")

    return round(score, 4), reasons


def select_matching_playbooks(
    intent: BriefIntent,
    playbooks_dir: Path = DEFAULT_PLAYBOOKS_DIR,
) -> List[Dict[str, Any]]:
    """Select relevant Fleet wiki playbooks (including Motion & Hero Choreography) and attach distilled recipes."""
    mapping = [
        ("agency-and-ecommerce-patterns.md", {"design-studio", "agency", "ecommerce", "fashion", "portfolio"}),
        ("architectural-and-spatial-patterns.md", {"architecture", "photography", "editorial", "food-hospitality", "culture-art"}),
        ("tech-and-experimental-patterns.md", {"saas", "ai-tech"}),
    ]
    meta_skip = ("when to apply", "overview", "introduction", "checklist", "summary", "references", "how to use")
    primary_v = intent.verticals[0] if intent.verticals else "design-studio"
    vset = set(intent.verticals)
    selected: List[Dict[str, Any]] = []

    def _load_pb(fname: str) -> Optional[Dict[str, Any]]:
        p = playbooks_dir / fname
        if not p.exists():
            return None
        txt = p.read_text(encoding="utf-8", errors="ignore")
        first_h = fname
        principles: List[str] = []
        for line in txt.splitlines():
            if line.startswith("# ") and first_h == fname:
                first_h = line[2:].strip()
            elif line.startswith("### ") and len(principles) < 3:
                cleaned_h = re.sub(r"^###\s*[\d.)\s]*", "", line).strip()
                low_h = cleaned_h.lower()
                if any(m in low_h for m in meta_skip):
                    continue
                if primary_v not in ("ecommerce", "fashion") and any(k in low_h for k in ("e-commerce", "ecommerce", "checkout", "cart")):
                    continue
                if primary_v in ("ecommerce", "fashion") and "creative agency" in low_h:
                    continue
                principles.append(cleaned_h)
        recipe_map = PLAYBOOK_PATTERN_RECIPES.get(fname, {})
        if fname == "motion-and-hero-choreography.md" and ("framer" not in intent.motion_engine or intent.motion_tier == "none"):
            recipes = recipe_map.get("non_framer") or recipe_map.get("default") or []
        else:
            recipes = recipe_map.get(primary_v) or next(
                (recipe_map[v] for v in intent.verticals if v in recipe_map),
                recipe_map.get("default") or [],
            )
        return {
            "file": fname,
            "rel_path": f"wiki/playbooks/{fname}",
            "title": first_h,
            "principles": principles,
            "recipes": list(recipes[:3]),
        }

    # Match primary vertical's playbook FIRST, then secondary vertical playbooks
    ordered_mapping = sorted(
        mapping,
        key=lambda item: (0 if primary_v in item[1] else 1),
    )
    for fname, tags in ordered_mapping:
        if (primary_v in tags) or (intent.wants_webgl and "tech-and-experimental" in fname) or ((vset & tags) and len(selected) == 0):
            pb = _load_pb(fname)
            if pb:
                selected.append(pb)

    if intent.motion_tier != "none":
        mpb = _load_pb("motion-and-hero-choreography.md")
        if mpb:
            selected.append(mpb)

    if not selected:
        fallback_pb = _load_pb("agency-and-ecommerce-patterns.md")
        if fallback_pb:
            selected.append(fallback_pb)

    return selected[:3]


def retrieve_references(
    brief: str,
    intent: Optional[BriefIntent] = None,
    top_k: int = 4,
    db_path: Path = DEFAULT_COMPOSER_DB_PATH,
) -> List[Dict[str, Any]]:
    """Retrieve and hybrid-rerank top-K live references with hard polarity filter and low-signal gating."""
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
        f"Hero: {intent.hero_archetype}. Motion: {intent.motion_tier} ({intent.motion_engine})."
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

    clean_scored: List[Tuple[float, List[str], Dict[str, Any]]] = []
    low_sig_scored: List[Tuple[float, List[str], Dict[str, Any]]] = []
    for prof_json, dist in rows:
        prof = json.loads(prof_json)
        if intent.polarity and prof.get("polarity") != intent.polarity:
            continue
        sc, reasons = _score_candidate(prof, float(dist), intent)
        if prof.get("is_low_signal"):
            low_sig_scored.append((sc, reasons, prof))
        else:
            clean_scored.append((sc, reasons, prof))

    # Prefer clean high-signal targets; only fall back to low-signal targets if catalog lacks enough clean ones
    scored = clean_scored if len(clean_scored) >= top_k else (clean_scored + low_sig_scored)

    if len(scored) < top_k:
        raise ValueError(
            f"Insufficient matching live references for polarity={intent.polarity!r}: found {len(scored)}, required {top_k}."
        )

    scored.sort(key=lambda x: (-x[0], x[2]["slug"]))

    # When user did not specify polarity, lock supporting refs to primary's polarity if enough same-polarity peers exist
    if not intent.polarity and scored:
        anchor_pol = scored[0][2].get("polarity")
        same_pol = [item for item in scored if item[2].get("polarity") == anchor_pol]
        if len(same_pol) >= top_k:
            scored = same_pol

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
    """Collect reference brand/domain tokens while excluding words present in the user's own brief."""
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
            twords = set(re.findall(r"[a-z0-9]+", title.lower()))
            if not twords.issubset(COMMON_SLUG_WORDS | user_words):
                tokens.append(title)
    return sorted(set(tokens), key=lambda x: -len(x))


def _sanitize_brand_leaks(text: str, refs: List[Dict[str, Any]], user_brief: str = "") -> str:
    """Sanitize blueprint-derived text without ever mangling words from the user's own brief."""
    out = text
    for tok in _brand_leak_tokens(refs, exclude_text=user_brief):
        out = re.sub(rf"(?<!\w){re.escape(tok)}(?!\w)", "", out, flags=re.I)
    return out


def _build_default_routes(intent: BriefIntent) -> List[Tuple[str, str]]:
    vset = set(intent.verticals)
    uses_framer = "framer" in intent.motion_engine and intent.motion_tier != "none"
    if vset & {"ecommerce", "fashion"}:
        chips = "`layoutId` material/category chips" if uses_framer else "animated material/category filter chips"
        return [
            ("/", "Atelier Product Hero, Featured Edition Showcase & Materiality Story"),
            ("/collection", f"Filterable Catalog ({chips}, strict `3:4` hover-swap cards)"),
            ("/collection/[slug]", "Product Detail Page (PDP) with Plate Gallery, Craft Specs & Sticky Add-to-Bag Bar"),
            ("/studio", "Materiality Process, Kiln/Atelier Craftsmanship & Direct Inquiry"),
        ]
    if "architecture" in vset:
        return [
            ("/", "Tectonic Hero Elevation, Dual-Mode Project Archive & Spatial Monograph"),
            ("/projects", "Dual `[Elevation Grid]` ↔ `[Tabular Spec Index]` with Lifecycle Filters (`Delivered` / `In Progress` / `R&D`)"),
            ("/projects/[slug]", "Architectural Dossier with Programmatic Title Block, Section Cuts & Collaborators"),
            ("/practice", "Studio Ethos, Research Lab, Coordinates & Commission Inquiries"),
        ]
    if vset & {"ai-tech"}:
        tabs = "`layoutId` Tabs" if uses_framer else "Interactive Spec Tabs"
        return [
            ("/", "Spatial WebGL/Canvas System Hero, Telemetry HUD & Subsystem Capabilities"),
            ("/systems", f"Interactive Hardware/Autonomy Spec Matrix, {tabs} & Latency Benchmarks"),
            ("/deployments", "Field Deployments, Operational Metrics & Architecture Diagrams"),
            ("/company", "Engineering Manifesto, Leadership & Enterprise Briefing Request"),
        ]
    if "saas" in vset:
        return [
            ("/", "Interactive Product Workbench Hero, Architecture Bento & Live Telemetry"),
            ("/product", "Modular Capabilities, Interactive API/Workflow Tabs & Performance Benchmarks"),
            ("/customers", "Technical Case Studies with Tabular-Nums Outcomes & Integration Stack"),
            ("/pricing", "Transparent Tier Matrix, Usage Calculator & Enterprise Access"),
        ]
    if "photography" in vset:
        return [
            ("/", "Full-Bleed Optical Frame Hero, Curated Series & Floating Dock Index"),
            ("/archive", "Asymmetric Contact Sheet + Chronological Plate Index with Hover Previews"),
            ("/series/[slug]", "Full-Height Editorial Plate Sequence, Film/Lens Credits & Next-Series Rail"),
            ("/about", "Biography, Exhibitions, Selected Press & Representation"),
        ]
    pills = "`layoutId` Discipline Pills" if uses_framer else "Discipline Filter Pills"
    return [
        ("/", "Choreographed Kinetic Hero, Asymmetric Selected Work & Studio Manifesto"),
        ("/work", f"Filterable Case Study Index ({pills}) & `55vw` Quick-Inspect Drawer"),
        ("/work/[slug]", "Immersive Case Study Detail with Outcomes, Aspect-Locked Reels & Next-Project Rail"),
        ("/about", "Studio Ethos, Capabilities Ledger, Team & Direct Inquiry"),
    ]


def _build_signature_centerpiece(intent: BriefIntent) -> Tuple[str, str]:
    """Generate an original, brief-specific Signature Interactive Centerpiece + authentic domain data schema."""
    primary_v = intent.verticals[0] if intent.verticals else "design-studio"
    low = intent.raw_brief.lower()
    uses_framer = "framer" in intent.motion_engine and intent.motion_tier != "none"

    if primary_v == "architecture" or intent.layout_archetype == "tectonic-architectural-grid":
        morph = 'shared `layoutId` / `<AnimatePresence mode="wait">`' if uses_framer else "crisp state crossfade transitions"
        return (
            f"**Dual-Mode Elevation Archive (`[Elevation Grid]` ↔ `[Tabular Spec Index]`)**: An interactive toggle morphing smoothly via {morph} between full-bleed elevation plates and a sortable monospace specification table (`Code`, `Project`, `Location`, `Typology`, `Area m²`, `Year`, `Lifecycle Status`), paired with a scroll-scrubbed section-elevation progress bar.",
            "Include realistic architectural metadata per entry: Project Code (`ARC-2025-04`), City & Coordinates (`47.3769° N, 8.5417° E`), Floor Area (`420 m²`), Structural Materiality (`Board-formed concrete, Douglas fir`), and Lifecycle Status (`Delivered` / `In Construction` / `Competition` / `R&D`).",
        )
    if primary_v in ("ecommerce", "fashion") or intent.layout_archetype == "luxury-atelier-commerce":
        if any(k in low for k in ("ceramics", "stoneware", "pottery", "clay")):
            pills = "shared-element `layoutId` pills" if uses_framer else "active-state filter pills"
            drawer = "(`<AnimatePresence>` / native `<dialog>`)" if uses_framer else "(native `<dialog>` / accessible drawer)"
            return (
                f"**Interactive Clay & Glaze Edition Explorer + Slide-Over Atelier Bag**: Visitors switch live glaze finishes (e.g., *Raw Ash*, *Iron Oxide*, *Bone Matte*) and form filters using {pills}, inspect `3:4` tactile vessel plates with calm optical hover zoom, and open a scroll-locked animated bag drawer {drawer} with live edition quantity & subtotal updates.",
                "Include authentic craft specifications per vessel: Edition Batch (`Batch 014 · 24 pcs`), Clay Body (`Speckled Stoneware`), Firing Temperature (`1,260°C Reduction`), Dimensions (`Ø 145mm × H 210mm`), Weight (`680g`), and Price.",
            )
        pills = "Synchronized `layoutId` category/material filter pills" if uses_framer else "Synchronized category/material filter pills"
        return (
            f"**Interactive Materiality Filter & Quick-Inspect Slide-Over Bag**: {pills}, strict `3:4` product cards with secondary-angle hover crossfades, variant selector, and an accessible slide-over bag drawer with live subtotal math and `Escape` close.",
            "Include realistic product metadata: SKU/Edition code, material composition, dimensions/sizing, availability status, and transparent currency pricing.",
        )
    if intent.wants_webgl or primary_v == "ai-tech":
        swap = '(`<AnimatePresence mode="wait">` + `layoutId` active rail)' if uses_framer else "(accessible panel crossfade + active indicator rail)"
        return (
            f"**Pointer-Reactive 3D Spatial Cockpit & Live Subsystem Telemetry Switcher**: Full-bleed `z-0` interactive WebGL/Canvas stage under a `pointer-events-none` HUD (`z-10`) with live subsystem selector controls (`[01] KINEMATICS`, `[02] PERCEPTION`, `[03] PAYLOAD`) that smoothly crossfade specs, tabular-nums latency/endurance telemetry, and camera/shader state {swap}.",
            "Include authentic engineering telemetry: System ID (`SYS-04`), Autonomy Loop Latency (`4.2 ms`), Payload Capacity (`18.5 kg`), Operating Endurance (`14.0 hrs`), Sensor Suite (`Solid-State LiDAR + Thermal IR`), and Deployment Readiness status.",
        )
    if primary_v == "saas":
        tabs = "`layoutId` tab pills" if uses_framer else "interactive tab pills"
        return (
            f"**Live Interactive Product Workbench Hero & Tabbed Architecture Inspector**: Right inside the hero stage, embed a clickable, stateful mini-workbench (live pipeline/metric toggles with {tabs}, animated tabular-nums KPI updates, and keyboard navigation) — zero static marketing screenshots.",
            "Include domain-authentic engineering metrics: P99 Latency (`11.4 ms`), Throughput (`48,200 req/s`), Region Mesh (`us-east · eu-central · ap-tokyo`), and real API payload snippets.",
        )
    if primary_v in ("photography", "culture-art"):
        return (
            "**Optical Contact-Sheet Switcher & Hover Plate Loupe**: Edge-to-edge full-bleed hero frame switcher with live monospace plate counter (`01 / 06`) and a chronological index where hovering any row previews the high-resolution plate inside a smooth spring-tracked frame.",
            "Include authentic plate metadata: Plate Code (`PL-014`), Format/Medium (`35mm Kodak Tri-X` / `Medium Format Digital`), Location, Year, and Exhibition/Commission credit.",
        )
    pills = "`layoutId` active pill" if uses_framer else "active filter pill"
    return (
        f"**Interactive Reel/Work Index with Live Preview Stage & `55vw` Case-Study Drawer**: A kinetic discipline filter bar ({pills}: *All*, *Identity*, *Motion*, *Digital*) paired with an asymmetric showcase where clicking any project opens an animated `55vw` slide-over inspection drawer (focus-trapped, `Escape` close) presenting outcomes, process frames, and next-project navigation without losing scroll position.",
        "Include authentic studio project metadata: Year (`2025`), Client Sector, Deliverables (`Brand System · Motion Direction · Web`), Measurable Outcome (`+42% conversion` / `60fps WebGL launch`), and concise editorial rationale.",
    )


def _build_vertical_wireframe(
    intent: BriefIntent,
    bg_hex: str,
    ink_hex: str,
    surface_hex: str,
    container_max: str,
    grid_gap: str,
) -> str:
    """Build distinct Desktop (1440px) & Mobile (390px) ASCII schematics across 8 Spatial Layout Archetypes (zero truncation)."""
    arch = intent.layout_archetype
    uses_framer = "framer" in intent.motion_engine and intent.motion_tier != "none"
    lid_paren = " (layoutId)" if uses_framer else ""
    lid_prefix = "layoutId " if uses_framer else "Interactive "

    if arch == "luxury-atelier-commerce":
        d_rows = [
            ["DESKTOP (1440px) — HAIRLINE HEADER (64px) | Atelier · Collection · Studio · Bag (0)"],
            [
                f"[0%-18%]  ATELIER PRODUCT SPOTLIGHT HERO (90svh, bg: {bg_hex}, ink: {ink_hex})",
                "          Cols 1-6: Editorial Serif H1 + Material Note + Primary Shop CTA",
                "          Cols 7-12: Strict 3:4 Tactile Hero Frame + Edition Spec Tag",
            ],
            [
                f"[18%-56%] FILTERABLE COLLECTION GRID (max-w: {container_max}, gap: {grid_gap})",
                f"          Filter Pills{lid_paren} | All · Vessels · Tableware · Editions",
                "          +--------------------+  +--------------------+  +--------------------+",
                "          | 3:4 Plate 01       |  | 3:4 Plate 02       |  | 3:4 Plate 03       |",
                "          | Hover Swap + Price |  | Hover Swap + Price |  | Hover Swap + Price |",
                "          +--------------------+  +--------------------+  +--------------------+",
            ],
            [
                "[56%-84%] MATERIALITY STORY & PDP PREVIEW (Sticky Process | Tactile Plates)",
                "          Kiln / Craft Specs + Dimensions | Full-Height Detail & Quick-Add",
            ],
            [f"[84%-100%] STUDIO COLOPHON + STRUCTURAL FOOTER (surface: {surface_hex}) | Slide-Over Bag"],
        ]
        m_rows = [
            "MOBILE (390px) — Bar + [Bag (0)]",
            "Atelier Hero (88svh, H1 + 3:4)",
            f"Scrollable Filter Chips{lid_paren}",
            "1-Col 3:4 Product Stack",
            "Craft Specs + Slide-Over Bag",
            "Footer & Safe-Area Inset",
        ]
    elif arch == "spatial-webgl-cockpit":
        d_rows = [
            ["DESKTOP (1440px) — POINTER-EVENTS-NONE TELEMETRY HUD (z-10) | Brand · Systems · Status"],
            [
                f"[0%-20%]  WEBGL / CANVAS SPATIAL COCKPIT HERO (100svh, z-0, bg: {bg_hex}, ink: {ink_hex})",
                "          Interactive 3D / Shader Stage + Corner Reticles + Mode Switcher (z-20)",
            ],
            [
                f"[20%-54%] SUBSYSTEM TELEMETRY MATRIX (max-w: {container_max}, gap: {grid_gap})",
                "          +------------------------------+  +------------------------------+",
                "          | [01] Kinematics (tabular-num)|  | [02] Perception & LiDAR      |",
                "          +------------------------------+  +------------------------------+",
            ],
            [
                f"[54%-82%] ARCHITECTURE & BENCHMARKS (Sticky Diagram Rail | {lid_prefix}Spec Tabs)",
                "          Live Interactive Spec Inspector | Latency, Endurance & API Matrix",
            ],
            [f"[82%-100%] ENTERPRISE TERMINAL CTA + FOOTER (surface: {surface_hex})"],
        ]
        m_rows = [
            "MOBILE (390px) — HUD Bar + [Menu]",
            "Spatial Stage + 2D Fallback (86svh)",
            "Telemetry Cards (1-col tabular)",
            f"Collapsible Spec Tabs{lid_paren}",
            "Enterprise CTA & Footer",
        ]
    elif arch == "tectonic-architectural-grid":
        d_rows = [
            ["DESKTOP (1440px) — OPTICAL mix-blend-difference HEADER | Practice · [Coords] · Projects"],
            [
                f"[0%-20%]  TECTONIC ELEVATION HERO (100svh, radius: 0px, bg: {bg_hex}, ink: {ink_hex})",
                "          Full-Bleed Architectural Plate + 1px Hairline Axes + Title Block",
            ],
            [
                f"[20%-58%] DUAL-MODE ARCHIVE (max-w: {container_max}, gap: {grid_gap}) | [Grid] <-> [Tabular]",
                f"          Status Filters{lid_paren}: All · Delivered · In Progress · R&D",
                "          +-----------------------------------+  +------------------------+",
                "          | Cols 1-7: Asymmetric Plate 01     |  | Cols 8-12: Spec Plate  |",
                "          +-----------------------------------+  +------------------------+",
            ],
            [
                "[58%-84%] SPATIAL SECTION & R&D MONOGRAPH (Sticky Axis | Elevation Track)",
                "          1px Horizontal Scale Progress Bar | Structural Material Ledger",
            ],
            [f"[84%-100%] MONOLINE COMMISSION TRIGGER + FOOTER (surface: {surface_hex})"],
        ]
        m_rows = [
            "MOBILE (390px) — Optical Bar + [Menu]",
            "Tectonic Hero (88svh, 0px radius)",
            "Toggle: [Grid] / [Tabular List]",
            "1-Col Elevation Plates & Specs",
            "Monoline Commission Footer",
        ]
    elif arch == "dual-tone-atelier-split":
        d_rows = [
            ["DESKTOP (1440px) — HAIRLINE OVERLAY HEADER (64px) | Brand · Index · Practice · Inquire"],
            [
                f"[0%-22%]  DUAL-TONE INVERTED SPLIT HERO (100svh, 50/50 Animated 1px Seam)",
                f"          Left Panel ({bg_hex} / {ink_hex}): Masked Display H1 + Statement",
                f"          Right Panel ({ink_hex} / {bg_hex}): Kinetic Focal Visual + Counter-Scroll",
            ],
            [
                f"[22%-56%] EDITORIAL INDEX & SHOWCASE (max-w: {container_max}, gap: {grid_gap})",
                "          +-----------------------------------+  +------------------------+",
                "          | Feature Story 01 (2:1 Reel Frame) |  | Companion Plate 02     |",
                "          +-----------------------------------+  +------------------------+",
            ],
            [
                "[56%-84%] DISCIPLINES & OUTCOMES LEDGER (Sticky Chapter Rail | Hairline Rows)",
                "          Expandable Accordion / 55vw Drawer | Client Sector & Deliverables",
            ],
            [f"[84%-100%] CLOSING STATEMENT BAND + FOOTER (surface: {surface_hex})"],
        ]
        m_rows = [
            "MOBILE (390px) — Bar + [Menu]",
            "Stacked Dual-Tone Split Hero",
            "Editorial Plates (1-col stack)",
            "Capabilities Hairline Accordion",
            "Inquiry Band & Footer",
        ]
    elif arch == "floating-dock-gallery":
        d_rows = [
            ["DESKTOP (1440px) — OPTICAL TOP MARK + FIXED BOTTOM FLOATING PILL DOCK (z-50)"],
            [
                f"[0%-22%]  FULL-BLEED OPTICAL FRAME HERO (100svh, bg: {bg_hex}, ink: {ink_hex})",
                "          Edge-to-Edge Plate Switcher + Monospace Plate Counter (01 / 06)",
            ],
            [
                f"[22%-58%] ASYMMETRIC CONTACT SHEET (max-w: {container_max}, gap: {grid_gap})",
                "          +------------------------+  +-----------------------------------+",
                "          | Portrait Plate (3:4)   |  | Landscape Plate (16:10)           |",
                "          +------------------------+  +-----------------------------------+",
            ],
            [
                "[58%-84%] CHRONOLOGICAL ARCHIVE INDEX (Tabular Year/Medium | Hover Preview Frame)",
                "          Row Hover Triggers Spring-Tracked Plate Preview",
            ],
            [f"[84%-100%] REPRESENTATION & COLOPHON FOOTER (surface: {surface_hex}, safe-area bottom)"],
        ]
        m_rows = [
            "MOBILE (390px) — Top Mark + Bottom Dock",
            "Full-Bleed Optical Hero (90svh)",
            "1-Col Editorial Plate Stream",
            "Chronological Index List",
            "Colophon + Bottom Dock Clearance",
        ]
    elif arch == "interactive-saas-workbench":
        d_rows = [
            ["DESKTOP (1440px) — FIXED HAIRLINE HEADER (64px) | Brand · Product · Docs · Access"],
            [
                f"[0%-22%]  SPLIT INTERACTIVE WORKBENCH HERO (92svh, bg: {bg_hex}, ink: {ink_hex})",
                "          Cols 1-6: Masked Headline + Primary/Secondary Actions + Proof Metric",
                f"          Cols 7-12: Live Clickable Mini-Workbench ({lid_prefix}Tabs + Live KPIs)",
            ],
            [
                f"[22%-56%] HAIRLINE ARCHITECTURE BENTO (max-w: {container_max}, gap: {grid_gap})",
                "          +-----------------------------------+  +------------------------+",
                "          | Cols 1-7: Live Telemetry Flow     |  | Cols 8-12: API Specs   |",
                "          +-----------------------------------+  +------------------------+",
            ],
            [
                "[56%-84%] TABBED WORKFLOW & BENCHMARKS (Sticky Left Rail | Animated Panels)",
                f"          Keyboard-Accessible Tabs{lid_paren} | Tabular-Nums Latency Table",
            ],
            [f"[84%-100%] TRANSPARENT ACCESS BAND + FOOTER (surface: {surface_hex})"],
        ]
        m_rows = [
            "MOBILE (390px) — Bar + [Menu]",
            "Headline + Interactive Mini-Widget",
            "1-Col Hairline Architecture Stack",
            "Tabbed Workflow Accordion",
            "Access CTA & Footer",
        ]
    elif arch == "pinned-narrative-showcase":
        d_rows = [
            ["DESKTOP (1440px) — FIXED HEADER (64px) + 1px SPRING READING PROGRESS BAR"],
            [
                f"[0%-18%]  KINETIC POSTER HERO STAGE (100svh, bg: {bg_hex}, ink: {ink_hex})",
                "          Monumental Masked H1 + Focal Visual Curtain + Scroll Cue",
            ],
            [
                f"[18%-58%] PINNED SCROLL STORY TRACK (240vh sticky stage, max-w: {container_max})",
                "          +-----------------------------------+  +------------------------+",
                "          | Sticky Focal Visual Frame (100vh) |  | Chapters 01 -> 03      |",
                "          +-----------------------------------+  +------------------------+",
            ],
            [
                "[58%-84%] INTERACTIVE DETAIL MATRIX (Filter Chips | Aspect-Locked Grid)",
                "          Expandable Detail Cards + Tabular Outcomes",
            ],
            [f"[84%-100%] CLOSING MANIFESTO CTA + FOOTER (surface: {surface_hex})"],
        ]
        m_rows = [
            "MOBILE (390px) — Bar + 1px Progress",
            "Poster Hero Stage (88svh)",
            "Sequential Chapters (unpinned stack)",
            "Filterable Detail Stack",
            "Closing CTA & Footer",
        ]
    else:  # asymmetric-kinetic-studio
        d_rows = [
            ["DESKTOP (1440px) — FIXED HAIRLINE HEADER (64px) | Studio · Work · Capabilities · Inquire"],
            [
                f"[0%-20%]  KINETIC EDITORIAL HERO STAGE (100svh, bg: {bg_hex}, ink: {ink_hex})",
                "          Cols 1-8: Masked Line-Stagger H1 + Magnetic CTA + Coordinate Index",
                "          Cols 9-12: Live Reel/Showcase Preview Frame (Scroll-Linked Exit)",
            ],
            [
                f"[20%-56%] ASYMMETRIC 7/5 & 5/7 WORK GRID (max-w: {container_max}, gap: {grid_gap})",
                f"          Discipline Filter Pills{lid_paren}: All · Identity · Motion · Web",
                "          +-----------------------------------+  +------------------------+",
                "          | Cols 1-7: Case Study 01 (2:1)     |  | Cols 8-12: Study 02    |",
                "          +-----------------------------------+  +------------------------+",
            ],
            [
                "[56%-84%] STUDIO MANIFESTO & CAPABILITIES (Sticky Index Rail | Hairline Ledger)",
                "          Click Any Project -> Animated 55vw Slide-Over Inspection Drawer",
            ],
            [f"[84%-100%] HIGH-CONTRAST INQUIRY BAND + ARCHITECTURAL FOOTER (surface: {surface_hex})"],
        ]
        m_rows = [
            "MOBILE (390px) — Bar + [Menu]",
            "Kinetic Hero (88svh, H1 + CTA + Reel)",
            f"Filter Chips{lid_paren} + 1-Col Work",
            "Capabilities Accordion + Sheet Drawer",
            "Inquiry CTA & Footer",
        ]

    d_width = max(72, max(len(line) for block in d_rows for line in block))
    m_width = max(36, max(len(line) for line in m_rows))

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


def _select_spring_preset(intent: BriefIntent) -> Tuple[str, str]:
    """Return calibrated (preset_name, spring_config_str) tailored to vertical & mood."""
    moods = set(intent.mood_keywords)
    primary_v = intent.verticals[0] if intent.verticals else "design-studio"
    if "playful" in moods or "bouncy" in intent.raw_brief.lower():
        return "SPRING_PLAYFUL", "{ type: 'spring', stiffness: 380, damping: 20, mass: 0.8 }"
    if intent.motion_tier == "refined" or primary_v in ("ecommerce", "fashion", "editorial", "photography", "food-hospitality"):
        return "SPRING_SILK", "{ type: 'spring', stiffness: 180, damping: 28, mass: 1.0 }"
    if primary_v in ("architecture", "ai-tech", "saas") or (moods & {"austere", "swiss", "architectural", "technical"}):
        return "SPRING_CRISP", "{ type: 'spring', stiffness: 320, damping: 34, mass: 0.9 }"
    return "SPRING_TACTILE", "{ type: 'spring', stiffness: 260, damping: 24, mass: 0.85 }"


def _build_hero_choreography_spec(
    intent: BriefIntent,
    bg_hex: str,
    ink_hex: str,
    border_hex: str,
    focus_ring: str,
    reveal_bezier: str,
    bezier_tuple: str,
) -> str:
    """Build Section 5: Dynamic Hero Choreography (0ms -> 1200ms), Focal Interaction, Scroll Exit & Mobile Degradation."""
    uses_framer = "framer" in intent.motion_engine and intent.motion_tier != "none"
    tab_tok = "`layoutId` state tabs" if uses_framer else "interactive state tabs"
    archetype_desc = {
        "kinetic-editorial-stage": (
            f"Full-viewport (`min-height: 100svh`) asymmetric 12-column kinetic editorial stage (`bg: {bg_hex}`, `ink: {ink_hex}`): "
            f"oversized masked display `H1` spanning columns 1–8 paired with an interactive reel/showcase preview frame in columns 9–12, "
            f"monospace coordinate eyebrow, hairline framing (`1px solid {border_hex}`), and a live scroll cue."
        ),
        "dual-tone-split-hero": (
            f"Full-viewport (`min-height: 100svh`) 50/50 dual-tone inverted split hero separated by an animated `1px` vertical seam (`{border_hex}`): "
            f"left column anchors masked display `H1` + primary action on `{bg_hex}`; right column frames the focal visual stage on inverted contrast surface."
        ),
        "webgl-spatial-cockpit": (
            f"Full-viewport (`min-height: 100svh`) multi-plane spatial cockpit: `z-index: 0` interactive WebGL/Canvas shader or 3D mesh stage, "
            f"`z-index: 10` (`pointer-events: none`) dense monospace telemetry HUD with corner registration reticles and deterministic contrast overlay (`{ink_hex}` on `{bg_hex}`), "
            f"and `z-index: 20` (`pointer-events: auto`) tactile mode switcher + primary CTA."
        ),
        "atelier-product-spotlight": (
            f"Asymmetric editorial product spotlight (`min-height: 90svh`) pairing serene display typography (`--font-display`) and material notes in columns 1–6 "
            f"with an aspect-ratio-locked (`3 / 4` or `4 / 5`) tactile hero frame, floating edition spec tag, hairline framing (`1px solid {border_hex}`), and single high-contrast CTA in columns 7–12."
        ),
        "full-bleed-optical-frame": (
            f"Edge-to-edge full-bleed optical hero (`min-height: 100svh`) framed beneath a transparent `mix-blend-mode: difference` floating header backed by a calibrated top gradient scrim "
            f"(`linear-gradient(to bottom, rgba(0,0,0,0.32) 0%, rgba(0,0,0,0) 22%)` over the hero plate, `pointer-events: none`) so header links keep >= 4.5:1 legibility over bright skies, "
            f"anchored by a bottom monospace plate counter (`01 / 06`), spatial coordinate rail, and cross-fading focal visual plate."
        ),
        "interactive-telemetry-stage": (
            f"Split 12-column workbench hero (`min-height: 92svh`): crisp display headline, proof metric, and primary/secondary actions on columns 1–6 "
            f"paired with a live stateful mini-workbench preview on columns 7–12 featuring clickable {tab_tok} and tabular-nums metrics."
        ),
    }[intent.hero_archetype]

    if intent.motion_tier == "none":
        return f"""- **Hero Composition (`{intent.hero_archetype}`)**: {archetype_desc}
- **Immediate Static Entry (`0ms`, Zero-Motion Mode)**: Render substrate, structural hairlines, display `H1`, focal visual frame, and primary CTA immediately at `opacity: 1` with zero entrance transforms, zero scroll-linked parallax, and zero ambient loops.
- **Header & Scroll Behavior**: Crisp single-row fixed header (`height: 64px`, hairline bottom divider `{border_hex}` appearing via `0.18s` opacity/border-color transition after `scrollY > 40px`).
- **Mobile (`390×844`) & Reduced-Motion Contract**: Stack focal media cleanly below `H1` + primary CTA (`min-height: 86svh`, `>= 44×44px` touch targets); maintain instant `opacity: 1` rendering across all devices and under `prefers-reduced-motion: reduce`."""

    if intent.motion_tier == "refined":
        plate_crossfade = 'via `<AnimatePresence mode="wait">`' if uses_framer else "via CSS opacity crossfade transitions"
        beat4_refined = {
            "atelier-product-spotlight": (
                "Calm `3:4` vessel/product plate optical reveal (`opacity: 0 -> 1`, `scale: 1.025 -> 1.0`, `0.65s`, explicit `aspect-ratio: 3 / 4` lock for `0` CLS) followed by a subtle edition/materiality spec badge settle (`Batch · Clay · Dimensions`)."
            ),
            "full-bleed-optical-frame": (
                f"Full-bleed architectural elevation plate optical settle (`opacity: 0 -> 1`, `scale: 1.02 -> 1.0`, `0.65s`) paired with the bottom monospace `01 / 06` interactive plate switcher rail (`ArrowLeft`/`ArrowRight` and click crossfades {plate_crossfade})."
            ),
            "dual-tone-split-hero": (
                "Inverted-contrast right panel curtain settle across the `1px` center seam (`opacity: 0 -> 1`, `scale: 1.02 -> 1.0`, `0.6s`) maintaining crisp dual-tone balance."
            ),
        }.get(
            intent.hero_archetype,
            "Soft opacity + subtle optical settle (`scale: 1.025 -> 1.0`, `opacity: 0 -> 1`, `0.65s`, explicit aspect-ratio lock to guarantee `0` CLS).",
        )
        beat5_refined = (
            "Clean staggered fade-lift (`translateY(8px) -> 0`, `opacity: 0 -> 1`, `0.42s`) for primary CTA and plate/coordinate controls (`01 / 06` switcher). Zero ambient idle bounce; micro-physics respond solely to deliberate pointer/keyboard interaction."
            if intent.hero_archetype == "full-bleed-optical-frame"
            else "Clean staggered fade-lift (`translateY(8px) -> 0`, `opacity: 0 -> 1`, `0.42s`) for primary CTA and edition/materiality metadata. Zero ambient idle bounce; micro-physics respond solely to deliberate pointer/keyboard interaction."
        )
        rm_clause = (
            'under `prefers-reduced-motion: reduce` (and `<MotionConfig reducedMotion="user">`)'
            if uses_framer
            else "under `@media (prefers-reduced-motion: reduce)`"
        )
        return f"""- **Hero Composition (`{intent.hero_archetype}`)**: {archetype_desc}
- **Staged Entry Choreography Timeline (`0ms → 950ms` — Refined Editorial Pace)**:
  - **`0ms–100ms` (Substrate & Hairlines)**: Instant `{bg_hex}` canvas paint (zero white flash, zero LCP-blocking preloader); crisp `1px solid {border_hex}` structural hairlines render immediately.
  - **`80ms–280ms` (Header & Eyebrow)**: Fixed header (`height: 64px`) and monospace index metadata settle gently (`opacity: 0 -> 1`, `translateY(6px) -> 0`, `0.36s`, ease `{reveal_bezier}`).
  - **`180ms–680ms` (Masked Display `H1`)**: Line-by-line calm mask reveal inside `overflow: hidden` wrappers (`translateY(44%) -> 0`, `opacity: 0 -> 1`, `delayChildren: 0.18`, stagger `0.05s`, duration `0.56s`, ease `{bezier_tuple}`). First line remains SSR-visible in DOM for immediate LCP.
  - **`280ms–780ms` (Focal Hero Stage)**: {beat4_refined}
  - **`420ms–950ms` (Primary CTA & Controls)**: {beat5_refined}
- **Hero Scroll Transition (`0% → 18%`)**: No scroll-jacking and no heavy parallax travel; after `scrollY > 40px`, smoothly reveal the `1px` header hairline (`{border_hex}`) and update the `1px` top reading-progress bar (`{focus_ring}`).
- **Mobile (`390×844`) & Reduced-Motion Degradation**: Cap hero to `min-height: 86svh` stacking `H1` + primary CTA above the fold with `>= 44×44px` touch targets; {rm_clause}, collapse all `translateY`/`scale` lifts to instant `<= 160ms` opacity fades."""

    # Expressive / Cinematic Hero Choreography (0ms -> 1200ms)
    wb_pill = "active `layoutId` tab pill" if uses_framer else "active tab pill"
    beat4_expressive = {
        "webgl-spatial-cockpit": (
            f"Full-bleed `z-0` 3D camera dolly & shader exposure ramp (`uExposure: 0 -> 1`, damped camera settle over `0.85s`, ease `{bezier_tuple}`) layered beneath `z-10` SVG corner registration reticle paths drawing in (`pathLength: 0 -> 1`)."
        ),
        "atelier-product-spotlight": (
            f"Tactile `3:4` focal plate reveal (`clip-path: inset(4% 0 0 0) -> inset(0% 0 0 0)`, `scale: 1.04 -> 1.0`, `0.8s`, ease `{bezier_tuple}`) paired with a calm edition spec badge fade."
        ),
        "dual-tone-split-hero": (
            f"Vertical `1px` seam draws `scaleY: 0 -> 1` while the inverted contrast column sweeps open (`clip-path: inset(0 0 0 8%) -> inset(0 0 0 0%)`, `scale: 1.05 -> 1.0`, `0.82s`, ease `{bezier_tuple}`)."
        ),
        "full-bleed-optical-frame": (
            f"Edge-to-edge optical plate exposure settle (`scale: 1.05 -> 1.0`, `opacity: 0 -> 1`, `0.85s`, ease `{bezier_tuple}`) anchored by the bottom monospace `01 / 06` plate switcher rail."
        ),
        "interactive-telemetry-stage": (
            f"Live interactive mini-workbench container settles (`translateY(16px) -> 0`, `opacity: 0 -> 1`, `0.75s`, ease `{bezier_tuple}`) with its {wb_pill} and tabular-nums KPI counters hydrating smoothly."
        ),
    }.get(
        intent.hero_archetype,
        f"Reel/showcase preview curtain reveal (`clip-path: inset(6% 0 0 0) -> inset(0% 0 0 0)`) paired with optical settle (`scale: 1.06 -> 1.0`, `0.85s`, ease `{bezier_tuple}`) inside an aspect-ratio-locked frame (zero CLS).",
    )
    beat5_expressive = (
        "Staggered spring settle (`translateY(16px) -> 0`, `opacity: 0 -> 1`) for `z-20` subsystem mode toggles (`[01] KINEMATICS`, `[02] PERCEPTION`, `[03] PAYLOAD`) and primary enterprise CTA."
        if intent.hero_archetype == "webgl-spatial-cockpit"
        else "Staggered spring settle (`translateY(16px) -> 0`, `opacity: 0 -> 1`) for primary CTA and proof/spec strip."
    )
    if intent.wants_webgl:
        focal_interaction = (
            "Pointer-reactive WebGL/Canvas shader or 3D camera orbit (normalized device coordinates `[-1, 1]`, damped lerp `0.08`) segregated beneath `pointer-events: none` HUD overlays, plus clickable subsystem mode switches."
        )
    elif uses_framer:
        focal_interaction = (
            "Fine-pointer magnetic CTA pull (`±8px` clamped via `useMotionValue` + `useSpring`) and subtle pointer-tracked depth shift (`±10px`) on the focal showcase frame, gated strictly on `@media (hover: hover) and (pointer: fine)`."
        )
    elif intent.motion_engine == "gsap-lenis":
        focal_interaction = (
            "Fine-pointer magnetic CTA pull (`±8px` clamped via `gsap.quickTo`) and subtle pointer-tracked depth shift (`±10px`) on the focal showcase frame, gated strictly on `@media (hover: hover) and (pointer: fine)`."
        )
    else:
        focal_interaction = (
            "Fine-pointer magnetic CTA pull (`±8px` via CSS custom-property transform offsets) and subtle pointer-tracked depth shift (`±10px`) on the focal showcase frame, gated strictly on `@media (hover: hover) and (pointer: fine)`."
        )
    if uses_framer:
        scroll_exit_driver = 'Bind `useScroll({ target: heroRef, offset: ["start start", "end start"] })`'
    elif intent.motion_engine == "gsap-lenis":
        scroll_exit_driver = "Bind GSAP `ScrollTrigger` (`scrub: true` inside `gsap.matchMedia()`)"
    else:
        scroll_exit_driver = "Bind CSS `animation-timeline: scroll()` (behind `@supports (animation-timeline: scroll())`)"
    fallback_note = (
        " Automatically downgrade WebGL to a crisp 2D `<canvas>` or GPU-lightweight SVG/CSS poster composition on touch/low-power devices (`navigator.hardwareConcurrency <= 4` or `saveData`)."
        if intent.wants_webgl
        else ""
    )
    reduced_motion_targets = (
        "all sweeps, parallax, and Lenis scroll inertia"
        if intent.motion_engine in ("framer-lenis", "gsap-lenis")
        else ("all 3D shader/camera motion, scroll parallax, and transform sweeps" if intent.motion_engine == "r3f-framer" else "all transform sweeps and scroll-linked motion")
    )
    reduced_motion_wrap = (
        f'Wrap the root app in `<MotionConfig reducedMotion="user">` + `@media (prefers-reduced-motion: reduce)` so {reduced_motion_targets} collapse to instant `<= 160ms` opacity fades with 100% content visible.'
        if uses_framer
        else f"Enforce `@media (prefers-reduced-motion: reduce)` (and `window.matchMedia('(prefers-reduced-motion: reduce)')` in script hooks) so {reduced_motion_targets} collapse to instant `<= 160ms` opacity fades with 100% content visible."
    )
    return f"""- **Hero Composition (`{intent.hero_archetype}`)**: {archetype_desc}
- **Staged Entry Choreography Timeline (`0ms → 1200ms`)**:
  - **`0ms–120ms` (Substrate & Hairline Axes)**: Immediate `{bg_hex}` canvas paint (zero LCP-blocking splash preloader); structural `1px` hairlines draw via `scaleX: 0 -> 1` (`transform-origin: left`, `0.55s`, ease `{reveal_bezier}`).
  - **`100ms–320ms` (Header & Monospace Eyebrow)**: Single-row fixed header (`height: 64px`) and index/coordinate eyebrow lift in (`opacity: 0 -> 1`, `translateY(10px) -> 0`, `0.42s`).
  - **`180ms–720ms` (Kinetic Masked Display `H1`)**: Line-by-line or word-group reveal inside `overflow: hidden` line masks (`translateY(105%) -> 0` / `clip-path: inset(0 0 100% 0) -> inset(0 0 0% 0)`), stagger `0.07s` per line, duration `0.72s`, ease `{bezier_tuple}`. First line mounts in SSR DOM without hiding above-the-fold text from LCP.
  - **`340ms–900ms` (Focal Hero Stage)**: {beat4_expressive}
  - **`520ms–1020ms` (Primary CTA & Telemetry Strip)**: {beat5_expressive}
  - **`900ms–1200ms` (Ambient Idle → Scroll Handoff)**: Interactive hero layer engages cleanly; once `scrollY > 24px`, ambient pointer offsets yield smoothly to scroll-linked exit transforms. Record `sessionStorage` flag so repeat intra-session returns fast-forward intro choreography.
- **Interactive Focal Stage & Scroll-Linked Hero Exit (`0% → 18%`)**:
  - **Focal Interactivity**: {focal_interaction}
  - **Scroll Exit Physics**: {scroll_exit_driver} to compositor-only transforms: focal stage shifts `y: [0, 72]` and `scale: [1, 1.05]` inside `overflow: hidden`; headline container drifts `y: [0, -28]` with `opacity: [1, 0.25]`; header reveals `1px solid {border_hex}` divider after `scrollY > 40px`.
- **Mobile (`390×844`) & Reduced-Motion Degradation**: Disable magnetic cursor and pointer parallax on coarse/touch pointers (`@media (hover: none), (pointer: coarse)`), cap hero to `min-height: 88svh` keeping `H1` + primary CTA above the fold with `>= 44×44px` touch targets.{fallback_note} {reduced_motion_wrap}"""


def _build_motion_engine_spec(
    intent: BriefIntent,
    vp_span: str,
    focus_ring: str,
    surface_hex: str,
    border_hex: str,
    primary_bezier: str,
    reveal_bezier: str,
    bezier_tuple: str,
    motion_libs_str: str,
) -> str:
    """Build Section 6: Idiomatic Framer Motion (motion/react) or stack-matched motion physics + scroll chapters."""
    spring_name, spring_cfg = _select_spring_preset(intent)
    uses_framer = "framer" in intent.motion_engine

    if intent.motion_tier == "none":
        return f"""- **Scroll Architecture**: Vertical progression spanning `{vp_span}` using `{motion_libs_str}` (motion tier: `none`).
- **Mid-Page Chapters (`18% → 82%`)**:
  - Zero scroll-jacking, zero parallax travel, and zero large entrance transforms; keep section transitions strictly static or subtle `<= 180ms` opacity/color feedback on interactive focus/hover.
  - Clean sticky section navigation rail paired with a crisp `1px` reading-progress rule (`{focus_ring}`).
- **Footer Arrival (`82% → 100%`)**: Clean structural transition into the closing CTA band and architectural footer (`surface: {surface_hex}`, hairline top divider `1px solid {border_hex}`).
- **Primary Easing Curves**: `{reveal_bezier}` (state transitions), `{primary_bezier}` (interactive buttons/links).
- **GPU Compositor & Accessibility Mandate**: Restrict micro-transitions strictly to `opacity`, `color`, `background-color`, and `border-color`, honoring `@media (prefers-reduced-motion: reduce)` globally."""

    if uses_framer:
        scroll_chapter_lines = (
            f"  - Calm, damped chapter reveals (`opacity: 0 -> 1`, `y: 12 -> 0`, stagger `0.05s`, `{spring_name}`) triggered once via `whileInView=\"visible\"` with `viewport={{{{ once: true, amount: 0.2 }}}}` — zero scroll-jacking and zero heavy media parallax.\n"
            f"  - Global `1px` reading-progress hairline (`{focus_ring}`) driven by `useScroll()` → `useSpring(scrollYProgress, {{ stiffness: 120, damping: 24, restDelta: 0.001 }})` animating `scaleX` (`transformOrigin: \"0%\"`)."
            if intent.motion_tier == "refined"
            else f"  - Staggered showcase & chapter reveals (`opacity: 0 -> 1`, `y: 24 -> 0`, stagger `0.07s`, ease `{bezier_tuple}`) triggered once via `whileInView=\"visible\"` with `viewport={{{{ once: true, amount: 0.2 }}}}` (never `amount > 0.35`, preventing hidden tall mobile blocks).\n"
                 f"  - Global `1px` reading-progress bar (`{focus_ring}`) and sticky chapter rail driven by `useScroll()` + `useSpring(scrollYProgress, {{ stiffness: 120, damping: 24, restDelta: 0.001 }})` + `useTransform`.\n"
                 f"  - Subtle inner-frame media depth (`useScroll({{ target: frameRef, offset: [\"start end\", \"end start\"] }})` → `useTransform(scrollYProgress, [0, 1], [\"-5%\", \"5%\"])`) strictly via GPU `transform` inside `overflow: hidden` frames."
        )
        portability_note = (
            ""
            if (intent.stack and any(k in intent.stack.lower() for k in ("react", "next")))
            else " *(For React/Next.js use `motion/react` directly as specified below; for other frameworks replicate the identical spring/cubic-bezier physics, scroll progress hooks, and reduced-motion guard.)*"
        )
        lenis_line = (
            "\n  - **Inertial Scroll Pairing**: Pair Framer Motion with `Lenis` (`duration: 1.1`, disabled automatically under `prefers-reduced-motion: reduce` and touch devices) while keeping native CSS `position: sticky` tracks."
            if intent.motion_engine == "framer-lenis"
            else ""
        )
        r3f_line = (
            "\n  - **3D Canvas Bridge**: Drive WebGL/Three.js (`@react-three/fiber` or `three`) camera/shader uniforms from damped Framer Motion `useScroll` / `useMotionValue` progress (`0..1`) without triggering React re-renders per frame."
            if intent.motion_engine == "r3f-framer"
            else ""
        )
        mask_y = "44%" if intent.motion_tier == "refined" else "105%"
        stagger_s = "0.05" if intent.motion_tier == "refined" else "0.07"
        delay_s = "0.18" if intent.motion_tier == "refined" else "0.14"
        return f"""- **Scroll Architecture**: Vertical progression spanning `{vp_span}` across distinct architectural chapters powered by **{motion_libs_str}** (motion tier: `{intent.motion_tier}`, engine: `{intent.motion_engine}`).{portability_note}
- **Idiomatic Framer Motion (`motion/react`) Physics Contract**:
  - **Global Accessibility Root**: Wrap the application shell in `<MotionConfig reducedMotion="user">` so OS reduced-motion preferences automatically neutralize transform travel across every `motion.*` node. `MotionConfig` alone preserves `delayChildren` and opacity durations, so ALSO read `const reduce = useReducedMotion()` and, when `true`, swap hero/variant transitions to `{{ delay: 0, duration: 0.15 }}` (and drop `delayChildren`/`staggerChildren` to `0`) so every reveal settles instantly with 100% content visible.
  - **Calibrated Spring & Easing Tokens**: Export `{spring_name} = {spring_cfg}` and `EASE_REVEAL = {bezier_tuple}` (`{reveal_bezier}`), plus `EASE_PRIMARY = {_parse_bezier_tuple(primary_bezier)}` (`{primary_bezier}`) from a shared `lib/motion.ts` module.
  - **Typed Choreography `variants`**: Define reusable `heroContainerVariants` (`staggerChildren: {stagger_s}, delayChildren: {delay_s}`), `maskedLineVariants` (`hidden: {{ y: "{mask_y}", opacity: 0 }}` → `visible: {{ y: "0%", opacity: 1 }}`), and `staggerGridVariants` + `cardItemVariants` with deterministic `custom` index ordering.
  - **Shared-Element Layout Physics (`<LayoutGroup>` + `layoutId`)**: Animate active filter pills, tab underlines, view-mode toggles, and active navigation indicators via `layoutId="active-indicator"` using `{spring_name}` (zero abrupt DOM swaps).
  - **Mount / Unmount Choreography (`<AnimatePresence mode="wait">`)**: Wrap navigation drawers, slide-over detail/bag drawers, tab panels, and route transitions in `<AnimatePresence mode="wait">` with crisp `0.24s` exit curves.{lenis_line}{r3f_line}
- **Mid-Page Chapters (`18% → 82%`)**:
{scroll_chapter_lines}
- **Footer Arrival (`82% → 100%`)**: Clean deceleration into a high-contrast closing CTA band and architectural multi-column footer (`surface: {surface_hex}`, hairline top divider `1px solid {border_hex}`).
- **Strict GPU Compositor Mandate**: Animate ONLY compositor-friendly properties (`transform`: `x`, `y`, `scale`, `rotate`; `opacity`; `clip-path`). Never animate `width`, `height`, `top`, `left`, `margin`, `padding`, or heavy `box-shadow` during scroll or hover."""

    if intent.motion_engine == "css-scroll":
        css_scroll_lines = (
            f"  - Calm section reveals (`opacity: 0 -> 1`, `translateY(12px) -> 0`, `0.35s {reveal_bezier}`) triggered once via `animation-timeline: view()` (with `20%` `IntersectionObserver` fallback) — zero scroll-jacking and zero heavy parallax.\n"
            f"  - Crisp `1px` reading-progress indicator (`{focus_ring}`) bound via pure CSS `animation-timeline: scroll()` behind `@supports (animation-timeline: scroll())`."
            if intent.motion_tier == "refined"
            else f"  - Staggered showcase & chapter reveals (`opacity: 0 -> 1`, `translateY(24px) -> 0`, stagger `0.07s`, curve `{reveal_bezier}`) driven by CSS `animation-timeline: view()` behind `@supports (animation-timeline: view())`, with a lightweight `20%` `IntersectionObserver` (`once: true`) progressive fallback.\n"
                 f"  - Sticky left-rail chapter indicator paired with a `1px` reading-progress rule (`{focus_ring}`) driven by CSS `animation-timeline: scroll()`.\n"
                 f"  - Subtle inner-frame media depth (`±5%` vertical travel inside `overflow: hidden` frames) via compositor-only CSS `@keyframes` bound to `animation-timeline: view()`."
        )
        return f"""- **Scroll Architecture**: Vertical progression spanning `{vp_span}` across distinct chapters using **`{motion_libs_str}`** (motion tier: `{intent.motion_tier}`, engine: `{intent.motion_engine}`).
- **Pure CSS Scroll & Reduced-Motion Contract**:
  - Primary reveal curve `{reveal_bezier}` (ease-out deceleration); interactive control curve `{primary_bezier}` — zero heavy JS scroll-hijacking bundle.
  - Gate all CSS scroll-driven animations behind `@supports (animation-timeline: view())` and `@media (prefers-reduced-motion: no-preference)`, with progressive `IntersectionObserver` fallback and native View Transitions API crossfades.
  - Enforce `@media (prefers-reduced-motion: reduce)` so every reveal settles instantly (`<= 150ms` opacity fade) with 100% content visible.
- **Mid-Page Chapters (`18% → 82%`)**:
{css_scroll_lines}
- **Footer Arrival (`82% → 100%`)**: Clean deceleration into a high-contrast closing CTA band and architectural multi-column footer (`surface: {surface_hex}`, hairline top divider `1px solid {border_hex}`).
- **Strict GPU Compositor Mandate**: Animate ONLY `transform`, `opacity`, and `clip-path` — zero layout-thrashing properties (`width`, `height`, `top`, `left`)."""

    # GSAP + ScrollTrigger + Lenis (non-React stacks / explicit GSAP)
    scroll_lines = (
        f"  - Calm section reveals (`opacity: 0 -> 1`, `translateY(12px) -> 0`, `0.35s {reveal_bezier}`) triggered once at `20%` viewport intersection via `ScrollTrigger` (`once: true`) — zero scroll-jacking or parallax.\n"
        f"  - Crisp `1px` reading-progress indicator (`{focus_ring}`) bound via passive scroll progress."
        if intent.motion_tier == "refined"
        else f"  - Staggered reveal of showcase items (`opacity: 0 -> 1`, `translateY(24px) -> 0`, stagger `0.07s`, curve `{reveal_bezier}`) triggered once at `20%` viewport intersection via `ScrollTrigger` (`once: true`).\n"
             f"  - Sticky left-rail chapter indicator during the capabilities/editorial band, paired with a `1px` progress rule (`{focus_ring}`).\n"
             f"  - Subtle inner-frame media parallax (`±5%` vertical travel inside `overflow: hidden` frames) using compositor-only `transform: translate3d(...)`."
    )
    return f"""- **Scroll Architecture**: Vertical progression spanning `{vp_span}` across distinct chapters using **`{motion_libs_str}`** (motion tier: `{intent.motion_tier}`, engine: `{intent.motion_engine}`).
- **GSAP + Lenis Motion Physics Contract**:
  - Primary reveal curve `{reveal_bezier}` (ease-out deceleration); interactive control curve `{primary_bezier}`; calibrated spring feel `{spring_name} = {spring_cfg}`.
  - Wrap all `ScrollTrigger` / timeline animations inside `gsap.matchMedia()` checking `(prefers-reduced-motion: no-preference)`, clean up via `gsap.context()` on route unmount, and disable `Lenis` automatically under `prefers-reduced-motion: reduce` and touch devices.
- **Mid-Page Chapters (`18% → 82%`)**:
{scroll_lines}
- **Footer Arrival (`82% → 100%`)**: Clean deceleration into a high-contrast closing CTA band and architectural multi-column footer (`surface: {surface_hex}`, hairline top divider `1px solid {border_hex}`).
- **Strict GPU Compositor Mandate**: Animate ONLY `transform`, `opacity`, and `clip-path` — zero layout-thrashing properties (`width`, `height`, `top`, `left`)."""


def _compute_outer_fence(content: str) -> str:
    runs = re.findall(r"`+", content)
    max_run = max((len(r) for r in runs), default=3)
    return "`" * max(4, max_run + 1)


def compose_master_prompt(
    brief: str,
    stack: Optional[str] = None,
    top_k: int = 4,
    motion_engine: Optional[str] = None,
    db_path: Path = DEFAULT_COMPOSER_DB_PATH,
    wiki_targets_dir: Path = DEFAULT_FLEET_WIKI_DIR,
    playbooks_dir: Path = DEFAULT_PLAYBOOKS_DIR,
) -> Dict[str, Any]:
    """
    End-to-end grounded prompt synthesis featuring:
    - Dynamic Hero Choreography (0ms -> 1200ms) across 6 archetypes
    - Idiomatic Framer Motion (motion/react) & multi-stack physics
    - 4-Slot Multi-Reference Creative Remix & Signature Interactive Centerpiece
    - Real Playbook Distillation (including motion-and-hero-choreography.md)
    - Strict WCAG 2.1 contrast enforcement, non-error accents, and zero brand leakage
    """
    intent = parse_user_brief(brief, stack_override=stack, motion_engine_override=motion_engine)
    refs = retrieve_references(brief, intent=intent, top_k=top_k, db_path=db_path)
    playbooks = select_matching_playbooks(intent, playbooks_dir=playbooks_dir)

    primary = refs[0]
    prefer_framer = "framer" in intent.motion_engine
    motion_ref = next(
        (r for r in refs[1:] if prefer_framer and any("framer" in l.lower() for l in (r.get("scroll_libs") or []))),
        next(
            (r for r in refs[1:] if any(k in " ".join(r.get("scroll_libs") or []).lower() for k in ("framer", "gsap", "lenis"))),
            refs[min(1, len(refs) - 1)],
        ),
    )
    inter_ref = next(
        (r for r in refs if r["slug"] not in {primary["slug"], motion_ref["slug"]} and (r.get("hover_diffs") or r.get("nav_triggered") or r.get("subpage_paths"))),
        refs[min(2, len(refs) - 1)],
    )
    counterpoint_ref = next(
        (r for r in refs if r["slug"] not in {primary["slug"], motion_ref["slug"], inter_ref["slug"]}),
        refs[-1],
    )

    # Align 4-slot provenance roles strictly with actual synthesis contributions
    for r in refs:
        if r["slug"] == primary["slug"]:
            r["assigned_role"] = "Spatial & Substrate Anchor"
        elif r["slug"] == motion_ref["slug"]:
            r["assigned_role"] = "Motion & Easing Reference"
        elif r["slug"] == inter_ref["slug"]:
            r["assigned_role"] = "Interactive & Route Reference"
        elif r["slug"] == counterpoint_ref["slug"]:
            r["assigned_role"] = "Typographic & Structural Counterpoint"
        else:
            r["assigned_role"] = "Supporting Editorial Reference"

    # 4-Slot Creative Palette Synthesis (materiality warmth + non-error accent + WCAG 2.1 lock)
    pal, accent_note = _select_creative_palette(refs, intent)
    bg_hex = pal["bg_hex"]
    ink_hex = pal["ink_hex"]
    surface_hex = pal["surface_hex"]
    muted_hex = pal["muted_hex"]
    border_hex = pal["border_hex"]
    accent_hex = pal["accent_hex"]
    focus_ring = pal["focus_ring"]
    polarity_label = "Light-Substrate" if primary["polarity"] == "light" else "Dark-Substrate"

    # Multi-ref typographic cross-pollination (vertical + mood aware; R4-1 raw font sanitization)
    primary_v = intent.verticals[0] if intent.verticals else "design-studio"
    disp_source = primary.get("display_font") or counterpoint_ref.get("display_font") or ""
    body_source = counterpoint_ref.get("body_font") or primary.get("body_font") or ""
    mono_source = primary.get("mono_font") or inter_ref.get("mono_font") or ""
    disp_font = _sanitize_font_stack(disp_source, role="display", vertical=primary_v, mood_keywords=intent.mood_keywords)
    body_font = _sanitize_font_stack(body_source, role="body", vertical=primary_v, mood_keywords=intent.mood_keywords)
    mono_font = _sanitize_font_stack(mono_source, role="mono", vertical=primary_v, mood_keywords=intent.mood_keywords)
    h1_contract, h2_contract, body_contract = _normalize_type_scales(
        primary["h1_scale"], primary["h2_scale"], primary["body_scale"], display_font=disp_font
    )
    h3_contract = _build_h3_scale(primary["h2_scale"], primary["body_scale"], display_font=disp_font)

    # Easing curves synthesized from motion_ref + primary
    allow_overshoot = any(k in intent.raw_brief.lower() for k in ("bouncy", "spring", "playful"))
    raw_beziers = list(dict.fromkeys((motion_ref.get("beziers") or []) + (primary.get("beziers") or [])))
    primary_bezier, reveal_bezier = _classify_beziers(raw_beziers, allow_overshoot=allow_overshoot)
    bezier_tuple = _parse_bezier_tuple(reveal_bezier)

    # Motion engine display label
    motion_libs_map = {
        "framer-motion": "Framer Motion (`motion/react`)",
        "framer-lenis": "Framer Motion (`motion/react`) + Lenis Smooth Scroll",
        "r3f-framer": "Framer Motion (`motion/react`) + Three.js / WebGL Canvas",
        "gsap-lenis": "GSAP + ScrollTrigger + Lenis Smooth Scroll",
        "css-scroll": "CSS Scroll-Driven Animations + View Transitions API + IntersectionObserver",
        "css-minimal": "Native CSS transitions only (no scroll-hijacking or parallax libraries)",
    }
    motion_libs_str = motion_libs_map[intent.motion_engine]

    # Clean hover physics synthesized across all refs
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
            dur = _clean_css_list(hd.get("duration", "0.24s"))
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
            f"  - **Primary Button**: Animate `background-color`, `color`, `border-color`, and subtle `transform: translateY(-1px)` over `0.22s` using `{primary_bezier}`."
        )
    if len(hover_specs) < 2:
        hover_specs.append(
            f"  - **Showcase Card**: Crisp hairline border emphasis (`{focus_ring}`) and smooth inner-media `transform: scale(1.03)` / `opacity` transition over `0.32s` using `{reveal_bezier}`."
        )

    # Spatial tokens: blend container/grid with architectural & hardware discipline
    container_max = _sanitize_container_max(primary["container_max"])
    grid_pad = _sanitize_css_length(primary["grid_pad"], min_px=16.0, max_px=64.0, fallback="24px")
    grid_gap = _sanitize_css_length(primary["grid_gap"], min_px=12.0, max_px=32.0, fallback="24px")
    radii, has_pill_from_list = _sanitize_radii(primary.get("radii") or [])
    has_pill = bool(primary.get("has_pill_radius") or has_pill_from_list)

    if intent.layout_archetype == "tectonic-architectural-grid":
        r_sm, r_md = "0px", "0px"
        has_pill = False
    elif intent.layout_archetype == "spatial-webgl-cockpit":
        r_sm, r_md = "2px", "4px"
    elif intent.layout_archetype == "luxury-atelier-commerce" and (set(intent.mood_keywords) & {"minimal", "luxury", "editorial"}):
        p0 = min(4, int(round(float(re.match(r"([0-9.]+)", radii[0]).group(1)))))
        p1 = min(8, max(p0 + 2, int(round(float(re.match(r"([0-9.]+)", radii[1]).group(1))))))
        r_sm, r_md = f"{p0}px", f"{p1}px"
    else:
        r_sm, r_md = radii[0], radii[1]

    max_r_px = float(re.match(r"([0-9.]+)", r_md).group(1)) * (16.0 if r_md.endswith("rem") else 1.0)
    radius_character = (
        "strictly orthogonal (0px tectonic blueprint corners)"
        if max_r_px == 0
        else ("sharp, architectural" if max_r_px <= 8 else ("balanced, disciplined" if max_r_px <= 16 else "soft, tactile"))
    )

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
        "  --dur-fast: 180ms;",
        "  --dur-base: 320ms;",
        "  --dur-hero: 720ms;",
    ])
    root_vars_block = "\n".join(root_lines)
    radii_doc = f"`{r_sm}` (`--radius-sm`), `{r_md}` (`--radius-md`)" + (", `9999px` (`--radius-pill`)" if has_pill else "")

    # Navigation transition aligned to target stack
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

    # Viewport pacing & rhythm
    ref_vh_mult = max(4, min(9, int(round(int(motion_ref.get("max_scroll_height") or 5400) / 900.0))))
    if intent.motion_level == "minimal":
        vp_span = f"~{min(6, max(4, ref_vh_mult))} viewports"
        rhythm_line = (
            f"**Measured Editorial Rhythm**: Alternate generous negative-space framing with tightly bounded "
            f"typography blocks (`max-width: {container_max}`) and crisp `1px solid {border_hex}` hairline dividers so hierarchy breathes cleanly without motion clutter."
        )
    else:
        vp_span = f"~{max(5, ref_vh_mult)} viewports"
        rhythm_line = (
            f"**Tactile Grid & Rhythm**: Alternate full-bleed visual chapters with asymmetric modular "
            f"typography blocks (`max-width: {container_max}`) so every scroll band establishes distinct spatial pacing."
        )

    # Real distilled playbook recipes (not discarded headings!)
    distilled_recipes: List[str] = []
    for pb in playbooks:
        for rec in (pb.get("recipes") or []):
            if rec not in distilled_recipes:
                distilled_recipes.append(rec)
    playbook_mandates_md = "\n".join(f"  - **Playbook Craft Pattern**: {rec}" for rec in distilled_recipes[:3])
    playbook_section = f"\n{playbook_mandates_md}" if playbook_mandates_md else ""

    # Creative Signature Centerpiece & Domain Data Schema
    centerpiece_spec, domain_data_spec = _build_signature_centerpiece(intent)

    # Stack-aware aspect ratio & deliverables
    use_tailwind = bool(intent.stack and "tailwind" in intent.stack.lower())
    aspect_spec = (
        "`aspect-[3/4]` / `aspect-[4/3]`"
        if (use_tailwind and primary_v in ("ecommerce", "fashion"))
        else ("`aspect-[4/3]` / `aspect-[16/10]`" if use_tailwind else ("`aspect-ratio: 3 / 4` / `4 / 3`" if primary_v in ("ecommerce", "fashion") else "`aspect-ratio: 4 / 3` / `16 / 10`"))
    )

    uses_framer = "framer" in intent.motion_engine and intent.motion_tier != "none"
    if intent.stack:
        stack_block = (
            f"- **Target Implementation Stack**: Build with **{intent.stack}**.\n"
            f"- **Motion Engine**: Integrate **{motion_libs_str}** with a global `prefers-reduced-motion: reduce` guard"
            + (" and `<MotionConfig reducedMotion=\"user\">`." if uses_framer else " that disables smooth-scroll hijacking and collapses transforms to clean opacity fades.")
        )
    else:
        stack_block = (
            f"- **Target Implementation Stack**: Stack-agnostic — implement cleanly in the user's chosen frontend framework (e.g., React/Next.js, Astro, SvelteKit, or semantic HTML/CSS/JS) preserving the exact `:root` token contract, grid geometry, and easing curves above.\n"
            f"- **Motion Engine**: Wire **{motion_libs_str}** with a mandatory `prefers-reduced-motion: reduce` guard."
        )

    typo_line = (
        f"Single-family editorial system using `{disp_font}` across display and body copy (differentiated strictly by scale, weight, and tracking), paired with `{mono_font}` for technical indices, captions, and metadata."
        if disp_font == body_font
        else f"Display stack `{disp_font}` paired with `{body_font}` for readable body copy and `{mono_font}` for technical indices, captions, and metadata."
    )

    hero_section_md = _build_hero_choreography_spec(
        intent=intent,
        bg_hex=bg_hex,
        ink_hex=ink_hex,
        border_hex=border_hex,
        focus_ring=focus_ring,
        reveal_bezier=reveal_bezier,
        bezier_tuple=bezier_tuple,
    )
    motion_section_md = _build_motion_engine_spec(
        intent=intent,
        vp_span=vp_span,
        focus_ring=focus_ring,
        surface_hex=surface_hex,
        border_hex=border_hex,
        primary_bezier=primary_bezier,
        reveal_bezier=reveal_bezier,
        bezier_tuple=bezier_tuple,
        motion_libs_str=motion_libs_str,
    )

    default_nav_anim = (
        f"Opening animates via `<AnimatePresence>` curtain/fade (`0.3s {reveal_bezier}`)"
        if uses_framer
        else (
            "Opening toggles cleanly (`<= 160ms` opacity fade, zero slide sweep)"
            if intent.motion_tier == "none"
            else f"Opening animates via a crisp curtain/fade transition (`0.3s {reveal_bezier}`)"
        )
    )
    nav_chrome_spec = {
        "tectonic-architectural-grid": (
            f"Transparent fixed optical header (`mix-blend-mode: difference`, `color: #ffffff`) on desktop (over full-bleed plates add a subtle calibrated top gradient scrim `rgba(0,0,0,0.32) -> transparent` across the first `22%` of the hero stage for legible contrast; subpages invert crisply against `{bg_hex}`) + accessible full-screen/slide-over menu drawer on mobile (`<= 768px`). Opening animates a crisp curtain (`0.28s {reveal_bezier}`), traps focus, and closes reliably via `Escape`, close button, or backdrop click."
        ),
        "floating-dock-gallery": (
            f"Minimal optical top brand mark + centered floating bottom pill navigation dock (`padding-bottom: env(safe-area-inset-bottom)`) paired with an accessible mobile menu drawer that traps focus and closes via `Escape` or backdrop click."
        ),
        "spatial-webgl-cockpit": (
            f"Fixed `pointer-events: none` telemetry top HUD bar with `pointer-events: auto` brand/nav triggers + accessible mobile command drawer (`0.28s {reveal_bezier}`, focus-trapped, `Escape` close)."
        ),
    }.get(
        intent.layout_archetype,
        f"Fixed single-row top bar (`height: 64px`) with desktop inline links + accessible mobile/slide-over menu drawer. {default_nav_anim}, traps focus, locks background scroll, and closes reliably via `Escape`, close button, or backdrop click.",
    )

    interactive_controls_spec = (
        f"Implement keyboard-accessible filter pills, tabs, and view switchers (`ArrowLeft`/`ArrowRight`/`Enter`) with a shared-element `layoutId` active indicator (`{focus_ring}`) and smooth `<AnimatePresence mode=\"wait\">` panel swaps — zero jarring full-page reflows."
        if uses_framer
        else f"Implement keyboard-accessible filter pills and tabs (`ArrowLeft`/`ArrowRight`/`Enter`) with a crisp animated underline/pill indicator (`{focus_ring}`) and zero jarring full-page reflows."
    )

    vertical_display = ", ".join(VERTICAL_LABELS.get(v, v.replace("-", " ").title()) for v in intent.verticals[:2])
    hero_display = intent.hero_archetype.replace("-", " ").title().replace("Webgl", "WebGL")
    layout_display = intent.layout_archetype.replace("-", " ").title().replace("Webgl", "WebGL").replace("Saas", "SaaS")
    wireframe_block = _build_vertical_wireframe(
        intent, bg_hex, ink_hex, surface_hex, container_max, grid_gap
    )

    hero_sec5_heading = {
        "none": "## 5. Dynamic Hero Choreography (`0ms` Immediate Static Paint)",
        "refined": "## 5. Dynamic Hero Choreography (`0ms → 950ms` & Refined Scroll Transition)",
    }.get(intent.motion_tier, "## 5. Dynamic Hero Choreography (`0ms → 1200ms` & Scroll-Linked Exit)")

    brief_sentinel = "__USER_BRIEF_SENTINEL__"
    raw_fenced = f"""# Master Zero-Shot Frontend Generation Prompt

> **User Brief**: {brief_sentinel}
> **Synthesized Design Archetype**: {polarity_label} · {vertical_display} · {hero_display} · {layout_display}

## 1. Visual Persona, Creative Invention & Anti-AI-Slop Mandates
- **Original Brand Invention (Zero Cloning)**: Invent a memorable, cohesive original brand name, positioning statement, and authentic domain-specific copy tailored strictly to `{brief_sentinel}`. Synthesize spatial rhythm, token math, and motion physics from this contract — NEVER clone any existing site, copy third-party brand names, or use Latin placeholder text.
- **Signature Interactive Centerpiece**: {centerpiece_spec}
- **Authentic Domain Data Schema**: {domain_data_spec}
- **Anti-AI-Slop Mandates**:
  - **Zero generic SaaS clichés**: No purple-blue hero gradients, no soft floating 3-column feature cards with drop shadows, no generic stock icons, and no unmotivated glassmorphism blobs.
  - **Chromatic Discipline**: Enforce strict `{polarity_label.lower()}` polarity (`{bg_hex}` primary canvas, `{ink_hex}` primary ink, `{surface_hex}` elevated surface, `{accent_hex}` interactive accent — {accent_note}, `{focus_ring}` high-contrast focus ring) with `1px solid {border_hex}` structural hairlines instead of heavy box-shadows.
  - {rhythm_line}{playbook_section}

## 2. Harmonized Design Token Contract (`:root`)
```css
:root {{
{root_vars_block}
}}
```
- **Semantic Color Contract (WCAG 2.1 Verified)**:
  - Primary Canvas Substrate: `{bg_hex}`
  - Elevated Surface / Secondary Panel: `{surface_hex}` (visible lift vs canvas)
  - Primary Typography Ink: `{ink_hex}` (`{wcag_contrast(ink_hex, bg_hex):.2f}:1` vs canvas, `{wcag_contrast(ink_hex, surface_hex):.2f}:1` vs surface — WCAG AA/AAA)
  - Secondary / Muted Copy: `{muted_hex}` (`{wcag_contrast(muted_hex, bg_hex):.2f}:1` vs canvas, `{wcag_contrast(muted_hex, surface_hex):.2f}:1` vs surface — WCAG AA)
  - Interactive Accent: `{accent_hex}` (`{wcag_contrast(accent_hex, bg_hex):.2f}:1` vs canvas)
  - Focus Ring & Progress Indicator: `{focus_ring}` (`{wcag_contrast(focus_ring, bg_hex):.2f}:1` vs canvas)
  - Structural Hairline Border: `{border_hex}`
- **Corner Radius Scale**: {radii_doc} — keep radii {radius_character} and strictly consistent across cards, buttons, and media frames.

## 3. Typography & Editorial Hierarchy Contract
- **Font Pairing**: {typo_line} Load all declared Google Fonts cleanly via `next/font/google` (or `<link>` with `display=swap`) so zero system fallback fonts render.
- **Type Scale & Rhythm**:
  - **Hero Display (`H1`)**: {h1_contract}
  - **Section Heading (`H2`)**: {h2_contract}
  - **Card / Sub-Section Heading (`H3`)**: {h3_contract}
  - **Body Copy (`p`)**: {body_contract}
  - **Index / Metadata (`mono` / `label`)**: `0.75rem`–`0.8125rem`, uppercase or `font-variant-numeric: tabular-nums`, `0.06em` tracking, `{muted_hex}`.

## 4. Spatial Architecture, Viewport Geometry & Responsive Reflow (`1440px` → `390px`)
- **Layout Archetype**: `{intent.layout_archetype}` (`{layout_display}`).
- **Desktop (`1440×900`)**: `max-width: {container_max}`, lateral padding `{grid_pad}`, modular 12-column CSS Grid with `gap: {grid_gap}` and explicit media aspect-ratio locks ({aspect_spec}).
- **Mobile (`390×844`)**: Single-column fluid stack, `16px`–`20px` lateral padding, touch targets `>= 44×44px`, safe-area inset awareness (`env(safe-area-inset-bottom)`), and zero horizontal overflow (`scrollWidth <= innerWidth`).

### Structural Layout Schematic (Desktop `1440px` & Mobile `390px`)
```
{wireframe_block}
```

{hero_sec5_heading}
{hero_section_md}

## 6. Motion Physics, Scroll Choreography & Engine Contract
{motion_section_md}

## 7. Interactive Micro-Physics & Component States
- **Navigation Chrome & Drawer**: {nav_chrome_spec}
- **Measured Hover Physics**:
{chr(10).join(hover_specs)}
- **Interactive Controls & Shared-Element State**: {interactive_controls_spec}

## 8. Multi-Page Route Architecture & Transitions
- **Navigation Transition Pattern**: `{nav_transition}` — preserve the global header/footer shell and `:root` design tokens across routes with smooth `220ms–320ms` transitions.
- **Core Routes to Scaffold**:
{routes_md}

## 9. Technical Deliverables, Performance & Verification Checklist
{stack_block}
- **Performance & Accessibility**: Lazy-load below-the-fold media with explicit aspect ratios ({aspect_spec}) to prevent CLS, keep all interactive elements keyboard-focusable with visible `{focus_ring}` focus rings (`>= 3:1` contrast), and animate strictly compositor-only properties (`transform`, `opacity`, `clip-path`).
- **Verification Checklist**: Confirm `1440×900` desktop and `390×844` mobile layouts have zero console errors, zero broken images, zero horizontal overflow, hero + primary CTA visible above the fold within `1400ms`, working interactive controls + nav drawer (`Escape` close), clean `prefers-reduced-motion: reduce` fallback, and exact adherence to the `:root` palette and webfont contract above."""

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
        f"\n> **Reference Match Confidence**: Moderate (`top_score={primary['match_score']:.2f} < 1.25`) — use references for structural rhythm and spatial math while inventing brand mood directly from the user brief."
        if float(primary.get("match_score") or 0.0) < 1.25
        else ""
    )

    full_markdown = f"""# Composed UI Generation Prompt

> **User Brief**: {intent.raw_brief}  
> **Parsed Intent**: polarity=`{intent.polarity or 'auto'}`, motion=`{intent.motion_level}` (`tier={intent.motion_tier}`, `engine={intent.motion_engine}`), hero=`{intent.hero_archetype}`, layout=`{intent.layout_archetype}`, verticals=`{', '.join(intent.verticals)}`, stack=`{intent.stack or 'stack-agnostic'}`  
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
    Comprehensive deterministic Part A quality gate aligned with rubric_9_5.md:
    - All 9 sections, >= 120 lines, valid :root CSS syntax, cubic-bezier(), 1440px/390px specs
    - Strict polarity luma match
    - Strict WCAG 2.1 contrast checks (ink >= 4.5:1, muted >= 4.5:1 on bg & surface, accent & focus_ring >= 3.0:1)
    - Surface & hairline border visible separation
    - Ascending valid CSS radii (--radius-sm <= --radius-md, zero "(pill)" in :root), container <= 1440px
    - Font hygiene (zero emoji/icon fonts, zero quoted CSS generic keywords)
    - Dynamic Hero timeline + Framer Motion physics specificity when motion_engine uses Framer Motion
    - Motion-tier consistency (zero parallax/kinetic sweeps when motion_level == "minimal" or motion_tier == "none")
    - Stack consistency (zero Tailwind utilities in stack-agnostic prompts; zero raw error accents unless requested)
    - Signature Interactive Centerpiece present, zero generic AI-slop, zero leaked reference brand/domain tokens
    - All cited reference desktop/mobile WebP filmstrips exist on disk
    """
    issues: List[str] = []
    fenced = result.get("fenced_prompt") or ""
    intent = result.get("intent") or {}
    refs = result.get("references") or []
    user_brief = intent.get("raw_brief") or result.get("brief") or ""

    lines = fenced.splitlines()
    if len(lines) < 120:
        issues.append(f"Composed prompt too short ({len(lines)} lines < 120)")

    required_headings = [
        "## 1. Visual Persona",
        "## 2. Harmonized Design Token Contract",
        "## 3. Typography & Editorial Hierarchy Contract",
        "## 4. Spatial Architecture",
        "## 5. Dynamic Hero Choreography",
        "## 6. Motion Physics",
        "## 7. Interactive Micro-Physics",
        "## 8. Multi-Page Route Architecture",
        "## 9. Technical Deliverables",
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
    if "prefers-reduced-motion" not in fenced:
        issues.append("Missing prefers-reduced-motion accessibility guard")
    if "transform" not in fenced or "opacity" not in fenced or "clip-path" not in fenced:
        issues.append("Missing compositor-only animation rule (transform, opacity, clip-path)")
    if "Signature Interactive Centerpiece" not in fenced:
        issues.append("Missing Signature Interactive Centerpiece originality directive")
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
    acc_val = _root_val("--accent-primary")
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
    if surf_val and ink_val and wcag_contrast(ink_val, surf_val) < 4.5:
        issues.append(f"WCAG AA failure: --ink-primary {ink_val} on surface {surf_val} = {wcag_contrast(ink_val, surf_val)}:1 (<4.5:1)")
    if bg_val and muted_val and wcag_contrast(muted_val, bg_val) < 4.5:
        issues.append(f"WCAG AA failure: --ink-muted {muted_val} on {bg_val} = {wcag_contrast(muted_val, bg_val)}:1 (<4.5:1)")
    if surf_val and muted_val and wcag_contrast(muted_val, surf_val) < 4.5:
        issues.append(f"WCAG AA failure: --ink-muted {muted_val} on surface {surf_val} = {wcag_contrast(muted_val, surf_val)}:1 (<4.5:1)")
    if bg_val and acc_val and wcag_contrast(acc_val, bg_val) < 3.0:
        issues.append(f"WCAG non-text failure: --accent-primary {acc_val} on {bg_val} = {wcag_contrast(acc_val, bg_val)}:1 (<3.0:1)")
    if bg_val and focus_val and wcag_contrast(focus_val, bg_val) < 3.0:
        issues.append(f"WCAG non-text failure: --focus-ring {focus_val} on {bg_val} = {wcag_contrast(focus_val, bg_val)}:1 (<3.0:1)")
    if bg_val and surf_val and abs(hex_luma(surf_val) - hex_luma(bg_val)) < 8.0:
        issues.append(f"Invisible surface lift: --surface-elevated ({surf_val}) too close to --canvas-bg ({bg_val})")
    bord_val = _root_val("--hairline-border")
    if bg_val and bord_val and abs(hex_luma(bord_val) - hex_luma(bg_val)) < 18.0:
        issues.append(f"Invisible hairline border: --hairline-border ({bord_val}) too close to --canvas-bg ({bg_val})")

    # Error/default accent leak check
    if acc_val and acc_val.lower() in NOISY_RAW_ACCENTS:
        if not re.search(r"\b(?:pure\s+red|primary\s+red|bright\s+red|electric\s+blue)\b", user_brief, re.I):
            issues.append(f"Noisy raw browser/error accent leaked into --accent-primary: {acc_val}")

    # Validate font tokens (no emoji/symbol fonts, no quoted CSS generic families)
    for ftok in ("--font-display", "--font-body", "--font-mono"):
        fval = _root_val(ftok) or ""
        if any(bad in fval.lower() for bad in BANNED_FONT_SUBSTRINGS):
            issues.append(f"Banned emoji/icon font in {ftok}: {fval}")
        for gen in CSS_GENERIC_FAMILIES:
            if f"'{gen}'" in fval.lower() or f'"{gen}"' in fval.lower():
                issues.append(f"Quoted CSS generic keyword '{gen}' in {ftok}: {fval}")

    if r_sm_val and r_md_val:
        if "(" in r_sm_val or "(" in r_md_val or "var(" in r_sm_val or "var(" in r_md_val:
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

    # Motion & Framer Motion specificity gates (Part A A2 & A0.6)
    low_fenced = fenced.lower()
    m_level = intent.get("motion_level", "medium")
    m_tier = intent.get("motion_tier", "expressive" if m_level != "minimal" else "refined")
    m_engine = intent.get("motion_engine", "framer-motion")

    if m_level == "minimal" or m_tier == "none":
        if "±5% vertical travel" in low_fenced or "full-bleed kinetic visual moments" in low_fenced:
            issues.append("Minimal-motion brief contains contradictory parallax/kinetic directives")
    if m_tier != "none":
        if "0ms–" not in fenced and "0ms-" not in fenced:
            issues.append("Missing staged hero entry timeline (0ms–1200ms) for non-static brief")
    if "framer" in m_engine and m_tier != "none":
        for fm_tok in ("MotionConfig", "useReducedMotion", "stiffness", "damping", "once: true", "AnimatePresence", "layoutId"):
            if fm_tok not in fenced:
                issues.append(f"Missing required Framer Motion primitive '{fm_tok}' for engine={m_engine}")
        if m_tier in ("expressive", "cinematic"):
            if "useScroll" not in fenced or "useTransform" not in fenced:
                issues.append(f"Missing scroll-linked Framer Motion hooks (useScroll/useTransform) for tier={m_tier}")
    else:
        for fm_leak in ("MotionConfig", "useReducedMotion", "useMotionValue", "useScroll", "AnimatePresence", "layoutId"):
            if fm_leak in fenced:
                issues.append(f"Framer Motion primitive '{fm_leak}' leaked into non-Framer/static prompt (engine={m_engine}, tier={m_tier})")

    if m_engine in ("css-scroll", "css-minimal") or m_tier == "none":
        for gsap_leak in ("gsap", "scrolltrigger"):
            if re.search(rf"\b{gsap_leak}\b", fenced, re.I) and not re.search(rf"\b{gsap_leak}\b", user_brief, re.I):
                issues.append(f"GSAP/ScrollTrigger token '{gsap_leak}' leaked into {m_engine} prompt")

    if intent.get("hero_archetype") == "full-bleed-optical-frame" and m_tier != "none" and "scrim" not in low_fenced:
        issues.append("Missing top gradient scrim for mix-blend-mode: difference optical header over full-bleed plates")

    # Stack consistency check: no Tailwind arbitrary utilities in stack-agnostic prompts
    stack_str = (intent.get("stack") or "").lower()
    if "tailwind" not in stack_str and re.search(r"\baspect-\[\d+/\d+\]", fenced):
        issues.append("Tailwind utility class leaked into stack-agnostic prompt")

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
