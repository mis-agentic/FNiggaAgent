"""MCP server: raw, sourced market/macro/political data for hedging research.
Provides data only — no recommendations."""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from . import core

mcp = MCPServer("hedge-data")


def _company(ticker: str) -> dict:
    cos = core.load_companies()
    t = ticker.upper()
    if t not in cos:
        raise ValueError(f"unknown company {ticker}; known: {sorted(cos)}")
    return cos[t]


@mcp.tool()
def list_companies() -> dict:
    """Companies with a curated supply-chain/exposure profile."""
    return core.envelope({k: v["name"] for k, v in core.load_companies().items()}, "local:companies.json")


@mcp.tool()
def get_company_profile(ticker: str = "NVDA") -> dict:
    """Curated upstream suppliers, downstream customers, competitors, relevant FX pairs
    (with rationale), commodities and news queries for a company. Static, human-reviewed."""
    return core.envelope(_company(ticker), "local:companies.json (curated; see as_of)")


@mcp.tool()
def get_market_summary(symbols: list[str], range: str = "6mo") -> dict:
    """Price summary (last, 1d/5d/1m/3m % change, 20d/60d realized vol) for any Yahoo symbols:
    stocks (NVDA, 2330.TW), FX (USDTWD or USDTWD=X), futures (CL=F, HG=F), indices (^VIX, ^TNX, ^GSPC, ^SOX, DX-Y.NYB).
    range: 1mo,3mo,6mo,1y,2y,5y."""
    data, warns = core.summaries(symbols, range)
    return core.envelope(data, "Yahoo Finance chart API (unofficial, may be delayed)", warns)


@mcp.tool()
def get_fx_exposure(ticker: str = "NVDA", range: str = "6mo") -> dict:
    """FX pairs relevant to the company's supply chain/sales, each with the rationale,
    level, % changes, and realized vol. Pairs are quoted as USD-base unless EURUSD."""
    co = _company(ticker)
    data, warns = core.summaries(co["fx_pairs"], range)
    for d in data:
        d["rationale"] = co["fx_rationale"].get(d["symbol"])
    return core.envelope(data, "Yahoo Finance chart API", warns)


@mcp.tool()
def get_commodities(ticker: str = "NVDA", range: str = "6mo") -> dict:
    """Commodity futures relevant to the company (energy, copper, gold, silver, palladium, aluminum)."""
    data, warns = core.summaries(_company(ticker)["commodities"], range)
    return core.envelope(data, "Yahoo Finance chart API (front-month futures)", warns)


@mcp.tool()
def get_supply_chain_prices(ticker: str = "NVDA", side: str = "both", range: str = "6mo") -> dict:
    """Market summary of upstream and/or downstream listed companies (side: upstream|downstream|both|competitors)."""
    co = _company(ticker)
    sides = ["upstream", "downstream"] if side == "both" else [side]
    out, warns = {}, []
    for s in sides:
        rows, w = core.summaries([x["ticker"] for x in co[s]], range)
        meta = {x["ticker"]: x for x in co[s]}
        for r in rows:
            r["name"], r["role"] = meta[r["symbol"]].get("name"), meta[r["symbol"]].get("role")
        out[s], warns = rows, warns + w
    return core.envelope(out, "Yahoo Finance chart API", warns)


@mcp.tool()
def get_correlations(ticker: str = "NVDA", range: str = "1y") -> dict:
    """Correlation of the company's daily log returns with each relevant FX pair and commodity
    (descriptive only; correlations are unstable)."""
    co = _company(ticker)
    base = core.fetch_series(ticker, range)
    bc = [c for _, c in base["points"]]
    out, warns = {}, []
    for sym in co["fx_pairs"] + co["commodities"]:
        try:
            s = core.fetch_series(sym, range)
            out[sym] = core.correlation(bc, [c for _, c in s["points"]])
        except Exception as e:
            warns.append(f"{sym}: {e}")
    warns.append("series aligned by tail length, not by date; treat as approximate")
    return core.envelope(out, "computed from Yahoo Finance daily closes", warns)


@mcp.tool()
def get_macro_snapshot(range: str = "6mo") -> dict:
    """Rates, volatility, USD strength and risk gauges: VIX (^VIX), US 10y yield (^TNX, in %),
    13-week bill (^IRX), DXY (DX-Y.NYB), S&P500 (^GSPC), SOX semiconductor index (^SOX),
    plus FRED series (fed funds, 2y/10y, CPI, unemployment, GDP, HY spread) when FRED_API_KEY is set."""
    data, warns = core.summaries(["^VIX", "^TNX", "^IRX", "DX-Y.NYB", "^GSPC", "^SOX"], range)
    fred = {}
    for name, sid in core.FRED_SERIES.items():
        try:
            fred[name] = core.fred_latest(sid)
        except Exception as e:
            warns.append(f"FRED {name}: {e}")
            if "FRED_API_KEY" in str(e):
                break
    return core.envelope({"market": data, "fred": fred}, "Yahoo Finance + FRED (optional)", warns)


@mcp.tool()
def get_company_financials(ticker: str = "NVDA", years: int = 4) -> dict:
    """Annual 10-K financials (revenue, net income, gross profit, operating income, inventory, cash,
    debt, capex, purchase obligations) from SEC EDGAR XBRL, plus links to recent filings
    (the 10-K holds the revenue-by-geography table needed for FX exposure). US filers only."""
    co = _company(ticker)
    data, warns = {}, []
    for key, fn in (("annual", lambda: core.extract_annual(core.edgar_facts(co["cik"]), years=years)),
                    ("recent_filings", lambda: core.edgar_recent_filings(co["cik"]))):
        try:
            data[key] = fn()
        except Exception as e:
            warns.append(f"{key}: {e}")
    return core.envelope(data, "SEC EDGAR (data.sec.gov)", warns)


@mcp.tool()
def get_news_events(query: str, days: int = 7, limit: int = 15) -> dict:
    """Recent global news headlines (GDELT) for a query — use for export controls, tariffs,
    geopolitics (e.g. 'Taiwan Strait', 'chip export controls'). Headlines only, no sentiment judgement."""
    try:
        return core.envelope(core.gdelt_news(query, days, limit), "GDELT DOC 2.0")
    except Exception as e:
        return core.envelope([], "GDELT DOC 2.0", [f"{query}: {e}"])


@mcp.tool()
def get_risk_events(ticker: str = "NVDA", days: int = 7) -> dict:
    """Runs the company's curated political/supply news queries and returns headlines per query."""
    out, warns = {}, []
    for q in _company(ticker)["news_queries"]:
        try:
            out[q] = core.gdelt_news(q, days, 8)
        except Exception as e:
            warns.append(f"{q}: {e}")
    return core.envelope(out, "GDELT DOC 2.0", warns)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
