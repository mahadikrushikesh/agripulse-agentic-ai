import os
import traceback
from fastapi import Request, FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Optional

from app.agents.orchestrator import (
    run_agent_query,
    analyze_soil_or_leaf_image,
    supabase,
)
from app.etl.fetch_daily_data import analyze_net_mandi_opportunity


app = FastAPI(
    title="AgriPulse AI — Grounded Multi-Agent Agri-Tech API",
    description="Zero-cost FastAPI + Google ADK + Supabase backend for Maharashtra Farmers & Merchants",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    tb = traceback.format_exc()
    print(f"ERROR on {request.url.path}:\n{tb}")
    return JSONResponse(
        status_code=500,
        content={
            "error": str(exc),
            "type": type(exc).__name__,
            "path": request.url.path,
            "traceback": tb.splitlines()[-5:],
        },
    )


class AgentChatRequest(BaseModel):
    user_id: str
    session_id: str
    cycle_id: Optional[str] = None
    message: str


class HarvestListingCreate(BaseModel):
    farmer_id: str
    cycle_id: str
    crop_code: str
    taluka: str
    expected_harvest_date: str
    estimated_quantity_kg: float
    quality_grade: str = "A"
    expected_min_rate_kg: float


@app.get("/")
def root():
    return {
        "service": "AgriPulse AI",
        "status": "live",
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health")
def health_check():
    return {"status": "healthy", "service": "AgriPulse Agentic AI"}


@app.post("/api/v1/agent/ask")
async def ask_agripulse_agent(req: AgentChatRequest):
    """Main Marathi/English conversational endpoint for Crop Doctor, Mandi Forecast & Voice Ledger."""
    prompt_with_context = req.message
    if req.cycle_id:
        prompt_with_context = f"[Active crop cycle_id: {req.cycle_id}]\n{req.message}"

    reply = await run_agent_query(req.user_id, req.session_id, prompt_with_context)
    return {"reply": reply}


@app.post("/api/v1/vision/analyze")
async def analyze_camera_snapshot(
    file: UploadFile = File(...),
    mode: str = Form("LEAF"),                 # 'SOIL' during onboarding or 'LEAF' for Crop Doctor
    land_history: str = Form("NATURAL_TOPSOIL"),
    soil_type: str = Form("MURMAD_MIXED_BLACK"),
    crop_name: str = Form(""),
    crop_age_days: int = Form(0),
):
    """Analyzes soil snapshots (detecting pond-filled subsoil) or leaf photos with organic-first remedies."""
    if mode.upper() not in ("SOIL", "LEAF"):
        raise HTTPException(status_code=400, detail="mode must be 'SOIL' or 'LEAF'")

    image_bytes = await file.read()
    context_note = (
        f"Mode: {mode.upper()} | Soil Type: {soil_type} | Land History: {land_history} | "
        f"Crop: {crop_name} | Crop Age: {crop_age_days} days"
    )
    analysis = await analyze_soil_or_leaf_image(
        image_bytes=image_bytes,
        mime_type=file.content_type or "image/jpeg",
        mode=mode.upper(),
        context_note=context_note,
    )
    return {"mode": mode.upper(), "analysis": analysis}


@app.get("/api/v1/mandi/history/{crop_code}")
def get_mandi_price_history(crop_code: str, market_name: Optional[str] = None, days: int = 90):
    """Returns Day/Month/Year historical prices & arrival volumes for visual charts."""
    query = (
        supabase.table("mandi_market_data")
        .select("*")
        .eq("crop_code", crop_code.upper())
        .order("price_date", desc=False)
        .limit(days * 5)
    )
    if market_name:
        query = query.eq("market_name", market_name)

    res = query.execute()
    net_summary = analyze_net_mandi_opportunity(crop_code.upper())
    return {
        "crop_code": crop_code.upper(),
        "historical_series": res.data or [],
        "net_in_hand_comparison": net_summary.to_dict(orient="records") if not net_summary.empty else [],
    }


@app.post("/api/v1/market/listings")
def create_pre_harvest_listing(listing: HarvestListingCreate):
    """Allows farmers to broadcast upcoming harvest supply to nearby merchants."""
    res = supabase.table("harvest_listings").insert(listing.model_dump()).execute()
    return {"status": "LISTED", "data": res.data}


@app.get("/api/v1/market/listings/{taluka}")
def get_taluka_harvest_feed(taluka: str):
    """Merchant Mode endpoint: shows all open pre-harvest crop supply in a taluka."""
    res = (
        supabase.table("harvest_listings")
        .select("*, user_profiles(full_name, phone_number, village)")
        .eq("taluka", taluka)
        .eq("status", "OPEN")
        .order("expected_harvest_date")
        .execute()
    )
    return {"taluka": taluka, "open_listings": res.data or []}
