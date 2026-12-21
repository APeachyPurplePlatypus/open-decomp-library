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


# Palette themes for crisp procedural geometric cover art (zero copyrighted assets!)
_COVER_THEMES = {
    "f4decomp":  ("#10233d", "#1d406b", "#f0a92a", "#4b8df0", "X64 · MSVC 2012", "FALLOUT 4"),
    "fnvdecomp": ("#2b1a0c", "#543214", "#f0a92a", "#ff7a1a", "X86 · MSVC 2008 SP1", "NEW VEGAS"),
    "f3decomp":  ("#0d261a", "#194530", "#34c759", "#199e70", "X86 · MSVC 2005 SP1", "FALLOUT 3"),
    "oblivion":  ("#2d1218", "#57212b", "#e66767", "#f0a92a", "X86 · MSVC 2003", "OBLIVION"),
    "spore":     ("#0e2b2b", "#144943", "#34c759", "#9085e9", "X86 · VS2008 + VS2003", "SPORE"),
    "commons":   ("#161b2a", "#222c4a", "#4b8df0", "#ff7a1a", "MULTI-ISA · CLEAN ROOM", "COMMONS"),
    "x64":       ("#111d30", "#1a3052", "#4b8df0", "#93bdf7", "WIN64 ABI", "X64"),
    "x86":       ("#2b1911", "#4a2a17", "#ff7a1a", "#f0a92a", "WIN32 ABI", "X86"),
    "ppc":       ("#1f1633", "#332259", "#9085e9", "#d55181", "GEKKO / BROADWAY", "PPC"),
    "mips":      ("#0e261f", "#174236", "#199e70", "#34c759", "R4300 / R5900", "MIPS"),
    "mw":        ("#261d12", "#3f2f19", "#c98500", "#e66767", "SHARED MIDDLEWARE", "SDK"),
}


def cover_svg(theme_key: str, eyebrow: str, headline: str, corner_tag: str = "", *, compact: bool = False) -> str:
    """Procedural geometric SVG cover banner for GOG-style shelf tiles."""
    c1, c2, acc1, acc2, def_eye, def_head = _COVER_THEMES.get(theme_key, _COVER_THEMES["commons"])
    eye = esc((eyebrow or def_eye).upper()[:28])
    head = esc((headline or def_head)[:22])
    tag = esc(corner_tag.upper()[:12]) if corner_tag else ""
    gid = esc(f"g-{theme_key}-{abs(hash(headline)) % 9999}")
    h = 138 if compact else 180
    tag_svg = (
        f'<rect x="16" y="14" width="{max(44, len(tag) * 7 + 16)}" height="20" rx="4" fill="rgba(9,9,11,0.68)" stroke="rgba(255,255,255,0.18)"/>'
        f'<text x="24" y="28" fill="#f4f4f5" font-family="Ioskeley Mono, monospace" font-size="10" font-weight="600">{tag}</text>'
    ) if tag else ""
    return (
        f'<svg viewBox="0 0 320 {h}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{head}">'
        f'<defs><linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0%" stop-color="{c1}"/><stop offset="100%" stop-color="{c2}"/></linearGradient></defs>'
        f'<rect width="320" height="{h}" fill="url(#{gid})"/>'
        # Subtle architectural blueprint grid lines
        f'<g stroke="rgba(255,255,255,0.06)" stroke-width="1">'
        f'<line x1="0" y1="45" x2="320" y2="45"/><line x1="0" y1="90" x2="320" y2="90"/>'
        f'<line x1="80" y1="0" x2="80" y2="{h}"/><line x1="160" y1="0" x2="160" y2="{h}"/><line x1="240" y1="0" x2="240" y2="{h}"/>'
        '</g>'
        # Crisp geometric accent shapes
        f'<circle cx="272" cy="{h - 24}" r="54" fill="{acc1}" fill-opacity="0.16"/>'
        f'<circle cx="292" cy="{h - 42}" r="28" fill="{acc2}" fill-opacity="0.20"/>'
        f'<rect x="0" y="{h - 4}" width="320" height="4" fill="{acc1}" fill-opacity="0.75"/>'
        f'{tag_svg}'
        f'<text x="16" y="{h - 46}" fill="{acc1}" font-family="Ioskeley Mono, monospace" font-size="10.5" font-weight="600" letter-spacing="0.06em">{eye}</text>'
        f'<text x="16" y="{h - 20}" fill="#f4f4f5" font-family="Katagami Sans, sans-serif" font-size="22" font-weight="700" letter-spacing="-0.02em">{head}</text>'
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
