"""The web app reloads itself when its version differs from the server's, so both must match."""

import json
from pathlib import Path

from rvcc import __version__

ROOT = Path(__file__).resolve().parents[2]


def test_api_and_web_versions_match():
    web = json.loads((ROOT / "web" / "package.json").read_text())["version"]
    assert web == __version__
    pyproject = (ROOT / "api" / "pyproject.toml").read_text()
    assert f'version = "{__version__}"' in pyproject
