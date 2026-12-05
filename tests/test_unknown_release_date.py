"""Regression tests for release lookup when bootc reports no image timestamp.

Run with: python3 -m unittest discover -s tests -v
(needs the `rich` package the script imports; no network access).
"""

import importlib.machinery
import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "bluefin-changelog"

loader = importlib.machinery.SourceFileLoader("bluefin_changelog", str(SCRIPT))
spec = importlib.util.spec_from_loader("bluefin_changelog", loader)
bc = importlib.util.module_from_spec(spec)
loader.exec_module(bc)


class UnknownDateLookupTests(unittest.TestCase):
    def test_unknown_date_dakota_returns_none(self):
        self.assertIsNone(bc.find_release_for_date([], "unknown", "dakota"))

    def test_unknown_date_lts_returns_none(self):
        self.assertIsNone(bc.find_release_for_date([], "unknown", "lts"))

    def test_valid_dates_still_resolve(self):
        releases = [
            {"tag_name": "2026-05-05-abcdef"},
            {"tag_name": "lts.20260505"},
        ]
        self.assertEqual(
            bc.find_release_for_date(releases, "2026-05-05", "dakota"), releases[0]
        )
        self.assertEqual(
            bc.find_release_for_date(releases, "2026-05-05", "lts"), releases[1]
        )


if __name__ == "__main__":
    unittest.main()
