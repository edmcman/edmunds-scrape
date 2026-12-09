import logging
import random
import re
import tempfile
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass

from patchright.sync_api import Response, sync_playwright
from patchright.sync_api import TimeoutError as PlaywrightTimeout

from .config import Config, Selection

log = logging.getLogger(__name__)

CALCULATOR_URL = "https://www.edmunds.com/calculators/car-lease.html"
JSON_TARGETS = ("calculate", "corepercent", "lease-terms", "incentives?", "leasepayment")
NEGATIVE_TARGETS = ("lease-terms", "incentives?")
# leasepayment is the only response we can't do without
MANDATORY_TARGETS = ("leasepayment",)
# Switching styles fires several leasepayment requests mixing old and new values; only the last is consistent
QUIET_SECONDS = 3
# A fresh tab per model drew Akamai blocks within an hour; tab memory only matters over longer spans
RECYCLE_SECONDS = 30 * 60
SELECT_APIS = {"make": "/makes/", "model": "/submodels/", "year": "/years", "style": "/styles/"}
YEARS_API = re.compile(r"/years/?(\?|$)")


def electric_model(years: dict) -> bool:
    """Whether any year of the model in a years-API response is in Edmunds' Electric category."""
    return any("electric" in y.get("edmundsTypeCategories", {})
               for sub in years.get("results", {}).values() for y in sub.get("years", {}).values())


def electric_style(styles: dict, slug: str) -> bool:
    """Whether the style is a battery EV: its engine code is "(electric ...)", unlike "(... gas/electric ...)" hybrids.
    A style missing from the response is kept rather than silently dropped."""
    name = next((s["name"] for s in styles.get("results", []) if s.get("slug") == slug), None)
    return name is None or "(electric" in name


class Blocked(Exception):
    """Edmunds' bot protection served its Access Denied page; retrying only makes it worse."""


def retry[T](fn: Callable[[], T], attempts: int, on: type[Exception], recover: Callable[[Exception], None],
             give_up: Callable[[Exception], T]) -> T:
    for i in range(attempts):
        try:
            return fn()
        except on as e:
            if isinstance(e, Blocked) or i == attempts - 1:
                return give_up(e)
            recover(e)


@dataclass(frozen=True)
class Captured:
    url: str
    status: int
    target: str | None
    body: dict | None
    query: dict[str, str]
    at: float


def json_target(url: str) -> str | None:
    return next((t for t in JSON_TARGETS if t in url), None)


def lowercase_query(url: str) -> dict[str, str]:
    return {k.lower(): v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).items()}


def rss_mb() -> int:
    return int(open("/proc/self/status").read().split("VmRSS:")[1].split()[0]) // 1024


def style_id(sel: Selection) -> str:
    return sel.style.split("-")[1]


class Session:
    """A browser on the Edmunds lease calculator plus a cursor into the captured network responses."""

    def __init__(self, config: Config):
        self.config = config
        self.cursor = 0
        self.traffic: list[Captured] = []
        self.opened = time.monotonic()
        log.info("Launching browser")
        # A fresh profile per run: once Akamai flags a profile's cookies, it stays blocked. Not in /tmp: snap Chromium
        # gets a private /tmp (RAM-backed here), so profiles there leak and our cleanup never sees them
        self.tmp_profile = None if config.profile_dir else tempfile.TemporaryDirectory(prefix=".profile-", dir=config.out_dir)
        self.pw = sync_playwright().start()
        # A persistent-context, headed, unmodified browser is what keeps Akamai's bot detection happy
        self.ctx = self.pw.chromium.launch_persistent_context(
            config.profile_dir or self.tmp_profile.name, headless=config.headless, no_viewport=True, executable_path=config.chrome_binary,
            locale="en-US", timezone_id="America/New_York")
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.page.on("response", self._record)
        try:
            self.page.goto(CALCULATOR_URL)
            self.settle()
        except BaseException:
            self.__exit__()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.ctx.close()
        self.pw.stop()
        if self.tmp_profile:
            self.tmp_profile.cleanup()

    def _record(self, r: Response):
        if "edmunds.com" not in r.url:
            return
        target = json_target(r.url)
        body = None
        if (target or any(a in r.url for a in SELECT_APIS.values())) and "application/json" in r.headers.get("content-type", ""):
            try:
                body = r.json()
            except Exception as e:
                log.debug(f"Could not read body of {r.url}: {e}")
        self.traffic.append(Captured(r.url, r.status, target, body, lowercase_query(r.url), time.monotonic()))

    def _latest(self, matches: Callable[[str], bool]) -> dict:
        return next((r.body for r in reversed(self.traffic) if r.body is not None and matches(r.url)), {})

    def electric(self, sel: Selection) -> bool:
        """After `goto(sel)`: whether Edmunds classes the selected model, or the selected style, as electric."""
        match sel.next_unset():
            case "year":
                return electric_model(self._latest(YEARS_API.search))
            case None:
                return electric_style(self._latest(lambda url: SELECT_APIS["style"] in url), sel.style)
            case _:
                return True

    def pause(self, mean: float | None = None):
        # wait_for_timeout, unlike time.sleep, keeps dispatching response events
        self.page.wait_for_timeout(random.expovariate(1 / (mean or self.config.pause)) * 1000)

    def wait_until(self, pred: Callable[[], bool], timeout: float = 10):
        deadline = time.monotonic() + timeout
        while not pred():
            if time.monotonic() > deadline:
                raise PlaywrightTimeout(f"Timed out after {timeout}s")
            self.page.wait_for_timeout(250)

    def _blocked(self, why: str):
        self.screenshot("blocked")
        raise Blocked(f"{why}; try again later")

    def settle(self):
        if "Access Denied" in self.page.title():
            self._blocked("Edmunds returned Access Denied")
        try:
            self._dropdown("make").wait_for(state="attached", timeout=45_000)
        except PlaywrightTimeout:
            # The 403 page now renders client-side, so the title check above can miss it
            self._blocked("Edmunds returned Access Denied" if "Access Denied" in self.page.content()
                          else "The calculator never rendered")
        self.pause(3)
        for _ in range(random.randint(2, 4)):
            self.page.mouse.wheel(0, random.randint(250, 600))
            self.pause(1)
        self.page.evaluate("window.scrollTo(0, 0)")

    def screenshot(self, name: str):
        if self.config.debug:
            self.page.screenshot(path=self.config.out_dir / f"{name}.png", full_page=True)

    def _click(self, selector: str):
        self.page.locator(selector).first.click()
        self.pause()

    def setup(self):
        self.screenshot("setup")
        for label in (self.config.miles, self.config.months):
            self._click(f'xpath=//span[text()="{label}"]')
        self._click('div[data-tracking-id="provide_zip_code"] button')
        self.page.locator('input[aria-label="Enter zip code"]').first.fill(self.config.zip_code)
        self._click("xpath=//button[text()='Update']")

    def reload(self, sel: Selection | None = None):
        try:
            self.page.reload(wait_until="domcontentloaded")
        except PlaywrightTimeout:
            log.warning("Reload timed out; navigating to the calculator again")
            self.page.goto(CALCULATOR_URL, wait_until="domcontentloaded")
        self._ready(sel)

    def recycle(self):
        """Swap in a fresh tab now and then: a long-lived page accumulates network objects in the renderer, the driver and here."""
        log.info(f"Memory: rss={rss_mb()}MB driver_objects={len(self.page._impl_obj._connection._objects)} "
                 f"traffic={len(self.traffic)} tab_age={(time.monotonic() - self.opened) / 60:.0f}min")
        if time.monotonic() - self.opened < RECYCLE_SECONDS:
            return
        self.opened = time.monotonic()
        old, self.page = self.page, self.ctx.new_page()
        self.page.on("response", self._record)
        old.close()
        self.traffic, self.cursor = [], 0
        self.page.goto(CALCULATOR_URL, wait_until="domcontentloaded")
        self._ready()

    def _ready(self, sel: Selection | None = None):
        self.settle()
        self.screenshot("reload")
        self.setup()
        if sel is not None:
            self.goto(sel)

    def number(self, input_id: str) -> float:
        return float(self.page.locator(f"input#{input_id}").input_value())

    def _dropdown(self, field: str):
        return self.page.locator(f'select[name="select-{field}"]')

    def _values(self, field: str) -> list[str]:
        return self._dropdown(field).locator("option").evaluate_all("os => os.map(o => o.value)")

    def options(self, field: str) -> list[str]:
        dropdown = self._dropdown(field)
        dropdown.wait_for(state="visible", timeout=10_000)
        self.wait_until(dropdown.is_enabled)
        values = self._values(field)
        log.debug(f"Options for {field}: {values}")
        if len(values) <= 1:
            log.warning(f"No options for {field}; probably none exist, but we could be stuck")
            self.screenshot("nooptions")
            return []
        return [v for v in values if v]

    def select(self, field: str, value: str) -> bool:
        dropdown = self._dropdown(field)
        if dropdown.input_value() == value:
            return True
        values = self._values(field)
        if len(values) > 1 and value not in values:
            log.warning(f"{field}={value} is not one of {values}")
            return False
        dropdown.select_option(value)
        self.pause()
        return True

    def goto(self, sel: Selection) -> list[str] | None:
        """Select `sel` in the dropdowns. Returns the options for the next unset field, or None if `sel` is unreachable."""
        field = "make"

        def attempt():
            nonlocal field
            for field, value in sel.items():
                if value is None:
                    return self.options(field)
                if not self.select(field, value):
                    return None
            return []

        def recover(_):
            log.warning(f"Timeout selecting {field} for {sel}")
            self.screenshot("timeout")
            self.reload()

        def give_up(e):
            if self._hit(SELECT_APIS[field]):
                log.warning(f"Skipping {sel}; the {field} API responded, so it's probably a website bug")
                return None
            raise e

        return retry(attempt, 10, PlaywrightTimeout, recover, give_up)

    def _fresh(self):
        return self.traffic[self.cursor:]

    def _hit(self, target: str, failed: bool = False) -> bool:
        return any(target in r.url and (not failed or r.status >= 400) for r in self._fresh())

    def _matching(self, sel: Selection, target: str) -> list[Captured]:
        return [r for r in self._fresh()
                if r.target == target and r.body is not None and r.query.get("styleid") == style_id(sel)]

    def received(self, sel: Selection) -> bool:
        quiet = all(time.monotonic() - r.at > QUIET_SECONDS for r in self._fresh() if r.target == "leasepayment")
        return quiet and all(self._matching(sel, t) for t in MANDATORY_TARGETS)

    def rejected(self) -> bool:
        return any(self._hit(t, failed=True) for t in NEGATIVE_TARGETS)

    def drain_json(self, sel: Selection | None = None) -> dict:
        latest = {} if sel is None else {t: rs[-1] for t in JSON_TARGETS if (rs := self._matching(sel, t))}
        # Keep only recent dropdown responses (for `electric`); everything else is consumed
        self.traffic = [r for r in self.traffic if r.target is None and r.body is not None][-20:]
        self.cursor = len(self.traffic)
        return {t: r.body | {"msrp": r.query["msrp"]} if t == "leasepayment" else r.body for t, r in latest.items()}

    def capture(self, sel: Selection) -> dict | None:
        """Wait for the lease responses for the currently selected style. None if Edmunds rejects it."""

        def attempt():
            self.screenshot("capture")
            self.wait_until(lambda: self.received(sel), timeout=20)
            price = self._matching(sel, "leasepayment")[-1].query["benchmarkprice"]
            if float(price) != self.number("salesPrice"):
                raise PlaywrightTimeout(f"leasepayment price {price} doesn't match the page's sales price")
            return True

        def recover(e):
            log.debug(f"No usable lease responses for {sel} ({e}); reloading")
            self.page.wait_for_timeout(5000)
            self.drain_json()
            self.reload(sel)

        def give_up(e):
            # Blocks raise Blocked before getting here, so this is one style Edmunds won't price; don't kill the run
            log.warning(f"Skipping {sel}: " + ("Edmunds returned an error" if self.rejected() else f"no usable lease data ({e})"))
            self.drain_json()
            return False

        return self.drain_json(sel) if retry(attempt, 5, Exception, recover, give_up) else None
