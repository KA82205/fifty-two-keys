"""Where the site lives. GitHub Pages serves it at ka82205.github.io/ followed by the repository's name, so the name is
read from the run (GITHUB_REPOSITORY) or from the clone's remote rather than written into the code: the repository is
renamed from fifty-two-keys to misery-and-momentum in December 2026, and every address follows the name it has.
"""
import os, re, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
OWNER = 'KA82205'
OLD = 'fifty-two-keys'


def repo():
    """The repository's name on GitHub now."""
    name = os.environ.get('GITHUB_REPOSITORY', '').split('/')[-1]
    if not name:
        try:
            url = subprocess.run(['git', '-C', HERE, 'remote', 'get-url', 'origin'], capture_output=True, text=True, timeout=10).stdout.strip()
            name = re.sub(r'\.git$', '', url.rstrip('/').split('/')[-1])
        except Exception:                                    # noqa: BLE001  no git: the old name
            name = ''
    return name if re.fullmatch(r'[A-Za-z0-9._-]+', name or '') else OLD


REPO = repo()
SITE = f'https://ka82205.github.io/{REPO}/'                  # the site
CODE = f'https://github.com/{OWNER}/{REPO}'                  # the repository
RAW = f'https://raw.githubusercontent.com/{OWNER}/{REPO}/main/'     # its files
