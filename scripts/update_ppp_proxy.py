import csv
import io
import json
import urllib.request
from pathlib import Path

SCORES_PATH = Path("public/data/scores.json")
CONTEXT_PATH = Path("public/data/context.json")
BIG_MAC_URL = "https://raw.githubusercontent.com/TheEconomist/big-mac-data/master/output-data/big-mac-raw-index.csv"

def fetch_latest_big_mac():
    with urllib.request.urlopen(BIG_MAC_URL, timeout=15) as resp:
        text = resp.read().decode("utf-8")
    rows = list(csv.DictReader(io.StringIO(text)))
    latest_date = max(r["date"] for r in rows if r.get("date"))
    by_ccy = {}
    for r in rows:
        if r["date"] != latest_date:
            continue
        ccy = r["currency_code"].strip().upper()
        try:
            dollar_ex = float(r["dollar_ex"])
            usd_raw = float(r["USD_raw"])
        except (TypeError, ValueError):
            continue
        # For EUR, The Economist has individual countries + aggregate EUZ
        if ccy == "EUR" and r["iso_a3"] != "EUZ":
            continue
        by_ccy[ccy] = {
            "dollar_ex_anchor": dollar_ex,
            "ppp_gap_pct_vs_usd": round(usd_raw * 100, 2),
        }
    return latest_date, by_ccy

def main():
    scores = json.loads(SCORES_PATH.read_text(encoding="utf-8"))
    ctx = (
        json.loads(CONTEXT_PATH.read_text(encoding="utf-8"))
        if CONTEXT_PATH.exists()
        else {"currencies": {}, "partners": []}
    )

    usd_pairs = {
        row["currency"]: float(row["spot"])
        for row in scores.get("pairs", {}).get("USD", [])
        if row.get("spot")
    }
    usd_pairs["USD"] = 1.0

    anchor_date, big_mac = fetch_latest_big_mac()
    currencies = ctx.setdefault("currencies", {})

    for ccy, info in big_mac.items():
        entry = currencies.setdefault(ccy, {})
        anchor_ex = info["dollar_ex_anchor"]
        anchor_gap_pct = info["ppp_gap_pct_vs_usd"]

        entry["ppp_gap_pct_vs_usd"] = anchor_gap_pct
        entry["big_mac_anchor_fx"] = anchor_ex

        spot_today = usd_pairs.get(ccy)
        if spot_today and anchor_ex > 0:
            adj_factor = (1.0 + anchor_gap_pct / 100.0) / (spot_today / anchor_ex)
            entry["ppp_adj_gap_pct_vs_usd"] = round((adj_factor - 1.0) * 100.0, 2)

    ctx["ppp_anchor_date"] = anchor_date
    ctx["ppp_adj_as_of"] = scores.get("data_end_date", "")
    ctx["ppp_source"] = "The Economist Big Mac Index (CC BY 4.0), FX-adjusted daily"

    CONTEXT_PATH.write_text(json.dumps(ctx, indent=2), encoding="utf-8")
    print(f"Updated {len(big_mac)} Big Mac currencies (anchor {anchor_date}, FX as of {ctx['ppp_adj_as_of']}).")

if __name__ == "__main__":
    main()
