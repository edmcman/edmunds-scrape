from edmunds_scrape.browser import YEARS_API, electric_model, electric_style

EV6_YEARS = {"results": {"gt-line": {"years": {
    "2026": {"edmundsTypeCategories": {"suv": {"id": 12}, "electric": {"id": 5, "name": "Electric"}}}}}}}
SPORTAGE_YEARS = {"results": {"suv": {"years": {"2026": {"edmundsTypeCategories": {"suv": {"id": 12}}}}}}}
STYLES = {"results": [
    {"slug": "st-1-wind-4dr-suv", "name": "Wind 4dr SUV (electric DD)"},
    {"slug": "st-2-x-line-4dr-suv", "name": "X-Line 4dr SUV AWD (1.6L 4cyl Turbo gas/electric plug-in hybrid 6A)"},
    {"slug": "st-3-lx-4dr-suv", "name": "LX 4dr SUV (2.5L 4cyl 8A)"},
]}


def test_electric_model():
    assert electric_model(EV6_YEARS)
    assert not electric_model(SPORTAGE_YEARS)
    assert not electric_model({})


def test_electric_style_excludes_hybrids_and_gas():
    assert electric_style(STYLES, "st-1-wind-4dr-suv")
    assert not electric_style(STYLES, "st-2-x-line-4dr-suv")
    assert not electric_style(STYLES, "st-3-lx-4dr-suv")
    assert electric_style(STYLES, "st-9-unknown")


def test_years_api_pattern():
    assert YEARS_API.search("https://www.edmunds.com/gateway/api/vehicle/v4/makes/kia/models/ev6/years")
    assert not YEARS_API.search("https://www.edmunds.com/gateway/api/vehicle/v4/makes/kia/models/ev6/years/2026/styles/")
