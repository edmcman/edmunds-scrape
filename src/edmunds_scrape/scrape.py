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
         skip: Callable[[Selection], bool], finished: Callable[[Selection], None]):
    if skip(sel) or not config.accepts(sel) or (options := session.goto(sel)) is None:
        return
    if (field := sel.next_unset()) is None:
        visit(sel)
    else:
        random.shuffle(options)
        for option in (bar := tqdm(options, leave=False)):
            bar.set_description(f"{field}={option}")
            walk(session, config, replace(sel, **{field: option}), visit, skip, finished)
    finished(sel)


def is_model(sel: Selection) -> bool:
    return sel.next_unset() == "year"


def scrape_make(session: Session, config: Config, start: Selection, partial: Path) -> dict:
    """Scrape one make, saving progress to `partial` after each model so a crash only loses the current model."""
    state = json.loads(partial.read_text()) if partial.exists() else {"models": [], "results": {}}
    results = state["results"]

    def finished(sel: Selection):
        if is_model(sel):
            state["models"].append(sel.model)
            partial.write_text(json.dumps(state))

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

    walk(session, config, start, visit, lambda sel: is_model(sel) and sel.model in state["models"], finished)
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
            start = replace(config.start, make=make)
            # A restricted run (--model etc.) must not masquerade as the whole make's checkpoint
            checkpoint = config.out_dir / (re.sub(r"[^\w.-]+", "_", start.key.replace(", ", "_")) + ".json")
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
