import csv
import io
import json
import urllib.request
from pathlib import Path

SCORES_PATH = Path("public/data/scores.json")
CONTEXT_PATH = Path("public/data/context.json")
BIG_MAC_URL = "https://raw.githubusercontent.com/TheEconomist/big-mac-data/master/source-data/big-mac-source-data-v2.csv"


def fetch_latest_big_mac():
    with urllib.request.urlopen(BIG_MAC_URL, timeout=15) as resp:
        text = resp.read().decode("utf-8")
    rows = list(csv.DictReader(io.StringIO(text)))
    latest_date = max(r["date"] for r in rows if r.get("date"))

    latest_rows = [r for r in rows if r.get("date") == latest_date]
    us_row = next((r for r in latest_rows if r.get("iso_a3") == "USA"), None)
    if not us_row:
        raise RuntimeError(f"USA anchor row missing for {latest_date}")
    us_local_price = float(us_row["local_price"])

    by_ccy = {}
    countries = {}

    for r in latest_rows:
        iso_a3 = (r.get("iso_a3") or "").strip().upper()
        ccy = (r.get("currency_code") or "").strip().upper()
        name = (r.get("name") or iso_a3).strip()
        try:
            local_price = float(r["local_price"])
            dollar_ex = float(r["dollar_ex"])
        except (TypeError, ValueError):
            continue
        if dollar_ex <= 0 or us_local_price <= 0:
            continue

        dollar_price = local_price / dollar_ex
        usd_gap_pct = round(((dollar_price / us_local_price) - 1.0) * 100.0, 2)

        record = {
            "iso_a3": iso_a3,
            "name": name,
            "currency": ccy,
            "big_mac_local_price": round(local_price, 2),
            "big_mac_anchor_fx": dollar_ex,
            "big_mac_usd_price_anchor": round(dollar_price, 2),
            "ppp_gap_pct_vs_usd": usd_gap_pct,
        }

        if iso_a3 != "EUZ":
            countries[iso_a3] = record

        if ccy == "EUR" and iso_a3 != "EUZ":
            continue
        by_ccy[ccy] = record

    return latest_date, by_ccy, countries


def main():
    scores = json.loads(SCORES_PATH.read_text(encoding="utf-8"))
    ctx = (
        json.loads(CONTEXT_PATH.read_text(encoding="utf-8"))
        if CONTEXT_PATH.exists()
        else {"currencies": {}, "countries": {}, "partners": []}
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

    anchor_date, big_mac_ccy, big_mac_countries = fetch_latest_big_mac()

    currencies = ctx.setdefault("currencies", {})
    for ccy, info in big_mac_ccy.items():
        entry = currencies.setdefault(ccy, {})
        local_price = info["big_mac_local_price"]
        anchor_ex = info["big_mac_anchor_fx"]
        anchor_gap_pct = info["ppp_gap_pct_vs_usd"]

        entry["big_mac_local_price"] = local_price
        entry["big_mac_anchor_fx"] = anchor_ex
        entry["big_mac_usd_price_anchor"] = info["big_mac_usd_price_anchor"]
        entry["ppp_gap_pct_vs_usd"] = anchor_gap_pct

        spot_today = usd_pairs.get(ccy)
        if spot_today and anchor_ex > 0:
            entry["big_mac_usd_price_today"] = round(local_price / spot_today, 2)
            adj_factor = (1.0 + anchor_gap_pct / 100.0) / (spot_today / anchor_ex)
            entry["ppp_adj_gap_pct_vs_usd"] = round((adj_factor - 1.0) * 100.0, 2)

    out_countries = {}
    for iso_a3, info in big_mac_countries.items():
        ccy = info["currency"]
        local_price = info["big_mac_local_price"]
        anchor_ex = info["big_mac_anchor_fx"]
        anchor_gap_pct = info["ppp_gap_pct_vs_usd"]

        entry = dict(info)
        spot_today = usd_pairs.get(ccy)
        if spot_today and anchor_ex > 0:
            entry["big_mac_usd_price_today"] = round(local_price / spot_today, 2)
            adj_factor = (1.0 + anchor_gap_pct / 100.0) / (spot_today / anchor_ex)
            entry["ppp_adj_gap_pct_vs_usd"] = round((adj_factor - 1.0) * 100.0, 2)
        out_countries[iso_a3] = entry

    ctx["countries"] = out_countries
    ctx["ppp_anchor_date"] = anchor_date
    ctx["ppp_adj_as_of"] = scores.get("data_end_date") or scores.get("as_of") or ""
    ctx["ppp_source"] = "The Economist Big Mac Index source data v2 (CC BY 4.0), FX-adjusted daily"

    CONTEXT_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONTEXT_PATH.write_text(json.dumps(ctx, indent=2), encoding="utf-8")
    print(
        f"Updated {len(big_mac_ccy)} currency anchors and {len(out_countries)} individual countries "
        f"(anchor {anchor_date}, FX as of {ctx['ppp_adj_as_of']})."
    )


if __name__ == "__main__":
    main()
