import json
import os
from datetime import datetime, timezone
from pathlib import Path

# Change this once you secure your final domain
SITE_URL = os.environ.get("RATERANK_SITE_URL", "https://YOURDOMAIN.com").rstrip("/")
SCORES_PATH = Path("public/data/scores.json")
CONTEXT_PATH = Path("public/data/context.json")
PUBLIC_DIR = Path("public")

# Highest-intent corridors for travel, remote work, and SME invoicing
TARGET_CORRIDORS = [
    ("GBP", "USD"), ("GBP", "EUR"), ("GBP", "JPY"), ("GBP", "PLN"),
    ("GBP", "RON"), ("GBP", "THB"), ("GBP", "VND"), ("GBP", "CHF"),
    ("GBP", "AUD"), ("GBP", "CAD"), ("GBP", "SGD"), ("GBP", "IDR"),
    ("GBP", "INR"), ("GBP", "MXN"), ("GBP", "BRL"), ("GBP", "ZAR"),
    ("USD", "EUR"), ("USD", "GBP"), ("USD", "JPY"), ("USD", "MXN"),
    ("USD", "THB"), ("USD", "CAD"), ("USD", "AUD"), ("USD", "CHF"),
    ("EUR", "USD"), ("EUR", "GBP"), ("EUR", "JPY"), ("EUR", "CHF"),
]

NAMES = {
    "GBP": "British Pound", "USD": "US Dollar", "EUR": "Euro", "JPY": "Japanese Yen",
    "PLN": "Polish Zloty", "RON": "Romanian Leu", "THB": "Thai Baht", "VND": "Vietnamese Dong",
    "CHF": "Swiss Franc", "AUD": "Australian Dollar", "CAD": "Canadian Dollar",
    "SGD": "Singapore Dollar", "IDR": "Indonesian Rupiah", "INR": "Indian Rupee",
    "MXN": "Mexican Peso", "BRL": "Brazilian Real", "ZAR": "South African Rand",
}


def get_verdict(score: float, ppp_rel: int | None) -> str:
    fx_good, fx_bad = score >= 0.5, score <= -0.5
    if ppp_rel is None:
        return "Favourable FX" if fx_good else ("Unfavourable FX" if fx_bad else "Neutral")
    cheap, pricey = ppp_rel <= -10, ppp_rel >= 10
    if fx_good and cheap:
        return "Top value"
    if fx_good and pricey:
        return "Good FX · High cost"
    if fx_bad and cheap:
        return "Weak FX · Low cost"
    if fx_bad and pricey:
        return "Avoid window"
    if cheap:
        return "Fair FX · Low cost"
    if pricey:
        return "Fair FX · High cost"
    return "Neutral"


def calc_menu_math(spot: float, dest: str) -> str:
    recip = 1.0 / spot
    if 0.05 <= recip <= 2:
        return f"Multiply {dest} prices by ~{recip:.2f} (take ~{round(recip * 100)}%)"
    if recip > 2:
        return f"Multiply {dest} prices by ~{recip:,.1f}"
    return f"Divide {dest} prices by ~{round(spot):,}"


def compute_ppp_rel(base: str, dest: str, currencies: dict) -> int | None:
    d = currencies.get(dest)
    if not d:
        return None
    d_gap = d.get("ppp_adj_gap_pct_vs_usd", d.get("ppp_gap_pct_vs_usd"))
    if not isinstance(d_gap, (int, float)):
        return None
    b = currencies.get(base) or {}
    b_gap = b.get("ppp_adj_gap_pct_vs_usd", b.get("ppp_gap_pct_vs_usd", 0)) or 0
    return round(((100 + d_gap) / (100 + b_gap) - 1) * 100)


def main() -> None:
    if not SCORES_PATH.exists():
        raise FileNotFoundError(f"Missing {SCORES_PATH}")
    scores_data = json.loads(SCORES_PATH.read_text(encoding="utf-8"))
    ctx_data = json.loads(CONTEXT_PATH.read_text(encoding="utf-8")) if CONTEXT_PATH.exists() else {}
    rankings = scores_data.get("rankings") or scores_data.get("by_base") or {}
    currencies = ctx_data.get("currencies") or {}
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    sitemap_urls = [f"{SITE_URL}/"]

    for base, dest in TARGET_CORRIDORS:
        rows = rankings.get(base, [])
        match = next((r for r in rows if (r.get("code") or r.get("currency")) == dest), None)
        if not match:
            continue

        spot = float(match.get("spot") or match.get("rate") or 0)
        if spot <= 0:
            continue
        score = float(match.get("score") or 0)
        trend = str(match.get("momentum") or match.get("trend") or "FLAT").upper()
        ppp_rel = compute_ppp_rel(base, dest, currencies)
        verdict = get_verdict(score, ppp_rel)
        recip = 1.0 / spot
        menu_math = calc_menu_math(spot, dest)
        ppp_line = (
            f"{ppp_rel:+d}% vs {base} (Big Mac PPP)" if ppp_rel is not None else "No Big Mac PPP data"
        )

        slug = f"{base.lower()}-to-{dest.lower()}"
        out_dir = PUBLIC_DIR / slug
        out_dir.mkdir(parents=True, exist_ok=True)
        page_url = f"{SITE_URL}/{slug}/"
        sitemap_urls.append(page_url)

        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{base} to {dest}: FX Timing, PPP Gap &amp; Menu Math | RateRank</title>
  <meta name="description" content="{base} to {dest} reference rate {spot:.4f} ({verdict}). {ppp_line}. Quick travel math: {menu_math}." />
  <link rel="canonical" href="{page_url}" />
  <meta property="og:title" content="{base} to {dest} — {verdict} | RateRank" />
  <meta property="og:description" content="1 {base} = {spot:.4f} {dest} | {ppp_line} | {menu_math}." />
  <meta property="og:url" content="{page_url}" />
  <style>
    body {{ font-family: Inter, -apple-system, sans-serif; background: #f3f5f8; color: #0f172a; margin: 0; padding: 2rem 1rem; }}
    .card {{ max-width: 720px; margin: 0 auto; background: #fff; border: 1px solid #e2e8f0; border-radius: 16px; padding: 1.75rem; }}
    .badge {{ display: inline-block; padding: 0.25rem 0.65rem; border-radius: 999px; background: #ecfdf5; color: #065f46; font-weight: 700; font-size: 0.8rem; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 0.85rem; margin: 1.25rem 0; }}
    .box {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px; padding: 0.85rem; }}
    .k {{ font-size: 0.72rem; text-transform: uppercase; color: #64748b; font-weight: 700; }}
    .v {{ font-size: 1.1rem; font-weight: 800; margin-top: 0.2rem; }}
    .cta {{ display: inline-block; margin-top: 1rem; background: #0f172a; color: #fff; text-decoration: none; padding: 0.65rem 1.1rem; border-radius: 10px; font-weight: 700; }}
  </style>
</head>
<body>
  <main class="card">
    <span class="badge">{verdict}</span>
    <h1>{base} to {dest} ({NAMES.get(base, base)} &rarr; {NAMES.get(dest, dest)})</h1>
    <p>Updated {today} using indicative end-of-day reference rates (Frankfurter API v2) and Big Mac PPP (&copy; The Economist, CC BY 4.0).</p>
    <div class="grid">
      <div class="box"><div class="k">Spot Reference</div><div class="v">1 {base} = {spot:.4f} {dest}</div></div>
      <div class="box"><div class="k">Reciprocal</div><div class="v">1 {dest} = {recip:.4f} {base}</div></div>
      <div class="box"><div class="k">FX Score / Trend</div><div class="v">{score:.2f} &middot; {trend}</div></div>
      <div class="box"><div class="k">Purchasing Power</div><div class="v">{ppp_line}</div></div>
    </div>
    <p><strong>Travel Menu Math:</strong> {menu_math}.</p>
    <a class="cta" href="/?base={base}&dest={dest}">Open Full Converter &amp; Inspector &rarr;</a>
  </main>
</body>
</html>
"""
        (out_dir / "index.html").write_text(html, encoding="utf-8")

    # Write sitemap.xml
    urls_xml = "\n".join(
        f"  <url><loc>{u}</loc><lastmod>{today}</lastmod><changefreq>daily</changefreq></url>"
        for u in sitemap_urls
    )
    (PUBLIC_DIR / "sitemap.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls_xml}\n</urlset>\n',
        encoding="utf-8",
    )

    # Write robots.txt
    (PUBLIC_DIR / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n",
        encoding="utf-8",
    )
    print(f"Generated {len(sitemap_urls) - 1} corridor pages, sitemap.xml, and robots.txt.")


if __name__ == "__main__":
    main()
