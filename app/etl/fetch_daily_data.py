import os
import asyncio
from datetime import datetime
import httpx
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
DATA_GOV_API_KEY = os.getenv("DATA_GOV_API_KEY")
AGMARKNET_RESOURCE_ID = "9ef84268-d588-465a-a308-a864a61bc6a9"

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AgriPulseETL/1.0",
    "Accept": "application/json",
}

AGMARKNET_HOST = "api.data.gov.in"
AGMARKNET_PATH = "/resource/9ef84268-d588-465a-a308-a864a43d0070"
AGMARKNET_RESOURCE_URL = f"https://{AGMARKNET_HOST}{AGMARKNET_PATH}"

OPEN_METEO_HOST = "api.open-meteo.com"
OPEN_METEO_PATH = "/v1/forecast"
OPEN_METEO_FORECAST_URL = f"https://{OPEN_METEO_HOST}{OPEN_METEO_PATH}"

COMMODITY_MAP = {
    "Coriander(Leaves)": "KOTHIMBIR",
    "Methi(Leaves)": "METHI",
    "Cabbage": "CABBAGE",
    "Bhindi(Ladies Finger)": "BHENDI",
    "French Beans (Frasbean)": "GHEVDA",
    "Onion": "ONION",
    "Green Chilli": "CHILLI",
}

TARGET_MARKETS = {
    "Vita": {"district": "Sangli", "transport_inr_qtl": 80},
    "Sangli": {"district": "Sangli", "transport_inr_qtl": 140},
    "Karad": {"district": "Satara", "transport_inr_qtl": 120},
    "Pune": {"district": "Pune", "transport_inr_qtl": 320},
    "Mumbai": {"district": "Mumbai", "transport_inr_qtl": 450},
}

MONITORED_BELTS = [
    {"taluka": "Khanapur (Gardi)", "district": "Sangli", "lat": 17.27, "lon": 74.53},
    {"taluka": "Kadegaon", "district": "Sangli", "lat": 17.30, "lon": 74.33},
    {"taluka": "Karad", "district": "Satara", "lat": 17.28, "lon": 74.18},
    {"taluka": "Junnar", "district": "Pune", "lat": 19.20, "lon": 73.87},
    {"taluka": "Niphad", "district": "Nashik", "lat": 20.07, "lon": 74.10},
]


async def fetch_agmarknet_maharashtra() -> list[dict]:
    """Fetches daily APMC mandi prices & arrival tonnage from api.data.gov.in."""
    if not DATA_GOV_API_KEY:
        print("DATA_GOV_API_KEY missing — skipping live Agmarknet fetch.")
        return []

    params = {
        "api-key": DATA_GOV_API_KEY,
        "format": "json",
        "limit": 2000,
        "filters[state.keyword]": "Maharashtra",
    }

    records = []
    async with httpx.AsyncClient(timeout=60.0, headers=DEFAULT_HEADERS) as client:
        for attempt in range(1, 4):
            try:
                resp = await client.get(AGMARKNET_RESOURCE_URL, params=params)
                resp.raise_for_status()
                records = resp.json().get("records", [])
                if not records:
                    fallback_params = {**params}
                    fallback_params.pop("filters[state.keyword]", None)
                    fallback_params["filters[state]"] = "Maharashtra"
                    resp = await client.get(AGMARKNET_RESOURCE_URL, params=fallback_params)
                    resp.raise_for_status()
                    records = resp.json().get("records", [])
                break
            except (httpx.ReadTimeout, httpx.ConnectTimeout) as exc:
                print(f"Agmarknet timeout on attempt {attempt}/3 ({exc}), retrying...")
                await asyncio.sleep(3)

    print(f"Raw Maharashtra records fetched from Agmarknet: {len(records)}")

    cleaned_rows = []
    for r in records:
        commodity_raw = (r.get("commodity") or "").strip()
        market_raw = (r.get("market") or "").strip()

        crop_code = COMMODITY_MAP.get(commodity_raw)
        matched_market = next(
            (m for m in TARGET_MARKETS if m.lower() in market_raw.lower()), None
        )
        if not crop_code or not matched_market:
            continue

        try:
            raw_dt = (r.get("arrival_date") or "").strip()
            arrival_dt = (
                datetime.strptime(raw_dt, "%d/%m/%Y").strftime("%Y-%m-%d")
                if "/" in raw_dt
                else raw_dt[:10]
            )
            modal_price = float(r.get("modal_price") or 0)
            min_price = float(r.get("min_price") or 0)
            max_price = float(r.get("max_price") or 0)
            arrivals_qtl = float(r.get("arrivals_in_qtl") or 0)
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
            "arrival_tonnes": round(arrivals_qtl / 10.0, 2),
            "transport_cost_per_quintal": TARGET_MARKETS[matched_market]["transport_inr_qtl"],
        })

    deduped = {
        (row["market_name"], row["crop_code"], row["price_date"]): row
        for row in cleaned_rows
    }
    return list(deduped.values())


async def fetch_open_meteo_weather() -> list[dict]:
    """Fetches 7-day forecast + weather shock flags from https://open-meteo.com."""
    weather_rows = []
    async with httpx.AsyncClient(timeout=30.0, headers=DEFAULT_HEADERS) as client:
        for belt in MONITORED_BELTS:
            params = {
                "latitude": belt["lat"],
                "longitude": belt["lon"],
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max,relative_humidity_2m_mean",
                "timezone": "Asia/Kolkata",
                "forecast_days": 7,
            }
            resp = await client.get(OPEN_METEO_FORECAST_URL, params=params)
            resp.raise_for_status()
            daily = resp.json().get("daily", {})

            for i, dt_str in enumerate(daily.get("time", [])):
                rain = daily["precipitation_sum"][i] or 0.0
                t_max = daily["temperature_2m_max"][i] or 0.0
                humidity = daily["relative_humidity_2m_mean"][i] or 0.0
                wind = daily["wind_speed_10m_max"][i] or 0.0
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


def analyze_net_mandi_opportunity(crop_code: str, harvest_quintals: float = 10.0) -> list[dict]:
    """Pure-Python Net-in-Hand Profit calculator across Maharashtra mandis."""
    res = (
        supabase.table("mandi_market_data")
        .select("*")
        .eq("crop_code", crop_code.upper())
        .order("price_date", desc=True)
        .limit(50)
        .execute()
    )
    if not res.data:
        return []

    latest_by_market = {}
    for row in res.data:
        m = row["market_name"]
        if m not in latest_by_market:
            modal_qtl = float(row["modal_price_quintal"] or 0)
            transport_qtl = float(row["transport_cost_per_quintal"] or 0)
            net_qtl = (modal_qtl * 0.93) - transport_qtl
            latest_by_market[m] = {
                "market_name": m,
                "price_date": row["price_date"],
                "modal_price_quintal": modal_qtl,
                "arrival_tonnes": row["arrival_tonnes"],
                "net_rate_per_kg": round(net_qtl / 100.0, 2),
                "est_total_payout_inr": round(net_qtl * harvest_quintals, 0),
            }

    return sorted(latest_by_market.values(), key=lambda x: x["net_rate_per_kg"], reverse=True)


async def run_daily_etl():
    print(f"[{datetime.now().isoformat()}] Starting Daily Agri ETL...")

    mandi_rows = await fetch_agmarknet_maharashtra()
    if mandi_rows:
        supabase.table("mandi_market_data").upsert(
            mandi_rows, on_conflict="market_name,crop_code,price_date"
        ).execute()
        print(f"Upserted {len(mandi_rows)} mandi price records.")
    else:
        print("No matching mandi records returned today.")

    weather_rows = await fetch_open_meteo_weather()
    if weather_rows:
        supabase.table("weather_signals").upsert(
            weather_rows, on_conflict="taluka,forecast_date"
        ).execute()
        print(f"Upserted {len(weather_rows)} weather forecast records.")

    summary = analyze_net_mandi_opportunity("KOTHIMBIR", harvest_quintals=5.0)
    if summary:
        print("\n--- Net-in-Hand Mandi Comparison (Kothimbir) ---")
        for item in summary:
            print(item)


if __name__ == "__main__":
    asyncio.run(run_daily_etl())
