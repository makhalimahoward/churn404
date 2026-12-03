"""Churn404 charts: plain SVG, standard library only. Every function returns an SVG string.
Histogram, pie (donut) and bar charts. Counts only, no customer rows."""
import math
from collections import Counter
from html import escape

NAVY, INK, MUTED, GRID = "#0b559f", "#0f2746", "#5a6b85", "#d7deea"
PALETTE = ["#0b559f", "#f5a300", "#3ea0ff", "#8a98b2", "#c9d4e8", "#0f2746"]


def _svg(width, height, body, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="100%" '
            f'role="img" aria-label="{escape(title)}" style="font-family:Arial,sans-serif">{body}</svg>')


def _title(title):
    return f'<text x="0" y="16" fill="{INK}" font-size="13" font-weight="bold">{escape(title)}</text>'


def _empty(title, width, text="No data yet for this branch."):
    return _svg(width, 80, _title(title) + f'<text x="0" y="48" fill="{MUTED}" font-size="12">{escape(text)}</text>', title)


def hbars(items, title, width=340):
    """Horizontal bars. items = [(label, count)]. Shows the biggest eight."""
    items = [(str(k), int(v)) for k, v in items if int(v) > 0][:8]
    if not items:
        return _empty(title, width)
    row, pad = 26, 130
    top = max(v for _, v in items)
    body = [_title(title)]
    for i, (label, value) in enumerate(items):
        y = 30 + i * row
        bw = max(2, int((width - pad - 40) * value / top))
        body.append(f'<text x="0" y="{y + 13}" fill="{INK}" font-size="12">{escape(label[:20])}</text>')
        body.append(f'<rect x="{pad}" y="{y}" width="{bw}" height="16" rx="4" fill="{NAVY}"/>')
        body.append(f'<text x="{pad + bw + 6}" y="{y + 13}" fill="{INK}" font-size="12">{value}</text>')
    return _svg(width, 34 + len(items) * row, "".join(body), title)


def histogram(items, title, width=520, height=230):
    """Vertical bars, one per period. items = [(label, count)] in date order."""
    items = [(str(k), int(v)) for k, v in items]
    if not items:
        return _empty(title, width)
    left, bottom, top = 36, 44, 34
    plot_w, plot_h = width - left - 12, height - top - bottom
    peak = max(v for _, v in items) or 1
    slot = plot_w / len(items)
    bw = max(6, slot * 0.7)
    body = [_title(title), f'<line x1="{left}" y1="{height - bottom}" x2="{width - 12}" y2="{height - bottom}" stroke="{GRID}"/>']
    for i, (label, value) in enumerate(items):
        h = plot_h * value / peak
        x = left + i * slot + (slot - bw) / 2
        y = height - bottom - h
        body.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{h:.1f}" rx="3" fill="{NAVY}"/>')
        body.append(f'<text x="{x + bw / 2:.1f}" y="{y - 5:.1f}" text-anchor="middle" font-size="12" fill="{INK}">{value}</text>')
        body.append(f'<text x="{x + bw / 2:.1f}" y="{height - bottom + 16}" text-anchor="middle" font-size="11" fill="{MUTED}">{escape(label)}</text>')
    return _svg(width, height, "".join(body), title)


def donut(items, title, width=340, height=230):
    """A pie chart drawn as a ring, with a legend. items = [(label, count)]."""
    items = [(str(k), int(v)) for k, v in items if int(v) > 0]
    if not items:
        return _empty(title, width)
    total = sum(v for _, v in items)
    cx, cy, outer, inner = 92, 128, 82, 46
    body = [_title(title)]
    if len(items) == 1:
        body.append(f'<circle cx="{cx}" cy="{cy}" r="{(outer + inner) / 2}" fill="none" stroke="{PALETTE[0]}" stroke-width="{outer - inner}"/>')
    else:
        angle = -math.pi / 2
        for i, (_, value) in enumerate(items):
            sweep = 2 * math.pi * value / total
            a0, a1 = angle, angle + sweep
            large = 1 if sweep > math.pi else 0
            xo0, yo0 = cx + outer * math.cos(a0), cy + outer * math.sin(a0)
            xo1, yo1 = cx + outer * math.cos(a1), cy + outer * math.sin(a1)
            xi1, yi1 = cx + inner * math.cos(a1), cy + inner * math.sin(a1)
            xi0, yi0 = cx + inner * math.cos(a0), cy + inner * math.sin(a0)
            d = (f"M{xo0:.1f},{yo0:.1f} A{outer},{outer} 0 {large} 1 {xo1:.1f},{yo1:.1f} "
                 f"L{xi1:.1f},{yi1:.1f} A{inner},{inner} 0 {large} 0 {xi0:.1f},{yi0:.1f} Z")
            body.append(f'<path d="{d}" fill="{PALETTE[i % len(PALETTE)]}"/>')
            angle = a1
    for i, (label, value) in enumerate(items):
        y = 70 + i * 24
        body.append(f'<rect x="200" y="{y - 10}" width="12" height="12" rx="2" fill="{PALETTE[i % len(PALETTE)]}"/>')
        body.append(f'<text x="220" y="{y}" fill="{INK}" font-size="12">{escape(label[:18])} '
                    f'<tspan fill="{MUTED}">{value} ({round(100 * value / total)}%)</tspan></text>')
    return _svg(width, height, "".join(body), title)


def voice_pack(rows):
    """rows = feedback rows for one branch: created_at, influencer, tags. Returns counts and SVG only."""
    months = Counter(r["created_at"][:7] for r in rows if r.get("created_at"))
    days = Counter(r["created_at"][:10] for r in rows if r.get("created_at"))
    influencers = Counter(r.get("influencer") or "Not recorded" for r in rows)
    tags = Counter(t for r in rows for t in (r.get("tags") or "").split(",") if t)
    if len(months) >= 2:
        volume, volume_title = sorted(months.items()), "Conversations logged, by month"
    else:
        volume, volume_title = [(d[5:], n) for d, n in sorted(days.items())], "Conversations logged, by day"
    return {
        "total": len(rows),
        "charts": {
            "trend": histogram(volume, volume_title),
            "influencer": donut(influencers.most_common(), "Who advised the customer"),
            "tags": hbars(tags.most_common(), "What customers raised"),
        },
    }
