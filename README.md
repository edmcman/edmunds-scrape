# edmunds-scrape

Find good car leases by scraping Edmunds' lease calculator and scoring each deal with the Leasehackr formula.

```sh
uv sync
xvfb-run -a uv run edmunds-scrape --headed --make hyundai --zip 17545 --miles 10000 --months 36
```

Results land in `out/<Month-Year>/`; `good_deals.csv` lists deals with a Leasehackr score ≥ `--good-threshold` (7).
Needs Chromium (system, or `uv run patchright install chromium`); see `AGENTS.md`.
