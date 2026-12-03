"""Streamlit application to fetch and display daily historical market data via yfinance."""

from datetime import date, timedelta
import io
import re
import zipfile
import altair as alt
import pandas as pd
import streamlit as st
import yfinance as yf


def format_symbol(raw_symbol: str, append_ns: bool = False) -> str:
    """Normalize a scrip symbol and optionally append the `.NS` NSE suffix."""
    symbol = str(raw_symbol).strip().upper()
    if append_ns and symbol and not symbol.endswith(".NS"):
        return f"{symbol}.NS"
    return symbol


def sanitize_filename(name: str) -> str:
    """Sanitize a symbol into a safe CSV filename stem."""
    cleaned = re.sub(r'[<>:"/\\|?*]+', "_", name.strip())
    return cleaned or "symbol"


def extract_symbols_from_csv(uploaded_file) -> list[str]:
    """Read unique non-empty scrip symbols from the `Symbol` column of a CSV file."""
    df = pd.read_csv(uploaded_file)
    df.columns = df.columns.astype(str).str.strip()

    if "Symbol" not in df.columns:
        found = ", ".join(df.columns) if len(df.columns) else "none"
        raise ValueError(f"CSV must contain a 'Symbol' column. Found columns: {found}")

    raw_values = df["Symbol"].dropna().astype(str).str.strip()
    symbols = [val.upper() for val in raw_values if val and val.lower() != "nan"]
    return list(dict.fromkeys(symbols))


def build_zip_archive(symbol_frames: dict[str, pd.DataFrame]) -> bytes:
    """Package per-symbol DataFrames into an in-memory ZIP archive of CSV files."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for filename_stem, frame in symbol_frames.items():
            csv_data = frame.to_csv(index=False).encode("utf-8")
            zf.writestr(f"{sanitize_filename(filename_stem)}.csv", csv_data)
    buffer.seek(0)
    return buffer.getvalue()


def fetch_daily_history(
    symbol: str,
    from_date: date,
    to_date: date,
    auto_adjust: bool = True,
) -> pd.DataFrame:
    """Download daily OHLCV historical data for a symbol within [from_date, to_date] inclusive."""
    clean_symbol = symbol.strip().upper()
    if not clean_symbol:
        raise ValueError("Scrip symbol cannot be empty.")
    if from_date > to_date:
        raise ValueError("From Date must be on or before To Date.")

    # yfinance treats `end` as exclusive, so add 1 day to include `to_date`.
    end_exclusive = to_date + timedelta(days=1)

    df = yf.download(
        tickers=clean_symbol,
        start=from_date.isoformat(),
        end=end_exclusive.isoformat(),
        interval="1d",
        auto_adjust=auto_adjust,
        multi_level_index=False,
        progress=False,
    )

    if df is None or df.empty:
        return pd.DataFrame()

    df = df.copy()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    df.index.name = "Date"
    df = df.reset_index()
    df["Date"] = pd.to_datetime(df["Date"]).dt.date

    preferred_order = ["Date", "Open", "High", "Low", "Close", "Adj Close", "Volume"]
    ordered_cols = [col for col in preferred_order if col in df.columns]
    remaining_cols = [col for col in df.columns if col not in ordered_cols]
    df = df[ordered_cols + remaining_cols]

    return df.sort_values("Date", ascending=True).reset_index(drop=True)


@st.cache_data(ttl=300, show_spinner=False)
def get_cached_daily_history(
    symbol: str,
    from_date: date,
    to_date: date,
    auto_adjust: bool = True,
) -> pd.DataFrame:
    """Cached wrapper around `fetch_daily_history`."""
    return fetch_daily_history(symbol, from_date, to_date, auto_adjust)


def build_price_volume_chart(df: pd.DataFrame, symbol: str) -> alt.VConcatChart:
    """Create an interactive Altair closing-price and volume chart."""
    chart_df = df.copy()
    chart_df["Date"] = pd.to_datetime(chart_df["Date"])

    tooltip_fields = [
        alt.Tooltip("Date:T", title="Date", format="%Y-%m-%d"),
        alt.Tooltip("Open:Q", format=",.2f"),
        alt.Tooltip("High:Q", format=",.2f"),
        alt.Tooltip("Low:Q", format=",.2f"),
        alt.Tooltip("Close:Q", format=",.2f"),
        alt.Tooltip("Volume:Q", format=",.0f"),
    ]

    price_chart = (
        alt.Chart(chart_df)
        .mark_area(
            line={"color": "#1f77b4", "strokeWidth": 2},
            color=alt.Gradient(
                gradient="linear",
                stops=[
                    alt.GradientStop(color="rgba(31, 119, 180, 0.35)", offset=0),
                    alt.GradientStop(color="rgba(31, 119, 180, 0.02)", offset=1),
                ],
                x1=1,
                x2=1,
                y1=1,
                y2=0,
            ),
        )
        .encode(
            x=alt.X("Date:T", title=None, axis=alt.Axis(labels=False, ticks=False)),
            y=alt.Y("Close:Q", title="Close Price", scale=alt.Scale(zero=False)),
            tooltip=tooltip_fields,
        )
        .properties(height=300, title=f"{symbol} — Daily Close Price")
    )

    volume_chart = (
        alt.Chart(chart_df)
        .mark_bar(color="#7f9bb3", opacity=0.75)
        .encode(
            x=alt.X("Date:T", title="Date"),
            y=alt.Y("Volume:Q", title="Volume"),
            tooltip=[
                alt.Tooltip("Date:T", title="Date", format="%Y-%m-%d"),
                alt.Tooltip("Volume:Q", format=",.0f"),
            ],
        )
        .properties(height=120)
    )

    return alt.vconcat(price_chart, volume_chart, spacing=8).resolve_scale(x="shared")


def render_metrics(df: pd.DataFrame) -> None:
    """Display summary metrics for the fetched daily data."""
    first_close = float(df["Close"].iloc[0])
    last_close = float(df["Close"].iloc[-1])
    abs_change = last_close - first_close
    pct_change = (abs_change / first_close * 100.0) if first_close != 0 else 0.0

    period_high = float(df["High"].max())
    period_low = float(df["Low"].min())

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Trading Days", f"{len(df):,}")
    col2.metric(
        "Latest Close",
        f"{last_close:,.2f}",
        delta=f"{abs_change:+,.2f} ({pct_change:+.2f}%)",
    )
    col3.metric("Period High", f"{period_high:,.2f}")
    col4.metric("Period Low", f"{period_low:,.2f}")


def render_single_symbol_tab(today: date, default_from: date) -> None:
    """Render the single-symbol daily historical data lookup tab."""
    with st.form("daily_data_form"):
        col_sym, col_from, col_to, col_btn = st.columns([2.2, 1.5, 1.5, 1.3], vertical_alignment="bottom")

        with col_sym:
            symbol_input = st.text_input(
                "Scrip Symbol",
                value="RELIANCE.NS",
                placeholder="e.g. RELIANCE.NS, TCS.NS, AAPL",
                help="Use Yahoo Finance ticker format (append .NS for NSE, .BO for BSE).",
            )
        with col_from:
            from_date = st.date_input(
                "From Date",
                value=default_from,
                max_value=today,
                key="single_from_date",
            )
        with col_to:
            to_date = st.date_input(
                "To Date",
                value=today,
                max_value=today,
                key="single_to_date",
            )
        with col_btn:
            submitted = st.form_submit_button("Get Daily Data", type="primary", width="stretch")

        auto_adjust = st.checkbox(
            "Adjust prices for dividends & splits (auto_adjust)",
            value=True,
            key="single_auto_adjust",
        )

    if submitted:
        st.session_state["query"] = {
            "symbol": symbol_input.strip().upper(),
            "from_date": from_date,
            "to_date": to_date,
            "auto_adjust": auto_adjust,
        }

    query = st.session_state.get("query")
    if not query:
        st.info("Enter a scrip symbol and date range above, then click **Get Daily Data**.")
        return

    symbol = query["symbol"]
    q_from = query["from_date"]
    q_to = query["to_date"]
    q_adjust = query["auto_adjust"]

    if not symbol:
        st.error("Please enter a valid scrip symbol.")
        return

    if q_from > q_to:
        st.error("**From Date** must be on or before **To Date**.")
        return

    with st.spinner(f"Fetching daily data for **{symbol}** ({q_from} to {q_to})..."):
        try:
            df = get_cached_daily_history(symbol, q_from, q_to, q_adjust)
        except Exception as exc:
            st.error(f"Failed to fetch data for `{symbol}`: {exc}")
            return

    if df.empty:
        st.warning(
            f"No daily data found for `{symbol}` between `{q_from}` and `{q_to}`. "
            "Check that the Yahoo Finance symbol is correct (e.g., `.NS` for NSE, `.BO` for BSE) "
            "and that the selected range includes market trading days."
        )
        return

    st.subheader(f"{symbol} — Daily Timeframe ({df['Date'].iloc[0]} to {df['Date'].iloc[-1]})")
    render_metrics(df)

    tab_table, tab_chart = st.tabs(["📋 Historical Data", "📊 Price & Volume Chart"])

    with tab_table:
        newest_first = st.toggle("Show latest dates first", value=True)
        display_df = df.sort_values("Date", ascending=not newest_first).reset_index(drop=True)

        column_config = {
            "Date": st.column_config.DateColumn("Date", format="YYYY-MM-DD"),
            "Open": st.column_config.NumberColumn("Open", format="%.2f"),
            "High": st.column_config.NumberColumn("High", format="%.2f"),
            "Low": st.column_config.NumberColumn("Low", format="%.2f"),
            "Close": st.column_config.NumberColumn("Close", format="%.2f"),
            "Adj Close": st.column_config.NumberColumn("Adj Close", format="%.2f"),
            "Volume": st.column_config.NumberColumn("Volume", format="%d"),
        }

        st.dataframe(
            display_df,
            width="stretch",
            hide_index=True,
            column_config=column_config,
        )

        csv_bytes = display_df.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="Download CSV",
            data=csv_bytes,
            file_name=f"{symbol}_daily_{q_from}_to_{q_to}.csv",
            mime="text/csv",
            type="secondary",
        )

    with tab_chart:
        chart = build_price_volume_chart(df, symbol)
        st.altair_chart(chart, width="stretch")


def render_bulk_csv_tab(today: date, default_from: date) -> None:
    """Render the bulk CSV upload and zipped per-symbol CSV export tab."""
    uploaded_file = st.file_uploader(
        "Upload CSV file (must contain a `Symbol` column)",
        type=["csv"],
        help="Upload a .csv file containing a column named 'Symbol' with your scrip symbols.",
    )
    append_ns = st.checkbox(
        "Append .NS to Symbol",
        value=False,
        help="Adds '.NS' to each symbol (e.g., RELIANCE -> RELIANCE.NS) if it does not already end with .NS.",
    )

    col_from, col_to = st.columns(2)
    with col_from:
        bulk_from = st.date_input(
            "From Date",
            value=default_from,
            max_value=today,
            key="bulk_from_date",
        )
    with col_to:
        bulk_to = st.date_input(
            "To Date",
            value=today,
            max_value=today,
            key="bulk_to_date",
        )

    bulk_adjust = st.checkbox(
        "Adjust prices for dividends & splits (auto_adjust)",
        value=True,
        key="bulk_auto_adjust",
    )

    if uploaded_file is None:
        st.info("Upload a `.csv` file with a `Symbol` column to download daily historical data for multiple scrips.")
        return

    try:
        raw_symbols = extract_symbols_from_csv(uploaded_file)
    except Exception as exc:
        st.error(f"Could not read symbols from CSV: {exc}")
        return

    if not raw_symbols:
        st.warning("No valid symbols found in the `Symbol` column.")
        return

    resolved_pairs = [(raw, format_symbol(raw, append_ns)) for raw in raw_symbols]
    preview_df = pd.DataFrame(
        {
            "CSV Symbol": [raw for raw, _ in resolved_pairs],
            "Yahoo Ticker": [ticker for _, ticker in resolved_pairs],
            "Output File": [f"{sanitize_filename(raw)}.csv" for raw, _ in resolved_pairs],
        }
    )

    with st.expander(f"Detected {len(resolved_pairs)} unique symbol(s)", expanded=False):
        st.dataframe(preview_df, width="stretch", hide_index=True)

    if bulk_from > bulk_to:
        st.error("**From Date** must be on or before **To Date**.")
        return

    current_signature = (
        uploaded_file.name,
        uploaded_file.size,
        append_ns,
        bulk_from,
        bulk_to,
        bulk_adjust,
    )

    if st.button("Fetch All & Generate ZIP", type="primary"):
        symbol_frames: dict[str, pd.DataFrame] = {}
        summary_rows: list[dict[str, object]] = []
        used_stems: set[str] = set()

        progress_bar = st.progress(0, text="Starting bulk download...")
        status_text = st.empty()
        total = len(resolved_pairs)

        for idx, (raw_sym, ticker) in enumerate(resolved_pairs, start=1):
            status_text.text(f"Fetching {ticker} ({idx}/{total})...")
            try:
                df = get_cached_daily_history(ticker, bulk_from, bulk_to, bulk_adjust)
                if df.empty:
                    summary_rows.append(
                        {
                            "CSV Symbol": raw_sym,
                            "Yahoo Ticker": ticker,
                            "Rows": 0,
                            "Status": "No data returned",
                        }
                    )
                else:
                    stem = sanitize_filename(raw_sym)
                    if stem in used_stems:
                        stem = sanitize_filename(ticker)
                    used_stems.add(stem)
                    symbol_frames[stem] = df
                    summary_rows.append(
                        {
                            "CSV Symbol": raw_sym,
                            "Yahoo Ticker": ticker,
                            "Rows": len(df),
                            "Status": f"OK ({stem}.csv)",
                        }
                    )
            except Exception as exc:
                summary_rows.append(
                    {
                        "CSV Symbol": raw_sym,
                        "Yahoo Ticker": ticker,
                        "Rows": 0,
                        "Status": f"Error: {exc}",
                    }
                )
            progress_bar.progress(idx / total, text=f"Processed {idx}/{total} symbols")

        status_text.empty()

        zip_bytes = build_zip_archive(symbol_frames) if symbol_frames else b""
        st.session_state["bulk_result"] = {
            "signature": current_signature,
            "zip_bytes": zip_bytes,
            "zip_name": f"historical_daily_{bulk_from}_to_{bulk_to}.zip",
            "summary": pd.DataFrame(summary_rows),
            "success_count": len(symbol_frames),
            "total_count": total,
        }

    bulk_result = st.session_state.get("bulk_result")
    if bulk_result and bulk_result.get("signature") == current_signature:
        success_count = bulk_result["success_count"]
        total_count = bulk_result["total_count"]
        if success_count > 0:
            st.success(f"Prepared {success_count} of {total_count} symbol CSV file(s).")
            st.download_button(
                label="Download Zipped Folder (.zip)",
                data=bulk_result["zip_bytes"],
                file_name=bulk_result["zip_name"],
                mime="application/zip",
                type="primary",
            )
        else:
            st.warning("No data was retrieved for any of the symbols in the uploaded CSV.")

        st.dataframe(bulk_result["summary"], width="stretch", hide_index=True)
    elif bulk_result:
        st.info("Inputs changed — click **Fetch All & Generate ZIP** to fetch data for the current selection.")


def main() -> None:
    """Render the Streamlit historical daily stock data application."""
    st.set_page_config(
        page_title="Daily Historical Stock Data",
        page_icon="📈",
        layout="wide",
    )

    st.title("📈 Daily Historical Market Data")
    st.caption(
        "Fetch daily timeframe OHLCV data using Yahoo Finance (`yfinance`). "
        "Examples: `RELIANCE.NS`, `TCS.NS`, `INFY.BO`, `^NSEI`, `AAPL`, `MSFT`."
    )

    today = date.today()
    default_from = today - timedelta(days=365)

    tab_single, tab_bulk = st.tabs(["🔎 Single Symbol", "📁 Bulk CSV Upload (ZIP)"])

    with tab_single:
        render_single_symbol_tab(today, default_from)

    with tab_bulk:
        render_bulk_csv_tab(today, default_from)


if __name__ == "__main__":
    main()
