"""Smoke test against the real API without a key (only the keyless example URLs). Runs only with NIDROMO_LIVE=1."""
import os
import unittest
from urllib.parse import parse_qs, urlparse

from nidromo import Nidromo


@unittest.skipUnless(os.environ.get("NIDROMO_LIVE") == "1", "set NIDROMO_LIVE=1 to run against the API")
class LiveTest(unittest.TestCase):
    def test_keyless_examples(self) -> None:
        api = Nidromo(base_url=os.environ.get("NIDROMO_BASE_URL") or "https://api.nidromo.io")
        self.assertIn("status", api.get_status())
        self.assertTrue(api.list_sports()["data"])
        examples = api.list_examples()["data"]
        standings = next(e for e in examples if e["key"] == "standings")
        season = parse_qs(urlparse(standings["url"]).query)["season"][0]
        table = api.get_standings(season=season)["data"]
        self.assertTrue(table)
        self.assertIsInstance(table[0]["team"], str)


if __name__ == "__main__":
    unittest.main()
