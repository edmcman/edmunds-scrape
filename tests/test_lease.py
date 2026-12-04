import pytest

from edmunds_scrape.lease import Deal, offers, summarize, term

DEAL = Deal(make="Hyundai", msrp=40000, selling_price=38000, incentives=1000, gov_fees=500, tax_rate=0.06, miles=10000)


def test_term_matches_hand_calculation():
    t = term(DEAL, months=36, rv=0.6, mf=0.002, acq_fee=650)
    # cap cost 38150, residual 24000: (14150 / 36) + (62150 * 0.002)
    assert t["monthly"] == pytest.approx(393.0556 + 124.3, abs=1e-3)
    assert t["monthlywithtax"] == pytest.approx(t["monthly"] * 1.06)
    assert t["leasehackr"] == pytest.approx(40000 / t["monthlywithtax"] / 12)
    assert t["fees"] == 1150
    assert "leasehackr.com/calculator?" in t["url"] and "resP=60.0" in t["url"]


def responses(terms):
    return {
        "leasepayment": {
            "msrp": "40000",
            "fees": {"combinedFees": 1150, "acquisitionFee": 650},
            "taxes": {"combinedSalesTax": 1200.0},
            "totalLeaseCost": 20000.0,
        },
        "lease-terms": {"terms": terms},
    }


def params(months):
    return {"termInMonths": months, "residualValue": 0.6, "moneyFactor": 0.002, "acquisitionFee": 650}


def test_summarize_uses_closest_mileage():
    s = summarize(responses({"7500": [params(24)], "10500": [params(36), params(39)]}), 38000, 1000, "Hyundai", 10000, 0.09, "memo")
    assert set(s["allterms"]) == {36, 39}
    assert s["govfees"] == 500
    assert s["monthlytaxpercent"] == pytest.approx(0.09)
    assert s["invoice"] is None


def test_summarize_derives_edmunds_tax_rate():
    s = summarize(responses({"10000": [params(36)]}), 38000, 1000, "Hyundai", 10000, None, "memo")
    assert s["monthlytaxpercent"] == pytest.approx(0.06)


def test_summarize_reads_invoice_from_calculate():
    r = responses({"10000": [params(36)]}) | {
        "calculate": {"results": {"tmv": {"totalWithOptions": {"baseInvoice": 37000, "baseMSRP": 40000.0}}}}
    }
    assert summarize(r, 38000, 1000, "Hyundai", 10000, 0.09, "memo")["invoice"] == 37000


@pytest.mark.parametrize("r", [{}, responses({})])
def test_summarize_missing_data(r):
    assert summarize(r, 38000, 1000, "Hyundai", 10000, 0.09, "memo") is None


STANDARD = {"incentiveId": 1, "programName": "Standard", "cash": 0,
            "incentiveTermRange": [{"startTerm": 24, "endTerm": 48, "moneyFactor": 0.003}]}
SPECIAL = {"incentiveId": 2, "programName": "Special", "cash": 0, "mutuallyExclusiveIncentiveIds": [4],
           "incentiveTermRange": [{"startTerm": 36, "endTerm": 36, "customerCash": 2000, "moneyFactor": 0.001}]}
GRAD = {"incentiveId": 3, "programName": "Grad", "cash": 0, "conditionCategory": "College Grad",
        "incentiveTermRange": [{"startTerm": 24, "endTerm": 60, "customerCash": 500}]}
BONUS = {"incentiveId": 4, "programName": "Bonus", "cash": 0,
         "incentiveTermRange": [{"startTerm": 24, "endTerm": 60, "customerCash": 750}]}


def test_offers_per_term():
    assert {(o.program, o.cash, o.mf) for o in offers([STANDARD, SPECIAL, GRAD, BONUS], 36)} == {
        ("Standard", 750, 0.003), ("Special", 2000, 0.001)}
    assert {(o.program, o.cash, o.mf) for o in offers([STANDARD, SPECIAL, GRAD, BONUS], 24)} == {("Standard", 750, 0.003)}
    assert [(o.cash, o.mf) for o in offers([BONUS, GRAD], 36)] == [(750, None)]


def test_summarize_picks_best_offer_per_term():
    r = responses({"10000": [params(24), params(36)]}) | {"incentives?": {"incentives": [STANDARD, SPECIAL]}}
    terms = summarize(r, 38000, 99999, "Hyundai", 10000, 0.09, "memo")["allterms"]
    assert (terms[24]["program"], terms[24]["incentives"], terms[24]["mf"]) == ("Standard", 0, 0.003)
    assert (terms[36]["program"], terms[36]["incentives"], terms[36]["mf"]) == ("Special", 2000, 0.001)
