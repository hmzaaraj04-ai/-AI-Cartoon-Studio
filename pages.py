#!/usr/bin/env python3
"""pages.py - the pages table (Meta): which Facebook page + Instagram account each ad runs from, picked by who is
speaking in the video. An expert or explainer runs from the expert page, a person telling their own story from a
"customer story" page, brand voice and offers from the brand page.

Changelog
  2026-11-11  First version (pages.json, page per ad by name / id / speaker words, checks every chosen page exists).

pages.json (next to the batch, optional):
  {"pages": [{"name": "Loopa", "page_id": "<LOOPA_PAGE_ID>", "instagram_user_id": "<LOOPA_IG_ID>",
              "use_for": ["brand", "offer"]},
             {"name": "Hydration Guide", "page_id": "...", "instagram_user_id": "...", "use_for": ["expert", "doctor"]}]}

Per row:
  page      a page name or page id from pages.json (wins). Without pages.json: any page id (as before).
  speaker   who speaks / what kind of video, e.g. "doctor", "customer story", "offer". Used only when the row has
            no page: the ONE page whose use_for has that word. No match or two matches = refused (never a guess).
  Neither   the default page (META_PAGE_ID) and its Instagram (META_INSTAGRAM_USER_ID).
A page from pages.json always brings its own Instagram account (never the default one): a page without
instagram_user_id runs without an Instagram account.

Usage: python3 pages.py show pages.json      (lists the pages and what each is used for)
"""
import json
import os
import sys


def load(path: str) -> dict:
    if not path or not os.path.exists(path):
        return {'pages': [], '_path': ''}
    with open(path, encoding='utf-8') as fh:
        data = json.load(fh)
    return {'pages': data.get('pages', []), '_path': path}


def problems(table: dict) -> list:
    bad, seen = [], set()
    for i, p in enumerate(table['pages'], start=1):
        name = p.get('name') or f'page {i}'
        if not p.get('name') or not p.get('page_id'):
            bad.append(f'pages.json: {name} needs a name and a page_id')
        for key in (str(p.get('name', '')).lower(), str(p.get('page_id', ''))):
            if key and key in seen:
                bad.append(f'pages.json: {key!r} is used by two pages')
            seen.add(key)
    return bad


def find(table: dict, value: str):
    value = (value or '').strip()
    for p in table['pages']:
        if value and (value == str(p.get('page_id', '')) or value.lower() == str(p.get('name', '')).lower()):
            return p
    return None


def by_speaker(table: dict, speaker: str):
    """The one page whose use_for has this word, or raises ValueError."""
    word = speaker.strip().lower()
    hits = [p for p in table['pages'] if word in [str(w).strip().lower() for w in p.get('use_for', [])]]
    if len(hits) == 1:
        return hits[0]
    names = ', '.join(p['name'] for p in hits) if hits else 'none'
    raise ValueError(f"speaker {speaker!r}: {'two pages fit' if hits else 'no page in pages.json is for it'} "
                     f'({names}) - set page on the row, or fix use_for in pages.json')


def resolve(row: dict, table: dict) -> dict:
    """{'page': id, 'instagram': id, 'page_name': name, 'instagram_fixed': bool} for one row, or raises ValueError.
    page '' = the default page (META_PAGE_ID)."""
    if not table['pages']:
        return {'page': row['page'], 'instagram': row['instagram'], 'page_name': row['page'] or '',
                'instagram_fixed': False}
    if row['page']:
        p = find(table, row['page'])
        if not p:
            have = ', '.join(x.get('name', '?') for x in table['pages'])
            raise ValueError(f"page {row['page']!r} is not in pages.json (have: {have})")
    elif row.get('speaker'):
        p = by_speaker(table, row['speaker'])
    else:
        default = find(table, os.environ.get('META_PAGE_ID', ''))
        return {'page': '', 'instagram': row['instagram'], 'page_name': default['name'] if default else '',
                'instagram_fixed': False}
    # an Instagram id typed on the row wins; else the page's own (never the default account's)
    return {'page': str(p['page_id']), 'instagram': row['instagram'] or str(p.get('instagram_user_id') or ''),
            'page_name': p['name'], 'instagram_fixed': True}


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] != 'show':
        print(__doc__)
        sys.exit(0 if len(sys.argv) > 1 and sys.argv[1] in ('-h', '--help') else 2)
    t = load(sys.argv[2])
    for pg in t['pages']:
        print(f"{pg.get('name', '?'):<22} use for: {', '.join(pg.get('use_for', [])) or '-'}"
              f"{'' if pg.get('instagram_user_id') else '   (no Instagram account)'}")
    print('\n'.join(problems(t)) or f"{len(t['pages'])} pages, no problems")
