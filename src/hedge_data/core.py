"""Data fetching + pure calculations. No MCP imports so it is testable offline."""
from __future__ import annotations

import json
import math
import os
import statistics
import time
from datetime import datetime, timezone
from importlib import resources
from typing import Any

import httpx

UA = {"User-Agent": "Mozilla/5.0 (hedge-data-mcp research client)"}
_TIMEOUT = 20.0
_CACHE: dict[str, tuple[float, Any]] = {}
CACHE_TTL = 300  # seconds


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def envelope(data: Any, source: str, warnings: list[str] | None = None) -> dict:
    """Uniform wrapper so the downstream decision agent always sees provenance."""
    return {"data": data, "source": source, "fetched_at": now_iso(), "warnings": warnings or []}


def load_companies() -> dict:
    with resources.files("hedge_data").joinpath("companies.json").open(encoding="utf-8") as f:
        return {k: v for k, v in json.load(f).items() if not k.startswith("_")}


def get_json(url: str, params: dict | None = None, headers: dict | None = None,
             client: httpx.Client | None = None) -> Any:
    key = url + json.dumps(params or {}, sort_keys=True)
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    c = client or httpx.Client(timeout=_TIMEOUT, headers=UA, follow_redirects=True)
    for attempt in range(3):  # GDELT/Yahoo throttle with 429; back off briefly
        r = c.get(url, params=params, headers=headers)
        if r.status_code != 429 or attempt == 2:
            break
        time.sleep(5 * (attempt + 1))
    r.raise_for_status()
    data = r.json()
    _CACHE[key] = (time.time(), data)
    return data


# ---------- Yahoo chart (keyless): stocks, FX, futures, indices ----------

YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}"


def yahoo_symbol(sym: str) -> str:
    """USDTWD -> USDTWD=X ; leave tickers/futures/indices untouched."""
    s = sym.upper()
    if len(s) == 6 and s.isalpha() and s[:3] in FX_CODES and s[3:] in FX_CODES:
        return s + "=X"
    return sym


FX_CODES = {"USD", "EUR", "JPY", "GBP", "CNY", "TWD", "KRW", "SGD", "MXN", "INR", "CHF", "AUD",
            "CAD", "HKD", "THB", "MYR", "VND", "ILS", "BRL", "CNH"}


def fetch_series(sym: str, range_: str = "3mo", interval: str = "1d",
                 client: httpx.Client | None = None) -> dict:
    j = get_json(YAHOO.format(sym=yahoo_symbol(sym)),
                 {"range": range_, "interval": interval}, client=client)
    res = (j.get("chart") or {}).get("result")
    if not res:
        err = (j.get("chart") or {}).get("error")
        raise ValueError(f"no data for {sym}: {err}")
    r = res[0]
    ts = r.get("timestamp") or []
    closes = (r["indicators"]["quote"][0].get("close")) or []
    pts = [(t, c) for t, c in zip(ts, closes) if c is not None]
    return {"symbol": sym, "currency": r["meta"].get("currency"),
            "exchange": r["meta"].get("exchangeName"), "points": pts}


def _pct(a: float, b: float) -> float | None:
    return None if not b else round((a / b - 1) * 100, 3)


def summarize_series(s: dict) -> dict:
    pts = s["points"]
    if len(pts) < 2:
        return {"symbol": s["symbol"], "error": "insufficient data"}
    closes = [c for _, c in pts]
    last = closes[-1]

    def chg(n: int) -> float | None:
        return _pct(last, closes[-1 - n]) if len(closes) > n else None

    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes)) if closes[i - 1] > 0]
    vol = lambda n: (round(statistics.stdev(rets[-n:]) * math.sqrt(252) * 100, 2)
                     if len(rets) >= n and n > 2 else None)
    return {
        "symbol": s["symbol"], "currency": s.get("currency"), "last": round(last, 6),
        "last_date": datetime.fromtimestamp(pts[-1][0], timezone.utc).date().isoformat(),
        "chg_pct": {"1d": chg(1), "5d": chg(5), "1m": chg(21), "3m": chg(63)},
        "realized_vol_ann_pct": {"20d": vol(20), "60d": vol(60)},
        "high_in_window": round(max(closes), 6), "low_in_window": round(min(closes), 6),
        "n_obs": len(closes),
    }


def summaries(symbols: list[str], range_: str = "6mo", client: httpx.Client | None = None):
    out, warns = [], []
    for sym in symbols:
        try:
            out.append(summarize_series(fetch_series(sym, range_, client=client)))
        except Exception as e:  # one bad symbol must not sink the batch
            warns.append(f"{sym}: {e}")
    return out, warns


def correlation(a: list[float], b: list[float]) -> float | None:
    n = min(len(a), len(b))
    if n < 10:
        return None
    ra = [math.log(a[i] / a[i - 1]) for i in range(len(a) - n + 1, len(a))]
    rb = [math.log(b[i] / b[i - 1]) for i in range(len(b) - n + 1, len(b))]
    try:
        return round(statistics.correlation(ra, rb), 4)
    except statistics.StatisticsError:
        return None


# ---------- FRED (optional key) ----------

FRED = "https://api.stlouisfed.org/fred/series/observations"
FRED_SERIES = {
    "fed_funds": "DFF", "us_10y": "DGS10", "us_2y": "DGS2", "us_cpi": "CPIAUCSL",
    "us_unemployment": "UNRATE", "us_real_gdp": "GDPC1", "broad_usd_index": "DTWEXBGS",
    "us_10y_breakeven": "T10YIE", "hy_spread": "BAMLH0A0HYM2",
}


def fred_latest(series_id: str, n: int = 6, client: httpx.Client | None = None) -> list[dict]:
    key = os.environ.get("FRED_API_KEY")
    if not key:
        raise RuntimeError("FRED_API_KEY not set (free key at fred.stlouisfed.org)")
    j = get_json(FRED, {"series_id": series_id, "api_key": key, "file_type": "json",
                        "sort_order": "desc", "limit": n}, client=client)
    return [{"date": o["date"], "value": None if o["value"] == "." else float(o["value"])}
            for o in j["observations"]]


# ---------- SEC EDGAR (keyless) ----------

CONCEPTS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"],
    "net_income": ["NetIncomeLoss"],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "inventory": ["InventoryNet"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue"],
    "long_term_debt": ["LongTermDebtNoncurrent", "LongTermDebt"],
    "capex": ["PaymentsToAcquireProductiveAssets", "PaymentsToAcquirePropertyPlantAndEquipment"],
    "purchase_obligations": ["UnrecordedUnconditionalPurchaseObligationBalanceSheetAmount"],
}


def edgar_facts(cik: str, client: httpx.Client | None = None) -> dict:
    return get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json", client=client)


def extract_annual(facts: dict, concepts: dict = CONCEPTS, years: int = 4) -> dict:
    usgaap = facts.get("facts", {}).get("us-gaap", {})
    out = {}
    for label, names in concepts.items():
        for nm in names:
            units = usgaap.get(nm, {}).get("units", {}).get("USD")
            if not units:
                continue
            rows = {}
            for u in units:
                if u.get("form") == "10-K" and u.get("fp") == "FY" and u.get("end"):
                    rows[u["end"]] = u["val"]  # later filings overwrite earlier restatements
            if rows:
                out[label] = [{"period_end": k, "usd": v} for k, v in sorted(rows.items())[-years:]]
                break
    return out


def edgar_recent_filings(cik: str, forms=("10-K", "10-Q", "8-K"), n=6,
                         client: httpx.Client | None = None) -> list[dict]:
    j = get_json(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json", client=client)
    rec = j["filings"]["recent"]
    cik_n = int(cik)
    out = []
    for i, form in enumerate(rec["form"]):
        if form in forms:
            acc = rec["accessionNumber"][i]
            out.append({"form": form, "filed": rec["filingDate"][i], "period": rec["reportDate"][i],
                        "url": f"https://www.sec.gov/Archives/edgar/data/{cik_n}/{acc.replace('-', '')}/{rec['primaryDocument'][i]}"})
            if len(out) >= n:
                break
    return out


# ---------- GDELT news (keyless) ----------

GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"


def gdelt_news(query: str, days: int = 7, n: int = 15, client: httpx.Client | None = None) -> list[dict]:
    j = get_json(GDELT, {"query": query, "mode": "ArtList", "format": "json", "maxrecords": n,
                         "timespan": f"{days}d", "sort": "DateDesc"}, client=client)
    return [{"title": a.get("title"), "url": a.get("url"), "domain": a.get("domain"),
             "seen": a.get("seendate"), "country": a.get("sourcecountry")}
            for a in j.get("articles", [])]
