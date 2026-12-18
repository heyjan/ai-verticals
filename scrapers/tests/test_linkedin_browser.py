import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from curl_cffi.requests import BrowserType

from scrapers import _linkedin_browser as lb

URL = "https://www.linkedin.com/job"


def reply(status):
    return SimpleNamespace(status_code=status, url=URL, text="check page")


def fake_open(session):
    session.browser, session.page = Mock(), Mock()
    session.context = Mock()
    session.context.cookies.return_value = [
        {"name": "ccookie", "value": "signed", "domain": ".www.linkedin.com", "path": "/"}]
    if not hasattr(session, "client"):
        session.client = Mock()
        session.client.cookies.jar = [SimpleNamespace(name="ccookie", value="unsigned")]
    session.impersonate = "chrome146"


class LocalSessionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(lb.time, "sleep"))
        self.open = self.enterContext(
            patch.object(lb.LocalSession, "_open", autospec=True, side_effect=fake_open))
        self.session = lb.LocalSession()
        self.addCleanup(self.session.close)

    def test_signs_only_on_429(self):
        s = self.session
        s.client.get.side_effect = [reply(200), reply(429), reply(200)]
        self.assertEqual(s.get(URL).status_code, 200)
        s.page.goto.assert_not_called()
        self.assertEqual(s.get(URL, params={"a": 1}).status_code, 200)
        self.assertEqual(s.page.goto.call_args.args[0], URL)
        # The browser gets the refused page and its unsigned cookie, once.
        self.assertEqual(s.context.add_cookies.call_args.args[0][0]["value"], "unsigned")
        self.assertEqual(s.page.route.call_args.kwargs, {"times": 1})
        route = Mock()
        s.page.route.call_args.args[1](route)
        self.assertEqual(route.fulfill.call_args.kwargs["body"], "check page")
        s.client.cookies.set.assert_called_with(
            "ccookie", "signed", domain=".www.linkedin.com", path="/")
        self.assertEqual((s.checks, s.passed), (1, 1))

    def test_drops_the_unsigned_cookie(self):
        s = self.session
        s.client = lb.curl_requests.Session()
        s.client.cookies.set("ccookie", "unsigned", domain="www.linkedin.com")
        s.context.cookies.return_value = [
            {"name": "bcookie", "value": "b", "domain": ".linkedin.com", "path": "/"}]
        s._copy_cookies()
        self.assertEqual(dict(s.client.cookies), {"bcookie": "b"})

    def test_still_refused_goes_back_to_caller(self):
        self.session.client.get.return_value = reply(429)
        self.assertEqual(self.session.get(URL).status_code, 429)
        self.assertEqual(self.session.client.get.call_count, 2)
        self.assertEqual((self.session.checks, self.session.passed), (1, 0))

    def test_broken_browser_is_restarted_then_given_up(self):
        s = self.session
        s.client.get.return_value = reply(429)
        with patch.object(s, "_copy_cookies", side_effect=RuntimeError("crashed")):
            for _ in range(5):
                self.assertEqual(s.get(URL).status_code, 429)
        self.assertEqual(s.checks, lb.MAX_FAILURES)
        # First start plus a restart after each of the first two crashes.
        self.assertEqual(self.open.call_count, lb.MAX_FAILURES)

    def test_runs_without_browser(self):
        self.open.side_effect = RuntimeError("no browser")
        with (patch.object(lb.curl_requests, "Session") as new, patch.object(lb, "warm_up") as warm):
            s = lb.LocalSession()
            new.return_value.get.return_value = reply(429)
            self.assertEqual(s.get(URL).status_code, 429)
            warm.assert_called_once()
            self.assertEqual(s.checks, 0)
            s.close()

    def test_profile_matches_browser(self):
        known = {b.value for b in BrowserType}
        self.assertEqual(lb.curl_profile("x Chrome/146.0.0.0 y"), "chrome146")
        self.assertIn(lb.curl_profile("x Chrome/999.0.0.0 y"), known)
