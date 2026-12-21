"""Reusable UI components combining f4decomp Desk, Pi Hub telemetry, and GOG Library shelves.

Every helper escapes dynamic text and emits zero inline styles or inline scripts so strict CSP holds.
"""
from __future__ import annotations

import datetime
import html
from typing import Any


def esc(s: Any) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def uk_date(iso_ts: str) -> str:
    """Format ISO timestamp as UK date ('21 Dec 2026'), matching Pi Hub."""
    if not iso_ts:
        return "—"
    try:
        dt = datetime.datetime.strptime(iso_ts[:10], "%Y-%m-%d")
        return f"{dt.day} {dt.strftime('%b %Y')}"
    except ValueError:
        return iso_ts[:10]


def stat_cards(items: list[dict[str, Any]]) -> str:
    """Pi Hub / f4decomp Desk overview KPI cards with big tabular numerals and colored status dots."""
    out = []
    for it in items:
        v = it.get("value")
        vs = f"{v:,}" if isinstance(v, int) else (f"{v:,.1f}" if isinstance(v, float) else esc(str(v)))
        long_cls = " long" if isinstance(v, str) and len(v) > 6 else ""
        sub_html = f'<div class="stat-foot">{esc(it["sub"])}</div>' if it.get("sub") else ""
        inner = f'<div class="lbl">{esc(it["label"])}</div><div class="big num{long_cls}">{vs}</div>{sub_html}'
        tone = f' data-tone="{esc(it["tone"])}"' if it.get("tone") else ""
        if it.get("href"):
            inner = f'<a class="statlink" href="{esc(it["href"])}">{inner}</a>'
        out.append(f'<section class="card statcard"{tone}><div class="body">{inner}</div></section>')
    return f'<div class="fluid-stats">{"".join(out)}</div>'


def hbar(value: float, total: float, *, label: str = "", hatched: bool = False, tone: str = "", small: bool = False) -> str:
    """Diagonal-hatched SVG bar (Pi Hub sweep animation, zero inline style attributes)."""
    pct = 0.0 if not total or total <= 0 else max(0.0, min(100.0, 100.0 * float(value) / float(total)))
    aria = esc(label or f"{value:g} of {total:g}")
    cls = "hbar" + (" sm" if small else "") + (f" {esc(tone)}" if tone else "")
    stripes = f'<rect class="stripes" x="0" y="0" width="{pct:.2f}%" height="100%" rx="4" fill="url(#odl-hatch)"/>' if hatched else ""
    return (
        f'<svg class="{cls}" role="img" aria-label="{aria}" preserveAspectRatio="none">'
        '<defs><pattern id="odl-hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        '<rect class="hg" width="2" height="7"/></pattern></defs>'
        '<rect class="track" x="0" y="0" width="100%" height="100%" rx="4"/>'
        f'<rect class="fill" x="0" y="0" width="{pct:.2f}%" height="100%" rx="4"/>{stripes}</svg>'
    )


def split_bar(open_n: int, matched_n: int, *, label: str = "", small: bool = False) -> str:
    """Pi Hub / Desk split bar: hatched open share + solid green matched share."""
    o, m = max(0, int(open_n or 0)), max(0, int(matched_n or 0))
    tot = o + m
    pm = 100.0 * m / tot if tot else 0.0
    po = 100.0 * o / tot if tot else 0.0
    aria = esc(label or f"{m:,} matched, {o:,} open")
    cls = "hbar split" + (" sm" if small else "")
    return (
        f'<svg class="{cls}" role="img" aria-label="{aria}" preserveAspectRatio="none">'
        '<defs><pattern id="odl-hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        '<rect class="hg" width="2" height="7"/></pattern></defs>'
        '<rect class="track" x="0" y="0" width="100%" height="100%" rx="4"/>'
        f'<rect class="closedfill" x="0" y="0" width="{pm:.2f}%" height="100%" rx="4"/>'
        f'<rect class="fill" x="{pm:.2f}%" y="0" width="{po:.2f}%" height="100%" rx="4"/>'
        f'<rect class="stripes" x="{pm:.2f}%" y="0" width="{po:.2f}%" height="100%" rx="4" fill="url(#odl-hatch)"/></svg>'
    )


# Palette themes for crisp procedural archival hardcover art (zero copyrighted assets!)
_COVER_THEMES = {
    "f4decomp":  ("#0f2238", "#1d3d63", "#eea638", "#4ab3f4", "X64 · MSVC 2012", "FALLOUT 4"),
    "fnvdecomp": ("#2b1a0c", "#543214", "#eea638", "#e57a3c", "X86 · MSVC 2008 SP1", "NEW VEGAS"),
    "f3decomp":  ("#0d2519", "#18422d", "#3ed57a", "#2bbf87", "X86 · MSVC 2005 SP1", "FALLOUT 3"),
    "oblivion":  ("#2e1217", "#59202a", "#eb6a6a", "#eea638", "X86 · MSVC 2003", "OBLIVION"),
    "spore":     ("#15213d", "#263663", "#4ab3f4", "#3ed57a", "X86 · VC2003 + VS2008", "SPORE"),
    "commons":   ("#131b26", "#1f2c3d", "#eea638", "#4ab3f4", "MULTI-ISA · CLEAN ROOM", "COMMONS"),
    "x64":       ("#0f1c2e", "#1a304d", "#4ab3f4", "#eea638", "WIN64 ABI", "X64"),
    "x86":       ("#29170f", "#472716", "#e57a3c", "#eea638", "WIN32 ABI", "X86"),
    "ppc":       ("#1d1530", "#322254", "#968cf0", "#dc6394", "GEKKO / BROADWAY", "PPC"),
    "mips":      ("#0d241d", "#163d31", "#2bbf87", "#3ed57a", "R4300 / R5900", "MIPS"),
    "mw":        ("#241b10", "#3d2c17", "#eea638", "#e57a3c", "SHARED ENGINE SDK", "SDK"),
}


def cover_svg(
    theme_key: str,
    eyebrow: str,
    headline: str,
    corner_tag: str = "",
    *,
    version_tag: str = "",
    compact: bool = False,
) -> str:
    """Archival spine-creased hardcover SVG jacket (title shown ONCE cleanly; zero inline styles)."""
    c1, c2, acc1, acc2, def_eye, def_head = _COVER_THEMES.get(theme_key, _COVER_THEMES["commons"])
    eye = esc((eyebrow or def_eye).upper()[:30])
    head = esc((headline or def_head)[:24])
    tag = esc(corner_tag.upper()[:12]) if corner_tag else ""
    vtag = esc(version_tag[:14]) if version_tag else ""
    gid = esc(f"g-{theme_key}-{abs(hash(headline + eyebrow)) % 9999}")
    h = 134 if compact else 176
    tag_svg = (
        f'<rect x="28" y="14" width="{max(44, len(tag) * 6.8 + 16):.0f}" height="20" rx="3" '
        f'fill="rgba(9,12,16,0.72)" stroke="{acc1}" stroke-opacity="0.45"/>'
        f'<text x="36" y="27.5" fill="#f1f4f8" font-family="Ioskeley Mono, monospace" font-size="9.5" font-weight="600">{tag}</text>'
    ) if tag else ""
    ver_w = max(44, len(vtag) * 6.6 + 14) if vtag else 0
    ver_svg = (
        f'<rect x="{306 - ver_w:.0f}" y="14" width="{ver_w:.0f}" height="20" rx="3" '
        f'fill="rgba(9,12,16,0.58)" stroke="rgba(255,255,255,0.2)"/>'
        f'<text x="{306 - ver_w / 2:.0f}" y="27.5" text-anchor="middle" fill="{acc1}" '
        f'font-family="Ioskeley Mono, monospace" font-size="9.5" font-weight="600">{vtag}</text>'
    ) if vtag else ""
    fsz = 17.5 if len(headline or def_head) > 18 else (19.5 if len(headline or def_head) > 13 else 22.5)
    return (
        f'<svg viewBox="0 0 320 {h}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{head}">'
        f'<defs><linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0%" stop-color="{c1}"/><stop offset="100%" stop-color="{c2}"/></linearGradient></defs>'
        f'<rect width="320" height="{h}" fill="url(#{gid})"/>'
        # Hardcover left book-spine binding crease + embossed gold bands
        f'<rect x="0" y="0" width="16" height="{h}" fill="rgba(0,0,0,0.36)"/>'
        f'<line x1="16.5" y1="0" x2="16.5" y2="{h}" stroke="rgba(255,255,255,0.16)" stroke-width="1"/>'
        f'<line x1="18" y1="0" x2="18" y2="{h}" stroke="rgba(0,0,0,0.42)" stroke-width="1.5"/>'
        f'<rect x="2" y="18" width="12" height="2" fill="{acc1}" fill-opacity="0.6"/>'
        f'<rect x="2" y="{h - 22}" width="12" height="2" fill="{acc1}" fill-opacity="0.6"/>'
        # Subtle Enclave schematic grid + corner reticle
        f'<g stroke="rgba(255,255,255,0.05)" stroke-width="1">'
        f'<line x1="18" y1="46" x2="320" y2="46"/><line x1="18" y1="92" x2="320" y2="92"/>'
        f'<line x1="94" y1="0" x2="94" y2="{h}"/><line x1="170" y1="0" x2="170" y2="{h}"/><line x1="246" y1="0" x2="246" y2="{h}"/>'
        '</g>'
        f'<circle cx="278" cy="{h - 28}" r="50" fill="{acc1}" fill-opacity="0.14"/>'
        f'<circle cx="296" cy="{h - 46}" r="24" fill="{acc2}" fill-opacity="0.18"/>'
        f'<rect x="18" y="{h - 4}" width="302" height="4" fill="{acc1}" fill-opacity="0.8"/>'
        f'{tag_svg}{ver_svg}'
        f'<text x="28" y="{h - 45}" fill="{acc1}" font-family="Ioskeley Mono, monospace" font-size="10" font-weight="600" letter-spacing="0.06em">{eye}</text>'
        f'<text x="28" y="{h - 19}" fill="#f4f6f9" font-family="Katagami Sans, sans-serif" font-size="{fsz}" font-weight="700" letter-spacing="-0.02em">{head}</text>'
        '</svg>'
    )


def shelf_section(title: str, subtitle: str, cards_html: list[str], *, per_row: int = 5, badge: str = "") -> str:
    """Render a GOG-style shelf section: chunks volume cards into rows, each resting on a wooden shelf plank."""
    rows = []
    for i in range(0, len(cards_html), per_row):
        chunk = "".join(cards_html[i:i + per_row])
        rows.append(f'<div class="shelf-row"><div class="shelf-cards">{chunk}</div><div class="shelf-plank" aria-hidden="true"></div></div>')
    if not rows:
        rows.append('<div class="shelf-row"><div class="card"><div class="body muted">No volumes on this shelf yet.</div></div><div class="shelf-plank" aria-hidden="true"></div></div>')
    pill = f'<span class="pill">{esc(badge)}</span>' if badge else ""
    return (
        f'<section class="shelf-group">'
        f'<div class="shelf-head"><h2>{esc(title)} {pill}</h2><span class="shelf-sub">{esc(subtitle)}</span></div>'
        f'{"".join(rows)}</section>'
    )
