import math
import httpx
from hedge_data import core


def test_yahoo_symbol():
    assert core.yahoo_symbol("USDTWD") == "USDTWD=X"
    assert core.yahoo_symbol("EURUSD") == "EURUSD=X"
    assert core.yahoo_symbol("NVDA") == "NVDA"
    assert core.yahoo_symbol("CL=F") == "CL=F"


def test_summarize_and_vol():
    closes = [100 * (1.01 ** i) for i in range(80)]
    s = core.summarize_series({"symbol": "X", "points": [(1_700_000_000 + i * 86400, c) for i, c in enumerate(closes)]})
    assert s["chg_pct"]["1d"] == 1.0
    assert s["realized_vol_ann_pct"]["20d"] < 0.01  # constant return -> ~0 vol


def test_correlation_perfect():
    a = [100 + i + (i % 3) for i in range(40)]
    assert core.correlation(a, a) == 1.0
    assert core.correlation(a[:5], a[:5]) is None


def test_extract_annual_dedups_restatements():
    facts = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
        {"form": "10-K", "fp": "FY", "end": "2024-01-28", "val": 1},
        {"form": "10-K", "fp": "FY", "end": "2024-01-28", "val": 2},
        {"form": "10-Q", "fp": "Q1", "end": "2024-04-28", "val": 9}]}}}}}
    assert core.extract_annual(facts)["revenue"] == [{"period_end": "2024-01-28", "usd": 2}]


def test_fetch_series_with_mock():
    def handler(req):
        return httpx.Response(200, json={"chart": {"result": [{"meta": {"currency": "TWD", "exchangeName": "CCY"},
            "timestamp": [1, 2, 3], "indicators": {"quote": [{"close": [30.0, None, 31.0]}]}}]}})
    c = httpx.Client(transport=httpx.MockTransport(handler))
    core._CACHE.clear()
    s = core.fetch_series("USDTWD", client=c)
    assert s["points"] == [(1, 30.0), (3, 31.0)]


def test_companies_consistent():
    for t, co in core.load_companies().items():
        assert set(co["fx_pairs"]) == set(co["fx_rationale"]), t
