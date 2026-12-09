"""Writes docs/index.html from site.html: the site's one page, self-contained (data, script and typefaces inside it).
The page is the forecast of the Primary Model and the two rules about the economy (forecast.py), its record, and the
history of the call. What the page says in so many words is checked against the forecast before it is written.

    python make_site.py
"""
import base64, json, os, shutil, sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import site_address as A                                                    # noqa: E402  the address, by the repository's name now

SITE_NAME = 'Misery and Momentum'           # the site's name since December 2026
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
    assert (fr['pre_call'], fr['n'], fr['missed']['pre_call']) == (17, 19, [1956, 2024]) and (fr['call'], fr['missed']['call']) == (18, [1956]), \
        'the page says the call at the time named the winner 17 times of 19, missing 1956 and 2024, and 18 of 19 on the whole years revised'
    by = {r['year']: r for r in fc['rows']}
    assert by[1956]['pm'] and not by[1956]['rules'] and by[1956]['won'], 'the page says the miss in 1956 came from the rules going against Eisenhower, who won'
    assert 1956 not in res['lichtman']['office']['misses'] and 1956 not in res['primary_model']['misses'], "the fine print says Lichtman's keys and the Primary Model both called 1956 right"
    assert 2024 in res['lichtman']['office']['misses'] and 2024 in res['primary_model']['misses'], "the fine print says Lichtman's keys and the Primary Model both missed 2024 too"
    # each call the whole year's figures turned over, with the figures before and after, for the record's note and the Forecast tab
    er = {r['year']: r for r in json.load(open(os.path.join(root, 'data', 'economy_rules.json')))['rows']}
    turned = [{'year': r['year'], 'pre': {k: er[r['year']]['pre'][k] for k in ('misery', 'growth')}, 'full': {k: er[r['year']][k] for k in ('misery', 'growth')},
               'changed': [k for k in ('misery', 'growth') if er[r['year']]['pre']['calls'][k] != er[r['year']]['calls'][k]]}
              for r in fc['rows'] if r['pre_call'] != r['call']]
    assert all(t['changed'] for t in turned), 'a call the whole year turned over has a rule that turned with it'
    assert fc['lesson']['from'] == 1960 and fc['lesson']['to'] == 2016 and fc['lesson']['n'] == 15
    assert fc['since'] == SINCE
    o = fc.get('official') or {}
    assert o.get('at') == '2028-11-01T16:00:00Z' and o.get('election_day') == '2028-11-07', 'the page says the official call is made at noon Eastern on November 1, 2028, a week before Election Day'
    assert [t['year'] for t in turned] == o.get('past', {}).get('flipped'), 'the record and the Forecast tab name the same years turned over'

    payload = {'fc': fc, 'history': history(index), 'turned': turned, 'built': built or datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}     # the page's "updated" time
    b64 = lambda name: base64.b64encode(open(os.path.join(root, 'fonts', name), 'rb').read()).decode()
    html = open(os.path.join(root, 'site.html')).read()
    for token, text in (('{{TITLE}}', SITE_NAME), ('{{SITE}}', A.SITE), ('{{CODE}}', A.CODE),
                        ('{{FONT_SANS}}', b64('overpass-latin-wght-normal.woff2'))):     # Overpass, the open highway-signage face
        assert token in html, token
        html = html.replace(token, text)
    assert '{{' not in html and '/*DATA*/null' in html
    html = html.replace('/*DATA*/null', json.dumps(payload, separators=(',', ':')))
    os.makedirs(os.path.join(docs, 'data'), exist_ok=True)
    open(os.path.join(docs, 'index.html'), 'w').write(html)
    og = os.path.join(root, 'brand', f'og-{A.REPO}.png')             # the share image, printed with the address it is served at
    if os.path.exists(og): shutil.copyfile(og, os.path.join(docs, 'og.png'))
    # the forecast and the figures behind it, to download
    shutil.copyfile(os.path.join(root, 'forecast_2028.json'), os.path.join(docs, 'data', 'forecast_2028.json'))
    for name in ('economy_rules.json', 'economy_rules_log.csv'):
        if os.path.exists(os.path.join(root, 'data', name)):
            shutil.copyfile(os.path.join(root, 'data', name), os.path.join(docs, 'data', name))
    print('docs/index.html', len(html), 'bytes;', len(payload['history']), 'runs with a call listed')
    return html


if __name__ == '__main__':
    main()
