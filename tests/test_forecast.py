"""The forecast (forecast.py): the call from the Primary Model and the two rules, which follows the economy until the Primary Model is in; the official call.
Stand-ins for the run ahead; the record from the figures in hand.

    python tests/test_forecast.py
"""
import copy, json, os, sys, tempfile

HERE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, HERE)
os.chdir(HERE)
import forecast as FC                                                       # noqa: E402
import economy_rules as ER                                                  # noqa: E402
import update                                                               # noqa: E402


def test_the_call():
    C = FC.the_call
    assert C(0.381, None) == (False, 'provisional', 'economy'), 'before the Primary Model: the way the economy points'
    assert C(0.62, None) == (True, 'provisional', 'economy'), 'both rules more likely than not for the party in power: provisional for it'
    assert C(0.62, True) == (True, 'called', 'both') and C(0.38, True) == (False, 'called', 'economy')
    assert C(0.9, False) == (False, 'called', 'primary model') and C(None, False) == (False, 'called', 'primary model'), 'the Primary Model against: the challenger, whatever the economy'
    assert C(None, None) == (None, 'waiting', 'figures') and C(None, True) == (None, 'waiting', 'figures')
    assert C(0.5, None)[0] is True, 'an even chance counts for the party in power, as an even lean does in the study'


def projection():
    return {'as_of': 'December 8, 2026', 'date': '2026-12-08', 'runs': 200000, 'index': {'mean': 0.376, 'p25': 0.283, 'p75': 0.467}, 'likely': {'index': 0.367, 'in_favor': 24}}


def test_the_record():
    fc = FC.build(out=None, projection=os.path.join(tempfile.mkdtemp(), 'none.json'))
    R, K = fc['rows'], fc['record']
    assert [r['year'] for r in R] == list(range(1952, 2025, 4)) and K['n'] == 19
    assert K['call'] == sum(r['right'] for r in R) and K['missed']['call'] == [r['year'] for r in R if not r['right']]
    for r in R:
        assert r['favored'] == (r['party'] if r['call'] else FC.OTHER[r['party']]) and r['call'] == (r['pm'] and r['rules'])
        assert r['pre_call'] == (r['pm'] and r['pre_rules']), 'the call on the figures out by Election Day is put together the same way'
        assert not any(k in r for k in ('index', 'agree', 'band')), 'the keys are no part of the forecast'
    pub = [r for r in R if r['year'] >= K['published']['first']]
    assert K['pre_call'] == sum(r['pre_call'] == r['won'] for r in R) and K['published']['pre_call'] == sum(r['pre_call'] == r['won'] for r in pub)
    assert not any(k in fc for k in ('confidence', 'bands', 'keys_alone')), 'nor of the file the site reads'
    assert fc['status'] in ('provisional', 'called', 'waiting') and fc['rules']['n'] == K['n'] and isinstance(fc['log'], list)
    assert fc['since'] == FC.SINCE and json.loads(json.dumps(fc)) == fc


def test_the_forecast_written():
    d = tempfile.mkdtemp(); pj = os.path.join(d, 'p.json'); json.dump(projection(), open(pj, 'w'))
    J = {'next': {'year': 2028, 'party': 'R', 'date': '2028-11-07', 'status': 'estimate', 'combos': {'both': 0.381, 'misery_only': 0.4, 'growth_only': 0.1, 'neither': 0.119}},
         'together': {'rows': [], 'record': {'n': 0, 'first': None, 'last': None, 'call': 0, 'pm': 0, 'rules': 0, 'pre_call': 0, 'missed': {}, 'published': {}, 'caught': {}, 'split': []}}}
    fc = FC.build(out=os.path.join(d, 'f.json'), projection=pj, J=J)
    assert fc['call'] == 'D' and fc['status'] == 'provisional' and fc['both'] == 0.381, fc
    assert json.load(open(os.path.join(d, 'f.json'))) == fc
    saved = dict(ER.PRIMARY_MODEL_NEXT)
    try:
        ER.PRIMARY_MODEL_NEXT[2028] = True
        fc2 = FC.build(out=None, projection=pj, J=J); assert fc2['call'] == 'D' and fc2['status'] == 'called' and fc2['pm'] is True
        J2 = copy.deepcopy(J); J2['next']['combos']['both'] = 0.7
        fc3 = FC.build(out=None, projection=pj, J=J2); assert fc3['call'] == 'R' and fc3['status'] == 'called', 'the Primary Model and both rules for the party in power: its call'
        ER.PRIMARY_MODEL_NEXT[2028] = False
        assert FC.build(out=None, projection=pj, J=J2)['call'] == 'D'
    finally:
        ER.PRIMARY_MODEL_NEXT.clear(); ER.PRIMARY_MODEL_NEXT.update(saved)
    W = copy.deepcopy(J); W['next']['status'] = 'waiting'
    assert FC.build(out=None, projection=pj, J=W)['status'] == 'waiting'
    assert FC.build(out=None, projection=pj, J={}) is None


def test_the_official_call():
    """The official call is made at noon Eastern on November 1, 2028: before then nothing is locked; the first run on or
    after it writes the call once, and a later run never changes it. The chance of a flip after the call is nought when the
    Primary Model picks the challenger's nominee, and grows as the rules' figures near their lines."""
    from datetime import datetime, timezone
    d = tempfile.mkdtemp(); of = os.path.join(d, 'official.json'); pj = os.path.join(d, 'p.json'); json.dump(projection(), open(pj, 'w'))
    before, after = datetime(2026, 12, 9, tzinfo=timezone.utc), datetime(2028, 11, 1, 16, 0, 1, tzinfo=timezone.utc)
    fc = FC.build(out=None, now=before, official_file=of)
    o = fc['official']
    assert o['at'] == '2028-11-01T16:00:00Z' and o['election_day'] == '2028-11-07' and o['made'] is None and not os.path.exists(of)
    assert o['past']['n'] >= 19 and 2024 in o['past']['flipped'], 'the call on the figures out by Election Day was turned over in 2024'
    assert o['flip'] is None or 0 <= o['flip'] <= 1                  # the figures in hand move: only the range is fixed
    if fc['pm'] is None and fc['economy']['status'] == 'estimate':
        assert o['flip_needs_pm'] and 0 < o['flip'] < 1 and o['at_call']['misery'] <= fc['economy']['misses']['misery']
    J = {'next': {'year': 2028, 'party': 'R', 'date': '2028-11-07', 'status': 'estimate', 'combos': {'both': 0.381}},
         'together': {'rows': [], 'record': {'n': 0, 'first': None, 'last': None, 'call': 0, 'pm': 0, 'rules': 0, 'pre_call': 0, 'missed': {}, 'published': {}, 'caught': {}, 'split': []}}}
    made = FC.build(out=None, projection=pj, J=J, now=after, official_file=of)['official']['made']
    assert made['call'] == 'D' and made['made'] == '2028-11-01T16:00:01Z' and json.load(open(of)) == made, 'the first run after the moment locks the call'
    J2 = copy.deepcopy(J); J2['next']['combos']['both'] = 0.7
    saved = dict(ER.PRIMARY_MODEL_NEXT)
    try:
        ER.PRIMARY_MODEL_NEXT[2028] = True
        later = FC.build(out=None, projection=pj, J=J2, now=after, official_file=of)
        assert later['call'] == 'R' and later['official']['made'] == made, 'the call can move after the day; the official call never does'
        assert later['official']['flip'] == 0.7, 'after the call: the chance the figures end up on the other side of the call made'
        assert update.call_changes(FC.build(out=None, projection=pj, J=J, now=before, official_file=os.path.join(d, 'none.json')), later)[0].startswith('The official call is made: the Democrats')
        ER.PRIMARY_MODEL_NEXT[2028] = False
        assert FC.build(out=None, projection=pj, J=J2, now=before, official_file=os.path.join(d, 'x.json'))['official']['flip'] == 0.0, 'the Primary Model against: nothing can flip'
    finally:
        ER.PRIMARY_MODEL_NEXT.clear(); ER.PRIMARY_MODEL_NEXT.update(saved)
    at = {'misery': 0.2, 'growth': 0.3, 'rho': 0.0}
    far = FC.flip_chance({'misery': -3.0, 'growth': 3.0}, (0.3, 0.4), 0.0, at)
    near = FC.flip_chance({'misery': -0.05, 'growth': 0.05}, (0.3, 0.4), 0.0, at)
    assert far < 0.001 < 0.2 < near, (far, near)


def test_the_archive_reads_the_call():
    a = {'call': 'D', 'status': 'provisional', 'pm': None, 'both': 0.381, 'party_in_power': 'R'}
    b = copy.deepcopy(a)
    assert not update.call_differs(a, b)
    b['both'] = 0.385; assert not update.call_differs(a, b), 'less than a point: the same forecast'
    b['both'] = 0.395; assert update.call_differs(a, b)
    b = copy.deepcopy(a); b['call'] = 'R'; assert update.call_differs(a, b) and any('The call changed' in x for x in update.call_changes(a, b))
    b = copy.deepcopy(a); b['pm'] = True; b['status'] = 'called'; assert any("Primary Model's call is in" in x and 'Republicans' in x for x in update.call_changes(a, b))
    assert update.call_differs(None, a) and update.call_changes(None, a)[0].startswith('The forecast is now'), 'a run before the forecast began differs from the first with it'
    assert update.call_summary(a) == {'call': 'D', 'call_status': 'provisional', 'pm': None, 'both': 0.381, 'official': None}
    b = copy.deepcopy(a); b['official'] = {'made': {'call': 'D'}}
    assert update.call_differs(a, b) and update.call_changes(a, b) == ['The official call is made: the Democrats. It will not be changed.'], 'the day the call is made is a change'
    b = copy.deepcopy(a); b['pm'] = True; b['status'] = 'called'
    assert not any('provisional' in x for x in update.call_changes(a, b)), 'the sentences about the call never say provisional'


if __name__ == '__main__':
    test_the_call(); test_the_record(); test_the_forecast_written(); test_the_official_call(); test_the_archive_reads_the_call()
    print('ok (the forecast: the call, which follows the economy until the Primary Model is in; the official call and its lock; the record; the archive)')
