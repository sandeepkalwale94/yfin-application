# Daily Historical Stock Data (Streamlit + yfinance)

A lightweight Streamlit application to fetch, inspect, chart, and export daily timeframe historical OHLCV market data using [`yfinance`](https://github.com/ranaroussi/yfinance).

## Features

- **Single Symbol Lookup:** Enter a scrip symbol, **From Date**, and **To Date** (inclusive) to view summary metrics, a sortable daily OHLCV table, CSV export, and an interactive Altair price & volume chart.
- **Bulk CSV Upload (ZIP):** Upload a `.csv` file containing a `Symbol` column, optionally tick **Append .NS to Symbol** for NSE tickers, choose your date range, and download a `.zip` archive containing a separate `.csv` file per symbol (e.g., `RELIANCE.csv`, `HDFC.csv`).

## Quick Start

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Run the Streamlit app:
   ```bash
   streamlit run app.py
   ```

## Ticker Symbol Examples

Use standard Yahoo Finance ticker symbols:

- **NSE (India):** `RELIANCE.NS`, `TCS.NS`, `INFY.NS`
- **BSE (India):** `RELIANCE.BO`, `INFY.BO`
- **Indices:** `^NSEI`, `^BSESN`, `^GSPC`
- **US Equities:** `AAPL`, `MSFT`, `GOOGL`
