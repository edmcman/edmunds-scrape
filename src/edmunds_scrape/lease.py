"""Lease math from https://leasehackr.com/blog/2016/4/17/how-to-calculate-lease-payments-by-hand"""

import logging
import urllib.parse
from dataclasses import dataclass, replace

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Deal:
    make: str
    msrp: float
    selling_price: float
    incentives: float
    gov_fees: float
    tax_rate: float
    miles: int


@dataclass(frozen=True)
class Offer:
    program: str
    cash: float
    mf: float | None


def covering(incentive: dict, months: int) -> dict | None:
    return next((r for r in incentive.get("incentiveTermRange", []) if r["startTerm"] <= months <= r["endTerm"]), None)


def offers(incentives: list[dict], months: int) -> list[Offer]:
    """One offer per rate program for `months`, plus whatever bonus cash it combines with.
    Conditional programs (college grad, military, loyalty, ...) are ignored."""
    usable = [(i, r) for i in incentives if not i.get("conditionCategory") and (r := covering(i, months))]
    rates = [(i, r) for i, r in usable if "moneyFactor" in r]
    bonuses = [(i, r) for i, r in usable if "moneyFactor" not in r]

    def cash(i, r):
        return i.get("cash", 0) + r.get("customerCash", 0)

    def exclusive(a, b):
        return b["incentiveId"] in a.get("mutuallyExclusiveIncentiveIds", []) or \
            a["incentiveId"] in b.get("mutuallyExclusiveIncentiveIds", [])

    def bonus(rate=None):
        return sum(cash(b, r) for b, r in bonuses if rate is None or not exclusive(rate, b))

    return [Offer(i["programName"], cash(i, r) + bonus(i), r["moneyFactor"]) for i, r in rates] or \
        [Offer("bonus cash only", bonus(), None)]


def leasehackr_url(deal: Deal, months: int, rv: float, mf: float, acq_fee: float, memo: str) -> str:
    params = {
        "make": deal.make, "miles": deal.miles, "msrp": deal.msrp, "sales_price": deal.selling_price,
        "months": months, "mf": mf, "msd": 0, "dp": 0, "dealer_fee": 0, "acq_fee": acq_fee, "disp_fee": 395,
        "taxed_inc": deal.incentives, "untaxed_inc": 0, "rebate": 0, "resP": rv * 100, "reg_fee": deal.gov_fees,
        "sales_tax": deal.tax_rate * 100, "demo_mileage": 0, "monthlyTax_radio": "true", "bmw_demo_25": "true",
        "dealerFee_check": "false", "govFee_check": "false", "memo": memo,
    }
    return "https://leasehackr.com/calculator?" + urllib.parse.urlencode(params)


def term(deal: Deal, months: int, rv: float, mf: float, acq_fee: float, memo: str = "") -> dict:
    fees = deal.gov_fees + acq_fee
    cap_cost = deal.selling_price - deal.incentives + fees
    residual = deal.msrp * rv
    monthly = (cap_cost - residual) / months + (cap_cost + residual) * mf
    with_tax = monthly * (1 + deal.tax_rate)
    return {
        "monthly": monthly,
        "monthlywithtax": with_tax,
        "leasehackr": deal.msrp / with_tax / 12,
        "months": months,
        "fees": fees,
        "rv": rv,
        "mf": mf,
        "url": leasehackr_url(deal, months, rv, mf, acq_fee, memo),
    }


def summarize(responses: dict, selling_price: float, incentives: float, make: str, miles: int, tax_rate: float | None,
              memo: str) -> dict | None:
    if (lp := responses.get("leasepayment")) is None:
        log.warning(f"No leasepayment response for {memo}")
        return None

    msrp = float(lp["msrp"])

    match responses.get("calculate"):
        case {"results": {"tmv": {"totalWithOptions": {"baseInvoice": invoice, "baseMSRP": calc_msrp}}}}:
            assert calc_msrp == msrp, f"MSRP disagreement: {calc_msrp} != {msrp}"
        case _:
            invoice = None

    if not (terms := responses.get("lease-terms", {}).get("terms")):
        log.warning(f"No lease terms for {memo}: {responses.get('lease-terms')}")
        return None
    # Some models only offer e.g. 10,500 miles/yr, so take the closest available
    term_miles = min(map(int, terms), key=lambda m: abs(m - miles))
    if term_miles != miles:
        log.warning(f"No {miles} mile lease term for {memo}, using {term_miles}")
    params = terms[str(term_miles)]

    deal = Deal(
        make=make,
        msrp=msrp,
        selling_price=selling_price,
        incentives=incentives,
        gov_fees=lp["fees"]["combinedFees"] - lp["fees"]["acquisitionFee"],
        # Edmunds taxes the whole lease up front; its payment delta also includes capitalized fees, so don't use that
        tax_rate=lp["taxes"]["combinedSalesTax"] / lp["totalLeaseCost"] if tax_rate is None else tax_rate,
        miles=term_miles,
    )
    # Cash and money factor vary by term; the page's single incentive amount is just the largest cash on offer
    incentive_list = (responses.get("incentives?") or {}).get("incentives")
    if incentive_list is None:
        log.warning(f"No incentives response for {memo}; applying the page's incentives to every term")

    def best(p: dict) -> dict:
        months = p["termInMonths"]
        options = offers(incentive_list, months) if incentive_list is not None else [Offer("page", incentives, None)]
        return max((term(replace(deal, incentives=o.cash), months, p["residualValue"],
                         p["moneyFactor"] if o.mf is None else o.mf, p["acquisitionFee"], memo)
                    | {"incentives": o.cash, "program": o.program} for o in options),
                   key=lambda t: t["leasehackr"])

    return {
        "allterms": {p["termInMonths"]: best(p) for p in params},
        "sellingprice": selling_price,
        "monthlytaxpercent": deal.tax_rate,
        "invoice": invoice,
        "msrp": msrp,
        "leaseparams": params,
        "incentives": incentives,
        "govfees": deal.gov_fees,
    }
