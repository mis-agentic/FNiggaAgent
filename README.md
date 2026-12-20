# hedge-data — MCP data server for semiconductor hedging research

Supplies sourced, timestamped data (no recommendations) to a downstream decision agent.
Example company: NVDA (profile in `src/hedge_data/companies.json`; add more companies there).

Tools: `list_companies`, `get_company_profile`, `get_market_summary`, `get_fx_exposure`,
`get_commodities`, `get_supply_chain_prices`, `get_correlations`, `get_macro_snapshot`,
`get_company_financials`, `get_news_events`, `get_risk_events`.
Every result: `{data, source, fetched_at, warnings}`; a failing sub-source goes into `warnings`, not an exception.

Sources: Yahoo chart API (prices/FX/futures/indices, keyless, unofficial), SEC EDGAR (financials/filings),
GDELT (news), FRED (optional: set `FRED_API_KEY`).

Run: `uv run hedge-data` (stdio). Claude Code: `claude mcp add hedge-data -- uv run --directory /Users/wayne/FNiggaAgent hedge-data`
Test: `uv run pytest -q`

Known gaps: revenue-by-country (read from the 10-K linked by `get_company_financials`), options implied vol /
forward points / CDS (need a paid feed), correlations align series by tail length not date.

## License

MIT — see [LICENSE](LICENSE).
