#!/usr/bin/env python3
"""EA FC Leaks: neue Leaker-Beiträge holen und die Seitendaten aktualisieren.

  python3 -I update.py fetch  ORDNER   ORDNER/posts.json lesen, Neues über FxTwitter holen,
                                       Bilder verkleinern, new.json und sheet.jpg schreiben
  python3 -I update.py finish ORDNER   de.json übernehmen, posts.json schreiben,
                                       Dateiliste zum Veröffentlichen ausgeben

de.json: {"<id>": {"t": "deutsche Kurzfassung", "c": "Kurztitel für das Widget", "k": ["Thema"],
                   "g": ["<Kennung desselben Leaks>"], "p": [Nummern der Bilder, die bleiben]}, "<id>": null}   (null = kein Leak)
"""
import colorsys, io, json, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OWNER, REPO = 'jomiki07', 'fc-leaks'
WISHES, MAX_ACCOUNTS = f'https://api.github.com/repos/{OWNER}/{REPO}/issues?creator={OWNER}&per_page=100', 15  # offene Wünsche des Besitzers
API, UA = 'https://api.fxtwitter.com/2/profile/', 'EAFCLeakPage/1.0'
WAYS = ['/media?count=30', '/statuses?count=30', '/statuses?count=30&with_replies=1']  # die Liste mit Bildern, die ganze Liste, Ersatz dafür
KEEP_DAYS, NEW_DAYS = 7, 3
PAUSES, PATIENCE = [0, 8, 20], 420  # Pausen (s) vor den ersten Runden; nach PATIENCE Sekunden keine neue mehr, sonst bräche der Auftrag ab
HOUR, DAY = 36e5, 864e5
MAX_PICS = 10  # Bilder je Beitrag
MAX_NEW = 40  # neue Beiträge je Lauf, die neuesten zuerst. Bringt eine neue Quelle mehr mit, folgt der Rest im nächsten
ALARM_H = 8  # so lange darf kein einziger Account antworten, bevor der Auftrag Bescheid gibt
AD = re.compile(r'coin ?shop|futcoin|(buy|cheap|safe|sell).{0,25}coins|fc ?27 coins|\d+ ?% ?(off|discount)|use code|promo ?code|discount|giveaway|whop\.com|t\.me/|discord\.(gg|com)|my discord|trading group|join (us|now|my|our)|follow .{0,30}to (win|enter)|without the grind|futdeepview|patreon\.com|ftrgames|(with|use) (my )?code', re.I)
NEWS = re.compile(r'\b(leak\w*|coming|confirmed|official|exclusive|breaking|added|stats|players?|team \d|sbcs?|evos?|evolutions?|objectives?|objs?|icons?|hero(es)?|totw|totgs|toty|tots|team of the)\b', re.I)
NOISE = re.compile(r'^\W*NEW STORE PACKS ADDED\W*$|(xbox live|psn|servers?|ea app).{0,30}\b(down|back up|online|maintenance)|expiring today', re.I)


def skip(t):
    """Werbung und Rauschen. Hängt die Werbung nur unter einer Meldung, zählt der Beitrag trotzdem."""
    first = t.strip().split('\n')[0]
    return bool(NOISE.search(t) or AD.search(t) and (AD.search(first) or not NEWS.search(first)))


def plain(t):
    """Der Text ohne angehängte Werbezeilen."""
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(z for z in t.split('\n') if not AD.search(z))).strip()


def get(url, tries=1):
    for n in range(tries):
        time.sleep(2 * n)
        r = subprocess.run(['curl', '-sS', '-m', '20', '-A', UA, '-w', '\n%{http_code}', url], capture_output=True)
        body, _, code = r.stdout.rpartition(b'\n')
        if r.returncode == 0 and code == b'200':
            return 200, body
    return (int(code or 0) if r.returncode == 0 else 0), b''


def without(posts, h, listed):
    """Die Beiträge ohne einen Leaker: Seine eigenen fallen weg und alles, was nur über seinen Repost auf der Seite steht."""
    out = []
    for p in posts:
        rt = [x for x in p.get('rt', []) if x.lower() != h]
        if p['handle'].lower() != h and (rt or not p.get('rt') or p['handle'] in listed):
            out.append({**p, 'rt': rt} if p.get('rt') else p)
    return out


def wishes(P):
    """Quellen übernehmen, die in der App geändert wurden: Jeder Wunsch ist ein GitHub-Issue des Besitzers mit dem Titel "Neue Quelle: @Name" oder
    "Quelle entfernen: @Name". wish ist die Nummer des letzten erledigten, out sind die entfernten Leaker, sie kommen auch als Repost nicht mehr
    auf die Seite. Antwortet GitHub nicht oder ist etwas unlesbar, bleibt alles, wie es ist, und der nächste Lauf holt es nach."""
    code, body = get(WISHES)
    try:
        todo = sorted((w['number'], w['title'].strip()) for w in json.loads(body) if w['user']['login'] == OWNER and w['number'] > P['wish'])
    except (ValueError, KeyError, TypeError, AttributeError):
        return print(f'Quellen-Wünsche gerade nicht lesbar (HTTP {code}), das holt der nächste Lauf nach\n')
    for n, title in todo:
        P['wish'], m = n, re.fullmatch(r'(Neue Quelle|Quelle entfernen): @([A-Za-z0-9_]{1,15})', title)
        if not m:
            continue
        add, h, out = m[1] == 'Neue Quelle', m[2].lower(), set(P['out'])
        rest = [a for a in P['accounts'] if a['handle'].lower() != h]
        if add and len(rest) == MAX_ACCOUNTS or not rest:
            print(f'{title}: geht nicht, es müssen 1 bis {MAX_ACCOUNTS} Quellen sein')
            continue
        if not add:
            P['accounts'], P['posts'] = rest, without(P['posts'], h, {a['handle'] for a in rest})
        elif len(rest) == len(P['accounts']):
            P['accounts'].append({'handle': m[2], 'name': m[2], 'okAt': 0})
        P['out'] = sorted(out - {h} if add else out | {h})
        print(f'{title}: erledigt')


def whole(s):
    """Hat ein Beitrag alles, was wir brauchen?"""
    return s.get('type') == 'status' and re.fullmatch(r'\d+', str(s.get('id'))) and s.get('created_timestamp') and (s.get('author') or {}).get('screen_name')


def account(h, ways):
    """Die Beiträge eines Accounts und ob die ganze Liste dabei war. Die mit den Bildern zählt immer mit: Die ganze lässt ab und zu einen aus."""
    got, why = {}, ''
    for way in ways:
        code, body = get(API + h + way)
        if code != 200:
            why = f'HTTP {code}'
            continue
        try:
            res = json.loads(body)['results'] or []
        except (ValueError, KeyError, TypeError):
            why = 'unlesbar'
            continue
        who = lambda a: ((a or {}).get('screen_name') or '').lower()  # eigene Beiträge und echte Retweets, keine Antworten
        own = [s for s in res if whole(s) and (who(s['reposted_by']) == h.lower() if s.get('reposted_by') else not s.get('replying_to') and who(s['author']) == h.lower())]
        got.update((s['id'], s) for s in own)
        if own and way != WAYS[0]:
            return h, got, True, ''
        why = why or 'leer'
    return h, got, False, why


def accounts(acc, now):
    """Alle Accounts abfragen, wer fehlt, kommt in der nächsten Runde wieder dran. FxTwitter hat kurz nach :00, :15, :30 und :45 neue
    Kontingente: Die ganze Liste hält dann 2 bis 3 Minuten, die mit Antworten etwa 7, die mit den Bildern bis zu 11. Auf das nächste Kontingent
    wartet der Abruf nur, wenn etwas seit über 55 Minuten fehlt oder noch niemand geantwortet hat. Ein Lauf von Hand ist so meist gleich fertig."""
    got, full, why, todo, end = {h: {} for h in acc}, set(), {}, list(acc), time.time() + PATIENCE
    age = lambda: (time.time() - 45) % 900  # so viele Sekunden alt sind die Kontingente

    def wait(h):
        last = now - (acc[h].get('full' if got[h] else 'okAt') or now)
        return last < 2 * DAY and (soon and last > 33e5 or not got[h] and (near or not any(got.values())))
    for n in range(99):
        pause = PAUSES[n] if n < len(PAUSES) else min(60, 900 - age())
        if time.time() + pause > end:
            break
        time.sleep(pause)
        with ThreadPoolExecutor(max(4, (len(acc) + 1) // 2)) as ex:  # auch mit vielen Quellen dauert eine Runde nicht länger
            for h, own, whole_list, err in ex.map(lambda h: account(h, WAYS[1:] if got[h] else WAYS), todo):
                got[h].update(own)
                why[h] = err
                if whole_list:
                    full.add(h)
        todo = [h for h in todo if h not in full]
        near = n + 1 < len(PAUSES) or age() < 120  # gleich noch eine Runde
        soon = near or time.time() + 900 - age() < end  # das nächste Kontingent kommt rechtzeitig
        if not any(map(wait, todo)):
            break
    return [(h, list(got[h].values()), h in full, why[h]) for h in acc]


def tone(im):
    """Dunkler, zum Bild passender Farbton aus dem unteren Bildteil."""
    w, h = im.size
    raw = im.crop((0, int(h * .55), w, h)).resize((24, 24)).tobytes()
    tot, n = [0, 0, 0], 0
    for i in range(0, len(raw), 3):
        r, g, b = raw[i:i + 3]
        _, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        wt = .05 + s * (1 - abs(2 * l - 1))
        tot, n = [tot[0] + r * wt, tot[1] + g * wt, tot[2] + b * wt], n + wt
    hh, _, s = colorsys.rgb_to_hls(*[t / n / 255 for t in tot])
    return '#%02x%02x%02x' % tuple(round(c * 255) for c in colorsys.hls_to_rgb(hh, .19, min(s, .62)))


def look(f):
    """Fingerabdruck eines Bildes: Hell-Dunkel-Verlauf (256 Bit), Seitenverhältnis und grobe Farben."""
    im = Image.open(f).convert('RGB')
    g = im.convert('L').resize((17, 16), Image.LANCZOS).tobytes()
    return sum((g[y * 17 + x] > g[y * 17 + x + 1]) << (y * 16 + x) for y in range(16) for x in range(16)), im.width / im.height, im.resize((24, 24), Image.BOX).tobytes()


def alike(a, b):
    """Dasselbe Bild? Gleiche liegen bei höchstens 2 Bit und 0,7 Farbabstand, ähnliche Vorlagen erst ab 7 Bit und 4."""
    return abs(a[1] / b[1] - 1) < .015 and bin(a[0] ^ b[0]).count('1') <= 4 and sum(abs(x - y) for x, y in zip(a[2], b[2])) <= 2 * len(a[2])


def store(data, name, img):
    """Speichert <name>.webp (Vollbild), <name>s.webp (Karte) und <name>m.webp (Liste) und liefert Pfade, Maße und Farbton."""
    im = Image.open(io.BytesIO(data)).convert('RGB')
    full = im.width
    im.thumbnail((1200, 1500))
    im.save(img / f'{name}.webp', quality=80, method=6)
    sm = im.copy()
    sm.thumbnail((640, 900))
    sm.save(img / f'{name}s.webp', quality=72, method=6)
    mini = im.copy()
    mini.thumbnail((264, 400))
    mini.save(img / f'{name}m.webp', quality=70, method=6)
    return {'f': f'img/{name}.webp', 's': f'img/{name}s.webp', 'm': f'img/{name}m.webp', 'w': im.width, 'h': im.height}, tone(im), full > 1.2 * im.width


def status(t):
    return 'off' if re.search(r'official (stats|cards?|ps\+)', t, re.I) else 'pred' if re.search(r'predict|prédiction', t, re.I) else ''


def base(s):
    """Ein X-Beitrag in unserem Format; _u sind die Bildadressen, _a das Profilbild."""
    au, m, t = s['author'], s.get('media') or {}, plain(s.get('text') or '')
    return {'id': s['id'], 'handle': au['screen_name'], 'name': au.get('name') or au['screen_name'], 'text': t, 'ts': s['created_timestamp'] * 1000,
            'url': f"https://x.com/{au['screen_name']}/status/{s['id']}", 'video': bool(m.get('videos')), '_a': str(au.get('avatar_url') or ''),
            '_u': [p['url'] for p in m.get('photos') or [] if re.match(r'https://pbs\.twimg\.com/media/[\w-]+\.\w+', p.get('url', ''))][:MAX_PICS]}


def quoted(s):
    """Der zitierte Beitrag, außer er ist Werbung."""
    q = s.get('quote') or {}
    if whole(q) and not skip(q.get('text') or ''):
        return base(q)


def refs(P):
    """Alle Bilddateien, auf die posts.json verweist."""
    out = {a['avatar'] for a in P['accounts'] if a.get('avatar')}
    for p in P['posts']:
        for x in (p, p.get('q') or {}):
            out |= {i[k] for i in x.get('pics', []) for k in 'fsm' if i.get(k)} | ({x['avatar']} if x.get('avatar') else set())
    return out


def twins(D, items, P):
    """Posten mehrere Leaker dieselbe Grafik, verweisen alle auf eine Datei, und zwar auf die größte (finish löscht den Rest).
    Liefert je neuem Beitrag die Kennungen der Leaks, die schon dasselbe Bild zeigen. Ein nur mitzitiertes Bild zählt dafür
    nicht, solange der Beitrag eigene Bilder hat: "Neue Icon: Rossi" zitiert oft bloß den Leak davor."""
    seen, same = {}, {}
    old = lambda p: p['ts']

    def pic(p):
        return [(i, x is p or not p['pics']) for x in (p, p.get('q') or {}) for i in x.get('pics', [])]
    for p in sorted(P['posts'], key=old):
        for i, own in pic(p):
            if i['f'] not in seen and (D / i['m']).exists():
                seen[i['f']] = [look(D / i['m']), i, None]
            if own and i['f'] in seen:
                seen[i['f']][2] = seen[i['f']][2] or keys(p)[0]
    for p in sorted(items, key=old):
        for i, own in pic(p):
            if i['f'] in seen:
                hit = seen[i['f']]
            else:
                me = look(D / i['m'])
                hit = next((h for h in seen.values() if alike(me, h[0])), None)
                if not hit:
                    seen[i['f']] = [me, i, p['id'] if own else None]
                    continue
                was, best = {hit[1]['f'], i['f']}, dict(i if i['w'] > hit[1]['w'] * 1.2 else hit[1])
                for j in [j for q in (*P['posts'], *items) for j, _ in pic(q)]:
                    if j['f'] in was:
                        j.clear()
                        j.update(best)
                seen = {k: v for k, v in seen.items() if k not in was}
                seen[best['f']] = hit = [hit[0], best, hit[2]]
            if own:
                hit[2] = hit[2] or p['id']
                if hit[2] != p['id']:
                    same.setdefault(p['id'], []).append(hit[2])
    return {k: list(dict.fromkeys(v)) for k, v in same.items()}


def face(h, url, img):
    """Profilbild eines Accounts speichern, liefert den Pfad."""
    if url.startswith('https://pbs.twimg.com/') and re.fullmatch(r'\w+', h):
        code, body = get(re.sub(r'_(normal|bigger|200x200)\.', '_200x200.', url), 2)
        try:
            if code == 200:
                Image.open(io.BytesIO(body)).convert('RGB').resize((160, 160)).save(img / f'av_{h}.webp', quality=82)
                return f'img/av_{h}.webp'
        except OSError:
            pass


def media(D, items, P):
    """Lädt Bilder und Profilbilder für Beiträge samt Zitaten; schon Vorhandenes wird wiederverwendet.
    Liefert die Beiträge, bei denen trotz mehrerer Versuche ein Bild fehlt."""
    img = D / 'img'
    every = [x for p in items for x in (p, p.get('q')) if x and '_u' in x]
    have = {x['id']: (x['pics'], x.get('tone')) for p in P['posts'] for x in (p, p.get('q') or {}) if x.get('pics')}
    faces = {a['handle']: a['avatar'] for a in P['accounts'] if a.get('avatar')}
    faces.update({x['handle']: x['avatar'] for p in P['posts'] for x in (p, p.get('q') or {}) if x.get('avatar')})

    def pics(x):
        out, col = [], None
        for i, u in enumerate(x['_u']):
            code, body = get(u.split('?')[0] + '?name=large', 3)
            try:
                if code == 200:
                    a, c, more = store(body, f"{x['id']}_{i}", img)
                    if more:  # Original ist deutlich größer: beim Zoomen lädt die Seite es direkt von X
                        a['o'] = re.search(r'/media/([\w-]+)\.', u)[1]
                    out.append(a)
                    col = col or c
            except OSError:
                pass
        return x['id'], (out, col)
    load = {x['id']: x for x in every if x['id'] not in have}
    with ThreadPoolExecutor(8) as ex:
        have.update(ex.map(pics, load.values()))
        faces.update(ex.map(lambda x: (x['handle'], face(x['handle'], x['_a'], img)), {x['handle']: x for x in every if x['handle'] not in faces}.values()))
    listed, gaps = {a['handle'] for a in P['accounts'] if a.get('avatar')}, {i for i, x in load.items() if len(have[i][0]) < len(x['_u'])}
    for x in every:
        x['pics'], c = have[x['id']]
        if c:
            x['tone'] = c
        if x['handle'] not in listed and faces.get(x['handle']):
            x['avatar'] = faces[x['handle']]
        del x['_u'], x['_a']
    return [p for p in items if {p['id'], (p.get('q') or {}).get('id')} & gaps]


def keys(p):
    """Zu welchen Leaks ein Beitrag gehört: g, sonst steht er für sich."""
    return p.get('g') or [p['id']]


def link(items, new):
    """Verweise neuer Beiträge auf die Kennung des Leaks auflösen; Unbekanntes fällt weg."""
    ids = {p['id'] for p in new}
    byid, every = {p['id']: p for p in items}, {k for p in items if p['id'] not in ids for k in keys(p)}

    def root(i, seen=()):
        g = byid.get(i, {}).get('g')
        return root(g[0], (*seen, i)) if g and i not in seen else i
    out = {}
    for p in new:
        g = [root(x) for x in p.get('g', []) if x in byid or x in every]
        out[p['id']] = [x for x in dict.fromkeys(g) if x != p['id']][:4]
    for p in new:
        p.pop('g', None)
        if out[p['id']]:
            p['g'] = out[p['id']]


def message(items, old):
    """Text der Push-Nachricht: nur Leaks, die es vorher noch nicht gab."""
    m = {}
    for p in items:
        for k in keys(p):
            m.setdefault(k, []).append(p)
    fresh = [(len({p['handle'] for p in v}), max(p['ts'] for p in v), next((p for p in v if p['id'] == k), v[0])['t']) for k, v in m.items() if k not in old]
    if not fresh:
        return ''
    n = len(fresh)
    text, titles = f"{n} neue Leaks: " if n > 1 else 'Neuer Leak: ', [t for *_, t in sorted(fresh, reverse=True)]
    for i, t in enumerate(titles):
        if i and len(text) + len(t) > 165:
            return text + f' · und {n - i} weitere'
        text += (' · ' if i else '') + t
    return text


def fetch(D):
    P = {'out': [], 'wish': 0, **json.loads((D / 'posts.json').read_text())}
    (D / 'img').mkdir(exist_ok=True)
    wishes(P)
    byid, drop = {p['id']: p for p in P['posts']}, set(P.get('drop', []))
    now, new, acc = int(time.time() * 1000), {}, {a['handle']: a for a in P['accounts']}
    last = max((a.get('okAt') or 0 for a in P['accounts']), default=0)
    found = accounts(acc, now)
    for h, own, whole_list, why in found:
        a = acc[h]
        print(f'{h}: ' + (f'ok, {len(own)} Beiträge' + ('' if whole_list else ' (nur die mit Bildern)') if own else f'nicht erreichbar ({why})'))
        if own:
            me = own[0].get('reposted_by') or own[0]['author']
            a['okAt'], a['handle'] = now, me['screen_name']
            if not a.get('avatar'):  # neue Quelle
                a.update(avatar=face(a['handle'], str(me.get('avatar_url') or ''), D / 'img') or '')
        if whole_list:
            a['full'] = now
        for s in own:
            p, rt = base(s), bool(s.get('reposted_by'))
            if not rt:
                a['name'] = p['name']
            if p['handle'].lower() in P['out'] or p['id'] in drop or skip(p['text']) or p['ts'] < now - NEW_DAYS * DAY:
                continue
            if p['id'] not in byid:
                p['st'] = status(p['text'])
                q = quoted(s)
                if q:
                    p['q'] = q
                byid[p['id']] = new[p['id']] = p
            if rt and p['handle'].lower() != h.lower() and a['handle'] not in byid[p['id']].setdefault('rt', []):
                byid[p['id']]['rt'].append(a['handle'])
    for i in sorted(new, key=lambda i: -new[i]['ts'])[MAX_NEW:]:
        del new[i]
    ok = sum(bool(own) for _, own, _, _ in found)
    print(f'\n{ok} von {len(acc)} Accounts erreicht')
    if not ok and now - last > ALARM_H * HOUR:
        print(f'MELDEN: seit {(now - last) / HOUR:.0f} Stunden kein Account erreichbar')
    known = {p['id']: keys(p)[0] for p in P['posts']}
    for p in media(D, new.values(), P):
        if p['ts'] > now - 3 * HOUR:  # frisch: lieber im nächsten Lauf vollständig als jetzt mit Lücke
            print(f"[{p['id']}] @{p['handle']}: Bild lädt nicht, kommt im nächsten Lauf wieder dran")
            del new[p['id']]
    same = twins(D, new.values(), P) if new else {}
    posts = sorted(new.values(), key=lambda p: -p['ts'])
    P['accounts'] = list(acc.values())
    P['_checked'] = now
    (D / 'new.json').write_text(json.dumps({'state': P, 'posts': posts}, ensure_ascii=False))
    print(f'\n{len(posts)} neue Beiträge')
    for p in posts:
        print(f"\n[{p['id']}] @{p['handle']}" + (f" (repostet von {', '.join(p['rt'])})" if p.get('rt') else '') + f" · {len(p['pics'])} Bilder\n{p['text']}")
        if same.get(p['id']):
            print('   ZEIGT DASSELBE BILD WIE:', ', '.join(same[p['id']]))
        if p.get('q'):
            q = p['q']
            print(f"   ZITIERT @{q['handle']}" + (f" (schon auf der Seite, Kennung {known[q['id']]})" if q['id'] in known else '') + f" · {len(q['pics'])} Bilder: {q['text']}")
    th = [(f"{x['id'][-6:]} Bild {n}", i['s']) for p in posts for x in (p, p.get('q') or {}) for n, i in enumerate(x.get('pics', []), 1) if (D / i['s']).exists()]
    if th:
        n = min(6, len(th))
        sheet = Image.new('RGB', (n * 330, (len(th) + n - 1) // n * 330))
        for k, (name, f) in enumerate(th):
            im = Image.open(D / f).convert('RGB')
            im.thumbnail((326, 326))
            at = k % n * 330, k // n * 330
            sheet.paste(im, at)
            ImageDraw.Draw(sheet).text(at, f' {name} ', 'white', ImageFont.load_default(20), stroke_width=4, stroke_fill='black')
        sheet.save(D / 'sheet.jpg', quality=80)
        print(f'\nBildübersicht: {D}/sheet.jpg (Reihenfolge wie oben, erst Beitrag, dann Zitat; auf jedem Bild steht das Ende der id und seine Nummer)')
    tags = sorted({k for p in P['posts'] if p['ts'] > now - 3 * DAY for k in p.get('k', [])})
    print('\nBisherige Themen:', ' | '.join(tags))
    m = {}
    for p in P['posts']:
        for k in keys(p):
            m.setdefault(k, []).append(p)
    print('\nBisherige Leaks (Kennung: Kurzfassung · Leaker):')
    for k, v in m.items():
        if max(p['ts'] for p in v) > now - 4 * DAY:
            print(f"{k}: {next((p for p in v if p['id'] == k), v[-1]).get('t')} · {', '.join(dict.fromkeys(p['handle'] for p in v))}")


def kurz(s, n=30):
    """Kurztitel für das Widget: höchstens n Zeichen, endet an einem ganzen Wort."""
    s = re.sub(r'\s+', ' ', str(s or '')).strip()
    while len(s) > n and ' ' in s:
        s = re.sub(r'(\s(und|&|mit|in|im|zu|von|für|als|der|die|das|–|-)|[\s,:;–-])+$', '', s.rsplit(' ', 1)[0], flags=re.I)
    return s[:n]


def finish(D):
    N = json.loads((D / 'new.json').read_text())
    P, new = N['state'], N['posts']
    de = json.loads((D / 'de.json').read_text()) if (D / 'de.json').exists() else {}
    before, had, prev = refs(json.loads((D / 'posts.json').read_text())), {p['id'] for p in P['posts']}, P.get('checkedAt', 0)
    now = P.pop('_checked')
    old, fresh = {k for p in P['posts'] for k in keys(p)} | had, []
    added = 0
    for p in new:
        d = de.get(p['id'])
        if p['id'] in de and d is None:
            P.setdefault('drop', []).append(p['id'])
        elif p['id'] in had:
            continue
        elif isinstance(d, dict) and str(d.get('t') or '').strip():
            p.update(t=re.sub(r'(?<![.…])\.$', '', str(d['t']).strip())[:140], k=[str(k)[:40] for k in d.get('k') or []][:4])
            p['c'] = kurz(d.get('c')) or kurz(p['t'])
            g = d.get('g') or []
            p['g'] = [str(x) for x in (g if isinstance(g, list) else [g])]
            b = d.get('p') or []
            b = {str(x) for x in (b if isinstance(b, list) else [b])}
            keep = [x for n, x in enumerate(p['pics'], 1) if str(n) in b]  # ohne die Werbebilder
            if keep:
                p.update(pics=keep, tone=tone(Image.open(D / keep[0]['s']).convert('RGB')))
            fresh.append(p)
            P['posts'].append(p)
            added += 1
        else:
            print('OHNE KURZFASSUNG, wird beim nächsten Lauf erneut angeboten:', p['id'])
    link(P['posts'], fresh)
    push = message(P['posts'], old)
    P['posts'] = sorted((p for p in P['posts'] if p['ts'] >= now - KEEP_DAYS * DAY), key=lambda p: -p['ts'])
    after = refs(P)
    files, remove = {f for f in after - before if (D / f).exists()}, sorted(before - after)
    P['drop'] = [i for i in P.get('drop', []) if (int(i) >> 22) + 1288834974657 > now - NEW_DAYS * DAY]  # in der id steckt die Zeit, Älteres holt fetch nie
    if any(a['okAt'] == now for a in P['accounts']):
        P['checkedAt'] = now
    if not added and not files and P.get('checkedAt') == prev:  # niemand erreicht. Sonst zeigt die Seite den neuen Stand, auch ohne neue Leaks
        print('NICHTS ZU VERÖFFENTLICHEN: kein Account hat geantwortet')
        return
    (D / 'posts.json').write_text(json.dumps(P, ensure_ascii=False, separators=(',', ':')))
    if (D / '.git').exists():  # Repository: alles löschen, worauf die Seite nicht mehr verweist
        for f in (D / 'img').iterdir():
            if f'img/{f.name}' not in after:
                f.unlink()
    print(f'{added} neu, {len(P["posts"])} gesamt. Veröffentlichen mit:')
    print('NACHRICHT: ' + (push or 'keine'))
    print(json.dumps({'files': [{'as': f, 'path': str(D / f)} for f in ['posts.json', *sorted(files)]], 'remove': remove}))


if __name__ == '__main__':
    {'fetch': fetch, 'finish': finish}[sys.argv[1]](Path(sys.argv[2]).resolve())
