import json, os, re, shutil, socket, subprocess, sys, threading, time
import urllib.parse, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parser import parse_filename, VIDEO_EXTS

BASE = Path(__file__).resolve().parent.parent
DATA = BASE / 'data'
DATA.mkdir(exist_ok=True)
CONFIG_F, LIB_F, UNDO_F = DATA/'config.json', DATA/'library.json', DATA/'undo.json'
lock = threading.Lock()
jobs = {}
_job_seq = [0]

def run_job(fn, label):
    _job_seq[0] += 1
    job_id = str(_job_seq[0])
    job = {'id': job_id, 'label': label, 'done': 0, 'total': 0,
           'finished': False, 'result': None, 'error': None}
    jobs[job_id] = job
    def progress(done, total):
        job['done'], job['total'] = done, total
    def worker():
        try:
            job['result'] = fn(progress)
        except Exception as e:
            job['error'] = str(e)
        job['finished'] = True
    threading.Thread(target=worker, daemon=True).start()
    return {'job': job_id}

def load(f, default):
    try: return json.loads(f.read_text(encoding='utf-8'))
    except Exception: return default
def save(f, obj):
    f.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding='utf-8')

config = load(CONFIG_F, {'sources': [], 'dest': '', 'tmdb_key': '', 'port': 8765})
library = load(LIB_F, {'items': []})   # item: id,path,kind,title,year,season,episode,quality,tmdb,watched,position,duration

def item_id(path): return re.sub(r'[^A-Za-z0-9]+', '_', path.lower())[-120:]

# ---------- scan ----------
def scan(progress=None):
    found = {}
    if progress: progress(0, 0)
    for src in config['sources']:
        root = Path(src)
        if not root.exists(): continue
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for fn in files:
                if Path(fn).suffix.lower() in VIDEO_EXTS:
                    p = str(Path(dirpath) / fn)
                    if Path(p).stat().st_size < 20_000_000: continue  # skip samples
                    found[p] = fn
    with lock:
        old = {i['path']: i for i in library['items']}
        items = []
        for p, fn in sorted(found.items()):
            if p in old:
                # Re-parse the filename on every scan so parser fixes reach
                # items already in the library (e.g. a title stored as
                # "Weapons (" by an older parser); tmdb/watched/position
                # on the stored item are preserved.
                item = old[p]
                item.update(parse_filename(fn))
                items.append(item); continue
            parsed = parse_filename(fn)
            items.append({'id': item_id(p), 'path': p, 'tmdb': None,
                          'watched': False, 'position': 0, 'duration': 0, **parsed})
        library['items'] = items
        save(LIB_F, library)
    return len(items)

# ---------- TMDB ----------
def tmdb_get(path, params):
    # Accept both a v3 API key and a v4 Read Access Token (Bearer, JWT-shaped).
    key = (config.get('tmdb_key') or '').strip()
    params = dict(params, language='en-US')
    headers = {'Accept': 'application/json'}
    if '.' in key or len(key) > 40:
        headers['Authorization'] = 'Bearer ' + key
    else:
        params['api_key'] = key
    url = 'https://api.themoviedb.org/3' + path + '?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode())

def tmdb_error():
    key = (config.get('tmdb_key') or '').strip()
    if not key:
        return 'کلید TMDB تنظیم نشده. از تنظیمات، کلید API یا توکن TMDB را وارد کن.'
    try:
        tmdb_get('/configuration', {})
        return None
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return 'کلید TMDB معتبر نیست. کلید API نسخه ۳ یا Read Access Token نسخه ۴ را از themoviedb.org بگیر و دوباره وارد کن.'
        return f'TMDB پاسخ خطا داد (کد {e.code}). چند دقیقه دیگر دوباره تلاش کن.'
    except Exception:
        return 'به TMDB وصل نشد. اتصال اینترنت را چک کن و دوباره تلاش کن.'

def download_poster(it, poster_url):
    """Save the poster next to the video file itself, never inside the app.
    Organized titles get folder.jpg in their own folder; unorganized ones
    get <filename>-poster.jpg beside the file until they are organized."""
    if not poster_url:
        return None
    folder = Path(it['path']).parent
    siblings = [i for i in library['items'] if Path(i['path']).parent == folder]
    same_title = {(i['kind'], i['title'].lower()) for i in siblings}
    if len(same_title) == 1:
        dest = folder / 'folder.jpg'
    else:
        dest = Path(it['path']).with_suffix('').with_name(
            Path(it['path']).stem + '-poster.jpg')
    try:
        if not dest.exists():
            req = urllib.request.Request(poster_url, headers={'User-Agent': 'NexusMovie'})
            dest.write_bytes(urllib.request.urlopen(req, timeout=20).read())
        return str(dest)
    except Exception:
        return None

def apply_hit(it, hit):
    poster_url = ('https://image.tmdb.org/t/p/w500' + hit['poster_path']) if hit.get('poster_path') else None
    it['tmdb'] = {
        'id': hit['id'],
        'name': hit.get('title') or hit.get('name'),
        'year': (hit.get('release_date') or hit.get('first_air_date') or '')[:4],
        'poster_file': download_poster(it, poster_url),
        'rating': round(hit.get('vote_average') or 0, 1),
        'overview': hit.get('overview') or '',
    }

def fetch_metadata(progress=None):
    err = tmdb_error()
    if err:
        return {'error': err}
    cache = {}
    done = failed = 0
    todo = [i for i in library['items'] if not i.get('tmdb')]
    for idx, it in enumerate(library['items']):
        if progress: progress(idx, len(library['items']))
        if it.get('tmdb'): continue
        key = (it['kind'], it['title'].lower(), it.get('year'))
        if key not in cache:
            try:
                if it['kind'] == 'episode':
                    q = {'query': it['title']}
                    if it.get('year'): q['first_air_date_year'] = it['year']
                    res = tmdb_get('/search/tv', q)['results']
                else:
                    q = {'query': it['title']}
                    if it.get('year'): q['year'] = it['year']
                    res = tmdb_get('/search/movie', q)['results']
                cache[key] = res[0] if res else None
            except Exception:
                cache[key] = None
        hit = cache[key]
        if hit:
            apply_hit(it, hit)
            done += 1
        else:
            failed += 1
    with lock: save(LIB_F, library)
    return {'done': done, 'failed': failed}

def search_candidates(kind, query):
    err = tmdb_error()
    if err:
        return {'error': err}
    path = '/search/tv' if kind == 'episode' else '/search/movie'
    res = tmdb_get(path, {'query': query})['results'][:8]
    return {'results': [{
        'id': h['id'], 'name': h.get('title') or h.get('name'),
        'year': (h.get('release_date') or h.get('first_air_date') or '')[:4],
        'poster': ('https://image.tmdb.org/t/p/w185' + h['poster_path']) if h.get('poster_path') else None,
        'rating': round(h.get('vote_average') or 0, 1),
        'overview': (h.get('overview') or '')[:220],
        'poster_path': h.get('poster_path'),
    } for h in res]}

def apply_match(item_id_, hit):
    targets = [i for i in library['items'] if i['id'] == item_id_]
    if not targets:
        return {'error': 'فایل پیدا نشد'}
    base = targets[0]
    if base['kind'] == 'episode':
        targets = [i for i in library['items']
                   if i['kind'] == 'episode' and i['title'].lower() == base['title'].lower()]
    for it in targets:
        apply_hit(it, hit)
    with lock: save(LIB_F, library)
    return {'updated': len(targets)}

def missing_episodes():
    series = {}
    for it in library['items']:
        if it['kind'] != 'episode':
            continue
        name = (it.get('tmdb') or {}).get('name') or it['title']
        series.setdefault(name, {}).setdefault(it['season'], set()).add(it['episode'])
    out = {}
    for name, seasons in series.items():
        gaps = {}
        for season, eps in seasons.items():
            missing = [e for e in range(1, max(eps) + 1) if e not in eps]
            if missing:
                gaps[str(season)] = missing
        if gaps:
            out[name] = gaps
    return out

# ---------- organize ----------
def safe(name):
    return re.sub(r'[<>:"/\\|?*]', '', name).strip().rstrip('.')

def target_path(it):
    dest = Path(config['dest'])
    name = safe((it.get('tmdb') or {}).get('name') or it['title'])
    name = re.sub(r'[\s\(\[]+$', '', name)  # dangling "(" from old parses
    year = (it.get('tmdb') or {}).get('year') or it.get('year')
    ext = Path(it['path']).suffix.lower()
    q = f" [{it['quality']}]" if it.get('quality') else ''
    if it['kind'] == 'episode':
        return dest / 'Series' / name / f"Season {it['season']:02d}" / \
               f"{name} - S{it['season']:02d}E{it['episode']:02d}{q}{ext}"
    folder = name if (not year or name.endswith(f'({year})')) else f"{name} ({year})"
    return dest / 'Movies' / folder / f"{folder}{q}{ext}"

def organize_plan():
    plan = []
    seen_targets = set()
    for it in library['items']:
        if not config['dest']: break
        tgt = target_path(it)
        if os.path.normcase(str(tgt)) != os.path.normcase(it['path']):
            key = os.path.normcase(str(tgt))
            # Two source files mapping to one target (e.g. duplicate copies):
            # only the first may move; the rest are flagged, never overwritten.
            dup = key in seen_targets
            seen_targets.add(key)
            plan.append({'id': it['id'], 'from': it['path'], 'to': str(tgt),
                         'exists': tgt.exists() or dup})
    return plan

def organize_execute(progress=None):
    plan = [p for p in organize_plan() if not p['exists']]
    moves, errors = [], []
    by_id = {i['id']: i for i in library['items']}
    for idx, p in enumerate(plan):
        if progress: progress(idx, len(plan))
        try:
            if Path(p['to']).exists():
                errors.append({'from': p['from'], 'error': 'مقصد وجود دارد'})
                continue
            Path(p['to']).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(p['from'], p['to'])
        except Exception as e:
            errors.append({'from': p['from'], 'error': str(e)})
            continue
        by_id[p['id']]['path'] = p['to']
        poster_file = (by_id[p['id']].get('tmdb') or {}).get('poster_file')
        if poster_file and Path(poster_file).exists():
            folder = Path(p['to']).parent
            if by_id[p['id']]['kind'] == 'episode' and folder.name.lower().startswith('season'):
                folder = folder.parent
            new_poster = folder / 'folder.jpg'
            try:
                if not new_poster.exists():
                    shutil.move(poster_file, new_poster)
                by_id[p['id']]['tmdb']['poster_file'] = str(new_poster)
            except Exception:
                pass
        moves.append(p)
        # Persist after every move so a mid-batch failure never loses
        # track of files already moved (undo stays valid).
        with lock:
            save(LIB_F, library)
            save(UNDO_F, {'moves': moves, 'at': time.time()})
    return {'moved': len(moves), 'errors': errors}

def organize_undo():
    data = load(UNDO_F, {'moves': []})
    by_path = {i['path']: i for i in library['items']}
    n = 0
    for p in reversed(data['moves']):
        if Path(p['to']).exists() and not Path(p['from']).exists():
            Path(p['from']).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(p['to'], p['from'])
            if p['to'] in by_path: by_path[p['to']]['path'] = p['from']
            n += 1
    with lock:
        save(LIB_F, library); save(UNDO_F, {'moves': []})
    return {'restored': n}


# ---------- folder posters (Windows Explorer) ----------
def _set_attrs(path, attrs):
    """Set Windows file attributes without spawning attrib.exe."""
    if sys.platform != 'win32':
        return
    import ctypes
    ctypes.windll.kernel32.SetFileAttributesW(str(path), attrs)

def folder_posters(progress=None):
    """Put each title's poster on its folder: folder.jpg for Explorer
    thumbnails + desktop.ini icon (poster.ico) so every view shows it.
    One hidden PowerShell process converts every icon in a batch, and
    attributes are set via the Windows API — no terminal windows flash."""
    groups = {}
    for it in library['items']:
        poster = (it.get('tmdb') or {}).get('poster_file')
        if not poster:
            continue
        folder = Path(it['path']).parent
        if it['kind'] == 'episode' and folder.name.lower().startswith('season'):
            folder = folder.parent
        groups.setdefault(str(folder), poster)
    folders = [(Path(f), p) for f, p in groups.items() if Path(f).exists()]
    failed = len(groups) - len(folders)
    need_ico = []
    for idx, (folder, poster) in enumerate(folders):
        if progress: progress(idx, len(folders))
        try:
            jpg = folder / 'folder.jpg'
            if not jpg.exists() and Path(poster).exists():
                shutil.copyfile(poster, jpg)
            if sys.platform == 'win32' and jpg.exists() and not (folder / 'poster.ico').exists():
                need_ico.append(folder)
        except Exception:
            failed += 1
    if need_ico and sys.platform == 'win32':
        pairs = ';'.join(
            f"@{{jpg='{f / 'folder.jpg'}';ico='{f / 'poster.ico'}'}}" for f in need_ico)
        ps = (
            "Add-Type -AssemblyName System.Drawing;"
            f"$items=@({pairs});"
            "foreach($it in $items){try{"
            "$img=[System.Drawing.Image]::FromFile($it.jpg);"
            "$bmp=New-Object System.Drawing.Bitmap($img,256,384);"
            "$ms=New-Object System.IO.MemoryStream;"
            "$bmp.Save($ms,[System.Drawing.Imaging.ImageFormat]::Png);"
            "$png=$ms.ToArray();"
            "$fs=[System.IO.File]::Create($it.ico);"
            "$bw=New-Object System.IO.BinaryWriter($fs);"
            "$bw.Write([uint16]0);$bw.Write([uint16]1);$bw.Write([uint16]1);"
            "$bw.Write([byte]0);$bw.Write([byte]0);$bw.Write([byte]0);$bw.Write([byte]0);"
            "$bw.Write([uint16]1);$bw.Write([uint16]32);"
            "$bw.Write([uint32]$png.Length);$bw.Write([uint32]22);"
            "$bw.Write($png);$bw.Close();$fs.Close();$img.Dispose()"
            "}catch{}}"
        )
        subprocess.run(
            ['powershell', '-NoProfile', '-WindowStyle', 'Hidden', '-Command', ps],
            capture_output=True, timeout=600,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    done = 0
    HIDDEN, SYSTEM, READONLY = 0x02, 0x04, 0x01
    for folder, poster in folders:
        try:
            ico = folder / 'poster.ico'
            if sys.platform == 'win32' and ico.exists():
                (folder / 'desktop.ini').write_text(
                    '[.ShellClassInfo]\r\nIconResource=poster.ico,0\r\n',
                    encoding='utf-8')
                _set_attrs(folder, SYSTEM | READONLY)
                _set_attrs(folder / 'desktop.ini', HIDDEN | SYSTEM)
                _set_attrs(ico, HIDDEN)
                _set_attrs(folder / 'folder.jpg', HIDDEN)
            done += 1
        except Exception:
            failed += 1
    if progress: progress(len(folders), len(folders))
    return {'done': done, 'failed': failed}


def pick_folder():
    """Open the native Windows folder picker and return the chosen path."""
    if sys.platform != 'win32':
        return {'error': 'انتخاب فولدر فقط روی ویندوز در دسترس است؛ مسیر را دستی بنویس.'}
    ps = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$owner=New-Object System.Windows.Forms.Form;"
        "$owner.TopMost=$true;$owner.ShowInTaskbar=$false;"
        "$owner.WindowState='Minimized';$owner.Show();$owner.Hide();"
        "$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
        "$d.Description='NexusMovie';"
        "$d.ShowNewFolderButton=$true;"
        "if($d.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK)"
        "{Write-Output $d.SelectedPath}"
    )
    try:
        out = subprocess.run(
            ['powershell', '-NoProfile', '-STA', '-WindowStyle', 'Hidden',
             '-Command', ps],
            capture_output=True, timeout=300)
        path = out.stdout.decode('utf-8', 'replace').strip()
        return {'path': path} if path else {'cancelled': True}
    except Exception as e:
        return {'error': str(e)}

# ---------- playback (mpv IPC for resume) ----------
def find_mpv():
    for cand in [BASE/'mpv'/'mpv.exe', BASE/'mpv.exe']:
        if cand.exists(): return str(cand)
    return shutil.which('mpv')

def play(it):
    mpv = find_mpv()
    if not mpv:
        if sys.platform == 'win32': os.startfile(it['path'])
        else: subprocess.Popen(['xdg-open', it['path']])
        return {'player': 'default'}
    uniq = f"{os.getpid()}-{int(time.time()*1000)}"
    pipe = rf'\\.\pipe\movie-archive-mpv-{uniq}' if sys.platform == 'win32' else f'/tmp/movie-archive-mpv-{uniq}.sock'
    args = [mpv, f'--input-ipc-server={pipe}', '--slang=fa,fas,per,eng',
            '--sub-auto=fuzzy', it['path']]
    if it.get('position', 0) > 30:
        args.insert(1, f"--start={int(it['position'])}")
    proc = subprocess.Popen(args)
    threading.Thread(target=track_position, args=(it, pipe, proc), daemon=True).start()
    return {'player': 'mpv'}

def ipc_query(pipe, command):
    msg = (json.dumps({'command': command}) + '\n').encode()
    if sys.platform == 'win32':
        with open(pipe, 'r+b', buffering=0) as f:
            f.write(msg)
            return json.loads(f.readline().decode())
    s = socket.socket(socket.AF_UNIX); s.settimeout(2); s.connect(pipe)
    s.sendall(msg); data = s.recv(65536); s.close()
    return json.loads(data.decode().splitlines()[0])

def track_position(it, pipe, proc):
    time.sleep(2)
    while proc.poll() is None:
        try:
            pos = ipc_query(pipe, ['get_property', 'time-pos']).get('data') or 0
            dur = ipc_query(pipe, ['get_property', 'duration']).get('data') or 0
            if pos:
                it['position'], it['duration'] = pos, dur
                if dur and pos / dur > 0.92:
                    it['watched'] = True; it['position'] = 0
                with lock: save(LIB_F, library)
        except Exception:
            pass
        time.sleep(5)

# ---------- HTTP ----------
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body))); self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == '/':
            html = (Path(__file__).parent / 'index.html').read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(html))); self.end_headers()
            self.wfile.write(html)
        elif u.path == '/api/library':
            self.send_json({'items': library['items'], 'config': config,
                            'missing': missing_episodes()})
        elif u.path.startswith('/poster/'):
            item_id_ = urllib.parse.unquote(u.path[len('/poster/'):])
            it = next((i for i in library['items'] if i['id'] == item_id_), None)
            pf = (it.get('tmdb') or {}).get('poster_file') if it else None
            if pf and Path(pf).exists():
                data = Path(pf).read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', 'image/jpeg')
                self.send_header('Content-Length', str(len(data))); self.end_headers()
                self.wfile.write(data)
            else:
                self.send_json({'error': 'no poster'}, 404)
        elif u.path.startswith('/api/job/'):
            job = jobs.get(u.path[len('/api/job/'):])
            self.send_json(job or {'error': 'job not found'})
        elif u.path == '/api/plan':
            self.send_json({'plan': organize_plan()})
        else:
            self.send_json({'error': 'not found'}, 404)
    def do_POST(self):
        length = int(self.headers.get('Content-Length') or 0)
        body = json.loads(self.rfile.read(length) or b'{}')
        u = urllib.parse.urlparse(self.path).path
        try:
            if u == '/api/config':
                config.update({k: body[k] for k in ('sources', 'dest', 'tmdb_key') if k in body})
                save(CONFIG_F, config); self.send_json({'ok': True})
            elif u == '/api/scan':
                self.send_json(run_job(lambda p: {'count': scan(p)}, 'اسکن فولدرها'))
            elif u == '/api/metadata':
                self.send_json(run_job(fetch_metadata, 'دریافت پوسترها'))
            elif u == '/api/organize':
                self.send_json(run_job(organize_execute, 'مرتب‌سازی فولدرها'))
            elif u == '/api/search-match':
                self.send_json(search_candidates(body.get('kind'), body.get('query', '')))
            elif u == '/api/apply-match':
                self.send_json(apply_match(body['id'], body['hit']))
            elif u == '/api/exit':
                self.send_json({'ok': True})
                threading.Timer(0.4, lambda: os._exit(0)).start()
            elif u == '/api/pick-folder':
                self.send_json(pick_folder())
            elif u == '/api/folder-posters':
                self.send_json(run_job(folder_posters, 'پوستر روی فولدرها'))
            elif u == '/api/undo':
                self.send_json(organize_undo())
            elif u == '/api/play':
                it = next(i for i in library['items'] if i['id'] == body['id'])
                self.send_json(play(it))
            elif u == '/api/watched':
                it = next(i for i in library['items'] if i['id'] == body['id'])
                it['watched'] = bool(body['watched'])
                if it['watched']: it['position'] = 0
                with lock: save(LIB_F, library)
                self.send_json({'ok': True})
            else:
                self.send_json({'error': 'not found'}, 404)
        except Exception as e:
            self.send_json({'error': str(e)}, 500)

def stop_previous_instance():
    """Single instance: a new launch replaces the old server, so updating
    the app never leaves a stale version answering on the port."""
    pid_file = DATA / 'server.pid'
    try:
        old_pid = int(pid_file.read_text().strip())
    except Exception:
        old_pid = None
    if old_pid and old_pid != os.getpid():
        try:
            if sys.platform == 'win32':
                subprocess.run(['taskkill', '/PID', str(old_pid), '/F'],
                               capture_output=True, timeout=10)
            else:
                os.kill(old_pid, 15)
            time.sleep(0.6)
        except Exception:
            pass
    if sys.platform == 'win32':
        try:
            port = config.get('port', 8765)
            ps = (f"Get-NetTCPConnection -LocalPort {port} -State Listen "
                  "-ErrorAction SilentlyContinue | "
                  "Select-Object -ExpandProperty OwningProcess -Unique")
            out = subprocess.run(
                ['powershell', '-NoProfile', '-WindowStyle', 'Hidden',
                 '-Command', ps],
                capture_output=True, timeout=20,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            for line in out.stdout.decode('utf-8', 'replace').split():
                pid = int(line)
                if pid != os.getpid():
                    subprocess.run(['taskkill', '/PID', str(pid), '/F'],
                                   capture_output=True, timeout=10,
                                   creationflags=getattr(
                                       subprocess, 'CREATE_NO_WINDOW', 0))
            time.sleep(0.6)
        except Exception:
            pass
    pid_file.write_text(str(os.getpid()))

if __name__ == '__main__':
    stop_previous_instance()
    base_port = config.get('port', 8765)
    srv = port = None
    # pythonw has no console: never die silently on a busy port (e.g. a
    # second start.bat click) — walk to the next free port and log it.
    for cand in range(base_port, base_port + 20):
        try:
            srv = ThreadingHTTPServer(('127.0.0.1', cand), H)
            port = cand
            break
        except OSError:
            continue
    if srv is None:
        (DATA / 'error.log').write_text(
            f'No free port in {base_port}-{base_port + 19}\n', encoding='utf-8')
        sys.exit(1)
    (DATA / 'server.log').write_text(
        f'Movie Archive: http://127.0.0.1:{port}\n', encoding='utf-8')
    print(f'Movie Archive: http://127.0.0.1:{port}')
    if '--no-browser' not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(f'http://127.0.0.1:{port}')).start()
    srv.serve_forever()
