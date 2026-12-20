"""v4 Octavo-Native Transparent Animated SVG Engine (Light + Dark Pairs).

Uses Octavo's EXACT built-in `book.css` palette variables so every diagram feels
100% native to the book on BOTH light and dark site themes (via Octavo's
automatic `.light-only` / `.dark-only` switching — immune to OS theme mismatch!):

Light (`book.css` :root):
  --bg: #ffffff  --bg-soft: #f5f6f8  --text: #1d2330  --text-soft: #5b6475  --border: #e1e4ea
  --note: #2456c9  --tip: #1a7f4b  --warning: #b06a00  --important: #7a3fc4  --caution: #c0362c

Dark (`book.css` [data-theme="dark"]):
  --bg: #14171d  --bg-soft: #1d2129  --text: #e4e7ee  --text-soft: #9aa3b5  --border: #2c323d
  --note: #7ea6ff  --tip: #56c98b  --warning: #e0a13a  --important: #b48cf2  --caution: #f0786c

Features:
- 100% transparent outer canvas (zero sticker border box clashes)
- Smooth translucent pastel card surfaces tailored to each theme
- Large, effortlessly readable typography (20.5px title, 14px card titles, 11.4px body)
- Semantic vector icons, cylinder() shapes, blinking LEDs, timeline_bar(), animateMotion dots
- Full prefers-reduced-motion: reduce support
"""
from __future__ import annotations
import html
import os
import xml.etree.ElementTree as ET

CSS = """
    .flow { stroke-dasharray: 6 6; animation: dash-flow 1.8s linear infinite; }
    .flow-slow { stroke-dasharray: 6 6; animation: dash-flow 2.6s linear infinite; }
    .flow-rev { stroke-dasharray: 6 6; animation: dash-flow-rev 2.0s linear infinite; }
    .pulse { animation: pulse-soft 3.0s ease-in-out infinite; }
    .pulse-delay { animation: pulse-soft 3.0s ease-in-out 1.5s infinite; }
    .led-blink { animation: led-glow 2.2s ease-in-out infinite; }
    .led-blink-delay { animation: led-glow 2.2s ease-in-out 1.1s infinite; }
    @keyframes dash-flow { to { stroke-dashoffset: -24; } }
    @keyframes dash-flow-rev { to { stroke-dashoffset: 24; } }
    @keyframes pulse-soft { 0%, 100% { opacity: 1; } 50% { opacity: 0.86; } }
    @keyframes led-glow { 0%, 100% { opacity: 1; } 50% { opacity: 0.32; } }
    @media (prefers-reduced-motion: reduce) {
      .flow, .flow-slow, .flow-rev, .pulse, .pulse-delay, .led-blink, .led-blink-delay { animation: none; }
      .packet-dot, .packet-halo { display: none; }
    }
"""

FONT_SANS = "'Atkinson Hyperlegible Next', system-ui, -apple-system, 'Segoe UI', sans-serif"
FONT_MONO = "'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace"

# Exact Octavo `book.css` hues + silky pastel card tints
# Tuple: (accent_stroke_and_title, tint_fill, tint_opacity, pill_text)
PALETTES = {
    "light": {
        "title": "#1d2330",
        "sub": "#5b6475",
        "body": "#1d2330",
        "muted": "#5b6475",
        "frame": "#e1e4ea",
        "soft_bg": "#f5f6f8",
        "group_op": "0.55",
        "pill_text": "#ffffff",
        "blue":   ("#3b6fd4", "#e8f0fe", "0.85", "#ffffff"),
        "green":  ("#25855a", "#e6f5ed", "0.85", "#ffffff"),
        "teal":   ("#1d8a86", "#e4f4f3", "0.85", "#ffffff"),
        "purple": ("#7a4ec4", "#efeaf9", "0.85", "#ffffff"),
        "amber":  ("#b87514", "#fcf2e1", "0.85", "#ffffff"),
        "rose":   ("#c04a42", "#fbeaea", "0.85", "#ffffff"),
        "orange": ("#c46233", "#fceee6", "0.85", "#ffffff"),
        "slate":  ("#5b6475", "#f5f6f8", "0.90", "#ffffff"),
    },
    "dark": {
        "title": "#e4e7ee",
        "sub": "#9aa3b5",
        "body": "#e4e7ee",
        "muted": "#9aa3b5",
        "frame": "#2c323d",
        "soft_bg": "#1d2129",
        "group_op": "0.60",
        "pill_text": "#14171d",
        "blue":   ("#7ea6ff", "#7ea6ff", "0.14", "#14171d"),
        "green":  ("#56c98b", "#56c98b", "0.13", "#14171d"),
        "teal":   ("#4ecdc4", "#4ecdc4", "0.13", "#14171d"),
        "purple": ("#b48cf2", "#b48cf2", "0.14", "#14171d"),
        "amber":  ("#e0a13a", "#e0a13a", "0.14", "#14171d"),
        "rose":   ("#f0786c", "#f0786c", "0.14", "#14171d"),
        "orange": ("#eb8d5e", "#eb8d5e", "0.14", "#14171d"),
        "slate":  ("#9aa3b5", "#9aa3b5", "0.10", "#14171d"),
    },
}

ICONS = {
    "server": (
        '<rect x="3" y="3" width="18" height="6" rx="1.5"/>'
        '<rect x="3" y="13" width="18" height="6" rx="1.5"/>'
        '<circle cx="7" cy="6" r="1" fill="currentColor" stroke="none"/>'
        '<circle cx="7" cy="16" r="1" fill="currentColor" stroke="none"/>'
        '<line x1="11" y1="6" x2="17" y2="6"/><line x1="11" y1="16" x2="17" y2="16"/>'
    ),
    "db": (
        '<ellipse cx="12" cy="5.5" rx="7.5" ry="2.8"/>'
        '<path d="M4.5 5.5v13c0 1.55 3.36 2.8 7.5 2.8s7.5-1.25 7.5-2.8v-13"/>'
        '<path d="M4.5 12c0 1.55 3.36 2.8 7.5 2.8s7.5-1.25 7.5-2.8"/>'
    ),
    "cube": (
        '<path d="M12 2.5L20 7v10l-8 4.5L4 17V7l8-4.5z"/>'
        '<path d="M12 12l8-5M12 12v9.5M12 12L4 7"/>'
    ),
    "shield": (
        '<path d="M12 2.5l7.5 3v6c0 5-3.2 8.8-7.5 10-4.3-1.2-7.5-5-7.5-10v-6l7.5-3z"/>'
        '<path d="M9 12l2 2 4-4"/>'
    ),
    "git": (
        '<circle cx="6" cy="6" r="2.2"/><circle cx="18" cy="6" r="2.2"/><circle cx="12" cy="18" r="2.2"/>'
        '<path d="M6 8.2v3a3 3 0 003 3h6a3 3 0 003-3v-3M12 14.2v1.6"/>'
    ),
    "gear": (
        '<circle cx="12" cy="12" r="3.2"/>'
        '<path d="M12 2.8v2.4M12 18.8v2.4M2.8 12h2.4M18.8 12h2.4M5.5 5.5l1.7 1.7M16.8 16.8l1.7 1.7M18.5 5.5l-1.7 1.7M7.2 16.8l-1.7 1.7"/>'
    ),
    "network": (
        '<circle cx="12" cy="5" r="2.2"/><circle cx="5.5" cy="18" r="2.2"/><circle cx="18.5" cy="18" r="2.2"/>'
        '<path d="M10.7 6.8L6.7 16M13.3 6.8L17.3 16M7.7 18h8.6"/>'
    ),
    "bolt": '<path d="M13 2.5L4.5 13.5H11l-1 8 9.5-11H13l0-8z"/>',
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3.5 2"/>',
    "layers": (
        '<path d="M12 3L3.5 7.5 12 12l8.5-4.5L12 3z"/>'
        '<path d="M3.5 12L12 16.5l8.5-4.5M3.5 16.5L12 21l8.5-4.5"/>'
    ),
    "check": '<circle cx="12" cy="12" r="8.5"/><path d="M8.5 12.2l2.3 2.3 4.8-4.8"/>',
    "cpu": (
        '<rect x="6" y="6" width="12" height="12" rx="1.8"/>'
        '<rect x="9.5" y="9.5" width="5" height="5" rx="0.5"/>'
        '<path d="M9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3"/>'
    ),
    "sync": (
        '<path d="M19.5 11a7.5 7.5 0 00-13.2-4.8L4.5 8M4.5 3.5V8H9"/>'
        '<path d="M4.5 13a7.5 7.5 0 0013.2 4.8l1.8-1.8M19.5 20.5V16H15"/>'
    ),
    "dns": (
        '<circle cx="12" cy="12" r="8.5"/>'
        '<ellipse cx="12" cy="12" rx="3.8" ry="8.5"/>'
        '<line x1="3.8" y1="9.2" x2="20.2" y2="9.2"/><line x1="3.8" y1="14.8" x2="20.2" y2="14.8"/>'
    ),
}


def esc(s: str) -> str:
    return html.escape(str(s), quote=True)


def make_defs(pal: dict) -> str:
    lines = []
    for cname in ("blue", "green", "teal", "purple", "amber", "rose", "orange", "slate"):
        accent, fill, op, _ = pal[cname]
        op_f = float(op)
        op_top = min(1.0, op_f + 0.06)
        op_bot = max(0.05, op_f - 0.04)
        lines.append(
            f'    <linearGradient id="cg-{cname}" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0%" stop-color="{fill}" stop-opacity="{op_top:.2f}"/>'
            f'<stop offset="100%" stop-color="{fill}" stop-opacity="{op_bot:.2f}"/></linearGradient>'
        )
        lines.append(
            f'    <marker id="arr-{cname}" viewBox="0 0 10 10" refX="8.5" refY="5" '
            f'markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">'
            f'<path d="M 0 1 L 10 5 L 0 9 z" fill="{accent}"/></marker>'
        )
    return "  <defs>\n" + "\n".join(lines) + "\n  </defs>"


def render_svg(width, height, title, subtitle, aria_label, body_fn, theme, footer=None):
    pal = PALETTES[theme]
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="{esc(aria_label)}" color-scheme="{theme}">',
        f"  <style>{CSS}</style>",
        make_defs(pal),
        # 100% transparent outer canvas with delicate Octavo border hairline
        f'  <rect x="6" y="6" width="{width - 12}" height="{height - 12}" rx="14" fill="none" stroke="{pal["frame"]}" stroke-opacity="0.72" stroke-width="1"/>',
        f'  <text x="{width / 2:.1f}" y="35" text-anchor="middle" font-family="{FONT_SANS}" font-size="20.5" font-weight="700" letter-spacing="-0.015em" fill="{pal["title"]}">{esc(title)}</text>',
        f'  <text x="{width / 2:.1f}" y="56" text-anchor="middle" font-family="{FONT_SANS}" font-size="13.0" fill="{pal["sub"]}">{esc(subtitle)}</text>',
    ]
    parts.extend(body_fn(pal))
    if footer:
        fy = height - 42
        parts.append(f'  <rect x="24" y="{fy}" width="{width - 48}" height="28" rx="7" fill="{pal["soft_bg"]}" stroke="{pal["frame"]}" stroke-width="1"/>')
        parts.append(f'  <text x="{width / 2:.1f}" y="{fy + 18.5}" text-anchor="middle" font-family="{FONT_SANS}" font-size="11.8" fill="{pal["muted"]}">{esc(footer)}</text>')
    parts.append("</svg>\n")
    svg = "\n".join(parts)
    ET.fromstring(svg)
    return svg


def icon_badge(pal, x, y, size, icon_name, color="blue"):
    accent, _, _, _ = pal[color]
    body = ICONS[icon_name]
    s = size * 0.62 / 24.0
    ix = x + size * 0.19
    iy = y + size * 0.19
    return (
        f'    <rect x="{x:.1f}" y="{y:.1f}" width="{size:.1f}" height="{size:.1f}" rx="8" '
        f'fill="{accent}" fill-opacity="0.14" stroke="{accent}" stroke-opacity="0.45" stroke-width="0.9"/>\n'
        f'    <g transform="translate({ix:.1f},{iy:.1f}) scale({s:.4f})" fill="none" stroke="{accent}" '
        f'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" color="{accent}">{body}</g>'
    )


def card(pal, x, y, w, h, title, lines=(), color="blue", icon=None, rx=11, pulse=False, title_size=14.0, line_size=11.4, mono=True, badge=None, led=False):
    accent, fill, op, ptext = pal[color]
    cls = ' class="pulse"' if pulse is True else (' class="pulse-delay"' if pulse == "delay" else "")
    out = [
        f'  <g{cls}>',
        f'    <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="url(#cg-{color})" stroke="{accent}" stroke-opacity="0.68" stroke-width="1.4"/>',
        f'    <rect x="{x + 1.5}" y="{y + 1.5}" width="{w - 3}" height="3.2" rx="1.6" fill="{accent}" fill-opacity="0.82"/>',
    ]
    if icon:
        isz = min(30, h - 22)
        out.append(icon_badge(pal, x + 10, y + 14, isz, icon, color))
        tx = x + 10 + isz + 9
        anchor = "start"
    else:
        tx = x + w / 2
        anchor = "middle"
    nlines = len(lines)
    if nlines == 0:
        out.append(f'    <text x="{tx:.1f}" y="{y + h / 2 + 5:.1f}" text-anchor="{anchor}" font-family="{FONT_SANS}" font-size="{title_size}" font-weight="700" fill="{accent}">{esc(title)}</text>')
    else:
        ty = y + 29 if icon else y + (h - (title_size + 4 + nlines * (line_size + 4.5))) / 2 + title_size
        out.append(f'    <text x="{tx:.1f}" y="{ty:.1f}" text-anchor="{anchor}" font-family="{FONT_SANS}" font-size="{title_size}" font-weight="700" fill="{accent}">{esc(title)}</text>')
        fam = FONT_MONO if mono else FONT_SANS
        lx = tx if icon else x + w / 2
        for i, ln in enumerate(lines):
            ly = ty + 18 + i * (line_size + 5.0)
            out.append(f'    <text x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}" font-family="{fam}" font-size="{line_size}" fill="{pal["body"]}">{esc(ln)}</text>')
    if led:
        lcls = "led-blink" if led is True else "led-blink-delay"
        out.append(f'    <circle cx="{x + w - 14}" cy="{y + 16}" r="3.6" fill="{accent}" class="{lcls}"/>')
    if badge:
        bw = max(48, len(badge) * 7.2 + 16)
        out.append(f'    <rect x="{x + w - bw - 10:.1f}" y="{y - 9.5}" width="{bw:.1f}" height="19" rx="9.5" fill="{accent}"/>')
        out.append(f'    <text x="{x + w - bw / 2 - 10:.1f}" y="{y + 3.5}" text-anchor="middle" font-family="{FONT_SANS}" font-size="9.2" font-weight="700" letter-spacing="0.04em" fill="{ptext}">{esc(badge)}</text>')
    out.append("  </g>")
    return "\n".join(out)


def cylinder(pal, x, y, w, h, title, lines=(), color="teal"):
    accent, fill, op, _ = pal[color]
    ry = 11
    cx = x + w / 2
    out = [
        f'  <g>',
        f'    <path d="M {x} {y + ry} V {y + h - ry} A {w / 2:.1f} {ry} 0 0 0 {x + w} {y + h - ry} V {y + ry} Z" fill="url(#cg-{color})" stroke="{accent}" stroke-opacity="0.72" stroke-width="1.45"/>',
        f'    <ellipse cx="{cx:.1f}" cy="{y + ry}" rx="{w / 2:.1f}" ry="{ry}" fill="{accent}" fill-opacity="0.22" stroke="{accent}" stroke-opacity="0.72" stroke-width="1.45"/>',
        f'    <text x="{cx:.1f}" y="{y + ry + 28}" text-anchor="middle" font-family="{FONT_SANS}" font-size="15.0" font-weight="700" fill="{accent}">{esc(title)}</text>',
    ]
    for i, ln in enumerate(lines):
        out.append(f'    <text x="{cx:.1f}" y="{y + ry + 48 + i * 16}" text-anchor="middle" font-family="{FONT_MONO}" font-size="11.2" fill="{pal["body"]}">{esc(ln)}</text>')
    out.append("  </g>")
    return "\n".join(out)


def group_box(pal, x, y, w, h, label, color="slate", rx=12, dashed=True):
    accent, _, _, ptext = pal[color]
    dash = ' stroke-dasharray="6 4"' if dashed else ""
    lw = max(84, len(label) * 7.2 + 26)
    return (
        f'  <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{pal["soft_bg"]}" fill-opacity="{pal["group_op"]}" '
        f'stroke="{accent}" stroke-opacity="0.55" stroke-width="1.25"{dash}/>\n'
        f'  <rect x="{x + 14}" y="{y - 12}" width="{lw:.1f}" height="24" rx="12" fill="{accent}"/>\n'
        f'  <text x="{x + 25}" y="{y + 4.5}" font-family="{FONT_SANS}" font-size="11.8" font-weight="700" fill="{ptext}">{esc(label)}</text>'
    )


def arrow(pal, d, color="blue", flow="flow", width=1.9, start_marker=False, end_marker=True, label=None, lx=None, ly=None, anchor="middle", dot=False, dot_dur="2.4s"):
    accent, _, _, ptext = pal[color]
    cls = f' class="{flow}"' if flow else ""
    sm = f' marker-start="url(#arr-{color})"' if start_marker else ""
    em = f' marker-end="url(#arr-{color})"' if end_marker else ""
    out = [f'  <path d="{d}" fill="none" stroke="{accent}" stroke-opacity="0.90" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"{cls}{sm}{em}/>']
    if dot:
        out.append(
            f'  <circle r="6.2" fill="{accent}" fill-opacity="0.22" class="packet-halo">'
            f'<animateMotion dur="{dot_dur}" repeatCount="indefinite" path="{d}"/></circle>'
        )
        out.append(
            f'  <circle r="3.2" fill="{accent}" class="packet-dot">'
            f'<animateMotion dur="{dot_dur}" repeatCount="indefinite" path="{d}"/></circle>'
        )
    if label and lx is not None and ly is not None:
        lw = max(48, len(label) * 7.2 + 18)
        rx = lx - lw / 2 if anchor == "middle" else (lx - 5 if anchor == "start" else lx - lw + 5)
        out.append(f'  <rect x="{rx:.1f}" y="{ly - 13.5:.1f}" width="{lw:.1f}" height="19.5" rx="9.75" fill="{accent}"/>')
        out.append(f'  <text x="{lx:.1f}" y="{ly + 0.5:.1f}" text-anchor="{anchor}" font-family="{FONT_MONO}" font-size="11.0" font-weight="700" fill="{ptext}">{esc(label)}</text>')
    return "\n".join(out)


def timeline_bar(pal, x, y, w, h, label, color="blue", rx=5, pulse=False):
    accent, fill, op, _ = pal[color]
    cls = ' class="pulse"' if pulse else ""
    return (
        f'  <g{cls}><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" fill-opacity="{op}" stroke="{accent}" stroke-opacity="0.82" stroke-width="1.4"/>'
        f'<text x="{x + w / 2:.1f}" y="{y + h / 2 + 4.0:.1f}" text-anchor="middle" font-family="{FONT_SANS}" font-size="11.2" font-weight="700" fill="{accent}">{esc(label)}</text></g>'
    )


def write_pair(out_dir, stem, width, height, title, subtitle, aria_label, body_fn, footer=None):
    os.makedirs(out_dir, exist_ok=True)
    for theme, suffix in (("light", ""), ("dark", "-dark")):
        svg = render_svg(width, height, title, subtitle, aria_label, body_fn, theme, footer)
        with open(os.path.join(out_dir, f"{stem}{suffix}.svg"), "w", encoding="utf-8") as f:
            f.write(svg)
    return os.path.join(out_dir, f"{stem}.svg")
