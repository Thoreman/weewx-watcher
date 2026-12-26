"""updatecheck: says when WeeWX or an installed extension has a newer version.

Checks once a week in the background, writes the result to the log and, if set
up, sends a Telegram message the first time a new version is seen. It never
installs or changes anything.

    python3 updatecheck.py                    check now and print the result
    python3 updatecheck.py --telegram-setup   connect a Telegram bot
    python3 updatecheck.py --telegram-test    send a test message

Copyright (C) 2026 Thoreman. GPLv3, see LICENSE.
"""
import argparse
import ast
import getpass
import io
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import warnings
import zipfile

VERSION = '0.1.0'
log = logging.getLogger(__name__)

# Installer name (lower case) -> (where it is published, what holds its true version:
# a module, a skin's skin.conf or None). An extension can say where it is published
# itself, with UPDATE_SOURCE = 'github:owner/repository' in its install.py, and
# [UpdateCheck] [[extensions]] overrides both.
KNOWN = {
    'airlink': ('github:chaunceygardiner/weewx-airlink', None),
    'belchertown': ('github:poblabs/weewx-belchertown', None),
    'bootstrap': ('github:brewster76/fuzzy-archer', None),
    'ecowittcustom': ('zip:https://github.com/WernerKr/Ecowitt-or-DAVIS-stations-and-Season-skin'
                      '/raw/HEAD/ecowittcustom.zip', 'ecowittcustom'),
    'forecast': ('github:matthewwall/weewx-forecast', None),
    'gts': ('github:roe-dl/weewx-GTS', None),
    'gtown': (None, 'skins/gtown/skin.conf'),
    'gtown-api': (None, 'gtown_api'),
    'influx': ('github:matthewwall/weewx-influx', 'influx'),
    'interceptor': ('github:matthewwall/weewx-interceptor', 'interceptor'),
    'jas': ('github:bellrichm/weewx-jas', None),
    'mqtt': ('github:matthewwall/weewx-mqtt', 'mqtt'),
    'mqttsubscribe': ('github:bellrichm/WeeWX-MQTTSubscribe', None),
    'neowx-material': ('github:seehase/neowx-material', None),
    'new-belchertown': ('github:uajqq/weewx-belchertown-new', None),
    'owm': ('github:matthewwall/weewx-owm', 'owm'),
    'purple': ('github:chaunceygardiner/weewx-purple', None),
    'rtcr': (None, 'rtcr'),
    'sdr': ('github:matthewwall/weewx-sdr', 'sdr'),
    'skyfield almanac': ('github:roe-dl/weewx-skyfield-almanac', 'skyfieldalmanac'),
    'weatherflowudp': ('github:captain-coredump/weatherflow-udp', None),
    'windguru': ('github:claudobahn/weewx-windguru', 'windguru'),
    'windy': ('github:matthewwall/weewx-windy', 'windy'),
    'wxgraphic': ('github:glennmckechnie/weewx-wxgraphic', None),
    'xaggs': ('github:tkeffer/weewx-xaggs', None),
}
WEEWX = 'github:weewx/weewx'

UPDATE, CURRENT, UNKNOWN = 'update', 'current', 'unknown'
DAY = 86400
MAX_BYTES = 20_000_000


# ---- versions ---------------------------------------------------------------

def parse(text):
    """'weewx-belchertown-3.2.3' -> ((3, 2, 3), stable), or None."""
    m = re.search(r'(?<![\d.])(\d+(?:\.\d+)*)[-_.]?(a|b|rc|alpha|beta|dev|pre)?', str(text or ''), re.I)
    if not m:
        return None
    parts = [int(p) for p in m[1].split('.')]
    while len(parts) > 1 and parts[-1] == 0:        # 2.0 is 2
        parts.pop()
    return tuple(parts), not m[2]


def plain(text):
    """The version alone, as its author writes it."""
    m = re.search(r'(?<![\d.])\d+(?:\.\d+)*(?:[-_.]?(?:a|b|rc|alpha|beta|dev|pre)[\w.]*)?', str(text or ''), re.I)
    return m[0] if m else None


def newest(versions):
    """The highest stable version, or None."""
    stable = [(parse(v)[0], plain(v)) for v in versions if parse(v) and parse(v)[1]]
    return max(stable)[1] if stable else None


def is_newer(latest, installed):
    a, b = parse(latest), parse(installed)
    # a final release follows its own test versions
    return a[0] > b[0] or (a[0] == b[0] and a[1] and not b[1])


# ---- reading files, never running them --------------------------------------

def _text(node, names):
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float)):
        return str(node.value)
    return names.get(node.id) if isinstance(node, ast.Name) else None


def read_source(text):
    """(name, version, every string) of an install.py or a module."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')     # other people's code
            tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None, None, []
    names, name, version = {}, None, None
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            v = _text(n.value, names)
            if v is not None:
                names.setdefault(n.targets[0].id, v)
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            for k in n.keywords:
                if k.arg == 'version':
                    version = version or _text(k.value, names)
                elif k.arg == 'name':
                    name = name or _text(k.value, names)
    if not version:
        found = [v for k, v in names.items() if re.search(r'(^|_)version_*$', k, re.I)
                 and not re.search('required|min|python|weewx', k, re.I) and parse(v)]
        version = found[0] if found else None
    strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    return name, version, strings


def _read(path):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read()
    except OSError:
        return None


def true_version(user_dir, where):
    if where.endswith('.conf'):
        text = _read(os.path.join(os.path.dirname(os.path.dirname(user_dir)), *where.split('/')))
        m = re.search(r'(?mi)^\s*\w*version\s*=\s*["\']?([\w.]+)', text or '')
        return m and m[1]
    return read_source(_read(os.path.join(user_dir, where + '.py')) or '')[1]


def _on(value, default=True):
    return default if value is None else str(value).strip().lower() in ('true', 'yes', 'on', '1')


def _list(value):
    items = value if isinstance(value, (list, tuple)) else str(value or '').split(',')
    return [str(i).strip() for i in items if str(i).strip()]


def in_use(config, modules, skins):
    """False only when everything the extension brought is known to be unused."""
    if not modules and not skins:
        return True
    services = [s for v in ((config.get('Engine') or {}).get('Services') or {}).values() for s in _list(v)]
    driver = (config.get(str((config.get('Station') or {}).get('station_type'))) or {})
    driver = driver.get('driver') if hasattr(driver, 'get') else None
    if any(s.startswith('user.%s.' % m) or s == 'user.' + m for m in modules for s in services + [str(driver)]):
        return True
    return any(str(r.get('skin')) in skins and _on(r.get('enable'))
               for r in (config.get('StdReport') or {}).values() if hasattr(r, 'get') and r.get('skin'))


def installed(user_dir, config):
    """[{name, version, source, used}] for each extension found."""
    extra = {k.lower(): str(v) for k, v in ((config.get('UpdateCheck') or {}).get('extensions') or {}).items()}
    notes = {k.lower(): ', '.join(_list(v)) for k, v in ((config.get('UpdateCheck') or {}).get('notes') or {}).items()}
    ignore = {n.lower() for n in _list((config.get('UpdateCheck') or {}).get('ignore'))} | {'updatecheck'}
    out, seen, claimed, base = [], set(), {'__init__', 'extensions', 'updatecheck'}, os.path.join(user_dir, 'installer')

    def add(name, version, modules, skins, own=None, link=None):
        key = name.lower()
        seen.add(key)
        source, module = KNOWN.get(key, (None, None))
        if module:
            version = true_version(user_dir, module) or version
            if not module.endswith('.conf'):
                modules = modules | {module}
        claimed.update(modules)
        if key not in ignore:
            out.append({'name': name, 'version': plain(version), 'source': extra.get(key) or own or source or link,
                        'used': in_use(config, modules, skins), 'note': notes.get(key)})

    for folder in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        text = _read(os.path.join(base, folder, 'install.py'))
        if text is None:
            continue
        name, version, strings = read_source(text)
        every = '\n'.join(strings)
        own = re.search(r'(?m)^\s*UPDATE_SOURCE\s*=\s*["\']((?:github|zip):[^"\']+)', text)
        links = {m for m in re.findall(r'github\.com/([\w.-]+/[\w.-]+)', text) if not m.lower().startswith('weewx/')}
        links = {re.sub(r'\.git$', '', m).lower(): re.sub(r'\.git$', '', m) for m in links}
        add(name or folder, version, set(re.findall(r'\bbin/user/(\w+)\.py', every)),
            set(re.findall(r'\bskins/([\w.-]+)/', every)),
            own and own[1], 'github:' + next(iter(links.values())) if len(links) == 1 else None)
    # copied in by hand, so WeeWX does not list them
    for key, (_, module) in KNOWN.items():
        if module and not module.endswith('.conf') and key not in seen and os.path.exists(os.path.join(user_dir, module + '.py')):
            add(key, None, set(), set())
    # and those nothing is known about: an extension's own helpers share its name
    stems = tuple(re.sub(r'\W+', '_', n) for n in seen)
    loose = sorted(f[:-3] for f in os.listdir(user_dir) if f.endswith('.py') and f[:-3] not in claimed
                   and not f.lower().startswith(stems)) if os.path.isdir(user_dir) else []
    for name in loose:
        if name.lower() not in ignore:
            out.append({'name': name + '.py', 'version': None, 'source': extra.get(name.lower()), 'loose': True,
                        'used': in_use(config, {name}, set()), 'note': notes.get(name.lower())})
            if out[-1]['source']:
                out[-1]['version'] = plain(true_version(user_dir, name))
    return out


# ---- what is published ------------------------------------------------------

def fetch(url, data=None):
    req = urllib.request.Request(url, data=data, headers={'User-Agent': 'weewx-updatecheck'})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read(MAX_BYTES)


def _maybe(get, url):
    """The answer, or None when there is no such page. Other failures raise."""
    try:
        return get(url)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def latest(source, get=fetch):
    """(newest stable version or None, page to read about it)."""
    kind, _, where = source.partition(':')
    if kind == 'github' and re.fullmatch(r'[\w.-]+/[\w.-]+', where):
        api, page = 'https://api.github.com/repos/' + where, 'https://github.com/' + where
        release = _maybe(get, api + '/releases/latest')
        tags = _maybe(get, api + '/tags?per_page=30')
        found = [t.get('name') for t in json.loads(tags or b'[]')]
        if release:
            found.append(json.loads(release).get('tag_name'))
        else:
            text = _maybe(get, 'https://raw.githubusercontent.com/%s/HEAD/install.py' % where)
            found.append(read_source((text or b'').decode('utf-8', 'replace'))[1])
        return newest(found), page + ('/releases' if release else '')
    if kind == 'zip' and where.startswith('https://'):
        page = re.sub(r'/raw/.*', '', where)
        data = _maybe(get, where)
        if data is None:
            return None, page
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            files = [i for i in z.infolist() if i.filename.endswith('.py') and i.file_size < 2_000_000]
            files.sort(key=lambda i: not i.filename.endswith('install.py'))
            for i in files:
                v = newest([read_source(z.read(i).decode('utf-8', 'replace'))[1]])
                if v:
                    return v, page
        return None, page
    raise ValueError('source not understood')


def check(items, get=fetch):
    """Adds state, latest, page and why to each item."""
    for i in items:
        i.update(state=UNKNOWN, latest=None, page=None, why=None, retry=False)
        if not i['source']:
            i['why'] = 'not known where it is published'
            continue
        try:
            i['latest'], i['page'] = latest(i['source'], get)
        except ValueError as e:             # includes an answer that is not JSON
            i['why'] = str(e) if str(e) == 'source not understood' else 'unexpected answer'
        except Exception as e:
            i['why'], i['retry'] = 'could not be reached (%s)' % type(e).__name__, True
        else:
            if not i['latest']:
                i['why'] = 'no version published'
            elif not parse(i['version']):
                i['why'] = 'installed version not known; latest is ' + i['latest']
            else:
                i['state'] = UPDATE if is_newer(i['latest'], i['version']) else CURRENT
    return items


def report(items):
    """Lines for the log or the terminal."""
    groups = (('Update available', lambda i: i['state'] == UPDATE and i['used']),
              ('Update available, but switched off here', lambda i: i['state'] == UPDATE and not i['used']),
              ('Up to date', lambda i: i['state'] == CURRENT),
              ('Could not check', lambda i: i['state'] == UNKNOWN and not (i.get('loose') and not i['source'])))
    for title, wanted in groups:
        rows = [i for i in items if wanted(i)]
        if rows and title == 'Up to date':
            yield title + ': ' + ', '.join('%s %s' % (i['name'], i['version']) for i in rows)
        elif rows:
            for i in rows:
                yield '%s: %s %s' % (title, i['name'], '%s -> %s  %s' % (i['version'], i['latest'], i['page'])
                                     + ('  NOTE: ' + i['note'] if i['note'] else '')
                                     if i['state'] == UPDATE else '%s, %s' % (i['version'] or '', i['why']))
    loose = [i['name'] for i in items if i.get('loose') and not i['source']]
    if loose:
        yield 'Copied in by hand, so not checked: ' + ', '.join(loose)


# ---- telegram ---------------------------------------------------------------

def telegram(token, method, get=fetch, **params):
    """The address carries the token, so an error passes on its type only."""
    try:
        d = json.loads(get('https://api.telegram.org/bot%s/%s' % (token, method),
                           urllib.parse.urlencode(params).encode()))
    except Exception as e:
        code = ' %d' % e.code if isinstance(e, urllib.error.HTTPError) else ''
        raise RuntimeError('Telegram: ' + type(e).__name__ + code) from None
    if not d.get('ok'):
        raise RuntimeError('Telegram refused the request')
    return d['result']


def message(items):
    return '\n'.join(['WeeWX updates available:'] + ['• %s %s → %s\n  %s' % (
        i['name'], i['version'], i['latest'], i['page']) + ('\n  ⚠ ' + i['note'] if i['note'] else '') for i in items])


# ---- a round ----------------------------------------------------------------

class Checker:
    def __init__(self, config, user_dir, weewx_version, get=fetch, clock=time.time):
        self.config, self.user_dir, self.weewx_version = config, user_dir, weewx_version
        self.get, self.clock = get, clock
        root = str(((config.get('DatabaseTypes') or {}).get('SQLite') or {}).get('SQLITE_ROOT') or 'archive')
        self.folder = os.path.join(str(config.get('WEEWX_ROOT') or os.path.dirname(os.path.dirname(user_dir))), root)
        self.state_file = os.path.join(self.folder, 'updatecheck.json')
        self.telegram_file = os.path.join(self.folder, 'updatecheck-telegram.json')
        try:
            days = float((config.get('UpdateCheck') or {}).get('interval_days', 7))
        except (TypeError, ValueError):
            days = 7
        self.interval = max(1, days) * DAY

    def load(self, path):
        try:
            d = json.loads(_read(path) or '{}')
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}

    def save(self, path, data):
        """Private, and owned like the folder, so WeeWX can read what root wrote."""
        tmp = path + '.tmp'
        if os.path.exists(tmp):
            os.remove(tmp)
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as f:
            json.dump(data, f)
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            own = os.stat(self.folder)
            os.chown(tmp, own.st_uid, own.st_gid)
        os.replace(tmp, path)

    def due(self):
        nxt, now = self.load(self.state_file).get('next'), self.clock()
        # a time too far ahead means the clock was wrong when it was written
        return not isinstance(nxt, (int, float)) or now >= nxt or nxt - now > 2 * self.interval

    def look(self):
        weewx = {'name': 'WeeWX', 'version': plain(self.weewx_version), 'source': WEEWX, 'used': True, 'note': None}
        return check([weewx] + installed(self.user_dir, self.config), self.get)

    def run(self):
        """Check, log, and message about versions not mentioned before."""
        state = self.load(self.state_file)
        told = state.get('told') if isinstance(state.get('told'), dict) else {}
        items = self.look()
        for line in report(items):
            log.log(logging.WARNING if line.startswith('Update available:') else logging.INFO, line)
        fresh = [i for i in items if i['state'] == UPDATE and i['used'] and told.get(i['name']) != i['latest']]
        failed = any(i['retry'] for i in items)
        bot = self.load(self.telegram_file)
        if fresh and bot.get('token'):
            try:
                telegram(bot['token'], 'sendMessage', self.get, chat_id=bot['chat'], text=message(fresh),
                         disable_web_page_preview='true')
                told.update((i['name'], i['latest']) for i in fresh)
            except Exception as e:
                failed = True
                log.error('message not sent: %s', e)
        # after a failure, tomorrow rather than next week
        self.save(self.state_file, {'next': self.clock() + (DAY if failed else self.interval), 'told': told})
        return items


try:
    import weewx
    from weewx.engine import StdService
except ImportError:                     # run by hand
    weewx = None
else:
    class UpdateCheck(StdService):
        """Looks at the clock with each archive record; the work is done apart."""

        def __init__(self, engine, config_dict):
            super().__init__(engine, config_dict)
            if not _on((config_dict.get('UpdateCheck') or {}).get('enable')):
                log.info('switched off')
                return
            self.checker = Checker(config_dict, os.path.dirname(os.path.abspath(__file__)), weewx.__version__)
            self.job, self.next_look = None, 0
            self.bind(weewx.NEW_ARCHIVE_RECORD, self.tick)
            log.info('version %s, checking every %g days', VERSION, self.checker.interval / DAY)

        def tick(self, _event):
            now = time.time()
            if now < self.next_look or (self.job and self.job.is_alive()):
                return
            self.next_look = now + 3600     # also holds back a check that keeps failing
            if self.checker.due():
                self.job = threading.Thread(target=self.work, name='updatecheck', daemon=True)
                self.job.start()

        def work(self):
            try:
                self.checker.run()
            except Exception:
                log.exception('check failed')


# ---- by hand ----------------------------------------------------------------

def setup_telegram(checker):
    print('1. In Telegram, message @BotFather, send /newbot and follow the steps.\n'
          '2. Paste the token it gives you below. It is not shown.')
    token = getpass.getpass('Token: ').strip()
    bot = telegram(token, 'getMe')
    print('3. Now open https://t.me/%s and press Start (waiting two minutes).' % bot['username'])
    end = time.time() + 120
    while time.time() < end:
        chats = [u['message']['chat'] for u in telegram(token, 'getUpdates') if u.get('message')]
        if chats:
            chat = chats[-1]
            telegram(token, 'sendMessage', chat_id=chat['id'], text='WeeWX update messages will arrive here.')
            checker.save(checker.telegram_file, {'token': token, 'chat': chat['id']})
            # look again within the hour, so what is already out of date is sent
            checker.save(checker.state_file, dict(checker.load(checker.state_file), next=0))
            print('Connected to %s. A test message is on its way.' % (chat.get('first_name') or chat.get('title')))
            return 0
        time.sleep(3)
    print('No message arrived. Nothing was saved.')
    return 1


def main():
    p = argparse.ArgumentParser(description='Says when WeeWX or an installed extension has a newer version.')
    p.add_argument('--config', default='/etc/weewx/weewx.conf' if os.path.exists('/etc/weewx/weewx.conf')
                   else os.path.expanduser('~/weewx-data/weewx.conf'))
    p.add_argument('--telegram-setup', action='store_true')
    p.add_argument('--telegram-test', action='store_true')
    a = p.parse_args()
    import configobj
    config = configobj.ConfigObj(a.config, encoding='utf-8', file_error=True)
    config['WEEWX_ROOT'] = os.path.join(os.path.dirname(os.path.abspath(a.config)),
                                        os.path.expanduser(str(config.get('WEEWX_ROOT') or '')))
    version = weewx.__version__ if weewx else None
    if not version:
        try:
            version = subprocess.run(['weectl', '--version'], capture_output=True, text=True, timeout=30).stdout
        except OSError:
            pass
    checker = Checker(config, os.path.dirname(os.path.abspath(__file__)), version)
    try:
        if a.telegram_setup:
            return setup_telegram(checker)
        if a.telegram_test:
            bot = checker.load(checker.telegram_file)
            if not bot.get('token'):
                print('Telegram is not set up, or needs sudo to read. See --telegram-setup.')
                return 1
            telegram(bot['token'], 'sendMessage', chat_id=bot['chat'], text='Test message from WeeWX updatecheck.')
            print('Sent.')
            return 0
    except RuntimeError as e:
        print(e)
        return 1
    print('\n'.join(report(checker.look())))
    return 0


if __name__ == '__main__':
    sys.exit(main())
