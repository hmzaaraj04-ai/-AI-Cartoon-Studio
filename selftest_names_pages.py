#!/usr/bin/env python3
"""selftest_names_pages.py - the tests for Meta offline events (META_OFFLINE_DATASET_ID), names per angle
(naming.py, ad_names.json) and the page per ad (pages.json). Fake Meta API in memory: no credentials, no network,
no money. Run through selftest.py (it runs every test file).

Changelog
  2026-11-11  First version.
"""
import json
import os

import http_client as H
import naming as N
import selftest as S

expect, run, make_batch, planned = S.expect, S.run, S.make_batch, S.planned
OFFLINE = 'META_OFFLINE_DATASET_ID'
PAGES = {'pages': [
    {'name': 'Loopa', 'page_id': 'pg-brand', 'instagram_user_id': 'ig-brand', 'use_for': ['brand', 'offer']},
    {'name': 'Hydration Guide', 'page_id': 'pg-expert', 'instagram_user_id': 'ig-expert',
     'use_for': ['expert', 'doctor']},
    {'name': "Mia's Daily", 'page_id': 'pg-story', 'use_for': ['customer story']}]}


def ads_of(fake):
    return [o for o in fake.objs.values() if 'adset_id' in o]


def n_posts(fake):
    return sum(1 for c in fake.calls if c == ('POST', 'act_0/ads'))


def write(path, data):
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, ensure_ascii=False)


def batch_with(tmp, name, rows, naming=None, pages=None, links=None):
    """make_batch + an optional "naming" value, pages.json and links.json in the batch's folder."""
    bp = make_batch(tmp, rows, name)
    data = json.load(open(bp))
    if naming is not None:
        data['naming'] = naming
    if links is not None:
        data['defaults'].pop('link_key', None)
    write(bp, data)
    folder = os.path.dirname(bp)
    if pages is not None:
        write(os.path.join(folder, 'pages.json'), pages)
    if links is not None:
        write(os.path.join(folder, 'links.json'), links)
    return bp


def files(tmp):
    return {k: os.path.join(tmp, k) for k in ('hookA.mp4', 'hookB.mp4', 'offer.jpg')}


# ---------------------------------------------------------------- offline events

def offline_tests(results, tmp):
    os.environ[OFFLINE] = 'ds-777'
    fake = S.FakeMeta()
    fake.objs['adset1']['promoted_object'] = {'pixel_id': 'px-1', 'custom_event_type': 'PURCHASE'}
    H.request = fake
    try:
        bp = make_batch(tmp, name='offline.json')
        code, out = planned(bp, 'meta', 'adset1')
        specs = [a.get('tracking_specs') for a in ads_of(fake)]
        expect(results, 'offline events: every Meta ad gets offline_conversion for the dataset AND keeps the ad '
               "set's pixel; read-back clean and prints offline events on",
               code == 0 and 'problems: 0' in out and 'offline events on' in ' '.join(out.split()) and len(specs) == 3
               and all({'action.type': ['offline_conversion'], 'dataset': ['ds-777']} in s
                       and {'action.type': ['offsite_conversion'], 'fb_pixel': ['px-1']} in s for s in specs))
        ad = ads_of(fake)[0]
        ad['tracking_specs'] = [{'action.type': ['offsite_conversion'], 'fb_pixel': ['px-1']}]
        code, out = run(['readback', bp, '--channel', 'meta'])
        expect(results, 'offline events: read-back prints a problem when an ad lost them (and launch would stop)',
               code == 1 and 'offline events missing' in out)
        ad['tracking_specs'] = [{'action.type': 'offline_conversion', 'dataset': ['ds-777']}]
        code, out = run(['readback', bp, '--channel', 'meta'])
        expect(results, "offline events: read-back also catches a lost website pixel; accepts action.type as text",
               code == 1 and 'website pixel px-1 missing' in out and 'offline events missing' not in out)
        code, out = run(['upload', make_batch(tmp, name='offline_dry.json'), '--channel', 'meta', '--target',
                         'adset1', '--dry-run'])
        expect(results, 'offline events: the dry run shows tracking_specs with the dataset',
               code == 0 and 'offline_conversion' in out and 'ds-777' in out)
    finally:
        os.environ.pop(OFFLINE, None)
    fake = S.FakeMeta()
    H.request = fake
    bp = make_batch(tmp, name='offline_off.json')
    code_plan, plan_out = run(['plan', bp, '--channel', 'meta', '--target', 'meta=adset1'])
    code, out = run(['upload', bp, '--channel', 'meta'])
    note = 'note: offline events: not set, add META_OFFLINE_DATASET_ID'
    expect(results, 'offline events not set: the plan prints one note line (not an error), the ads go out without '
           'tracking_specs', code_plan == 0 and plan_out.count(note) == 1 and code == 0 and 'problems: 0' in out
           and all('tracking_specs' not in a for a in ads_of(fake)))


# ---------------------------------------------------------------- names per angle

def naming_tests(results, tmp):
    f = files(tmp)
    H.request = S.FakeMeta()
    H.fetch_status = lambda url: (200, url)
    links = {'utm': {'utm_source': '{platform}', 'utm_content': '{ad}'},
             'links': {'pdp': {'url': 'https://loopa.example/products/loopa', 'angles': ['*'], 'language': 'en',
                               'type': 'product page'},
                       'list': {'url': 'https://loopa.example/pages/why', 'angles': ['glow'], 'language': 'en',
                                'type': 'listicle'},
                       'offer': {'url': 'https://loopa.example/pages/deal', 'angles': ['offer'], 'language': 'en'}}}
    rows = [{'file': f['hookA.mp4'], 'angle': 'glow', 'short_name': 'Desk A'},
            {'file': f['hookB.mp4'], 'angle': 'glow', 'creator': 'CR-7'},
            {'ad_name': 'My own name', 'file': f['offer.jpg'], 'angle': 'offer'}]
    opts = {'prefix': 'LP.', 'start': 12, 'brand': 'Loopa', 'angle_labels': {'glow': 'Glows-when-you-forget'}}
    bp = batch_with(tmp, 'names.json', rows, naming=opts, links=links)
    names_file = os.path.join(os.path.dirname(bp), 'ad_names.json')
    code, out = run(['check', bp, '--channel', 'meta'])
    code_dry, _ = run(['upload', bp, '--channel', 'meta', '--target', 'adset1', '--dry-run'])
    expect(results, 'naming: check and dry runs never write ad_names.json', code == 0 and code_dry == 0
           and not os.path.exists(names_file))
    code, out = run(['plan', bp, '--channel', 'meta', '--target', 'meta=adset1'])
    plan = json.load(open(os.path.splitext(bp)[0] + '.plan.json'))
    got = {e['ad_name']: e['group_name'] for e in plan['entries']}
    expect(results, 'naming: parent name = code format angle — destination — page; ad = code + short name '
           '(+ creator code at the end); explicit ad_name wins; names in the plan table',
           code == 0 and got.get('LP.12 Desk A') == 'LP.12 Video Glows-when-you-forget — Listicle — Loopa'
           and got.get('LP.12 hookB CR-7') == got['LP.12 Desk A']
           and got.get('My own name') == 'LP.13 Static Offer — Deal — Loopa'
           and 'ad set name: LP.12 Video Glows-when-you-forget' in out and 'LP.12 Desk A' in out)
    expect(results, 'naming: a creator code in the ad name but not in the link is flagged as a note',
           'creator code CR-7 is in the ad name but not in the link' in out)
    fake = S.FakeMeta()
    H.request = fake
    S.AM.MetaAdapter.cover_frame = lambda self, v: None   # no ffmpeg needed
    run(['upload', bp, '--channel', 'meta'])
    first = n_posts(fake)
    code1, _ = run(['plan', bp, '--channel', 'meta', '--target', 'meta=adset1'])
    again = {e['ad_name'] for e in json.load(open(os.path.splitext(bp)[0] + '.plan.json'))['entries']}
    code2, out2 = run(['upload', bp, '--channel', 'meta'])
    expect(results, 'naming: plan -> upload -> plan again -> upload: same names, no ad built twice, read-back clean',
           first == 3 and code1 == 0 and again == set(got) and code2 == 0 and n_posts(fake) == 3
           and 'problems: 0' in out2)
    # a second batch in the same folder continues the counter and never reuses a code or a name
    b2 = os.path.join(os.path.dirname(bp), 'names2.json')
    data = json.load(open(bp))
    data['rows'] = [{'file': f['hookA.mp4'], 'angle': 'glow', 'short_name': 'Desk A'},
                    {'ad_name': 'LP.14 Desk A', 'file': f['hookB.mp4'], 'angle': 'glow'}]
    write(b2, data)
    code, out = run(['plan', b2, '--channel', 'meta', '--target', 'meta=adset1'])
    names2 = [e['ad_name'] for e in json.load(open(os.path.splitext(b2)[0] + '.plan.json'))['entries']]
    expect(results, 'naming: the next batch continues the counter and skips a code an explicit name already uses',
           code == 0 and names2 == ['LP.15 Desk A', 'LP.14 Desk A'])
    dup = batch_with(tmp, 'names_dup.json', [{'file': f['hookA.mp4'], 'angle': 'glow'},
                                             {'file': f['hookA.mp4'], 'angle': 'glow'}], naming='auto', links=links)
    code, out = run(['plan', dup, '--channel', 'meta', '--target', 'meta=adset1'])
    expect(results, 'naming: two unnamed rows with the same file and angle are refused (never a guessed name); a '
           'refused plan writes no names', code == 1 and 'same file name and angle' in out
           and not os.path.exists(os.path.join(os.path.dirname(dup), 'ad_names.json')))
    auto = batch_with(tmp, 'names_auto.json', [{'ad_name': 'Kept', 'file': f['hookA.mp4'], 'angle': 'offer'}],
                      naming='auto', links=links)
    code, out = run(['plan', auto, '--channel', 'meta', '--target', 'meta=adset1'])
    expect(results, 'naming: "naming": "auto" gives named rows a parent name too (default prefix AD., fallback '
           'destination from the link path, page = brand)', code == 0 and 'Kept' in out
           and 'ad set name: AD.1 Video Offer — Deal — Loopa' in out)
    expect(results, 'naming: destination = links.json type (product page = PDP, listicle, advertorial, offer page); '
           'no type: PDP for a /products/ link, else the last part of the path',
           [N.destination(t, u) for t, u in (('product page', ''), ('advertorial', ''), ('offer page', ''),
                                             ('', 'https://x.example/products/a'), ('', 'https://x.example/pages/gift-set'))]
           == ['PDP', 'Advertorial', 'Offer page', 'PDP', 'Gift set'])
    plain = make_batch(tmp, name='names_none.json')
    code, out = run(['plan', plain, '--channel', 'meta', '--target', 'meta=adset1'])
    expect(results, 'naming: a batch with every ad_name and no "naming" stays as before (no parent names, no file)',
           code == 0 and 'ad set name:' not in out
           and not os.path.exists(os.path.join(os.path.dirname(plain), 'ad_names.json')))


# ---------------------------------------------------------------- page per ad

def pages_tests(results, tmp):
    f = files(tmp)
    H.fetch_status = lambda url: (200, url)
    fake = S.FakeMeta()
    H.request = fake
    rows = [{'ad_name': 'by name', 'file': f['hookA.mp4'], 'copy': 'v1', 'page': 'hydration guide'},
            {'ad_name': 'by speaker', 'file': f['hookB.mp4'], 'copy': 'v2', 'speaker': 'Customer story'},
            {'ad_name': 'by id', 'file': f['offer.jpg'], 'copy': 'v3', 'page': 'pg-brand'}]
    bp = batch_with(tmp, 'pagesb.json', rows, pages=PAGES)
    code, out = planned(bp, 'meta', 'adset1')
    specs = {a['name']: a['creative']['object_story_spec'] for a in ads_of(fake)}
    expect(results, 'pages: page by name, by speaker word and by id; each ad runs from its page with that '
           "page's own Instagram (a page without one gets none, never the default account); read-back clean",
           code == 0 and 'problems: 0' in out
           and (specs['by name']['page_id'], specs['by name'].get('instagram_user_id')) == ('pg-expert', 'ig-expert')
           and specs['by speaker']['page_id'] == 'pg-story' and 'instagram_user_id' not in specs['by speaker']
           and (specs['by id']['page_id'], specs['by id'].get('instagram_user_id')) == ('pg-brand', 'ig-brand'))
    plan_out = run(['plan', bp, '--channel', 'meta', '--target', 'meta=adset1'])[1]
    expect(results, 'pages: the plan table shows the page per ad; a page without Instagram gets a note',
           all(n in plan_out for n in ('Hydration Guide', "Mia's Daily", 'Loopa')) and 'page' in plan_out
           and "page Mia's Daily has no instagram_user_id" in plan_out)
    pages_path = os.path.join(os.path.dirname(bp), 'pages.json')
    changed = json.loads(json.dumps(PAGES))
    changed['pages'][0]['instagram_user_id'] = 'ig-other'
    write(pages_path, changed)
    code, out = run(['upload', bp, '--channel', 'meta'])
    expect(results, 'pages: pages.json changed after the plan = upload refused', code == 1 and 'changed since' in out)
    bad_rows = [{'ad_name': 'x1', 'file': f['hookA.mp4'], 'copy': 'v1', 'page': 'Some Other Page'},
                {'ad_name': 'x2', 'file': f['hookB.mp4'], 'copy': 'v2', 'speaker': 'astronaut'}]
    two = json.loads(json.dumps(PAGES))
    two['pages'][1]['use_for'].append('offer')
    bad_rows.append({'ad_name': 'x3', 'file': f['offer.jpg'], 'copy': 'v3', 'speaker': 'offer'})
    code, out = run(['plan', batch_with(tmp, 'pages_bad.json', bad_rows, pages=two), '--channel', 'meta',
                     '--target', 'meta=adset1'])
    expect(results, 'pages: a page not in pages.json, a speaker no page is for, and a speaker two pages fit are all '
           'refused; no plan saved', code == 1 and 'is not in pages.json' in out and 'no page in pages.json' in out
           and 'two pages fit' in out)
    nopage = batch_with(tmp, 'pages_default.json', [{'ad_name': 'plain', 'file': f['hookA.mp4'], 'copy': 'v1'}],
                        pages=PAGES)
    code, out = run(['plan', nopage, '--channel', 'meta', '--target', 'meta=adset1'])
    expect(results, 'pages: a Meta row with no page and no speaker gets a note (default page), not a silent guess',
           code == 0 and 'no page or speaker set - runs on the default page' in out)
    fake = S.FakeMeta()
    H.request = fake
    code, out = planned(make_batch(tmp, name='pages_none.json'), 'meta', 'adset1')
    spec = ads_of(fake)[0]['creative']['object_story_spec']
    expect(results, 'pages: without pages.json the default page and Instagram are used, as before',
           code == 0 and spec['page_id'] == 'page1' and spec.get('instagram_user_id') == 'ig1')


def setup(results, tmp):
    os.environ.pop(OFFLINE, None)


GROUPS = (setup, offline_tests, naming_tests, pages_tests)
