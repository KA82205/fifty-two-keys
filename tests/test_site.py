"""The site (make_site.py): one page, the call of the Primary Model and the two rules, written from forecast_2028.json with
what it says checked first; the history lists each change to the call; nothing from the keys is on it.

    python tests/test_site.py
"""
import json, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, HERE)
os.chdir(HERE)
import make_site as MS                                                      # noqa: E402


def test_the_page_is_written_and_has_no_keys():
    docs = tempfile.mkdtemp()
    html = MS.main(docs=docs)
    assert os.path.exists(os.path.join(docs, 'index.html')) and all(os.path.exists(os.path.join(docs, 'data', n)) for n in ('forecast_2028.json', 'economy_rules.json'))
    assert '<title>Misery and Momentum</title>' in html and '{{' not in html
    data = json.loads(re.search(r'const DATA = (\{.*?\});\n', html, re.S).group(1))
    assert set(data) == {'fc', 'history', 'turned', 'built'} and data['fc']['call'] in ('D', 'R', None)
    assert [t['year'] for t in data['turned']] == [r['year'] for r in data['fc']['rows'] if r['pre_call'] != r['call']], 'each call the whole year turned over'
    assert re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', data['built']), 'the time the page was written, in UTC'
    assert all(f'id="{i}"' in html for i in ('mark', 'route', 'tabs', 'p-call', 'p-economy', 'p-primaries', 'p-record', 'p-method', 't-picks', 't-grid', 't-calls', 't-revisions')), 'the mark, the route map, the tabs and the tables are on the page'
    body = html[html.index('<body>'):html.index('<script>')]
    for gone in ('How sure', 'run ahead', 'Scenario lab', 'hanging', 'Every key, every election', 'The keys for 2028', 'keys agree'):
        assert gone not in body, gone
    assert not any(k in data['fc'] for k in ('confidence', 'bands', 'keys_alone')), 'the forecast the page reads has nothing from the keys'
    shutil.rmtree(docs)


def test_the_history_lists_each_change_to_the_call():
    run = lambda made, **k: dict({'made': made, 'file': made + '.json', 'changes': []}, **k)
    index = [run('2026-12-01'),                                                        # before the call: not listed
             run('2026-12-09', call='D', call_status='provisional', pm=None, both=0.381,
                 changes=['The forecast is now the call of the Primary Model and the two rules about the economy; the keys say how sure to be of it.', 'B04 moved.']),
             run('2026-12-10', call='D', call_status='provisional', pm=None, both=0.3812, call_changes=[]),     # the same call to the point: not listed again
             run('2026-12-11', call='D', call_status='provisional', pm=None, both=0.42, call_changes=['The chance that both rules favor the Republicans: 42%, from 38%.']),
             run('2028-03-02', call='R', call_status='called', pm=True, both=0.6, call_changes=["The Primary Model's call is in: it favors the Republicans.", 'The call changed: the Republicans, from the Democrats.'])]
    H = MS.history(index)
    assert [h['made'] for h in H] == ['2026-12-09', '2026-12-11', '2028-03-02']
    assert H[0]['call_changes'] == ['The forecast is now the call of the Primary Model and the two rules about the economy.'], 'only what is about the call'
    assert H[2]['call_changes'][0].startswith("The Primary Model's call is in") and H[2]['pm'] is True


def test_the_address_follows_the_repository_name():
    """GitHub Pages serves the site at ka82205.github.io/ and the repository's name, which changes from fifty-two-keys to
    misery-and-momentum: the share image, its address and the link to the code follow the name the run has."""
    for name in ('fifty-two-keys', 'misery-and-momentum'):
        docs = tempfile.mkdtemp()
        out = subprocess.run([sys.executable, '-c', f'import make_site as MS; MS.main(docs={docs!r})'], cwd=HERE, capture_output=True, text=True,
                             env=dict(os.environ, GITHUB_REPOSITORY='KA82205/' + name))
        assert out.returncode == 0, out.stderr[-500:]
        html = open(os.path.join(docs, 'index.html')).read()
        assert f'content="https://ka82205.github.io/{name}/og.png"' in html and f'href="https://github.com/KA82205/{name}"' in html, name
        assert open(os.path.join(docs, 'og.png'), 'rb').read() == open(os.path.join(HERE, 'brand', f'og-{name}.png'), 'rb').read(), 'the share image prints the address it is at'
        shutil.rmtree(docs)


if __name__ == '__main__':
    test_the_page_is_written_and_has_no_keys(); test_the_history_lists_each_change_to_the_call(); test_the_address_follows_the_repository_name()
    print('ok (the site: the page is written from the forecast with nothing from the keys, the history lists each change to the call, and the address follows the repository\'s name)')
