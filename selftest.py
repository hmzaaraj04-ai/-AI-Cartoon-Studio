#!/usr/bin/env python3
"""selftest.py - runs the whole uploader (plan -> preflight -> upload -> ads -> read-back -> launch) for EVERY
platform against fake Meta, Snapchat, TikTok, Google Ads and AppLovin APIs in memory, plus the refusal tests, the copy
gate, the link routing and the plan checks (more tests in selftest_more.py and selftest_names_pages.py). No credentials, no network, no money.
Run it after every change to the scripts, and after adding a platform.

Changelog
  2026-11-11  Runs selftest_names_pages.py too (Meta offline events, names per angle, page per ad).
  2026-11-11  Fixtures use copy_presets.json + links.json and a plan before every real upload; runs selftest_more.py.
  2026-11-09  First version for agentchad.io (free Auto Ads Uploader).

Usage: python3 selftest.py      (exit code 0 = all passed)
"""
import copy
import io
import json
import os
import sys
import tempfile
import urllib.parse
from contextlib import redirect_stdout

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import http_client as H  # noqa: E402
import uploader as U  # noqa: E402
from adapters import meta as AM  # noqa: E402
from adapters import snapchat as AS  # noqa: E402

FAKE_ENV = {'META_ACCESS_TOKEN': 'fake-meta-token-123456', 'META_AD_ACCOUNT_ID': 'act_0', 'META_PAGE_ID': 'page1',
            'META_INSTAGRAM_USER_ID': 'ig1', 'SNAP_CLIENT_ID': 'cid', 'SNAP_CLIENT_SECRET': 'fake-snap-secret-999',
            'SNAP_REFRESH_TOKEN': 'fake-refresh-777777', 'SNAP_AD_ACCOUNT_ID': 'acc1', 'SNAP_PROFILE_ID': 'prof1',
            'SNAP_BRAND_NAME': 'Loopa'}


class FakeMeta:
    def __init__(self, adset_targeting=None):
        self.objs, self.n, self.calls, self.fail_files = {}, 0, [], set()
        self.objs['adset1'] = {'id': 'adset1', 'name': 'Loopa test', 'status': 'ACTIVE', 'targeting': adset_targeting
                               or {'geo_locations': {'countries': ['US']}, 'publisher_platforms': ['facebook', 'instagram']}}

    def new(self, obj):
        self.n += 1
        oid = f'm{self.n}'
        self.objs[oid] = dict(obj, id=oid)
        return oid

    def __call__(self, method, url, form=None, json_body=None, files=None, headers=None, is_rate_limit=None):
        assert form.pop('access_token') == FAKE_ENV['META_ACCESS_TOKEN']
        p = {k: (json.loads(v) if v[:1] in '{[' else v) for k, v in form.items()}
        path = urllib.parse.urlparse(url).path.split('/', 2)[2]
        self.calls.append((method, path))
        if path.endswith('/adimages'):
            name = files['filename'][0]
            if name in self.fail_files:
                raise H.ApiError(400, f'POST {path} -> 400 bad image, token {FAKE_ENV["META_ACCESS_TOKEN"]}')
            return {'images': {name: {'hash': 'h-' + self.new({})}}}
        if path.endswith('/advideos'):
            if p['upload_phase'] == 'start':
                vid = self.new({'status': {'video_status': 'ready'}, 'thumbnails': {'data': [
                    {'uri': 'https://cdn.example/t.jpg', 'is_preferred': True}]}})
                return {'video_id': vid, 'upload_session_id': 's', 'start_offset': '0', 'end_offset': p['file_size']}
            if p['upload_phase'] == 'transfer':
                return {'start_offset': '1', 'end_offset': '1'}
            return {'success': True}
        if method == 'POST' and path.endswith('/ads'):
            return {'id': self.new(dict(p, effective_status=p['status']))}
        if method == 'POST':
            self.objs[path].update(p)
            return {'success': True}
        return copy.deepcopy(self.objs[path])


class FakeSnap:
    def __init__(self):
        self.objs, self.n, self.calls, self.fail_401_once, self.reject_creative = {}, 0, [], False, False
        self.objs['adsquads/sq1'] = {'id': 'sq1', 'name': 'Loopa squad', 'status': 'ACTIVE'}

    def new(self, kind, obj):
        self.n += 1
        oid = f's{self.n}'
        self.objs[f'{kind}/{oid}'] = dict(obj, id=oid)
        return oid

    def wrap(self, kind, oid):
        return {('media' if kind == 'media' else kind + 's'): [{'sub_request_status': 'SUCCESS', kind: copy.deepcopy(self.objs[f'{kind}/{oid}'])}]}

    def __call__(self, method, url, form=None, json_body=None, files=None, headers=None, is_rate_limit=None):
        if url == AS.TOKEN_URL:
            return {'access_token': 'snap-access-1'}
        if self.fail_401_once:
            self.fail_401_once = False
            raise H.ApiError(401, 'expired')
        path = urllib.parse.urlparse(url).path.replace('/v1/', '', 1).lstrip('/')
        self.calls.append((method, path))
        body = (json_body or {})
        if path.endswith('/media') and method == 'POST':
            return self.wrap('media', self.new('media', {'media_status': 'READY', **body['media'][0]}))
        if path.endswith('/creatives'):
            if self.reject_creative:
                return {'creatives': [{'sub_request_status': 'ERROR', 'sub_request_error_reason': 'headline too long'}]}
            return self.wrap('creative', self.new('creative', body['creatives'][0]))
        if path.endswith('/ads') and method == 'POST':
            return self.wrap('ad', self.new('ad', dict(body['ads'][0], review_status='PENDING')))
        if method == 'POST':  # upload, multipart INIT / add / finalize
            if 'action=INIT' in url:
                return {'upload_id': 'u1', 'add_path': '/v1/add', 'finalize_path': '/v1/finalize'}
            return {'result': {'media_status': 'READY'}}
        kind, oid = path.split('/')
        return self.wrap({'adsquads': 'adsquad', 'ads': 'ad', 'creatives': 'creative'}.get(kind, kind), oid) \
            if kind != 'adsquads' else {'adsquads': [{'adsquad': self.objs[path]}]}


PRESETS = [
    {'id': 'v1', 'angle': 'glow', 'language': 'en', 'approved': True, 'headline': 'Drink more water',
     'primary_text': 'Text A', 'short_text': 'Text A short', 'long_headline': 'Drink more water, every day',
     'description': 'Free shipping'},
    {'id': 'v2', 'angle': 'glow', 'language': 'en', 'approved': True, 'headline': 'The glowing bottle',
     'primary_text': 'Text B', 'short_text': 'Text B short', 'long_headline': 'The bottle that glows when you forget',
     'description': 'Free shipping'},
    {'id': 'v3', 'angle': 'offer', 'language': 'en', 'approved': True, 'headline': 'Buy 2, get 1 free',
     'primary_text': 'Buy 2 get 1', 'short_text': 'Buy 2 get 1 short', 'long_headline': 'Buy 2 bottles, get the third free',
     'description': '30-day money-back promise'}]
LINKS = {'utm': {'utm_source': '{platform}', 'utm_content': '{ad}'},
         'links': {'p': {'url': 'https://loopa.example/p', 'angles': ['*'], 'language': 'en'}}}


def make_batch(tmp, rows=None, name='batch.json', presets=None, defaults=None):
    files = {}
    for f in ('hookA.mp4', 'hookB.mp4', 'offer.jpg', 'end.png'):
        files[f] = os.path.join(tmp, f)
        open(files[f], 'wb').write(b'x' * 64)
    rows = rows or [
        {'ad_name': 'LP-1 hook A', 'file': files['hookA.mp4'], 'copy': 'v1', 'end_card': files['end.png']},
        {'ad_name': 'LP-1 hook B', 'file': files['hookB.mp4'], 'copy': 'v2', 'end_card': files['end.png']},
        {'ad_name': 'LP-2 offer', 'file': files['offer.jpg'], 'copy': 'v3'}]
    folder = os.path.join(tmp, os.path.splitext(name)[0])
    os.makedirs(folder, exist_ok=True)
    json.dump({'brand': 'Loopa', 'variants': presets or PRESETS}, open(os.path.join(folder, 'copy_presets.json'), 'w'))
    json.dump(LINKS, open(os.path.join(folder, 'links.json'), 'w'))
    path = os.path.join(folder, name)
    json.dump({'defaults': {'language': 'en', 'link_key': 'p', **(defaults or {})}, 'rows': rows}, open(path, 'w'))
    return path


def planned(bp, channel, target, extra=()):
    """plan for one platform (link check mocked to 200), then the command; returns (code, output)"""
    H.fetch_status = lambda url: (200, url)
    code, out = run(['plan', bp, '--channel', channel, '--target', f'{channel}={target}'])
    if code:
        return code, out
    return run(['upload', bp, '--channel', channel, *extra])


def run(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            code = U.main(argv)
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
            print(e.code)
    return code, buf.getvalue()


def expect(results, name, cond):
    results.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def meta_tests(results, tmp):
    fake = FakeMeta()
    H.request = fake
    AM.MetaAdapter.cover_frame = lambda self, v: None   # no ffmpeg needed: Meta's own thumbnail is used
    bp = make_batch(tmp)
    code, out = planned(bp, 'meta', 'adset1')
    expect(results, 'meta: clean upload reads back with 0 problems', code == 0 and 'problems: 0' in out)
    ads = [o for o in fake.objs.values() if 'adset_id' in o]
    expect(results, 'meta: 3 ads, all PAUSED', len(ads) == 3 and all(a['status'] == 'PAUSED' for a in ads))
    vid = next(a for a in ads if 'video_data' in a['creative']['object_story_spec'])
    vd = vid['creative']['object_story_spec']['video_data']
    expect(results, 'meta: video ad has link_description + Meta thumbnail cover',
           vd['link_description'] == 'Free shipping' and vd['image_url'].startswith('https://'))
    feats = vid['creative']['degrees_of_freedom_spec']['creative_features_spec']
    expect(results, 'meta: every enhancement OPT_OUT + multi-advertiser off',
           all(v['enroll_status'] == 'OPT_OUT' for v in feats.values())
           and vid['creative']['contextual_multi_ads']['enroll_status'] == 'OPT_OUT')
    n_ads = sum(1 for c in fake.calls if c == ('POST', 'act_0/ads'))
    run(['upload', bp, '--channel', 'meta'])
    expect(results, 'meta: re-run builds nothing twice', sum(1 for c in fake.calls if c == ('POST', 'act_0/ads')) == n_ads)
    fake.objs[ads[0]['id']]['creative']['degrees_of_freedom_spec']['creative_features_spec']['image_touchups'] = \
        {'enroll_status': 'OPT_IN'}
    code, out = run(['readback', bp, '--channel', 'meta'])
    expect(results, 'meta: read-back catches an enhancement switched on', code == 1 and 'enhancement not off' in out)


def meta_placement_tests(results, tmp):
    fake = FakeMeta({'geo_locations': {'countries': ['US']}, 'publisher_platforms': ['facebook', 'messenger'],
                     'messenger_positions': ['story'], 'age_range': [25, 65]})
    H.request = fake
    bp = make_batch(tmp, name='placements.json')
    code, out = planned(bp, 'meta', 'adset1')
    expect(results, 'meta: ad set with Messenger refused, nothing uploaded',
           code == 1 and not any(c[1].endswith('/advideos') for c in fake.calls))
    code, out = run(['upload', bp, '--channel', 'meta', '--fix-placements', '--limit', '1'])
    t = fake.objs['adset1']['targeting']
    expect(results, 'meta: --fix-placements sets FB + IG only (read-only keys dropped), --limit 1 builds one ad',
           code == 0 and t['publisher_platforms'] == ['facebook', 'instagram'] and 'messenger_positions' not in t
           and 'age_range' not in t
           and sum(1 for c in fake.calls if c == ('POST', 'act_0/ads')) == 1)
    fake2 = FakeMeta({'geo_locations': {'countries': ['US']}})
    H.request = fake2
    code, out = planned(make_batch(tmp, name='auto.json'), 'meta', 'adset1')
    expect(results, 'meta: automatic placements refused', code == 1 and 'automatic' in out)


def meta_failure_tests(results, tmp):
    fake = FakeMeta()
    fake.fail_files.add('offer.jpg')
    H.request = fake
    code, out = planned(make_batch(tmp, name='fail.json'), 'meta', 'adset1')
    expect(results, 'meta: one bad file does not stop the batch',
           code == 1 and sum(1 for c in fake.calls if c == ('POST', 'act_0/ads')) == 2 and 'FAILED LP-2 offer' in out)
    expect(results, 'secrets are scrubbed from errors', FAKE_ENV['META_ACCESS_TOKEN'] not in out and '***' in out)


def snap_tests(results, tmp):
    fake = FakeSnap()
    H.request = fake
    AS.video_shape = lambda path: (1080, 1920)
    bp = make_batch(tmp, name='snap.json')
    code, out = planned(bp, 'snapchat', 'sq1')
    ads = [o for k, o in fake.objs.items() if k.startswith('ad/')]
    cr = [o for k, o in fake.objs.items() if k.startswith('creative/')]
    expect(results, 'snapchat: clean upload reads back with 0 problems', code == 0 and 'problems: 0' in out)
    expect(results, 'snapchat: 3 ads PAUSED, profile + brand on every creative',
           len(ads) == 3 and all(a['status'] == 'PAUSED' for a in ads)
           and all(c['profile_properties']['profile_id'] == 'prof1' and c['brand_name'] == 'Loopa' for c in cr))
    n = len(ads)
    run(['upload', bp, '--channel', 'snapchat'])
    expect(results, 'snapchat: re-run builds nothing twice', len([k for k in fake.objs if k.startswith('ad/')]) == n)
    AS.SIMPLE_UPLOAD_MAX, AS.CHUNK_BYTES = 10, 30
    fake.fail_401_once = True
    code, out = planned(make_batch(tmp, name='snap_big.json'), 'snapchat', 'sq1')
    expect(results, 'snapchat: big files go in chunks (INIT -> parts -> finalize), expired token refreshed',
           code == 0 and any('finalize' in c[1] for c in fake.calls) and sum(1 for c in fake.calls if c[1] == 'add') == 9)
    AS.SIMPLE_UPLOAD_MAX, AS.CHUNK_BYTES = 25 * 1024 * 1024, 10 * 1024 * 1024
    fake.reject_creative = True
    code, out = planned(make_batch(tmp, name='snap_rej.json'), 'snapchat', 'sq1')
    expect(results, 'snapchat: a 200 answer with a rejected item counts as failed',
           code == 1 and 'creative rejected: headline too long' in out)


def offline_tests(results, tmp):
    long_preset = [{'id': 'L', 'angle': 'glow', 'language': 'en', 'approved': True, 'primary_text': 't',
                    'headline': 'This headline is far too long for Snapchat', 'description': 'd'}]
    long = make_batch(tmp, [{'ad_name': 'x', 'file': os.path.join(tmp, 'hookA.mp4'), 'copy': 'L'}], 'long.json',
                      presets=long_preset)
    expect(results, 'snapchat: headline over 34 characters refused',
           'max 34' in run(['check', long, '--channel', 'snapchat'])[1])
    AS.video_shape = lambda path: (1920, 1080)
    expect(results, 'snapchat: landscape video refused', 'vertical 9:16' in run(['check', long, '--channel', 'snapchat'])[1])
    h_only = [{'id': 'h', 'angle': 'glow', 'language': 'en', 'approved': True, 'headline': 'h', 'description': 'd'}]
    rows = [{'ad_name': 'same', 'file': os.path.join(tmp, 'hookA.mp4'), 'headline': 'h', 'description': ''},
            {'ad_name': 'same', 'file': os.path.join(tmp, 'nope.mp4'), 'headline': 'h', 'primary_txt': 'typo'}]
    out = run(['check', make_batch(tmp, rows, 'bad.json', presets=h_only), '--channel', 'meta'])[1]
    expect(results, 'offline: duplicate name, missing file, unknown column, missing primary text refused',
           all(s in out for s in ('used twice', 'file not found', 'unknown column', 'needs primary_text')))
    expect(results, 'unknown platforms are refused clearly',
           'unknown platform' in run(['check', long, '--channel', 'myspace'])[1])
    AS.video_shape = lambda path: (1080, 1920)


def main():
    if '-h' in sys.argv or '--help' in sys.argv:
        print(__doc__)
        sys.exit(0)
    os.environ.update(FAKE_ENV)
    AS.REFRESH_EVERY_S = 10 ** 9
    results, tmp = [], tempfile.mkdtemp(prefix=f'uploader_selftest_{os.getpid()}_')
    import selftest_more as M
    import selftest_names_pages as NP
    os.environ.pop('META_OFFLINE_DATASET_ID', None)   # a value exported in your shell must not change the tests
    for group in (meta_tests, meta_placement_tests, meta_failure_tests, snap_tests, offline_tests) + M.GROUPS \
            + NP.GROUPS:
        group(results, tmp)
    failed = [n for n, ok in results if not ok]
    print(f'\n{len(results) - len(failed)}/{len(results)} passed')
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
