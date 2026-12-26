#!/usr/bin/env python3
# planner.py - turns one batch into the exact list of ads per platform (copy variant, platform text fields, final
# link with UTMs, parent id) and prints it as a table BEFORE anything is sent. The plan is saved next to the batch
# with a fingerprint of the batch, copy_presets.json and links.json: a real upload refuses a plan that is out of
# date, so what the user approved in the table is exactly what goes out.
# Changelog
#   2026-11-11  Names per angle (naming.py), page per ad (pages.json), parent names and the page in the table,
#               plan notes per platform (e.g. Meta offline events not set).
#   2026-11-11  First version. Planning one platform keeps the others already in the plan.
import hashlib
import json
import os
import time
import urllib.parse

import adapters
import batch as B
import copy_engine as C
import links as L
import naming as N
import pages as PG


def plan_path(batch_path: str) -> str:
    return os.path.splitext(batch_path)[0] + '.plan.json'


def default_side_file(batch_path: str, name: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(batch_path)), name)


def fingerprint(paths: list) -> str:
    h = hashlib.sha256()
    for p in paths:
        # the file name, not the path as typed: ./batch.json and /full/path/batch.json are the same plan
        h.update(os.path.basename(p or '').encode() + b'\0')
        if p and os.path.exists(p):
            with open(p, 'rb') as fh:
                h.update(fh.read())
    return h.hexdigest()[:16]


def load_saved(batch_path: str) -> dict:
    p = plan_path(batch_path)
    if os.path.exists(p):
        with open(p) as fh:
            return json.load(fh)
    return {}


def built_copy(batch_path: str) -> dict:
    """Copy ids of ads already built on any platform (read from the state files): those never change."""
    out = {}
    stem = os.path.splitext(batch_path)[0]
    for p in adapters.ALL:
        sp = f'{stem}.{p}.state.json'
        if os.path.exists(sp):
            with open(sp) as fh:
                for name, entry in json.load(fh).get('ads', {}).items():
                    if entry.get('copy'):
                        out[name] = entry['copy']
    return out


def planned_platforms(batch_path: str) -> list:
    return sorted({e['platform'] for e in load_saved(batch_path).get('entries', [])})


def platforms_of(row: dict, channels: list) -> list:
    if channels:
        return [p for p in channels if not row['platforms'] or p in row['platforms']]
    return row['platforms']


def _prepare(rows: list, table: dict, pages_table: dict) -> tuple:
    """Copies of the rows with their page resolved; the route per row (or the routing error); naming info."""
    out, routes, info, bad = [], [], [], []
    for row in rows:
        row = dict(row)
        try:
            row.update(PG.resolve(row, pages_table))
        except ValueError as e:
            bad.append(f"{row['ad_name'] or os.path.basename(row['file'])}: {e}")
            row.update({'page_name': row['page'], 'instagram_fixed': False})
        try:
            route = L.route(row, table)
            entry = table['links'].get(route[0], {})
            dest = N.destination(entry.get('type', ''), route[1])
        except ValueError as e:
            route, dest = e, '?'
        out.append(row)
        routes.append(route)
        info.append({'dest': dest, 'page_name': row['page_name']})
    return out, routes, info, bad


def build(batch_path: str, rows: list, presets: dict, table: dict, channels: list, targets: dict,
          pages_table: dict = None, naming=None, out: dict = None) -> tuple:
    """(entries, problems, warnings). One entry per ad per platform. out['names'] = the naming state to save
    with the plan (pages_table: pages.json, naming: the batch's "naming" value)."""
    pages_table = pages_table or PG.load('')
    rows, routes, info, bad = _prepare(rows, table, pages_table)
    batch_name = L.slug(os.path.splitext(os.path.basename(batch_path))[0])
    names, name_bad = N.apply(rows, info, naming, N.load_state(N.state_path(batch_path)), batch_name,
                              presets.get('brand', ''))
    if out is not None:
        out['names'] = names
    bad = PG.problems(pages_table) + bad + name_bad + list(B.batch_problems(rows)) + C.preset_problems(presets)
    warn = []
    saved = load_saved(batch_path)
    frozen = {**saved.get('assignments', {}), **built_copy(batch_path)}
    old_targets = {(e['ad_name'], e['platform']): e.get('target', '') for e in saved.get('entries', [])}
    picked, copy_bad = C.assign(rows, presets, C.load_usage(presets.get('_path', '')), frozen)
    bad += copy_bad
    entries = []
    for row, route in zip(rows, routes):
        plats = platforms_of(row, channels)
        if not plats and not channels:
            bad.append(f"{row['ad_name']}: no platforms (set the platforms column, or give --channel)")
        if isinstance(route, ValueError):
            bad.append(f"{row['ad_name']}: {route}")
            continue
        link_key, base = route
        variant = picked.get(row['ad_name'])
        if variant is None or not plats:
            continue
        if row['language'] and variant.get('language') and variant['language'] != row['language']:
            bad.append(f"{row['ad_name']}: copy {variant['id']} is {variant['language']}, the ad is {row['language']}")
        for p in plats:
            cls = adapters.ALL[p]
            fields, problems, notes = C.fit(variant, cls.copy_fields)
            bad += [f"{row['ad_name']} [{p}] copy {variant['id']}: {x}" for x in problems]
            warn += [f"{row['ad_name']} [{p}] copy {variant['id']}: {x}" for x in notes]
            values = {'platform': p, 'batch': batch_name, 'ad': L.slug(row['ad_name']), 'angle': row['angle'],
                      'copy': variant['id'], 'language': row['language']}
            entry = {k: row.get(k, '') for k in ('ad_name', 'file', 'kind', 'cta', 'page', 'instagram', 'angle',
                                                  'language', 'page_name', 'instagram_fixed', 'group_name', 'creator')}
            entry.update({'platform': p, 'copy': variant['id'], 'primary_text': '', 'headline': '', 'description': '',
                          'long_headline': '', **fields, 'link_key': link_key, 'link_base': base,
                          'link': L.with_utms(base, table['utm'], values),
                          'target': row['targets'].get(p) or targets.get(p) or old_targets.get((row['ad_name'], p))
                          or (row['target'] if len(plats) == 1 else ''),
                          'end_card': row.get('end_card', ''), 'youtube_id': row.get('youtube_id', '')})
            if p == 'meta' and pages_table['pages']:
                warn += page_notes(row)
            # the landing page itself must carry the code (the UTMs hold the ad name, so they do not count)
            if entry['creator'] and entry['creator'] not in base:
                warn.append(f"{row['ad_name']} [{p}]: creator code {entry['creator']} is in the ad name but not in "
                            'the link - add it to the link if you pay creators by that code')
            entries.append(entry)
    return entries, bad, warn + plan_notes(entries)


def page_notes(row: dict) -> list:
    if not row['page']:
        return [f"{row['ad_name']} [meta]: no page or speaker set - runs on the default page (META_PAGE_ID)"]
    if row.get('instagram_fixed') and not row['instagram']:
        return [f"{row['ad_name']} [meta]: page {row['page_name']} has no instagram_user_id in pages.json - the ad "
                'runs on Instagram placements without an Instagram account']
    return []


def plan_notes(entries: list) -> list:
    """Notes per platform (e.g. Meta offline events not set) + a note when one parent gets several group names."""
    notes = []
    for p in [x for x in adapters.ALL if any(e['platform'] == x for e in entries)]:
        notes += list(adapters.ALL[p].plan_notes())
        groups = {}
        for e in entries:
            if e['platform'] == p and e.get('group_name') and e['target']:
                groups.setdefault(e['target'], []).append(e['group_name'])
        word = adapters.ALL[p].target_label.replace(' id', '')
        for target, names in groups.items():
            names = list(dict.fromkeys(names))
            if len(names) > 1:
                notes.append(f"{p}: {word} {target} gets ads of {len(names)} groups ({'; '.join(names)}). "
                             f'One {word} per group keeps the results of each angle apart.')
    return notes


def save(batch_path: str, entries: list, fp: str, links_checked: bool):
    data = {'fingerprint': fp, 'created': time.strftime('%Y-%m-%d %H:%M'), 'links_checked': links_checked,
            'assignments': {e['ad_name']: e['copy'] for e in entries}, 'entries': entries}
    p = plan_path(batch_path)
    with open(p + '.tmp', 'w') as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
    os.replace(p + '.tmp', p)
    return p


def short(text: str, n: int) -> str:
    text = (text or '').replace('\n', ' ')
    return text if len(text) <= n else text[:n - 3] + '...'


def link_label(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    n = len([q for q in parts.query.split('&') if q.startswith('utm_')])
    return f'{parts.netloc}{parts.path}' + (f' +{n} utm' if n else '')


def print_table(entries: list):
    for p in [x for x in adapters.ALL if any(e['platform'] == x for e in entries)]:
        rows = [e for e in entries if e['platform'] == p]
        cls = adapters.ALL[p]
        word = cls.target_label.replace(' id', '')
        show_page = p == 'meta'
        print(f"\n{p.upper()}  {len(rows)} ads  (parent = {cls.target_label}; text fields: {', '.join(cls.copy_fields) or 'none per ad'})")
        print(f"  {'#':>2}  {'ad':<30} {'file':<18} {'copy':<14} {'headline / ad text':<40} {'link':<34} "
              + (f"{'page':<16} " if show_page else '') + 'parent')
        groups = list(dict.fromkeys(e.get('group_name', '') for e in rows))
        i = 0
        for g in groups:
            if g:
                print(f'  {word} name: {g}')
            for e in [x for x in rows if x.get('group_name', '') == g]:
                i += 1
                text = e['headline'] or e['primary_text'] or '(account brand info)'
                if e['headline'] and e['primary_text']:
                    text = f"{e['headline']} | {e['primary_text']}"
                page = e.get('page_name') or e.get('page') or 'default page'
                print(f"  {i:>2}  {short(e['ad_name'], 30):<30} {short(os.path.basename(e['file']), 18):<18} "
                      f"{short(e['copy'], 14):<14} {short(text, 40):<40} {short(link_label(e['link']), 34):<34} "
                      + (f'{short(page, 16):<16} ' if show_page else '') + f"{e['target'] or '-'}")
        print(f"  first full link: {rows[0]['link']}")
    total = len({e['ad_name'] for e in entries})
    print(f'\n{len(entries)} ads on {len({e["platform"] for e in entries})} platform(s) from {total} creatives.')
    if any(e.get('group_name') for e in entries):
        print('Parent names are the names to give the ad set / ad group when you build it: the uploader never '
              'creates or renames parents.')
