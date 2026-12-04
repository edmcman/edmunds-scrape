import argparse
import datetime
import logging
import shutil
from pathlib import Path

from tqdm.contrib.logging import logging_redirect_tqdm

from .browser import Blocked
from .config import Config, Selection
from .export import export
from .scrape import scrape


def first_on_path(*names: str) -> str | None:
    return next(filter(None, map(shutil.which, names)), None)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__ or "Scrape Edmunds lease deals")
    p.add_argument("--make", dest="makes", action="append", default=[], help="restrict to this make; repeatable")
    for field in ("model", "year", "style"):
        p.add_argument(f"--{field}", help=f"restrict to this {field} (Edmunds option value)")
    p.add_argument("--miles", type=int, default=10000)
    p.add_argument("--months", type=int, default=36)
    p.add_argument("--zip", dest="zip_code", default="17545")
    p.add_argument("--tax-rate", type=float,
                   help="override Edmunds' lease tax rate, which omits e.g. PA's 3%% lease tax (so use 0.09 there)")
    p.add_argument("--pause", type=float, default=7, help="mean seconds to pause after each click; raise to go slower")
    p.add_argument("--ev-only", action="store_true", help="only scrape battery-electric models and styles")
    p.add_argument("--make-limit", type=int, default=12, help="max makes to scrape this run")
    p.add_argument("--min-year", type=int, default=2023)
    p.add_argument("--exclude-model", action="append", default=["Sprinter"])
    p.add_argument("--good-threshold", type=float, default=7.0, help="leasehackr score for good_deals.csv")
    p.add_argument("--out", type=Path, default=Path("out"), help="output root; a Month-Year subdirectory is used")
    p.add_argument("--chrome-binary", default=first_on_path("chromium-browser", "chromium"),
                   help="defaults to a system chromium, else patchright's bundled one")
    p.add_argument("--profile", type=Path, help="reuse this browser profile directory (default: a fresh temporary one per run)")
    p.add_argument("--headed", action="store_true", help="show the browser window (run under xvfb-run -a if there is no display)")
    p.add_argument("--debug", action="store_true", help="save screenshots and log debug output to the console")
    return p.parse_args()


def setup_logging(log_file: Path, debug: bool):
    console = logging.StreamHandler()
    console.setLevel(logging.DEBUG if debug else logging.INFO)
    file = logging.FileHandler(log_file)
    file.setFormatter(logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[file, console])
    logging.getLogger("edmunds_scrape").setLevel(logging.DEBUG)
    for noisy in ("seleniumwire", "selenium", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def main():
    args = parse_args()
    out_dir = args.out / datetime.datetime.now().strftime("%B-%Y")
    out_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(out_dir / "debug.log", args.debug)
    config = Config(
        start=Selection(None, args.model, args.year, args.style),
        makes=tuple(args.makes),
        pause=args.pause,
        ev_only=args.ev_only,
        out_dir=out_dir,
        miles=args.miles,
        months=args.months,
        zip_code=args.zip_code,
        tax_rate=args.tax_rate,
        make_limit=args.make_limit,
        min_year=args.min_year,
        exclude_models=frozenset(args.exclude_model),
        good_threshold=args.good_threshold,
        debug=args.debug,
        headless=not args.headed,
        chrome_binary=args.chrome_binary,
        profile_dir=args.profile,
    )
    with logging_redirect_tqdm():
        try:
            results = scrape(config)
        except Blocked as e:
            logging.getLogger(__name__).error(f"{e}. Finished models are saved in {out_dir}/*.partial.json")
            raise SystemExit(2)
    export(results, out_dir, config.good_threshold)
