"""The weekly update: figures are checked before they are used, a bad one is held back, and the archive is never rewritten.

    python tests/test_update.py
"""
import copy, json, os, sys, tempfile

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, HERE)
import urllib.error
import update                              # noqa: E402

RULE = update.MONTHLY['UNRATE']
GOOD = [('2026-08-01', 4.1), ('2026-09-01', 4.2), ('2026-10-01', 4.1)]


def held(fn):
    try:
        fn()
    except update.Held as err:
        return str(err)
    return None


def test_checks():
    check = lambda new, old=None, rule=RULE, name='UNRATE': held(lambda: update.check(name, new, old or {}, rule, 1))
    assert check(GOOD) is None and check(GOOD, dict(GOOD)) is None
    assert 'nothing was read' in check([])
    assert 'outside' in check(GOOD + [('2026-11-01', 41.0)]) or 'larger change' in check(GOOD + [('2026-11-01', 41.0)])       # a slipped decimal point
    assert 'larger change' in check(GOOD + [('2026-11-01', 7.0)])
    assert 'revision' in check(GOOD, {'2026-09-01': 5.1})                                         # a figure already held that now reads very differently
    assert 'out of order' in check(GOOD[::-1])
    assert 'well before' in check(GOOD[:1], dict(GOOD))                                           # a download that stops early
    assert check(GOOD[:2], dict(GOOD)) is None                                                    # one step behind is allowed (a first reading entered by hand)
    assert check([('2026-09-01', 159128.0), ('2026-10-01', 159293.0)], rule=update.MONTHLY['PAYEMS'], name='PAYEMS') is None
    assert 'outside' in check([('2026-10-01', 159.293)], rule=update.MONTHLY['PAYEMS'], name='PAYEMS')       # the same series in other units


def test_history_is_let_be_and_new_figures_are_not():
    """The quarterly table reaches back through 2020 and 2021. Those swings must not make the checks on new figures any
    looser: a wrong unit, a slipped decimal point or a corrupt value in a newly published quarter is held back, and so is a
    real move as large as 2020 until somebody has looked at it."""
    import csv
    rows = list(csv.DictReader(open(os.path.join(HERE, 'data', 'quarterly.csv'))))
    Q = update.QUARTERLY
    col = lambda c: sorted((r['observation_date'], float(r[c])) for r in rows)
    nxt = lambda d: f'{int(d[:4]) + (int(d[5:7]) + 3 > 12)}-{(int(d[5:7]) + 2) % 12 + 1:02d}-01'
    chk = lambda c, new, old: held(lambda: update.check(c, new, old, Q[c], 3))
    for c in Q:
        old = col(c); last_d, last_v = old[-1]; d = nxt(last_d); held_now = dict(old)
        growth = isinstance(Q[c][1], tuple)
        # the table as it stands, read again: accepted, 2020 and 2021 included
        assert chk(c, old, held_now) is None, c
        # the whole history lightly revised, as the statistical agencies do every year: accepted
        nudged = [(x, v + 0.3 if growth else v * 1.002) for x, v in old]
        assert chk(c, nudged, held_now) is None, c
        # an ordinary new quarter: accepted
        assert chk(c, old + [(d, last_v + 1.0 if growth else last_v * 1.004)], held_now) is None, c
        # a new quarter in the wrong units, with a slipped decimal point, a flipped sign, a zero, or not a number: all held back
        bad = [last_v + 25, last_v - 25, float('nan')] if growth else [last_v * 1000, last_v / 1000, last_v * 10, last_v / 10, -last_v, 0.0, last_v * 1.2, last_v * 0.85, float('nan')]
        if c == 'A067RL1Q156SBEA':
            bad = [last_v + 40, last_v - 40, float('nan')]
        for v in bad:
            assert chk(c, old + [(d, v)], held_now), (c, v)
        # history that comes back in other units, or re-based: held back, not swallowed as a revision
        for other in ([(x, v * 3) if abs(v) > 3 else (x, v) for x, v in old] if growth else [(x, v * 1.15) for x, v in old], [(x, v + 9 if growth else v * 1000) for x, v in old]):
            why = chk(c, other, held_now)
            assert why and ('revision' in why or 'outside' in why), (c, why)
    # a move as large as spring 2020 arriving as a NEW figure is held back, though the same figures sit in the table untouched
    g = col('A191RL1Q225SBEA'); i = [x for x, _ in g].index('2020-04-01')
    assert 'larger change' in chk('A191RL1Q225SBEA', g[:i + 1], dict(g[:i]))
    assert 'larger change' in chk('A191RL1Q225SBEA', g[:i + 2], dict(g[:i + 1]))
    # and a table read from nothing is held too: the first load of a table needs --trust
    assert chk('A191RL1Q225SBEA', g, {})
    # the monthly series and the state indexes follow the same rule
    for c, rule in list(update.MONTHLY.items()) + [('PAPHCI', update.STATE_RULE)]:
        v0 = {'UNRATE': 4.1, 'PAYEMS': 159293.0, 'MANEMP': 12700.0, 'CPIAUCSL': 330.0, 'INDPRO': 103.0, 'DPCERA3M086SBEA': 126.0, 'CES0600000008': 38.0, 'HOUST': 1350.0, 'UMCSENT': 55.0,
              'MCOILWTICO': 80.0, 'SP500': 7000.0, 'ICSA': 230000.0, 'PAPHCI': 150.0}[c]
        old = [('2026-08-01', v0), ('2026-09-01', v0)]
        assert held(lambda: update.check(c, old + [('2026-10-01', v0)], dict(old), rule, 1)) is None
        for v in (v0 * 1000, v0 / 1000, v0 * 100, v0 / 100, -v0, 0.0):
            assert held(lambda: update.check(c, old + [('2026-10-01', v)], dict(old), rule, 1)), (c, v)


def test_a_missing_value_is_not_a_zero():
    real = update.get
    try:
        update.get = lambda url, **k: 'observation_date,UNRATE\n2026-08-01,4.1\n2026-09-01,.\n2026-10-01,\n2026-11-01,4.3\n'
        assert update.fred('UNRATE', '2026-08-01') == [('2026-08-01', 4.1), ('2026-11-01', 4.3)]
        update.get = lambda url, **k: '<html>Service unavailable</html>'
        assert 'not a table' in held(lambda: update.fred('UNRATE', '2026-08-01'))
    finally:
        update.get = real


def test_a_failed_series_keeps_its_figures():
    real, path = update.fred, os.path.join(tempfile.mkdtemp(), 'm.csv')
    open(path, 'w').write('observation_date,UNRATE,PAYEMS\n2026-09-01,4.2,159128\n2026-10-01,4.1,159293\n')
    def fake(series, start, monthly_average=False):
        if series == 'UNRATE':
            return [('2026-09-01', 4.2), ('2026-10-01', 4.1), ('2026-11-01', 44.0)]              # a broken figure
        return [('2026-09-01', 159128.0), ('2026-10-01', 159301.0), ('2026-11-01', 159340.0)]    # a small revision and a new month
    second = update.SECOND_SOURCE
    try:
        update.fred = fake; update.SECOND_SOURCE = lambda *a: {'2026-09-01': 4.2, '2026-10-01': 4.1, '2026-11-01': 4.4}      # the Bureau's own figure differs
        report = {'read': [], 'new': [], 'held': [], 'failed': [], 'confirmed': []}
        import datetime
        update.refresh_table(path, {'UNRATE': update.MONTHLY['UNRATE'], 'PAYEMS': update.MONTHLY['PAYEMS']}, datetime.date(2026, 12, 7), set(), report, monthly=True)
    finally:
        update.fred = real; update.SECOND_SOURCE = second
    assert 'the Bureau of Labor Statistics gives 4.4 for 2026-11, not 44' in report['held'][0] and report['confirmed'] == []
    assert open(path).read() == 'observation_date,UNRATE,PAYEMS\n2026-09-01,4.2,159128\n2026-10-01,4.1,159301\n2026-11-01,,159340\n', open(path).read()
    assert len(report['held']) == 1 and 'UNRATE' in report['held'][0] and report['read'] == ['PAYEMS']
    assert report['new'] == [{'series': 'PAYEMS', 'through': '2026-11', 'was': '2026-10'}]


def test_a_real_shock_passes_when_the_agency_gives_the_same_figure():
    """A figure held only for its size is let in when the Bureau of Labor Statistics gives it too, for every month read.
    Anything short of that (a month that differs, a month missing, no answer, a series with no second source, a failure
    that is not about size) and it stays held."""
    import datetime
    real, second = update.fred, update.SECOND_SOURCE
    shock = [('2026-09-01', 4.2), ('2026-10-01', 4.1), ('2026-11-01', 14.8)]                    # spring 2020, arriving new
    start = 'observation_date,UNRATE,INDPRO\n2026-09-01,4.2,103\n2026-10-01,4.1,103\n'
    def go(own, fred_unrate=shock):
        path = os.path.join(tempfile.mkdtemp(), 'm.csv'); open(path, 'w').write(start)
        update.fred = lambda series, start, monthly_average=False: fred_unrate if series == 'UNRATE' else [('2026-09-01', 103.0), ('2026-10-01', 103.0), ('2026-11-01', 80.0)]
        def src(series, a, b):
            assert series == 'LNS14000000' and (a, b) == (2026, 2026)
            if isinstance(own, Exception): raise own
            return own
        update.SECOND_SOURCE = src
        report = {'read': [], 'new': [], 'held': [], 'failed': [], 'confirmed': []}
        try:
            update.refresh_table(path, {'UNRATE': update.MONTHLY['UNRATE'], 'INDPRO': update.MONTHLY['INDPRO']}, datetime.date(2026, 12, 7), set(), report, monthly=True)
        finally:
            update.fred = real; update.SECOND_SOURCE = second
        return report, open(path).read()
    report, text = go({'2026-09-01': 4.2, '2026-10-01': 4.1, '2026-11-01': 14.8})
    assert '2026-11-01,14.8,' in text and len(report['confirmed']) == 1 and 'Let in' in report['confirmed'][0] and 'UNRATE' in report['read']
    assert len(report['held']) == 1 and report['held'][0].startswith('INDPRO')                    # no second source for this one: held, as before
    for own, words in (({'2026-09-01': 4.2, '2026-10-01': 4.1, '2026-11-01': 4.8}, 'gives 4.8 for 2026-11, not 14.8'), ({'2026-09-01': 4.2, '2026-10-01': 4.1}, 'has no figure for 2026-11'),
                       ({'2026-09-01': 4.3, '2026-10-01': 4.1, '2026-11-01': 14.8}, 'gives 4.3 for 2026-09'), (ConnectionError('daily threshold'), 'was not reached')):
        report, text = go(own)
        assert '14.8' not in text and report['confirmed'] == [] and any(m.startswith('UNRATE') and words in m for m in report['held']), (words, report['held'])
    # a failure that is not about size is not the second source's to settle, whatever it says
    report, text = go({'2026-09-01': 4.2, '2026-10-01': 4.1, '2026-11-01': 4.0}, [('2026-10-01', 4.1), ('2026-09-01', 4.2)])
    assert report['confirmed'] == [] and any('out of order' in m for m in report['held'])
    real_get = update.get
    try:
        update.get = lambda url, *a, **k: ("<tr> <td class='B4'>&nbsp;&nbsp;2025</td> <td class='B3'>75.74</td> <td class='B3'>71.53</td> </tr> <tr> <td class='B4'>&nbsp;&nbsp;2026</td> <td class='B3'>60.04</td> <td class='B3'>64.51</td> <td class='B3'>91.38</td> <td class='B3'></td> </tr>" if 'eia.gov' in url
                                          else json.dumps({'chart': {'result': [{'timestamp': [1795530600, 1795617000, 1798209000], 'indicators': {'quote': [{'close': [7500.0, 7520.0, None]}]}}]}}))
        assert update.eia_oil() == {'2025-01-01': 75.74, '2025-02-01': 71.53, '2026-01-01': 60.04, '2026-02-01': 64.51, '2026-03-01': 91.38}
        assert update.market_closes() == {'2026-11-01': 7510.0}
        assert update.confirmed('MCOILWTICO', [('2026-02-01', 64.51), ('2026-03-01', 91.38)])[0] and 'Energy Information Administration gives 91.38' in update.confirmed('MCOILWTICO', [('2026-03-01', 191.38)])[1]
        assert update.by_month([('2025-01-04', 206000.0), ('2025-01-11', 219000.0), ('2025-02-01', 220000.0)]) == {'2025-01-01': 212500.0, '2025-02-01': 220000.0}
    finally:
        update.get = real_get
    # the other agencies' tables are read as they are sent
    real_lines = update.lines
    try:
        update.lines = lambda url, keep, timeout=120: ['A939RX,2026Q2,"71,212"', 'A939RX,2026Q3,"71,909"'] if 'NipaDataQ' in url else ['DPCERA,2026M09,"127.976"', 'DPCERA,2026M10,"127.932"']
        assert update.bea('A939RX', True) == {'2026-04-01': 71212.0, '2026-07-01': 71909.0} and update.bea('DPCERA', False)['2026-10-01'] == 127.932
        assert update.confirmed('A939RX0Q048SBEA', [('2026-04-01', 71212.0), ('2026-07-01', 71909.0)])[0] and not update.confirmed('A939RX0Q048SBEA', [('2026-07-01', 81909.0)])[0]
    finally:
        update.lines = real_lines
    # housing starts from the Census Bureau's workbook: the sheet is found by name and checked for what it says it is
    import openpyxl
    def book(title='Seasonally adjusted annual rate', sheet='Seasonally Adjusted'):
        wb = openpyxl.Workbook(); wb.active.title = 'Annual'; ws = wb.create_sheet(sheet)
        for r in (['New Privately-Owned Housing Units Started'], ['(Thousands of units.  Detail may not add to total because of rounding.)'], [title], ['Month', 'United States', None, None, None, 'Northeast'], [None, 'Total', '1 unit'],
                  [datetime.datetime(2026, 9, 1), 1191, 831, '(S)'], [datetime.datetime(2026, 10, 1), 1309, 864, '(S)'], ['Footnotes:']): ws.append(r)
        return wb
    assert update.starts_sheet(book()) == {'2026-09-01': 1191.0, '2026-10-01': 1309.0}
    for bad in (book(sheet='Something else'), book(title='Not seasonally adjusted')):
        try: update.starts_sheet(bad); assert False
        except ValueError: pass
    real_starts = update.census_starts
    try:
        update.census_starts = lambda: update.starts_sheet(book())
        assert update.confirmed('HOUST', [('2026-09-01', 1191.0), ('2026-10-01', 1309.0)])[0] and 'the Census Bureau gives 1309 for 2026-10, not 1903' in update.confirmed('HOUST', [('2026-10-01', 1903.0)])[1]
    finally:
        update.census_starts = real_starts
    # industrial production from the Federal Reserve Board: the monthly tables and the tables of the annual revision, as they
    # stood in November 2026, when FRED already carried the revision and the monthly tables did not. FRED must match one in full
    monthly = ['"B50001: Total index"', '"B50001"        2025     100.0647  101.0993  101.0404  101.1279  100.9655  101.4785  101.8940  101.6247  101.6680  101.2195  101.0344  101.4941', '"B50001"        2026     101.0388  101.9053  101.7336  102.5768  102.6925  102.9673  103.1675  103.0954  103.8458  103.3954']
    revised = ['"B50001"        2025     100.3001  100.8885  100.9221  100.8063  100.5608  101.0358  101.2766  100.9114  100.9893  100.5732  100.4411  100.7055', '"B50001"        2026     100.3329  101.0208  101.1593  101.6393  101.7781  101.9827  102.2082  102.0644  102.6785  102.2421']
    assert update.production_lines(monthly)['2026-10-01'] == 103.3954 and len(update.production_lines(monthly)) == 22
    try:
        update.lines = lambda url, keep, timeout=120: revised if 'Revisions/Current' in url else monthly
        assert [t['2026-10-01'] for t in update.fed_production()] == [103.3954, 102.2421]
        assert update.confirmed('INDPRO', [('2026-09-01', 102.6785), ('2026-10-01', 102.2421)])[0] and update.confirmed('INDPRO', [('2026-09-01', 103.8458), ('2026-10-01', 103.3954)])[0]
        ok, words = update.confirmed('INDPRO', [('2026-09-01', 103.8458), ('2026-10-01', 102.2421)]); assert not ok and 'the Federal Reserve Board gives' in words        # one month from each set is neither
        assert not update.confirmed('INDPRO', [('2026-10-01', 112.2421)])[0] and not update.confirmed('INDPRO', [('2026-11-01', 102.0)])[0]
        def no_revision(url, keep, timeout=120):
            if 'Revisions/Current' in url: raise urllib.error.HTTPError(url, 404, 'not found', {}, None)
            return monthly
        update.lines = no_revision; assert len(update.fed_production()) == 1
    finally:
        update.lines = real_lines
    # the Bureau's answer is read as it is sent: months only, a missing month left out, a refusal an error
    answer = lambda data, status='REQUEST_SUCCEEDED', sid='LNS14000000': (lambda url, body: json.dumps({'status': status, 'message': ['daily threshold reached'] if status != 'REQUEST_SUCCEEDED' else [], 'Results': {'series': [{'seriesID': sid, 'data': data}]}}))
    rows = [{'year': '2026', 'period': 'M11', 'value': '14.8'}, {'year': '2026', 'period': 'M10', 'value': '-'}, {'year': '2026', 'period': 'M09', 'value': '4.2'}, {'year': '2026', 'period': 'M13', 'value': '5.0'}]
    assert update.bls('LNS14000000', 2026, 2026, answer(rows)) == {'2026-11-01': 14.8, '2026-09-01': 4.2}
    for bad in (answer(rows, 'REQUEST_NOT_PROCESSED'), answer(rows, sid='CES0000000001')):
        try: update.bls('LNS14000000', 2026, 2026, bad); assert False
        except ConnectionError: pass


def test_the_archive_is_written_once():
    pr = json.load(open(os.path.join(HERE, 'projection_2028.json')))
    import datetime
    t = datetime.datetime(2030, 1, 7, 12, 0, 0, tzinfo=datetime.timezone.utc)
    real = update.ARCHIVE
    try:
        update.ARCHIVE = tempfile.mkdtemp()
        first = update.archive(pr, {'held': []}, t)
        assert first == '2030-01-07T120000Z.json'
        kept = json.load(open(os.path.join(update.ARCHIVE, first)))
        assert kept['figures']['monthly'][0][0] == 'observation_date' and kept['assumptions']['settled'] and kept['model']['engine'] and kept['inputs']['locked_keys.csv']
        assert update.archive(pr, {'held': []}, t + datetime.timedelta(days=7)) is None, 'nothing changed, so nothing is archived'
        before = open(os.path.join(update.ARCHIVE, first)).read()
        later = copy.deepcopy(pr); k = sorted(later['keys'])[0]
        was = later['keys'][k]['p']; later['keys'][k]['p'] = 0.9 if was < 0.5 else 0.1
        second = update.archive(later, {'held': []}, t + datetime.timedelta(days=14))
        assert second and second != first and open(os.path.join(update.ARCHIVE, first)).read() == before
        try:
            update.archive(pr, {'held': []}, t + datetime.timedelta(days=14))                     # the same time stamp again
        except FileExistsError:
            pass
        else:
            raise AssertionError('an archive file was rewritten')
        index = json.load(open(os.path.join(update.ARCHIVE, 'index.json')))
        assert [e['file'] for e in index] == [first, second] and index[0]['changes'] == ['The first archived run.']
        assert any(k in line and 'now leans' in line for line in index[1]['changes']), index[1]['changes']
    finally:
        update.ARCHIVE = real


def test_changes_are_explained():
    old = {'keys': {'A05': {'p': 0.40, 'note': ''}, 'B04': {'p': 0.30, 'note': ''}, 'E05': {'p': 0.7, 'note': ''}}, 'data_through': {'monthly': 'October 2026', 'quarterly': '2026 Q3'}, 'engine': '1'}
    new = {'keys': {'A05': {'p': 0.56, 'note': ''}, 'B04': {'p': 0.0, 'note': 'It was 4.0% in January 2025 and 4.4% in June 2028.', 'landed': True}},
           'data_through': {'monthly': 'November 2026', 'quarterly': '2026 Q3'}, 'engine': '1'}
    got = update.changes(old, new, {'A05': 'Unemployment is lower than a year ago', 'B04': 'Unemployment is lower than when the term began', 'E05': 'The nominee won New Hampshire'})
    assert got[0] == 'Monthly figures now run through November 2026 (were October 2026).'
    assert 'E05 (The nominee won New Hampshire) was settled.' in got
    assert any(line.startswith('B04') and 'landed: no' in line for line in got) and any(line.startswith('A05') and 'now leans yes: 56%, from 40%' in line for line in got)


def test_the_economy_is_read_when_a_release_could_be_out():
    import datetime
    at = lambda d, h: datetime.datetime(2026, 12, d, h, 7, tzinfo=update.ET)           # December 7, 2026 is a Monday
    assert all(update.economy_due(at(7, h), False) for h in (8, 9, 10, 11, 14, 20))    # the morning releases and the two fallbacks
    assert not any(update.economy_due(at(7, h), False) for h in (0, 3, 7, 12, 13, 15, 19, 23))
    assert [h for h in range(24) if update.economy_due(at(12, h), False)] == [14, 20]    # a Saturday: the fallbacks only
    assert update.economy_due(at(12, 3), True) and update.economy_due(at(12, 3), False, force=True)       # the first run of a day, and a run asked for


def test_reading_the_same_figures_again_changes_nothing():
    """The fingerprint moves with a figure and not with the date a file was fetched."""
    real = (update.HERE, update.INPUTS)
    try:
        root = tempfile.mkdtemp(); os.makedirs(os.path.join(root, 'data'))
        write = lambda name, text: open(os.path.join(root, 'data', name), 'w').write(text)
        update.HERE = root; update.INPUTS = ['data/latest.json', 'data/approval_polls.json', 'data/quarterly.csv']
        polls = [{'id': 1, 'approve': 40, 'disapprove': 55}]
        write('latest.json', json.dumps({'as_of': '2026-12-07', 'sp500': {'date': '2026-12-04', 'value': 7000.0}}))
        write('approval_polls.json', json.dumps({'source': 'x', 'fetched': '2026-12-07', 'polls': polls})); write('quarterly.csv', 'observation_date,A\n2026-07-01,2.1\n')
        base = update.fingerprint('2026-12-07', [])
        write('latest.json', json.dumps({'as_of': '2026-12-08', 'sp500': {'date': '2026-12-04', 'value': 7000.0}}))
        write('approval_polls.json', json.dumps({'source': 'x', 'fetched': '2026-12-08', 'polls': polls}))
        assert update.fingerprint('2026-12-07', []) == base                                        # fetched again, nothing in it new
        moved = lambda: [k for k, v in update.fingerprint('2026-12-07', []).items() if v != base[k]]
        write('approval_polls.json', json.dumps({'source': 'x', 'fetched': '2026-12-08', 'polls': polls + [{'id': 2, 'approve': 41, 'disapprove': 54}]}))
        assert moved() == ['data/approval_polls.json']                                             # a new poll
        write('latest.json', json.dumps({'as_of': '2026-12-08', 'sp500': {'date': '2026-12-07', 'value': 7010.0}}))
        assert moved() == ['data/latest.json', 'data/approval_polls.json']                         # a new closing price
        write('quarterly.csv', 'observation_date,A\n2026-07-01,2.3\n')
        assert 'data/quarterly.csv' in moved()                                                     # a revised figure
        assert [k for k, v in update.fingerprint('2026-12-08', []).items() if v != update.fingerprint('2026-12-07', [])[k]] == ['day']
        assert [k for k, v in update.fingerprint('2026-12-07', ['UNRATE']).items() if v != update.fingerprint('2026-12-07', [])[k]] == ['held back']
        here, site = update.fingerprint('2026-12-07', []), update.ADDRESS.SITE
        try:                                                                                        # the repository renamed: the site moves
            update.ADDRESS.SITE = 'https://ka82205.github.io/another-name/'
            assert [k for k, v in update.fingerprint('2026-12-07', []).items() if v != here[k]] == ['address']
        finally:
            update.ADDRESS.SITE = site
    finally:
        update.HERE, update.INPUTS = real


def test_a_projection_is_archived_only_when_it_says_something_new():
    pr = json.load(open(os.path.join(HERE, 'projection_2028.json')))
    same = copy.deepcopy(pr); same['as_of'] = 'another day'; same['data_through']['prices'] = '2031-01-01'
    k = sorted(same['keys'])[0]; same['keys'][k]['p'] = round(pr['keys'][k]['p'] + (0.004 if pr['keys'][k]['p'] < 0.49 or pr['keys'][k]['p'] >= 0.5 else -0.004), 3)
    assert not update.differs(pr, same)                                                            # another day, a price tick, odds that moved by less than a point
    for change in (lambda p: p['keys'][k].update(p=round(pr['keys'][k]['p'] + (0.02 if pr['keys'][k]['p'] < 0.9 else -0.02), 3)), lambda p: p['keys'][k].update(landed=True),
                   lambda p: p['index'].update(mean=pr['index']['mean'] + 0.001), lambda p: p['likely'].update(in_favor=pr['likely']['in_favor'] + 1),
                   lambda p: p['data_through'].update(monthly='another month'), lambda p: p.update(engine='another'), lambda p: p['keys'].pop(k)):
        other = copy.deepcopy(pr); change(other)
        assert update.differs(pr, other)
    lean = copy.deepcopy(pr); lean['keys'][k]['p'] = 0.497; flip = copy.deepcopy(lean); flip['keys'][k]['p'] = 0.502
    assert update.differs(lean, flip)                                                              # a key that changes its lean, however small the move


def test_when_a_run_ends_as_failed():
    import datetime
    today = datetime.date(2026, 12, 8); ok = {'economy': '2026-12-08', 'polls': '2026-12-08'}
    assert update.alarm([], [], ok, today, True) is None and update.alarm([], ['UNRATE'], ok, today, False) is None
    assert 'failed a check' in update.alarm(['UNRATE'], [], ok, today, False)                      # first held back: at once
    assert update.alarm(['UNRATE'], ['UNRATE'], ok, today, False) is None                          # still held an hour later: not again
    assert 'failed a check' in update.alarm(['UNRATE'], ['UNRATE'], ok, today, True)               # still held the next morning: once a day
    assert 'failed a check' in update.alarm(['UNRATE', 'HOUST'], ['UNRATE'], ok, today, False)     # a second figure held back: at once
    assert 'failed a check' in update.alarm(['UNRATE'], ['UNRATE'], ok, today, False, force=True)  # a run asked for by hand
    late = {'economy': '2026-12-06', 'polls': '2026-12-08'}
    assert update.alarm([], [], late, today, False) is None and 'economy' in update.alarm([], [], late, today, True)      # out of reach two days: the day's first run says so
    assert update.alarm([], [], {'economy': '2026-12-07', 'polls': '2026-12-07'}, today, True) is None and update.alarm([], [], {}, today, True) is None
    # a key held: when it is first held, then once a day; an outlook older than the latest survey: on Mondays
    assert 'Held: E05' in update.alarm([], [], ok, today, False, keys_held=['E05']) and update.alarm([], [], ok, today, False, keys_held=['E05'], keys_held_before=['E05']) is None
    assert 'Held: E05' in update.alarm([], [], ok, today, True, keys_held=['E05'], keys_held_before=['E05'])
    monday, tuesday = datetime.date(2027, 3, 1), datetime.date(2027, 3, 2)
    assert 'Survey' in update.alarm([], [], {}, monday, True, stale=True) and update.alarm([], [], {}, tuesday, True, stale=True) is None and update.alarm([], [], {}, monday, False, stale=True) is None


def test_a_call_that_changes_is_something_new():
    pr = json.load(open(os.path.join(HERE, 'projection_2028.json')))
    text = {k: k for k in pr['calls']}
    held = copy.deepcopy(pr); held['calls']['E05'].update(status='held', why='Late.')
    assert update.differs(pr, held) and any('E05' in line and 'held' in line for line in update.changes(pr, held, text))
    final = copy.deepcopy(pr); final['calls']['D01']['final'] = True
    assert update.differs(pr, final) and any('D01' in line and 'final' in line for line in update.changes(pr, final, text))
    fixed = copy.deepcopy(pr); fixed['calls']['D01']['value'] = True
    assert update.differs(pr, fixed) and any('corrected' in line for line in update.changes(pr, fixed, text))
    stale = copy.deepcopy(pr); stale['outlook_from']['stale'] = True
    assert update.differs(pr, stale) and any('survey' in line for line in update.changes(pr, stale, text))
    assert not update.differs(pr, copy.deepcopy(pr)) and update.changes(pr, copy.deepcopy(pr), text) == []


if __name__ == '__main__':
    test_checks(); test_history_is_let_be_and_new_figures_are_not(); test_a_missing_value_is_not_a_zero(); test_a_failed_series_keeps_its_figures(); test_a_real_shock_passes_when_the_agency_gives_the_same_figure(); test_the_archive_is_written_once(); test_changes_are_explained()
    test_the_economy_is_read_when_a_release_could_be_out(); test_reading_the_same_figures_again_changes_nothing(); test_a_projection_is_archived_only_when_it_says_something_new(); test_a_call_that_changes_is_something_new(); test_when_a_run_ends_as_failed()
    print('ok (checks, held figures, the archive, when a run is made and when it ends as failed)')
