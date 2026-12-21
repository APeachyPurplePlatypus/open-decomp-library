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


def _fit_text(text: str, max_chars: int) -> str:
    t = " ".join((text or "").split())
    if len(t) <= max_chars:
        return t
    cut = t[:max_chars - 1].rsplit(" ", 1)[0]
    if len(cut) < max_chars // 2:
        cut = t[:max_chars - 1]
    return cut.rstrip(" ,·/-") + "…"


def cover_svg(
    theme_key: str,
    eyebrow: str,
    headline: str,
    corner_tag: str = "",
    *,
    version_tag: str = "",
    compact: bool = False,
) -> str:
    """Tactical archive dossier header SVG (dynamic pill widths & adaptive font sizing; zero mid-word clipping)."""
    c1, c2, acc1, acc2, def_eye, def_head = _COVER_THEMES.get(theme_key, _COVER_THEMES["commons"])
    raw_eye = (eyebrow or def_eye).upper()
    raw_head = headline or def_head
    raw_tag = corner_tag.upper() if corner_tag else ""
    raw_vtag = version_tag or ""

    eye = esc(_fit_text(raw_eye, 42))
    head = esc(_fit_text(raw_head, 30))
    tag = esc(_fit_text(raw_tag, 18)) if raw_tag else ""
    vtag = esc(_fit_text(raw_vtag, 16)) if raw_vtag else ""
    gid = esc(f"g-{theme_key}-{abs(hash(raw_head + raw_eye)) % 9999}")
    h = 138 if compact else 176

    tag_w = max(54, len(raw_tag[:18]) * 6.4 + 18) if tag else 0
    tag_svg = (
        f'<rect x="18" y="14" width="{tag_w:.0f}" height="21" '
        f'fill="rgba(6,10,16,0.78)" stroke="{acc1}" stroke-opacity="0.65"/>'
        f'<text x="{18 + tag_w / 2:.1f}" y="28" text-anchor="middle" fill="#eef4fa" '
        f'font-family="Ioskeley Mono, monospace" font-size="9.2" font-weight="700" letter-spacing="0.06em">{tag}</text>'
    ) if tag else ""

    ver_w = max(50, len(raw_vtag[:16]) * 6.4 + 16) if vtag else 0
    ver_svg = (
        f'<rect x="{302 - ver_w:.0f}" y="14" width="{ver_w:.0f}" height="21" '
        f'fill="rgba(6,10,16,0.72)" stroke="rgba(255,255,255,0.28)"/>'
        f'<text x="{302 - ver_w / 2:.1f}" y="28" text-anchor="middle" fill="{acc1}" '
        f'font-family="Ioskeley Mono, monospace" font-size="9.2" font-weight="600">{vtag}</text>'
    ) if vtag else ""

    eye_fsz = 8.4 if len(raw_eye) > 32 else 9.4
    head_len = len(raw_head)
    fsz = 16.5 if head_len > 22 else (18.5 if head_len > 16 else 21.5)
    return (
        f'<svg viewBox="0 0 320 {h}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{head}">'
        f'<defs><linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0%" stop-color="{c1}"/><stop offset="100%" stop-color="{c2}"/></linearGradient></defs>'
        f'<rect width="320" height="{h}" fill="url(#{gid})"/>'
        # Tactical schematic grid + reticle accent
        f'<g stroke="rgba(255,255,255,0.06)" stroke-width="1">'
        f'<line x1="0" y1="48" x2="320" y2="48"/><line x1="0" y1="94" x2="320" y2="94"/>'
        f'<line x1="80" y1="0" x2="80" y2="{h}"/><line x1="160" y1="0" x2="160" y2="{h}"/><line x1="240" y1="0" x2="240" y2="{h}"/>'
        '</g>'
        f'<circle cx="274" cy="{h - 32}" r="48" fill="none" stroke="{acc1}" stroke-opacity="0.22" stroke-width="1"/>'
        f'<circle cx="274" cy="{h - 32}" r="24" fill="{acc2}" fill-opacity="0.16"/>'
        f'<rect x="0" y="0" width="4" height="{h}" fill="{acc1}" fill-opacity="0.85"/>'
        f'<rect x="0" y="{h - 3}" width="320" height="3" fill="{acc1}" fill-opacity="0.78"/>'
        f'{tag_svg}{ver_svg}'
        f'<text x="18" y="{h - 46}" fill="{acc1}" font-family="Ioskeley Mono, monospace" font-size="{eye_fsz}" font-weight="600" letter-spacing="0.04em">{eye}</text>'
        f'<text x="18" y="{h - 18}" fill="#f4f7fb" font-family="Katagami Sans, sans-serif" font-size="{fsz}" font-weight="700" letter-spacing="-0.01em">{head}</text>'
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
