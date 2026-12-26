#!/usr/bin/env python3
"""selftest_more.py - the tests for TikTok, Google Ads, AppLovin, the launch step, the copy gate, the link routing
and the plan. Fake APIs in memory: no credentials, no network, no money. Run through selftest.py (it runs both).

Changelog
  2026-11-11  First version.
"""
import copy
import json
import os
import urllib.parse

import copy_engine as C
import http_client as H
import links as L
import selftest as S
from adapters import applovin as AA
from adapters import base as AB
from adapters import google as AG
from adapters import tiktok as AT

expect, run, make_batch, planned = S.expect, S.run, S.make_batch, S.planned
ENV = {'TIKTOK_ACCESS_TOKEN': 'fake-tiktok-token-4242', 'TIKTOK_ADVERTISER_ID': 'adv1', 'TIKTOK_IDENTITY_ID': 'idt1',
       'TIKTOK_IDENTITY_BC_ID': 'bc1', 'GOOGLE_ADS_CUSTOMER_ID': '123', 'GOOGLE_BUSINESS_NAME': 'Loopa',
       'GOOGLE_OAUTH_CLIENT_ID': 'gcid', 'GOOGLE_OAUTH_CLIENT_SECRET': 'fake-google-secret-31',
       'GOOGLE_OAUTH_REFRESH_TOKEN': 'fake-google-refresh-77', 'APPLOVIN_API_KEY': 'fake-applovin-key-5150',
       'APPLOVIN_ACCOUNT_ID': 'acc9'}


# ---------------------------------------------------------------- TikTok

class FakeTikTok:
    def __init__(self, adgroup=None):
        self.ads, self.calls, self.n, self.rate_once = {}, [], 0, False
        self.adgroup = adgroup or {'adgroup_id': 'ag1', 'adgroup_name': 'Loopa TT', 'campaign_id': 'c1',
                                   'operation_status': 'DISABLE', 'placement_type': 'PLACEMENT_TYPE_NORMAL',
                                   'placements': ['PLACEMENT_TIKTOK'], 'creative_material_mode': 'CUSTOM',
                                   'campaign_automation_type': 'MANUAL'}
        self.campaign = {'campaign_id': 'c1', 'operation_status': 'ENABLE'}

    def ok(self, data):
        return {'code': 0, 'message': 'OK', 'data': data, 'request_id': 'r1'}

    def __call__(self, method, url, form=None, json_body=None, files=None, headers=None, is_rate_limit=None, **kw):
        assert headers['Access-Token'] == ENV['TIKTOK_ACCESS_TOKEN']
        path = url.split('/v1.3/', 1)[1]
        self.calls.append((method, path))
        if self.rate_once:
            self.rate_once = False
            return {'code': 40100, 'message': 'rate limit'}
        body = json_body or form or {}
        if path == 'file/video/ad/upload/':
            assert body['auto_fix_enabled'] == 'false' and 'video_file' in files
            self.n += 1
            return self.ok([{'video_id': f'v{self.n}', 'video_cover_url': 'https://cdn.example/c.jpg'}])
        if path == 'file/image/ad/upload/':
            return self.ok({'image_id': 'img1'})
        if path == 'ad/create/':
            cr = body['creatives'][0]
            if 'token' in cr['ad_name']:
                return {'code': 40002, 'message': f"bad name, token {ENV['TIKTOK_ACCESS_TOKEN']}"}
            self.n += 1
            self.ads[f'ad{self.n}'] = dict(cr, ad_id=f'ad{self.n}', adgroup_id=body['adgroup_id'])
            return self.ok({'ad_ids': [f'ad{self.n}']})
        if path.endswith('status/update/'):
            ids = body.get('ad_ids') or body.get('adgroup_ids') or body.get('campaign_ids')
            target = self.ads.get(ids[0]) if path.startswith('ad/') else self.adgroup if path.startswith('adgroup') \
                else self.campaign
            target['operation_status'] = body['operation_status']
            return self.ok({})
        q = {k: json.loads(v) if v[:1] in '[{' else v for k, v in (form or {}).items()}
        if path == 'adgroup/get/':
            return self.ok({'list': [copy.deepcopy(self.adgroup)] if 'ag1' in q['filtering']['adgroup_ids'] else []})
        if path == 'ad/get/':
            return self.ok({'list': [copy.deepcopy(self.ads[i]) for i in q['filtering']['ad_ids'] if i in self.ads]})
        if path == 'campaign/get/':
            return self.ok({'list': [dict(self.campaign)]})
        raise AssertionError(path)


def tiktok_tests(results, tmp):
    AT.RATE_WAIT_S = 0
    fake = FakeTikTok()
    H.request = fake
    fake.rate_once = True
    bp = make_batch(tmp, name='tt.json')
    code, out = planned(bp, 'tiktok', 'ag1')
    expect(results, 'tiktok: image row refused at plan (TikTok placement is video only)', code == 1 and 'video ads only' in out)
    rows = [r for r in json.load(open(bp))['rows'] if r['file'].endswith('.mp4')]
    bp = make_batch(tmp, rows, name='tt2.json')
    code, out = planned(bp, 'tiktok', 'ag1')
    ads = list(fake.ads.values())
    expect(results, 'tiktok: clean upload (after a rate-limit wait) reads back with 0 problems',
           code == 0 and 'problems: 0' in out and len(ads) == 2)
    want = AB.api_switches(AT.SWITCHES, 'ad')
    texts = sorted(a['ad_text'] for a in ads)
    expect(results, f'tiktok: all {len(want)} verified enhancement switches on every ad, ad paused, one ad text',
           all(all(a.get(k) == v for k, v in want.items()) and a['operation_status'] == 'DISABLE' for a in ads)
           and texts == ['Text A short', 'Text B short'] and 'call_to_action_id' not in ads[0])
    n = len(fake.ads)
    run(['upload', bp, '--channel', 'tiktok'])
    expect(results, 'tiktok: re-run builds nothing twice', len(fake.ads) == n)
    ads[0]['creative_auto_enhancement_strategy_list'] = ['MUSIC_REFRESH']
    code, out = run(['readback', bp, '--channel', 'tiktok'])
    expect(results, 'tiktok: read-back catches an enhancement switched on', code == 1 and 'creative_auto_enhancement' in out)
    ads[0]['creative_auto_enhancement_strategy_list'] = []
    code, out = run(['launch', bp, '--channel', 'tiktok', '--yes'])
    expect(results, 'tiktok: launch switches ad group + ads on, NOT ON: none',
           code == 0 and 'NOT ON: none' in out and fake.adgroup['operation_status'] == 'ENABLE')
    for bad_group, word in (({'placement_type': 'PLACEMENT_TYPE_AUTOMATIC'}, 'automatic placement'),
                            ({'creative_material_mode': 'SMART_CREATIVE'}, 'Smart Creative'),
                            ({'campaign_automation_type': 'UPGRADED_SMART_PLUS'}, 'Smart+')):
        f2 = FakeTikTok(dict(FakeTikTok().adgroup, **bad_group))
        H.request = f2
        code, out = planned(make_batch(tmp, rows, name=f'tt_{word[:5]}.json'), 'tiktok', 'ag1', ['--fix'])
        expect(results, f'tiktok: ad group with {word} refused, steps given, nothing uploaded',
               code == 1 and word in out and 'Select placement' in out and not any('upload' in c[1] for c in f2.calls))
    long_text = [dict(S.PRESETS[0], short_text='x' * 101, primary_text='y' * 140)]
    code, out = run(['check', make_batch(tmp, rows[:1], 'tt_long.json', presets=long_text), '--channel', 'tiktok'])
    expect(results, 'tiktok: ad text over 100 characters refused (never cut)', code == 1 and 'max 100' in out)
    emo = [dict(S.PRESETS[0], short_text='So good \U0001F525')]
    code, out = run(['check', make_batch(tmp, rows[:1], 'tt_emoji.json', presets=emo), '--channel', 'tiktok'])
    expect(results, 'tiktok: emoji in the ad text refused', code == 1 and 'emoji' in out)
    os.environ.pop('TIKTOK_IDENTITY_BC_ID')
    f5 = FakeTikTok()
    H.request = f5
    code, out = planned(make_batch(tmp, rows[:1], 'tt_nobc.json'), 'tiktok', 'ag1')
    os.environ['TIKTOK_IDENTITY_BC_ID'] = ENV['TIKTOK_IDENTITY_BC_ID']
    expect(results, 'tiktok: Business Center identity without its id is refused before anything is sent',
           code == 1 and 'TIKTOK_IDENTITY_BC_ID' in out and not f5.calls)
    H.request = FakeTikTok()
    code, out = planned(make_batch(tmp, [dict(rows[0], ad_name='has token')], 'tt_err.json'), 'tiktok', 'ag1')
    expect(results, 'tiktok: an error code inside a 200 answer counts as failed, token scrubbed',
           code == 1 and 'code 40002' in out and ENV['TIKTOK_ACCESS_TOKEN'] not in out)


# ---------------------------------------------------------------- Google

class FakeGoogle:
    def __init__(self, channels=None, kind='DEMAND_GEN'):
        self.assets, self.ads, self.calls, self.n, self.validated = {}, {}, [], 0, 0
        self.adgroup = {'resourceName': 'customers/123/adGroups/55', 'name': 'Loopa DG', 'status': 'PAUSED',
                        'demandGenAdGroupSettings': {'channelControls': {'selectedChannels': channels or {
                            'youtubeInStream': True, 'youtubeInFeed': True, 'youtubeShorts': True, 'discover': True,
                            'gmail': True, 'display': False, 'maps': False}}}}
        self.kind, self.campaign_status, self.uploads = kind, 'ENABLED', 0

    def new(self, kind):
        self.n += 1
        return f'customers/123/{kind}/{self.n}'

    def __call__(self, method, url, form=None, json_body=None, files=None, headers=None, is_rate_limit=None,
                 raw=None, with_headers=False):
        if url == AG.TOKEN_URL:
            return {'access_token': 'g-access'}
        if 'youTubeVideoUploads:create' in url:
            self.uploads += 1
            return {}, {'X-Goog-Upload-URL': 'https://upload.example/u1'}
        if url == 'https://upload.example/u1':
            return {'resourceName': 'customers/123/youTubeVideoUploads/9'}
        assert headers['Authorization'] == 'Bearer g-access' and 'developer-token' not in headers
        path = url.split('/customers/123/', 1)[1]
        self.calls.append(path)
        body = json_body
        if path == 'googleAds:search':
            return {'results': self.search(body['query'])}
        ops = body['operations']
        if body.get('validateOnly'):
            self.validated += 1
            return {}
        if path == 'assets:mutate':
            rn = self.new('assets')
            self.assets[rn] = ops[0]['create']
            return {'results': [{'resourceName': rn}]}
        if path == 'adGroupAds:mutate':
            op = ops[0]
            if 'create' in op:
                rn = self.new('adGroupAds')
                self.ads[rn] = dict(op['create'], resourceName=rn)
                return {'results': [{'resourceName': rn}]}
            self.ads[op['update']['resourceName']]['status'] = op['update']['status']
            return {'results': [{}]}
        if path == 'adGroups:mutate':
            upd = ops[0]['update']
            self.adgroup.update({k: v for k, v in upd.items() if k != 'resourceName'})
            return {'results': [{}]}
        if path == 'campaigns:mutate':
            self.campaign_status = ops[0]['update']['status']
            return {'results': [{}]}
        raise AssertionError(path)

    def search(self, query):
        if 'FROM customer' in query:
            return [{'customer': {'videoBrandSafetySuitability': 'STANDARD_INVENTORY'}}]
        if 'FROM ad_group WHERE' in query:
            return [{'adGroup': self.adgroup, 'campaign': {'advertisingChannelType': self.kind}}]
        if 'FROM you_tube_video_upload' in query:
            return [{'youTubeVideoUpload': {'state': 'PROCESSED', 'videoId': 'yt12345678a', 'videoPrivacy': 'UNLISTED'}}]
        if 'FROM asset WHERE asset.name' in query:
            name = query.split("asset.name = '", 1)[1].rstrip("'")
            return [{'asset': {'resourceName': rn}} for rn, a in self.assets.items() if a.get('name') == name]
        if 'FROM asset WHERE asset.youtube' in query:
            vid = query.split("= '", 1)[1].rstrip("'")
            return [{'asset': {'resourceName': rn}} for rn, a in self.assets.items()
                    if a.get('youtubeVideoAsset', {}).get('youtubeVideoId') == vid]
        if 'ad_group_ad.ad.name' in query and 'WHERE ad_group.resource_name' in query:
            name = query.split("ad_group_ad.ad.name = '", 1)[1].split("'", 1)[0]
            return [{'adGroupAd': {'resourceName': rn}} for rn, a in self.ads.items() if a['ad']['name'] == name]
        if 'FROM ad_group_ad WHERE ad_group_ad.resource_name' in query:
            rn = query.split("= '", 1)[1].rstrip("'")
            ad = self.ads.get(rn)
            if not ad:
                return []
            if 'campaign.status' in query:
                return [{'adGroupAd': {'status': ad['status']}, 'adGroup': {'status': self.adgroup['status']},
                         'campaign': {'status': self.campaign_status, 'resourceName': 'customers/123/campaigns/7'}}]
            return [{'adGroupAd': copy.deepcopy(ad)}]
        raise AssertionError(query)


def google_tests(results, tmp):
    logo = os.path.join(tmp, 'logo.png')
    open(logo, 'wb').write(b'x' * 100)
    os.environ['GOOGLE_LOGO_IMAGE'] = logo
    AG.image_shape = lambda path: (1080, 1080)
    fake = FakeGoogle()
    H.request = fake
    bp = make_batch(tmp, name='g.json')
    code, out = planned(bp, 'google', '55', ['--validate'])
    expect(results, 'google: --validate asks Google to check each ad, creates none',
           code == 0 and fake.validated == 3 and not fake.ads)
    code, out = run(['upload', bp, '--channel', 'google'])
    out_up = out
    ads = list(fake.ads.values())
    expect(results, 'google: clean upload reads back with 0 problems, 3 ads PAUSED',
           code == 0 and 'problems: 0' in out and len(ads) == 3 and all(a['status'] == 'PAUSED' for a in ads))
    vid = next(a for a in ads if 'demandGenVideoResponsiveAd' in a['ad'])
    sent = {s['assetAutomationType']: s['assetAutomationStatus'] for s in vid['adGroupAdAssetAutomationSettings']}
    want = [s['field'] for s in AG.SWITCHES['switches'] if s.get('kind') == 'video' and s['verified'] and s['via'] == 'api']
    expect(results, f'google: all {len(want)} verified video automations OPTED_OUT, unverified ones not sent',
           all(sent.get(f) == 'OPTED_OUT' for f in want) and 'OVERLAY_TEXT_ON_VIDEOS' not in sent)
    d = vid['ad']['demandGenVideoResponsiveAd']
    expect(results, 'google: one headline + one long headline + one description, unlisted upload once per video',
           len(d['headlines']) == len(d['longHeadlines']) == len(d['descriptions']) == 1 and fake.uploads == 2)
    logos = [a for a in fake.assets.values() if a.get('name', '').startswith('logo')]
    expect(results, 'google: logo and CTA assets made once and reused', len(logos) == 1)
    n = len(fake.ads)
    os.remove(os.path.splitext(bp)[0] + '.google.state.json')
    run(['upload', bp, '--channel', 'google'])
    expect(results, 'google: even with the state file lost, no second ad with the same name', len(fake.ads) == n)
    code, out = run(['launch', bp, '--channel', 'google', '--yes'])
    expect(results, 'google: launch ENABLED + NOT ON: none',
           code == 0 and 'NOT ON: none' in out and all(a['status'] == 'ENABLED' for a in fake.ads.values()))
    images = [a for a in fake.assets.values() if a.get('name', '').startswith('image offer.jpg')]
    open(os.path.join(tmp, 'offer.jpg'), 'wb').write(b'y' * 64)
    G = AG.GoogleAdapter()
    G.connected = True
    new_rn = G.image_asset(os.path.join(tmp, 'offer.jpg'), 'image offer.jpg')
    expect(results, 'google: a changed image with the same file name becomes a new asset (content hash in the name)',
           len(images) == 1 and new_rn not in [rn for rn, a in fake.assets.items() if a in images]
           and 'brand safety (account): STANDARD_INVENTORY' in out_up)
    f2 = FakeGoogle(channels={'youtubeInStream': True, 'display': True})
    H.request = f2
    gb = make_batch(tmp, name='g_display.json')
    code, out = planned(gb, 'google', '55')
    expect(results, 'google: ad group with Display refused, nothing uploaded', code == 1 and 'Channels' in out and not f2.ads)
    code, out = run(['upload', gb, '--channel', 'google', '--fix', '--limit', '1'])
    sel = f2.adgroup['demandGenAdGroupSettings']['channelControls']['selectedChannels']
    expect(results, '--fix sets the channels (no Display, no Maps) and builds',
           code == 0 and sel['display'] is False and sel['maps'] is False and sel['gmail'] is True and len(f2.ads) == 1)
    H.request = FakeGoogle(kind='PERFORMANCE_MAX')
    code, out = planned(make_batch(tmp, name='g_pmax.json'), 'google', '55')
    expect(results, 'google: Performance Max ad group refused', code == 1 and 'Demand Gen ads only' in out)
    long_h = [dict(S.PRESETS[0], headline='h' * 41, short_headline='')]
    code, out = run(['check', make_batch(tmp, None, 'g_long.json', presets=long_h + S.PRESETS[1:]), '--channel', 'google'])
    expect(results, 'google: headline over 40 characters refused', code == 1 and 'max 40' in out)


# ---------------------------------------------------------------- AppLovin

class FakeAppLovin:
    def __init__(self, dynamic=False):
        self.campaign = {'id': '77', 'name': 'Loopa web', 'type': 'WEB', 'status': 'PAUSED',
                         'is_dynamic_ads_enabled': dynamic, 'targeting': [{'country_code': 'US'}]}
        self.sets, self.assets, self.calls, self.n, self.fail_next, self.add_extra = {}, {}, [], 0, False, False

    def __call__(self, method, url, form=None, json_body=None, files=None, headers=None, is_rate_limit=None, **kw):
        assert headers['Authorization'] == ENV['APPLOVIN_API_KEY']
        parts = urllib.parse.urlsplit(url)
        path, q = parts.path.split('/manage/v1/', 1)[1], dict(urllib.parse.parse_qsl(parts.query))
        assert q['account_id'] == 'acc9'
        self.calls.append(path)
        if path == 'campaign/list':
            return [dict(self.campaign)]
        if path == 'campaign/update':
            self.campaign.update({k: v for k, v in json_body.items() if k != 'id'})
            return {'id': '77'}
        if path == 'asset/upload':
            if self.fail_next:
                raise H.ApiError(400, 'POST asset/upload -> 400 [x-al-error-code: 1001]')
            ids = []
            for name, blob, ctype in files['files']:
                self.n += 1
                ids.append(f'a{self.n}')
                self.assets[f'a{self.n}'] = {'id': f'a{self.n}', 'name': name, 'status': 'ACTIVE', 'type': ctype}
            self.last = ids
            return {'upload_id': 'u1'}
        if path == 'asset/upload_result':
            return {'upload_status': 'FINISHED', 'details': [{'id': i, 'file_status': 'SUCCESS'} for i in self.last]}
        if path == 'asset/list':
            return [self.assets[i] for i in q['ids'].split(',')]
        if path == 'creative_set/create':
            self.n += 1
            cs = dict(json_body, id=f'cs{self.n}')
            if self.add_extra:
                cs['assets'] = cs['assets'] + [{'id': 'ai_page_1'}]
            self.sets[cs['id']] = cs
            return {'id': cs['id']}
        if path == 'creative_set/list_by_campaign_id':
            return {'creative_sets': [copy.deepcopy(s) for s in self.sets.values()]}
        if path == 'creative_set/update':
            self.sets[json_body['id']]['status'] = json_body['status']
            return {'id': json_body['id']}
        raise AssertionError(path)


def applovin_tests(results, tmp):
    AA.POLL_S = 0
    fake = FakeAppLovin()
    H.request = fake
    rows = [r for r in json.load(open(make_batch(tmp, name='al0.json')))['rows'] if r['file'].endswith('.mp4')]
    code, out = run(['check', make_batch(tmp, name='al_img.json'), '--channel', 'applovin'])
    expect(results, 'applovin: image-only ad refused (needs video + end card)', code == 1 and 'image-only' in out)
    code, out = run(['check', make_batch(tmp, [dict(rows[0], end_card='')], 'al_noend.json'), '--channel', 'applovin'])
    expect(results, 'applovin: video without end card refused', code == 1 and 'end_card' in out)
    bp = make_batch(tmp, rows, name='al.json')
    code, out = planned(bp, 'applovin', '77')
    sets = list(fake.sets.values())
    expect(results, 'applovin: clean upload, one creative set per ad with its own link, PAUSED, 0 problems',
           code == 0 and 'problems: 0' in out and len(sets) == 2 and all(s['status'] == 'PAUSED' for s in sets)
           and all('utm_source=applovin' in s['creative_set_url'] for s in sets))
    n = len(fake.sets)
    run(['upload', bp, '--channel', 'applovin'])
    expect(results, 'applovin: re-run builds nothing twice', len(fake.sets) == n)
    code, out = run(['launch', bp, '--channel', 'applovin', '--yes'])
    expect(results, 'applovin: launch sets creative sets + campaign LIVE, NOT ON: none',
           code == 0 and 'NOT ON: none' in out and fake.campaign['status'] == 'LIVE')
    f2 = FakeAppLovin(dynamic=True)
    H.request = f2
    db = make_batch(tmp, rows, name='al_dyn.json')
    code, out = planned(db, 'applovin', '77')
    expect(results, 'applovin: dynamic catalog ads on = refused, nothing uploaded',
           code == 1 and 'dynamic catalog' in out and 'asset/upload' not in f2.calls)
    code, out = run(['upload', db, '--channel', 'applovin', '--fix'])
    expect(results, 'applovin: --fix switches dynamic catalog ads off on the campaign',
           code == 0 and f2.campaign['is_dynamic_ads_enabled'] is False)
    f3 = FakeAppLovin()
    f3.add_extra = True
    H.request = f3
    code, out = planned(make_batch(tmp, rows, name='al_extra.json'), 'applovin', '77')
    expect(results, 'applovin: read-back refuses an asset AppLovin added by itself', code == 1 and 'did not upload' in out)
    f4 = FakeAppLovin()
    f4.fail_next = True
    H.request = f4
    code, out = planned(make_batch(tmp, rows, name='al_stop.json'), 'applovin', '77')
    expect(results, 'applovin: stops at the first error (account lock protection)',
           code == 1 and f4.calls.count('asset/upload') == 1 and 'stopped at the first one' in out)


# ---------------------------------------------------------------- launch on Meta + Snapchat

class FakeMetaLive(S.FakeMeta):
    def __init__(self, spent='0'):
        super().__init__()
        self.objs['adset1'].update(status='PAUSED', campaign_id='camp1')
        self.objs['camp1'] = {'id': 'camp1', 'status': 'PAUSED'}
        self.objs['act_0'] = {'timezone_name': 'America/New_York'}
        self.objs['adset1/insights'] = {'data': [{'spend': spent}]}


def launch_tests(results, tmp):
    fake = FakeMetaLive()
    H.request = fake
    bp = make_batch(tmp, name='live.json')
    planned(bp, 'meta', 'adset1')
    code, out = run(['launch', bp, '--channel', 'meta'])
    expect(results, 'launch without --yes switches nothing on and asks for the yes',
           code == 1 and 'after their yes' in out and fake.objs['adset1']['status'] == 'PAUSED')
    code, out = run(['launch', bp, '--channel', 'meta', '--yes', '--start-midnight'])
    expect(results, 'launch --yes: ad set + ads ACTIVE, campaign off is named in NOT ON, midnight start set',
           code == 1 and 'campaign camp1' in out and fake.objs['adset1']['status'] == 'ACTIVE'
           and fake.objs['adset1'].get('start_time', '').endswith(('-05:00', '-04:00')))
    code, out = run(['launch', bp, '--channel', 'meta', '--yes', '--include-campaign'])
    expect(results, 'launch --include-campaign: NOT ON: none', code == 0 and 'NOT ON: none' in out)
    code, out = run(['readback', bp, '--channel', 'meta'])
    expect(results, 'read-back after launch expects the ON status (no false BAD)', code == 0 and 'problems: 0' in out)
    for o in fake.objs.values():
        if 'adset_id' in o and o['name'] == 'LP-1 hook A':
            o['status'] = 'PAUSED'
    code, out = run(['readback', bp, '--channel', 'meta'])
    expect(results, 'read-back after launch catches an ad that went back off', code == 1 and 'differs: status' in out)
    f2 = FakeMetaLive(spent='12.5')
    H.request = f2
    b2 = make_batch(tmp, name='live2.json')
    planned(b2, 'meta', 'adset1')
    code, out = run(['launch', b2, '--channel', 'meta', '--yes', '--start-midnight'])
    expect(results, 'start at midnight never moves an ad set that has already spent',
           'already spent' in out and 'start_time' not in f2.objs['adset1'])
    f3 = FakeMetaLive()
    H.request = f3
    b3 = make_batch(tmp, name='live3.json')
    planned(b3, 'meta', 'adset1')
    first_ad = next(o for o in f3.objs.values() if 'adset_id' in o)
    first_ad['creative']['contextual_multi_ads'] = {'enroll_status': 'OPT_IN'}
    code, out = run(['launch', b3, '--channel', 'meta', '--yes'])
    expect(results, 'launch refuses when the read-back finds a problem', code == 1 and f3.objs['adset1']['status'] == 'PAUSED')
    snap = S.FakeSnap()
    snap.objs['adsquads/sq1'].update(status='PAUSED', campaign_id='cp1', created_at='x')
    snap.objs['campaigns/cp1'] = {'id': 'cp1', 'status': 'ACTIVE', 'ad_account_id': 'acc1'}
    orig = snap.__call__

    def snap_call(method, url, form=None, json_body=None, files=None, headers=None, is_rate_limit=None, **kw):
        path = urllib.parse.urlparse(url).path.replace('/v1/', '', 1).lstrip('/')
        if method == 'PUT':
            key = next(iter(json_body))
            item = json_body[key][0]
            kind = {'ads': 'ad', 'adsquads': 'adsquad'}[key]
            assert 'created_at' not in item
            snap.objs[f'{kind}/{item["id"]}' if kind == 'ad' else f'adsquads/{item["id"]}'].update(item)
            return {key: [{'sub_request_status': 'SUCCESS', kind: item}]}
        if method == 'GET' and path.startswith('campaigns/'):
            return {'campaigns': [{'campaign': snap.objs[path]}]}
        return orig(method, url, form, json_body, files, headers, is_rate_limit)
    H.request = snap_call
    sb = make_batch(tmp, name='live_snap.json')
    planned(sb, 'snapchat', 'sq1')
    code, out = run(['launch', sb, '--channel', 'snapchat', '--yes'])
    expect(results, 'snapchat: launch (whole-object PUT, read-only keys dropped) NOT ON: none',
           code == 0 and 'NOT ON: none' in out and snap.objs['adsquads/sq1']['status'] == 'ACTIVE')


# ---------------------------------------------------------------- copy gate, links, plan

def copy_tests(results, tmp):
    H.fetch_status = lambda url: (200, url)
    draft = [dict(S.PRESETS[0], approved=False)]
    bp = make_batch(tmp, [{'ad_name': 'd1', 'file': os.path.join(tmp, 'hookA.mp4'), 'angle': 'glow'}], 'draft.json',
                    presets=draft)
    code, out = run(['plan', bp, '--channel', 'meta'])
    expect(results, 'copy gate: drafts (approved: false) are refused', code == 1 and 'drafts waiting for approval' in out)
    presets = os.path.join(os.path.dirname(bp), 'copy_presets.json')
    C.main(['approve', presets, 'v1'])
    code, out = run(['plan', bp, '--channel', 'meta'])
    expect(results, 'copy gate: after approve the plan passes', code == 0 and 'plan saved' in out)
    rows = [{'ad_name': 'x', 'file': os.path.join(tmp, 'hookA.mp4'), 'headline': 'Made up line', 'primary_text': 'new'}]
    code, out = run(['plan', make_batch(tmp, rows, 'inline.json'), '--channel', 'meta'])
    expect(results, 'copy gate: inline copy that is not an approved preset is refused',
           code == 1 and 'not an approved preset' in out)
    rows = [{'ad_name': f'r{i}', 'file': os.path.join(tmp, 'hookA.mp4'), 'angle': 'glow'} for i in range(3)]
    bp = make_batch(tmp, rows, 'rot.json')
    run(['plan', bp, '--channel', 'meta'])
    plan = json.load(open(os.path.splitext(bp)[0] + '.plan.json'))
    expect(results, 'rotation: one text + one headline per ad, variants alternate (v1, v2, v1)',
           [plan['assignments'][f'r{i}'] for i in range(3)] == ['v1', 'v2', 'v1'])
    pp = os.path.join(os.path.dirname(bp), 'copy_presets.json')
    for key in ('a|1', 'a|2'):
        C.record_use(pp, 'v1', key, False)
    C.record_use(pp, 'v1', 'a|2', False)
    os.remove(os.path.splitext(bp)[0] + '.plan.json')
    run(['plan', bp, '--channel', 'meta'])
    plan = json.load(open(os.path.splitext(bp)[0] + '.plan.json'))
    expect(results, 'rotation: the least-used approved line goes first across batches (usage counted once per ad)',
           plan['assignments']['r0'] == 'v2' and len(C.load_usage(pp)['v1']) == 2)


def plan_tests(results, tmp):
    H.request = S.FakeMeta()
    H.fetch_status = lambda url: (200, url)
    bp = make_batch(tmp, name='stale.json')
    run(['plan', bp, '--channel', 'meta', '--target', 'meta=adset1'])
    pp = os.path.join(os.path.dirname(bp), 'copy_presets.json')
    data = json.load(open(pp))
    data['variants'][1]['headline'] = 'Changed after the plan'
    json.dump(data, open(pp, 'w'))
    code, out = run(['upload', bp, '--channel', 'meta'])
    expect(results, 'plan: copy changed after the table was shown = upload refused', code == 1 and 'changed since the plan' in out)
    code, out = run(['upload', make_batch(tmp, name='noplan.json'), '--channel', 'meta', '--target', 'adset1'])
    expect(results, 'plan: a real upload without a plan is refused', code == 1 and 'no plan yet' in out)
    # Meta first, then TikTok from the same plan; a failed row, a re-plan: built ads keep their copy
    meta, tt = S.FakeMeta(), FakeTikTok()
    route = {'graph': meta, 'business-api': tt}
    H.request = lambda method, url, *a, **k: route['graph' if 'graph' in url else 'business-api'](method, url, *a, **k)
    rows = [{'ad_name': f'm{i}', 'file': os.path.join(tmp, 'hookA.mp4' if i else 'hookB.mp4'), 'angle': 'glow',
             'platforms': 'meta,tiktok'} for i in range(3)]
    bp = make_batch(tmp, rows, 'multi.json', defaults={'targets': {'meta': 'adset1', 'tiktok': 'ag1'}})
    code, out = run(['plan', bp])
    first = json.load(open(os.path.splitext(bp)[0] + '.plan.json'))['assignments']
    meta.fail_files.add('hookA.mp4')
    run(['upload', bp, '--channel', 'meta'])
    code_tt, out_tt = run(['upload', bp, '--channel', 'tiktok'])
    run(['plan', bp])
    again = json.load(open(os.path.splitext(bp)[0] + '.plan.json'))['assignments']
    meta.fail_files.clear()
    code2, out2 = run(['upload', bp, '--channel', 'meta'])
    expect(results, 'plan: Meta upload does not make the plan stale for TikTok; re-plan after a failed row keeps every '
           'ad on its copy; read-back clean', code == 0 and code_tt == 0 and first == again and code2 == 0
           and 'problems: 0' in out2)


def path_tests(results, tmp):
    H.request = S.FakeMeta()
    H.fetch_status = lambda url: (200, url)
    bp = make_batch(tmp, name='paths.json')
    run(['plan', bp, '--channel', 'meta', '--target', 'meta=adset1'])
    here = os.getcwd()
    os.chdir(os.path.dirname(bp))
    try:
        code, out = run(['upload', './' + os.path.basename(bp), '--channel', 'meta', '--limit', '1'])
    finally:
        os.chdir(here)
    expect(results, 'plan: the same batch by a relative path is the same plan (no false "changed")',
           code == 0 and 'changed since' not in out)
    H.request = FakeTikTok()
    rows = [r for r in json.load(open(bp))['rows'] if r['file'].endswith('.mp4')]
    b2 = make_batch(tmp, rows, 'subset.json')
    run(['plan', b2, '--channel', 'meta', '--target', 'meta=adset1'])
    run(['plan', b2, '--channel', 'tiktok', '--target', 'tiktok=ag1'])
    plan = json.load(open(os.path.splitext(b2)[0] + '.plan.json'))
    kept = {(e['platform'], e['target']) for e in plan['entries']}
    code, out = run(['readback', b2, '--channel', 'snapchat'])
    expect(results, 'plan: planning one platform keeps the others (with their parents); a platform not in the plan '
           'is an error, not "0 problems"', kept == {('meta', 'adset1'), ('tiktok', 'ag1')} and code == 1
           and 'no ads for this platform' in out)


def links_tests(results, tmp):
    table = {'utm': L.DEFAULT_UTM, 'links': {
        'home': {'url': 'https://loopa.example/', 'angles': ['*'], 'language': 'en'},
        'offer': {'url': 'https://loopa.example/offer', 'angles': ['offer'], 'language': 'en'},
        'offer2': {'url': 'https://loopa.example/offer2', 'angles': ['offer'], 'language': 'en', 'product': 'cap'},
        'de': {'url': 'https://loopa.example/de', 'angles': ['*'], 'language': 'de'}}}
    row = {'link_key': '', 'link': '', 'angle': 'offer', 'language': 'en', 'product': 'bottle'}
    expect(results, 'links: the exact angle beats "*", product filter applied', L.route(row, table)[0] == 'offer')
    try:
        L.route(dict(row, product=''), table)
        two = False
    except ValueError as e:
        two = 'two links fit' in str(e)
    expect(results, 'links: two equal matches are refused (never a guess)', two)
    try:
        L.route(dict(row, link_key='de'), table)
        lang = False
    except ValueError as e:
        lang = 'de page' in str(e)
    expect(results, 'links: a page in another language than the ad is refused', lang)
    url = L.with_utms('https://loopa.example/p?ref=abc&utm_source=creator', {'utm_source': '{platform}',
                      'utm_content': '{ad}', 'utm_id': '{{ad.id}}'}, {'platform': 'meta', 'ad': 'LP-1'})
    expect(results, 'links: UTMs added, existing parameters (creator code, utm_source) kept, {{macros}} untouched',
           url == 'https://loopa.example/p?ref=abc&utm_source=creator&utm_content=LP-1&utm_id={{ad.id}}')
    H.fetch_status = lambda u: (404, u) if 'offer' in u else (200, 'https://other.example/x') if 'de' in u else (200, u)
    bad = L.check_urls(['https://loopa.example/offer', 'https://loopa.example/de', 'https://loopa.example/'])
    expect(results, 'links: a 404 and a redirect to another site both block the upload',
           len(bad) == 2 and any('404' in b for b in bad) and any('another site' in b for b in bad))
    H.fetch_status = lambda u: (404, u)
    code, out = run(['plan', make_batch(tmp, name='l404b.json'), '--channel', 'meta'])
    expect(results, 'links: plan with a dead link saves no plan', code == 1 and 'not 200' in out
           and not os.path.exists(os.path.join(tmp, 'l404b', 'l404b.plan.json')))


def switches_tests(results, tmp):
    bad = []
    for name in ('meta', 'snapchat', 'tiktok', 'google', 'applovin'):
        spec = AB.load_switches(name)
        for s in spec['switches']:
            if not all(s.get(k) not in (None, '') for k in ('label', 'level', 'via', 'why')):
                bad.append(f'{name}: {s.get("label")}')
            if s['via'] == 'api' and not s.get('field'):
                bad.append(f'{name}: api switch without field')
            if s['via'] == 'browser' and not s.get('steps'):
                bad.append(f'{name}: browser switch without steps: {s["label"]}')
    expect(results, 'every platform has an enhancements_off file; every switch has a label, place, why (and steps '
           'when it is browser-only)', not bad)
    for k in list(ENV):
        os.environ.pop(k, None)
    vids = [r for r in json.load(open(make_batch(tmp, name='dry0.json')))['rows'] if r['file'].endswith('.mp4')]
    outs = [run(['upload', make_batch(tmp, vids, name=f'dry_{c}.json'), '--channel', c, '--target', 't1', '--dry-run'])
            for c in ('tiktok', 'google', 'applovin')]
    os.environ.update(ENV)
    expect(results, 'dry-run on TikTok, Google, AppLovin: no credentials, no network, prints the full first ad',
           all('full payload' in o for _, o in outs) and 'OPTED_OUT' in outs[1][1] and '"dynamic_format": "UNSET"' in outs[0][1])


def setup(results, tmp):
    os.environ.update(ENV)


GROUPS = (setup, tiktok_tests, google_tests, applovin_tests, launch_tests, copy_tests, plan_tests, path_tests,
          links_tests, switches_tests)
