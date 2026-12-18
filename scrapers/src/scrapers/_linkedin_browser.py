"""LinkedIn session for the direct connection: curl_cffi plus one real browser.

LinkedIn answers a 429 with a JavaScript check: the server sets an unsigned
`ccookie`, the page's script signs it (valid 20 minutes) and reloads. curl_cffi
runs no JavaScript, so on its own it keeps failing that check. Here one
CloakBrowser stays open and is used only on a 429: it is given the refused page
with its unsigned cookie, lets the script run and hands its cookies back to
curl_cffi, which does all the fetching. (Loading the URL afresh is not enough:
LinkedIn often lets the browser in without a check, so nothing gets signed.)

Measured on the server's IP, 2026-12-17, alternating requests: 18% refused with
the signed cookie, 44-48% without; right after a 429, 1 of 17 retries refused
instead of 19 of 42. Dropping the cookies without a browser did not help.

Direct connection only. Browser and curl_cffi must share one IP and one browser
identity, and every connection through the rotating proxy gets another IP.
"""

import atexit
import random
import re
import time

from cloakbrowser import launch
from curl_cffi import requests as curl_requests
from curl_cffi.requests import BrowserType

from ._linkedin_state import ACCEPT_LANGUAGE, HOME_URL, IMPERSONATIONS, warm_up

MAX_FAILURES = 3


def curl_profile(user_agent):
    """curl_cffi profile of the browser's Chrome version, else the next older."""
    major = int(re.search(r"Chrome/(\d+)", user_agent).group(1))
    known = [int(m.group(1)) for b in BrowserType if (m := re.fullmatch(r"chrome(\d+)", b.value))]
    return f"chrome{max(v for v in known if v <= major)}"


class LocalSession:
    """Stands in for a curl_cffi session; get() passes LinkedIn's check itself."""

    proxies = None

    def __init__(self):
        self.browser = self.context = self.page = None
        self.checks = self.passed = self.failures = 0
        atexit.register(self.close)
        try:
            self._open()
        except Exception as e:
            print(f"Browser unavailable ({type(e).__name__}), continuing without it", flush=True)
            self._close_browser()
            self.failures = MAX_FAILURES
            self.impersonate = random.choice(IMPERSONATIONS)
            self.client = curl_requests.Session(impersonate=self.impersonate)
            self.client.headers["Accept-Language"] = ACCEPT_LANGUAGE
            warm_up(self.client)
        print(f"Browser profile: {self.impersonate}", flush=True)

    def _open(self):
        """Start the browser, visit the homepage, mirror its identity in curl_cffi."""
        self.browser = launch()
        self.context = self.browser.new_context(locale="de-DE")
        self.page = self.context.new_page()
        self.page.goto(HOME_URL, wait_until="domcontentloaded", timeout=45_000)
        time.sleep(random.uniform(2, 5))
        agent = self.page.evaluate("navigator.userAgent")
        hints = self.page.evaluate("navigator.userAgentData && navigator.userAgentData.toJSON()")
        headers = {"Accept-Language": ACCEPT_LANGUAGE, "User-Agent": agent}
        if hints:
            headers["sec-ch-ua"] = ", ".join(
                f'"{b["brand"]}";v="{b["version"]}"' for b in hints["brands"])
            headers["sec-ch-ua-platform"] = f'"{hints["platform"]}"'
        self.impersonate = curl_profile(agent)
        self.client = curl_requests.Session(impersonate=self.impersonate, headers=headers)
        self._copy_cookies()

    def _ccookie(self):
        return next((c["value"] for c in self.context.cookies(HOME_URL)
                     if c["name"] == "ccookie"), None)

    def _copy_cookies(self):
        """Replace, not add: leftovers such as an unsigned ccookie get refused."""
        self.client.cookies.clear()
        for c in self.context.cookies(HOME_URL):
            self.client.cookies.set(c["name"], c["value"], domain=c["domain"], path=c["path"])

    def _sign(self, refused):
        """Let the browser pass the check in a refused response. False on failure."""
        try:
            unsigned = next((c.value for c in self.client.cookies.jar if c.name == "ccookie"), None)
            if self.browser is None:
                old = self.client
                self._open()
                old.close()
            if unsigned:
                self.context.add_cookies([{"name": "ccookie", "value": unsigned,
                                           "domain": "www.linkedin.com", "path": "/"}])
                # Only the first load is served from here; the script's own
                # redirect then goes to LinkedIn with the signed cookie.
                self.page.route(lambda _: True, lambda route: route.fulfill(
                    status=429, content_type="text/html", body=refused.text), times=1)
            self.page.goto(refused.url, wait_until="domcontentloaded", timeout=45_000)
            for _ in range(20):
                if self._ccookie() not in (None, unsigned):
                    break
                self.page.wait_for_timeout(250)
            self.page.wait_for_timeout(1000)  # let the redirect finish
            self._copy_cookies()
        except Exception as e:
            self.failures += 1
            print(f"Browser check failed ({type(e).__name__}, {self.failures}/{MAX_FAILURES})", flush=True)
            self._close_browser()  # started again for the next check
            return False
        self.failures = 0
        return True

    def get(self, url, **kwargs):
        response = self.client.get(url, **kwargs)
        if response.status_code != 429 or self.failures >= MAX_FAILURES:
            return response
        self.checks += 1
        if not self._sign(response):
            return response
        time.sleep(random.uniform(2, 4))
        response = self.client.get(url, **kwargs)
        self.passed += response.status_code != 429
        print(f"LinkedIn check: HTTP {response.status_code} after signing "
              f"({self.passed}/{self.checks} passed)", flush=True)
        return response

    def _close_browser(self):
        browser, self.browser = self.browser, None
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass

    def close(self):
        atexit.unregister(self.close)
        self._close_browser()
        self.client.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
