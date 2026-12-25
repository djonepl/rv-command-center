"""Turns a report into an email: HTML made of tables with inline styles (mail apps ignore most CSS), plus plain text.

Every value is escaped here, so sections pass plain text.
"""

from dataclasses import dataclass, field
from html import escape

INK, MUTED, LINE, SOFT, PAGE = "#142033", "#5a6b80", "#d3dce7", "#eef2f7", "#f3f6fa"
ACCENT = "#285d93"
FONT = "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"


@dataclass
class Bar:
    label: str
    value: float | None  # None: nothing was measured, which is not zero
    text: str


@dataclass
class Section:
    title: str
    rows: list[tuple[str, str]] = field(default_factory=list)
    bars_title: str = ""
    bars: list[Bar] = field(default_factory=list)
    items: list[str] = field(default_factory=list)
    note: str = ""
    highlight: tuple[str, str] | None = None  # (label, value) for the top of the report


@dataclass
class Report:
    subject: str
    title: str
    subtitle: str
    sections: list[Section] = field(default_factory=list)
    footer: str = "Sent by RV Command Center. Change or turn off reports under Modules › Email reports."
    empty: str = "Nothing was recorded for this period."


def _bars(s: Section) -> str:
    top = max((b.value or 0 for b in s.bars), default=0)
    out = []
    for b in s.bars:
        pct = round(100 * (b.value or 0) / top) if top else 0
        fill = (f'<table role="presentation" width="{max(pct, 1)}%" cellpadding="0" cellspacing="0"><tr>'
                f'<td height="12" style="height:12px;line-height:12px;font-size:0;background:{ACCENT};border-radius:0 4px 4px 0">&nbsp;</td>'
                f'</tr></table>') if b.value else ""
        out.append(f'<tr><td width="76" style="padding:3px 8px 3px 0;font-size:13px;color:{MUTED};white-space:nowrap">{escape(b.label)}</td>'
                   f'<td style="padding:3px 0;border-left:1px solid {LINE}">{fill}</td>'
                   f'<td width="84" align="right" style="padding:3px 0 3px 8px;font-size:13px;color:{INK};white-space:nowrap">{escape(b.text)}</td></tr>')
    return (f'<p style="margin:14px 0 6px;font-size:13px;color:{MUTED}">{escape(s.bars_title)}</p>'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{"".join(out)}</table>')


def _section(s: Section) -> str:
    out = [f'<h2 style="margin:0 0 8px;font-size:17px;line-height:22px;color:{INK}">{escape(s.title)}</h2>']
    if s.rows:
        out.append('<table role="presentation" width="100%" cellpadding="0" cellspacing="0">' + "".join(
            f'<tr><td style="padding:6px 12px 6px 0;font-size:15px;color:{MUTED};vertical-align:top;border-top:1px solid {SOFT}">{escape(k)}</td>'
            f'<td align="right" style="padding:6px 0;font-size:15px;color:{INK};vertical-align:top;border-top:1px solid {SOFT}">{escape(v)}</td></tr>'
            for k, v in s.rows) + "</table>")
    if s.bars:
        out.append(_bars(s))
    if s.items:
        out.append(f'<ul style="margin:8px 0 0;padding:0 0 0 20px;font-size:15px;line-height:22px;color:{INK}">'
                   + "".join(f"<li>{escape(i)}</li>" for i in s.items) + "</ul>")
    if s.note:
        out.append(f'<p style="margin:10px 0 0;font-size:13px;line-height:18px;color:{MUTED}">{escape(s.note)}</p>')
    return f'<tr><td style="padding:20px 24px;border-top:1px solid {LINE}">{"".join(out)}</td></tr>'


def _highlights(found: list[tuple[str, str]]) -> str:
    """Up to four headline numbers, two per row so they also fit a phone."""
    if not found:
        return ""
    cells = [f'<td width="50%" style="padding:10px 12px 10px 0;vertical-align:top"><div style="font-size:13px;color:{MUTED}">{escape(k)}</div>'
             f'<div style="font-size:24px;line-height:30px;font-weight:600;color:{INK}">{escape(v)}</div></td>' for k, v in found[:4]]
    if len(cells) % 2:
        cells.append('<td width="50%"></td>')
    rows = "".join(f"<tr>{a}{b}</tr>" for a, b in zip(cells[::2], cells[1::2]))
    return (f'<tr><td style="padding:4px 24px 14px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
            f"{rows}</table></td></tr>")


def html(r: Report) -> str:
    body = "".join(_section(s) for s in r.sections) or (
        f'<tr><td style="padding:20px 24px;border-top:1px solid {LINE};font-size:15px;color:{MUTED}">{escape(r.empty)}</td></tr>')
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light">'
        f"<title>{escape(r.subject)}</title></head>"
        f'<body style="margin:0;padding:0;background:{PAGE};{FONT}">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{PAGE}"><tr><td align="center" style="padding:20px 10px">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;background:#ffffff;border:1px solid {LINE};border-radius:12px;text-align:left">'
        f'<tr><td style="padding:24px 24px 10px"><h1 style="margin:0;font-size:24px;line-height:30px;color:{INK}">{escape(r.title)}</h1>'
        f'<p style="margin:4px 0 0;font-size:15px;color:{MUTED}">{escape(r.subtitle)}</p></td></tr>'
        f"{_highlights([s.highlight for s in r.sections if s.highlight])}{body}"
        f'</table><p style="max-width:600px;margin:14px auto 0;font-size:12px;line-height:17px;color:{MUTED}">{escape(r.footer)}</p>'
        "</td></tr></table></body></html>")


def text(r: Report) -> str:
    out = [r.title, r.subtitle]
    for s in r.sections:
        out += ["", s.title.upper(), *(f"{k}: {v}" for k, v in s.rows)]
        if s.bars:
            out += [s.bars_title, *(f"  {b.label}: {b.text}" for b in s.bars)]
        out += [f"- {i}" for i in s.items]
        if s.note:
            out.append(s.note)
    if not r.sections:
        out += ["", r.empty]
    return "\n".join([*out, "", r.footer])
