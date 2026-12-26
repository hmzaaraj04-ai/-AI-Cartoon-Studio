#!/usr/bin/env python3
# batch.py - reads one batch file (CSV or JSON) into the same row shape for every platform, and runs the offline
# checks that do not depend on a platform.
# Changelog
#   2026-11-11  Naming per angle (ad_name optional, "naming" at the top of a JSON batch), speaker, creator,
#               short_name columns.
#   2026-11-11  One batch drives every platform: angle, language, platforms, link_key, copy, product, page,
#               target_<platform> columns (JSON: defaults.targets). Inline copy is still read (must be an approved preset).
#   2026-11-09  First version for agentchad.io (free Auto Ads Uploader).
#
# Columns (CSV header or JSON keys):
#   ad_name       unique name of the ad (same name on every platform). Empty = built from the row (naming.py):
#                 <code> <video short name> [<creator code>]
#   file          required  path to the video or image (~ is allowed)
#   angle         the copy angle (a key in copy_presets.json). Copy rotates over the approved variants of this angle
#   language      e.g. en, sv, de. Must match the language of the copy variant and of the landing page
#   platforms     where this ad goes, e.g. "meta,tiktok,google" (empty = every platform you upload to)
#   link_key      a key in links.json (the landing page). Empty = picked from links.json by angle/product/language
#   link          a direct https link instead of link_key (still checked for 200)
#   copy          a variant id from copy_presets.json to pin one exact variant (else rotation by angle)
#   product       optional, helps the link routing when you sell more than one product
#   cta           optional call-to-action, e.g. SHOP_NOW, LEARN_MORE (default SHOP_NOW)
#   kind          optional image | video (guessed from the file extension when empty)
#   page          optional (Meta) page name or page id from pages.json (page per speaker); else META_PAGE_ID
#   instagram     optional (Meta) Instagram account id for this ad; else the page's own (pages.json) or
#                 META_INSTAGRAM_USER_ID for the default page
#   speaker       optional (Meta) who speaks / what kind of video ("doctor", "customer story", "offer"): picks the
#                 page from pages.json by its use_for words when the row has no page
#   creator       optional creator code (when you pay creators by a code in the link): goes at the end of the ad name
#   short_name    optional short name of the video for the ad name (else from the file name)
#   youtube_id    optional (Google) a YouTube video id you already uploaded; else the uploader uploads it unlisted
#   end_card      optional (AppLovin) a 9:16 image shown next to the video; AppLovin needs one per video ad
#   target        optional parent id for the one platform you upload to (or --target)
#   target_<platform>  parent id per platform, e.g. target_meta (ad set), target_tiktok (ad group),
#                 target_google (ad group), target_snapchat (ad squad), target_applovin (campaign)
#   primary_text, headline, description   optional inline copy: allowed only when it is an approved preset, word for word
# JSON form: {"naming": "auto" | {...}, "defaults": {...any column..., "targets": {"meta": "...", "tiktok": "..."}},
#             "rows": [{...}, ...]}       ("naming" is optional, see naming.py)
import csv
import json
import os
import sys

VIDEO_EXT = ('.mp4', '.mov', '.m4v')
IMAGE_EXT = ('.jpg', '.jpeg', '.png')
PLATFORMS = ('meta', 'snapchat', 'tiktok', 'google', 'applovin')
REQUIRED = ('file',)
COLUMNS = ('ad_name',) + REQUIRED + ('angle', 'language', 'platforms', 'link_key', 'link', 'copy', 'product', 'cta', 'kind', 'page',
                      'instagram', 'end_card', 'youtube_id', 'target', 'primary_text', 'headline', 'description',
                      'speaker', 'creator', 'short_name')
TARGET_COLUMNS = tuple(f'target_{p}' for p in PLATFORMS)


def _platform_list(value) -> list:
    if isinstance(value, list):
        items = value
    else:
        items = str(value or '').replace(';', ',').replace(' ', ',').split(',')
    return [p.strip().lower() for p in items if p.strip()]


def _clean(row: dict, defaults: dict, default_targets: dict) -> dict:
    merged = {**defaults, **{k: v for k, v in row.items() if v not in (None, '')}}
    out = {k: str(merged.get(k, '') or '').strip() for k in COLUMNS if k != 'platforms'}
    out['platforms'] = _platform_list(merged.get('platforms'))
    out['file'] = os.path.expanduser(out['file'])
    out['end_card'] = os.path.expanduser(out['end_card'])
    if not out['kind']:
        ext = os.path.splitext(out['file'])[1].lower()
        out['kind'] = 'video' if ext in VIDEO_EXT else 'image' if ext in IMAGE_EXT else ''
    targets = {p: str(v).strip() for p, v in default_targets.items() if v}
    targets.update({c[len('target_'):]: str(merged[c]).strip() for c in TARGET_COLUMNS if merged.get(c)})
    out['targets'] = targets
    out['_extra'] = sorted(k for k in row if k not in COLUMNS + TARGET_COLUMNS and not k.startswith('_'))
    return out


def load(path: str) -> list:
    """Returns a list of rows (dicts with every column as a string, platforms as a list, targets as a dict)."""
    if path.lower().endswith('.csv'):
        with open(path, newline='', encoding='utf-8-sig') as fh:
            return [_clean(r, {}, {}) for r in csv.DictReader(fh)]
    with open(path, encoding='utf-8') as fh:
        data = json.load(fh)
    if isinstance(data, list):
        return [_clean(r, {}, {}) for r in data]
    raw = data.get('defaults', {})
    defaults = {k: v for k, v in raw.items() if k in COLUMNS + TARGET_COLUMNS}
    return [_clean(r, defaults, raw.get('targets', {})) for r in data['rows']]


def load_naming(path: str):
    """The batch's "naming" value (JSON batches only), or None."""
    if path.lower().endswith('.csv'):
        return None
    with open(path, encoding='utf-8') as fh:
        data = json.load(fh)
    return data.get('naming') if isinstance(data, dict) else None


def row_problems(row: dict) -> list:
    bad = [f'missing {k}' for k in REQUIRED if not row[k]]
    if row['kind'] not in ('image', 'video'):
        bad.append(f"kind must be image or video (file type not recognised: {os.path.basename(row['file'])})")
    if row['file'] and not os.path.isfile(row['file']):
        bad.append(f"file not found: {row['file']}")
    if row['end_card'] and not os.path.isfile(row['end_card']):
        bad.append(f"end_card not found: {row['end_card']}")
    if row['link'] and not row['link'].startswith('https://'):
        bad.append('link must start with https://')
    if not (row['link'] or row['link_key'] or row['angle']):
        bad.append('no landing page: give link_key (from links.json), a link, or an angle the links table knows')
    if not (row['angle'] or row['copy'] or row['headline']):
        bad.append('no copy: give an angle (rotates approved variants) or a copy id from copy_presets.json')
    if '\n' in row['headline']:
        bad.append('one headline per ad (no line breaks)')
    unknown = [p for p in row['platforms'] if p not in PLATFORMS]
    if unknown:
        bad.append(f"unknown platform(s) {unknown} (allowed: {', '.join(PLATFORMS)})")
    if row['_extra']:
        bad.append(f"unknown column(s) {row['_extra']} - check spelling (allowed: {', '.join(COLUMNS + TARGET_COLUMNS)})")
    return bad


def batch_problems(rows: list) -> list:
    """Platform-independent checks. Each problem line starts with the ad name."""
    if not rows:
        return ['batch is empty']
    bad, seen = [], set()
    for i, row in enumerate(rows, start=1):
        name = row['ad_name'] or f'row {i}'
        if row['ad_name'] and row['ad_name'] in seen:
            bad.append(f'{name}: ad name used twice in this batch (names must be unique)')
        seen.add(row['ad_name'])
        bad += [f'{name}: {p}' for p in row_problems(row)]
    return bad


if __name__ == '__main__':
    # python3 batch.py <batch.csv|json>  - shows how the batch is read, and the platform-independent problems
    if len(sys.argv) != 2 or sys.argv[1] in ('-h', '--help'):
        print(open(__file__).read().split('import csv')[0].split('\n', 1)[1].replace('# ', '').replace('#', ''))
        print('Usage: python3 batch.py <batch.csv|json>')
        sys.exit(0 if len(sys.argv) == 2 else 2)
    loaded = load(sys.argv[1])
    for r in loaded:
        print(json.dumps({k: v for k, v in r.items() if not k.startswith('_')}, ensure_ascii=False))
    print('\n'.join(batch_problems(loaded)) or f'{len(loaded)} rows, no platform-independent problems')
