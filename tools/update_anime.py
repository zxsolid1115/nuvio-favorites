"""Rebuilds the anime lists in anime/ from public data. Runs monthly (see .github/workflows)."""
import collections, csv, datetime, io, json, os, re, shutil, sys, tempfile, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'anime')
BLOCKED = os.path.join(ROOT, 'tools', 'blocked.json')
NOW = datetime.datetime.now(datetime.timezone.utc).date()
TODAY = NOW.isoformat()
MAL = 'https://raw.githubusercontent.com/meesvandongen/anime-dataset/main/data/anime.csv'
IDS = 'https://raw.githubusercontent.com/Fribb/anime-lists/master/anime-list-full.json'
TAGS = 'https://github.com/manami-project/anime-offline-database/releases/latest/download/anime-offline-database-minified.json'
csv.field_size_limit(10**9)

G = {1:'Action',2:'Adventure',4:'Comedy',6:'Mythology',7:'Mystery',8:'Drama',10:'Fantasy',13:'Historical',14:'Horror',15:'Kids',17:'Martial Arts',18:'Mecha',19:'Music',20:'Parody',21:'Samurai',22:'Romance',23:'School',24:'Sci-Fi',25:'Shoujo',27:'Shounen',29:'Space',30:'Sports',31:'Super Power',32:'Vampire',36:'Slice of Life',37:'Supernatural',38:'Military',39:'Detective',40:'Psychological',41:'Thriller',42:'Seinen',43:'Josei',46:'Award Winning',47:'Gourmet',48:'Workplace',55:'Delinquents',58:'Gore',59:'High Stakes Game',62:'Isekai',63:'Relaxing',66:'Magical Girls',67:'Medical',68:'Organized Crime',72:'Reincarnation',76:'Survival',78:'Time Travel',79:'Video Game'}
# Ecchi, Hentai, Girls Love, Boys Love, Harem, Erotica, Magical Sex Shift, Reverse Harem
BAD = {9, 12, 26, 28, 35, 49, 65, 73}
BAD_TAGS = {'erotica','yaoi','hentai','bl','gl','shounen ai','shounen-ai','shoujo ai','shoujo-ai'}
GENRES = ['Shounen','Action','Isekai','Adventure','Fantasy','Comedy','Romance','Drama','Slice of Life','School','Sci-Fi','Mystery','Thriller','Psychological','Horror','Supernatural','Seinen','Shoujo','Josei','Sports','Mecha','Martial Arts','Samurai','Super Power','Historical','Military','Space','Detective','Vampire','Survival','Time Travel','Reincarnation','Mythology','Organized Crime','Delinquents','High Stakes Game','Video Game','Gourmet','Music','Magical Girls','Relaxing','Parody','Workplace','Medical','Gore','Kids','Award Winning']
DECADES = ['2020 - Now','2010 - 2019','2000 - 2009','1990 - 1999','1980 - 1989','1970 - 1979','Before 1970']


def get(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'nuvio-favorites-updater'})
    for attempt in range(3):
        try:
            return urllib.request.urlopen(req, timeout=180).read().decode('utf-8')
        except Exception as e:
            err = e
    raise err


def decade(y):
    return 'Before 1970' if y < 1970 else '2020 - Now' if y >= 2020 else f'{y//10*10} - {y//10*10+9}'


def genre_ids(r):
    return {int(x) for x in r['genres'].split(';') if x}


def users(r):
    return int(r['num_list_users'] or 0)


def load():
    mal = {int(r['id']): r for r in csv.DictReader(io.StringIO(get(MAL)))}
    ids = json.loads(get(IDS))
    blocked = set(json.load(open(BLOCKED))) if os.path.exists(BLOCKED) else set()
    tags = {}
    try:  # second check only; the titles it caught before stay in blocked.json
        for a in json.loads(get(TAGS))['data']:
            for s in a['sources']:
                m = re.match(r'https://myanimelist.net/anime/(\d+)', s)
                if m:
                    tags[int(m[1])] = set(a['tags'])
    except Exception as e:
        print('tag source skipped:', e)
    groups = collections.defaultdict(list)
    for x in ids:
        i, im = x.get('mal_id'), x.get('imdb_id')
        im = im[0] if isinstance(im, list) and im else im
        if not i or not im or not str(im).startswith('tt') or i not in mal:
            continue
        r = mal[i]; t = r['media_type']; td = x.get('themoviedb_id')
        td = td if isinstance(td, dict) else {}
        if r['rating'] == 'rx' or not r['start_date'] or r['start_date'] > TODAY or r['status'] == 'not_yet_aired':
            continue
        if t == 'movie' and (td.get('movie') or not td.get('tv')): k = 'movie'
        elif t in ('tv', 'ona', 'ova') and not td.get('movie'): k = 'series'
        else: continue
        groups[(k, im)].append((i, r, t))
    items = []
    for (k, im), L in groups.items():
        main = [e for e in L if e[2] == ('movie' if k == 'movie' else 'tv')] or L
        main.sort(key=lambda e: (e[1]['start_date'], -users(e[1])))
        i, r, _ = main[0]
        g = set().union(*(genre_ids(e[1]) for e in main))
        if g & BAD:
            continue
        if tags.get(i, set()) & BAD_TAGS:
            blocked.add(im)
        if im in blocked:
            continue
        items.append(dict(id=im, type=k, name=(r['titleEn'] or r['title']).strip(), year=int(r['start_date'][:4]), pop=max(users(e[1]) for e in L), g={G[x] for x in g if x in G}, score=float(r['mean'] or 0), n=int(r['num_scoring_users'] or 0), img=r['image']))
    items.sort(key=lambda x: (-x['pop'], x['id']))
    return items, blocked


def meta(x):
    poster = f"https://cdn.myanimelist.net/images/anime/{x['img']}l.jpg" if x['img'] else f"https://images.metahub.space/poster/medium/{x['id']}/img"
    return {'id': x['id'], 'type': x['type'], 'name': x['name'], 'poster': poster, 'posterShape': 'poster', 'background': f"https://images.metahub.space/background/medium/{x['id']}/img", 'releaseInfo': str(x['year']), 'genres': sorted(x['g'])}


def build(items, dest):
    cats = []; sizes = {}
    def cat(cid, names, groups, cap=300, least=5):
        for t in ('series', 'movie'):
            opts = []
            for o, f, key in groups:
                L = [x for x in items if (x['type'] == t or (cid == 'anime-genres' and t == 'series')) and f(x)]
                if len(L) < least:
                    continue
                L = sorted(L, key=key, reverse=True)[:cap]
                opts.append(o); sizes[(t, cid, o)] = len(L)
                d = f'{dest}/catalog/{t}/{cid}'; os.makedirs(d, exist_ok=True)
                with open(f'{d}/genre={o}.json', 'w', encoding='utf-8') as fh:
                    json.dump({'metas': [meta(x) for x in L]}, fh, ensure_ascii=False, separators=(',', ':'))
            cats.append({'type': t, 'id': cid, 'name': names[t == 'movie'], 'showInHome': False, 'genres': opts, 'extra': [{'name': 'genre', 'isRequired': True, 'options': opts}], 'extraRequired': ['genre'], 'extraSupported': ['genre']})
    pop = lambda x: x['pop']
    weighted = lambda x: (x['n'] * x['score'] + 8000 * 6.6) / (x['n'] + 8000)
    cat('anime-decades', ('أنمي حسب العقد', 'أفلام أنمي حسب العقد'), [(d, lambda x, d=d: decade(x['year']) == d, pop) for d in DECADES], cap=400)
    cat('anime-genres', ('أنمي حسب التصنيف', 'أفلام أنمي حسب التصنيف'), [(g, lambda x, g=g: g in x['g'], pop) for g in GENRES], cap=400)
    cat('anime-years', ('أنمي حسب السنة', 'أفلام أنمي حسب السنة'), [(str(y), lambda x, y=y: x['year'] == y, pop) for y in range(NOW.year, 1959, -1)], least=1)
    cat('anime-top', ('أفضل الأنمي', 'أفضل أفلام الأنمي'), [('Most Popular', lambda x: True, pop), ('Top Rated', lambda x: x['n'] >= 3000, weighted)])
    return cats, sizes


def main():
    old = json.load(open(f'{OUT}/manifest.json', encoding='utf-8'))
    items, blocked = load()
    tmp = tempfile.mkdtemp()
    cats, sizes = build(items, tmp)
    # Safety: never publish broken or shrunken lists. On any problem the current lists stay.
    problems = []
    for c in old['catalogs']:
        for o in c['genres']:
            key = (c['type'], c['id'], o)
            before = len(json.load(open(f"{OUT}/catalog/{c['type']}/{c['id']}/genre={o}.json", encoding='utf-8'))['metas'])
            after = sizes.get(key, 0)
            if after == 0 or (before >= 20 and after < before * 0.8):
                problems.append(f'{key}: {before} -> {after}')
    if problems:
        sys.exit('Lists not updated:\n' + '\n'.join(problems))
    shutil.rmtree(f'{OUT}/catalog'); shutil.copytree(f'{tmp}/catalog', f'{OUT}/catalog')
    json.dump(sorted(blocked), open(BLOCKED, 'w'), indent=0)
    new = dict(old, version=f'1.3.{NOW:%Y%m}', catalogs=cats)
    with open(f'{OUT}/manifest.json', 'w', encoding='utf-8') as fh:
        json.dump(new, fh, ensure_ascii=False, indent=1)
    print(f'{len(items)} titles, {len(blocked)} blocked by tags')


if __name__ == '__main__':
    main()
