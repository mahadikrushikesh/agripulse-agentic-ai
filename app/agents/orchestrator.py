import os
import json
from datetime import date, datetime
from typing import Optional
from dotenv import load_dotenv
from supabase import create_client, Client
from google import genai
from google.genai import types
from google.adk.agents import Agent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService

from app.core.prompts import AGRONOMY_SYSTEM_PROMPT, SOIL_VISION_PROMPT

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
genai_client = genai.Client(api_key=GEMINI_API_KEY)


# --- AGENT TOOLS (Connected to Supabase) ---

def get_plot_and_crop_context(cycle_id: str) -> str:
    """Fetches exact plot soil type, land history (e.g., pond-filled soil), irrigation, and crop age in days."""
    res = (
        supabase.table("crop_cycles")
        .select("*, farm_plots(*), crop_master(*)")
        .eq("id", cycle_id)
        .single()
        .execute()
    )
    if not res.data:
        return json.dumps({"error": "Crop cycle not found"})

    cycle = res.data
    sowing_dt = datetime.strptime(cycle["sowing_date"], "%Y-%m-%d").date()
    crop_age_days = (date.today() - sowing_dt).days

    return json.dumps({
        "crop_name_mr": cycle["crop_master"]["name_mr"],
        "crop_code": cycle["crop_code"],
        "crop_age_days": crop_age_days,
        "seed_variety": cycle["seed_brand_variety"],
        "previous_crop": cycle["previous_crop_code"],
        "plot_name": cycle["farm_plots"]["plot_name"],
        "area_guntha": cycle["farm_plots"]["area_guntha"],
        "soil_type": cycle["farm_plots"]["soil_type"],
        "land_history": cycle["farm_plots"]["land_history"],
        "drainage_quality": cycle["farm_plots"]["drainage_quality"],
        "irrigation_type": cycle["farm_plots"]["irrigation_type"],
        "stage_timeline": cycle["crop_master"]["stage_timeline"],
    }, ensure_ascii=False)


def search_grounded_organic_remedies(crop_code: str, issue_category: str) -> str:
    """Retrieves verified MPKV Rahuri / ICAR organic-first remedies from Supabase knowledge base."""
    query = supabase.table("agronomy_knowledge_base").select("*")
    if crop_code:
        query = query.or_(f"crop_code.eq.{crop_code},crop_code.is.null")
    if issue_category:
        query = query.eq("issue_category", issue_category.upper())

    res = query.order("remedy_tier").limit(5).execute()
    return json.dumps(res.data or [], ensure_ascii=False)


def get_net_mandi_and_weather_outlook(crop_code: str, taluka: str = "Khanapur (Gardi)") -> str:
    """Fetches latest APMC mandi prices, arrival tonnage, and 7-day weather shock flags."""
    mandi_res = (
        supabase.table("mandi_market_data")
        .select("*")
        .eq("crop_code", crop_code.upper())
        .order("price_date", desc=True)
        .limit(15)
        .execute()
    )
    weather_res = (
        supabase.table("weather_signals")
        .select("*")
        .eq("taluka", taluka)
        .gte("forecast_date", date.today().isoformat())
        .order("forecast_date")
        .limit(7)
        .execute()
    )

    markets = []
    seen = set()
    for row in (mandi_res.data or []):
        m = row["market_name"]
        if m not in seen:
            seen.add(m)
            net_qtl = (float(row["modal_price_quintal"]) * 0.93) - float(row["transport_cost_per_quintal"])
            markets.append({
                "market": m,
                "date": row["price_date"],
                "gross_modal_qtl": row["modal_price_quintal"],
                "arrival_tonnes": row["arrival_tonnes"],
                "net_in_hand_per_kg_inr": round(net_qtl / 100.0, 2),
            })

    return json.dumps({
        "crop_code": crop_code.upper(),
        "net_mandi_comparison": sorted(markets, key=lambda x: x["net_in_hand_per_kg_inr"], reverse=True),
        "upcoming_7day_weather": weather_res.data or [],
    }, ensure_ascii=False)


def log_voice_activity_to_db(
    cycle_id: str,
    activity_type: str,
    raw_transcript_mr: str,
    inputs_used: str,
    cost_inr: float = 0.0,
    revenue_inr: float = 0.0,
) -> str:
    """Logs a farmer's spoken Marathi farm activity, spray, expense, or harvest revenue into Supabase."""
    payload = {
        "cycle_id": cycle_id,
        "activity_date": date.today().isoformat(),
        "activity_type": activity_type.upper(),
        "raw_voice_transcript_mr": raw_transcript_mr,
        "structured_details": {"inputs": inputs_used},
        "cost_inr": cost_inr,
        "revenue_inr": revenue_inr,
    }
    res = supabase.table("activity_logs").insert(payload).execute()
    return json.dumps({"status": "SAVED", "record": res.data}, ensure_ascii=False)


# --- GOOGLE ADK SPECIALIZED SUB-AGENTS & ROOT ORCHESTRATOR ---

crop_doctor_agent = Agent(
    name="CropDoctorAgent",
    model=GEMINI_MODEL,
    description="Handles crop stage guidance, organic-first disease/nutrient-burn diagnosis, and tank-mix compatibility checks.",
    instruction=AGRONOMY_SYSTEM_PROMPT,
    tools=[get_plot_and_crop_context, search_grounded_organic_remedies],
)

market_weather_agent = Agent(
    name="MarketWeatherAgent",
    model=GEMINI_MODEL,
    description="Analyzes APMC mandi net-in-hand profit across Vita, Sangli, Karad, Pune and 7-day weather shock risks.",
    instruction=AGRONOMY_SYSTEM_PROMPT,
    tools=[get_net_mandi_and_weather_outlook],
)

ledger_agent = Agent(
    name="VoiceLedgerAgent",
    model=GEMINI_MODEL,
    description="Parses Marathi farmer voice/text notes about sprays, irrigation, costs, or harvest sales and saves them to the database.",
    instruction=AGRONOMY_SYSTEM_PROMPT,
    tools=[log_voice_activity_to_db],
)

root_orchestrator = Agent(
    name="AgriPulseOrchestrator",
    model=GEMINI_MODEL,
    description="Coordinates Crop Doctor, Market/Weather Intelligence, and Marathi Voice Ledger agents for farmers.",
    instruction=(
        "Route the farmer's request to the right specialist agent: "
        "CropDoctorAgent for crop health, soil, spray compatibility, or stage advice; "
        "MarketWeatherAgent for mandi rates, net profit, or weather forecasts; "
        "VoiceLedgerAgent when the farmer wants to record an expense, spray, or sale."
    ),
    sub_agents=[crop_doctor_agent, market_weather_agent, ledger_agent],
)

session_service = InMemorySessionService()
adk_runner = Runner(
    agent=root_orchestrator,
    app_name="agripulse_ai",
    session_service=session_service,
)


async def run_agent_query(user_id: str, session_id: str, message: str) -> str:
    """Executes a multi-agent turn via Google ADK Runner."""
    session = await session_service.get_session(
        app_name="agripulse_ai", user_id=user_id, session_id=session_id
    )
    if not session:
        await session_service.create_session(
            app_name="agripulse_ai", user_id=user_id, session_id=session_id
        )

    user_content = types.Content(role="user", parts=[types.Part.from_text(text=message)])
    final_response = ""

    async for event in adk_runner.run_async(
        user_id=user_id, session_id=session_id, new_message=user_content
    ):
        if event.is_final_response() and event.content and event.content.parts:
            final_response = event.content.parts[0].text

    return final_response


async def analyze_soil_or_leaf_image(
    image_bytes: bytes, mime_type: str, mode: str, context_note: str
) -> str:
    """Multimodal Gemini Vision analysis for Soil Camera Onboarding or Leaf Disease Diagnosis."""
    base_prompt = SOIL_VISION_PROMPT if mode == "SOIL" else AGRONOMY_SYSTEM_PROMPT
    full_prompt = f"{base_prompt}\n\nFarmer Plot & Crop Context:\n{context_note}"

    response = genai_client.models.generate_content(
        model=GEMINI_MODEL,
        contents=[
            types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
            full_prompt,
        ],
    )
    return response.text
