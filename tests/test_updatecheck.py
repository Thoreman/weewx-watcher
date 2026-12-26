import io
import json
import logging
import os
import sys
import urllib.error
import zipfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'bin', 'user'))
import updatecheck as u  # noqa: E402

GH = 'https://api.github.com/repos/'
RAW = 'https://raw.githubusercontent.com/'


def web(pages):
    """A pretend internet; an address it lacks answers 404, an exception is raised."""
    def get(url, data=None):
        get.asked.append((url, data))
        v = pages.get(url)
        if v is None:
            raise urllib.error.HTTPError(url, 404, 'no', {}, None)
        if isinstance(v, Exception):
            raise v
        return v if isinstance(v, bytes) else json.dumps(v).encode()
    get.asked = []
    return get


@pytest.mark.parametrize('new, old, want', [
    ('0.8', '0.7', True), ('0.10', '0.9', True), ('2.0', '2', False), ('0.6', '0.6', False), ('0.6.7', '0.6.8', False),
    ('weewx-belchertown-3.2.3', '1.3.1', True), ('v5.6.0', '5.6.0', False), ('5.6.0', '5.6.0b2', True), ('1.0.1', '1', True)])
def test_which_is_newer(new, old, want):
    assert u.is_newer(new, old) is want


def test_test_versions_are_never_the_latest():
    assert u.newest(['v5.6.0b2', 'v5.5.1', 'nightly', None, '6.0-rc1']) == '5.5.1'
    assert u.newest(['3.4.0b1']) is None


@pytest.mark.parametrize('text, want', [
    ('X(version="0.7", name="windy")', ('windy', '0.7')),
    ('VERSION = "3.1"\nX(name="b", version=VERSION)', ('b', '3.1')),
    ('REQUIRED_VERSION = "3.7.0"\nDRIVER_VERSION = "0.2.0"', (None, '0.2.0')),
    ('X(version=work_it_out())', (None, None)), ('not python (', (None, None))])
def test_installers_are_read_not_run(text, want):
    assert u.read_source(text)[:2] == want


def test_the_latest_comes_from_releases_tags_or_the_installer():
    r = 'github:a/b'
    assert u.latest(r, web({GH + 'a/b/releases/latest': {'tag_name': 'v2.2'}, GH + 'a/b/tags?per_page=30': [{'name': '1.4'}]})) \
        == ('2.2', 'https://github.com/a/b/releases')
    # a tag nobody made a release for, then a repository whose tags stopped long ago
    assert u.latest(r, web({GH + 'a/b/releases/latest': {'tag_name': 'v0.6.7'}, GH + 'a/b/tags?per_page=30': [{'name': 'v0.6.8'}]}))[0] == '0.6.8'
    assert u.latest(r, web({GH + 'a/b/tags?per_page=30': [{'name': '0.3'}], RAW + 'a/b/HEAD/install.py': b'X(version="0.8")'}))[0] == '0.8'
    assert u.latest(r, web({}))[0] is None


def test_the_latest_inside_a_zip():
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        z.writestr('x/a.py', 'VERSION = "9"')
        z.writestr('x/install.py', 'X(version="0.2.0")')
    url = 'https://example.org/r/raw/HEAD/x.zip'
    assert u.latest('zip:' + url, web({url: b.getvalue()})) == ('0.2.0', 'https://example.org/r')


@pytest.fixture
def station(tmp_path):
    user = tmp_path / 'bin' / 'user'

    def ext(folder, text):
        (user / 'installer' / folder).mkdir(parents=True)
        (user / 'installer' / folder / 'install.py').write_text(text, encoding='utf-8')
    ext('windy', 'X(version="0.7", name="windy", files=[("bin/user", ["bin/user/windy.py"])])')
    ext('Rtcr', 'X(version="1", name="Rtcr", files=[("bin/user", ["bin/user/rtcr.py"])])')
    ext('Belchertown', 'X(version="1.3.1", name="Belchertown", files=[("skins/Belchertown", ["skins/Belchertown/skin.conf"])])')
    ext('mine', '# see https://github.com/me/mine.git\nX(version="1", name="mine")')
    (user / 'windy.py').write_text('VERSION = "0.7"')
    (user / 'rtcr.py').write_text('RTCR_VERSION = "0.3.7"')
    (user / 'owm.py').write_text('VERSION = "0.9"')
    (tmp_path / 'archive').mkdir()
    conf = {'WEEWX_ROOT': str(tmp_path), 'UpdateCheck': {},
            'Engine': {'Services': {'restful_services': ['user.windy.Windy', 'user.owm.OWM'], 'report_services': 'user.rtcr.R'}},
            'StdReport': {'B': {'skin': 'Belchertown', 'enable': 'false'}}}
    return str(user), conf


def pages(windy='0.8'):
    return {GH + 'weewx/weewx/releases/latest': {'tag_name': 'v5.6.0'},
            RAW + 'matthewwall/weewx-windy/HEAD/install.py': b'X(version="%s")' % windy.encode(),
            RAW + 'matthewwall/weewx-owm/HEAD/install.py': b'X(version="0.9")',
            GH + 'poblabs/weewx-belchertown/releases/latest': {'tag_name': 'weewx-belchertown-3.2.3'},
            GH + 'me/mine/releases/latest': {'tag_name': '2'}}


def test_a_whole_station(station):
    user, conf = station
    lines = list(u.report(u.Checker(conf, user, '5.6.0', web(pages())).look()))
    assert lines[0] == 'Update available: mine 1 -> 2  https://github.com/me/mine/releases'
    assert lines[1].startswith('Update available: windy 0.7 -> 0.8')
    assert lines[2].startswith('Update available, but switched off here: Belchertown 1.3.1 -> 3.2.3')
    assert lines[3] == 'Up to date: WeeWX 5.6.0, owm 0.9'
    assert lines[4:] == ['Could not check: Rtcr 0.3.7, not known where it is published']


def test_an_extension_can_name_its_own_source_and_true_version(station):
    user, conf = station
    root = os.path.dirname(os.path.dirname(user))
    os.makedirs(os.path.join(root, 'skins', 'gtown'))
    with open(os.path.join(root, 'skins', 'gtown', 'skin.conf'), 'w') as f:
        f.write('# skin\nSKIN_VERSION = 0.10.51\n')
    os.makedirs(os.path.join(user, 'installer', 'gtown'))
    with open(os.path.join(user, 'installer', 'gtown', 'install.py'), 'w') as f:
        f.write('# https://github.com/other/thing\nUPDATE_SOURCE = "github:x/y"\nX(version="0.10.1", name="gtown")')
    i = {i['name']: i for i in u.installed(user, conf)}['gtown']
    assert (i['version'], i['source']) == ('0.10.51', 'github:x/y')
    conf['UpdateCheck'] = {'extensions': {'gtown': 'github:mine/fork'}}
    assert {i['name']: i for i in u.installed(user, conf)}['gtown']['source'] == 'github:mine/fork'


def test_files_copied_in_by_hand_are_mentioned(station):
    user, conf = station
    for name in ('radiationhours', 'mine_helper', 'extensions', '__init__'):
        open(os.path.join(user, name + '.py'), 'w').close()
    lines = list(u.report(u.Checker(conf, user, '5.6.0', web(pages())).look()))
    assert lines[-1] == 'Copied in by hand, so not checked: radiationhours.py'
    conf['UpdateCheck'] = {'extensions': {'radiationhours': 'github:x/r'}}
    assert not any(l.startswith('Copied') for l in u.report(u.Checker(conf, user, '5.6.0', web(pages())).look()))


def test_the_owner_can_add_a_source_and_ignore(station):
    user, conf = station
    conf['UpdateCheck'] = {'ignore': ['Mine', 'windy'], 'extensions': {'rtcr': 'github:x/rtcr'}, 'notes': {'Rtcr': ['mine', 'be careful']}}
    got = {i['name']: i for i in u.installed(user, conf)}
    assert set(got) == {'Rtcr', 'Belchertown', 'owm'} and got['Rtcr']['source'] == 'github:x/rtcr'
    i = dict(got['Rtcr'], state=u.UPDATE, latest='1', page='p', why=None)
    assert 'NOTE: mine, be careful' in next(u.report([i])) and '⚠ mine, be careful' in u.message([i])


def test_one_message_for_each_new_version(station, caplog):
    user, conf = station
    now, p = [1e9], pages()
    get = web(p)
    c = u.Checker(conf, user, '5.6.0', get, lambda: now[0])
    sent = lambda: [d for a, d in get.asked if 'sendMessage' in a]
    caplog.set_level(logging.INFO)
    c.save(c.telegram_file, {'token': 'SECRET', 'chat': 5})
    url = 'https://api.telegram.org/botSECRET/sendMessage'
    p[url] = OSError('failed at ' + url)
    assert c.due()
    c.run()
    assert len(sent()) == 1 and 'SECRET' not in caplog.text and 'message not sent' in caplog.text
    now[0] += u.DAY                          # it failed, so it is due tomorrow and tells again
    assert c.due()
    p[url] = {'ok': True, 'result': {}}
    c.run()
    assert b'windy' in sent()[1] and b'Belchertown' not in sent()[1]
    now[0] += u.DAY
    assert not c.due()
    now[0] += 7 * u.DAY
    assert c.due()
    c.run()
    assert len(sent()) == 2                  # nothing new
    p[RAW + 'matthewwall/weewx-windy/HEAD/install.py'] = b'X(version="0.9")'
    c.run()
    assert b'0.9' in sent()[2] and b'mine' not in sent()[2]


def test_no_network_is_not_up_to_date(station):
    user, conf = station
    now = [1e9]
    c = u.Checker(conf, user, '5.6.0', lambda *a: (_ for _ in ()).throw(OSError('down')), lambda: now[0])
    items = c.run()
    assert {i['state'] for i in items} == {u.UNKNOWN}
    now[0] += u.DAY
    assert c.due()
