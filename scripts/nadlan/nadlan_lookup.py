"""Resolve addresses on nadlan.gov.il (Phase 1 step 4 cross-check) by driving its public web UI headlessly.

Usage (same environment as the GovMap tool, see scripts/govmap/setup.sh):
  "$GOVMAP_PY" scripts/nadlan/nadlan_lookup.py OUT.json [--shots DIR] "ADDRESS" ["ADDRESS" ...]

ADDRESS is typed as a person would ("<street> <number> <town>"); the tool picks the dropdown entry of type
כתובת. Per address it records the record nadlan's API returns for it (addr_id, house_num, entry_letr,
street, setl_id / setl_name = settlement, polygon_id = building), the page URL, a screenshot of the
nadlan map (building outline with its house number) and `deals_status`:

  visible        the deals list rendered; its text is saved in `deals_text` for the cross-check
  needs_browser  nadlan's anti-bot check (reCAPTCHA) did not let the headless page load the deals.
                 The tool does NOT try to get past it. Open `url` in your own browser and paste the deal rows
                 (date, גוש/חלקה/תת-חלקה, rooms, area, year built, price), or use the Tax Authority export.

Deal rows are compared with the subject by scripts/nadlan/crosscheck.py.
"""
import asyncio
import json
import os
import re
import sys

VIEW = {"width": 1400, "height": 900}
HOME = "https://www.nadlan.gov.il/"
SEARCH_BOX = '#myInput2, input[placeholder*="כתובת"]'
MAP_CLIP = dict(x=0, y=135, width=560, height=765)          # nadlan's map pane (left side, RTL layout)
DEAL_HINTS = ("גוש", "חלקה", "תאריך עסקה", "מחיר עסקה")

USAGE = """usage:
  nadlan_lookup.py OUT.json [--shots DIR] "ADDRESS" ["ADDRESS" ...]
ADDRESS: "<street> <number> <town>" as typed on nadlan.gov.il
"""


def parse_args(argv):
    """-> ('lookup', out, addresses, shots_dir) | ('help', None, [], None)."""
    a = list(argv)
    if not a or a[0] in ("-h", "--help"):
        return ("help", None, [], None)
    shots = None
    if "--shots" in a:
        i = a.index("--shots")
        if i + 1 >= len(a):
            return ("help", None, [], None)
        shots = a[i + 1]; del a[i:i + 2]
    if len(a) < 2 or not a[0].endswith(".json") or any(x.startswith("-") for x in a):
        return ("help", None, [], None)
    return ("lookup", a[0], a[1:], shots)


def pick_option(options, query):
    """Index of the dropdown entry to choose: an address-type entry (second line 'כתובת'), preferring one whose
    text starts with the typed street + number; None if there is no address entry."""
    addr = [(i, o) for i, o in enumerate(options) if o.split("\n")[-1].strip() == "כתובת"]
    if not addr:
        return None
    words = query.split()
    head = " ".join(words[:2])
    exact = [i for i, o in addr if o.split("\n")[0].strip().startswith(head)]
    return (exact or [addr[0][0]])[0]


def deals_status(page_text):
    """'visible' when the page shows a deals list (its column words appear), else 'needs_browser'."""
    hits = sum(1 for h in DEAL_HINTS if h in (page_text or ""))
    return "visible" if hits >= 2 else "needs_browser"


def variant_queries(query):
    """'<street> 12 <town>' -> ['<street> 12א <town>', '<street> 12ב <town>', '<street> 12ג <town>'] (none if lettered)."""
    words = query.split()
    idx = next((i for i, w in enumerate(words) if w.isdigit()), None)
    if idx is None:
        return []
    return [" ".join(words[:idx] + [words[idx] + L] + words[idx + 1:]) for L in "אבג"]


async def dropdown(pg, query):
    await pg.goto(HOME, wait_until="networkidle", timeout=90000); await pg.wait_for_timeout(2000)
    box = pg.locator(SEARCH_BOX).first
    await box.click(); await box.fill("")
    await pg.keyboard.type(query, delay=70); await pg.wait_for_timeout(3500)
    return await pg.evaluate("() => [...document.querySelectorAll('li, [role=option]')]"
                             ".map(e => e.innerText.trim()).filter(t => t && t.length < 120)")


async def letter_variants(pg, query):
    """Lettered addresses (12א, 12ב, ...) nadlan lists when the plain number has no entry. Never picked automatically."""
    found = []
    for q in variant_queries(query):
        opts = await dropdown(pg, q)
        k = pick_option(opts, q)
        if k is not None:
            found.append(opts[k].split("\n")[0].strip())
    return found


async def lookup(pg, query, shots):
    out = {"query": query}
    infos = []

    async def grab(r):
        if "api.nadlan.gov.il/deal-info" in r.url:
            try: infos.append(await r.json())
            except Exception: pass
    pg.on("response", grab)
    await pg.goto(HOME, wait_until="networkidle", timeout=90000); await pg.wait_for_timeout(2500)
    box = pg.locator(SEARCH_BOX).first
    await box.click(); await box.fill("")
    await pg.keyboard.type(query, delay=70); await pg.wait_for_timeout(3500)
    options = await pg.evaluate("() => [...document.querySelectorAll('li, [role=option]')]"
                                ".map(e => e.innerText.trim()).filter(t => t && t.length < 120)")
    out["options"] = [o.replace("\n", " | ") for o in options if o.endswith("כתובת") or "\n" in o][:10]
    k = pick_option(options, query)
    if k is None:
        pg.remove_listener("response", grab)
        out["letter_variants"] = await letter_variants(pg, query)
        out["error"] = ("no address entry in nadlan's dropdown" +
                        ("; lettered addresses exist: ask the user which one is the subject" if out["letter_variants"] else ""))
        return out
    await pg.get_by_text(options[k].split("\n")[0].strip(), exact=True).first.click(timeout=8000)
    await pg.wait_for_timeout(7000)
    for _ in range(5):                                  # the deals list, when allowed, loads below the fold
        await pg.mouse.move(980, 600); await pg.mouse.wheel(0, 900); await pg.wait_for_timeout(1200)
    pg.remove_listener("response", grab)
    out["url"] = pg.url
    rec = next((i for i in infos if isinstance(i, dict) and i.get("addr_id")), None)
    out["nadlan_address"] = {k2: rec.get(k2) for k2 in ("addr_id", "addr_name", "house_num", "entry_letr", "street_id",
                                                        "street_name", "setl_id", "setl_name", "neigh_name",
                                                        "polygon_id")} if rec else None
    text = await pg.locator("body").inner_text()
    out["deals_status"] = deals_status(text)
    if out["deals_status"] == "visible":
        out["deals_text"] = text[:20000]
    if shots:
        await pg.mouse.wheel(0, -10000); await pg.wait_for_timeout(1500)
        f = os.path.join(shots, "nadlan_" + re.sub(r"[^\w-]+", "_", query) + ".png")
        await pg.screenshot(path=f, clip=MAP_CLIP); out["map_png"] = f
    return out


async def main(outp, queries, shots):
    from playwright.async_api import async_playwright
    if shots: os.makedirs(shots, exist_ok=True)
    res = []
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        pg = await b.new_page(locale="he-IL", viewport=VIEW)
        for q in queries:
            try:
                r = await lookup(pg, q, shots)
            except Exception as ex:
                r = {"query": q, "error": str(ex)[:300]}
            res.append(r)
            na = r.get("nadlan_address") or {}
            print(q, "->", json.dumps({k: na.get(k) for k in ("addr_name", "setl_name", "entry_letr")}, ensure_ascii=False),
                  "| deals:", r.get("deals_status"), r.get("error") or "")
            json.dump(res, open(outp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            await pg.wait_for_timeout(2000)
        await b.close()


if __name__ == "__main__":
    mode, outp, queries, shots = parse_args(sys.argv[1:])
    if mode == "help":
        print(USAGE); sys.exit(0 if sys.argv[1:2] in (["-h"], ["--help"]) else 2)
    asyncio.run(main(outp, queries, shots))
