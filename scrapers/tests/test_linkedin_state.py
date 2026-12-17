import json
import os
import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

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
        self.client = Mock(proxies=None)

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
        self.client.get.side_effect = [page, detail] + [response(429)] * 4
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
