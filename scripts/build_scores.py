import json
import math
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
import requests

# ---------------------------------------------------------------------------
# Configuration & Universe Controls
# ---------------------------------------------------------------------------
BASE_CURRENCY = "USD"  # Internal pivot for cross-rate calculation
LOOKBACK_WEEKS = [52, 104, 156, 208, 260]
MIN_SIGMA_FLOOR = 0.005  # Prevents division-by-zero on pegged currencies
TREND_BAND = 0.025       # +/- 2.5% neutral band for 50d vs 200d MA

# All active fiat currencies supported by Frankfurter API v2
# (excludes crypto/metals so only country/bloc currencies appear on the board)
CURRENCY_ALLOWLIST = [
    "AED", "AFN", "ALL", "AMD", "ANG", "AOA", "ARS", "AUD", "AWG", "AZN",
    "BAM", "BBD", "BDT", "BGN", "BHD", "BIF", "BMD", "BND", "BOB", "BRL",
    "BSD", "BTN", "BWP", "BYN", "BZD", "CAD", "CDF", "CHF", "CLP", "CNY",
    "COP", "CRC", "CUP", "CVE", "CZK", "DJF", "DKK", "DOP", "DZD", "EGP",
    "ERN", "ETB", "EUR", "FJD", "FKP", "GBP", "GEL", "GHS", "GIP", "GMD",
    "GNF", "GTQ", "GYD", "HKD", "HNL", "HTG", "HUF", "IDR", "ILS", "INR",
    "IQD", "IRR", "ISK", "JMD", "JOD", "JPY", "KES", "KGS", "KHR", "KMF",
    "KPW", "KRW", "KWD", "KYD", "KZT", "LAK", "LBP", "LKR", "LRD", "LSL",
    "LYD", "MAD", "MDL", "MGA", "MKD", "MMK", "MNT", "MOP", "MRU", "MUR",
    "MVR", "MWK", "MXN", "MYR", "MZN", "NAD", "NGN", "NIO", "NOK", "NPR",
    "NZD", "OMR", "PAB", "PEN", "PGK", "PHP", "PKR", "PLN", "PYG", "QAR",
    "RON", "RSD", "RUB", "RWF", "SAR", "SBD", "SCR", "SDG", "SEK", "SGD",
    "SHP", "SLE", "SOS", "SRD", "SSP", "STN", "SYP", "SZL", "THB", "TJS",
    "TMT", "TND", "TOP", "TRY", "TTD", "TWD", "TZS", "UAH", "UGX", "USD",
    "UYU", "UZS", "VES", "VND", "VUV", "WST", "XAF", "XCD", "XOF", "XPF",
    "YER", "ZAR", "ZMW", "ZWG",
]

# Currency-bloc metadata for UI grouping (prevents duplicate country rows)
CURRENCY_BLOCS: Dict[str, str] = {
    "EUR": "Eurozone, 20 countries",
    "XAF": "Central African CFA, 6 countries",
    "XCD": "East Caribbean, 8 territories",
    "XOF": "West African CFA, 8 countries",
    "XPF": "CFP Franc, 3 territories",
}


# ---------------------------------------------------------------------------
# Data Provider Layer (swappable for future commercial FX feeds)
# ---------------------------------------------------------------------------
class FXProvider(ABC):
    @abstractmethod
    def fetch_history(self, base: str, start_date: str, end_date: str) -> pd.DataFrame:
        """Return a DataFrame indexed by date with columns as ISO currency codes."""


class FrankfurterProvider(FXProvider):
    BASE_URL = "https://api.frankfurter.dev/v2"

    def fetch_history(self, base: str, start_date: str, end_date: str) -> pd.DataFrame:
        url = f"{self.BASE_URL}/rates"
        quotes = [c for c in CURRENCY_ALLOWLIST if c != base]
        params = {
            "base": base,
            "quotes": ",".join(quotes),
            "from": start_date,
            "to": end_date,
        }
        resp = requests.get(url, params=params, timeout=60)
        resp.raise_for_status()
        records = resp.json()

        if not records:
            raise ValueError("No rates returned from Frankfurter v2 API")

        # v2 returns a flat list of {date, base, quote, rate} records
        raw = pd.DataFrame(records)
        df = raw.pivot_table(index="date", columns="quote", values="rate", aggfunc="last")
        df.index = pd.to_datetime(df.index)
        df = df.sort_index()
        df[base] = 1.0  # Pivot currency is always 1.0 to itself
        return df


# ---------------------------------------------------------------------------
# Core Scoring Engine
# ---------------------------------------------------------------------------
def compute_trend_tag(series: pd.Series) -> str:
    """50-day vs 200-day simple moving average crossover with +/-2.5% band."""
    if len(series) < 200:
        return "FLAT"
    ma_50 = series.rolling(50).mean().iloc[-1]
    ma_200 = series.rolling(200).mean().iloc[-1]
    if ma_200 == 0 or pd.isna(ma_50) or pd.isna(ma_200):
        return "FLAT"
    ratio = (ma_50 - ma_200) / ma_200
    if ratio > TREND_BAND:
        return "UP"
    if ratio < -TREND_BAND:
        return "DOWN"
    return "FLAT"


def score_pair_from_log_series(log_s: pd.Series) -> Tuple[float, Dict[str, float]]:
    """
    Computes multi-horizon log z-score mapped to [-100, +100] via 20 * tanh(z / 2).
    Because log(1/S) = -log(S), swapping base/quote negates every score exactly.
    """
    latest = float(log_s.iloc[-1])
    breakdown: Dict[str, float] = {}
    total = 0.0

    # Resample to weekly Friday closes for consistent 52..260w windows
    weekly = log_s.resample("W-FRI").last().dropna()
    for w in LOOKBACK_WEEKS:
        window = weekly.iloc[-w:] if len(weekly) >= w else weekly
        if len(window) < 10:
            breakdown[f"{w}w"] = 0.0
            continue
        mu = float(window.mean())
        sigma = max(float(window.std(ddof=0)), MIN_SIGMA_FLOOR)
        z = (latest - mu) / sigma
        pts = 20.0 * math.tanh(z / 2.0)
        breakdown[f"{w}w"] = round(pts, 2)
        total += pts

    return round(total, 2), breakdown


def compute_rank_history_stats(
    weekly_log_rates: pd.DataFrame, home: str, target_currencies: List[str]
) -> Dict[str, Dict[str, float]]:
    """Computes best/worst/mean rank over the trailing 52 weeks (approx. 365d)."""
    n_weeks = min(52, len(weekly_log_rates))
    ranks_over_time: Dict[str, List[int]] = {c: [] for c in target_currencies if c != home}

    for i in range(-n_weeks, 0):
        slice_df = weekly_log_rates.iloc[: len(weekly_log_rates) + i + 1]
        if len(slice_df) < 52:
            continue
        scores_today = []
        for quote in ranks_over_time.keys():
            cross_log = slice_df[quote] - slice_df[home]
            latest = float(cross_log.iloc[-1])
            window = cross_log.iloc[-260:]
            mu = float(window.mean())
            sigma = max(float(window.std(ddof=0)), MIN_SIGMA_FLOOR)
            z = (latest - mu) / sigma
            scores_today.append((quote, 20.0 * math.tanh(z / 2.0)))

        scores_today.sort(key=lambda x: x[1], reverse=True)
        for rank_idx, (quote, _) in enumerate(scores_today, start=1):
            ranks_over_time[quote].append(rank_idx)

    stats = {}
    for quote, r_list in ranks_over_time.items():
        if r_list:
            stats[quote] = {
                "best_365d": min(r_list),
                "worst_365d": max(r_list),
                "mean_365d": round(float(np.mean(r_list)), 1),
            }
        else:
            stats[quote] = {"best_365d": None, "worst_365d": None, "mean_365d": None}
    return stats


def build_dataset(provider: FXProvider) -> Dict:
    end_dt = datetime.now(timezone.utc).date()
    start_dt = end_dt - timedelta(days=365 * 6)  # Buffer for 260w + 365d rank stats

    raw_df = provider.fetch_history(BASE_CURRENCY, start_dt.isoformat(), end_dt.isoformat())
    available = [c for c in CURRENCY_ALLOWLIST if c in raw_df.columns]
    df = raw_df[available].ffill().dropna(how="all")

    log_df = np.log(df)
    weekly_log_df = log_df.resample("W-FRI").last().dropna()

    pairs_by_home: Dict[str, List[Dict]] = {}
    leaderboard_scores: Dict[str, List[float]] = {c: [] for c in available}

    for home in available:
        home_rows = []
        rank_stats = compute_rank_history_stats(weekly_log_df, home, available)

        for quote in available:
            if quote == home:
                continue
            cross_spot = df[quote] / df[home]
            cross_log = log_df[quote] - log_df[home]

            score, breakdown = score_pair_from_log_series(cross_log)
            trend = compute_trend_tag(cross_spot)
            leaderboard_scores[home].append(score)

            home_rows.append(
                {
                    "currency": quote,
                    "bloc": CURRENCY_BLOCS.get(quote),
                    "spot": round(float(cross_spot.iloc[-1]), 6),
                    "score": score,
                    "trend": trend,
                    "horizons": breakdown,
                    "rank_365d": rank_stats[quote],
                }
            )

        home_rows.sort(key=lambda r: r["score"], reverse=True)
        for idx, row in enumerate(home_rows, start=1):
            row["rank"] = idx
        pairs_by_home[home] = home_rows

    leaderboard = []
    for c in available:
        avg_score = round(float(np.mean(leaderboard_scores[c])), 2)
        leaderboard.append(
            {
                "currency": c,
                "bloc": CURRENCY_BLOCS.get(c),
                "avg_score": avg_score,
            }
        )
    leaderboard.sort(key=lambda x: x["avg_score"], reverse=True)
    for idx, row in enumerate(leaderboard, start=1):
        row["rank"] = idx

    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_end_date": df.index[-1].date().isoformat(),
        "source": "Frankfurter API v2 (Blended Central Bank & Official Reference Rates)",
        "methodology": {
            "scale": "-100 to +100",
            "lookback_weeks": LOOKBACK_WEEKS,
            "formula": "sum(20 * tanh(z_k / 2)) on log cross-rates",
            "trend_rule": "50d vs 200d MA with +/-2.5% band",
        },
        "disclaimer": "FX scores measure relative currency movement, not total holiday cost (inflation/fees excluded).",
        "currencies": available,
        "leaderboard": leaderboard,
        "pairs": pairs_by_home,
    }


def main() -> None:
    provider = FrankfurterProvider()
    dataset = build_dataset(provider)

    out_path = Path("public/data/scores.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(dataset, f, separators=(",", ":"))

    print(
        f"Wrote {out_path} ({len(dataset['currencies'])} currencies, "
        f"end date {dataset['data_end_date']})"
    )


if __name__ == "__main__":
    main()
