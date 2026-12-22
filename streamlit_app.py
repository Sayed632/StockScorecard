"""
StockScorecard – Watch dashboard (graphs only, not for buying).

Free dynamic features:
  - Refresh button (clears cache)
  - Optional auto-refresh every N seconds
  - Shorter data cache during market watch
  - Last price + day change when available

Deploy: Streamlit Community Cloud → streamlit_app.py
Local:  streamlit run streamlit_app.py
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
WATCH_PATH = ROOT / "config" / "wide_scan_watch.json"
IST = timezone(timedelta(hours=5, minutes=30))

st.set_page_config(
    page_title="StockScorecard Watch",
    page_icon="📊",
    layout="wide",
)


def _now_ist_str() -> str:
    return datetime.now(IST).strftime("%d %b %Y | %I:%M %p IST")


@st.cache_data(ttl=90)
def load_watch() -> Dict[str, Any]:
    if not WATCH_PATH.exists():
        return {}
    try:
        return json.loads(WATCH_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


@st.cache_data(ttl=300)
def load_sector_rotation() -> Dict[str, Any]:
    """Prefer saved JSON; if missing/empty, compute live (cached 5 min)."""
    path = ROOT / "config" / "sector_rotation_latest.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("sectors"):
                return data
        except Exception:
            pass
    try:
        from src.intelligence.sector_rotation import run_sector_rotation

        result = run_sector_rotation()
        slim = []
        for s in result.get("sectors") or []:
            if hasattr(s, "name"):
                slim.append(
                    {
                        "name": s.name,
                        "label": s.label,
                        "score": s.score,
                        "ret_1m": s.ret_1m,
                        "ret_3m": s.ret_3m,
                        "ret_6m": s.ret_6m,
                        "rel_1m": s.rel_1m,
                        "rel_3m": s.rel_3m,
                        "rel_6m": s.rel_6m,
                        "note": s.note,
                        "ss_sector": s.ss_sector,
                    }
                )
            elif isinstance(s, dict):
                slim.append(s)
        return {
            "saved_at": "live compute",
            "benchmark": result.get("benchmark") or {},
            "sectors": slim,
        }
    except Exception as e:
        return {"error": str(e), "sectors": []}


def _render_sector_heatmap(sec_data: Dict[str, Any]) -> None:
    """Full sector heatmap table + RRG-style scatter (rel strength vs momentum)."""
    sectors = list(sec_data.get("sectors") or [])
    if not sectors:
        st.caption(
            "Sector heatmap not saved yet. Run **sector rotation / heatmap** workflow "
            "or Daily Decision pack so `config/sector_rotation_latest.json` is written."
        )
        return

    st.subheader("🗺 Sector heatmap + RRG-style labels")
    st.caption(
        f"Saved: {sec_data.get('saved_at') or '—'} · "
        "vs Nifty multi-month · observe only · prefer setups in Leading / Improving"
    )
    b = sec_data.get("benchmark") or {}
    if b:
        st.caption(
            f"Benchmark {b.get('name', 'Nifty 50')}: "
            f"1M {b.get('ret_1m'):+.1f}% · 3M {b.get('ret_3m'):+.1f}% · 6M {b.get('ret_6m'):+.1f}%"
            if all(b.get(k) is not None for k in ("ret_1m", "ret_3m", "ret_6m"))
            else f"Benchmark {b.get('name', 'Nifty 50')}"
        )

    rows = []
    for s in sectors:
        label = str(s.get("label") or "")
        # normalize for buckets
        if "Leading" in label:
            bucket = "Leading"
        elif "Improving" in label:
            bucket = "Improving"
        elif "Soft" in label:
            bucket = "Softening"
        elif "Lagging" in label:
            bucket = "Lagging"
        else:
            bucket = "Neutral"
        score = float(s.get("score") or 0)
        heat_n = int(max(0, min(5, round((score + 15) / 8))))
        heat = "🟩" * heat_n + "⬜" * (5 - heat_n)
        rows.append(
            {
                "Sector": s.get("name"),
                "RRG label": label,
                "Bucket": bucket,
                "Heat": heat,
                "Score": round(score, 2),
                "1M %": None if s.get("ret_1m") is None else round(float(s["ret_1m"]), 1),
                "3M %": None if s.get("ret_3m") is None else round(float(s["ret_3m"]), 1),
                "6M %": None if s.get("ret_6m") is None else round(float(s["ret_6m"]), 1),
                "vs Nifty 1M": None if s.get("rel_1m") is None else round(float(s["rel_1m"]), 1),
                "vs Nifty 3M": None if s.get("rel_3m") is None else round(float(s["rel_3m"]), 1),
                "vs Nifty 6M": None if s.get("rel_6m") is None else round(float(s["rel_6m"]), 1),
                "Note": (s.get("note") or "")[:48],
            }
        )

    df = pd.DataFrame(rows)

    def _color_bucket(val: str) -> str:
        if val == "Leading":
            return "background-color: #c6f6d5; color: #000"
        if val == "Improving":
            return "background-color: #bee3f8; color: #000"
        if val == "Softening":
            return "background-color: #fefcbf; color: #000"
        if val == "Lagging":
            return "background-color: #fed7d7; color: #000"
        return ""

    try:
        styled = df.style.apply(
            lambda col: [_color_bucket(v) if col.name == "Bucket" else "" for v in col],
            axis=0,
        )
        st.dataframe(styled, use_container_width=True, hide_index=True)
    except Exception:
        st.dataframe(df, use_container_width=True, hide_index=True)

    # RRG-style quadrant: X = relative strength (6M vs Nifty), Y = momentum (1M vs Nifty)
    scatter_rows = []
    for s in sectors:
        if s.get("rel_6m") is None or s.get("rel_1m") is None:
            continue
        scatter_rows.append(
            {
                "sector": s.get("name"),
                "RS_6M_vs_Nifty": float(s["rel_6m"]),
                "Mom_1M_vs_Nifty": float(s["rel_1m"]),
                "label": s.get("label") or "",
            }
        )
    if scatter_rows:
        sdf = pd.DataFrame(scatter_rows)
        st.markdown("**RRG-style map** (X = 6M relative strength vs Nifty · Y = 1M relative momentum)")
        st.caption(
            "Top-right ≈ Leading · Bottom-right ≈ softening from strength · "
            "Top-left ≈ Improving · Bottom-left ≈ Lagging (simplified)"
        )
        try:
            st.scatter_chart(
                sdf,
                x="RS_6M_vs_Nifty",
                y="Mom_1M_vs_Nifty",
                color="label",
                use_container_width=True,
            )
        except Exception:
            # Older Streamlit: plain scatter without color
            try:
                st.scatter_chart(
                    sdf[["RS_6M_vs_Nifty", "Mom_1M_vs_Nifty"]],
                    use_container_width=True,
                )
            except Exception:
                st.dataframe(
                    sdf,
                    use_container_width=True,
                    hide_index=True,
                )

    # Quick preference strip
    prefer = [
        s.get("name")
        for s in sectors
        if "Leading" in str(s.get("label") or "") or "Improving" in str(s.get("label") or "")
    ][:6]
    lag = [
        s.get("name")
        for s in sectors
        if "Lagging" in str(s.get("label") or "")
    ][:4]
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Prefer (Leading / Improving)**")
        st.write(" · ".join(prefer) if prefer else "—")
    with c2:
        st.markdown("**De-prioritise (Lagging)**")
        st.write(" · ".join(lag) if lag else "—")

    # Up to 10 momentum names per Leading/Improving sector (Raising + sector fill)
    st.markdown("**⚡ Sector momentum — Leading / Improving (up to 10 each)**")
    st.caption(
        "1) Names already on Raising shortlist · 2) If fewer than 10, fill from that sector’s "
        "universe ranked by 5D/10D momentum · observe only · not auto-buy"
    )

    def _sector_symbol_map() -> Dict[str, set]:
        out: Dict[str, set] = {}
        path = ROOT / "config" / "tickers.yaml"
        if not path.exists():
            return out
        try:
            import yaml

            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            for t in data.get("tickers") or []:
                sym = str(t.get("symbol") or "").upper()
                if not sym:
                    continue
                for src in t.get("sources") or []:
                    key = str(src).split("/")[-1].replace(".py", "").strip()
                    if key in ("base", "_helpers", "__init__", ""):
                        continue
                    out.setdefault(key, set()).add(sym)
        except Exception:
            pass
        return out

    def _ticker_names() -> Dict[str, str]:
        path = ROOT / "config" / "tickers.yaml"
        names: Dict[str, str] = {}
        if not path.exists():
            return names
        try:
            import yaml

            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            for t in data.get("tickers") or []:
                sym = str(t.get("symbol") or "").upper()
                if sym:
                    names[sym] = str(t.get("name") or sym)
        except Exception:
            pass
        return names

    @st.cache_data(ttl=600)
    def _sector_momentum_fill(symbols: tuple) -> List[Dict[str, Any]]:
        """Rank sector universe by multi-day returns (yfinance). Cached 10 min."""
        rows: List[Dict[str, Any]] = []
        if not symbols:
            return rows
        try:
            import yfinance as yf

            tickers = [f"{s}.NS" for s in symbols]
            data = yf.download(
                tickers,
                period="1mo",
                interval="1d",
                group_by="ticker",
                auto_adjust=True,
                threads=True,
                progress=False,
            )
            if data is None or getattr(data, "empty", True):
                return rows
            for sym in symbols:
                try:
                    if len(symbols) == 1:
                        closes = data["Close"]
                    else:
                        cols0 = data.columns.get_level_values(0)
                        key = sym + ".NS"
                        if key not in cols0:
                            continue
                        closes = data[key]["Close"]
                    closes = closes.dropna()
                    if len(closes) < 6:
                        continue
                    last = float(closes.iloc[-1])
                    r1 = (last / float(closes.iloc[-2]) - 1) * 100 if len(closes) >= 2 else None
                    r5 = (last / float(closes.iloc[-6]) - 1) * 100 if len(closes) >= 6 else None
                    r10 = (last / float(closes.iloc[-11]) - 1) * 100 if len(closes) >= 11 else None
                    if r5 is None and r10 is None:
                        continue
                    if (r5 is not None and r5 < 2) and (r10 is not None and r10 < 3):
                        continue
                    score = (r5 or 0) * 1.2 + (r10 or 0) * 0.8 + max(r1 or 0, 0) * 0.3
                    ext = (r1 is not None and r1 >= 12) or (r5 is not None and r5 >= 22)
                    rows.append(
                        {
                            "symbol": sym,
                            "ret_1d": r1,
                            "ret_5d": r5,
                            "ret_10d": r10,
                            "score": score,
                            "extended": ext,
                            "source": "sector_fill",
                        }
                    )
                except Exception:
                    continue
        except Exception:
            return rows
        rows.sort(key=lambda x: (-(x.get("score") or 0)))
        return rows

    rising_path = ROOT / "config" / "rising_stocks_latest.json"
    rising_items: List[Dict[str, Any]] = []
    try:
        if rising_path.exists():
            rising = json.loads(rising_path.read_text(encoding="utf-8"))
            rising_items = list(rising.get("items") or [])
    except Exception:
        rising_items = []

    sec_map = _sector_symbol_map()
    name_map = _ticker_names()
    lead_secs = [
        s
        for s in sectors
        if "Leading" in str(s.get("label") or "")
        or "Improving" in str(s.get("label") or "")
    ]

    if not lead_secs:
        st.caption("No Leading/Improving sectors in this snapshot.")
    else:
        any_shown = False
        for s in lead_secs:
            ss_key = str(s.get("ss_sector") or "")
            title = s.get("name") or ss_key
            label = s.get("label") or ""
            members = sorted(sec_map.get(ss_key) or set())
            matched: List[Dict[str, Any]] = []
            used = set()

            for it in rising_items:
                sym = str(it.get("symbol") or "").upper()
                if not members or sym not in members:
                    continue
                r5 = it.get("ret_5d")
                r1 = it.get("ret_1d")
                ext = bool(it.get("extended")) or (
                    isinstance(r1, (int, float)) and float(r1) >= 12
                )
                matched.append(
                    {
                        "Symbol": sym,
                        "Name": (it.get("name") or name_map.get(sym) or "")[:28],
                        "5D %": None if r5 is None else round(float(r5), 1),
                        "10D %": None
                        if it.get("ret_10d") is None
                        else round(float(it["ret_10d"]), 1),
                        "1D %": None if r1 is None else round(float(r1), 1),
                        "Score": round(float(it.get("score") or 0), 1),
                        "EXT": "Y" if ext else "",
                        "Src": "Raising",
                        "Label": it.get("filter_label") or "",
                    }
                )
                used.add(sym)

            if len(matched) < 10 and members:
                need = [m for m in members if m not in used]
                fill = _sector_momentum_fill(tuple(need))
                for it in fill:
                    if len(matched) >= 10:
                        break
                    sym = it["symbol"]
                    if sym in used:
                        continue
                    r5, r10, r1 = it.get("ret_5d"), it.get("ret_10d"), it.get("ret_1d")
                    matched.append(
                        {
                            "Symbol": sym,
                            "Name": (name_map.get(sym) or sym)[:28],
                            "5D %": None if r5 is None else round(float(r5), 1),
                            "10D %": None if r10 is None else round(float(r10), 1),
                            "1D %": None if r1 is None else round(float(r1), 1),
                            "Score": round(float(it.get("score") or 0), 1),
                            "EXT": "Y" if it.get("extended") else "",
                            "Src": "Sector",
                            "Label": "",
                        }
                    )
                    used.add(sym)

            matched.sort(key=lambda x: (-(x.get("Score") or 0), -(x.get("5D %") or 0)))
            top10 = matched[:10]
            st.markdown(f"**{title}** — {label}")
            if top10:
                any_shown = True
                st.dataframe(
                    pd.DataFrame(top10),
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.caption(
                    f"No positive multi-day names in `{ss_key}` universe "
                    f"({len(members)} tickers). Index can lead while listed names are flat."
                )
        if any_shown:
            st.caption(
                "Src=Raising → already on Raising shortlist · Src=Sector → filled from sector universe · "
                "EXT = chase risk · max 10 per sector."
            )
    st.divider()


@st.cache_data(ttl=120)
def fetch_history(symbol: str, period: str = "1mo") -> Optional[pd.DataFrame]:
    try:
        import yfinance as yf

        for suffix in (".NS", ".BO"):
            t = yf.Ticker(symbol + suffix)
            df = t.history(period=period)
            if df is not None and len(df) >= 5:
                return df.reset_index()
    except Exception:
        return None
    return None


@st.cache_data(ttl=60)
def fetch_quote_snapshot(symbol: str) -> Optional[Tuple[float, float, float]]:
    """Return (last, day_change_pct, day_change_rs) best-effort."""
    try:
        import yfinance as yf

        for suffix in (".NS", ".BO"):
            t = yf.Ticker(symbol + suffix)
            fi = getattr(t, "fast_info", None)
            if fi is not None:
                try:
                    last = float(fi.get("last_price") or fi.get("lastPrice") or 0)
                    prev = float(fi.get("previous_close") or fi.get("previousClose") or 0)
                    if last > 0 and prev > 0:
                        return last, (last / prev - 1.0) * 100.0, last - prev
                except Exception:
                    pass
            df = t.history(period="5d")
            if df is not None and len(df) >= 2:
                last = float(df["Close"].iloc[-1])
                prev = float(df["Close"].iloc[-2])
                if last > 0 and prev > 0:
                    return last, (last / prev - 1.0) * 100.0, last - prev
    except Exception:
        return None
    return None


def main():
    st.title("📊 StockScorecard — Watch")
    st.caption(
        "Graphs only · not a broker · not advice. "
        f"Page time: {_now_ist_str()}"
    )

    # --- controls ---
    c1, c2, c3, c4 = st.columns([1.2, 1.2, 1.5, 1])
    with c1:
        if st.button("🔄 Refresh data", use_container_width=True):
            st.cache_data.clear()
            st.rerun()
    with c2:
        auto = st.toggle("Auto-refresh", value=False, help="Uses free rerun; tab must stay open")
    with c3:
        every = st.selectbox(
            "Every",
            options=[60, 120, 180, 300],
            format_func=lambda s: f"{s // 60} min" if s >= 60 else f"{s}s",
            index=1,
            disabled=not auto,
        )
    with c4:
        period = st.selectbox("Chart", ["5d", "1mo", "3mo"], index=1)

    if auto:
        st.info(f"Auto-refresh on · about every {every}s while this tab stays open (free tier).")
        # Non-blocking style: sleep then rerun
        time.sleep(0.3)

    watch = load_watch()
    items: List[Dict[str, Any]] = list(watch.get("items") or [])

    m1, m2, m3 = st.columns(3)
    with m1:
        st.metric("Captured day", watch.get("captured_day") or "—")
    with m2:
        st.metric("Names", len(items))
    with m3:
        st.metric("Watch file", (watch.get("saved_at") or "—")[:24])

    # Load brief + rising even when wide list is empty (do NOT stop the page)
    brief_path = ROOT / "config" / "daily_brief_latest.json"
    brief = {}
    if brief_path.exists():
        try:
            brief = json.loads(brief_path.read_text(encoding="utf-8"))
        except Exception:
            brief = {}
    swing_rows = list(brief.get("swing_buy") or [])
    wide_syms = [str(it.get("symbol", "")).upper() for it in items if it.get("symbol")]
    swing_syms = [str(r.get("symbol", "")).upper() for r in swing_rows]
    both = [s for s in swing_syms if s in set(wide_syms)]

    rising_path = ROOT / "config" / "rising_stocks_latest.json"
    rising = {}
    if rising_path.exists():
        try:
            rising = json.loads(rising_path.read_text(encoding="utf-8"))
        except Exception:
            rising = {}
    rising_items = list(rising.get("items") or [])

    # Sector heatmap + RRG labels (file-backed; works even if stock lists empty)
    sec_data = load_sector_rotation()
    _render_sector_heatmap(sec_data)

    if not items and not rising_items and not swing_rows and not (sec_data.get("sectors")):
        st.warning(
            "No lists yet. Run **Rising Stocks**, **Wide Parallel Scan**, or **sector rotation** on GitHub."
        )
        if auto:
            time.sleep(every)
            st.rerun()
        st.stop()

    if not items and (rising_items or sec_data.get("sectors")):
        st.info(
            "🌐 Wide scan list is empty today. Showing sector / Rising boards below. "
            "Run Wide Parallel Scan after market moves to fill day-movers."
        )

    # Rising first — useful when wide is empty (wife watch page)
    if rising_items:
        st.subheader("📈 Rising (multi-day)")
        st.caption(
            f"From Rising Stocks scan · {rising.get('saved_at') or '—'} · "
            "Several-day strength, not only today. Observe only."
        )
        rrows = [
            {
                "Symbol": it.get("symbol"),
                "Name": (it.get("name") or "")[:28],
                "₹": round(float(it["price"]), 2) if it.get("price") is not None else None,
                "1D %": round(float(it["ret_1d"]), 1) if it.get("ret_1d") is not None else None,
                "5D %": round(float(it["ret_5d"]), 1) if it.get("ret_5d") is not None else None,
                "~10D %": round(float(it["ret_10d"]), 1) if it.get("ret_10d") is not None else None,
            }
            for it in rising_items
        ]
        st.dataframe(
            pd.DataFrame(rrows),
            use_container_width=True,
            hide_index=True,
            column_config={
                "1D %": st.column_config.NumberColumn(format="%+.1f"),
                "5D %": st.column_config.NumberColumn(format="%+.1f"),
                "~10D %": st.column_config.NumberColumn(format="%+.1f"),
            },
        )

        st.code(",".join(str(it.get("symbol")) for it in rising_items), language=None)

    # Filtered stocks (stricter)
    filt_path = ROOT / "config" / "filtered_stocks_latest.json"
    filt = {}
    if filt_path.exists():
        try:
            filt = json.loads(filt_path.read_text(encoding="utf-8"))
        except Exception:
            filt = {}
    filt_items = list(filt.get("items") or [])
    if filt_items:
        st.subheader("✅ Filtered stocks")
        st.caption("Stricter rules · CONTINUE / WAIT · observe only — not auto-buy.")
        frows = []
        for it in filt_items:
            frows.append({
                "Symbol": it.get("symbol"),
                "Label": it.get("filter_label") or "",
                "Note": (it.get("filter_note") or "")[:40],
                "5D %": round(float(it["ret_5d"]), 1) if it.get("ret_5d") is not None else None,
                "1D %": round(float(it["ret_1d"]), 1) if it.get("ret_1d") is not None else None,
                "EXT": "Y" if it.get("extended") else "",
            })
        st.dataframe(pd.DataFrame(frows), use_container_width=True, hide_index=True)

    else:
        st.caption("📈 Rising list not saved yet — run Rising Stocks workflow once.")


    st.subheader("Display board (swing + wide)")
    st.caption("Same data as Telegram sections — rules not merged. Observe only.")
    b1, b2, b3 = st.columns(3)
    with b1:
        st.markdown("**🟢 SWING – priority**")
        if not swing_rows:
            st.write("• Run Daily Decision to refresh")
        else:
            for r in swing_rows[:8]:
                st.write(f"• **{r.get('symbol')}** — {(r.get('reason') or '')[:60]}")
    with b2:
        st.markdown("**🌐 WIDE – day movers**")
        for s in wide_syms[:10]:
            tag = " ⭐BOTH" if s in both else ""
            st.write(f"• **{s}**{tag}")
    with b3:
        st.markdown("**⭐ BOTH**")
        if not both:
            st.write("• None right now")
        else:
            for s in both:
                st.write(f"• **{s}**")
        if brief.get("saved_at"):
            st.caption(f"Brief: {brief.get('saved_at')}")


    symbols = [str(it.get("symbol", "")).upper() for it in items if it.get("symbol")]
    if symbols:
        st.subheader("Copy symbols (wide)")
        st.code(",".join(symbols), language=None)

    # Wide-scan snapshot + charts only when we have wide items
    if not items:
        st.caption("Wide snapshot/charts skipped (empty wide list).")
        if auto:
            time.sleep(int(every))
            st.rerun()
        return

    st.subheader("Snapshot (best-effort)")
    rows = []
    prog = st.progress(0)
    for i, it in enumerate(items):
        sym = str(it.get("symbol", "")).upper()
        snap = fetch_quote_snapshot(sym)
        last = chg = day_rs = None
        if snap:
            last, chg, day_rs = snap[0], snap[1], snap[2] if len(snap) > 2 else None
        cap = it.get("capture_price")
        delta_rs = None
        try:
            if last is not None and cap is not None:
                delta_rs = round(float(last) - float(cap), 2)
        except Exception:
            delta_rs = None
        # Simple technical score 0-100 from momentum (free, no paid API)
        tech = None
        try:
            r1 = float(it.get("capture_ret_1d") or 0)
            r5 = float(it.get("capture_ret_5d") or 0)
            vol = float(it.get("capture_vol_ratio") or 1)
            tech = max(0, min(100, 40 + r1 * 2.5 + max(r5, 0) * 0.8 + min(vol, 5) * 3))
            tech = round(tech, 1)
        except Exception:
            tech = None
        rows.append(
            {
                "Symbol": sym,
                "Name": (it.get("name") or "")[:28],
                "Last ₹": round(last, 2) if last else None,
                "Δ ₹ vs cap": delta_rs,
                "Day %": round(chg, 2) if chg is not None else None,
                "Day Δ ₹": round(day_rs, 2) if day_rs is not None else None,
                "Capture ₹": cap,
                "Cap 1D %": it.get("capture_ret_1d"),
                "Tech": tech,
                "Score": it.get("capture_score"),
            }
        )
        prog.progress((i + 1) / max(len(items), 1))
    prog.empty()
    df_tbl = pd.DataFrame(rows)

    def _focus_row(r) -> bool:
        """Stocks to focus: still green today and holding vs capture."""
        try:
            day = r.get("Day %")
            last = r.get("Last ₹")
            cap = r.get("Capture ₹")
            if day is None or last is None or cap is None:
                return False
            if float(day) < 1.0:
                return False
            if float(cap) <= 0:
                return False
            # holding at least ~flat vs capture (not broken)
            if float(last) < float(cap) * 0.98:
                return False
            return True
        except Exception:
            return False

    focus_mask = [_focus_row(r) for r in rows]
    n_focus = sum(focus_mask)
    st.markdown(
        f"**Focus (green):** {n_focus} names — Day% ≥ +1 and price holding near/above capture. "
        "Observe only; Telegram CONTINUE still rules buys."
    )

    def _style_focus(row):
        try:
            idx = row.name
            if idx < len(focus_mask) and focus_mask[idx]:
                return ["color: #0a7a2f; font-weight: 700"] * len(row)
        except Exception:
            pass
        return [""] * len(row)

    col_cfg = {
        "Day %": st.column_config.NumberColumn(format="%+.2f"),
        "Day Δ ₹": st.column_config.NumberColumn(format="%+.2f"),
        "Cap 1D %": st.column_config.NumberColumn(format="%+.1f"),
        "Δ ₹ vs cap": st.column_config.NumberColumn(format="%+.2f"),
        "Tech": st.column_config.NumberColumn(format="%.0f"),
    }
    try:
        styled = df_tbl.style.apply(_style_focus, axis=1)
        st.dataframe(
            styled,
            use_container_width=True,
            hide_index=True,
            column_config=col_cfg,
        )
    except Exception:
        st.dataframe(
            df_tbl,
            use_container_width=True,
            hide_index=True,
            column_config=col_cfg,
        )

    st.subheader("Why these may be rising (context)")
    st.caption(
        "Tech = momentum/volume score from the scan (0–100). "
        "Full fundamental ROE/PE needs Screener login per stock — shown as N/A here on free path. "
        "Reasoning is rule-based, not guaranteed news cause."
    )
    reason_rows = []
    for it, r in zip(items, rows):
        sym = r.get("Symbol")
        r1 = it.get("capture_ret_1d")
        r5 = it.get("capture_ret_5d")
        vol = it.get("capture_vol_ratio")
        bits = []
        try:
            if r1 is not None and float(r1) >= 5:
                bits.append(f"strong 1D move ({float(r1):+.1f}%)")
            if r5 is not None and float(r5) >= 8:
                bits.append(f"multi-day strength ({float(r5):+.1f}% 5D)")
            if vol is not None and float(vol) >= 2:
                bits.append(f"volume spike ({float(vol):.1f}x)")
        except Exception:
            pass
        if not bits:
            bits.append("scan momentum / relative strength")
        # crude fundamental placeholder
        fund = "N/A (free)"
        reason_rows.append(
            {
                "Symbol": sym,
                "Tech": r.get("Tech"),
                "Fund": fund,
                "Likely drivers": "; ".join(bits),
            }
        )
    st.dataframe(pd.DataFrame(reason_rows), use_container_width=True, hide_index=True)

    st.subheader("Charts (observe only)")
    max_charts = st.slider("Charts shown", 4, min(20, len(items)), min(10, len(items)))
    cols = st.columns(2)
    for i, it in enumerate(items[:max_charts]):
        sym = str(it.get("symbol", "")).upper()
        name = it.get("name") or sym
        with cols[i % 2]:
            snap = fetch_quote_snapshot(sym)
            is_focus = False
            if snap and it.get("capture_price"):
                try:
                    is_focus = snap[1] >= 1.0 and snap[0] >= float(it["capture_price"]) * 0.98
                except Exception:
                    is_focus = False
            if is_focus:
                head = f"🟢 **{sym}** — {name}"
            else:
                head = f"**{sym}** — {name}"
            if snap:
                head += f" · ₹{snap[0]:.2f} ({snap[1]:+.1f}%)"
            if is_focus:
                st.markdown(f'<span style="color:#0a7a2f;font-weight:700">{head}</span>', unsafe_allow_html=True)
            else:
                st.markdown(head)
            df = fetch_history(sym, period=period)
            if df is None or df.empty:
                st.caption("No chart data")
                continue
            price_col = "Close" if "Close" in df.columns else [c for c in df.columns if c != df.columns[0]][0]
            st.line_chart(df.set_index(df.columns[0])[price_col], height=180)
            if it.get("capture_price"):
                st.caption(f"Capture ₹{it.get('capture_price')}")

    st.divider()
    st.subheader("📰 News intelligence")
    st.caption(
        "Market headlines (Telegram news-layer family). Context only — not buy signals."
    )
    try:
        import sys

        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from src.intelligence.news_layer import fetch_market_news

        news_items = fetch_market_news(max_items=10)
        if not news_items:
            st.info("No headlines fetched right now (network/RSS).")
        else:
            for n in news_items:
                title = getattr(n, "title", "") or ""
                source = getattr(n, "source", "") or ""
                bias = getattr(n, "bias", "") or ""
                syms = getattr(n, "matched_symbols", None) or []
                extra = ""
                if syms:
                    extra = f" · _{', '.join(list(syms)[:4])}_"
                if bias and str(bias) != "Neutral":
                    extra += f" · {bias}"
                st.markdown(f"- **{title[:160]}** ({source}){extra}")
    except Exception as e:
        st.warning(f"News layer unavailable in this session: {e}")

    st.divider()
    st.markdown(
        "**Free setup limits:** Yahoo data delay · not tick-by-tick · "
        "Streamlit free may sleep · auto-refresh only while tab is open. "
        "Telegram = alerts · this page = watch graphs + news at bottom."
    )

    if auto:
        time.sleep(int(every))
        st.rerun()


if __name__ == "__main__":
    main()
