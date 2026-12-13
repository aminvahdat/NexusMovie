import re

VIDEO_EXTS = {'.mkv', '.mp4', '.avi', '.mov', '.wmv', '.m4v', '.ts', '.webm'}
JUNK = re.compile(r'\b(1080p|720p|480p|2160p|4k|uhd|hdr10\+?|hdr|dv|dolby|vision|atmos|'
                  r'web-?dl|webrip|blu-?ray|bdrip|brrip|hdtv|dvdrip|remux|'
                  r'x264|x265|h\.?264|h\.?265|hevc|av1|10bit|'
                  r'aac|ac3|dts|ddp?5\.1|ddp?|truehd|flac|mp3|'
                  r'amzn|nf|dsnp|hmax|atvp|pcok|hulu|paramount|'
                  r'proper|repack|internal|limited|extended|unrated|directors\.?cut|'
                  r'multi|dual|farsi|persian|dubbed|subbed|hardsub|softsub)\b', re.I)
EP = re.compile(r'\bS(\d{1,2})E(\d{1,3})(?:E(\d{1,3}))?\b', re.I)
EP2 = re.compile(r'\b(\d{1,2})x(\d{2,3})\b')
YEAR = re.compile(r'\b(19\d{2}|20[0-3]\d)\b')
QUALITY = re.compile(r'\b(2160p|1080p|720p|480p)\b', re.I)

def clean_title(raw):
    t = raw.replace('.', ' ').replace('_', ' ')
    t = re.sub(r'\[.*?\]|\(.*?\)', ' ', t)
    t = JUNK.sub(' ', t)
    t = re.sub(r'\s*-\s*$', '', t)
    t = re.sub(r'\s+', ' ', t).strip(' -()[]')
    return t

def parse_filename(name):
    """Return dict: kind movie|episode, title, year, season, episode, quality."""
    stem = re.sub(r'\.[A-Za-z0-9]{2,4}$', '', name)
    quality_m = QUALITY.search(stem)
    quality = quality_m.group(1).lower() if quality_m else None
    ep = EP.search(stem) or EP2.search(stem)
    if ep:
        season, episode = int(ep.group(1)), int(ep.group(2))
        title = clean_title(stem[:ep.start()])
        year_m = YEAR.search(title)
        year = int(year_m.group(1)) if year_m else None
        if year_m:
            title = clean_title(title[:year_m.start()])
        return {'kind': 'episode', 'title': title, 'year': year,
                'season': season, 'episode': episode, 'quality': quality}
    year_m = None
    for m in YEAR.finditer(stem):
        year_m = m
        if m.start() > 0:
            break
    if year_m and year_m.start() > 0:
        title = clean_title(stem[:year_m.start()])
        year = int(year_m.group(1))
    else:
        title, year = clean_title(stem), None
        q = QUALITY.search(title)
        if q:
            title = clean_title(title[:q.start()])
    return {'kind': 'movie', 'title': title, 'year': year,
            'season': None, 'episode': None, 'quality': quality}
