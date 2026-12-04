import json
import logging
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)


def flatten(results: dict) -> list[dict]:
    return [
        {"fullmodel": name, "msrp": v["msrp"], "invoice": v["invoice"], "incentives": v["incentives"],
         "govfees": v["govfees"], "termlen": termlen, **details, **v["d"]}
        for name, v in results.items() if "allterms" in v
        for termlen, details in v["allterms"].items()
    ]


def export(results: dict, out_dir: Path, good_threshold: float):
    flat = flatten(results)
    (out_dir / "all_data.json").write_text(json.dumps(results))
    (out_dir / "flat_data.json").write_text(json.dumps(flat))
    if not flat:
        log.warning("No deals found")
        return
    deals = pd.DataFrame(flat).set_index(["fullmodel", "termlen"])
    deals.to_csv(out_dir / "flat_deals.csv")
    good = deals[deals.leasehackr >= good_threshold].sort_values("leasehackr", ascending=False)
    good.to_csv(out_dir / "good_deals.csv")
    log.info(f"{len(good)} of {len(deals)} deals score >= {good_threshold}")
    if not good.empty:
        print(good[["monthlywithtax", "leasehackr", "msrp"]].to_string())
