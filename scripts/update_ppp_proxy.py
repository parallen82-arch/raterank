import json
from pathlib import Path

SCORES_PATH = Path("public/data/scores.json")
CONTEXT_PATH = Path("public/data/context.json")


def extract_usd_spots(scores: dict) -> dict[str, float]:
    spots = {"USD": 1.0}
    maps = [
        scores.get("rankings"),
        scores.get("by_base"),
        scores.get("destinations"),
        scores.get("scores_by_base"),
    ]
    usd_rows = None
    for m in maps:
        if isinstance(m, dict) and isinstance(m.get("USD"), list):
            usd_rows = m["USD"]
            break
    if not usd_rows:
        return spots

    for row in usd_rows:
        if not isinstance(row, dict):
            continue
        code = row.get("code") or row.get("currency") or row.get("ccy")
        rate = row.get("spot") if row.get("spot") is not None else row.get("rate")
        if code and isinstance(rate, (int, float)) and rate > 0:
            spots[str(code).upper()] = float(rate)
    return spots


def main() -> None:
    scores = json.loads(SCORES_PATH.read_text(encoding="utf-8"))
    ctx = json.loads(CONTEXT_PATH.read_text(encoding="utf-8"))

    as_of = str(scores.get("as_of") or scores.get("date") or "")[:10]
    spots = extract_usd_spots(scores)
    currencies = ctx.setdefault("currencies", {})

    updated = 0
    for code, entry in currencies.items():
        if not isinstance(entry, dict):
            continue
        regime = str(entry.get("regime") or "").lower()
        ppp_rate = entry.get("ppp_implied_rate_per_usd")
        spot_rate = spots.get(code.upper())

        if regime == "controls" or not isinstance(ppp_rate, (int, float)) or ppp_rate <= 0 or not spot_rate:
            entry["ppp_adj_gap_pct_vs_usd"] = None
            continue

        gap_pct = (spot_rate / float(ppp_rate) - 1.0) * 100.0
        entry["ppp_adj_gap_pct_vs_usd"] = round(gap_pct, 1)
        updated += 1

    ctx["ppp_adj_as_of"] = as_of
    CONTEXT_PATH.write_text(json.dumps(ctx, indent=2) + "\n", encoding="utf-8")
    print(f"Updated FX-adjusted PPP proxy for {updated} currencies (as_of={as_of}).")


if __name__ == "__main__":
    main()
