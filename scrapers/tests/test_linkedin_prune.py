import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from scrapers._linkedin_state import PacedSession
from scrapers.linkedin_prune import fetch


class ProxiedFetchTest(unittest.TestCase):
    def test_returns_the_paced_response(self):
        session = Mock(spec=PacedSession)
        session.get.return_value = SimpleNamespace(status_code=200)
        self.assertEqual(fetch(session, "u").status_code, 200)
        session.get.assert_called_once_with("u")

    def test_exhausted_retries_leave_the_row_unknown(self):
        session = Mock(spec=PacedSession)
        session.get.side_effect = RuntimeError("HTTP 429 retries exhausted")
        self.assertIsNone(fetch(session, "u"))


if __name__ == "__main__":
    unittest.main()
