import json
import logging
import random
import re
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path

from tqdm import tqdm

from .browser import Session
from .config import Config, Selection
from .lease import summarize

log = logging.getLogger(__name__)


def walk(session: Session, config: Config, sel: Selection, visit: Callable[[Selection], None],
         done: Callable[[Selection], bool], skip: Callable[[Selection], bool], finished: Callable[[Selection], None]):
    if not config.accepts(sel) or done(sel) or (options := session.goto(sel)) is None or skip(sel):
        return
    if (field := sel.next_unset()) is None:
        visit(sel)
    else:
        random.shuffle(options)
        for option in (bar := tqdm(options, leave=False)):
            bar.set_description(f"{field}={option}")
            walk(session, config, replace(sel, **{field: option}), visit, done, skip, finished)
    finished(sel)


def is_model(sel: Selection) -> bool:
    return sel.next_unset() == "year"


def scrape_make(session: Session, config: Config, start: Selection, partial: Path) -> dict:
    """Scrape one make, saving progress to `partial` after each style so a crash only loses the current style."""
    state = {"models": [], "styles": [], "results": {}} | (json.loads(partial.read_text()) if partial.exists() else {})
    results = state["results"]

    def finished(sel: Selection):
        if is_model(sel):
            state["models"].append(sel.model)
            partial.write_text(json.dumps(state))
            session.recycle()

    def visit(sel: Selection):
        scrape_style(sel)
        state["styles"].append(sel.key)
        partial.write_text(json.dumps(state))

    def scrape_style(sel: Selection):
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

    def done(sel: Selection) -> bool:
        return (is_model(sel) and sel.model in state["models"]) or sel.key in state["styles"]

    def skip(sel: Selection) -> bool:
        if config.ev_only and not session.electric(sel):
            log.debug(f"Skipping non-electric {sel.key}")
            return True
        return False

    walk(session, config, start, visit, done, skip, finished)
    return results


def scrape(config: Config) -> dict:
    """Scrape each make into its own checkpoint file, skipping makes that are already checkpointed."""
    results = {}
    budget = config.make_limit
    with Session(config) as session:
        session.setup()
        makes = list(config.makes) or session.options("make")
        random.shuffle(makes)
        for make in (bar := tqdm(makes)):
            bar.set_description(f"make={make}")
            start = replace(config.start, make=make)
            # A restricted run (--model etc.) must not masquerade as the whole make's checkpoint
            name = re.sub(r"[^\w.-]+", "_", start.key.replace(", ", "_")) + ("_ev" if config.ev_only else "")
            checkpoint = config.out_dir / f"{name}.json"
            if not checkpoint.exists():
                if budget <= 0:
                    continue
                budget -= 1
                partial = checkpoint.with_suffix(".partial.json")
                checkpoint.write_text(json.dumps(scrape_make(session, config, start, partial)))
                partial.unlink(missing_ok=True)
            results |= json.loads(checkpoint.read_text())
    if budget <= 0:
        log.info("Reached make limit")
    return results
