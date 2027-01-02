"""Weather for the itinerary, from the Japan Meteorological Agency (JMA).

python3 weather.py            fetch JMA's forecasts for every day of the trip, save weather.json, rebuild index.html
python3 weather.py --backup   the same, but do nothing if the last such update worked and is under 50 minutes old
python3 weather.py --today    refresh today's forecast only (Japan date); the other days stay as they are

What JMA publishes, and how each stop uses it:
  today and tomorrow   the 3-hourly area forecast (地域時系列予報): the temperature at the area's
                       forecast point and the weather per 3 hours, plus the chance of
                       precipitation per 6 hours from the prefectural forecast (府県天気予報)
  the days after       the weekly forecast (週間天気予報): one weather, one chance of precipitation
                       and one high and low per day. The temperature at a stop's time is then an
                       estimate between that low and high, and is marked 約.
Days that have passed keep their last forecast.

Source: Japan Meteorological Agency website (https://www.jma.go.jp/), processed for this page.
"""
import datetime as dt
import json
import math
import os
import re
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, 'weather.json')
JMA = 'https://www.jma.go.jp/bosai/'
JMA_PAGE = 'https://www.jma.go.jp/bosai/forecast/'
JST = dt.timezone(dt.timedelta(hours=9))
HKT = dt.timezone(dt.timedelta(hours=8))
SLOT_ORDER = {'am': 0, 'pm': 1, 'eve': 2}
SLOT_FROM = {'am': 8 * 60, 'pm': 13 * 60, 'eve': 18 * 60}
WET_POP = 30      # show rain or snow from this chance of precipitation (%)
BACK_BY = 21 * 60 # back at the hotel by 9 pm by default, on every day but the first and the last

# JMA's forecast weather codes (天気予報用テロップ番号)
TELOPS = {
    '100': '晴', '101': '晴時々曇', '102': '晴一時雨', '103': '晴時々雨', '104': '晴一時雪', '105': '晴時々雪',
    '106': '晴一時雨か雪', '107': '晴時々雨か雪', '108': '晴一時雨か雷雨', '110': '晴後時々曇', '111': '晴後曇',
    '112': '晴後一時雨', '113': '晴後時々雨', '114': '晴後雨', '115': '晴後一時雪', '116': '晴後時々雪',
    '117': '晴後雪', '118': '晴後雨か雪', '119': '晴後雨か雷雨', '120': '晴朝夕一時雨', '121': '晴朝の内一時雨',
    '122': '晴夕方一時雨', '123': '晴山沿い雷雨', '124': '晴山沿い雪', '125': '晴午後は雷雨', '126': '晴昼頃から雨',
    '127': '晴夕方から雨', '128': '晴夜は雨', '130': '朝の内霧後晴', '131': '晴明け方霧', '132': '晴朝夕曇',
    '140': '晴時々雨で雷を伴う', '160': '晴一時雪か雨', '170': '晴時々雪か雨', '181': '晴後雪か雨',
    '200': '曇', '201': '曇時々晴', '202': '曇一時雨', '203': '曇時々雨', '204': '曇一時雪', '205': '曇時々雪',
    '206': '曇一時雨か雪', '207': '曇時々雨か雪', '208': '曇一時雨か雷雨', '209': '霧', '210': '曇後時々晴',
    '211': '曇後晴', '212': '曇後一時雨', '213': '曇後時々雨', '214': '曇後雨', '215': '曇後一時雪',
    '216': '曇後時々雪', '217': '曇後雪', '218': '曇後雨か雪', '219': '曇後雨か雷雨', '220': '曇朝夕一時雨',
    '221': '曇朝の内一時雨', '222': '曇夕方一時雨', '223': '曇日中時々晴', '224': '曇昼頃から雨', '225': '曇夕方から雨',
    '226': '曇夜は雨', '228': '曇昼頃から雪', '229': '曇夕方から雪', '230': '曇夜は雪', '231': '曇海上海岸は霧か霧雨',
    '240': '曇時々雨で雷を伴う', '250': '曇時々雪で雷を伴う', '260': '曇一時雪か雨', '270': '曇時々雪か雨',
    '281': '曇後雪か雨',
    '300': '雨', '301': '雨時々晴', '302': '雨時々止む', '303': '雨時々雪', '304': '雨か雪', '306': '大雨',
    '308': '雨で暴風を伴う', '309': '雨一時雪', '311': '雨後晴', '313': '雨後曇', '314': '雨後時々雪', '315': '雨後雪',
    '316': '雨か雪後晴', '317': '雨か雪後曇', '320': '朝の内雨後晴', '321': '朝の内雨後曇', '322': '雨朝晩一時雪',
    '323': '雨昼頃から晴', '324': '雨夕方から晴', '325': '雨夜は晴', '326': '雨夕方から雪', '327': '雨夜は雪',
    '328': '雨一時強く降る', '329': '雨一時霙', '340': '雪か雨', '350': '雨で雷を伴う', '361': '雪か雨後晴',
    '371': '雪か雨後曇',
    '400': '雪', '401': '雪時々晴', '402': '雪時々止む', '403': '雪時々雨', '405': '大雪', '406': '風雪強い',
    '407': '暴風雪', '409': '雪一時雨', '411': '雪後晴', '413': '雪後曇', '414': '雪後雨', '420': '朝の内雪後晴',
    '421': '朝の内雪後曇', '422': '雪昼頃から雨', '423': '雪夕方から雨', '425': '雪一時強く降る', '426': '雪後霙',
    '427': '雪一時霙', '450': '雪で雷を伴う',
}
TELOP_BASE = {'1': '晴', '2': '曇', '3': '雨', '4': '雪'}
TO_ZH = [('朝の内', '早上'), ('朝夕', '早晚'), ('朝晩', '早晚'), ('明け方', '黎明'), ('昼頃から', '中午起'),
         ('夕方から', '傍晚起'), ('夕方', '傍晚'), ('夜は', '夜晚'), ('午後は', '下午'), ('日中', '日間'), ('山沿い', '山邊'),
         ('海上海岸は', '沿海'), ('で雷を伴う', '有雷'), ('で暴風を伴う', '有暴風'), ('一時強く降る', '短暫轉大'),
         ('風雪強い', '風雪強'), ('時々止む', '間中停'), ('後時々', '轉間中'), ('後一時', '轉短暫'), ('時々', '間中'),
         ('一時', '短暫'), ('後', '轉'), ('霧雨', '毛毛雨'), ('霙', '雨夾雪'), ('か', '或'), ('曇', '多雲')]


def load(path, default=None):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return default


PLACES = load(os.path.join(HERE, 'places.json'))


def telop(code):
    return TELOPS.get(str(code or '')) or TELOP_BASE.get(str(code or '')[:1], '')


def telop_zh(code):
    text = telop(code)
    for a, b in TO_ZH:
        text = text.replace(a, b)
    text = re.sub(r'(間中|短暫)(雨|雪)', r'\1有\2', text)
    return re.sub(r'(?<=[晴雲雨雪霧])(早上|早晚|黎明|中午起|傍晚起|傍晚|夜晚|下午|日間|山邊|沿海|間中|短暫|轉)', r'，\1', text)


def deg(n):
    n = int(round(n))
    return ('−' if n < 0 else '') + str(abs(n))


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


def area_of(place):
    return next((p['area'] for p in PLACES['places'] if p['name'] == place), None)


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


def current_plan(doc):
    plans = doc.get('plans') or [{'id': 'p1', 'trip': doc.get('trip', {}), 'items': doc.get('items', [])}]
    return next((p for p in plans if p.get('id') == doc.get('cur')), plans[0])


def trip_dates(trip):
    a, b = dt.date.fromisoformat(trip['start']), dt.date.fromisoformat(trip['end'])
    return [(a + dt.timedelta(days=n)).isoformat() for n in range((b - a).days + 1)]


def shift(date, days):
    return (dt.date.fromisoformat(date) + dt.timedelta(days=days)).isoformat()


# ---------- reading JMA's files ----------
def num(v):
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return None


def at(values, i):
    v = values[i] if values and i < len(values) else ''
    return None if v in ('', None) else v


def read_office(doc, area, office, point=''):
    """The prefectural forecast file: weather per day, chance of precipitation, high and low."""
    out = {'days': {}, 'pops': {}, 'issued_short': '', 'issued_week': '', 'week_point': ''}

    def pick(areas, *codes):
        for c in codes:
            for a in areas:
                if a.get('area', {}).get('code') == c:
                    return a
        return areas[0]

    short = doc[0] if len(doc) > 0 else {}
    week = doc[1] if len(doc) > 1 else {}
    out['issued_short'], out['issued_week'] = short.get('reportDatetime', ''), week.get('reportDatetime', '')
    for ts in week.get('timeSeries', []):        # the weekly forecast first: the short one below is newer
        dates, areas = [t[:10] for t in ts.get('timeDefines', [])], ts.get('areas') or []
        if not areas:
            continue
        if 'weatherCodes' in areas[0]:
            a = pick(areas, area, office)
            for i, d in enumerate(dates):
                day = out['days'].setdefault(d, {})
                if at(a.get('weatherCodes'), i):
                    day['code'] = str(a['weatherCodes'][i])
                if num(at(a.get('pops'), i)) is not None:
                    day['pop'] = num(a['pops'][i])
        elif 'tempsMax' in areas[0] or 'tempsMin' in areas[0]:
            a = areas[0]
            out['week_point'] = a.get('area', {}).get('name', '')
            for i, d in enumerate(dates):
                day = out['days'].setdefault(d, {})
                for key, field in (('max', 'tempsMax'), ('min', 'tempsMin')):
                    if num(at(a.get(field), i)) is not None:
                        day[key] = num(a[field][i])
    for ts in short.get('timeSeries', []):
        times, areas = ts.get('timeDefines', []), ts.get('areas') or []
        if not areas:
            continue
        if 'weatherCodes' in areas[0]:
            a = pick(areas, area)
            for i, t in enumerate(times):
                if at(a.get('weatherCodes'), i):
                    out['days'].setdefault(t[:10], {})['code'] = str(a['weatherCodes'][i])
        elif 'pops' in areas[0]:
            a = pick(areas, area)
            for i, t in enumerate(times):
                if num(at(a.get('pops'), i)) is not None:
                    out['pops'][t[:16]] = num(a['pops'][i])
        elif 'temps' in areas[0]:      # 00:00 carries the morning low, 09:00 the daytime high
            a = next((x for x in areas if x.get('area', {}).get('name') == point), areas[0])
            got = {}
            for i, t in enumerate(times):
                key = {'00': 'min', '09': 'max'}.get(t[11:13])
                if key and num(at(a.get('temps'), i)) is not None:
                    got.setdefault(t[:10], {})[key] = num(a['temps'][i])
            for d, v in got.items():
                if 'min' in v and 'max' in v and v['min'] >= v['max']:
                    del v['min']       # once the morning has passed, JMA repeats the high in the low's place
                out['days'].setdefault(d, {}).update(v)
    if not out['days']:
        raise ValueError('no forecast days in the file')
    return out


def read_timeseries(doc):
    """The 3-hourly area forecast file: weather per 3 hours, temperature at the forecast point."""
    out = {'point': '', 'issued': doc.get('reportDateTime', ''), 't3': {}, 'w3': {}, 'days': {}}
    a = doc.get('areaTimeSeries') or {}
    for td, w in zip(a.get('timeDefines', []), a.get('weather', [])):
        if w:
            out['w3'][td['dateTime'][:16]] = w
    p = doc.get('pointTimeSeries') or {}
    out['point'] = p.get('pointNameJP', '')
    times = [td['dateTime'][:16] for td in p.get('timeDefines', [])]
    for t, v in zip(times, p.get('temperature', [])):
        if isinstance(v, (int, float)):
            out['t3'][t] = v
    for key in ('max', 'min'):
        for t, v in zip(times, p.get(key + 'Temperature', [])):
            if isinstance(v, (int, float)):
                out['days'].setdefault(t[:10], {})[key] = v
    if not out['t3']:
        raise ValueError('no 3-hourly temperatures in the file')
    return out


# ---------- temperature and rain or snow at a stop ----------
COOLING = [(14, 1), (15, .95), (16, .82), (17, .64), (18, .5), (19, .4), (20, .33), (21, .27), (22, .21), (23, .16), (24, .12)]


def estimate(area, date, minute):
    """Between the day's low and high: lowest around 6:30, highest around 2 pm, then cooling towards the next morning's low."""
    days = area.get('days', {})
    lo, hi = days.get(date, {}).get('min'), days.get(date, {}).get('max')
    if lo is None or hi is None:
        return None
    h = minute / 60
    if h <= 6.5:
        before = days.get(shift(date, -1), {}).get('max', hi)
        return lo + (before - lo) * 0.12 * (1 - h / 6.5)
    if h <= 14:
        return lo + (hi - lo) * 0.5 * (1 - math.cos(math.pi * (h - 6.5) / 7.5))
    nxt = days.get(shift(date, 1), {}).get('min', lo)
    (h0, f0), (h1, f1) = next((a, b) for a, b in zip(COOLING, COOLING[1:]) if h <= b[0])
    return nxt + (hi - nxt) * (f0 + (f1 - f0) * (h - h0) / (h1 - h0))


def forecast_points(area, date):
    """JMA's 3-hourly temperatures around one day, with the day's high and low put back in between them."""
    t3 = area.get('t3', {})
    base = dt.datetime.fromisoformat(date)
    pts = {}
    for key, v in t3.items():
        m = (dt.datetime.fromisoformat(key) - base).total_seconds() / 60
        if 0 <= m <= 24 * 60:
            pts[m] = v
    day = area.get('days', {}).get(date, {})
    if 'max' in day and 720 in pts and 900 in pts and day['max'] >= max(pts[720], pts[900]):
        pts[840] = day['max']                      # the high falls around 2 pm, between the 12:00 and 15:00 values
    if 'min' in day and 360 in pts and 540 in pts and day['min'] < min(pts[360], pts[540]):
        pts[390] = day['min']
    return sorted(pts.items())


def temperature(area, date, minute, pts):
    """(temperature, True if it is JMA's own 3-hourly forecast rather than an estimate)"""
    for (m0, v0), (m1, v1) in zip(pts, pts[1:]):
        if m0 <= minute <= m1 and m1 - m0 <= 180:
            return v0 + (v1 - v0) * (minute - m0) / (m1 - m0), True
    return estimate(area, date, minute), False


def kind_from(text, lo):
    """落雨, 落雪 or 落雨或雪, from JMA's wording; with no wording, from how cold it is."""
    if '雪' in text and '雨' in text:
        return '落雨或雪'
    if '雪' in text or '霙' in text:
        return '落雪'
    if '雨' in text:
        return '落雨'
    return '落雪' if lo is not None and lo <= 1 else '落雨或雪' if lo is not None and lo <= 3 else '落雨'


def day_pop(area, date):
    blocks = [v for k, v in area.get('pops', {}).items() if k[:10] == date]
    return max(blocks) if blocks else area.get('days', {}).get(date, {}).get('pop')


def stop_weather(area, date, start, end, moving):
    pts = forecast_points(area, date)
    marks = [start] if moving else [start, *range(start - start % 60 + 60, end, 60), end]
    got = [x for x in (temperature(area, date, m, pts) for m in marks) if x[0] is not None]
    if not got:
        return None
    temps, official = [t for t, _ in got], all(ok for _, ok in got)
    lo, hi = round(min(temps)), round(max(temps))
    out = {'t': ('' if official else '約') + (deg(lo) + '°' if hi - lo < 2 else deg(lo) + '～' + deg(hi) + '°'), 'lo': lo, 'hi': hi}
    day = area.get('days', {}).get(date, {})
    if official:
        point = area.get('point', '')
        out['s'] = '氣象廳每 3 小時預報' + ('・' + point if point else '')
        span = range(start, max(end, start + 1))
        words = {area.get('w3', {}).get('%sT%02d:00' % (date, m // 180 * 3)) for m in span} - {None}
        pops = {area.get('pops', {}).get('%sT%02d:00' % (date, m // 360 * 6)) for m in span} - {None}
        pop = max(pops) if pops else None
        wet = ''.join(w for w in words if '雨' in w or '雪' in w)
        if pop is not None:
            out['p'] = pop
        if wet or (pop or 0) >= WET_POP:
            kind = kind_from(wet or telop(day.get('code')), min(temps))
            out['k'] = 'rain' if kind == '落雨' else 'snow'
            out['w'] = kind + (' %d%%' % pop if pop is not None else '')
    else:
        out['e'] = 1
        point = area.get('week_point', '') or area.get('point', '')
        out['s'] = '按氣象廳每日預報估算'
        if 'max' in day and 'min' in day:
            out['s'] += '（%s最高 %s°、最低 %s°）' % (point + ' ' if point else '', deg(day['max']), deg(day['min']))
        if day_pop(area, date) is not None:
            out['p'] = day_pop(area, date)
    return out


def day_line(area, date, name, short):
    """JMA's forecast for one area on one day, for the day's header."""
    day = area.get('days', {}).get(date)
    if not day:
        return None
    pop, word = day_pop(area, date), telop(day.get('code'))
    line = {'n': name, 'a': short, 't': telop_zh(day.get('code'))}
    has3 = any(k[:10] == date for k in area.get('t3', {}))
    point = (area.get('point') if has3 else area.get('week_point')) or area.get('point') or ''
    if point and point != name:
        line['n'] = '%s（%s）' % (name, point)
    if 'max' in day and 'min' in day:
        line['hl'] = '最高 %s°・最低 %s°' % (deg(day['max']), deg(day['min']))
    elif 'max' in day:
        line['hl'] = '最高 %s°' % deg(day['max'])
    elif 'min' in day:
        line['hl'] = '最低 %s°' % deg(day['min'])
    if pop is not None:
        line['pop'] = pop
    if '雨' in word or '雪' in word or (pop or 0) >= WET_POP:
        kind = kind_from(word, day.get('max', day.get('min')) if not ('雨' in word or '雪' in word) else None)
        line['k'] = 'rain' if kind == '落雨' else 'snow'
        line['w'] = kind + (' %d%%' % pop if pop is not None else '')
    return line


def day_range(store, rows, date, until):
    """Coldest and warmest forecast while out that day: from the first stop to the end of the last one, or to
    `until` (minutes) if that is later. In a gap after a stop the place is still that stop's. A ride counts at
    its start only, as on its card, and a day that ends with a ride is not stretched to `until`.
    Returns (low, high, True if any value is an estimate), or None."""
    if not rows:
        return None
    ride = lambda row: row[0].get('type') == 'transit'
    first, last = rows[0][2], max(max(e for _, _, _, e in rows), 0 if ride(rows[-1]) else until or 0)
    marks = sorted(set(range(first, last, 30)) | {last} | {s for _, _, s, _ in rows})
    points, got = {}, []
    for m in marks:
        row = next((r for r in reversed(rows) if r[2] <= m), rows[0])
        if ride(row) and m != row[2]:
            continue
        code = area_of(row[1])
        area = store['areas'].get(code)
        if not area:
            continue
        if code not in points:
            points[code] = forecast_points(area, date)
        t, official = temperature(area, date, min(m, 24 * 60 - 1), points[code])
        if t is not None:
            got.append((t, official))
    if not got:
        return None
    return min(t for t, _ in got), max(t for t, _ in got), not all(ok for _, ok in got)


def for_page(doc):
    """What build.py puts in the page: per stop {t, p, k, w, s, e}; per day the areas' forecasts (lines), the
    rain or snow labels (wet) and the coldest to warmest temperature while out that day (r): from the first stop
    until the last one ends, and on the days between the first and the last, until BACK_BY at least."""
    store = load(STORE)
    if not store or store.get('source') != 'jma' or not store.get('updated'):
        return None
    plan = current_plan(doc)
    items, days = {}, {}
    dates = trip_dates(plan['trip'])
    for date in dates:
        seen, lows, highs, rough = [], [], [], False
        rows = day_plan(plan['trip'], plan['items'], date)
        for it, place, start, end in rows:
            code = area_of(place)
            area = store['areas'].get(code)
            if not area:
                continue
            if code not in seen:
                seen.append(code)
            w = stop_weather(area, date, start, end, it.get('type') == 'transit')
            if w:
                lows.append(w.pop('lo'))
                highs.append(w.pop('hi'))
                rough = rough or bool(w.get('e'))
                items[it['id']] = w
        lines = [x for x in (day_line(store['areas'][c], date, PLACES['areas'][c]['name'], PLACES['areas'][c]['short'])
                             for c in seen) if x]
        if lines or lows:
            wet = [x for x in lines if x.get('w')]
            same = len(wet) == len(lines) and len({x['w'] for x in wet}) == 1
            chips = [{'k': x['k'], 'w': x['w'] if len(lines) == 1 or same else x['a'] + ' ' + x['w']} for x in wet]
            days[date] = {'lines': lines, 'wet': chips[:1] if same else chips}
        out = day_range(store, rows, date, 0 if date in (dates[0], dates[-1]) else BACK_BY)
        if lows and out:
            lo, hi, rough = min(lows + [round(out[0])]), max(highs + [round(out[1])]), rough or out[2]
            days[date]['r'] = ('約' if rough else '') + (deg(lo) + '°' if lo == hi else deg(lo) + '～' + deg(hi) + '°')
    t = dt.datetime.fromisoformat(store['updated']).astimezone(HKT)
    label = '%d/%d %d:%02d %s' % (t.day, t.month, t.hour % 12 or 12, t.minute, 'am' if t.hour < 12 else 'pm')
    return {'updated': store['updated'], 'full': store.get('full') or store['updated'], 'label': label,
            'src': '日本氣象廳', 'url': JMA_PAGE, 'items': items, 'days': days}


# ---------- fetching ----------
def fetch(path):
    for attempt in range(4):
        try:
            req = urllib.request.Request(JMA + path, headers={'User-Agent': 'itinerary-weather'})
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.load(r)
        except Exception as e:
            if attempt == 3:
                raise
            print('try %d failed for %s: %s' % (attempt + 1, path, e))
            time.sleep(10 * (attempt + 1))


def merge(area, new, only=None):
    """Add a file's values to what is stored. With only=<date>, just that day's (and the midnight that ends it)."""
    keep = lambda key: only is None or key[:10] == only
    for name in ('pops', 't3', 'w3'):
        area.setdefault(name, {}).update({k: v for k, v in new.get(name, {}).items()
                                          if keep(k) or (name == 't3' and k == shift(only, 1) + 'T00:00')})
    for date, fields in new.get('days', {}).items():
        if keep(date):
            area.setdefault('days', {}).setdefault(date, {}).update(fields)
    for name in ('point', 'week_point', 'issued', 'issued_short', 'issued_week'):
        if new.get(name):
            area[name] = new[name]


def update(argv=(), now=None):
    import build
    page = os.path.join(HERE, 'index.html')
    doc = build.read_doc(open(page, encoding='utf-8').read())
    plan = current_plan(doc)
    dates = trip_dates(plan['trip'])
    store = load(STORE)
    if not store or store.get('source') != 'jma':
        store = {'source': 'jma', 'updated': '', 'full': '', 'areas': {}, 'errors': []}
    now = now or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    today = now.astimezone(JST).date().isoformat()
    only = today if '--today' in argv else None
    if today > dates[-1]:
        return print('the trip is over: nothing to update')
    if only and today not in dates:
        return print('today (%s in Japan) is not a day of the trip: nothing to update' % today)
    fresh = store.get('full') and now - dt.datetime.fromisoformat(store['full']) < dt.timedelta(minutes=50)
    if '--backup' in argv and fresh and not store.get('errors'):
        return print('already updated at', store['full'])
    codes = sorted({area_of(place) for d in ([only] if only else dates)
                    for _, place, _, _ in day_plan(plan['trip'], plan['items'], d)} & set(PLACES['areas']))
    errors, worked = [], 0
    for code in codes:
        cfg = PLACES['areas'][code]
        area = store['areas'].setdefault(code, {})
        for what, path, read in (          # the forecast file first: the 3-hourly file's high and low are the newer ones
                ('forecast', 'forecast/data/forecast/%s.json' % cfg['office'],
                 lambda d, code=code, cfg=cfg: read_office(d, code, cfg['office'], cfg['point'])),
                ('3-hourly', 'jmatile/data/wdist/VPFD/%s.json' % code, read_timeseries)):
            try:
                merge(area, read(fetch(path)), only)
                worked += 1
            except Exception as e:
                errors.append('%s %s: %s' % (cfg['name'], what, str(e)[:120]))
    if codes and not worked:
        sys.exit('nothing could be read from JMA: ' + '; '.join(errors))
    store['updated'] = now.isoformat()
    if not only:
        store['full'], store['errors'] = now.isoformat(), errors
    with open(STORE, 'w', encoding='utf-8') as f:
        json.dump(store, f, ensure_ascii=False, separators=(',', ':'), sort_keys=True)
    build.build(page, page)
    wx = for_page(doc)
    print('%s updated %s | areas %s | %d stops | %d days%s' % (
        'today' if only else 'all days', wx['label'], ', '.join(PLACES['areas'][c]['name'] for c in codes),
        len(wx['items']), len(wx['days']), ' | problems: ' + '; '.join(errors) if errors else ''))


if __name__ == '__main__':
    update(sys.argv[1:])
