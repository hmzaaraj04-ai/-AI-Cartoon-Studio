#!/usr/bin/env python3
"""links.py - the links table: picks the right landing page per ad, adds UTM tags per platform and ad, and checks
every final link answers 200 before anything is uploaded.

Changelog
  2026-11-11  Optional "type" per link (listicle / advertorial / product page / offer page): the destination in
              the ad set name (naming.py).
  2026-11-11  First version (link routing, UTMs per platform/ad, 200 check).

links.json:
  {"utm": {"utm_source": "{platform}", "utm_medium": "paid", "utm_campaign": "{batch}",
           "utm_content": "{ad}", "utm_term": "{copy}"},              <- optional; this is the default
   "links": {"bottle":  {"url": "https://loopa.example/products/loopa", "angles": ["*"], "language": "en"},
             "offer":   {"url": "https://loopa.example/pages/offer", "angles": ["offer"], "language": "en"},
             "bottle-de": {"url": "https://loopa.example/de/products/loopa", "angles": ["*"], "language": "de"}}}
  A link may also carry "product": "<name>" when you sell several products, and "type": listicle / advertorial /
  product page / offer page (shown as the destination in the ad set name; without it: PDP or the link's path).

Routing, per ad: link_key wins; else a direct link; else the ONE link whose angles include the ad's angle (exact
angle beats "*"), whose language matches and whose product matches. No match or two equal matches = refused
(never a guess). A link whose language differs from the ad's language is always refused.
UTMs never overwrite a parameter the link already has (a creator code stays as it is).

Usage: python3 links.py check links.json      (200 check of every link in the table)
"""
import json
import os
import re
import sys
import urllib.parse

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import http_client as H  # noqa: E402

DEFAULT_UTM = {'utm_source': '{platform}', 'utm_medium': 'paid', 'utm_campaign': '{batch}', 'utm_content': '{ad}',
               'utm_term': '{copy}'}


def load(path: str) -> dict:
    if not path or not os.path.exists(path):
        return {'utm': dict(DEFAULT_UTM), 'links': {}, '_path': ''}
    with open(path, encoding='utf-8') as fh:
        data = json.load(fh)
    return {'utm': data.get('utm') or dict(DEFAULT_UTM), 'links': data.get('links', {}), '_path': path}


def slug(text: str) -> str:
    return re.sub(r'[^A-Za-z0-9._-]+', '-', text).strip('-')[:90]


def route(row: dict, table: dict) -> tuple:
    """(link_key or '', base url) for one ad, or raises ValueError with the reason."""
    links = table['links']
    if row['link_key']:
        if row['link_key'] not in links:
            raise ValueError(f"link_key {row['link_key']!r} is not in links.json (have: {', '.join(links) or 'none'})")
        entry = links[row['link_key']]
        lang = entry.get('language', '')
        if row['language'] and lang and lang != row['language']:
            raise ValueError(f"link {row['link_key']!r} is a {lang} page, the ad is {row['language']}")
        return row['link_key'], entry['url']
    if row['link']:
        return '', row['link']
    scored = []
    for key, entry in links.items():
        angles = entry.get('angles') or ['*']
        if row['angle'] not in angles and '*' not in angles:
            continue
        if row['language'] and entry.get('language') and entry['language'] != row['language']:
            continue
        if row['product'] and entry.get('product') and entry['product'] != row['product']:
            continue
        scored.append((2 if row['angle'] in angles else 1, key))
    if not scored:
        raise ValueError(f"no link in links.json for angle {row['angle']!r} language {row['language'] or '-'}: "
                         'add one, or set link_key on the row')
    best = max(s for s, _ in scored)
    top = [k for s, k in scored if s == best]
    if len(top) > 1:
        raise ValueError(f'two links fit equally ({", ".join(top)}): set link_key on the row')
    return top[0], links[top[0]]['url']


def with_utms(url: str, utm: dict, values: dict) -> str:
    """Adds the UTM tags to the url. Keeps every parameter that is already there. Leaves {{macros}} readable."""
    parts = urllib.parse.urlsplit(url)
    names = {p.split('=', 1)[0] for p in parts.query.split('&') if p}
    add = []
    for key, template in utm.items():
        if key in names or not template:
            continue
        for name, value in values.items():
            # only our own {placeholders}; platform macros like {{ad.id}} pass through untouched
            template = template.replace('{' + name + '}', value)
        add.append(f"{key}={urllib.parse.quote(template, safe='{}._-')}")
    query = '&'.join(([parts.query] if parts.query else []) + add)
    return urllib.parse.urlunsplit(parts._replace(query=query))


def check_urls(urls: list) -> list:
    """Every url must answer 200 (after redirects) on the same host. Returns problem lines."""
    bad = []
    for url in sorted(set(urls)):
        try:
            status, final = H.fetch_status(url)
        except Exception as e:  # noqa: BLE001 - any network problem is a failed check
            bad.append(f'link check failed: {url} -> {H.scrub(str(e))[:200]}')
            continue
        host, final_host = urllib.parse.urlsplit(url).netloc, urllib.parse.urlsplit(final).netloc
        if status != 200:
            bad.append(f'link answers {status}, not 200: {url}')
        elif final_host and final_host != host:
            bad.append(f'link redirects to another site ({final_host}): {url}')
    return bad


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] != 'check':
        print(__doc__)
        sys.exit(0 if len(sys.argv) > 1 and sys.argv[1] in ('-h', '--help') else 2)
    t = load(sys.argv[2])
    problems = check_urls([e['url'] for e in t['links'].values()])
    print('\n'.join(problems) or f"all {len(t['links'])} links answer 200")
    sys.exit(1 if problems else 0)
