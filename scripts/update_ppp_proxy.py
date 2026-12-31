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
        ccy = (r.get("currency_code") or "").strip().upper()
        raw_usd = r.get("USD")
        if raw_usd in (None, ""):
            raw_usd = r.get("USD_raw")
        try:
            local_price = float(r["local_price"])
            dollar_ex = float(r["dollar_ex"])
            dollar_price = float(r["dollar_price"])
            usd_raw = float(raw_usd)
        except (TypeError, ValueError):
            continue
        if ccy == "EUR" and r.get("iso_a3") != "EUZ":
            continue
        by_ccy[ccy] = {
            "local_price": round(local_price, 2),
            "dollar_ex_anchor": dollar_ex,
            "usd_price_anchor": round(dollar_price, 2),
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

    pairs_root = scores.get("pairs") or scores.get("rankings") or {}
    usd_rows = pairs_root.get("USD", [])
    usd_pairs = {}
    if isinstance(usd_rows, list):
        for row in usd_rows:
            ccy = row.get("currency") or row.get("code")
            if ccy and row.get("spot") is not None:
                usd_pairs[ccy] = float(row["spot"])
    usd_pairs["USD"] = 1.0

    anchor_date, big_mac = fetch_latest_big_mac()
    currencies = ctx.setdefault("currencies", {})

    for ccy, info in big_mac.items():
        entry = currencies.setdefault(ccy, {})
        local_price = info["local_price"]
        anchor_ex = info["dollar_ex_anchor"]
        anchor_gap_pct = info["ppp_gap_pct_vs_usd"]

        entry["big_mac_local_price"] = local_price
        entry["big_mac_anchor_fx"] = anchor_ex
        entry["big_mac_usd_price_anchor"] = info["usd_price_anchor"]
        entry["ppp_gap_pct_vs_usd"] = anchor_gap_pct

        spot_today = usd_pairs.get(ccy)
        if spot_today and anchor_ex > 0:
            entry["big_mac_usd_price_today"] = round(local_price / spot_today, 2)
            adj_factor = (1.0 + anchor_gap_pct / 100.0) / (spot_today / anchor_ex)
            entry["ppp_adj_gap_pct_vs_usd"] = round((adj_factor - 1.0) * 100.0, 2)

    ctx["ppp_anchor_date"] = anchor_date
    ctx["ppp_adj_as_of"] = scores.get("data_end_date") or scores.get("as_of") or ""
    ctx["ppp_source"] = "The Economist Big Mac Index (CC BY 4.0), FX-adjusted daily"

    CONTEXT_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONTEXT_PATH.write_text(json.dumps(ctx, indent=2), encoding="utf-8")
    print(
        f"Updated {len(big_mac)} Big Mac currencies "
        f"(anchor {anchor_date}, FX as of {ctx['ppp_adj_as_of']})."
    )


if __name__ == "__main__":
    main()
