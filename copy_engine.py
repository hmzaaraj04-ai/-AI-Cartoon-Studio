#!/usr/bin/env python3
"""copy_engine.py - the copy gate. Claude writes headline + primary text variants per angle into copy_presets.json
(always as drafts, "approved": false). You read the sheet, say which ones are good, and only approved variants can
ever reach an ad. It checks every variant against every platform's character limits (never cuts a line for you),
gives each ad exactly ONE text + ONE headline, and rotates the approved variants across ads, so no two ads in a row
carry the same line and the least-used line goes out first.

Changelog
  2026-11-11  First version (approval gate, per-platform limits, rotation by least use, frozen assignments).

copy_presets.json:
  {"brand": "Loopa",
   "variants": [
     {"id": "forgetful-1", "angle": "forgetful", "language": "en", "approved": false,
      "headline": "The bottle that reminds you",          <- Meta, Google headline (Google max 40)
      "short_headline": "It glows when you forget",        <- Snapchat (max 34) when headline is longer
      "primary_text": "I used to blame my 3 pm slump ...", <- Meta primary text
      "short_text": "It glows when it's time to sip.",     <- TikTok ad text (max 100), Google long headline/description
      "long_headline": "The smart bottle that glows when you forget to drink",   <- Google (max 90)
      "description": "Free shipping over 50 USD",          <- Meta description, Google description (max 90)
      "source": "AVATARS.md quote 4"}]}                    <- where the line came from (customer words, winner ad)

Usage
  python3 copy_engine.py sheet   copy_presets.json [--platforms meta,tiktok,...]   every variant, fit per platform
  python3 copy_engine.py approve copy_presets.json <id> [<id> ...]                 only after the user said yes
  python3 copy_engine.py unapprove copy_presets.json <id> [<id> ...]
"""
import json
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

TEXT_KEYS = ('headline', 'short_headline', 'primary_text', 'short_text', 'long_headline', 'description')


def load(path: str) -> dict:
    if not path or not os.path.exists(path):
        return {'variants': [], '_path': path or ''}
    with open(path, encoding='utf-8') as fh:
        data = json.load(fh)
    data['_path'] = path
    return data


def save(data: dict):
    out = {k: v for k, v in data.items() if not k.startswith('_path')}
    tmp = data['_path'] + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
    os.replace(tmp, data['_path'])


def preset_problems(data: dict) -> list:
    bad, seen = [], set()
    for v in data.get('variants', []):
        vid = v.get('id', '')
        if not vid:
            bad.append(f'copy_presets: a variant has no id ({str(v)[:60]})')
        elif vid in seen:
            bad.append(f'copy_presets: id {vid!r} used twice')
        seen.add(vid)
        if not v.get('angle'):
            bad.append(f'copy_presets: {vid} has no angle')
        if not isinstance(v.get('approved'), bool):
            bad.append(f'copy_presets: {vid} needs "approved": true or false')
        for key in TEXT_KEYS:
            if '\n' in str(v.get(key, '')) and key not in ('primary_text',):
                bad.append(f'copy_presets: {vid} {key} has a line break (one line only)')
    return bad


def fit(variant: dict, copy_fields: dict) -> tuple:
    """Maps one variant onto one platform's copy fields. Returns (fields, problems, warnings). Never cuts text."""
    out, bad, warn = {}, [], []
    for field, rule in copy_fields.items():
        tried = [(src, str(variant.get(src) or '').strip()) for src in rule['from']]
        tried = [(s, t) for s, t in tried if t]
        limit = rule.get('max')
        good = next(((s, t) for s, t in tried if not limit or len(t) <= limit), None)
        if good:
            out[field] = good[1]
            soft = rule.get('warn')
            if soft and len(good[1]) > soft:
                warn.append(f'{field} is {len(good[1])} characters; over {soft} may be cut on phones')
        elif rule.get('required'):
            if tried:
                s, t = max(tried, key=lambda x: len(x[1]))
                bad.append(f"{field} too long: {s} is {len(t)} characters, max {limit} "
                           f"(write a shorter {' or '.join(rule['from'])})")
            else:
                bad.append(f"needs {' or '.join(rule['from'])} for {field}")
        else:
            out[field] = ''
    return out, bad, warn


def find_inline(data: dict, row: dict):
    """The approved variant whose headline/primary text equal the row's inline copy, word for word."""
    for v in data.get('variants', []):
        if not v.get('approved'):
            continue
        same_h = not row['headline'] or row['headline'] in (v.get('headline'), v.get('short_headline'))
        same_t = not row['primary_text'] or row['primary_text'] in (v.get('primary_text'), v.get('short_text'))
        if same_h and same_t:
            return v
    return None


def assign(rows: list, data: dict, usage: dict, frozen: dict) -> tuple:
    """{ad_name: variant} for every row, plus problems. frozen = assignments kept from the last plan (an ad never
    changes its copy once planned unless that variant lost its approval). New ads get the least-used approved
    variant of their angle + language; ties go to the order in the file."""
    by_id = {v['id']: v for v in data.get('variants', []) if v.get('id')}
    counts = {vid: len(set(usage.get(vid, []))) for vid in by_id}
    picked, bad = {}, []
    for row in rows:
        name = row['ad_name']
        if row['copy']:
            v = by_id.get(row['copy'])
            if not v:
                bad.append(f"{name}: copy id {row['copy']!r} is not in copy_presets.json")
            elif not v.get('approved'):
                bad.append(f"{name}: copy {row['copy']!r} is a draft (approved: false) - get the user's yes first")
            else:
                picked[name] = v
            continue
        if row['headline'] or row['primary_text']:
            v = find_inline(data, row)
            if v:
                picked[name] = v
            else:
                bad.append(f'{name}: inline copy is not an approved preset, word for word - add it to '
                           'copy_presets.json as a draft and get the yes, or use an angle')
            continue
        keep = by_id.get(frozen.get(name, ''))
        if keep and keep.get('approved') and keep.get('angle') == row['angle'] \
                and (not row['language'] or keep.get('language', row['language']) == row['language']):
            picked[name] = keep
            counts[keep['id']] = counts.get(keep['id'], 0) + 1
            continue
        pool = [v for v in by_id.values() if v.get('angle') == row['angle']
                and (not row['language'] or v.get('language', row['language']) == row['language'])]
        approved = [v for v in pool if v.get('approved')]
        if not approved:
            why = f'{len(pool)} drafts waiting for approval' if pool else 'no variants written yet'
            bad.append(f"{name}: no approved copy for angle {row['angle']!r} language {row['language'] or '-'} ({why})")
            continue
        order = {v['id']: i for i, v in enumerate(by_id.values())}
        v = min(approved, key=lambda x: (counts.get(x['id'], 0), order[x['id']]))
        counts[v['id']] = counts.get(v['id'], 0) + 1
        picked[name] = v
    return picked, bad


def usage_path(presets_path: str) -> str:
    return os.path.splitext(presets_path)[0] + '.usage.json' if presets_path else ''


def load_usage(presets_path: str) -> dict:
    p = usage_path(presets_path)
    if p and os.path.exists(p):
        with open(p) as fh:
            return json.load(fh)
    return {}


def record_use(presets_path: str, variant_id: str, key: str, dry: bool):
    """Counted once per batch + ad, however many platforms or re-runs (kept outside the plan fingerprint)."""
    p = usage_path(presets_path)
    if dry or not p or not variant_id:
        return
    use = load_usage(presets_path)
    if key not in use.setdefault(variant_id, []):
        use[variant_id].append(key)
        with open(p + '.tmp', 'w') as fh:
            json.dump(use, fh, indent=1, ensure_ascii=False)
        os.replace(p + '.tmp', p)


def cmd_sheet(data: dict, platforms: list) -> int:
    import adapters
    bad = preset_problems(data)
    for line in bad:
        print(line)
    for v in data.get('variants', []):
        state = 'APPROVED' if v.get('approved') else 'draft   '
        print(f"\n{state} {v.get('id')}  angle={v.get('angle')}  language={v.get('language', '-')}")
        for key in TEXT_KEYS:
            if v.get(key):
                print(f'   {key:<15} ({len(v[key]):>3}) {v[key][:150]}')
        for p in platforms:
            _, problems, warns = fit(v, adapters.ALL[p].copy_fields)
            print(f"   {p:<9} {'fits' if not problems else 'NO: ' + '; '.join(problems)}"
                  + (f"  (note: {'; '.join(warns)})" if warns else ''))
    n = sum(1 for v in data.get('variants', []) if v.get('approved'))
    print(f"\n{len(data.get('variants', []))} variants, {n} approved. Only approved variants can be uploaded.")
    return 1 if bad else 0


def cmd_approve(data: dict, ids: list, value: bool) -> int:
    known = {v['id']: v for v in data.get('variants', [])}
    missing = [i for i in ids if i not in known]
    if missing:
        print(f'not in the file: {missing} - nothing changed')
        return 1
    for i in ids:
        known[i]['approved'] = value
    save(data)
    print(f"{'approved' if value else 'back to draft'}: {', '.join(ids)}")
    return 0


def main(argv: list) -> int:
    if len(argv) < 2 or argv[0] in ('-h', '--help'):
        print(__doc__)
        return 0 if argv[:1] in (['-h'], ['--help']) else 2
    cmd, data = argv[0], load(argv[1])
    if not data['_path'] or not os.path.exists(data['_path']):
        print(f'{argv[1]} not found')
        return 1
    if cmd == 'sheet':
        import adapters
        plats = argv[argv.index('--platforms') + 1].split(',') if '--platforms' in argv else list(adapters.ALL)
        return cmd_sheet(data, plats)
    if cmd in ('approve', 'unapprove'):
        return cmd_approve(data, argv[2:], cmd == 'approve')
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
