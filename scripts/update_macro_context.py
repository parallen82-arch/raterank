import json
import urllib.request
from pathlib import Path

CONTEXT_PATH = Path("public/data/context.json")

# World Bank v2 API (free, no API key)
# FP.CPI.TOTL.ZG = Inflation, consumer prices (annual %)
# PA.NUS.PRVT.PP = PPP conversion factor, private consumption (LCU per international $)
WB_INDICATORS = {
    "cpi_yoy_pct": "FP.CPI.TOTL.ZG",
    "wb_ppp_factor": "PA.NUS.PRVT.PP",
}

# Primary ISO-3 country mapping for FX currency rows so the main table & Inspector show CPI/PPP
CURRENCY_TO_ISO3 = {
    "AUD": "AUS",
    "BRL": "BRA",
    "CAD": "CAN",
    "CHF": "CHE",
    "CNY": "CHN",
    "CZK": "CZE",
    "DKK": "DNK",
    "EUR": "DEU",
    "GBP": "GBR",
    "HKD": "HKG",
    "HUF": "HUN",
    "IDR": "IDN",
    "ILS": "ISR",
    "INR": "IND",
    "JPY": "JPN",
    "KRW": "KOR",
    "MXN": "MEX",
    "NOK": "NOR",
    "NZD": "NZL",
    "PLN": "POL",
    "SEK": "SWE",
    "SGD": "SGP",
    "THB": "THA",
    "TRY": "TUR",
    "USD": "USA",
    "ZAR": "ZAF",
}

# ISO-2 -> ISO-3 mapping for Eurozone countries in Eurostat HICP
EUROSTAT_TO_ISO3 = {
    "AT": "AUT", "BE": "BEL", "HR": "HRV", "CY": "CYP", "EE": "EST",
    "FI": "FIN", "FR": "FRA", "DE": "DEU", "EL": "GRC", "IE": "IRL",
    "IT": "ITA", "LV": "LVA", "LT": "LTU", "LU": "LUX", "MT": "MLT",
    "NL": "NLD", "PT": "PRT", "SK": "SVK", "SI": "SVN", "ES": "ESP",
}

# Eurostat HICP Annual Rate of Change (prc_hicp_manr)
EUROSTAT_COICOP = {
    "eu_hicp_all_yoy": "CP00",
    "eu_hicp_food_yoy": "CP01",
    "eu_hicp_housing_yoy": "CP04",
}


def fetch_json(url: str, timeout: int = 20):
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "RateRank-MacroUpdater/1.2"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_world_bank_indicator(indicator_code: str):
    url = (
        f"https://api.worldbank.org/v2/country/all/indicator/{indicator_code}"
        f"?format=json&per_page=1000&mrv=3"
    )
    payload = fetch_json(url)
    if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
        return {}

    latest = {}
    for row in payload[1]:
        if not isinstance(row, dict):
            continue
        iso3 = (row.get("countryiso3code") or "").strip().upper()
        val = row.get("value")
        year = row.get("date")
        if not iso3 or val is None or not year:
            continue
        try:
            num_val = round(float(val), 2)
        except (TypeError, ValueError):
            continue
        if iso3 not in latest or str(year) > str(latest[iso3][1]):
            latest[iso3] = (num_val, str(year))
    return latest


def fetch_eurostat_hicp(coicop_code: str):
    geos = "&".join(f"geo={g}" for g in EUROSTAT_TO_ISO3.keys())
    url = (
        "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_manr"
        f"?format=JSON&lang=EN&unit=RCH_A&coicop={coicop_code}&lastTimePeriod=2&{geos}"
    )
    data = fetch_json(url)
    if not isinstance(data, dict):
        return {}

    dims = data.get("dimension", {})
    geo_idx_map = dims.get("geo", {}).get("category", {}).get("index", {})
    time_idx_map = dims.get("time", {}).get("category", {}).get("index", {})
    values = data.get("value", {})

    if not geo_idx_map or not time_idx_map or not values:
        return {}

    sorted_times = sorted(time_idx_map.items(), key=lambda kv: kv[0], reverse=True)
    n_times = len(time_idx_map)

    out = {}
    for geo_code, g_pos in geo_idx_map.items():
        iso3 = EUROSTAT_TO_ISO3.get(geo_code)
        if not iso3:
            continue
        for t_label, t_pos in sorted_times:
            flat_key = str(g_pos * n_times + t_pos)
            raw_val = values.get(flat_key)
            if raw_val is None:
                continue
            try:
                out[iso3] = (round(float(raw_val), 1), str(t_label))
                break
            except (TypeError, ValueError):
                continue
    return out


def load_existing_context() -> dict:
    if not CONTEXT_PATH.exists():
        return {"currencies": {}, "countries": {}, "partners": []}
    try:
        loaded = json.loads(CONTEXT_PATH.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            return {"currencies": {}, "countries": {}, "partners": []}
        loaded.setdefault("currencies", {})
        loaded.setdefault("countries", {})
        loaded.setdefault("partners", [])
        return loaded
    except Exception as exc:
        print(f"Warning: could not parse existing context.json ({exc}); starting from safe skeleton.")
        return {"currencies": {}, "countries": {}, "partners": []}


def sync_currencies_from_countries(ctx: dict):
    countries = ctx.get("countries", {})
    currencies = ctx.setdefault("currencies", {})
    fields = [
        "cpi_yoy_pct", "cpi_yoy_pct_year",
        "wb_ppp_factor", "wb_ppp_factor_year",
        "eu_hicp_all_yoy", "eu_hicp_all_yoy_period",
        "eu_hicp_food_yoy", "eu_hicp_food_yoy_period",
        "eu_hicp_housing_yoy", "eu_hicp_housing_yoy_period",
    ]
    for ccy, iso3 in CURRENCY_TO_ISO3.items():
        c_entry = countries.get(iso3)
        if not isinstance(c_entry, dict):
            continue
        ccy_entry = currencies.setdefault(ccy, {})
        for field in fields:
            if field in c_entry:
                ccy_entry[field] = c_entry[field]


def main():
    ctx = load_existing_context()
    countries = ctx["countries"]

    wb_updated = 0
    for field_name, code in WB_INDICATORS.items():
        try:
            results = fetch_world_bank_indicator(code)
            if not results:
                print(f"Info: World Bank {code} returned no rows; preserving existing values.")
                continue
            for iso3, (val, year) in results.items():
                entry = countries.setdefault(iso3, {})
                entry[field_name] = val
                entry[f"{field_name}_year"] = year
                wb_updated += 1
        except Exception as exc:
            print(f"Warning: World Bank {code} failed ({exc}); preserving existing values.")

    eu_updated = 0
    for field_name, coicop in EUROSTAT_COICOP.items():
        try:
            results = fetch_eurostat_hicp(coicop)
            if not results:
                print(f"Info: Eurostat {coicop} returned no rows; preserving existing values.")
                continue
            for iso3, (val, period) in results.items():
                entry = countries.setdefault(iso3, {})
                entry[field_name] = val
                entry[f"{field_name}_period"] = period
                eu_updated += 1
        except Exception as exc:
            print(f"Warning: Eurostat {coicop} failed ({exc}); preserving existing values.")

    sync_currencies_from_countries(ctx)
    ctx["macro_sources"] = "World Bank WDI (annual) & Eurostat HICP (monthly, EU countries)"

    if wb_updated > 0 or eu_updated > 0 or not CONTEXT_PATH.exists():
        CONTEXT_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = CONTEXT_PATH.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(ctx, indent=2, sort_keys=False), encoding="utf-8")
        tmp_path.replace(CONTEXT_PATH)

    print(
        f"Macro update complete: {wb_updated} World Bank country updates, "
        f"{eu_updated} Eurostat HICP country updates."
    )


if __name__ == "__main__":
    main()
