"""The forecast: the call for 2028, and how sure to be of it. Writes forecast_2028.json.

The call
    Helmut Norpoth's Primary Model and two rules about the economy (economy_rules.py), put together as on The Margin's
    Research tab: the party in power is favored only when the Primary Model favors its nominee and the economy passes both
    rules (the misery index has not risen in the election year, and real GDP per person grows faster than in the year
    before). Otherwise the challenger is.
    Until the Primary Model's call is in (Norpoth publishes it after the early primaries) the call is provisional and goes
    the way the economy points: to the party in power if both rules are more likely than not to end up in its favor,
    otherwise to the challenger. A call for the challenger that comes from the economy stands whatever the Primary Model
    says; a call for the party in power still needs the Primary Model. The rules are read from estimates until the official
    figures for the whole election year are in, so the call can change until Election Day.

How sure: the keys
    The fifty-two keys no longer make the forecast; their count says how far they agree with the call. The keys point the
    way their own rule points (more than half in favor of the party in power: it wins), and the share of keys on the called
    side, group by group, is read in ten-point bands, round numbers and not tuned:
        70% and up    high          the keys agree strongly
        60% to 70%    moderate
        50% to 60%    low           the keys agree, barely
        under 50%     disagree      the keys point the other way
    For 2028 the share is the run ahead's expected count (projection_2028.json), with the share of its runs in each band. The
    record beside each band is the call's record in past elections when the keys agreed that much (locked_index.csv).

Nothing here changes a key, a rule or the count. update.py runs this after the run ahead.

    python forecast.py
"""
import csv, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import economy_rules as ER                             # noqa: E402

OUT = os.path.join(HERE, 'forecast_2028.json')
PROJECTION = os.path.join(HERE, 'projection_2028.json')
SINCE = '2026-12-08'                                   # the day the call replaced the keys' count as the forecast
VERSION = '2026.12a'                                   # the version of this method; a change to the method changes it, new data do not
BANDS = [('disagree', 'The keys disagree', 0.0, 0.5), ('low', 'Low', 0.5, 0.6), ('moderate', 'Moderate', 0.6, 0.7), ('high', 'High', 0.7, 1.01)]
PARTY = {'D': 'Democrats', 'R': 'Republicans'}
OTHER = {'D': 'R', 'R': 'D'}


def agreement(index, in_power):
    """How far a count of keys (`index`: the share in favor of the party in power, group by group) agrees with a call
    (`in_power`: True if the call favors the party in power): the band key and the share of keys on the called side. The
    keys point the way their own rule does, so a count of exactly one half points against the party in power."""
    keys_say = index > 0.5
    share = index if in_power else 1 - index
    if keys_say != in_power: return 'disagree', round(share, 4)
    return next(k for k, _, lo, hi in BANDS[1:] if lo <= share < hi), round(share, 4)


def the_call(both, pm):
    """The call from the chance that both rules end up favoring the party in power (`both`, None while the figures are not
    in) and the Primary Model's call (`pm`: True, False, or None until it is in). Returns (favors the party in power,
    status, the reason in a word)."""
    if pm is False: return False, 'called', 'primary model'
    if both is None: return None, 'waiting', 'figures'
    both = both >= 0.5
    if pm is None: return both, 'provisional', 'economy'
    return both, 'called', 'both' if both else 'economy'


def past(together, index):
    """Each past election with the call, whether it was right, and how far the keys agreed with it."""
    out = []
    for x in together['rows']:
        if x['year'] not in index: continue
        band, share = agreement(index[x['year']], x['call'])
        out.append({'year': x['year'], 'party': x['party'], 'nominee': x['nominee'], 'other': x['other'], 'won': x['won'], 'most_votes': x['most_votes'],
                    'pm': x['pm'], 'rules': x['rules'], 'call': x['call'], 'pre_call': x['pre_call'], 'right': x['call'] == x['won'],
                    'favored': x['party'] if x['call'] else OTHER[x['party']], 'index': index[x['year']], 'agree': share, 'band': band})
    return out


def band_record(rows):
    return [{'key': k, 'label': lab, 'lo': lo, 'hi': min(hi, 1.0), 'n': sum(r['band'] == k for r in rows), 'right': sum(r['band'] == k and r['right'] for r in rows),
             'years': [r['year'] for r in rows if r['band'] == k], 'missed': [r['year'] for r in rows if r['band'] == k and not r['right']]} for k, lab, lo, hi in BANDS]


def confidence(pr, in_power):
    """How far the keys agree with the 2028 call: the run ahead's expected count read as a share on the called side, the
    count if every open key lands the way it leans, the middle half of the runs, and the share of runs in each band."""
    ix = pr['index']; obs = pr.get('observed')
    band, share = agreement(obs['index'] if obs else ix['mean'], in_power)
    _, likely = agreement(pr['likely']['index'], in_power)
    runs = {k: 0.0 for k, *_ in BANDS}
    for x, sh in pr.get('index_dist') or []:
        runs[agreement(x, in_power)[0]] += sh
    lo, hi = (ix['p25'], ix['p75']) if in_power else (1 - ix['p75'], 1 - ix['p25'])
    return {'band': band, 'label': dict((k, lab) for k, lab, *_ in BANDS)[band], 'share': share, 'likely': likely, 'observed': bool(obs),
            'p25': round(lo, 3), 'p75': round(hi, 3), 'runs': {k: round(v, 4) for k, v in runs.items()}, 'runs_n': pr.get('runs')}


def build(out=OUT, projection=PROJECTION, J=None):
    """The forecast as it stands, written to forecast_2028.json. None, and nothing written, without the rules' figures."""
    pr = json.load(open(projection)) if os.path.exists(projection) else None
    J = J if J is not None else ER.build(today=(pr or {}).get('date'))       # the day of the run, in the East, for the estimate's log
    if not J or not J.get('together'): return None
    T, nxt = J['together'], J['next']
    index = {int(r['year']): float(r['index']) for r in csv.DictReader(open(os.path.join(HERE, 'locked_index.csv')))}
    rows = past(T, index)
    assert len(rows) == T['record']['n'], 'every election the call covers has a count of keys'
    party = nxt.get('party')
    pm = ER.PRIMARY_MODEL_NEXT.get(nxt.get('year'))
    both = (nxt.get('combos') or {}).get('both') if nxt.get('status') in ('estimate', 'final') else None
    favors, status, why = the_call(both, pm)
    fc = {'year': nxt.get('year'), 'date': nxt.get('date'), 'as_of': (pr or {}).get('as_of'), 'day': (pr or {}).get('date'), 'version': VERSION, 'since': SINCE,
          'party_in_power': party, 'status': status, 'why': why, 'favors_party_in_power': favors,
          'call': None if favors is None else (party if favors else OTHER[party]), 'pm': pm, 'both': both,
          'economy': {k: nxt.get(k) for k in ('status', 'years', 'lean', 'chance', 'final', 'change', 'point', 'combos', 'misses', 'calibration', 'through',
                                               'survey', 'survey_page', 'ahead', 'final_by', 'population')},
          'confidence': confidence(pr, favors) if pr and favors is not None else None,
          'bands': band_record(rows), 'rows': rows,
          'record': {k: T['record'][k] for k in ('n', 'first', 'last', 'call', 'pm', 'rules', 'pre_call', 'missed', 'published', 'caught', 'split')},
          'keys_alone': {'right': sum((r['index'] > 0.5) == r['won'] for r in rows), 'n': len(rows), 'missed': [r['year'] for r in rows if (r['index'] > 0.5) != r['won']]},
          'lesson': J.get('lesson'), 'through': J.get('through'), 'never_published': J.get('never_published'),
          # each rule on its own, and the estimate of the next election each day it moved (for the page's economy section)
          'rules': {k: (J.get('record') or {}).get(k) for k in ('n', 'misery', 'growth', 'misses', 'pre')}, 'log': log_rows()}
    if out:
        tmp = out + '.tmp'; json.dump(fc, open(tmp, 'w'), indent=1); os.replace(tmp, out)
    return fc


def log_rows(path=ER.HISTORY, last=60):
    """The estimate of the next election on each day it moved (economy_rules.log), newest last; at most `last` lines."""
    if not os.path.exists(path): return []
    def read(k, v):
        if v in ('', None): return None
        if v in ('True', 'False'): return v == 'True'
        if k == 'year': return int(v)
        if k in ('misery_before', 'misery', 'growth_before', 'growth') or k.endswith('_chance'): return float(v)
        return v                                     # dates, the survey and the months the figures run through stay as written
    return [{k: read(k, v) for k, v in r.items()} for r in list(csv.DictReader(open(path)))[-last:]]


def summary(fc):
    """The headline of one forecast, for the archive and the history table."""
    if not fc: return {}
    c = fc.get('confidence') or {}
    return {'call': fc.get('call'), 'status': fc.get('status'), 'pm': fc.get('pm'), 'both': fc.get('both'), 'agree': c.get('share'), 'band': c.get('band')}


def main():
    fc = build()
    if not fc: print('forecast: the figures for the two rules are not in data/economy/'); return 1
    c = fc['confidence'] or {}
    print(f"forecast: {fc['status']}, the {PARTY.get(fc['call'], '?')}; both rules for the {PARTY[fc['party_in_power']]}: {fc['both']}; "
          f"the keys: {c.get('label')} ({c.get('share')}); record {fc['record']['call']} of {fc['record']['n']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
