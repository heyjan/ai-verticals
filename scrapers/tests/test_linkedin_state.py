import json
import os
import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from curl_cffi.requests import BrowserType

from scrapers import linkedin_cities as li
from scrapers import _linkedin_state as state


def response(status=200, text="", retry=""):
    return SimpleNamespace(status_code=status, text=text, headers={"Retry-After": retry})


class LinkedInTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(TemporaryDirectory())))
        self.sleep = self.enterContext(patch.object(state.time, "sleep"))
        # proxies=None: a bare Mock's attribute is truthy and would select the
        # proxy branch, whose _rotate() can't copy a Mock's headers.
        self.client = Mock(proxies=None, impersonate="chrome", checks=0, passed=0)

    def test_lock(self):
        with state.worker_lock():
            with self.assertRaises(SystemExit), state.worker_lock():
                self.fail()
        with state.worker_lock():
            pass

    def test_retry_after(self):
        with patch.object(state.time, "time", return_value=1000):
            self.assertEqual(state.retry_seconds("Thu, 01 Jan 1970 00:20:00 GMT"), 200)
            self.assertEqual(state.retry_seconds("invalid"), 0)
            self.client.get.side_effect = [response(429, retry="90"), response(), response()]
            session = state.PacedSession(self.client, (10, 10), Path("."))
            session.get("test", {})
            session.get("test", {})
            self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [10, 90, 19])

    def test_proxy_retries(self):
        self.client.proxies = {"https": "http://proxy"}
        self.enterContext(patch.object(state.PacedSession, "_rotate"))
        self.assertEqual(len(state.PROXY_BACKOFFS), 16)
        # 16 throttled attempts, then success on the 17th.
        self.client.get.side_effect = [response(429)] * 16 + [response()]
        state.PacedSession(self.client, (0, 0), Path(".")).get("test", {})
        self.assertEqual(self.client.get.call_count, 17)
        # 17 throttled attempts exhaust the retries.
        self.client.reset_mock()
        self.client.get.side_effect = [response(429)] * 17
        with self.assertRaisesRegex(RuntimeError, "exhausted"):
            state.PacedSession(self.client, (0, 0), Path(".")).get("test", {})
        self.assertEqual(self.client.get.call_count, 17)

    def test_rotate_browser(self):
        self.client.proxies = {"https": "http://proxy"}
        self.client.headers = {"accept-language": "de"}
        self.client.get.return_value = response(429)
        fresh = Mock(proxies=self.client.proxies, headers=self.client.headers)
        fresh.get.return_value = response()
        session = state.PacedSession(self.client, (0, 0), Path("."))
        with (patch.object(state.curl_requests, "Session", return_value=fresh) as new,
              patch.object(state.random, "choice", return_value="firefox")):
            session.get("test", {})
            session.get("test", {})
        # New browser, proxy kept, and no cookies passed on.
        new.assert_called_once_with(impersonate="firefox", headers={"accept-language": "de"},
                                    proxies=self.client.proxies, trust_env=False)
        self.assertEqual(session.browser_stats, {
            "chrome": {"requests": 1, "throttled": 1, "first": 1, "first_throttled": 1},
            "firefox": {"requests": 2, "throttled": 0, "first": 1, "first_throttled": 0},
        })

    def test_sticky_session(self):
        def reply(port):
            r = response()
            r.local_port = port
            return r

        def run(proxies, ports, seconds=0):
            client = Mock(proxies=proxies, impersonate="chrome")
            client.get.side_effect = [reply(p) for p in ports]
            with (patch.object(state.PacedSession, "_rotate", autospec=True,
                               side_effect=lambda s: s._begin()) as rotate,
                  patch.object(state.time, "time", return_value=1000) as clock):
                session = state.PacedSession(client, (0, 0), Path("."))
                for _ in ports:
                    session.get("test", {})
                    clock.return_value += seconds
            return rotate.call_count

        proxy, n = {"https": "http://proxy"}, state.SESSION_REQUESTS
        # Kept up to the request limit, replaced for the next request.
        self.assertEqual(run(proxy, [1] * n), 0)
        self.assertEqual(run(proxy, [1] * (n + 1)), 1)
        # Replaced once the time is up.
        self.assertEqual(run(proxy, [1, 1], state.SESSION_SECONDS), 1)
        # A silent reconnect (new exit IP) also drops the cookies.
        self.assertEqual(run(proxy, [1, 1, 2]), 1)
        # The direct connection never rotates.
        self.assertEqual(run(None, [1, 2] * n, state.SESSION_SECONDS), 0)

    def test_browser_profiles(self):
        # A name curl_cffi does not know would only fail mid-run, on rotation.
        known = {b.value for b in BrowserType}
        self.assertLessEqual(set(state.IMPERSONATIONS), known)
        with patch.dict(os.environ, {"LINKEDIN_PROXY_URL": "http://proxy"}):
            for name in state.IMPERSONATIONS:
                with patch.object(li.random, "choice", return_value=name):
                    self.assertEqual(li.new_session().impersonate, name)

    def test_warm_up(self):
        # Direct: one homepage visit, then a short pause.
        self.client.cookies = {"bcookie": "x"}
        self.client.get.return_value = response()
        state.warm_up(self.client)
        self.client.get.assert_called_once_with(state.HOME_URL, timeout=15)
        self.assertEqual(self.sleep.call_count, 1)
        # A failed visit must not stop the job.
        self.client.get.side_effect = state.RequestException("down")
        state.warm_up(self.client)
        # Behind the proxy: no request at all.
        self.client.reset_mock()
        self.client.proxies = {"https": "http://proxy"}
        state.warm_up(self.client)
        self.client.get.assert_not_called()

    def test_proxy_pauses(self):
        self.client.proxies = {"https": "http://proxy"}
        self.enterContext(patch.object(state.PacedSession, "_rotate"))
        with patch.object(state.time, "time", return_value=1000):
            self.client.get.side_effect = [response(429), response(), response()]
            session = state.PacedSession(self.client, (10, 10), Path("."))
            session.get("search", {})
            session.get("detail")
        # Full pause before a new request, only the cooldown before a retry.
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [10, 2, 10])

    def test_cache(self):
        root = Path(".")
        cache = state.Checkpoint(root, [], 24)
        good = {"description": "valid"}
        cache.detail("1", lambda: good)
        cache.detail("2", lambda: {})
        cache.finish()
        cache = state.Checkpoint(root, [], 24)
        self.assertEqual(cache.detail("1", self.fail), good)
        self.assertEqual(cache.detail("2", lambda: good), good)
        for file in cache.cache.glob("*.json"):
            os.utime(file, (0, 0))
        cache.finish()
        cache = state.Checkpoint(root, [], 24)
        self.assertEqual(cache.detail("1", lambda: {}), {})

    @patch.object(li, "KEYWORDS", ["AI"])

    def test_run_id_separates_days(self):
        root = Path("state")
        base = ["cities", "kw", 25, "24h", 1000, False, "/out"]
        yesterday = state.Checkpoint(root, base + ["daily-2026-12-13"], 168)
        yesterday.page(("Ulm", "ai", 0), lambda: [{"job_id": "old"}])
        # Today's run must fetch, not replay yesterday's unfinished page.
        today = state.Checkpoint(root, base + ["daily-2026-12-14"], 168)
        self.assertEqual(today.page(("Ulm", "ai", 0), lambda: [{"job_id": "new"}]),
                         [{"job_id": "new"}])
        self.assertEqual(today.replayed, 0)
        # The same run id (a retry, also after midnight) still resumes.
        retry = state.Checkpoint(root, base + ["daily-2026-12-14"], 168)
        retry.page(("Ulm", "ai", 0), lambda: self.fail("should replay"))
        self.assertEqual(retry.replayed, 1)
        # Abandoned checkpoints older than STALE_RUN_DAYS are deleted.
        old = 1_000_000_000
        os.utime(yesterday.run, (old, old))
        state.Checkpoint(root, base + ["daily-2026-12-15"], 168)
        self.assertFalse(yesterday.run.exists())
        self.assertTrue(today.run.exists())

    def test_restart(self):
        args = SimpleNamespace(since="24h", cities=["A", "B"], max_per_city=2,
                               no_descriptions=False, existing_json=None, output_dir="out",
                               cache_hours=0, fresh=False, run_id=None)
        page = response(text=''.join(f'<li><div data-entity-urn="job:{i}"></div></li>'
                                     for i in [1, 2]))
        detail = response(text='<div class="description__text">job</div>')
        self.client.get.side_effect = [page, detail] + [response(429)] * (len(state.BACKOFFS) + 1)
        with state.worker_lock():
            with self.assertRaisesRegex(RuntimeError, "exhausted"):
                li.run(args, state.PacedSession(self.client, (0, 0)))
            self.assertFalse(list(Path("out").glob("linkedin_cities_2*.json")))
            self.client.reset_mock()
            self.client.get.side_effect = [detail, page]
            li.run(args, state.PacedSession(self.client, (0, 0)))
            self.assertEqual(self.client.get.call_count, 2)
            self.assertTrue(self.client.get.call_args_list[0].args[0].endswith("/2"))
            rows = json.loads(next(Path("out").glob("linkedin_cities_2*.json")).read_text())
            self.assertEqual(len(rows), 2)
            self.assertEqual([hit["city"] for hit in rows[0]["search_hits"]], ["A", "B"])
            self.assertFalse(list((state.STATE / "runs").iterdir()))
