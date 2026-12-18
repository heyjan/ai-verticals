"""Local LinkedIn worker coordination and replay of completed requests."""

import fcntl
import json
import random
import shutil
import time
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from hashlib import sha256
from pathlib import Path

from curl_cffi import requests as curl_requests
from curl_cffi.requests.exceptions import RequestException

STATE = Path("data/raw/.linkedin")
STALE_RUN_DAYS = 3
HOME_URL = "https://www.linkedin.com/"
ACCEPT_LANGUAGE = "de-DE,de;q=0.9,en;q=0.8"
# Direct connection: one IP, one identity for the whole run, so wait it out.
BACKOFFS = (60, 120, 300, 600)
# Behind a rotating proxy a 429 is answered by switching exit IP (fresh
# session), so the retry needs only a short pause and pacing is left alone.
# 16 retries: many of the proxy's residential IPs are throttled too, and with
# 4 retries one unlucky streak of IPs crashed the whole run (8 times on the
# 2026-12-14 resume). Each retry is a new IP, so more tries rather than longer
# waits; worst case ~3 min for one request.
PROXY_BACKOFFS = (2, 2, 3, 3, 5, 5, 5, 10, 10, 10, 15, 15, 20, 20, 30, 30)

# Default pause range in seconds between requests (half for job details on the
# direct connection). The long one protects a single IP from being blocked;
# behind the rotating proxy it only cost time.
DELAYS = (15.0, 30.0)
PROXY_DELAYS = (1.0, 3.0)

# Behind the proxy IP, cookies and browser belong together: they stay fixed
# for one session and are replaced together after a 429 or at these limits.
SESSION_SECONDS = 15 * 60
SESSION_REQUESTS = 30

# Browser profiles, one picked at random per session behind the proxy (the
# direct connection mirrors its real browser instead). Only curl_cffi's built-in
# profiles, captured from real browsers: TLS, HTTP/2 and headers belong
# together, and an invented combination is easier to spot than a common one.
# Keep to the last versions of each browser; review when upgrading curl_cffi.
IMPERSONATIONS = (
    "chrome154", "chrome152", "safari270", "safari2601", "firefox160", "firefox155",
)


@contextmanager
def worker_lock(root=STATE):
    root.mkdir(parents=True, exist_ok=True)
    with (root / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another LinkedIn worker is running") from None
        yield


def write_json(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def key(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class Checkpoint:
    def __init__(self, root, config, ttl_hours, fresh=False):
        self.run = root / "runs" / key(config)
        # Checkpoints of abandoned runs (other run ids) are never resumed again.
        stale = time.time() - STALE_RUN_DAYS * 86400
        for old in (root / "runs").glob("*"):
            if old != self.run and old.is_dir() and old.stat().st_mtime < stale:
                shutil.rmtree(old)
        self.cache = root / "descriptions"
        self.cache.mkdir(parents=True, exist_ok=True)
        if fresh and self.run.exists():
            self.finish()
        if self.run.exists():
            print("Resuming LinkedIn checkpoint", flush=True)
        self.run.mkdir(parents=True, exist_ok=True)
        self.ttl = ttl_hours * 3600
        if self.ttl:
            cutoff = time.time() - self.ttl
            for path in self.cache.glob("job-*.json"):
                if path.stat().st_mtime <= cutoff:
                    path.unlink()
        self.hits = self.replayed = 0

    def page(self, params, fetch):
        path = self.run / ("page-" + key(params) + ".json")
        if path.exists():
            self.replayed += 1
            return json.loads(path.read_text(encoding="utf-8"))
        jobs = fetch()
        write_json(path, jobs)
        return jobs

    def detail(self, jid, fetch):
        name = "job-" + key(str(jid)) + ".json"
        done = self.run / name
        cached = self.cache / name
        if done.exists():
            self.replayed += 1
            return json.loads(done.read_text(encoding="utf-8"))
        if cached.exists() and time.time() - cached.stat().st_mtime < self.ttl:
            detail = json.loads(cached.read_text(encoding="utf-8"))
            self.hits += 1
        else:
            detail = fetch()
            if detail.get("description", "").strip() and self.ttl:
                write_json(cached, detail)
        # A terminal missing listing is complete only for this run.
        write_json(done, detail)
        return detail

    def finish(self):
        shutil.rmtree(self.run)


def retry_seconds(value):
    if not value:
        return 0
    try:
        return max(0, int(value))
    except ValueError:
        try:
            return max(0, parsedate_to_datetime(value).timestamp() - time.time())
        except (ValueError, TypeError, OverflowError):
            return 0


def warm_up(session):
    """Visit the homepage once so later requests carry LinkedIn's guest cookies.

    Direct connection only. Behind the rotating proxy a session lasts until the
    next 429, so this would load the homepage thousands of times per run over
    metered traffic. Best effort: a failed visit never stops the job.
    """
    if getattr(session, "proxies", None):
        return
    try:
        status = session.get(HOME_URL, timeout=15).status_code
    except RequestException as e:
        print(f"Warm-up failed ({type(e).__name__}), continuing without cookies", flush=True)
        return
    print(f"Warm-up: HTTP {status}, {len(session.cookies)} cookies", flush=True)
    time.sleep(random.uniform(2, 5))


class PacedSession:
    """One cooldown shared by search and detail requests, including restarts."""

    def __init__(self, session, delays, root=STATE):
        self.session = session
        self.delays = delays
        self.path = root / "pace.json"
        self.factor = 1.0
        self.until = 0
        self.throttled = 0
        self.proxied = bool(getattr(session, "proxies", None))
        # Per browser: requests and 429s, and the same for the first request
        # of a session (the fair comparison, since it has no history).
        self.browser = getattr(session, "impersonate", None) or "unknown"
        self.browser_stats = {}
        self.reconnects = 0
        self._begin()
        if self.path.exists() and not self.proxied:
            self.factor, self.until = json.loads(self.path.read_text())

    def _begin(self):
        self.fresh = True
        self.started = time.time()
        self.requests = 0
        self.port = None

    def _expired(self):
        return (self.requests >= SESSION_REQUESTS
                or time.time() - self.started >= SESSION_SECONDS)

    def _reconnected(self, response):
        """True if curl silently opened a new connection, i.e. the proxy gave
        the same cookies a new exit IP. Visible as a changed local port."""
        port, self.port = self.port, getattr(response, "local_port", None)
        return None not in (port, self.port) and port != self.port

    def _rotate(self):
        """New session = new connection to the proxy = new exit IP, no cookies
        and a random browser. One session keeps its proxy connection alive,
        which pins the IP that got throttled."""
        old = self.session
        self.browser = random.choice(IMPERSONATIONS)
        self._begin()
        self.session = curl_requests.Session(
            impersonate=self.browser,
            headers=dict(old.headers), proxies=old.proxies, trust_env=False,
        )
        old.close()

    def _count(self, throttled):
        stats = self.browser_stats.setdefault(
            self.browser, {"requests": 0, "throttled": 0, "first": 0, "first_throttled": 0})
        stats["requests"] += 1
        stats["throttled"] += throttled
        if self.fresh:
            stats["first"] += 1
            stats["first_throttled"] += throttled
            self.fresh = False

    def get(self, url, params=None):
        backoffs = PROXY_BACKOFFS if self.proxied else BACKOFFS
        for attempt in range(len(backoffs) + 1):
            base = random.uniform(*self.delays)
            if self.proxied:
                # A retry goes out on a new IP: only its short cooldown applies.
                wait = base if attempt == 0 else max(0, self.until - time.time())
            else:
                if params is None:
                    base *= 0.5
                wait = max(self.until - time.time(), base * self.factor)
            time.sleep(wait)
            if self.proxied and self._expired():
                self._rotate()
            self.requests += 1
            try:
                response = self.session.get(url, params=params, timeout=30)
            except RequestException:
                if attempt == len(backoffs):
                    raise RuntimeError("LinkedIn transport retries exhausted") from None
                if self.proxied:
                    self._rotate()
                self.until = time.time() + backoffs[attempt]
                continue
            status = response.status_code
            self._count(status == 429)
            reconnected = self.proxied and self._reconnected(response)
            self.reconnects += reconnected
            if status == 429:
                self.throttled += 1
                if self.proxied:
                    self._rotate()
                    reconnected = False
                else:
                    self.factor = min(8, self.factor * 2)
            if reconnected:
                self._rotate()
            if status == 429 or status >= 500 or status == 408:
                if attempt == len(backoffs):
                    break
                delay = max(backoffs[min(attempt, len(backoffs)-1)],
                            retry_seconds(response.headers.get("Retry-After")))
                self.until = time.time() + delay
                write_json(self.path, [self.factor, self.until])
                print(f"HTTP {status}, cooldown {delay:.1f}s, pacing ×{self.factor:.2f}", flush=True)
                continue
            if status >= 400 and status not in (404, 410):
                raise RuntimeError(f"LinkedIn HTTP {status}")
            self.factor = max(1, self.factor * 0.95)
            self.until = 0
            write_json(self.path, [self.factor, self.until])
            return response
        raise RuntimeError(f"HTTP {status} retries exhausted, checkpoint retained")
