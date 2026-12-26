#!/usr/bin/env python3
"""uploader.py - Auto Ads Uploader: one batch file -> a plan table per platform -> uploaded creatives -> PAUSED ads
with every automatic "enhancement" off -> a read-back that prints exactly what each platform created -> and, only
after your yes, a launch that switches them on and reads back NOT ON: none.

Changelog
  2026-11-11  Names per angle (naming.py, ad_names.json), page per ad (pages.json, --pages), Meta offline events
              (META_OFFLINE_DATASET_ID); the plan fingerprint covers pages.json.
  2026-11-11  TikTok, Google Ads and AppLovin adapters; plan (copy rotation, link routing, UTMs, 200 check) and
              launch (switch on + NOT ON read-back); copy only from approved presets.
  2026-11-09  First version for agentchad.io (free Auto Ads Uploader).

Usage
  python3 uploader.py channels
  python3 uploader.py plan     <batch> [--channel meta,tiktok,...] [--target meta=<id> ...] [--no-link-check]
  python3 uploader.py check    <batch> --channel <platform>
  python3 uploader.py upload   <batch> --channel <platform>|all [--target <id>] [--dry-run] [--limit N] [--fix]
  python3 uploader.py readback <batch> --channel <platform>|all
  python3 uploader.py launch   <batch> --channel <platform>|all [--yes] [--include-campaign] [--start-midnight]
  Options for all: --presets copy_presets.json  --links links.json  --pages pages.json  (default: next to the batch)

  plan       offline checks + approved copy per ad (rotated) + the right link per ad with UTMs + 200 check of every
             link -> prints the table of every ad per platform and saves <batch>.plan.json. Show it to the user.
  check      offline only, one platform: columns, files, copy fit, links. No account needed.
  upload     needs a fresh plan (same batch, presets and links as when the table was shown). Preflight on the parent
             -> upload media -> create ads PAUSED -> read back. Re-running is safe: never duplicates.
  readback   reads every ad back and compares it with the plan, every switched-off option included.
  launch     without --yes: shows what it would switch on. With --yes (only after the user said yes): read-back must
             be clean, then parents + ads ON, read back, prints NOT ON: none when everything is really on.
  --dry-run  no network, no credentials: prints every call it would make.
  --validate (Google only) Google checks every ad without creating it (media assets are uploaded and reused).
  --fix      if the parent has an automatic option on (placements, smart creative...), switch it off on that parent.
"""
import argparse
import json
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adapters  # noqa: E402
import batch as B  # noqa: E402
import copy_engine as C  # noqa: E402
import http_client as H  # noqa: E402
import links as L  # noqa: E402
import naming as N  # noqa: E402
import pages as PG  # noqa: E402
import planner as P  # noqa: E402


def state_path(batch_path: str, channel: str) -> str:
    return os.path.splitext(batch_path)[0] + f'.{channel}.state.json'


def load_state(path: str) -> dict:
    if os.path.exists(path):
        with open(path) as fh:
            return json.load(fh)
    return {'media': {}, 'ads': {}, 'errors': {}}


def save_state(path: str, state: dict, dry: bool):
    if dry:
        return
    tmp = path + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(state, fh, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def connect_once(adapter):
    if not adapter.dry and not getattr(adapter, 'connected', False):
        adapter.connect()
        adapter.connected = True


def side_paths(args) -> tuple:
    presets = args.presets or P.default_side_file(args.batch, 'copy_presets.json')
    table = args.links or P.default_side_file(args.batch, 'links.json')
    pages = args.pages or P.default_side_file(args.batch, 'pages.json')
    return presets, table, pages


def channel_list(args) -> list:
    if not args.channel or args.channel == 'all':
        return []
    return [c.strip().lower() for c in args.channel.split(',') if c.strip()]


def target_map(args) -> dict:
    out = {}
    for t in args.target or []:
        if '=' in t:
            k, v = t.split('=', 1)
            out[k.strip().lower()] = v.strip()
    return out


def resolve(args, channels: list, out: dict = None) -> tuple:
    """(entries, problems, warnings, fingerprint) for the batch, built in memory. out['names'] = naming state."""
    presets_path, links_path, pages_path = side_paths(args)
    rows = B.load(args.batch)
    entries, bad, warn = P.build(args.batch, rows, C.load(presets_path), L.load(links_path), channels, target_map(args),
                                 PG.load(pages_path), B.load_naming(args.batch), out)
    for p in sorted({e['platform'] for e in entries}):
        ad = adapters.get(p, True)
        bad += [f"{e['ad_name']} [{p}]: {x}" for e in entries if e['platform'] == p for x in ad.check_row(e)]
    return entries, bad, warn, P.fingerprint([args.batch, presets_path, links_path, pages_path])


def cmd_plan(args) -> int:
    chans = channel_list(args)
    if chans:
        # planning one platform keeps every platform that is already in the plan
        chans = list(dict.fromkeys(chans + P.planned_platforms(args.batch)))
    names = {}
    entries, bad, warn, fp = resolve(args, chans, names)
    if not bad and not args.no_link_check:
        bad += L.check_urls([e['link'] for e in entries])
    for line in warn:
        print('note:', line)
    if bad:
        print('\n'.join(bad) + f'\n\n{len(bad)} problems - no plan saved, nothing sent. Fix them and run plan again.')
        return 1
    P.print_table(entries)
    path = P.save(args.batch, entries, fp, not args.no_link_check)
    # names are written only with a saved plan: from now on these ads keep these names
    if names.get('names') is not None:
        N.save_state(N.state_path(args.batch), names['names'])
    print(f"\nplan saved: {os.path.basename(path)}  links: {'all answer 200' if not args.no_link_check else 'NOT checked'}")
    print('Show this table to the user. Nothing is uploaded until they say yes.')
    return 0


def planned(args, channel: str, dry: bool) -> tuple:
    """Entries of one platform from the saved plan (real upload) or built in memory (dry run). (entries, problems)"""
    if dry:
        entries, bad, warn, _ = resolve(args, [channel])
        return [e for e in entries if e['platform'] == channel], bad
    saved = P.load_saved(args.batch)
    if not saved:
        return [], ['no plan yet: run plan, show the table to the user, then upload']
    if saved['fingerprint'] != P.fingerprint(list((args.batch,) + side_paths(args))):
        return [], ['the batch, copy_presets.json, links.json or pages.json changed since the plan: run plan again '
                    'and show the table']
    if not saved.get('links_checked') and not args.unchecked_links_ok:
        return [], ['the plan was made with --no-link-check: run plan with the link check (or --unchecked-links-ok)']
    entries = [e for e in saved['entries'] if e['platform'] == channel]
    ad = adapters.get(channel, True)
    bad = B.batch_problems(B.load(args.batch))
    bad += [f"{e['ad_name']} [{channel}]: {x}" for e in entries for x in ad.check_row(e)]
    return entries, bad


def fill_targets(entries: list, default: str) -> set:
    for e in entries:
        e['target'] = e.get('target') or default or ''
    return {e['target'] for e in entries}


def build_one(adapter, row: dict, state: dict, sp: str, presets_path: str, batch_name: str) -> str:
    media_key = f"{row['file']}|{row['kind']}|{row.get('end_card', '')}"
    if media_key not in state['media']:
        state['media'][media_key] = adapter.upload_media(row)
        save_state(sp, state, adapter.dry)
        print(f"  uploaded {os.path.basename(row['file'])}", flush=True)
    ad_id = adapter.create_ad(row, state['media'][media_key], row['target'])
    if ad_id == 'VALIDATED':
        return ad_id
    state['ads'][row['ad_name']] = {'id': ad_id, 'target': row['target'], 'media': media_key, 'copy': row['copy']}
    state['errors'].pop(row['ad_name'], None)
    save_state(sp, state, adapter.dry)
    C.record_use(presets_path, row['copy'], f"{batch_name}|{row['ad_name']}", adapter.dry)
    return ad_id


def cmd_upload(args, channel: str) -> int:
    adapter = adapters.get(channel, args.dry_run)
    if args.validate:
        if channel != 'google':
            print(f'--validate is a Google Ads feature (Google checks each ad without creating it); not on {channel}')
            return 1
        adapter.validate_only = True
    entries, bad = planned(args, channel, adapter.dry)
    if not bad and not entries:
        bad = [f'no ads for {channel} in this batch (check the platforms column)']
    targets = fill_targets(entries, args.target_single)
    if '' in targets:
        bad.append(f'give the {adapter.target_label} with --target (or target_{channel} on the rows / in the plan)')
    if bad:
        print('\n'.join(bad) + '\nnothing was uploaded.')
        return 1
    connect_once(adapter)
    bad = [p for t in sorted(targets) for p in adapter.preflight(t, fix=args.fix)]
    if bad:
        print('\n'.join(bad) + '\nnothing was uploaded.')
        return 1
    sp = state_path(args.batch, channel)
    state = load_state(sp)
    new = [e for e in entries if e['ad_name'] not in state['ads']]
    todo = new[:args.limit]
    print(f'{channel}: {len(entries) - len(new)} already built, building {len(todo)} (all PAUSED)')
    failed, batch_name = 0, os.path.splitext(os.path.basename(args.batch))[0]
    for i, row in enumerate(todo, start=1):
        try:
            ad_id = build_one(adapter, row, state, sp, side_paths(args)[0], batch_name)
            print(f"{i}/{len(todo)} ad {row['ad_name']} -> {ad_id}", flush=True)
        except (H.ApiError, OSError, KeyError, ValueError) as e:
            # one bad file never stops the batch (except on platforms that lock the account after many errors)
            failed += 1
            state['errors'][row['ad_name']] = H.scrub(str(e))[:500]
            save_state(sp, state, adapter.dry)
            print(f"{i}/{len(todo)} FAILED {row['ad_name']}: {H.scrub(str(e))[:500]}", flush=True)
            if adapter.stop_on_error:
                print(f'{channel} locks accounts after many errors: stopped at the first one. Fix it, run again.')
                break
    if adapter.dry or args.validate:
        what = 'Google checked every ad; none was created (media assets were saved for the real run)' if args.validate \
            else 'nothing was sent. Read-back runs on a real upload'
        print(f'\n[{"validate" if args.validate else "dry-run"}] {channel}: {what}.')
        return 1 if failed else 0
    print(f'\nbuilt {len(todo) - failed}, failed {failed}. Reading back what was built:\n')
    if len(new) > len(todo):
        print(f'({len(new) - len(todo)} ads not built in this run because of --limit: run upload again for the rest)\n')
    built = {e['ad_name'] for e in entries} & set(state['ads'])
    code = cmd_readback(args, channel, [e for e in entries if e['ad_name'] in built])
    return max(code, 1 if failed else 0)


def cmd_readback(args, channel: str, entries: list = None, ignore: tuple = ()) -> int:
    adapter = adapters.get(channel, args.dry_run)
    if adapter.dry:
        print('[dry-run] readback needs the live API: run it without --dry-run after a real upload')
        return 0
    if entries is None:
        entries = [e for e in P.load_saved(args.batch).get('entries', []) if e['platform'] == channel]
    if not entries:
        print(f'{channel}: no ads for this platform in the plan - run plan with --channel {channel}')
        return 1
    state = load_state(state_path(args.batch, channel))
    connect_once(adapter)
    problems = 0
    for row in entries:
        entry = state['ads'].get(row['ad_name'])
        if not entry:
            problems += 1
            print(f"MISSING  {row['ad_name']}  {state['errors'].get(row['ad_name'], '(not built yet)')}")
            continue
        row = dict(row, target=entry['target'])
        fields, bad = adapter.read_back(entry['id'], row, state['media'][entry['media']])
        bad = [b for b in bad if b not in ignore]
        if entry.get('launched') and 'status' not in ignore:
            # switched on by launch: from then on the read-back expects the platform's ON status
            bad = [b for b in bad if b != 'status'] + (['status'] if fields.get('status') != adapter.on_status else [])
        problems += 1 if bad else 0
        print(f"{'ok ' if not bad else 'BAD'}  {row['ad_name']}  [{entry['id']}]" + (f"  differs: {', '.join(bad)}" if bad else ''))
        for k, v in fields.items():
            print(f'       {k:<14} {str(v)[:110]}')
    print(f'\n{channel} ads: {len(entries)}  problems: {problems}')
    return 1 if problems else 0


def cmd_launch(args, channel: str) -> int:
    adapter = adapters.get(channel, args.dry_run)
    entries = [e for e in P.load_saved(args.batch).get('entries', []) if e['platform'] == channel]
    state = load_state(state_path(args.batch, channel))
    built = [(e, state['ads'][e['ad_name']]) for e in entries if e['ad_name'] in state['ads']]
    missing = [e['ad_name'] for e in entries if e['ad_name'] not in state['ads']]
    if not entries:
        print(f'{channel}: no ads for this platform in the plan - run plan with --channel {channel}')
        return 1
    if adapter.dry or not built:
        print(f'{channel}: {len(built)} built ads would be switched on' + (f', not built yet: {missing}' if missing else ''))
        return 0 if adapter.dry else 1
    parents = sorted({s['target'] for _, s in built})
    if not args.yes:
        print(f"{channel}: would switch ON {len(built)} ads and their {adapter.target_label}(s) {', '.join(parents)}"
              + (' and the campaign' if args.include_campaign else '') + '.\nAsk the user; after their yes run with --yes.')
        return 1
    if missing:
        print(f'{channel}: not built yet: {missing}. Upload them first (or remove them from the batch).')
        return 1
    # an ad already switched on in an earlier launch is fine here: only its status may differ from the plan
    if cmd_readback(args, channel, entries, ignore=('status',)):
        print('read-back found problems: nothing was switched on')
        return 1
    connect_once(adapter)
    for _, s in built:
        if hasattr(adapter, 'remember_parent'):
            adapter.remember_parent(s['id'], s['target'])
    for parent in parents:
        if args.start_midnight:
            print(adapter.start_at_midnight(parent))
        adapter.switch_on('parent', parent)
    sp = state_path(args.batch, channel)
    for _, s in built:
        adapter.switch_on('ad', s['id'])
        s['launched'] = True
    save_state(sp, state, adapter.dry)
    off, campaigns = [], {}
    for e, s in built:
        live = adapter.live_state(s['id'], s['target'])
        campaigns.setdefault(live.get('campaign_id'), (live, s))
        print(f"  {e['ad_name']:<34} ad {live['ad']:<12} parent {live['parent']:<12} campaign {live.get('campaign')}")
        off += [e['ad_name']] * (not live['ad_on']) + [f"{adapter.target_label} {s['target']}"] * (not live['parent_on'])
    for cid, (live, s) in campaigns.items():
        on = live.get('campaign_on')
        if not on and args.include_campaign and cid:
            adapter.switch_on('campaign', cid)
            live = adapter.live_state(s['id'], s['target'])
            on = live.get('campaign_on')
        if not on:
            off.append(f"campaign {cid} ({live.get('campaign')}) - switch it on by hand or run again with --include-campaign")
    off = list(dict.fromkeys(off))
    print(f"\n{channel} NOT ON: {'none' if not off else off}")
    return 1 if off else 0


def cmd_channels() -> int:
    for name, cls in adapters.ALL.items():
        print(f"{name:<9} needs: {', '.join(cls.env_vars)}   parent: {cls.target_label}")
    return 0


def parse(argv: list):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('command', choices=('channels', 'plan', 'check', 'upload', 'readback', 'launch'))
    p.add_argument('batch', nargs='?')
    p.add_argument('--channel')
    p.add_argument('--target', action='append', default=[])
    p.add_argument('--presets')
    p.add_argument('--links')
    p.add_argument('--pages')
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--limit', type=int, default=None)
    p.add_argument('--fix', '--fix-placements', dest='fix', action='store_true')
    p.add_argument('--no-link-check', action='store_true')
    p.add_argument('--unchecked-links-ok', action='store_true')
    p.add_argument('--yes', action='store_true')
    p.add_argument('--include-campaign', action='store_true')
    p.add_argument('--start-midnight', action='store_true')
    p.add_argument('--validate', action='store_true')
    args = p.parse_args(argv)
    if args.command != 'channels' and not args.batch:
        p.error('give a batch file')
    if args.command in ('check', 'upload', 'readback', 'launch') and not args.channel:
        p.error('give --channel')
    plain = [t for t in args.target if '=' not in t]
    args.target = [t for t in args.target if '=' in t]
    args.target_single = plain[0] if plain else ''
    return args


def platforms_for(args) -> list:
    chans = channel_list(args)
    if chans:
        for c in chans:
            adapters.get(c, True)
        return chans
    saved = P.load_saved(args.batch)
    return [p for p in adapters.ALL if any(e['platform'] == p for e in saved.get('entries', []))]


def main(argv: list) -> int:
    args = parse(argv)
    if args.command == 'channels':
        return cmd_channels()
    for cls in adapters.ALL.values():
        H.SECRET_ENV_VARS.update(cls.secret_env_vars)
    for c in channel_list(args):
        adapters.get(c, True)
    if args.command == 'plan':
        return cmd_plan(args)
    if args.command == 'check':
        chan = channel_list(args)
        entries, bad, warn, _ = resolve(args, chan)
        for line in bad + ['note: ' + w for w in warn]:
            print(line)
        if bad:
            print(f'\n{len(bad)} problems - nothing was uploaded. Fix the batch and run check again.')
            return 1
        print(f"check ok: {len(entries)} ads for {', '.join(chan)}")
        return 0
    chans = platforms_for(args)
    if not chans:
        print('no platforms: run plan first, or give --channel')
        return 1
    fn = {'upload': cmd_upload, 'readback': cmd_readback, 'launch': cmd_launch}[args.command]
    return max(fn(args, c) for c in chans)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
