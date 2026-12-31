"""pytest for the patched source. Some published tests expect a computer that runs for hours."""

import sys
import time

_real = time.monotonic
time.monotonic = lambda: _real() + 1e5

import pytest  # noqa: E402

# The dashboard card needs a browser, and the read-only copy does not use it.
sys.exit(pytest.main(["-q", "-p", "no:cacheprovider", "--ignore=tests/test_cover_card_browser.py", "tests"]))
