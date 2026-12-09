# edmunds-scrape

Scrapes the Edmunds lease calculator (https://www.edmunds.com/calculators/car-lease.html) with patchright,
walking make → model → year → style, capturing Edmunds' JSON XHRs, and scoring every lease term with the
Leasehackr formula (`msrp / monthly_with_tax / 12`). `notebook/` is the Colab front end: it installs this package from GitHub and runs the CLI under xvfb.

## Commands
- `uv run pytest` — unit tests (lease math only; the browser code is untested without a live site)
- `xvfb-run -a uv run edmunds-scrape --make hyundai --make-limit 1 --headed --debug` — live run

## Layout (`src/edmunds_scrape/`)
- `config.py` — `Selection` (make/model/year/style) and `Config` (CLI options, `accepts` filter)
- `browser.py` — `Session`: browser, page setup, dropdowns, cursor over captured responses, retries
- `lease.py` — pure lease math and `summarize` of captured JSON
- `scrape.py` — recursive `walk` over dropdowns, per-make checkpoints
- `export.py` — `all_data.json`, `flat_data.json`, `flat_deals.csv`, `good_deals.csv`

Output goes to `out/<Month-Year>/`. Per-make `<make>.json` files (`<make>_<model>....json` for restricted runs, `_ev` suffix with `--ev-only`) are checkpoints: existing ones are reused,
so delete them to re-scrape. While a make is in progress, `<make>.partial.json` records finished models and styles so a
crashed or blocked run resumes where it left off. Output JSON keys match the original notebook's.

## Environment
- Edmunds is behind Akamai bot protection, which 403s selenium/chromedriver and any MITM proxy (selenium-wire).
  patchright (a stealth Playwright fork) with an unmodified, headed Chromium gets through. Don't spoof the UA,
  inject navigator patches or add unusual launch flags; inconsistencies are what get flagged.
- Run headed under `xvfb-run -a`. Each run uses a fresh temporary browser profile: a persisted profile whose
  cookies Akamai has flagged stays blocked even after the IP is fine (`--profile` reuses one deliberately).
  The temporary profile lives in the output dir, not `/tmp`: snap Chromium gets a private, here RAM-backed, `/tmp`.
- A long-lived tab accumulates network objects (renderer, driver and Python), so `scrape_make` opens a fresh
  tab between models once the current one is 30 minutes old (every model drew Akamai blocks within an hour).
- Python is pinned to 3.14.10: 3.14.0–3.14.6 leak every patchright command's task through `asyncio.wait`
  (python/cpython#152569), growing a long run by ~250MB/hour.
- The CLI uses `chromium-browser`/`chromium` from PATH; otherwise run `uv run patchright install chromium`.
- Edmunds' lease tax omits state lease taxes (e.g. PA's 3% on top of 6% sales tax); pass `--tax-rate 0.09` in PA.
- Switching styles fires several `leasepayment` requests mixing the old and new style's values. `capture` only
  accepts responses whose `styleId` matches, waits for them to go quiet, and checks the price against the page.
- On Edmunds' Access Denied page the CLI stops immediately (exit 2) instead of retrying, since more requests
  prolong the block. Blocks are usually temporary.
- Lease cash and money factor vary by term: `lease.offers` picks the best unconditional rate program per term
  from the incentives response; the page's single cash amount is only the max across terms.
