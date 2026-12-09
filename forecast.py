"""The forecast: the call for 2028. Writes forecast_2028.json.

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

The official call
    The call follows the latest figures until the official day, OFFICIAL: noon Eastern on Wednesday, November 1, 2028,
    one week before Election Day, when prices and jobs are out through September and output through the third quarter
    (the figures the record's Election Day row reads). The first run on or after that moment writes the call to
    data/official_call_2028.json, once; it is never changed after. The rules compare whole years, so the last three months
    can still turn a call over after the vote, as in 2024: flip_chance gives the chance of that, from how far estimates
    made three months before the end of the year have missed since 1981.

The call is the whole forecast: the site shows nothing from the keys (since December 9, 2026; for a day before that their
count was read as how sure to be of the call). update.py runs this after the run ahead, which it still keeps for The
Margin's research.

    python forecast.py
"""
import csv, json, math, os, sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import economy_rules as ER                             # noqa: E402

OUT = os.path.join(HERE, 'forecast_2028.json')
OFFICIAL = {2028: '2028-11-01T16:00:00Z'}            # the official call: noon Eastern (daylight time), Wednesday, November 1, 2028, a week before Election Day
OFFICIAL_FILE = os.path.join(HERE, 'data', 'official_call_{year}.json')   # the call as made that day, written once
H_CALL = 3                                           # months before the end of the year at the official call: prices and jobs through September, output through the third quarter
PROJECTION = os.path.join(HERE, 'projection_2028.json')
SINCE = '2026-12-08'                                   # the day the call replaced the keys' count as the forecast
VERSION = '2026.12b'                                   # the version of this method; a change to the method changes it, new data do not
PARTY = {'D': 'Democrats', 'R': 'Republicans'}
OTHER = {'D': 'R', 'R': 'D'}


def the_call(both, pm):
    """The call from the chance that both rules end up favoring the party in power (`both`, None while the figures are not
    in) and the Primary Model's call (`pm`: True, False, or None until it is in). Returns (favors the party in power,
    status, the reason in a word)."""
    if pm is False: return False, 'called', 'primary model'
    if both is None: return None, 'waiting', 'figures'
    both = both >= 0.5
    if pm is None: return both, 'provisional', 'economy'
    return both, 'called', 'both' if both else 'economy'


def past(together):
    """Each past election with the call and whether it was right."""
    return [{'year': x['year'], 'party': x['party'], 'nominee': x['nominee'], 'other': x['other'], 'won': x['won'], 'most_votes': x['most_votes'],
             'pm': x['pm'], 'rules': x['rules'], 'call': x['call'], 'pre_rules': x.get('pre_rules'), 'pre_call': x['pre_call'], 'right': x['call'] == x['won'],
             'favored': x['party'] if x['call'] else OTHER[x['party']]} for x in together['rows']]


def build(out=OUT, projection=PROJECTION, J=None, now=None, official_file=None):
    """The forecast as it stands, written to forecast_2028.json. None, and nothing written, without the rules' figures."""
    pr = json.load(open(projection)) if os.path.exists(projection) else None
    J = J if J is not None else ER.build(today=(pr or {}).get('date'))       # the day of the run, in the East, for the estimate's log
    if not J or not J.get('together'): return None
    T, nxt = J['together'], J['next']
    rows = past(T)
    party = nxt.get('party')
    pm = ER.PRIMARY_MODEL_NEXT.get(nxt.get('year'))
    both = (nxt.get('combos') or {}).get('both') if nxt.get('status') in ('estimate', 'final') else None
    favors, status, why = the_call(both, pm)
    fc = {'year': nxt.get('year'), 'date': nxt.get('date'), 'as_of': (pr or {}).get('as_of'), 'day': (pr or {}).get('date'), 'version': VERSION, 'since': SINCE,
          'party_in_power': party, 'status': status, 'why': why, 'favors_party_in_power': favors,
          'call': None if favors is None else (party if favors else OTHER[party]), 'pm': pm, 'both': both,
          'economy': {k: nxt.get(k) for k in ('status', 'years', 'lean', 'chance', 'final', 'change', 'point', 'combos', 'misses', 'calibration', 'through',
                                               'survey', 'survey_page', 'ahead', 'final_by', 'population')},
          'rows': rows,
          'record': {k: T['record'][k] for k in ('n', 'first', 'last', 'call', 'pm', 'rules', 'pre_call', 'missed', 'published', 'caught', 'split')},
          'lesson': J.get('lesson'), 'through': J.get('through'), 'never_published': J.get('never_published'),
          # each rule on its own, and the estimate of the next election each day it moved (for the page's economy section)
          'rules': {k: (J.get('record') or {}).get(k) for k in ('n', 'misery', 'growth', 'misses', 'pre')}, 'log': log_rows()}
    fc['official'] = official(fc, nxt, rows, now=now, path=official_file)
    if out:
        tmp = out + '.tmp'; json.dump(fc, open(tmp, 'w'), indent=1); os.replace(tmp, out)
    return fc


def _phi(x):
    """The normal distribution function, for arrays (Abramowitz and Stegun 7.1.26: off by less than 2e-7)."""
    import numpy as np
    z = np.abs(x) / math.sqrt(2); t = 1 / (1 + 0.3275911 * z)
    y = 1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * np.exp(-z * z)
    return 0.5 * (1 + np.sign(x) * y)


def flip_chance(change, now, rho_now, at_call, draws=200000, seed=2028):
    """The chance that the call made on the official day is turned over by the whole year's figures, when the Primary
    Model picks the party in power's nominee (when it picks the challenger's, the economy cannot change the call).
    `change` is today's estimated change in the misery index and in growth, `now` today's typical miss of each (nought
    once final) and `rho_now` how the two misses go together; `at_call` the typical misses, and their correlation, of an
    estimate made as far before the end of the year as the official call. The figures read at the call are drawn from
    today's estimate with the part of its miss that the months until the call will settle, and the year's from those with
    the miss still left at the call. The call on the day is read as the site reads it: for the party in power when both
    rules are more likely than not to end up in its favor."""
    import numpy as np
    z = np.random.default_rng(seed).standard_normal((4, draws))
    cm, cg, rc = at_call['misery'], at_call['growth'], at_call['rho']
    vm, vg = math.sqrt(max(now[0] ** 2 - cm ** 2, 0.0)), math.sqrt(max(now[1] ** 2 - cg ** 2, 0.0))
    m = change['misery'] + vm * z[0]; g = change['growth'] + vg * (rho_now * z[0] + math.sqrt(max(0.0, 1 - rho_now ** 2)) * z[1])
    at_day = _phi(-m / cm) * _phi(g / cg) >= 0.5      # the misses left at the call hardly go together (their correlation is near nought)
    mf = m + cm * z[2]; gf = g + cg * (rc * z[2] + math.sqrt(max(0.0, 1 - rc ** 2)) * z[3])
    return float((at_day != ((mf <= 0) & (gf > 0))).mean())


def official(fc, nxt, rows, now=None, path=None):
    """The official call: when it is made, the call as made then (written the first run on or after the moment, once,
    and never changed), and the chance that the whole year's figures turn it over. Before the call that chance is
    flip_chance's; after it, the chance that the figures as they stand end up on the other side of the call made."""
    year = fc.get('year'); at = OFFICIAL.get(year)
    if not at: return None
    path = path or OFFICIAL_FILE.format(year=year)
    now = now or datetime.now(timezone.utc)
    made = json.load(open(path)) if os.path.exists(path) else None
    if made is None and fc.get('call') and now >= datetime.fromisoformat(at.replace('Z', '+00:00')):
        made = {'year': year, 'made': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'call': fc['call'], 'pm': fc['pm'], 'both': fc['both'], 'as_of': fc['as_of'],
                'economy': {k: (fc.get('economy') or {}).get(k) for k in ('years', 'lean', 'chance', 'through', 'survey')}}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'; json.dump(made, open(tmp, 'w'), indent=1); os.replace(tmp, path)
    flipped = [r['year'] for r in rows if r['pre_call'] != r['call']]       # the call on the figures out by Election Day against the whole year's
    out = {'at': at, 'election_day': (ER.ELECTION_DAY or {}).get(year), 'horizon': H_CALL, 'made': made, 'flip': None, 'flip_needs_pm': fc.get('pm') is None,
           'at_call': None, 'past': {'n': len(rows), 'flipped': flipped}}
    if fc.get('pm') is False: out['flip'] = 0.0; return out                # the Primary Model against the party in power: the economy cannot turn the call
    if nxt.get('status') not in ('estimate', 'final') or fc.get('both') is None: return out
    if made:                                                                # after the call: the figures as they stand against the call made
        out['flip'] = round(fc['both'] if made['call'] != fc['party_in_power'] else 1 - fc['both'], 3); return out
    if not nxt.get('change'): return out
    try:
        S = {sid: ER.load(sid) for sid in ER.SERIES}; spf = ER.spf_load()
        if spf is None or any(v is None for v in S.values()): return out
        track = ER.track(ER.as_dicts(S), spf)
        at_call = ER.spread(track, H_CALL); here = ER.spread(track, max((nxt.get('ahead') or {}).get('misery') or 0, H_CALL))
        if not at_call or not here: return out
        miss = nxt.get('misses') or {}
        out['at_call'] = {'misery': round(at_call['misery'], 2), 'growth': round(at_call['growth'], 2), 'n': at_call['n'], 'years': at_call['years']}
        out['flip'] = round(flip_chance(nxt['change'], (miss.get('misery') or 0.0, miss.get('growth') or 0.0), here['rho'], at_call), 3)
    except Exception as e:                                                  # the chance is extra: the forecast stands without it
        print('forecast: no chance of a flip after the call:', e)
    return out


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
    made = (fc.get('official') or {}).get('made') or {}
    return {'call': fc.get('call'), 'status': fc.get('status'), 'pm': fc.get('pm'), 'both': fc.get('both'), 'official': made.get('call')}


def main():
    fc = build()
    if not fc: print('forecast: the figures for the two rules are not in data/economy/'); return 1
    print(f"forecast: {fc['status']}, the {PARTY.get(fc['call'], '?')}; both rules for the {PARTY[fc['party_in_power']]}: {fc['both']}; "
          f"record {fc['record']['call']} of {fc['record']['n']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
