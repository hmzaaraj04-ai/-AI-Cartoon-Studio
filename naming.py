#!/usr/bin/env python3
"""naming.py - names per angle. Builds the ad name and the suggested parent name (ad set / ad group) from the row,
so you can read in any ads manager what an ad is: its code, format, angle, where it sends people and which page.

Changelog
  2026-11-11  First version (codes from a prefix + counter, names frozen once planned, never reused).

When it runs: a row has no ad_name, or the batch sets "naming": "auto" (or "naming": {...} with options).
  parent name  <code> <format> <angle> — <destination> — <page>   e.g. LP.12 Video Glows-when-you-forget — Listicle — Loopa
  ad name      <code> <video short name> [<creator code>]          e.g. LP.12 hookA  /  LP.12 hookB CR-ANNA
  code         prefix + the next free number. One code per group (same batch, format, angle, destination, page):
               the ads of one group share their parent's code.
  format       Video or Static.  angle  the row's angle (or "angle_labels" in the options).
  destination  the landing page's "type" in links.json (listicle, advertorial, product page = PDP, offer page);
               no type: PDP for a /products/ link, else the last part of the link's path.
  page         the page name from pages.json, else "brand" in the options, else the brand in copy_presets.json.
An explicit ad_name always wins. The uploader never creates or renames parents: the parent name is the name to
give the ad set / ad group when you build it (the plan prints it above its ads).

Options (batch JSON, top level):
  "naming": "auto"                                    every row gets a parent name; rows without ad_name an ad name
  "naming": {"prefix": "LP.", "start": 12, "brand": "Loopa", "angle_labels": {"forgetful": "Glows-when-you-forget"}}
State: ad_names.json next to the batch (shared by every batch in that folder): the counter per prefix and every
name ever given. Written only when a plan is saved. A planned name never changes, and no name is ever used twice.
"""
import json
import os
import re
import urllib.parse

DASH = ' — '
DEFAULT_PREFIX = 'AD.'
DEST_LABELS = {'product page': 'PDP', 'product': 'PDP', 'pdp': 'PDP', 'listicle': 'Listicle',
               'advertorial': 'Advertorial', 'offer page': 'Offer page', 'offer': 'Offer page'}


def state_path(batch_path: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(batch_path)), 'ad_names.json')


def load_state(path: str) -> dict:
    data = {}
    if os.path.exists(path):
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
    return {'counters': data.get('counters', {}), 'groups': data.get('groups', {}), 'ads': data.get('ads', {})}


def save_state(path: str, state: dict):
    with open(path + '.tmp', 'w', encoding='utf-8') as fh:
        json.dump(state, fh, indent=1, ensure_ascii=False)
    os.replace(path + '.tmp', path)


def options(raw) -> dict:
    """The batch's "naming" value -> options. {} = not switched on by the batch."""
    if raw in (None, '', False):
        return {}
    opts = raw if isinstance(raw, dict) else {}
    return {'prefix': str(opts.get('prefix') or DEFAULT_PREFIX), 'start': int(opts.get('start') or 1),
            'brand': str(opts.get('brand') or ''), 'angle_labels': opts.get('angle_labels') or {}}


def destination(link_type: str, url: str) -> str:
    if link_type:
        return DEST_LABELS.get(link_type.strip().lower(), link_type.strip().capitalize())
    path = urllib.parse.urlsplit(url or '').path.strip('/')
    if not path:
        return 'Home' if url else 'No link'
    if '/products/' in '/' + path + '/':
        return 'PDP'
    return path.rsplit('/', 1)[-1].replace('-', ' ').capitalize()


def angle_label(angle: str, labels: dict) -> str:
    if angle in labels:
        return str(labels[angle])
    text = re.sub(r'[\s_]+', '-', (angle or 'no-angle').strip())
    return text[:1].upper() + text[1:]


def short_name(row: dict) -> str:
    if row.get('short_name'):
        return row['short_name'].strip()[:40]
    stem = os.path.splitext(os.path.basename(row['file']))[0]
    return re.sub(r'\s+', ' ', stem.replace('_', ' ')).strip()[:40] or 'ad'


def _next_code(prefix: str, start: int, state: dict, taken: set) -> str:
    n = max(int(state['counters'].get(prefix, 0)), start - 1)
    while True:
        n += 1
        code = f'{prefix}{n}'
        if code not in taken:
            state['counters'][prefix] = n
            taken.add(code)
            return code


def apply(rows: list, info: list, raw_opts, state: dict, batch_name: str, brand: str) -> tuple:
    """Fills row['ad_name'] (only where empty) and row['group_name'] in place.
    info[i] = {'dest': label, 'page_name': name} for rows[i]. Returns (new state, problems).
    The state passed in is not changed; save the returned one when the plan is saved (None = naming is off)."""
    opts = options(raw_opts)
    if not opts and all(r['ad_name'] for r in rows):
        for r in rows:
            r['group_name'] = ''
        return None, []
    opts = opts or options({})
    new = json.loads(json.dumps(state))
    explicit = {r['ad_name'] for r in rows if r['ad_name']}
    used_names = set(new['ads'].values()) | explicit
    taken = set(new['groups'].values()) | {n.split(' ', 1)[0] for n in used_names}
    bad, seen_keys = [], set()
    for row, extra in zip(rows, info):
        fmt = 'Video' if row['kind'] == 'video' else 'Static'
        page = extra.get('page_name') or opts['brand'] or brand or 'Default page'
        gkey = '|'.join((batch_name, fmt, row['angle'], extra['dest'], page))
        code = new['groups'].get(gkey) or _next_code(opts['prefix'], opts['start'], new, taken)
        new['groups'][gkey] = code
        row['group_name'] = f"{code} {fmt} {angle_label(row['angle'], opts['angle_labels'])}{DASH}{extra['dest']}{DASH}{page}"
        if row['ad_name']:
            continue
        # the file NAME, not its path: moving the media folder must never rename (and so duplicate) an ad
        akey = '|'.join((batch_name, os.path.basename(row['file']), row['angle']))
        if akey in seen_keys:
            bad.append(f"{os.path.basename(row['file'])}: two rows without ad_name have the same file name and angle - "
                       'give one of them an ad_name')
            continue
        seen_keys.add(akey)
        name = new['ads'].get(akey)
        if not name:
            base = f"{code} {short_name(row)}" + (f" {row['creator']}" if row.get('creator') else '')
            name, n = base, 1
            while name in used_names:
                n += 1
                name = f'{base} {n}'
            new['ads'][akey] = name
        used_names.add(name)
        row['ad_name'] = name
    return new, bad
