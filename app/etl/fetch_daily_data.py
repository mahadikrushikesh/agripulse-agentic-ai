import os
import asyncio
from datetime import datetime, date, timedelta
import httpx
import pandas as pd
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
DATA_GOV_API_KEY = os.getenv("DATA_GOV_API_KEY")
AGMARKNET_RESOURCE_ID = "9ef84268-d588-465a-a308-a864a61bc6a9"

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

# Mapping Agmarknet commodity names to our internal crop_code
COMMODITY_MAP = {
    "Coriander(Leaves)": "KOTHIMBIR",
    "Methi(Leaves)": "METHI",
    "Cabbage": "CABBAGE",
    "Bhindi(Ladies Finger)": "BHENDI",
    "French Beans (Frasbean)": "GHEVDA",
    "Onion": "ONION",
    "Green Chilli": "CHILLI",
}

# Target Maharashtra Mandis + Estimated Transport Cost/Quintal from Gardi (Khanapur, Sangli)
TARGET_MARKETS = {
    "Vita": {"district": "Sangli", "transport_inr_qtl": 80},
    "Sangli": {"district": "Sangli", "transport_inr_qtl": 140},
    "Karad": {"district": "Satara", "transport_inr_qtl": 120},
    "Pune": {"district": "Pune", "transport_inr_qtl": 320},
    "Mumbai": {"district": "Mumbai", "transport_inr_qtl": 450},
}

# Key Growing Belts to monitor for Weather Shocks (if rain/heat hits Nashik/Pune, Sangli prices rise)
MONITORED_BELTS = [
    {"taluka": "Khanapur (Gardi)", "district": "Sangli", "lat": 17.27, "lon": 74.53},
    {"taluka": "Kadegaon", "district": "Sangli", "lat": 17.30, "lon": 74.33},
    {"taluka": "Karad", "district": "Satara", "lat": 17.28, "lon": 74.18},
    {"taluka": "Junnar", "district": "Pune", "lat": 19.20, "lon": 73.87},
    {"taluka": "Niphad", "district": "Nashik", "lat": 20.07, "lon": 74.10},
]


async def fetch_agmarknet_maharashtra() -> list[dict]:
    """Fetches daily APMC mandi prices & arrival tonnage from data.gov.in."""
    if not DATA_GOV_API_KEY:
        print("DATA_GOV_API_KEY missing — skipping live Agmarknet fetch.")
        return []

    url = f"https://api.data.gov.in/resource/{AGMARKNET_RESOURCE_ID}"
    params = {
        "api-key": DATA_GOV_API_KEY,
        "format": "json",
        "limit": 1000,
        "filters[state]": "Maharashtra",
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        records = resp.json().get("records", [])

    cleaned_rows = []
    for r in records:
        commodity_raw = r.get("commodity", "")
        market_raw = r.get("market", "")

        crop_code = COMMODITY_MAP.get(commodity_raw)
        matched_market = next(
            (m for m in TARGET_MARKETS if m.lower() in market_raw.lower()), None
        )

        if not crop_code or not matched_market:
            continue

        try:
            arrival_dt = datetime.strptime(r["arrival_date"], "%d/%m/%Y").strftime("%Y-%m-%d")
            modal_price = float(r.get("modal_price", 0))
            min_price = float(r.get("min_price", 0))
            max_price = float(r.get("max_price", 0))
            arrivals = float(r.get("arrivals_in_qtl", 0)) / 10.0  # Convert Quintals -> Tonnes
        except (ValueError, KeyError):
            continue

        cleaned_rows.append({
            "state": "Maharashtra",
            "district": TARGET_MARKETS[matched_market]["district"],
            "market_name": matched_market,
            "crop_code": crop_code,
            "price_date": arrival_dt,
            "min_price_quintal": min_price,
            "max_price_quintal": max_price,
            "modal_price_quintal": modal_price,
            "arrival_tonnes": round(arrivals, 2),
            "transport_cost_per_quintal": TARGET_MARKETS[matched_market]["transport_inr_qtl"],
        })

    return cleaned_rows


async def fetch_open_meteo_weather() -> list[dict]:
    """Fetches 7-day forecast + weather shock flags (unseasonal rain/heat/high humidity) via Open-Meteo."""
    weather_rows = []
    async with httpx.AsyncClient(timeout=20.0) as client:
        for belt in MONITORED_BELTS:
            url = "https://open-meteo.com"
            params = {
                "latitude": belt["lat"],
                "longitude": belt["lon"],
                "daily": [
                    "temperature_2m_max",
                    "temperature_2m_min",
                    "precipitation_sum",
                    "wind_speed_10m_max",
                    "relative_humidity_2m_mean",
                ],
                "timezone": "Asia/Kolkata",
                "forecast_days": 7,
            }
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            daily = resp.json().get("daily", {})

            dates = daily.get("time", [])
            for i, dt_str in enumerate(dates):
                rain = daily["precipitation_sum"][i] or 0.0
                t_max = daily["temperature_2m_max"][i] or 0.0
                humidity = daily["relative_humidity_2m_mean"][i] or 0.0
                wind = daily["wind_speed_10m_max"][i] or 0.0

                # Flag weather shocks that damage leafy/vegetable supply & trigger price spikes
                is_shock = (rain >= 15.0) or (t_max >= 39.0) or (humidity >= 85.0 and rain >= 5.0)

                weather_rows.append({
                    "taluka": belt["taluka"],
                    "district": belt["district"],
                    "forecast_date": dt_str,
                    "temp_min_c": daily["temperature_2m_min"][i],
                    "temp_max_c": t_max,
                    "humidity_pct": humidity,
                    "rainfall_mm": rain,
                    "wind_speed_kmh": wind,
                    "weather_shock_flag": is_shock,
                })

    return weather_rows


def analyze_net_mandi_opportunity(crop_code: str, harvest_quintals: float = 10.0) -> pd.DataFrame:
    """Compares Net-in-Hand Profit across Vita, Sangli, Karad, and Pune after transport & 7% mandi fees."""
    res = (
        supabase.table("mandi_market_data")
        .select("*")
        .eq("crop_code", crop_code)
        .order("price_date", desc=True)
        .limit(50)
        .execute()
    )
    if not res.data:
        return pd.DataFrame()

    df = pd.DataFrame(res.data)
    latest_per_market = df.sort_values("price_date").groupby("market_name", as_index=False).last()

    # Deduct 7% mandi commission/hamali + transport per quintal
    latest_per_market["net_rate_per_qtl"] = (
        latest_per_market["modal_price_quintal"] * 0.93
        - latest_per_market["transport_cost_per_quintal"]
    )
    latest_per_market["net_rate_per_kg"] = (latest_per_market["net_rate_per_qtl"] / 100.0).round(2)
    latest_per_market["est_total_payout_inr"] = (
        latest_per_market["net_rate_per_qtl"] * harvest_quintals
    ).round(0)

    return latest_per_market[
        ["market_name", "price_date", "modal_price_quintal", "arrival_tonnes", "net_rate_per_kg", "est_total_payout_inr"]
    ].sort_values("net_rate_per_kg", ascending=False)


async def run_daily_etl():
    print(f"[{datetime.now().isoformat()}] Starting Daily Agri ETL...")

    mandi_rows = await fetch_agmarknet_maharashtra()
    if mandi_rows:
        supabase.table("mandi_market_data").upsert(
            mandi_rows, on_conflict="market_name,crop_code,price_date"
        ).execute()
        print(f"Upserted {len(mandi_rows)} mandi price records.")

    weather_rows = await fetch_open_meteo_weather()
    if weather_rows:
        supabase.table("weather_signals").upsert(
            weather_rows, on_conflict="taluka,forecast_date"
        ).execute()
        print(f"Upserted {len(weather_rows)} weather forecast records.")

    # Quick check on Kothimbir net realization across mandis
    summary = analyze_net_mandi_opportunity("KOTHIMBIR", harvest_quintals=5.0)
    if not summary.empty:
        print("\n--- Net-in-Hand Mandi Comparison (Kothimbir) ---")
        print(summary.to_string(index=False))


if __name__ == "__main__":
    asyncio.run(run_daily_etl())
