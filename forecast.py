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

The call is the whole forecast: the site shows nothing from the keys (since December 9, 2026; for a day before that their
count was read as how sure to be of the call). update.py runs this after the run ahead, which it still keeps for The
Margin's research.

    python forecast.py
"""
import csv, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import economy_rules as ER                             # noqa: E402

OUT = os.path.join(HERE, 'forecast_2028.json')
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
             'pm': x['pm'], 'rules': x['rules'], 'call': x['call'], 'pre_call': x['pre_call'], 'right': x['call'] == x['won'],
             'favored': x['party'] if x['call'] else OTHER[x['party']]} for x in together['rows']]


def build(out=OUT, projection=PROJECTION, J=None):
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
    return {'call': fc.get('call'), 'status': fc.get('status'), 'pm': fc.get('pm'), 'both': fc.get('both')}


def main():
    fc = build()
    if not fc: print('forecast: the figures for the two rules are not in data/economy/'); return 1
    print(f"forecast: {fc['status']}, the {PARTY.get(fc['call'], '?')}; both rules for the {PARTY[fc['party_in_power']]}: {fc['both']}; "
          f"record {fc['record']['call']} of {fc['record']['n']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
