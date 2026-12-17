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
BACKOFFS = (30, 60, 120)
# Behind a rotating proxy a 429 is answered by switching exit IP (fresh
# session), so the retry needs only a short pause and pacing is left alone.
# 16 retries: many of the proxy's residential IPs are throttled too, and with
# 4 retries one unlucky streak of IPs crashed the whole run (8 times on the
# 2026-12-14 resume). Each retry is a new IP, so more tries rather than longer
# waits; worst case ~3 min for one request.
PROXY_BACKOFFS = (2, 2, 3, 3, 5, 5, 5, 10, 10, 10, 15, 15, 20, 20, 30, 30)

# Default pause range in seconds between requests. The long one protects a
# single IP from being blocked; behind the rotating proxy it only cost time.
DELAYS = (8.0, 15.0)
PROXY_DELAYS = (1.0, 3.0)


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
        if self.path.exists() and not self.proxied:
            self.factor, self.until = json.loads(self.path.read_text())

    def _rotate(self):
        """New session = new connection to the proxy = new exit IP. One session
        keeps its proxy connection alive, which pins the IP that got throttled."""
        old = self.session
        self.session = curl_requests.Session(
            impersonate=getattr(old, "impersonate", None) or "chrome",
            headers=dict(old.headers), proxies=old.proxies, trust_env=False,
        )
        old.close()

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
            if status == 429:
                self.throttled += 1
                if self.proxied:
                    self._rotate()
                else:
                    self.factor = min(8, self.factor * 2)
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
