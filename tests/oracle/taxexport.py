"""Parser/renderer for Israel Tax Authority "xls" exports (secapp.taxes.gov.il).

The portal's ".xls" download is not a spreadsheet: it is a UTF-8 (with BOM)
HTML page holding one <table>. The first <tr> is a header of <th> cells; each
data <tr> has 10 <td> cells in this fixed order:

    גוש חלקה | יום מכירה | תמורה מוצהרת בש"ח | שווי מכירה בש"ח | מהות |
    חלק נמכר | ישוב | שנת בניה | שטח | חדרים

* gush cell: "090001-0012-000-00" -> gush, parcel, sub_parcel, trailing
* date: dd/mm/yyyy; money: "4,400,500"; part sold: "0.500"
* empty numeric cells read as 0

Pure stdlib. Field names follow references/adapters_and_schema.md (fetch_tax_deals rows).
"""
import html
import re

HEADER = [
    "גוש חלקה", "יום מכירה", "תמורה מוצהרת בש&quot;ח", "שווי מכירה בש&quot;ח", "מהות",
    "חלק נמכר", "ישוב", "שנת בניה", "שטח", "חדרים",
]

_ROW_RE = re.compile(r"<tr\b.*?</tr>", re.S | re.I)
_TD_RE = re.compile(r"<td\b[^>]*>(.*?)</td>", re.S | re.I)
_GUSH_RE = re.compile(r"^\d+-\d+-\d+-\d+$")


def _num(text):
    text = text.replace(",", "").strip()
    return float(text) if text else 0.0


def _clean(cell):
    return html.unescape(re.sub(r"<[^>]+>", "", cell)).strip()


def parse_gush_key(raw):
    """'090001-0012-000-00' -> (90001, 12, 0)."""
    parts = raw.strip().split("-")
    if len(parts) != 4:
        raise ValueError("gush key must have 4 dash-separated parts: %r" % raw)
    return int(parts[0]), int(parts[1]), int(parts[2])


def parse_text(text, source_file):
    """Parse the HTML text of one export into normalized row dicts."""
    if text.startswith("\ufeff"):
        text = text[1:]
    rows = []
    for tr in _ROW_RE.findall(text):
        cells = [_clean(c) for c in _TD_RE.findall(tr)]
        if len(cells) < 10 or not _GUSH_RE.match(cells[0]):
            continue  # header (<th>) row or malformed row
        gush, parcel, sub = parse_gush_key(cells[0])
        d, m, y = cells[1].split("/")
        rows.append({
            "source_file": source_file,
            "gush_raw": cells[0],
            "gush": gush,
            "parcel": parcel,
            "sub_parcel": sub,
            "sale_date": "%04d-%02d-%02d" % (int(y), int(m), int(d)),
            "declared_consideration": _num(cells[2]),
            "sale_value": _num(cells[3]),
            "asset_nature": cells[4],
            "part_sold": _num(cells[5]),
            "settlement_label_raw": cells[6],
            "year_built": int(_num(cells[7])),
            "built_area_sqm": _num(cells[8]),
            "rooms": _num(cells[9]),
        })
    return rows


def parse_file(path, source_file=None):
    """Read a Tax Authority export. Bytes must start with the UTF-8 BOM."""
    import os
    with open(path, encoding="utf-8-sig") as fh:
        text = fh.read()
    return parse_text(text, source_file or os.path.basename(path))


def _money(v):
    return "{:,}".format(int(round(v)))


def render(rows, gush_from, gush_to):
    """Render rows in the portal's HTML-disguised .xls format (returns str incl. BOM)."""
    out = ["\ufeff<b><u>מערכת מידע נדלן</u></b> <br/>",
           "<style> TABLE {border-collapse:collapse} TD {border:1px solid} .odd{background:#eee} </style> <br/>",
           "<b>סוג נכס:</b> דירת מגורים&nbsp&nbsp<b>מגוש:</b> %d&nbsp&nbsp<b>עד גוש:</b> %d <br/>"
           % (gush_from, gush_to),
           "<b>קיימות %d תוצאות</b><br/>" % len(rows),
           "<table>",
           "<tr>" + "".join("<th>%s</th>" % h for h in HEADER) + "</tr>"]
    for r in rows:
        y, m, d = r["sale_date"].split("-")
        cells = [
            " %06d-%04d-%03d-00 " % (r["gush"], r["parcel"], r["sub_parcel"]),
            "%s/%s/%s" % (d, m, y),
            _money(r["declared_consideration"]),
            _money(r["sale_value"]),
            r["asset_nature"],
            "%.3f" % r["part_sold"],
            r["settlement_label_raw"],
            str(int(r["year_built"])),
            str(int(r["built_area_sqm"])),
            str(int(r["rooms"])),
        ]
        out.append("<tr>" + "".join("<td>%s</td>" % c for c in cells) + "</tr>")
    out.append("</table>")
    return "\n".join(out) + "\n"
