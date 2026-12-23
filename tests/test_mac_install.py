"""The Mac package is not signed with Apple: users install it with a command."""
import json
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = 'https://github.com/Selgy/YoutubetoPremiere-V2/releases/latest/download/'
COMMAND = f'/bin/bash -c "$(curl -fsSL {RAW}install-mac.sh)"'
GUIDE = 'https://github.com/Selgy/YoutubetoPremiere-V2/blob/main/docs/INSTALL-MAC.md'


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


@pytest.mark.parametrize('name', ['main.yml', 'nightly.yml'])
def test_build_needs_no_apple_account(name):
    src = read('.github', 'workflows', name)
    for word in ('notarytool', 'productsign', 'secrets.APPLE', 'secrets.MACOS_CERTIFICATE', 'Developer ID Application'):
        assert word not in src
    assert 'mac-adhoc-sign.sh' in src and 'mac-smoke-test.sh' in src


def test_release_ships_the_installer_the_guide_uses():
    assert './tools/install-mac.sh' in read('.github', 'workflows', 'main.yml')
    assert read('docs', 'INSTALL-MAC.md').count(COMMAND) == 2  # French and English
    assert COMMAND in read('.github', 'release-notes.md')
    assert COMMAND in read('tools', 'install-mac.sh')
    assert RAW + 'YouTubetoPremiere-macOS.pkg' in read('tools', 'install-mac.sh')


@pytest.mark.parametrize('path', [
    ('src', 'js', 'main', 'main.tsx'),
    ('Extension Youtube', 'Chrome', 'popup.js'),
    ('Extension Youtube', 'Firefox', 'popup.js'),
])
def test_mac_users_are_sent_to_the_guide(path):
    src = read(*path)
    assert GUIDE in src
    assert 'YouTubetoPremiere-macOS.pkg' not in src


def test_app_and_package_versions_match():
    app = re.search(r'APP_VERSION = "([\d.]+)"', read('app', 'config.py')).group(1)
    assert app == json.loads(read('package.json'))['version']
