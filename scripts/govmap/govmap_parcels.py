"""Look up GovMap parcel cards, addresses and parcel imagery by driving the GovMap web UI in a headless browser.

Usage (after scripts/govmap/setup.sh):
  "$GOVMAP_PY" scripts/govmap/govmap_parcels.py out.json [--visual DIR] ITEM [ITEM ...]
  "$GOVMAP_PY" scripts/govmap/govmap_parcels.py --rescore out.json

ITEM is either a parcel "GUSH/PARCEL" (e.g. 12345/67) or an address "addr:STREET NUMBER TOWN"
(e.g. "addr:<street> 12א <official town name>"; use GovMap's official town names, e.g. the
hyphenated municipal name, and attach the letter to the house number).

Per item it does what a person does: type the query in the search box, pick the result (GovMap zooms to
it), click the map exactly on the point the search returned, and read the card the app fetches for that
click (parcel card + block card). An address item therefore resolves address -> parcel.

With --visual DIR, for every parcel found it also fits the map view to the parcel's bounding box and
captures two frames of the same area: the "רחובות ומבנים" basemap (house numbers, building footprints)
and the "תצלום אויר" basemap (aerial photo). It writes DIR/<g>_<p>_panel.png (both side by side, parcel
box outlined) plus a cheap automatic cue (turquoise "pool-like" pixel area inside the box). Reading the
imagery (house numbers, dwellings, pool, storage, garden, parking) is left to a person or a vision model:
the tool prepares the frames, it does not interpret them.

A "gush:GUSH" item is the Phase 1 boundary check: it switches on the local-authority and neighbourhood layers,
fits the map to the gush, samples a 5 x 5 grid of points inside it and reports which authorities and
neighbourhoods its interior falls in (with --visual: a streets + aerial frame of the whole gush).

One item at a time, with pauses; the page is reloaded between items.
"""
import asyncio, json, math, os, re, sys

# Playwright is imported inside main() so the pure helpers below stay importable (and testable)
# with the standard library alone.

VIEW = {"width": 1400, "height": 900}
MAP_BOX = (0, 82, 1028, 900)        # visible map area (x0, y0, x1, y1) with the results panel open on the right
FALLBACK_POINTS = [(700, 490), (515, 490), (700, 460), (515, 460), (700, 520), (600, 490)]
SEARCH_BOX = 'input[placeholder*="חיפוש שכבה"], input[type=search]'


def cards_from(resp_json):
    out = []
    for layer in resp_json.get('data', []):
        for e in layer.get('entities', []):
            d = {f['fieldName']: f['fieldValue'] for f in e.get('fields', [])}
            d['_layer'] = layer.get('caption') or layer.get('name')
            out.append(d)
    return out


def address_candidates(raws):
    """Unique address-type results/suggestions across one or more autocomplete answers."""
    out, seen = [], set()
    for raw in raws:
        for c in ((raw or {}).get('results') or []) + ((raw or {}).get('suggestions') or []):
            if c.get('type') == 'address' and c.get('text') not in seen:
                seen.add(c.get('text')); out.append({k: c.get(k) for k in ('text', 'shape')})
    return out


def block_card(cards, parcel):
    """The block (גוש) card among the cards read at the click point: not the parcel card, no חלקה field."""
    return next((c for c in cards if c is not parcel and 'חלקה' not in c and 'מספר גוש' in c), None)


USAGE = """usage:
  govmap_parcels.py OUT.json [--visual DIR] [--mark GUSH/PARCEL ...] ITEM [ITEM ...]
  govmap_parcels.py --rescore OUT.json
ITEM: GUSH/PARCEL (e.g. 12345/67), "addr:<street> <number> <official town name>",
      or "gush:GUSH" (whole-gush boundary check: local authorities and neighbourhoods inside it)
--mark GUSH/PARCEL (repeatable): draw that parcel on the gush frames. Parcels found by other items in the
      same run are marked on their gush's frame automatically (gush items run after the other items).
"""


def parse_args(argv):
    """-> ('rescore', path, [], None) | ('lookup', out, items, visual_dir) | ('help', None, [], None).

    --mark values are returned inside items as 'mark:GUSH/PARCEL' entries (main() splits them out)."""
    a = list(argv)
    if not a or a[0] in ('-h', '--help'):
        return ('help', None, [], None)
    if a[0] == '--rescore':
        if len(a) != 2: return ('help', None, [], None)
        return ('rescore', a[1], [], None)
    marks = []
    while '--mark' in a:
        i = a.index('--mark')
        if i + 1 >= len(a) or not re.fullmatch(r'\d+/\d+', a[i + 1]): return ('help', None, [], None)
        marks.append('mark:' + a[i + 1]); del a[i:i + 2]
    vdir = None
    if '--visual' in a:
        i = a.index('--visual')
        if i + 1 >= len(a): return ('help', None, [], None)
        vdir = a[i + 1]; del a[i:i + 2]
    if len(a) < 2 or not a[0].endswith('.json') or any(x.startswith('-') for x in a):
        return ('help', None, [], None)
    return ('lookup', a[0], a[1:] + marks, vdir)


def load_font(size=16):
    """DejaVu if installed, else Pillow's built-in font (keeps the tool portable)."""
    from PIL import ImageFont
    for f in ('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/Library/Fonts/Arial.ttf',
              'C:/Windows/Fonts/arial.ttf'):
        if os.path.exists(f):
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def grid_points(bbox, n=5):
    """n x n sample points (EPSG:3857) inside bbox, at fractions (i + 0.5) / n."""
    x0, y0, x1, y1 = bbox
    return [(x0 + (i + 0.5) / n * (x1 - x0), y0 + (j + 0.5) / n * (y1 - y0)) for j in range(n) for i in range(n)]


def summarize_gush_samples(gush, samples):
    """Boundary-check summary from per-point card lists.

    A sample counts as *interior* when the only גושים card at that point is the target gush (a click near an
    edge also returns the neighbouring gush and often the neighbouring authority, which would fake a crossing).
    """
    gush = str(gush)
    auth_in, nb_in, auth_edge, interior, inside_any = {}, {}, {}, 0, 0
    for cards in samples:
        blocks = {str(c.get('מספר גוש')) for c in cards if c.get('_layer') == 'גושים'}
        if gush not in blocks:
            continue
        inside_any += 1
        auths = sorted({c.get('שם רשות') for c in cards if c.get('_layer') == 'רשויות מקומיות' and c.get('שם רשות')})
        nbs = sorted({f"{c.get('שם שכונה/אזור')} ({c.get('שם ישוב')})" for c in cards
                      if c.get('_layer') == 'שכונות' and c.get('שם שכונה/אזור')})
        if blocks == {gush}:
            interior += 1
            for a in auths: auth_in[a] = auth_in.get(a, 0) + 1
            for nb in nbs: nb_in[nb] = nb_in.get(nb, 0) + 1
        else:
            for a in auths: auth_edge[a] = auth_edge.get(a, 0) + 1
    edge_only = sorted(set(auth_edge) - set(auth_in))
    return {'samples_in_gush': inside_any, 'interior_samples': interior,
            'authorities_interior': auth_in, 'neighbourhoods_interior': nb_in,
            'authorities_at_edges_only': edge_only,
            'crosses_authority': len(auth_in) > 1,
            'needs_review': len(auth_in) > 1 or bool(edge_only) or interior == 0}


def parse_point(wkt):
    m = re.match(r'POINT\(([-\d.]+) ([-\d.]+)\)', wkt or '')
    return (float(m.group(1)), float(m.group(2))) if m else None


def parse_bbox(wkt):
    xy = [tuple(map(float, p.split())) for p in re.findall(r'[-\d.]+ [-\d.]+', wkt or '')]
    if not xy: return None
    xs, ys = [p[0] for p in xy], [p[1] for p in xy]
    return [min(xs), min(ys), max(xs), max(ys)]


async def pixel_of(pg, xy):
    """Page pixel of an EPSG:3857 coordinate, via the app's own OpenLayers map."""
    return await pg.evaluate("""(c) => { const m = window.__olMap; if (!m) return null;
        const px = m.getPixelFromCoordinate(c); if (!px) return null;
        const r = m.getViewport().getBoundingClientRect(); return [px[0] + r.left, px[1] + r.top]; }""", list(xy))


async def search(pg, query):
    """Type a query, capture the autocomplete answer, click the matching dropdown entry. Returns the chosen result."""
    results = []

    async def grab(r):
        if 'search-service/autocomplete' in r.url:
            try: results.append(await r.json())
            except Exception: pass
    pg.on('response', grab)
    box = pg.locator(SEARCH_BOX).first
    await box.click(); await box.fill('')
    await pg.keyboard.type(query, delay=60)
    await pg.wait_for_timeout(3500)
    pg.remove_listener('response', grab)
    last = results[-1] if results else {}
    cands = (last.get('results') or []) + (last.get('suggestions') or [])
    if not cands:
        return None, last
    addrs = [c for c in cands if c.get('type') == 'address']
    exact = [c for c in addrs if c['text'].split()[:2] == query.split()[:2]]
    hit = (exact or addrs or cands)[0] if any(ch.isdigit() for ch in query) and not query.startswith('גוש') else cands[0]
    await pg.locator('text=' + hit['text']).first.click(timeout=8000)
    return hit, last


async def read_card_at(pg, xy, want=None):
    """Click the map at a 3857 coordinate (then fallbacks) and return (parcel_card, all_cards, clicked_px)."""
    pts = []
    p = await pixel_of(pg, xy) if xy else None
    if p and MAP_BOX[0] < p[0] < MAP_BOX[2] and MAP_BOX[1] < p[1] < MAP_BOX[3]:
        pts.append(tuple(p))
    pts += FALLBACK_POINTS if want else []
    cards = []
    for pt in pts:
        try:
            async with pg.expect_response(lambda r: 'entitiesByPoint' in r.url, timeout=15000) as resp:
                await pg.mouse.click(*pt)
            cards = cards_from(await (await resp.value).json())
        except Exception:
            continue
        parcels = [c for c in cards if 'חלקה' in c]
        if want:
            hit = next((c for c in parcels if str(c.get('חלקה')) == want[1] and str(c.get('מספר גוש')) == want[0]), None)
        else:
            hit = parcels[0] if len(parcels) == 1 else None
        if hit:
            return hit, cards, pt
        await pg.wait_for_timeout(800)
    return None, cards, None


async def enable_layer(pg, name):
    """Switch a data layer on through the layers panel (e.g. 'חלקות' after an address search)."""
    await pg.locator('text=שכבות').first.click(); await pg.wait_for_timeout(1500)
    row = pg.get_by_text(name, exact=True).first
    await row.click(); await pg.wait_for_timeout(1200)
    await pg.locator('text=שכבות').first.click(); await pg.wait_for_timeout(800)


async def set_basemap(pg, name):
    await pg.locator('text=שינוי רקע').first.click(); await pg.wait_for_timeout(1500)
    await pg.get_by_text(name, exact=True).first.click(); await pg.wait_for_timeout(1000)
    if await pg.get_by_text(name, exact=True).first.is_visible():   # menu still open -> close it
        await pg.keyboard.press('Escape'); await pg.wait_for_timeout(500)


async def set_highlight(pg, visible):
    """Show/hide GovMap's selection highlight (the unnamed top vector layer that tints the selected parcel or gush)."""
    return await pg.evaluate("""(v) => { let n = 0; window.__olMap.getLayers().getArray().forEach(l => {
        if (l.getZIndex() === 999 && !l.get('name') && l.getSource && l.getSource()) { l.setVisible(v); n++; } }); return n; }""", visible)


async def ortho_layer_year(pg):
    """Year of the aerial basemap from its layer name (e.g. 'ortho_2026'), or None."""
    names = await pg.evaluate("() => window.__olMap.getLayers().getArray().map(l => String(l.get('name') || ''))")
    return parse_ortho_layer_year(names)


def parse_ortho_layer_year(names):
    for n in names or []:
        m = re.match(r'ortho_(\d{4})$', n or '')
        if m:
            return int(m.group(1))
    return None


async def orthophoto_label(pg):
    """The aerial-photo vintage GovMap shows while the aerial basemap is on (e.g. '2026 אופק צילומי אוויר')."""
    try:
        txt = await pg.locator('body').inner_text()
    except Exception:
        return None
    return parse_orthophoto_label(txt)


def parse_orthophoto_label(text):
    m = re.search(r'(\d{4})\s*אופק צילומי אוויר', text or '') or re.search(r'אופק צילומי אוויר\s*(\d{4})', text or '')
    return int(m.group(1)) if m else None


async def settle(pg, ms=3500):
    try: await pg.wait_for_load_state('networkidle', timeout=15000)
    except Exception: pass
    await pg.wait_for_timeout(ms)


def is_pool_colour(r, g, b):
    """Pool water in GovMap orthophotos, excluding the bright-blue parcel lines and labels (b >= 235).

    Two looks: untinted frames (the tool hides the selection highlight) show pale cyan water, where green and
    blue are both well above red and close to each other; frames under the blue selection tint (older captures)
    show water bluer than green."""
    if b >= 235 or g <= 90:
        return False
    untinted = g > r + 20 and b > r + 20 and -15 <= b - g <= 40 and g > 120
    tinted = b > r + 45 and g > r + 25 and 15 <= b - g <= 90
    return untinted or tinted


def largest_pool_blob(im, box):
    """(largest 4-connected pool-coloured blob, all pool-coloured pixels) inside box, in pixels."""
    x0, y0, x1, y1 = [max(0, int(round(v))) for v in box]; x1 = min(x1, im.width); y1 = min(y1, im.height)
    px = im.load()
    mask = {(x, y) for y in range(y0, y1) for x in range(x0, x1) if is_pool_colour(*px[x, y])}
    seen, best = set(), 0
    for s0 in mask:
        if s0 in seen: continue
        stack, n = [s0], 0; seen.add(s0)
        while stack:
            x, y = stack.pop(); n += 1
            for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if q in mask and q not in seen: seen.add(q); stack.append(q)
        best = max(best, n)
    return best, len(mask)


def pool_verdict(m2):
    return 'pool' if m2 >= 8.0 else 'check' if m2 >= 3.0 else 'none'


DETAIL_ZOOM = 20          # GovMap's maximum aerial zoom (about 0.15 m/px); closer zooms only enlarge the same pixels
DETAIL_MARGIN = 0.12      # crop margin around the parcel box, as a share of its size
DETAIL_MIN_WIDTH = 1100   # the detail crop is enlarged (Lanczos) to at least this width for reading small cues


def detail_clip(c0, c1, margin=DETAIL_MARGIN, bounds=None):
    """Clip rectangle (page px) around a parcel box given its top-left c0 and bottom-right c1 pixels."""
    bounds = bounds or MAP_BOX
    bw, bh = c1[0] - c0[0], c1[1] - c0[1]
    x0 = max(bounds[0], c0[0] - margin * bw - 8); y0 = max(bounds[1], c0[1] - margin * bh - 8)
    x1 = min(bounds[2], c1[0] + margin * bw + 8); y1 = min(bounds[3], c1[1] + margin * bh + 8)
    return dict(x=x0, y=y0, width=max(1, x1 - x0), height=max(1, y1 - y0))


async def capture_detail(pg, bbox, path):
    """Tight aerial crop of the parcel at the native maximum zoom, enlarged for reading (no new detail is invented)."""
    from PIL import Image
    view = await pg.evaluate("() => { const v = window.__olMap.getView(); return [v.getCenter(), v.getZoom()]; }")
    c = [(bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2]
    await pg.evaluate("([c, z]) => { const v = window.__olMap.getView(); v.setCenter(c); v.setZoom(z); }", [c, DETAIL_ZOOM])
    await settle(pg, 3500)
    c0 = await pixel_of(pg, (bbox[0], bbox[3])); c1 = await pixel_of(pg, (bbox[2], bbox[1]))
    await pg.screenshot(path=path, clip=detail_clip(c0, c1))
    im = Image.open(path).convert('RGB')
    if im.width < DETAIL_MIN_WIDTH:
        k = DETAIL_MIN_WIDTH / im.width
        im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
        im.save(path)
    await pg.evaluate("([c, z]) => { const v = window.__olMap.getView(); v.setCenter(c); v.setZoom(z); }", view)
    await settle(pg, 2500)
    return path


async def capture_visual(pg, gp, bbox, outdir):
    """Fit view to bbox, screenshot streets + aerial frames of the same area, compose a panel."""
    from PIL import Image, ImageDraw, ImageFont
    g, p = gp.split('/')
    pad = [MAP_BOX[1] + 90, VIEW['width'] - MAP_BOX[2] + 90, 90, 90]          # top, right, bottom, left
    await pg.evaluate("([e, pad]) => window.__olMap.getView().fit(e, {padding: pad, maxZoom: 21})", [bbox, pad])
    await settle(pg)
    c0 = await pixel_of(pg, (bbox[0], bbox[3])); c1 = await pixel_of(pg, (bbox[2], bbox[1]))
    res = await pg.evaluate("() => window.__olMap.getView().getResolution()")
    lat = math.degrees(2 * math.atan(math.exp((bbox[1] + bbox[3]) / 2 / 6378137)) - math.pi / 2)
    m_per_px = res * math.cos(math.radians(lat))
    bw, bh = c1[0] - c0[0], c1[1] - c0[1]
    clip = dict(x=max(MAP_BOX[0], c0[0] - 0.35 * bw - 40), y=max(MAP_BOX[1], c0[1] - 0.35 * bh - 40))
    clip['width'] = min(MAP_BOX[2], c1[0] + 0.35 * bw + 40) - clip['x']
    clip['height'] = min(MAP_BOX[3], c1[1] + 0.35 * bh + 40) - clip['y']
    box = (c0[0] - clip['x'], c0[1] - clip['y'], c1[0] - clip['x'], c1[1] - clip['y'])
    f_st, f_ae = os.path.join(outdir, f'{g}_{p}_streets.png'), os.path.join(outdir, f'{g}_{p}_aerial.png')
    await pg.screenshot(path=f_st, clip=clip)
    await set_basemap(pg, 'תצלום אויר'); await settle(pg, 4500)
    await set_highlight(pg, False); await settle(pg, 1200)     # true colours: no selection tint over the parcel
    await pg.screenshot(path=f_ae, clip=clip)
    f_detail = await capture_detail(pg, bbox, os.path.join(outdir, f'{g}_{p}_aerial_detail.png'))
    ortho_year = await ortho_layer_year(pg) or await orthophoto_label(pg)
    if ortho_year is None:          # GovMap hides the photo-vintage label at the closest zooms: read it zoomed out
        await pg.evaluate("() => window.__olMap.getView().setZoom(17)"); await settle(pg, 2500)
        ortho_year = await orthophoto_label(pg)
    await set_highlight(pg, True)
    await set_basemap(pg, 'רחובות ומבנים')

    st, ae = Image.open(f_st).convert('RGB'), Image.open(f_ae).convert('RGB')
    # automatic cue: largest connected pool-coloured blob inside the parcel box (robust to the selection tint)
    blob_px, _ = largest_pool_blob(ae, box)
    pool_m2 = blob_px * m_per_px ** 2
    font = load_font(16)
    W, H = st.width + ae.width + 10, max(st.height, ae.height) + 34
    panel = Image.new('RGB', (W, H), 'white'); d = ImageDraw.Draw(panel)
    for i, im in enumerate((st, ae)):
        ox = i * (st.width + 10)
        panel.paste(im, (ox, 34))
        d.rectangle([ox + box[0], 34 + box[1], ox + box[2], 34 + box[3]], outline=(255, 200, 0), width=3)
    d.text((6, 8), f'{g}/{p}  scale {m_per_px:.3f} m/px  pool cue {pool_verdict(pool_m2)} ({pool_m2:.1f} m2)   '
                   f'left: streets + house numbers   right: aerial   yellow = parcel bounding box', fill='black', font=font)
    f_panel = os.path.join(outdir, f'{g}_{p}_panel.png'); panel.save(f_panel)
    return dict(panel=f_panel, streets=f_st, aerial=f_ae, m_per_px=round(m_per_px, 4), parcel_box_px=[round(v) for v in box],
                pool_like_m2=round(pool_m2, 1), pool_cue=pool_verdict(pool_m2), orthophoto_year=ortho_year,
                aerial_detail=f_detail)


async def lookup(pg, item, visual_dir):
    out = {'query': item}
    extent = []

    async def grab_extent(r):
        if 'layers/extent' in r.url:
            try: extent.append(await r.text())
            except Exception: pass
    pg.on('response', grab_extent)
    if item.startswith('addr:'):
        q = item[5:].strip(); want = None
    else:
        g, p = item.split('/'); q = f'גוש {g} חלקה {p}'; want = (g, p)
    hit, raw = await search(pg, q)
    raws = [raw]
    if want is None and (not hit or hit.get('type') != 'address'):      # retry town-first ("<town> <street> <number>")
        words = q.split(); town = words[-1]; q2 = ' '.join([town] + words[:-1])
        await pg.goto('https://www.govmap.gov.il/', wait_until='networkidle', timeout=90000); await pg.wait_for_timeout(2500)
        hit2, raw2 = await search(pg, q2)
        raws.append(raw2)
        used = bool(hit2 and hit2.get('type') == 'address')
        out['town_first_retry'] = {'query': q2, 'result_type': hit2.get('type') if hit2 else None, 'used': used}
        if used:
            hit, raw = hit2, raw2
    if want is None:
        out['address_candidates'] = address_candidates(raws)
    out['search_result'] = {k: hit[k] for k in ('id', 'text', 'type', 'shape') if k in hit} if hit else None
    if not hit:
        out['error'] = 'no search result'; out['suggestions'] = raw.get('suggestions')
        pg.remove_listener('response', grab_extent); return out
    if want is None and hit.get('type') != 'address':
        out['warning'] = f"search returned a {hit.get('type')}, not an exact address; card is for the clicked point"
    await pg.wait_for_timeout(6000)
    if want is None:
        await enable_layer(pg, 'חלקות'); await settle(pg, 1500)
    parcel, cards, pt = await read_card_at(pg, parse_point(hit.get('shape')), want)
    out.update(parcel_card=parcel, block_card=block_card(cards, parcel), all_cards=cards, clicked_px=pt)
    pg.remove_listener('response', grab_extent)
    if visual_dir and parcel:
        gp = f"{parcel['מספר גוש']}/{parcel['חלקה']}"
        bbox = parse_bbox(extent[-1]) if extent and want else None
        if bbox is None:     # address items: re-search the resolved parcel to get its extent
            extent.clear(); pg.on('response', grab_extent)
            await search(pg, f"גוש {parcel['מספר גוש']} חלקה {parcel['חלקה']}"); await pg.wait_for_timeout(5000)
            pg.remove_listener('response', grab_extent)
            bbox = parse_bbox(extent[-1]) if extent else None
        if bbox:
            out['bbox_3857'] = bbox
            out['visual'] = await capture_visual(pg, gp, bbox, visual_dir)
        else:
            out['visual_error'] = 'no parcel extent returned'
    shot = re.sub(r'[^\w-]+', '_', item)
    await pg.screenshot(path=f'shots/{shot}.png')
    return out


async def gush_lookup(pg, gush, visual_dir, n=5, marks=()):
    """Phase 1 boundary check for one gush: which local authorities / neighbourhoods lie inside it.

    marks: [(label, xy or None)] parcels to mark on the frame; entries without a point are looked up by a
    parcel search first (label must be "GUSH/PARCEL")."""
    out = {'query': f'gush:{gush}'}
    resolved = []
    for label, xy in marks:
        if xy is None and visual_dir:
            g, p = label.split('/')
            hit, _ = await search(pg, f'גוש {g} חלקה {p}'); await pg.wait_for_timeout(2500)
            xy = parse_point(hit.get('shape')) if hit and hit.get('type') == 'parcel' else None
            if xy is None:
                out.setdefault('mark_errors', []).append(f'{label}: parcel not found')
                continue
        if xy is not None:
            resolved.append((label, xy))
    extent = []

    async def grab_extent(r):
        if 'layers/extent' in r.url:
            try: extent.append(await r.text())
            except Exception: pass
    for layer in ('רשויות מקומיות', 'שכונות'):          # switch on BEFORE the search: toggling later drops the gush highlight
        await enable_layer(pg, layer); await settle(pg, 1000)
    pg.on('response', grab_extent)
    hit, raw = await search(pg, f'גוש {gush}')
    await pg.wait_for_timeout(5000)
    pg.remove_listener('response', grab_extent)
    out['search_result'] = {k: hit[k] for k in ('id', 'text', 'type', 'shape') if k in hit} if hit else None
    bbox = parse_bbox(extent[-1]) if extent else None
    if not hit or hit.get('type') != 'block' or not bbox:
        out['error'] = 'gush not found or no extent returned'; return out
    out['bbox_3857'] = bbox
    pad = [MAP_BOX[1] + 60, VIEW['width'] - MAP_BOX[2] + 60, 60, 60]
    await pg.evaluate("([e, pad]) => window.__olMap.getView().fit(e, {padding: pad})", [bbox, pad])
    await settle(pg, 3000)
    if visual_dir:
        out['visual'] = await capture_gush_frames(pg, gush, bbox, visual_dir, resolved)
    samples, block = [], None
    for xy in grid_points(bbox, n):
        p = await pixel_of(pg, xy)
        if not p or not (MAP_BOX[0] < p[0] < MAP_BOX[2] and MAP_BOX[1] < p[1] < MAP_BOX[3]):
            continue
        try:
            async with pg.expect_response(lambda r: 'entitiesByPoint' in r.url, timeout=15000) as resp:
                await pg.mouse.click(*p)
            cards = cards_from(await (await resp.value).json())
        except Exception:
            continue
        samples.append(cards)
        if block is None:
            block = next((c for c in cards if c.get('_layer') == 'גושים' and str(c.get('מספר גוש')) == str(gush)), None)
        await pg.wait_for_timeout(700)
    out['block_card'] = block
    out['boundary_check'] = summarize_gush_samples(gush, samples)
    await pg.screenshot(path=f'shots/gush_{gush}.png')
    out['note'] = ('Interior samples only; the רשויות מקומיות layer is not fully statutory. Confirm parcel ranges '
                   'with the user and the Tax Authority יישוב labels (SKILL.md Phase 1 boundary check).')
    return out


async def capture_gush_frames(pg, gush, bbox, outdir, marks=()):
    """Streets (with authority + neighbourhood boundaries) and aerial frames of the fitted gush view, side by side.

    marks: [(label, (x, y) EPSG:3857)] drawn as red markers on both frames (e.g. the subject parcel)."""
    from PIL import Image, ImageDraw
    clip = dict(x=MAP_BOX[0], y=MAP_BOX[1], width=MAP_BOX[2] - MAP_BOX[0], height=MAP_BOX[3] - MAP_BOX[1])
    f_st, f_ae = os.path.join(outdir, f'gush_{gush}_streets.png'), os.path.join(outdir, f'gush_{gush}_aerial.png')
    await pg.screenshot(path=f_st, clip=clip)
    await set_basemap(pg, 'תצלום אויר'); await settle(pg, 4500)
    await pg.screenshot(path=f_ae, clip=clip)
    ortho_year = await ortho_layer_year(pg) or await orthophoto_label(pg)
    await set_basemap(pg, 'רחובות ומבנים'); await settle(pg, 1500)
    c0 = await pixel_of(pg, (bbox[0], bbox[3])); c1 = await pixel_of(pg, (bbox[2], bbox[1]))
    box = (c0[0] - clip['x'], c0[1] - clip['y'], c1[0] - clip['x'], c1[1] - clip['y'])
    placed = []
    for label, xy in marks:
        px = await pixel_of(pg, xy)
        if not px:
            continue
        mx, my = px[0] - clip['x'], px[1] - clip['y']
        placed.append({'label': label, 'xy_3857': list(xy), 'frame_px': [round(mx), round(my)],
                       'in_frame': 0 <= mx < clip['width'] and 0 <= my < clip['height']})
    st, ae = Image.open(f_st).convert('RGB'), Image.open(f_ae).convert('RGB')
    panel = Image.new('RGB', (st.width + ae.width + 10, max(st.height, ae.height) + 34), 'white'); d = ImageDraw.Draw(panel)
    for i, im in enumerate((st, ae)):
        ox = i * (st.width + 10); panel.paste(im, (ox, 34))
        d.rectangle([ox + box[0], 34 + box[1], ox + box[2], 34 + box[3]], outline=(255, 200, 0), width=3)
        for m in placed:
            if not m['in_frame']:
                continue
            x, y = ox + m['frame_px'][0], 34 + m['frame_px'][1]
            d.ellipse([x - 11, y - 11, x + 11, y + 11], outline=(230, 0, 0), width=4)
            d.line([x - 18, y, x + 18, y], fill=(230, 0, 0), width=2); d.line([x, y - 18, x, y + 18], fill=(230, 0, 0), width=2)
            d.text((x + 14, y - 26), m['label'], fill=(230, 0, 0), font=load_font(16))
    d.text((6, 8), f'gush {gush}: highlighted polygon = gush; brown = local-authority boundary; blue = neighbourhoods; '
                   f'yellow = gush bounding box; red = marked parcel(s)', fill='black', font=load_font(15))
    f_panel = os.path.join(outdir, f'gush_{gush}_panel.png'); panel.save(f_panel)
    return dict(panel=f_panel, streets=f_st, aerial=f_ae, gush_box_px=[round(v) for v in box], orthophoto_year=ortho_year,
                marks=placed)


async def main(outp, items, visual_dir):
    os.makedirs('shots', exist_ok=True)
    if visual_dir: os.makedirs(visual_dir, exist_ok=True)
    from playwright.async_api import async_playwright
    marks = [m[5:] for m in items if m.startswith('mark:')]
    items = [it for it in items if not it.startswith('mark:')]
    items = [it for it in items if not it.startswith('gush:')] + [it for it in items if it.startswith('gush:')]
    found = {}                                           # gush -> [(label, xy)] from parcel / address items
    res = []
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        pg = await b.new_page(locale='he-IL', viewport=VIEW)
        for it in items:
            await pg.goto('https://www.govmap.gov.il/', wait_until='networkidle', timeout=90000)
            await pg.wait_for_timeout(2500)
            try:
                if it.startswith('gush:'):
                    g = it[5:].strip()
                    auto = found.get(g, [])
                    explicit = [(m, None) for m in marks if m.split('/')[0] == g and m not in {a for a, _ in auto}]
                    r = await gush_lookup(pg, g, visual_dir, marks=auto + explicit)
                else:
                    r = await lookup(pg, it, visual_dir)
                    pc, sr = r.get('parcel_card'), r.get('search_result') or {}
                    if pc and parse_point(sr.get('shape')):
                        found.setdefault(str(pc['מספר גוש']), []).append(
                            (f"{pc['מספר גוש']}/{pc['חלקה']}", parse_point(sr.get('shape'))))
            except Exception as ex:
                r = {'query': it, 'error': str(ex)[:300]}
            res.append(r)
            pc = r.get('parcel_card')
            brief = {k: pc.get(k) for k in ('מספר גוש', 'חלקה', 'שטח רשום (מ"ר)')} if pc else r.get('error')
            if r.get('boundary_check'):
                bc = r['boundary_check']; brief = {'authorities': bc['authorities_interior'], 'crosses': bc['crosses_authority'],
                                                   'needs_review': bc['needs_review']}
            vis = r.get('visual', {})
            print(it, '->', json.dumps(brief, ensure_ascii=False), ('| pool-like %.1f m2' % vis['pool_like_m2']) if vis.get('pool_like_m2') is not None else '')
            json.dump(res, open(outp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)       # save as we go
            await pg.wait_for_timeout(2000)
        await b.close()


def rescore(path):
    """Recompute the pool cue for an existing out.json from its saved aerial frames (no browser)."""
    res = json.load(open(path, encoding='utf-8'))
    for r in res:
        v = r.get('visual')
        if not v or 'parcel_box_px' not in v: continue        # gush entries have no parcel box
        from PIL import Image
        blob, _ = largest_pool_blob(Image.open(v['aerial']).convert('RGB'), v['parcel_box_px'])
        v['pool_like_m2'] = round(blob * v['m_per_px'] ** 2, 1); v['pool_cue'] = pool_verdict(v['pool_like_m2']); v.pop('pool_flag', None)
        print(r['query'], v['pool_cue'], v['pool_like_m2'])
    json.dump(res, open(path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    mode, path, items, vdir = parse_args(sys.argv[1:])
    if mode == 'help':
        print(USAGE); sys.exit(0 if sys.argv[1:2] in (['-h'], ['--help']) else 2)
    if mode == 'rescore':
        rescore(path); sys.exit(0)
    asyncio.run(main(path, items, vdir))
