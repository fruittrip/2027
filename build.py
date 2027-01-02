"""Build index.html for this site from the itinerary page.

Usage:  python3 build.py <itinerary page .html>

The page keeps the trip in a JSON block and draws it with JavaScript. This script
copies its styles, data and script into a standalone page, and also writes the
whole itinerary as plain HTML inside <main>, so that tools that do not run
JavaScript (search previews, AI assistants) can read it. Browsers hide that plain
copy and show the interactive page. The forecast in weather.json, if any, is added
to each stop and each day (see weather.py).
"""
import datetime
import html
import json
import re
import sys

import weather

WD = '日一二三四五六'
MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
SLOTS = [('am', '早上'), ('pm', '下午'), ('eve', '晚上')]
TYPES = {'sight': '景點', 'event': '特別節目', 'food': '餐廳', 'farm': '農園', 'shop': '購物', 'rest': '休息', 'transit': '交通'}
STATUS = {'decided': '', 'tbc': '待確認', 'open': '未決定', 'tobook': '待預約', 'booked': '已預約'}
MODES = {'transit': '公共交通', 'walking': '步行', 'driving': '駕車', 'taxi': '的士', 'bicycling': '單車', 'flight': '航班'}
HOLIDAYS = {'2026-12-31': '大晦日', '2027-01-01': '元日', '2027-01-11': '成人之日'}

esc = html.escape


def one(pattern, text):
    m = re.search(pattern, text, re.S)
    assert m, pattern
    return m.group(1)


def day(iso):
    return datetime.date.fromisoformat(iso)


def weekday(iso):
    return WD[(day(iso).weekday() + 1) % 7]


def t12(t):
    if not t:
        return None
    h, m = (t.split(':') + ['0'])[:2]
    h = int(h)
    return ('%d:%02d' % (12 if h % 12 == 0 else h % 12, int(m)), 'am' if h < 12 else 'pm')


def time_range(trip, start, end):
    if trip.get('clock') == '24':
        return start + '–' + end if start and end else (start or ('–' + end if end else ''))
    a, b = t12(start), t12(end)
    if a and b:
        return '%s – %s %s' % (a[0], b[0], b[1]) if a[1] == b[1] else '%s %s – %s %s' % (a[0], a[1], b[0], b[1])
    if a:
        return '%s %s' % a
    if b:
        return '– %s %s' % b
    return ''


def read_doc(page):
    return json.loads(one(r'<script type="application/json" id="trip-data">(.*?)</script>', page))


def static_html(doc, wx=None):
    """The whole itinerary as plain headings and lists."""
    plans = doc.get('plans') or [{'id': 'p1', 'trip': doc.get('trip', {}), 'items': doc.get('items', [])}]
    plan = next((p for p in plans if p.get('id') == doc.get('cur')), plans[0])
    trip, items = plan.get('trip', {}), [i for i in plan.get('items', []) if i and i.get('id')]
    uk = trip.get('datefmt') == 'uk'
    regions = {r['id']: r for r in trip.get('regions', [])}
    days = trip.get('days', {})

    def md(iso):
        d = day(iso)
        return '%d %s' % (d.day, MON[d.month - 1]) if uk else '%d月%d日' % (d.month, d.day)

    def night(iso):
        return regions.get(days.get(iso, {}).get('night'))

    def from_name(iso):
        f, to, name = days.get(iso, {}).get('from') or '', night(iso), ''
        if f == 'none':
            return ''
        if not f:
            if iso > trip['start']:
                prev = night((day(iso) - datetime.timedelta(days=1)).isoformat())
                if prev and to and prev['id'] != to['id']:
                    name = prev['name']
        elif f.startswith('r:'):
            name = regions.get(f[2:], {}).get('name', '')
        elif f.startswith('t:'):
            name = f[2:].strip()
        else:
            name = f
        return '' if not name or (to and name == to['name']) else name

    def region_label(iso):
        to, f = night(iso), from_name(iso)
        if not to:
            return f + ' →' if f else ''
        return f + ' → ' + to['name'] if f else to['name']

    def lines(text):
        return '<br>'.join(esc(x) for x in str(text).split('\n') if x.strip())

    def item(it):
        kind = it.get('type') if it.get('type') in TYPES else 'sight'
        tr = kind == 'transit'
        title = it.get('title') or (' → '.join(x for x in (it.get('from'), it.get('to')) if x) if tr else '') or TYPES[kind]
        tm = time_range(trip, it.get('start') or '', it.get('end') or '')
        head = ('<b>%s</b>　' % esc(tm) if tm else '') + '［%s］%s' % (TYPES[kind], esc(title))
        if it.get('area') and not tr:
            head += '（%s）' % esc(it['area'])
        if STATUS.get(it.get('status'), ''):
            head += '　〔%s〕' % STATUS[it['status']]
        if it.get('fixed'):
            head += '　〔固定安排〕'
        sub = []
        w = (wx or {}).get('items', {}).get(it.get('id'))
        if w:
            sub.append('天氣預報：' + w['t'] + 'C' + ('，' + w['w'] if w.get('w') else ''))
        if tr:
            if it.get('duration'):
                sub.append('需時：' + esc(it['duration']))
            if it.get('route'):
                sub.append('路線：' + lines(it['route']))
            steps = [s.strip() for s in str(it.get('steps') or '').split('\n') if s.strip()]
            if steps:
                sub.append('步驟：<ol>' + ''.join('<li>%s</li>' % esc(s) for s in steps) + '</ol>')
            if it.get('buffer'):
                sub.append('預留：' + esc(it['buffer']))
            if it.get('mode') and it['mode'] in MODES:
                sub.append('方式：' + MODES[it['mode']])
        elif it.get('place'):
            sub.append('地點：' + esc(it['place']))
        if it.get('booking'):
            sub.append('預約資料：' + lines(it['booking']))
        if it.get('note'):
            sub.append('備註：' + lines(it['note']))
        if re.match(r'https?://', str(it.get('url') or '')):
            sub.append('連結：' + esc(it['url']))
        if it.get('closed'):
            sub.append('公休日：星期' + '、'.join(WD[int(x)] for x in it['closed']))
        return '<li>' + head + ('<ul>' + ''.join('<li>%s</li>' % s for s in sub) + '</ul>' if sub else '') + '</li>'

    out = ['<p>以下是行程的純文字版，供不執行 JavaScript 的閱讀工具使用；一般瀏覽器會顯示互動版。</p>']
    out.append('<h1>%s</h1>' % esc(trip.get('title') or '行程表'))
    info = []
    if trip.get('start') and trip.get('end'):
        info.append('日期：%s 至 %s' % (trip['start'], trip['end']))
    if doc.get('updatedAt'):
        try:
            t = datetime.datetime.fromisoformat(doc['updatedAt'].replace('Z', '+00:00')) + datetime.timedelta(hours=8)
            info.append('資料更新：%s（香港時間）' % t.strftime('%Y-%m-%d %H:%M'))
        except ValueError:
            pass
    if wx:
        info.append('天氣預報更新：%s（香港時間）。來源：日本氣象廳網站，經整理。當日及翌日用每 3 小時預報；'
                    '再之後的氣溫按每日最高、最低估算，標「約」。行程沒有寫落雨或落雪，即該時段降水機會低於 30%%' % wx['label'])
    if info:
        out.append('<p>%s</p>' % '｜'.join(info))

    if trip.get('start') and trip.get('end'):
        d = day(trip['start'])
        while d <= day(trip['end']):
            iso = d.isoformat()
            head = '%s（%s）' % (md(iso), weekday(iso))
            if HOLIDAYS.get(iso):
                head += '・' + HOLIDAYS[iso]
            if region_label(iso):
                head += '｜' + region_label(iso)
            out.append('<h2>%s</h2>' % esc(head))
            if days.get(iso, {}).get('hotel'):
                out.append('<p>住宿：%s</p>' % esc(days[iso]['hotel']))
            fc = (wx or {}).get('days', {}).get(iso)
            if fc and fc.get('r'):
                out.append('<p>當日外出期間氣溫（最低至最高；第一個行程起計，預設夜晚 9 點返酒店，首尾兩日只計到最後一個行程）：%sC</p>'
                           % esc(fc['r']))
            if fc and fc.get('lines'):
                out.append('<p>氣象廳預報：%s</p>' % '；'.join(esc('，'.join(
                    x for x in (l['n'] + ' ' + l['t'], l.get('hl'), '降水機會 %d%%' % l['pop'] if 'pop' in l else '') if x)) for l in fc['lines']))
            for key, label in SLOTS:
                its = sorted((i for i in items if i.get('date') == iso and i.get('slot', 'am') == key), key=lambda i: i.get('order', 0))
                if its:
                    out.append('<h3>%s</h3><ul>%s</ul>' % (label, ''.join(item(i) for i in its)))
            d += datetime.timedelta(days=1)

    spare = [i for i in items if not i.get('date')]
    if spare:
        out.append('<h2>備選（未排日期）</h2><ul>%s</ul>' % ''.join(item(i) for i in spare))
    if str(trip.get('notes') or '').strip():
        out.append('<h2>備註</h2>')
        for line in trip['notes'].split('\n'):
            line = line.strip()
            if not line:
                continue
            m = re.match(r'^【(.+)】$', line)
            out.append('<h3>%s</h3>' % esc(m.group(1)) if m else '<p>%s</p>' % esc(line))
    return '\n'.join(out)


def build(src, dst='index.html'):
    page = open(src, encoding='utf-8').read()
    title = one(r'<title>(.*?)</title>', page)
    font = one(r'(<link rel="stylesheet" href="https://fonts\.googleapis\.com/[^"]+">)', page)
    css = one(r'<style id="app-style">(.*?)</style>', page)
    data = one(r'<script type="application/json" id="trip-data">(.*?)</script>', page)
    start = page.index('<script id="app-js">') + len('<script id="app-js">')
    js = page[start:page.rindex('</script>')]
    doc = json.loads(data)
    wx = weather.for_page(doc)
    wx_json = json.dumps(wx, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c') if wx else ''
    out = (
        '<!DOCTYPE html>\n<html lang="zh-Hant">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">\n'
        '<meta name="robots" content="noindex,nofollow,noarchive">\n'
        '<meta name="referrer" content="no-referrer">\n'
        '<title>' + title + '</title>\n' + font + '\n'
        '<script>document.documentElement.className+=" js"</script>\n'
        '<style id="app-style">' + css + '</style>\n'
        '<style>#static{max-width:720px;margin:0 auto;padding:16px;line-height:1.6}#static h2{margin-top:24px}#static h3{margin-top:12px}.js #static{display:none}</style>\n'
        '</head>\n<body>\n'
        '<div id="app"><header class="top" id="top"></header><main id="main"><div id="static">\n'
        + static_html(doc, wx) +
        '\n</div></main><div id="sheet-root"></div></div>\n'
        '<script type="application/json" id="trip-data">' + data + '</script>\n'
        + ('<script type="application/json" id="weather-data">' + wx_json + '</script>\n' if wx else '') +
        '<script id="app-js">' + js + '</script>\n</body>\n</html>\n'
    )
    open(dst, 'w', encoding='utf-8').write(out)
    return doc, out


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    doc, out = build(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else 'index.html')
    print('ok: %d bytes, data updated %s' % (len(out.encode()), doc.get('updatedAt')))
