"""Writes docs/index.html from site.html: the site's one page, self-contained (data, script and typefaces inside it).
The page is the forecast of the Primary Model and the two rules about the economy (forecast.py), its record, and the
history of the call. What the page says in so many words is checked against the forecast before it is written.

    python make_site.py
"""
import base64, json, os, shutil, sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

SITE_NAME = 'Misery and Momentum'           # the site's name since December 2026 (it was Fifty-Two Keys; the address is unchanged)
SINCE = '2026-12-08'                        # the first archived run with a call
PREFIXES = ('The forecast is now', 'The call', "The Primary Model's call", 'The chance that both rules')     # sentences about the call


def history(index):
    """The archived runs to list: each run with a call whose call, status, Primary Model or chance that both rules favor
    the party in power (to the point) differs from the run listed before it, oldest first. Runs before the call began
    are left out (they are in archive/index.json)."""
    out, last = [], None
    for h in index:
        if not h.get('call') and not h.get('call_status'): continue
        key = (h.get('call'), h.get('call_status'), h.get('pm'), None if h.get('both') is None else round(100 * h['both']), h.get('official'))
        if key == last: continue
        last = key
        said = h.get('call_changes')
        if said is None:                                  # a run archived before the call's own sentences were kept apart
            said = [c.replace('; the keys say how sure to be of it.', '.') for c in h.get('changes') or [] if c.startswith(PREFIXES)]
        out.append({'made': h['made'], 'file': h['file'], 'call': h.get('call'), 'call_status': h.get('call_status'), 'pm': h.get('pm'), 'both': h.get('both'),
                    'official': h.get('official'), 'call_changes': said})
    return out


def main(root=HERE, docs=None, built=None):
    docs = docs or os.path.join(root, 'docs')
    fc = json.load(open(os.path.join(root, 'forecast_2028.json')))
    res = json.load(open(os.path.join(root, 'results.json')))
    index_path = os.path.join(root, 'archive', 'index.json')
    index = json.load(open(index_path)) if os.path.exists(index_path) else []

    # what the page says in so many words, checked against the figures
    fr = fc['record']
    assert (fr['call'], fr['n'], fr['missed']['call']) == (18, 19, [1956]), 'the page says the call named the winner 18 times of 19, missing 1956'
    assert (fr['published']['call'], fr['published']['n']) == (8, 8) and fr['pre_call'] == 17 and fr['missed']['pre_call'] == [1956, 2024], \
        'the page says 8 of 8 since 1996, and 17 of 19 on the figures out by Election Day, when 2024 is missed too'
    by = {r['year']: r for r in fc['rows']}
    assert by[1956]['pm'] and not by[1956]['rules'] and by[1956]['won'], 'the page says the one miss, 1956, came from the rules going against Eisenhower, who won'
    assert 1956 not in res['lichtman']['office']['misses'] and 1956 not in res['primary_model']['misses'], "the fine print says Lichtman's keys and the Primary Model both called 1956 right"
    r24 = next(r for r in (json.load(open(os.path.join(root, 'data', 'economy_rules.json')))['rows']) if r['year'] == 2024)
    assert r24['pre']['growth'] == [1.9, 2.1] and r24['pre']['calls']['growth'] and not r24['calls']['growth'], 'the page says 2024 growth read 2.1% against 1.9% on the figures out by Election Day'
    assert fc['lesson']['from'] == 1960 and fc['lesson']['to'] == 2016 and fc['lesson']['n'] == 15
    assert fc['since'] == SINCE
    o = fc.get('official') or {}
    assert o.get('at') == '2028-11-01T16:00:00Z' and o.get('election_day') == '2028-11-07', 'the page says the official call is made at noon Eastern on November 1, 2028, a week before Election Day'
    assert 2024 in o.get('past', {}).get('flipped', []), 'the page gives 2024 as the year the call on Election Day figures was turned over'

    payload = {'fc': fc, 'history': history(index), 'built': built or datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}     # the page's "updated" time
    b64 = lambda name: base64.b64encode(open(os.path.join(root, 'fonts', name), 'rb').read()).decode()
    html = open(os.path.join(root, 'site.html')).read()
    for token, text in (('{{TITLE}}', SITE_NAME), ('{{FONT_SANS}}', b64('overpass-latin-wght-normal.woff2'))):     # Overpass, the open highway-signage face
        assert token in html, token
        html = html.replace(token, text)
    assert '{{' not in html and '/*DATA*/null' in html
    html = html.replace('/*DATA*/null', json.dumps(payload, separators=(',', ':')))
    os.makedirs(os.path.join(docs, 'data'), exist_ok=True)
    open(os.path.join(docs, 'index.html'), 'w').write(html)
    # the forecast and the figures behind it, to download
    shutil.copyfile(os.path.join(root, 'forecast_2028.json'), os.path.join(docs, 'data', 'forecast_2028.json'))
    for name in ('economy_rules.json', 'economy_rules_log.csv'):
        if os.path.exists(os.path.join(root, 'data', name)):
            shutil.copyfile(os.path.join(root, 'data', name), os.path.join(docs, 'data', name))
    print('docs/index.html', len(html), 'bytes;', len(payload['history']), 'runs with a call listed')
    return html


if __name__ == '__main__':
    main()
