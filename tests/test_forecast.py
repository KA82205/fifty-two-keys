"""The forecast (forecast.py): the call from the Primary Model and the two rules, provisional until the Primary Model is in,
and the keys read as how sure to be of it. Stand-ins for the run ahead; the record from the figures in hand.

    python tests/test_forecast.py
"""
import copy, json, os, sys, tempfile

HERE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, HERE)
os.chdir(HERE)
import forecast as FC                                                       # noqa: E402
import economy_rules as ER                                                  # noqa: E402
import update                                                               # noqa: E402


def test_the_keys_agree_or_not():
    A = FC.agreement
    assert A(0.75, True) == ('high', 0.75) and A(0.25, False) == ('high', 0.75), 'the share on the called side, whichever side that is'
    assert A(0.65, True)[0] == 'moderate' and A(0.55, True)[0] == 'low' and A(0.45, True)[0] == 'disagree'
    assert A(0.376, False) == ('moderate', 0.624) and A(0.62, False) == ('disagree', 0.38)
    assert A(0.5, True)[0] == 'disagree' and A(0.5, False) == ('low', 0.5), "a count of exactly one half points against the party in power, as the keys' own rule reads it"
    assert A(0.6, True)[0] == 'moderate' and A(0.7, True)[0] == 'high' and A(1.0, True)[0] == 'high', 'each band starts at its round number'
    assert [b[0] for b in FC.BANDS] == ['disagree', 'low', 'moderate', 'high'] and [b[2] for b in FC.BANDS] == [0.0, 0.5, 0.6, 0.7], 'ten-point bands: round numbers'


def test_the_call():
    C = FC.the_call
    assert C(0.381, None) == (False, 'provisional', 'economy'), 'before the Primary Model: the way the economy points'
    assert C(0.62, None) == (True, 'provisional', 'economy'), 'both rules more likely than not for the party in power: provisional for it'
    assert C(0.62, True) == (True, 'called', 'both') and C(0.38, True) == (False, 'called', 'economy')
    assert C(0.9, False) == (False, 'called', 'primary model') and C(None, False) == (False, 'called', 'primary model'), 'the Primary Model against: the challenger, whatever the economy'
    assert C(None, None) == (None, 'waiting', 'figures') and C(None, True) == (None, 'waiting', 'figures')
    assert C(0.5, None)[0] is True, 'an even chance counts for the party in power, as an even lean does in the study'


def projection(mean=0.376, likely=0.367, p25=0.283, p75=0.467, dist=((0.3, 0.5), (0.45, 0.3), (0.55, 0.2)), observed=None):
    return {'as_of': 'December 8, 2026', 'date': '2026-12-08', 'runs': 200000, 'index': {'mean': mean, 'p25': p25, 'p75': p75}, 'likely': {'index': likely, 'in_favor': 24},
            'index_dist': [list(x) for x in dist], 'observed': observed}


def test_how_sure():
    c = FC.confidence(projection(), False)
    assert c['band'] == 'moderate' and c['share'] == 0.624 and c['likely'] == 0.633 and (c['p25'], c['p75']) == (0.533, 0.717), c
    assert c['runs'] == {'disagree': 0.2, 'low': 0.3, 'moderate': 0.0, 'high': 0.5}, c['runs']        # 0.30 in favor of the party in power is 70% on the other side: high
    c = FC.confidence(projection(), True)
    assert c['band'] == 'disagree' and c['share'] == 0.376 and c['runs']['disagree'] == 0.8 and c['runs']['low'] == 0.2, c
    c = FC.confidence(projection(observed={'index': 0.31, 'final': False}), False)
    assert c['observed'] and c['share'] == 0.69 and c['band'] == 'moderate', 'once every key is called, the count itself'


def test_the_record_and_the_bands():
    fc = FC.build(out=None, projection=os.path.join(tempfile.mkdtemp(), 'none.json'))
    R, K = fc['rows'], fc['record']
    assert [r['year'] for r in R] == list(range(1952, 2025, 4)) and K['n'] == 19
    assert K['call'] == sum(r['right'] for r in R) and K['missed']['call'] == [r['year'] for r in R if not r['right']]
    assert sum(b['n'] for b in fc['bands']) == K['n'] and sum(b['right'] for b in fc['bands']) == K['call'], 'every election sits in one band'
    for r in R:
        assert r['band'] == FC.agreement(r['index'], r['call'])[0] and r['favored'] == (r['party'] if r['call'] else FC.OTHER[r['party']])
    res = json.load(open('results.json'))['call']
    assert fc['keys_alone'] == {'right': res['right'], 'n': res['n'], 'missed': res['misses']}, "the keys' own record, as results.json has it"
    assert fc['confidence'] is None and fc['status'] in ('provisional', 'called', 'waiting'), 'without the run ahead there is a call but no reading of the keys'
    assert fc['since'] == FC.SINCE and json.loads(json.dumps(fc)) == fc


def test_the_forecast_written():
    d = tempfile.mkdtemp(); pj = os.path.join(d, 'p.json'); json.dump(projection(), open(pj, 'w'))
    J = {'next': {'year': 2028, 'party': 'R', 'date': '2028-11-07', 'status': 'estimate', 'combos': {'both': 0.381, 'misery_only': 0.4, 'growth_only': 0.1, 'neither': 0.119}},
         'together': {'rows': [], 'record': {'n': 0, 'first': None, 'last': None, 'call': 0, 'pm': 0, 'rules': 0, 'pre_call': 0, 'missed': {}, 'published': {}, 'caught': {}, 'split': []}}}
    fc = FC.build(out=os.path.join(d, 'f.json'), projection=pj, J=J)
    assert fc['call'] == 'D' and fc['status'] == 'provisional' and fc['both'] == 0.381 and fc['confidence']['band'] == 'moderate', fc
    assert json.load(open(os.path.join(d, 'f.json'))) == fc
    saved = dict(ER.PRIMARY_MODEL_NEXT)
    try:
        ER.PRIMARY_MODEL_NEXT[2028] = True
        fc2 = FC.build(out=None, projection=pj, J=J); assert fc2['call'] == 'D' and fc2['status'] == 'called' and fc2['pm'] is True
        J2 = copy.deepcopy(J); J2['next']['combos']['both'] = 0.7
        fc3 = FC.build(out=None, projection=pj, J=J2); assert fc3['call'] == 'R' and fc3['confidence']['band'] == 'disagree', 'the keys can disagree with the call'
        ER.PRIMARY_MODEL_NEXT[2028] = False
        assert FC.build(out=None, projection=pj, J=J2)['call'] == 'D'
    finally:
        ER.PRIMARY_MODEL_NEXT.clear(); ER.PRIMARY_MODEL_NEXT.update(saved)
    W = copy.deepcopy(J); W['next']['status'] = 'waiting'
    assert FC.build(out=None, projection=pj, J=W)['status'] == 'waiting'
    assert FC.build(out=None, projection=pj, J={}) is None


def test_the_archive_reads_the_call():
    a = {'call': 'D', 'status': 'provisional', 'pm': None, 'both': 0.381, 'party_in_power': 'R', 'confidence': {'share': 0.624, 'band': 'moderate'}}
    b = copy.deepcopy(a)
    assert not update.call_differs(a, b)
    b['both'] = 0.385; assert not update.call_differs(a, b), 'less than a point: the same forecast'
    b['both'] = 0.395; assert update.call_differs(a, b)
    b = copy.deepcopy(a); b['confidence'] = {'share': 0.71, 'band': 'high'}; assert update.call_differs(a, b)
    b = copy.deepcopy(a); b['call'] = 'R'; assert update.call_differs(a, b) and any('The call changed' in x for x in update.call_changes(a, b))
    b = copy.deepcopy(a); b['pm'] = True; b['status'] = 'called'; assert any("Primary Model's call is in" in x and 'Republicans' in x for x in update.call_changes(a, b))
    assert update.call_differs(None, a) and update.call_changes(None, a)[0].startswith('The forecast is now'), 'a run before the forecast began differs from the first with it'
    assert update.call_summary(a) == {'call': 'D', 'call_status': 'provisional', 'pm': None, 'both': 0.381, 'agree': 0.624, 'band': 'moderate'}


if __name__ == '__main__':
    test_the_keys_agree_or_not(); test_the_call(); test_how_sure(); test_the_record_and_the_bands(); test_the_forecast_written(); test_the_archive_reads_the_call()
    print('ok (the forecast: the call, provisional until the Primary Model is in; the keys read as how far they agree with it; the record by band; the archive)')
