"""Hourly weather for the itinerary.

python3 weather.py            fetch the forecast, save weather.json, rebuild index.html
python3 weather.py --backup   the same, but do nothing if weather.json is under 50 minutes old

weather.json holds the hourly forecast per place. build.py turns it into one line per stop,
so a stop that is added or moved later still gets the right hour. Days that have passed
keep their last forecast. Forecast data: Open-Meteo.com (CC BY 4.0).
"""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, 'weather.json')
API = 'https://api.open-meteo.com/v1/forecast'
FIELDS = ['temperature_2m', 'precipitation_probability', 'precipitation', 'snowfall', 'weather_code']
JST = dt.timezone(dt.timedelta(hours=9))
HKT = dt.timezone(dt.timedelta(hours=8))
SLOT_ORDER = {'am': 0, 'pm': 1, 'eve': 2}
SLOT_FROM = {'am': 8 * 60, 'pm': 13 * 60, 'eve': 18 * 60}
WET_PROB = 30     # show rain or snow from this chance (%) ...
WET_MM = 0.2      # ... or when the forecast itself has at least this much falling


def load(path, default=None):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return default


PLACES = load(os.path.join(HERE, 'places.json'))


# ---------- which place and which minutes a stop covers ----------
def match_place(text):
    """The place whose keyword comes first in the text ("Oyama Station, Tochigi" is Oyama)."""
    best = None
    for p in PLACES['places']:
        for k in p['match']:
            i = (text or '').find(k)
            if i >= 0 and (best is None or i < best[0]):
                best = (i, p['name'])
    return best[1] if best else None


def minutes(t):
    m = re.match(r'^(\d{1,2}):(\d{2})$', str(t or ''))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def day_plan(trip, items, date):
    """[(item, place, start, end)] for one day, in order. Flights are left out."""
    seq = sorted((i for i in items if i.get('date') == date),
                 key=lambda i: (SLOT_ORDER.get(i.get('slot'), 0), i.get('order', 0)))
    region = next((r['name'] for r in trip.get('regions', [])
                   if r['id'] == trip.get('days', {}).get(date, {}).get('night')), '')
    default = PLACES['region_default'].get(region)
    out = []
    for k, it in enumerate(seq):
        if it.get('mode') == 'flight':
            continue
        later = [minutes(x.get('start')) for x in seq[k + 1:] if minutes(x.get('start')) is not None]
        start, end = minutes(it.get('start')), minutes(it.get('end'))
        if start is None:      # no time given: right after the stop before, or the hour before the next one
            before = [minutes(x.get('end')) or minutes(x.get('start')) + 60
                      for x in seq[:k] if minutes(x.get('start')) is not None]
            slot = SLOT_FROM.get(it.get('slot'), 8 * 60)
            start = max(before[-1], slot) if before else (later[0] - 60 if later else slot)
        if end is None or end <= start:
            nxt = next((t for t in later if t > start), None)
            end = min(start + 90, nxt) if nxt else start + 90
        if it.get('type') == 'transit':
            place = match_place(it.get('from')) or match_place(it.get('title'))
        else:
            place = match_place(it.get('area')) or match_place(it.get('place'))
            if not place:      # e.g. breakfast at the hotel: where the next ride starts
                ride = next((x for x in seq[k + 1:] if x.get('type') == 'transit'), None)
                place = match_place(ride.get('from')) if ride else None
        out.append((it, place or default, start, min(end, 24 * 60 - 1)))
    return out


# ---------- one stop's forecast ----------
def stop_weather(hours, date, start, end, moving):
    """hours: {'2027-01-05T09:00': [temp, prob, mm, snow cm, code]}. Returns None without data."""
    base = dt.datetime.fromisoformat(date)

    def at(minute):
        return hours.get((base + dt.timedelta(minutes=minute)).strftime('%Y-%m-%dT%H:00'))

    def temp(minute):
        a, b = at(minute), at(minute + 60)
        if not a or a[0] is None:
            return None
        if not b or b[0] is None:
            return a[0]
        return a[0] + (b[0] - a[0]) * (minute % 60) / 60

    stops = [start] if moving else [start, *range(start - start % 60 + 60, end, 60), end]
    temps = [t for t in map(temp, stops) if t is not None]
    if not temps:
        return None
    lo, hi = round(min(temps)), round(max(temps))
    label = lambda n: ('−' if n < 0 else '') + str(abs(n))
    out = {'t': label(lo) + '°' if hi - lo < 2 else label(lo) + '～' + label(hi) + '°'}

    # the API's rain, snow and chance at 10:00 cover 9:00 to 10:00
    rows = [r for r in (at(m + 60) for m in range(start - start % 60, max(end, start + 1), 60)) if r]
    prob = max((r[1] for r in rows if r[1] is not None), default=None)
    mm = sum(r[2] or 0 for r in rows)
    snow = sum(r[3] or 0 for r in rows)
    if prob is not None:
        out['p'] = round(prob)
    if (prob or 0) >= WET_PROB or mm >= WET_MM:
        if mm >= 0.1:
            share = min(1, snow / 0.7 / mm)          # 0.7 cm of snow is about 1 mm of water
            kind = '落雪' if share > 0.7 else '雨夾雪' if share > 0 else '落雨'
        else:                                        # only a chance so far: judge by temperature
            kind = '落雪' if min(temps) <= 0.5 else '落雨或雪' if min(temps) <= 2.5 else '落雨'
        out['k'] = 'rain' if kind == '落雨' else 'snow'
        out['w'] = '%s %d%%' % (kind, round(prob)) if (prob or 0) >= WET_PROB else '可能' + kind
    return out


def for_page(doc):
    """What build.py puts in the page: {'updated', 'label', 'items': {id: {t, p, k, w}}}."""
    store = load(STORE)
    if not store:
        return None
    plan = current_plan(doc)
    items = {}
    for date in trip_dates(plan['trip']):
        for it, place, start, end in day_plan(plan['trip'], plan['items'], date):
            hours = store['places'].get(place)
            w = stop_weather(hours, date, start, end, it.get('type') == 'transit') if hours else None
            if w:
                items[it['id']] = w
    t = dt.datetime.fromisoformat(store['updated']).astimezone(HKT)
    label = '%d/%d %d:%02d %s' % (t.day, t.month, t.hour % 12 or 12, t.minute, 'am' if t.hour < 12 else 'pm')
    return {'updated': store['updated'], 'label': label, 'items': items}


# ---------- fetching ----------
def current_plan(doc):
    plans = doc.get('plans') or [{'id': 'p1', 'trip': doc.get('trip', {}), 'items': doc.get('items', [])}]
    return next((p for p in plans if p.get('id') == doc.get('cur')), plans[0])


def trip_dates(trip):
    a, b = dt.date.fromisoformat(trip['start']), dt.date.fromisoformat(trip['end'])
    return [(a + dt.timedelta(days=n)).isoformat() for n in range((b - a).days + 1)]


def fetch(places, first, last):
    url = API + '?' + urllib.parse.urlencode({
        'latitude': ','.join(str(p['lat']) for p in places), 'longitude': ','.join(str(p['lon']) for p in places),
        'hourly': ','.join(FIELDS), 'timezone': 'Asia/Tokyo', 'start_date': first, 'end_date': last}, safe=',/')
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'itinerary-weather'}), timeout=40) as r:
                got = json.load(r)
            got = got if isinstance(got, list) else [got]
            assert len(got) == len(places), 'places missing from the answer'
            return got
        except Exception as e:
            print('try %d failed: %s' % (attempt + 1, e))
            if attempt == 4:
                raise
            time.sleep(15 * (attempt + 1))


def update():
    import build
    page = os.path.join(HERE, 'index.html')
    doc = build.read_doc(open(page, encoding='utf-8').read())
    plan = current_plan(doc)
    store = load(STORE, {'updated': '', 'places': {}})
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    if '--backup' in sys.argv and store['updated'] and now - dt.datetime.fromisoformat(store['updated']) < dt.timedelta(minutes=50):
        return print('already updated at', store['updated'])
    today = now.astimezone(JST).date().isoformat()
    dates = [d for d in trip_dates(plan['trip']) if d >= today]
    limit = (dt.date.fromisoformat(today) + dt.timedelta(days=15)).isoformat()
    dates = [d for d in dates if d <= limit]
    if not dates:
        return print('the trip is over (or still too far off): nothing to update')
    names = {place for d in trip_dates(plan['trip']) for _, place, _, _ in day_plan(plan['trip'], plan['items'], d) if place}
    places = [p for p in PLACES['places'] if p['name'] in names]
    for p, got in zip(places, fetch(places, dates[0], dates[-1])):
        h = got['hourly']
        old = {k: v for k, v in store['places'].get(p['name'], {}).items() if k[:10] < dates[0]}
        new = {t: [h[f][i] for f in FIELDS] for i, t in enumerate(h['time'])}
        assert sum(v[0] is not None for v in new.values()) >= 20, 'no temperatures for ' + p['name']
        store['places'][p['name']] = {**old, **new}
    store['updated'] = now.isoformat()
    with open(STORE, 'w', encoding='utf-8') as f:
        json.dump(store, f, ensure_ascii=False, separators=(',', ':'), sort_keys=True)
    build.build(page, page)
    wx = for_page(doc)
    print('updated %s | %s to %s | %d places | %d stops' % (wx['label'], dates[0], dates[-1], len(places), len(wx['items'])))


if __name__ == '__main__':
    update()
