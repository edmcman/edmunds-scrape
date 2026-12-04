import json
import logging
import random
from collections.abc import Callable
from dataclasses import asdict, replace

from tqdm import tqdm

from .browser import Session
from .config import Config, Selection
from .lease import summarize

log = logging.getLogger(__name__)


def walk(session: Session, config: Config, sel: Selection, visit: Callable[[Selection], None]):
    if not config.accepts(sel) or (options := session.goto(sel)) is None:
        return
    if (field := sel.next_unset()) is None:
        return visit(sel)
    random.shuffle(options)
    for option in (bar := tqdm(options, leave=False)):
        bar.set_description(f"{field}={option}")
        walk(session, config, replace(sel, **{field: option}), visit)


def scrape_make(session: Session, config: Config, start: Selection) -> dict:
    results = {}

    def visit(sel: Selection):
        if (responses := session.capture(sel)) is None:
            return
        try:
            summary = summarize(responses, session.number("salesPrice"), session.number("cashIncentives"),
                                sel.make, config.miles, config.tax_rate, sel.key)
        except Exception:
            log.exception(f"Failed to summarize {sel}")
            return
        if summary is None:
            return
        best = max(summary["allterms"].values(), key=lambda t: t["leasehackr"])
        (log.warning if best["leasehackr"] > 6 else log.info)(f"Best leasehackr score {best['leasehackr']:.2f} for {sel.key}")
        results[sel.key] = summary | {"d": asdict(sel)}

    walk(session, config, start, visit)
    return results


def scrape(config: Config) -> dict:
    """Scrape each make into its own checkpoint file, skipping makes that are already checkpointed."""
    results = {}
    budget = config.make_limit
    with Session(config) as session:
        session.setup()
        makes = [config.start.make] if config.start.make else session.options("make")
        random.shuffle(makes)
        for make in (bar := tqdm(makes)):
            bar.set_description(f"make={make}")
            checkpoint = config.out_dir / f"{make}.json"
            if not checkpoint.exists():
                if budget <= 0:
                    continue
                budget -= 1
                checkpoint.write_text(json.dumps(scrape_make(session, config, replace(config.start, make=make))))
            results |= json.loads(checkpoint.read_text())
    if budget <= 0:
        log.info("Reached make limit")
    return results
