"""The update. It is run every hour: it reads what could have changed, checks it, and reruns the 2028 run-ahead only if a
figure the run-ahead reads is new.

    python update.py                 read, check, and if anything is new: run, archive, build
    python update.py --force         read every source and run, whether or not anything is new
    python update.py --offline       no reading: run, archive and build from the figures already here
    python update.py --trust UNRATE  accept a series even though it failed a check (after looking at it)

A second source
    A figure of the Bureau of Labor Statistics (unemployment, payrolls, factory jobs, consumer prices, hourly pay) that is held
    only for its size is compared with the Bureau's own public service. If the Bureau gives the same figures, it is let in
    and the run says so. See SECOND below.

What it reads, and when
    VoteHub (api.votehub.com)    polls of presidential approval: on every run
    Philadelphia Fed             the Survey of Professional Forecasters' table of median forecasts, for the outlook
                                 (outlook.py): with the economic series. Only a later survey replaces the outlook
    FRED and the Philadelphia    the figures for the forecast's two rules about the economy (economy_rules.py): consumer
    Fed, for the forecast        prices, unemployment, real GDP per person and the population, and every survey of
                                 forecasters since 1968, with the economic series
    FRED (fred.stlouisfed.org)   twelve monthly series, five quarterly series, the latest S&P 500 and oil price, and the
                                 Philadelphia Fed's coincident index for each of the 50 states: when a release could have
                                 come out (economy_due below), and on the first run of every day

When it runs the model again
    After reading, every file the run-ahead reads is fingerprinted and compared with the fingerprints of the last run
    (data/fingerprint.json). If none differs and the day is the same, the run stops there: nothing is recalculated and
    nothing is saved. The first run of each day always goes through, so the page's date and its 30-day windows keep up.

The rules it keeps
    A figure that fails a check, and that its own agency does not confirm, is not used. The last good figure stays, the run says so, and the run ends as failed
    so that somebody looks: at once when a figure is first held back, and then once a day until it is settled. A source
    that cannot be reached is tried again on the next run and reported once a day if it stays out of reach.
    Nothing is ever filled in, and a key with missing figures stays open: it never becomes "no".
    Every run whose projection differs from the last one kept is written to archive/ under its own time stamp, with the
    figures, assumptions and versions behind it. Archive files are never rewritten.
"""
import csv, datetime, hashlib, io, json, os, re, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import outlook as OUT                                  # noqa: E402
import facts as FACTS                                  # noqa: E402
import primaries as PRIMARIES                          # noqa: E402
import economy_rules as ER                             # noqa: E402
import forecast as FC                                  # noqa: E402
import site_address as ADDRESS                         # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, 'data')
ARCHIVE = os.path.join(HERE, 'archive')
FRED = 'https://fred.stlouisfed.org/graph/fredgraph.csv'
FRED_API = 'https://api.stlouisfed.org/fred/series/observations'
VOTEHUB = 'https://api.votehub.com/polls?poll_type=approval&subject=donald-trump'
AGENT = {'User-Agent': 'misery-and-momentum/1.0 (update)'}
FIRST = '2025-12-01'                                   # the first month kept in data/latest_monthly.csv
ET = ZoneInfo('America/New_York')
# When the economic series are read. The statistical agencies publish at 8:30 and 10:00 in the morning, Eastern time, on
# working days, and FRED carries a new figure within the hour. The other hours are there in case a release is late, falls
# on another day, or a morning run did not start.
RELEASE_HOURS = (8, 9, 10, 11)                         # Monday to Friday
FALLBACK_HOURS = (14, 20)                              # every day
OUT_OF_REACH_DAYS = 2                                  # a source not read for this many days is reported on the day's first run

# series: (lowest and highest believable value, the largest believable change in a NEW figure from the one before it, the
# largest believable REVISION to a figure already held). Changes are fractions unless marked 'points'.
#   - Every figure read, new or old, must lie inside the range.
#   - A figure for a date not held before must not differ from the figure before it by more than the second limit.
#   - A figure already held must not have moved by more than the third limit. It is not compared with its neighbours again:
#     the swings of 2020 and 2021 are in the tables already, and what matters for them is that they have not changed much.
# So the limits on new figures can be tight without tripping over history. They are there to catch a broken download or a
# changed unit, not to judge the economy: a real move as large as spring 2020 would be held back too, and let in with --trust
# after somebody has looked at it.
MONTHLY = {
    'UNRATE': ((2, 16), ('points', 2.0), ('points', 0.4)),            'PAYEMS': ((120000, 200000), 0.03, 0.01),
    'MANEMP': ((9000, 16000), 0.05, 0.02),                             'CPIAUCSL': ((250, 500), 0.03, 0.01),
    'INDPRO': ((70, 140), 0.08, 0.04),                                 'DPCERA3M086SBEA': ((90, 180), 0.06, 0.03),
    'CES0600000008': ((25, 60), 0.04, 0.02),                           'HOUST': ((400, 2500), 0.45, 0.15),
    'UMCSENT': ((30, 115), ('points', 20), ('points', 6)),             'MCOILWTICO': ((10, 250), 0.6, 0.02),
    'SP500': ((2000, 20000), 0.35, 0.01),                              'ICSA': ((120000, 7000000), 2.0, 0.08),
}
AVERAGED = ('SP500', 'ICSA')                           # daily and weekly series, averaged by month: only finished months are kept
QUARTERLY = {
    # growth rates, annualised. The ranges take in 2020 and 2021 (output -28 and +35; income +59), which are held already.
    'A191RL1Q225SBEA': ((-40, 40), ('points', 12), ('points', 4)),    'A067RL1Q156SBEA': ((-40, 65), ('points', 30), ('points', 6)),
    # levels: people in thousands, dollars per person. A new quarter sits within a few percent of the one before, so a figure
    # in other units (millions, or dollars in place of thousands) cannot pass.
    'B230RC0Q173SBEA': ((320000, 370000), 0.005, 0.005),               'A939RX0Q048SBEA': ((55000, 90000), 0.03, 0.03),
    'A229RX0Q048SBEA': ((40000, 70000), 0.04, 0.04),
}
DAILY = {'sp500': ('SP500', (2000, 20000), 0.30), 'oil': ('DCOILWTICO', (10, 250), 0.45)}
# the Philadelphia Fed's coincident index for each state (FRED series ALPHCI to WYPHCI). These indexes are re-estimated, so past months move.
STATES = ['AL', 'AK', 'AZ', 'AR', 'CA', 'CO', 'CT', 'DE', 'FL', 'GA', 'HI', 'ID', 'IL', 'IN', 'IA', 'KS', 'KY', 'LA', 'ME', 'MD', 'MA', 'MI', 'MN', 'MS', 'MO', 'MT', 'NE', 'NV', 'NH', 'NJ',
          'NM', 'NY', 'NC', 'ND', 'OH', 'OK', 'OR', 'PA', 'RI', 'SC', 'SD', 'TN', 'TX', 'UT', 'VT', 'VA', 'WA', 'WV', 'WI', 'WY']
STATE_RULE = ((40, 500), 0.06, 0.12)


class Held(Exception):
    """A figure that failed a check. It is not used. `size` is set when the figure failed for how large it is (outside its
    range, too big a step, too big a revision) and for no other reason: those are the failures a second source can settle."""
    size = False


def too_large(words):
    err = Held(words); err.size = True
    return err


DOWN = {}                                              # hosts that did not answer in this run: they are not asked again
THIRD, SEATS = FACTS.refresh_third, FACTS.refresh_seats   # the tests put files in their place
NOMINATIONS = PRIMARIES.refresh                        # the nomination keys (E04 to E07): read, not typed. The tests put a stand-in in its place
SURVEY = OUT.fetch                                     # how the Survey of Professional Forecasters is read (the tests put a file in its place)


def get(url, tries=3, wait=2.0, timeout=20):
    """Read a URL. A server error or a timeout is tried again; a request the server rejects (HTTP 4xx) is not. A host that
    fails to answer twice in a row is left alone for the rest of the run, so one dead source cannot hold the run up."""
    host = urllib.parse.urlsplit(url).netloc
    if DOWN.get(host, 0) >= 2:
        raise ConnectionError(f'{host} did not answer earlier in this run')
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=timeout) as r:
                text = r.read().decode('utf-8-sig')
            DOWN[host] = 0
            return text
        except urllib.error.HTTPError as err:
            if (err.code < 500 and err.code != 429) or attempt == tries - 1:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            if attempt == tries - 1:
                DOWN[host] = DOWN.get(host, 0) + 1
                raise
        time.sleep(wait * 2 ** attempt)


def fred(series, start, monthly_average=False):
    """[(YYYY-MM-DD, value)] for one FRED series. A missing value ('.' or blank) is left out, never read as zero.
    With a key in FRED_API_KEY the series is read from FRED's API; without one, from the download link behind its charts."""
    key = os.environ.get('FRED_API_KEY', '').strip()
    if key:
        q = {'series_id': series, 'api_key': key, 'file_type': 'json', 'observation_start': start}
        if monthly_average:
            q.update(frequency='m', aggregation_method='avg')
        obs = json.loads(get(FRED_API + '?' + urllib.parse.urlencode(q)))['observations']
        pairs = [(o['date'], o['value']) for o in obs]
    else:
        url = f'{FRED}?id={series}&cosd={start}' + ('&fq=Monthly&fam=avg' if monthly_average else '')
        rows = list(csv.reader(io.StringIO(get(url))))
        if not rows or len(rows[0]) != 2 or rows[0][1].strip() != series:
            raise Held(f'{series}: the download is not a table of this series (first line: {rows[0] if rows else "empty"})')
        pairs = [(r[0], r[1]) for r in rows[1:] if len(r) == 2]
    out = []
    for d, v in pairs:
        if v.strip() not in ('', '.'):
            datetime.date.fromisoformat(d); out.append((d, float(v)))
    return out


def moved(a, b, limit):
    """Is the change from a to b larger than the limit? The limit is a fraction, or ('points', n) for an absolute change."""
    return abs(b - a) > limit[1] if isinstance(limit, tuple) else abs(b / a - 1) > limit


def check(series, new, held, rule, step_months):
    """Check a freshly read series against its limits and against the figures already held. Raises Held with the reason.
    See the note above MONTHLY for the three limits and what each is applied to."""
    (low, high), step, revision = rule
    if not new:
        raise Held(f'{series}: nothing was read')
    dates = [d for d, _ in new]
    if dates != sorted(set(dates)):
        raise Held(f'{series}: the dates are out of order or repeated')
    months = lambda a, b: (int(b[:4]) * 12 + int(b[5:7])) - (int(a[:4]) * 12 + int(a[5:7]))
    before = None
    for d, v in new:
        if v != v or not low <= v <= high:                                  # v != v: not a number
            raise too_large(f'{series}: {v:g} for {d[:7]} is outside {low:g} to {high:g}')
        if d in held:
            if moved(held[d], v, revision):
                raise too_large(f'{series}: {d[:7]} was {held[d]:g} and now reads {v:g}, a larger revision than this series gets')
        elif before is not None and months(before[0], d) <= 3 * step_months:
            gap = max(1, round(months(before[0], d) / step_months))          # a figure after a missing month or two may have moved that much more
            limit = ('points', step[1] * gap) if isinstance(step, tuple) else step * gap
            if moved(before[1], v, limit):
                raise too_large(f'{series}: {before[1]:g} in {before[0][:7]} to {v:g} in {d[:7]} is a larger change than a new figure of this series makes')
        before = (d, v)
    if held and months(max(dates), max(held)) > step_months:               # one step behind is allowed: a first reading entered by hand
        raise Held(f'{series}: the download stops at {max(dates)[:7]}, well before the figures already held ({max(held)[:7]})')


# A second source for a figure too large to pass. The Bureau of Labor Statistics publishes these five series itself, and its
# own public service gives them without FRED in between. A figure that failed only for its size, and that the Bureau gives
# as FRED does for every month read, is the published figure: it is let in, and the report says so. This is how a real shock
# passes without anyone starting a run by hand. A figure the Bureau gives differently, or does not give, stays held.
# The same is done for consumer sentiment (the University of Michigan's own table), real spending and the quarterly accounts
# (the Bureau of Economic Analysis's flat files), the price of oil (the Energy Information Administration), jobless claims
# (the Department of Labor), share prices (a second copy of the daily closes), housing starts (the Census Bureau's own
# workbook, which needs no key) and industrial production (the Federal Reserve Board's own tables): SOURCES below.
# Every series now has one. A publisher may keep more than one set of figures at a time: after its annual revision the
# Board's monthly tables stay as last released until the next monthly release, while FRED carries the revised figures at
# once. So the Board is read in both places, and FRED must match one of them in full.
BLS = 'https://api.bls.gov/publicAPI/v2/timeseries/data/'
SECOND = {'UNRATE': 'LNS14000000', 'PAYEMS': 'CES0000000001', 'MANEMP': 'CES3000000001', 'CPIAUCSL': 'CUSR0000SA0', 'CES0600000008': 'CES0600000008'}


def bls(series, first_year, last_year, post=None):
    """{YYYY-MM-01: value} for one Bureau of Labor Statistics series, from the Bureau's public service. A month the Bureau
    marks as missing is left out. With a key in BLS_API_KEY the daily allowance is larger; none is needed."""
    body = {'seriesid': [series], 'startyear': str(first_year), 'endyear': str(last_year)}
    if os.environ.get('BLS_API_KEY', '').strip():
        body['registrationkey'] = os.environ['BLS_API_KEY'].strip()
    if post is None:
        def post(url, data):
            req = urllib.request.Request(url, data=json.dumps(data).encode(), headers=dict(AGENT, **{'Content-Type': 'application/json'}))
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode('utf-8-sig')
    got = json.loads(post(BLS, body))
    if got.get('status') != 'REQUEST_SUCCEEDED' or not got.get('Results', {}).get('series'):
        raise ConnectionError('; '.join(got.get('message') or [])[:120] or str(got.get('status')))
    one = got['Results']['series'][0]
    if one.get('seriesID') != series:
        raise ConnectionError(f"asked for {series}, was given {one.get('seriesID')}")
    out = {}
    for o in one.get('data') or []:
        if re.fullmatch(r'M(0[1-9]|1[0-2])', o.get('period') or ''):
            try: out[f"{int(o['year'])}-{o['period'][1:]}-01"] = float(o['value'])
            except (TypeError, ValueError): pass
    return out


def lines(url, keep, timeout=120):
    """The lines of a large public file that start with one of `keep`, read as they arrive."""
    out = []
    with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=timeout) as r:
        for raw in r:
            line = raw.decode('utf-8', 'replace')
            if line.startswith(keep): out.append(line.rstrip())
    return out


def umich():
    """{YYYY-MM-01: value} for the University of Michigan's index of consumer sentiment, from the survey's own table."""
    months = {m: i for i, m in enumerate(('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'), 1)}; out = {}
    for r in csv.reader(io.StringIO(get('https://www.sca.isr.umich.edu/files/tbmics.csv'))):
        if len(r) >= 3 and r[0].strip() in months and r[1].strip().isdigit():
            try: out[f'{int(r[1])}-{months[r[0].strip()]:02d}-01'] = float(r[2])
            except ValueError: pass
    return out


def bea(code, quarterly):
    """{YYYY-MM-01: value} for one series of the national accounts, from the Bureau of Economic Analysis's own flat files
    (a quarter is dated by its first month, as FRED dates it). The files are large and are read only when a figure is held."""
    url = 'https://apps.bea.gov/national/Release/TXT/NipaData' + ('Q' if quarterly else 'M') + '.txt'; out = {}
    for line in lines(url, (code + ',',), timeout=300):
        r = next(csv.reader([line]))
        m = re.fullmatch(r'(\d{4})(Q([1-4])|M(\d\d))', r[1].strip()) if len(r) >= 3 else None
        if m:
            try: out[f"{m.group(1)}-{(3 * int(m.group(3)) - 2) if m.group(3) else int(m.group(4)):02d}-01"] = float(r[2].replace(',', ''))
            except ValueError: pass
    return out


def eia_oil():
    """{YYYY-MM-01: dollars} for West Texas Intermediate by month, from the Energy Information Administration's own table:
    one row a year, twelve months across."""
    page = get('https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?n=PET&s=RWTC&f=M'); out = {}
    for year, rest in re.findall(r"<td class='B4'>(?:&nbsp;)*\s*(\d{4})</td>(.*?)</tr>", page, flags=re.S):
        for m, v in enumerate(re.findall(r"<td class='B3'>\s*([\d.]*)\s*</td>", rest)[:12], 1):
            if v: out[f'{year}-{m:02d}-01'] = float(v)
    return out


def by_month(pairs):
    """{YYYY-MM-01: mean} of dated figures, each counted in the month of its date."""
    got = {}
    for d, v in pairs: got.setdefault(d[:7] + '-01', []).append(v)
    return {k: sum(v) / len(v) for k, v in got.items()}


def dol_claims(first_year, last_year):
    """{YYYY-MM-01: mean} of the weekly initial claims for unemployment insurance, seasonally adjusted, from the Department of
    Labor's own report, each week counted in the month it ended, as FRED's monthly average counts it."""
    body = urllib.parse.urlencode({'level': 'us', 'final_yr': last_year, 'strtdate': first_year, 'enddate': last_year, 'filetype': 'xml', 'submit': 'Submit'}).encode()
    req = urllib.request.Request('https://oui.doleta.gov/unemploy/wkclaims/report.asp', data=body, headers=dict(AGENT, **{'Content-Type': 'application/x-www-form-urlencoded'}))
    with urllib.request.urlopen(req, timeout=40) as r: page = r.read().decode('utf-8', 'replace')
    weeks = re.findall(r'<weekEnded>(\d\d)/(\d\d)/(\d{4})</weekEnded>\s*<InitialClaims>.*?<SA>([\d,]+)</SA>', page, flags=re.S)
    return by_month((f'{y}-{m}-{d}', float(v.replace(',', ''))) for m, d, y, v in weeks)


def market_closes():
    """{YYYY-MM-01: mean} of the S&P 500's daily closes, from Yahoo Finance's chart service. The index's owner offers no free
    feed, so this is a second copy of the same closes, not the publisher's own: enough to tell a real fall from a broken file."""
    d = json.loads(get('https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?range=2y&interval=1d'))['chart']['result'][0]
    day = lambda ts: (datetime.datetime.fromtimestamp(ts, datetime.timezone.utc) - datetime.timedelta(hours=5)).strftime('%Y-%m-%d')
    return by_month((day(ts), float(c)) for ts, c in zip(d['timestamp'], d['indicators']['quote'][0]['close']) if c is not None)


def census_starts():
    """{YYYY-MM-01: thousands} of new privately-owned housing units started, seasonally adjusted at an annual rate, from the
    Census Bureau's own workbook of the whole series. No key is needed. The sheet is checked for what it says it is."""
    import openpyxl
    with urllib.request.urlopen(urllib.request.Request('https://www.census.gov/construction/nrc/xls/starts_cust.xlsx', headers=AGENT), timeout=60) as r:
        data = r.read(8_000_000)
    return starts_sheet(openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True))


def starts_sheet(book):
    sheet = next((ws for ws in book.worksheets if ws.title.strip().lower() == 'seasonally adjusted'), None)
    if sheet is None:
        raise ValueError('the workbook has no sheet named "Seasonally Adjusted"')
    rows = list(sheet.iter_rows(values_only=True)); head = ' '.join(str(c) for r in rows[:6] for c in r if c is not None).lower()
    if 'housing units started' not in head or 'seasonally adjusted annual rate' not in head or not any(r and str(r[0]).strip() == 'Month' and str(r[1]).strip() == 'United States' for r in rows[:6]):
        raise ValueError('the sheet is not laid out as the housing starts table is')
    return {r[0].strftime('%Y-%m-01'): float(r[1]) for r in rows if r and isinstance(r[0], (datetime.datetime, datetime.date)) and isinstance(r[1], (int, float))}


G17 = 'https://www.federalreserve.gov/releases/g17/'


def fed_production():
    """[{YYYY-MM-01: index}, ...] for total industrial production, seasonally adjusted, from the Federal Reserve Board's own
    tables: the monthly release, and the tables of its latest annual revision, which for a few weeks each year are the
    newer of the two. One year a line, twelve months across."""
    out = []
    for where in ('ipdisk/ip_sa.txt', 'Revisions/Current/ipdisk/ip_sa.txt'):
        try:
            got = production_lines(lines(G17 + where, ('"B50001"',), timeout=180))
        except urllib.error.HTTPError as err:
            if err.code == 404 and out: continue            # no revision on file
            raise
        if got: out.append(got)
    if not out:
        raise ValueError('no line of the total index was found')
    return out


def production_lines(rows):
    out = {}
    for line in rows:
        p = line.split()
        if len(p) >= 3 and p[0] == '"B50001"' and re.fullmatch(r'(19|20)\d\d', p[1]):
            for m, v in enumerate(p[2:14], 1):
                try: out[f'{p[1]}-{m:02d}-01'] = float(v)
                except ValueError: pass
    return out


# series: (who publishes it, how it is read there, how closely the two must agree as a share of the figure)
SOURCES = {**{k: ('the Bureau of Labor Statistics', (lambda a, b, v=v: SECOND_SOURCE(v, a, b)), 5e-5) for k, v in SECOND.items()},
           'UMCSENT': ('the University of Michigan', lambda a, b: umich(), 5e-5),
           'DPCERA3M086SBEA': ('the Bureau of Economic Analysis', lambda a, b: bea('DPCERA', False), 2e-4),
           'MCOILWTICO': ('the Energy Information Administration', lambda a, b: eia_oil(), 2e-3), 'ICSA': ('the Department of Labor', dol_claims, 3e-2),      # within 3%: the two average weeks into months a little differently; a real jump is many times that
            'SP500': ('Yahoo Finance (a second copy of the closes)', lambda a, b: market_closes(), 5e-3),
           'HOUST': ('the Census Bureau', lambda a, b: census_starts(), 5e-4), 'INDPRO': ('the Federal Reserve Board', lambda a, b: fed_production(), 5e-5),
           **{k: ('the Bureau of Economic Analysis', (lambda a, b, c=c: bea(c, True)), 2e-4) for k, c in (('A191RL1Q225SBEA', 'A191RL'), ('A067RL1Q156SBEA', 'A067RL'), ('B230RC0Q173SBEA', 'B230RC'), ('A939RX0Q048SBEA', 'A939RX'), ('A229RX0Q048SBEA', 'A229RX'))}}
SECOND_SOURCE = bls                                    # the tests put a table in its place


def confirmed(series, new):
    """Does the agency that publishes this series give the figures FRED gave? (True or False, and the words for the report.)
    Every month or quarter read from FRED must be there and equal; one that differs, or is missing, and nothing is confirmed.
    A publisher that keeps two sets of figures at once (see fed_production) confirms if either set matches in full."""
    if series not in SOURCES or not new:
        return False, ''
    who, read, close = SOURCES[series]
    try:
        own = read(int(new[0][0][:4]), int(new[-1][0][:4]))
    except Exception as err:                            # noqa: BLE001
        return False, f'; {who} was not reached to compare ({type(err).__name__}: {str(err)[:80]})'
    words = ''
    for one in (own if isinstance(own, list) else [own]):
        missing = [d for d, _ in new if d not in one]
        if missing:
            words = words or f"; {who} has no figure for {missing[-1][:7]} to compare"; continue
        off = [(d, v, one[d]) for d, v in new if abs(v - one[d]) > close * max(1.0, abs(one[d]))]
        if off:
            d, v, o = off[-1]; words = f"; {who} gives {o:g} for {d[:7]}, not {v:g}"; continue
        return True, f"{who} gives the same {len(new)} figures"
    return False, words


def table(path):
    rows = list(csv.DictReader(open(path)))
    return rows, [c for c in rows[0] if c != 'observation_date']


def refresh_table(path, rules, today, trust, report, monthly):
    """Update one CSV of FRED series, column by column. A column that fails its check keeps the figures it had."""
    rows, cols = table(path)
    held = {c: {r['observation_date']: float(r[c]) for r in rows if r[c] != ''} for c in cols}
    step = 1 if monthly else 3
    this_month = today.strftime('%Y-%m-01')
    for c in cols:
        try:
            new = fred(c, FIRST if monthly else rows[0]['observation_date'], monthly and c in AVERAGED)
            if monthly and c in AVERAGED:
                new = [(d, v) for d, v in new if d < this_month]            # the month in progress is not a monthly average yet
            if c not in trust:
                try:
                    check(c, new, held[c], rules[c], step)
                except Held as err:
                    ok, words = confirmed(c, new) if err.size else (False, '')
                    if not ok:
                        raise Held(str(err) + words) from None
                    report.setdefault('confirmed', []).append(f'{err}. Let in: {words}')
            before = max(held[c]) if held[c] else None
            held[c].update(new)
            report['read'].append(c)
            if before is None or max(held[c]) > before:
                report['new'].append({'series': c, 'through': max(held[c])[:7], 'was': before and before[:7]})
        except Held as err:
            report['held'].append(str(err))
        except Exception as err:                                            # noqa: BLE001  the network fails in many ways
            report['failed'].append(f'{c}: could not be read ({type(err).__name__}: {err})')
    dates = sorted({d for c in cols for d in held[c]})
    with open(path, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n'); w.writerow(['observation_date'] + cols)
        for d in dates:
            w.writerow([d] + [('' if d not in held[c] else str(int(held[c][d])) if float(held[c][d]).is_integer() else repr(held[c][d])) for c in cols])


def refresh_prices(latest, today, trust, report):
    for name, (series, (low, high), jump) in DAILY.items():
        try:
            rows = fred(series, str(today - datetime.timedelta(days=45)))
            if not rows:
                raise Held(f'{series}: no price in the last 45 days')
            d, v = rows[-1]
            was = latest[name]['value']
            if series not in trust and (not low <= v <= high or abs(v / was - 1) > jump):
                raise Held(f'{series}: {v:g} on {d} against {was:g} held is not a believable price')
            if d >= latest[name]['date']:
                latest[name] = {'date': d, 'value': v}
            report['read'].append(series)
        except Held as err:
            report['held'].append(str(err))
        except Exception as err:                                            # noqa: BLE001
            report['failed'].append(f'{series}: could not be read ({type(err).__name__}: {err})')


def refresh_states(path, trust, report):
    """The state indexes, month by month for this term. A state that fails its check keeps the months it had."""
    held = {}
    for r in csv.DictReader(open(path)):
        if r['index'] != '':
            held.setdefault(r['state'], {})[r['month']] = float(r['index'])
    first = min(m for d in held.values() for m in d)
    before, bad = max(min(max(d) for d in held.values()), first), []
    for st in STATES:
        try:
            new = fred(st + 'PHCI', first + '-01')
            if 'states' not in trust:
                check(st + 'PHCI', new, {m + '-01': v for m, v in held[st].items()}, STATE_RULE, 1)
            held[st].update({d[:7]: v for d, v in new})
        except Held as err:
            bad.append(str(err))
        except Exception as err:                                            # noqa: BLE001
            bad.append(f'{st}PHCI: could not be read ({type(err).__name__}: {err})')
        time.sleep(0.15)
    with open(path, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n'); w.writerow(['state', 'month', 'index'])
        for st in STATES:
            for m in sorted(held[st]):
                w.writerow([st, m, f'{held[st][m]:.2f}'])
    if bad:
        report['failed' if all('could not be read' in b for b in bad) else 'held'].append(f'state indexes: {len(bad)} of {len(STATES)} states not updated; the first: {bad[0]}')
    else:
        report['read'].append('state indexes')
    through = min(max(d) for d in held.values())                            # the last month that every state has
    if through > before:
        report['new'].append({'series': 'state indexes', 'through': through, 'was': before})


def trim(p):
    a = {str(x.get('choice', '')).lower(): x.get('pct') for x in p.get('answers') or []}
    return {'id': p.get('id'), 'pollster': p.get('pollster'), 'start': p.get('start_date'), 'end': p.get('end_date'), 'population': p.get('population'),
            'n': p.get('sample_size'), 'approve': a.get('approve'), 'disapprove': a.get('disapprove'), 'internal': bool(p.get('internal')), 'url': p.get('url')}


def refresh_polls(path, today, trust, report):
    held = json.load(open(path))
    try:
        data = json.loads(get(VOTEHUB))
        raw = data['polls'] if isinstance(data, dict) else data
        polls = [trim(p) for p in raw if p.get('poll_type') == 'approval' and p.get('subject') == 'Donald Trump']
        good = []
        for p in polls:                                                     # a poll that cannot be read is left out and counted, not guessed
            try:
                datetime.date.fromisoformat(p['end'])
                assert p['pollster'] and 0 <= p['approve'] <= 100 and 0 <= p['disapprove'] <= 100 and p['approve'] + p['disapprove'] <= 101
                good.append(p)
            except Exception:                                               # noqa: BLE001
                pass
        if 'polls' not in trust:
            if len(good) < 0.9 * len([p for p in held['polls'] if p['approve'] is not None]):
                raise Held(f'approval polls: {len(good)} readable polls, far fewer than the {len(held["polls"])} already held')
            if not any(p['population'] == 'a' for p in good):
                raise Held('approval polls: none of all adults')
        good.sort(key=lambda p: (p['end'], str(p['id'])))
        seen = {p['id'] for p in held['polls']}
        added = [p for p in good if p['id'] not in seen]
        json.dump({'source': held['source'], 'fetched': str(today), 'polls': good}, open(path, 'w'), separators=(',', ':'))
        report['read'].append('approval polls')
        if added:
            report['new'].append({'series': 'approval polls', 'added': len(added), 'of_all_adults': sum(1 for p in added if p['population'] == 'a')})
    except Held as err:
        report['held'].append(str(err))
    except Exception as err:                                                # noqa: BLE001
        report['failed'].append(f'approval polls: could not be read ({type(err).__name__}: {err})')


# ---------------------------------------------------------------------------------------------------------------- the archive
def sha(path):
    return hashlib.sha256(open(path, 'rb').read()).hexdigest()[:16]


INPUTS = ['data/latest_monthly.csv', 'data/quarterly.csv', 'data/latest.json', 'data/approval_polls.json', 'data/state_index_this_term.csv', 'data/outlook.json', 'data/third_candidates.json', 'locked_keys.csv',
          'run_2028.py', 'build.py', 'calls.py', 'data/congress_seats.csv', 'data/nh_primaries.csv', 'data/primaries.json',
          # the forecast: the two rules' figures, the forecasters' surveys, and the method
          *[f'data/economy/{sid}.csv' for sid in ER.SERIES], 'data/economy/spf.csv', 'economy_rules.py', 'forecast.py',
          # the site's page
          'site.html', 'make_site.py']


def vote(index):
    line = json.load(open(os.path.join(HERE, 'results.json')))['sure']['line']
    return round(line[0] + line[1] * index, 1)


def summary(pr):
    """The headline figures of one run."""
    return {'as_of': pr['as_of'], 'mean': pr['index']['mean'], 'median': pr['index']['median'], 'p25': pr['index']['p25'], 'p75': pr['index']['p75'],
            'above_half': pr['index']['above_half'], 'in_favor': pr['likely']['in_favor'], 'likely': pr['likely']['index'], 'vote': vote(pr['likely']['index']),
            'landed': sorted(k for k, v in pr['keys'].items() if v.get('landed')), 'open': len([k for k, v in pr['keys'].items() if not v.get('landed')])}


def changes(old, new, text):
    """What changed between two runs, in sentences. `text` gives each key's wording."""
    out = []
    lean = lambda p: 'yes' if p >= 0.5 else 'no'
    pct = lambda p: f'{100 * p:.0f}%'
    a, b = old.get('data_through') or {}, new.get('data_through') or {}
    if a.get('monthly') != b.get('monthly') and a.get('monthly'):
        out.append(f"Monthly figures now run through {b['monthly']} (were {a['monthly']}).")
    if a.get('quarterly') != b.get('quarterly') and a.get('quarterly'):
        out.append(f"Quarterly figures now run through {b['quarterly']} (were {a['quarterly']}).")
    if old.get('engine') and old.get('engine') != new.get('engine'):
        out.append(f"The run-ahead method changed (version {old['engine']} to {new['engine']}); see the change log.")
    oa, na = {k: v for k, v in (old.get('outlook') or {}).items()}, {k: v for k, v in (new.get('outlook') or {}).items()}
    drop = ('sp500_now', 'housing_starts', 'claims')
    diff = sorted(k for k in set(oa) | set(na) if k not in drop and oa.get(k) != na.get(k))
    if diff and oa:
        out.append('The outlook was revised: ' + ', '.join(d.replace('_', ' ') for d in diff) + '.')
    if (old.get('politics') or {}) != (new.get('politics') or {}) and old.get('politics'):
        out.append('The odds for the nomination and approval keys were revised.')
    ok, nk = old['keys'], new['keys']
    gone = sorted(k for k in ok if k not in nk)
    for k in gone:
        out.append(f"{k} ({text.get(k, k)}) was settled.")
    oc, nc = old.get('calls') or {}, new.get('calls') or {}
    for k in sorted(nc):                                 # the calls: a key held, a call revised before the close, a call made final
        a, b = oc.get(k), nc[k]
        if not a:
            continue
        if b['status'] == 'held' and a['status'] != 'held':
            out.append(f"{k} ({text.get(k, k)}) is held: {b.get('why', '')}")
        elif a['status'] == 'held' and b['status'] != 'held':
            out.append(f"{k} ({text.get(k, k)}) is no longer held.")
        elif a.get('value') is not None and b.get('value') is not None and a['value'] != b['value']:
            out.append(f"{k} ({text.get(k, k)}) was corrected to {'yes' if b['value'] else 'no'} on revised figures. {b.get('evidence', '')}")
        elif b.get('final') and not a.get('final'):
            out.append(f"{k} ({text.get(k, k)}) is final: {'yes' if b['value'] else 'no'}.")
    if (new.get('outlook_from') or {}).get('stale') and not (old.get('outlook_from') or {}).get('stale'):
        out.append('A newer survey of forecasters should be out; the outlook entered is the older one.')
    for k in sorted(nk):
        if nk[k].get('landed') and not (ok.get(k) or {}).get('landed'):
            out.append(f"{k} ({text.get(k, k)}) landed: {'yes' if nk[k]['p'] >= 0.5 else 'no'}. {nk[k]['note']}")
    flips = [k for k in sorted(nk) if k in ok and lean(ok[k]['p']) != lean(nk[k]['p']) and not nk[k].get('landed')]
    for k in flips:
        out.append(f"{k} ({text.get(k, k)}) now leans {lean(nk[k]['p'])}: {pct(nk[k]['p'])}, from {pct(ok[k]['p'])}.")
    big = sorted((k for k in nk if k in ok and k not in flips and not nk[k].get('landed') and abs(nk[k]['p'] - ok[k]['p']) >= 0.05), key=lambda k: -abs(nk[k]['p'] - ok[k]['p']))
    for k in big[:6]:
        out.append(f"{k} ({text.get(k, k)}): {pct(ok[k]['p'])} to {pct(nk[k]['p'])}.")
    return out


def differs(old, new):
    """Does projection `new` say something `old` did not? The headline figures, any key that landed or changed its lean, any
    key whose odds moved by a point or more, the months the figures run through, the method and the assumptions. A price
    that ticked without moving any of these is not a different projection."""
    head = lambda pr: {k: v for k, v in summary(pr).items() if k != 'as_of'}
    if head(old) != head(new): return True
    if any(old.get(k) != new.get(k) for k in ('engine', 'outlook', 'politics', 'recession_share')): return True
    through = lambda pr: {k: v for k, v in (pr.get('data_through') or {}).items() if k != 'prices'}
    if through(old) != through(new): return True
    a, b = old['keys'], new['keys']
    if set(a) != set(b): return True
    call = lambda pr: {k: (c['status'], c.get('value'), c.get('final')) for k, c in (pr.get('calls') or {}).items()}
    if old.get('calls') and call(old) != call(new): return True
    if (old.get('outlook_from') or {}).get('stale') != (new.get('outlook_from') or {}).get('stale') and old.get('outlook_from'): return True
    return any(bool(a[k].get('landed')) != bool(b[k].get('landed')) or (a[k]['p'] >= 0.5) != (b[k]['p'] >= 0.5) or abs(a[k]['p'] - b[k]['p']) >= 0.01 for k in b)


def call_summary(fc):
    """The forecast's headline, for the archive index and the comparison of two runs: the call, its status, the Primary
    Model's call and the chance that both rules favor the party in power."""
    h = FC.summary(fc)
    return {'call': h.get('call'), 'call_status': h.get('status'), 'pm': h.get('pm'), 'both': h.get('both'), 'official': h.get('official')}


def call_differs(old, new):
    """Does forecast `new` say something `old` did not? The call, its status, the Primary Model's call, or the chance that
    both rules favor the party in power by a point or more."""
    a, b = call_summary(old), call_summary(new)
    if any(a[k] != b[k] for k in ('call', 'call_status', 'pm', 'official')): return True
    return (a['both'] is None) != (b['both'] is None) or (a['both'] is not None and abs(a['both'] - b['both']) >= 0.01)


def call_changes(old, new):
    """What changed in the forecast between two runs, in sentences."""
    if not new: return []
    P = FC.PARTY; a, b = call_summary(old), call_summary(new); out = []
    if not old: return ['The forecast is now the call of the Primary Model and the two rules about the economy.']
    if a['pm'] != b['pm'] and b['pm'] is not None:
        out.append(f"The Primary Model's call is in: it favors the {P[new['party_in_power']] if b['pm'] else P[FC.OTHER[new['party_in_power']]]}.")
    if b.get('official') and not a.get('official'):
        out.append(f"The official call is made: the {P[b['official']]}. It will not be changed.")
    if a['call'] != b['call'] and b['call']:
        out.append(f"The call changed: the {P[b['call']]}" + (f", from the {P[a['call']]}." if a['call'] else '.'))
    elif a['call_status'] != b['call_status']:
        out.append({'called': "The Primary Model's call is in, so the call no longer waits on it.", 'waiting': 'The call waits for figures.'}
                   .get(b['call_status'], "The call goes the way the economy points until the Primary Model's call is in."))
    if a['both'] is not None and b['both'] is not None and abs(a['both'] - b['both']) >= 0.01:
        out.append(f"The chance that both rules favor the {P[new['party_in_power']]}: {100 * b['both']:.0f}%, from {100 * a['both']:.0f}%.")
    return out


def archive(pr, report, made, commit='', fc=None):
    """Write this run to the archive under its own time stamp, unless it says nothing the last one kept did not."""
    os.makedirs(ARCHIVE, exist_ok=True)
    index_path = os.path.join(ARCHIVE, 'index.json')
    index = json.load(open(index_path)) if os.path.exists(index_path) else []
    inputs = {p: sha(os.path.join(HERE, p)) for p in INPUTS}
    if index:
        last = json.load(open(os.path.join(ARCHIVE, index[-1]['file'])))
        if not differs(last['projection'], pr) and not call_differs(last.get('forecast'), fc):
            return None
    sys.path.insert(0, HERE)
    from make_page import TEXT
    text = {k: v[0] for k, v in TEXT.items()}
    last = json.load(open(os.path.join(ARCHIVE, index[-1]['file']))) if index else None
    said = call_changes(last.get('forecast'), fc) if last else []        # what changed in the call: the page's history lists these
    why = (said + changes(last['projection'], pr, text)) if last else ['The first archived run.']
    name = made.strftime('%Y-%m-%dT%H%M%SZ') + '.json'
    # the figures themselves, as used: the two tables of national series and the prices. (The 50 state indexes and the list of
    # polls are too long to repeat here; their fingerprints are in `inputs` and the files are in the commit that follows this run.)
    figures = {'monthly': list(csv.reader(open(os.path.join(D, 'latest_monthly.csv')))), 'quarterly': list(csv.reader(open(os.path.join(D, 'quarterly.csv'))))[-12:],
               'quarterly_columns': next(csv.reader(open(os.path.join(D, 'quarterly.csv')))), 'prices': json.load(open(os.path.join(D, 'latest.json'))),
               'approval': pr.get('approval'), 'states': pr.get('states')}
    entry = {'made': made.strftime('%Y-%m-%dT%H:%M:%SZ'), 'model': {'keys': inputs['locked_keys.csv'], 'engine': pr.get('engine')}, 'commit': commit, 'inputs': inputs,
             'figures': figures, 'assumptions': json.load(open(os.path.join(D, 'outlook.json'))), 'checks': report, 'changes': why, 'projection': pr}
    if fc:                                             # the forecast as it stood: everything but the past elections, which do not change from run to run
        entry['forecast'] = {k: v for k, v in fc.items() if k not in ('rows', 'bands', 'record', 'keys_alone', 'lesson', 'never_published')}
    with open(os.path.join(ARCHIVE, name), 'x') as f:                        # 'x': an archive file is written once and never again
        json.dump(entry, f, indent=1)
    index.append(dict(summary(pr), **(call_summary(fc) if fc else {}), call_changes=said, file=name, made=entry['made'], engine=pr.get('engine'), changes=why))
    json.dump(index, open(index_path, 'w'), indent=1)
    return name


def economy_due(now, new_day, force=False):
    """Are the economic series read on this run? `now` is the time in the East. Polls are read on every run."""
    return bool(force or new_day or (now.weekday() < 5 and now.hour in RELEASE_HOURS) or now.hour in FALLBACK_HOURS)


POLLS = 'approval polls'
of_polls = lambda line: line.startswith(POLLS)


def fingerprint(day, held):
    """A short hash of every file the run-ahead reads, the day, the series being held back, and the site's address (a new
    repository name moves the site, and its links are written again). The date a file was fetched is left out of it, so
    reading the same figures again changes nothing."""
    h = lambda x: hashlib.sha256(json.dumps(x, sort_keys=True, separators=(',', ':')).encode()).hexdigest()[:16]
    fp = {'day': str(day), 'held back': h(sorted(held)), 'address': ADDRESS.SITE}
    for p in INPUTS:
        full = os.path.join(HERE, p)
        if not os.path.exists(full): fp[p] = ''; continue
        if p.endswith('primaries.json'):                 # what was read, not when: the nominees and the four keys
            x = json.load(open(full)); fp[p] = h({'nominees': x.get('nominees'), 'keys': x.get('keys')})
        elif p.endswith(('latest.json', 'approval_polls.json', 'third_candidates.json')):
            x = json.load(open(full)); x.pop('as_of', None); x.pop('fetched', None); fp[p] = h(x)
        else:
            fp[p] = sha(full)
    return fp


def alarm(held, held_before, read_on, today, new_day, force=False, keys_held=(), keys_held_before=(), stale=False):
    """Should this run end as failed, so that somebody looks? Returns the reason, or None.
    A figure held back: on the run that first holds it, then on the first run of each day until it is settled.
    A key held (its evidence is late, or an entry and the rule disagree): the same.
    A source out of reach: on the first run of the day, once it has not been read for OUT_OF_REACH_DAYS days.
    The outlook is older than the latest survey of forecasters: on the first run of each Monday.
    A run asked for by hand reports any of them."""
    if held and (set(held) - set(held_before) or new_day or force):
        return 'Some figures failed a check and were not used; the page was rebuilt with the last good ones. See the warnings above.'
    if keys_held and (set(keys_held) - set(keys_held_before) or new_day or force):
        return f"Held: {', '.join(sorted(keys_held))}. The evidence for these keys is late or in dispute; they keep their chance and are not counted as no. See KEYS.md for what each needs."
    if stale and ((new_day and today.weekday() == 0) or force):
        return 'A newer Survey of Professional Forecasters should be out and has not been read (outlook.py; see the line that starts "The outlook:" above). The run ahead uses the older one until it is.'
    day = datetime.date.fromisoformat
    lost = [k for k in ('economy', 'polls') if read_on.get(k) and (today - day(read_on[k])).days >= OUT_OF_REACH_DAYS]
    if lost and (new_day or force):
        return f"Not read for {OUT_OF_REACH_DAYS} days or more: {', '.join(lost)}. The page shows the last figures read."
    return None


def out(key, value):
    """A result for the workflow that started the run."""
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as f: f.write(f'{key}={value}\n')


def feed():
    """The part of docs/keys.json that other sites read."""
    try:
        k = json.load(open(os.path.join(HERE, 'docs', 'keys.json')))
        return [k.get('likely'), k.get('mean'), k.get('sd'), k.get('settled'), k.get('calls'), k.get('index_dist')]
    except Exception:                                                       # noqa: BLE001
        return None


def main(argv):
    offline = '--offline' in argv
    trust = set(argv[argv.index('--trust') + 1].replace(',', ' ').split()) if '--trust' in argv and len(argv) > argv.index('--trust') + 1 else set()
    force = '--force' in argv or bool(trust)
    made = datetime.datetime.now(datetime.timezone.utc)
    now = made.astimezone(ET); today = now.date()
    latest_path, log_path, fp_path = os.path.join(D, 'latest.json'), os.path.join(D, 'update_log.json'), os.path.join(D, 'fingerprint.json')
    latest = json.load(open(latest_path))
    log = json.load(open(log_path)) if os.path.exists(log_path) else {}
    new_day = latest.get('as_of', '') < str(today)
    report = {'read': [], 'new': [], 'held': [], 'failed': [], 'confirmed': [], 'trusted': sorted(trust)}
    economy = not offline and economy_due(now, new_day, force)
    read_on = dict(log.get('read_on') or {})
    if not offline:
        say = lambda what: print(f"{what}: {len(report['read'])} read, {len(report['held'])} held back, {len(report['failed'])} not reached", flush=True)
        if economy:
            print('FRED is read ' + ('through its API, with a key' if os.environ.get('FRED_API_KEY', '').strip() else 'through its download links, without a key'), flush=True)
            refresh_table(os.path.join(D, 'latest_monthly.csv'), MONTHLY, today, trust, report, monthly=True); say('monthly series')
            refresh_table(os.path.join(D, 'quarterly.csv'), QUARTERLY, today, trust, report, monthly=False); say('quarterly series')
            refresh_prices(latest, today, trust, report); say('prices')
            refresh_states(os.path.join(D, 'state_index_this_term.csv'), trust, report); say('state indexes')
            state, words = OUT.refresh(today, os.path.join(D, 'outlook.json'), SURVEY)          # the forecasters' outlook: replaced only by a later survey
            print('The outlook: ' + words, flush=True); report['outlook'] = {'state': state, 'said': words}
            if state == 'new': report['new'].append({'series': "the forecasters' outlook", 'through': json.load(open(os.path.join(D, 'outlook.json')))['outlook_survey']})
            if state != 'new' and state != 'same': print('::warning::' + words)
            try:                                       # the figures for the forecast's two rules about the economy
                got = ER.refresh(today=today, trust=trust)
            except ER.Held as e:
                got = e.changed
                for name, kind, words in e.items:
                    report['held' if kind == 'held' else 'failed'].append(f"{name} (for the two rules): {words}")
            report['read'].append('the two rules')
            print('The two rules about the economy: ' + (', '.join(got) if got else 'nothing new'), flush=True)
            if got: report['new'].append({'series': 'the figures for the two rules about the economy', 'what': got})
            state, words = SEATS(today); print('Seats in Congress: ' + words, flush=True)            # counted once, in the January a new Congress meets
            if state == 'new': report['new'].append({'series': 'seats in the new Congress'})
            if state == 'unreachable': print('::warning::' + words)
            if new_day or force:                           # once a day, so the second sources are known to answer before the day they are needed
                rows, _ = table(os.path.join(D, 'latest_monthly.csv')); said = []
                for c in ('UNRATE', 'UMCSENT', 'MCOILWTICO', 'ICSA', 'SP500', 'HOUST', 'INDPRO'):
                    ok, words = confirmed(c, [(r['observation_date'], float(r[c])) for r in rows if r[c] != ''])
                    said.append(f"{c}: {words.lstrip('; ')}")
                report['second_source'] = said; print('Second sources. ' + ' | '.join(said), flush=True)
            if not report['failed']: read_on['economy'] = str(today)
        else:
            print(f"The economic series are not read at this hour ({now:%A %H:%M} Eastern); they were last read {log.get('economy_read', 'at the last full run')}.", flush=True)
        n = len(report['failed'])
        refresh_polls(os.path.join(D, 'approval_polls.json'), today, trust, report); say('approval polls')
        state, words = THIRD(today); print('Third candidates: ' + words, flush=True)      # polls that name a third candidate (key E03): on every run
        if state == 'new': report['new'].append({'series': 'polls naming a third candidate'})
        if state == 'unreachable': print('::warning::' + words)
        import calls as CALL
        cy = CALL.CYCLE; closes = datetime.date.fromisoformat(cy['last_day'])
        if (new_day or force) and today <= closes and (today.year >= cy['year'] or today.weekday() == 0 or force):      # every Monday until the election year, then daily
            state, words = NOMINATIONS(today, cy['year'], cy['party'], closes=datetime.date.fromisoformat(cy['closes'])); print('Nominations: ' + words, flush=True)
            if state == 'new': report['new'].append({'series': 'the nomination keys'})
            if state == 'unreachable': print('::warning::' + words)
            report['nominations'] = {'state': state, 'said': words}
        if len(report['failed']) == n: read_on['polls'] = str(today)
        latest['as_of'] = str(today)
        json.dump(latest, open(latest_path, 'w'), indent=1)
    if not economy:                                    # what was held back or out of reach on the last reading of the economy still is
        for kind in ('held', 'failed'):
            report[kind] = [m for m in log.get(kind, []) if not of_polls(m)] + report[kind]
    for line in report['held'] + report['failed']:
        print('::warning::' + line)
    for line in report['confirmed']:
        print('::notice::' + line)
    print(f"read {len(report['read'])} sources; new figures: {json.dumps(report['new'])}")
    held = sorted({m.split(':')[0] for m in report['held']})
    fp = fingerprint(today, held); old = json.load(open(fp_path)) if os.path.exists(fp_path) else {}
    what = [k for k in fp if fp[k] != old.get(k)]
    if not what and not force and not offline:
        print(f"Nothing new since the run of {log.get('made', 'before')}: nothing is recalculated."); out('changed', 'false')
        return 0
    print('New: ' + (', '.join(what) if what else 'nothing (the run was asked for)'))
    before = feed()
    run = lambda script: subprocess.run([sys.executable, os.path.join(HERE, script)], cwd=HERE, check=True, stdout=subprocess.DEVNULL, env=dict(os.environ, KEYS_HELD=' '.join(held)))
    run('run_2028.py')
    pr = json.load(open(os.path.join(HERE, 'projection_2028.json')))
    run('forecast.py')                                 # the call of the Primary Model and the two rules (it reads the run ahead's date)
    fc = json.load(open(os.path.join(HERE, 'forecast_2028.json'))) if os.path.exists(os.path.join(HERE, 'forecast_2028.json')) else None
    name = archive(pr, report, made, os.environ.get('GITHUB_SHA', ''), fc)
    print('archived as ' + name if name else 'the projection says nothing new: not added to the archive')
    run('make_page.py')                               # the keys' feed (docs/keys.json), which The Margin reads, and the archive's public copy
    run('make_site.py')                               # the site: the call of the Primary Model and the two rules
    first_held = sorted(set(held) - set(log.get('held_names') or []))
    keys_held = sorted(k for k, c in (pr.get('calls') or {}).items() if c['status'] == 'held')
    if not offline:                                    # a run without reading says nothing about the sources
        json.dump(dict(report, made=made.strftime('%Y-%m-%dT%H:%M:%SZ'), economy_read=made.strftime('%Y-%m-%dT%H:%M:%SZ') if economy else log.get('economy_read'),
                       read_on=read_on, held_names=held, keys_held=keys_held), open(log_path, 'w'), indent=1)
    json.dump(fp, open(fp_path, 'w'), indent=1)
    news = [n_['series'] for n_ in report['new']]
    out('changed', 'true'); out('feed', 'true' if feed() != before else 'false')
    out('what', ', '.join(news) if news else ('a figure held back' if first_held else 'the day' if what == ['day'] else 'the site\'s address' if what == ['address'] else 'revised figures'))
    why = alarm(held, log.get('held_names') or [], read_on, today, new_day, force, keys_held, log.get('keys_held') or [], (pr.get('outlook_from') or {}).get('stale', False))
    if why:
        print('::error::' + why); out('alert', 'true')
    return 1 if why else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
