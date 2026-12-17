# agripulse-agentic-ai
Zero-cost Multi-Agent Agri-Intelligence platform built with Python, FastAPI, Google ADK, Supabase (pgvector), and Gemini Vision for Maharashtra farmers &amp; merchants.

# 🌾 AgriPulse AI — Grounded Multi-Agent Agricultural Intelligence Platform

[![Python](https://shields.io)](https://python.org)
[![FastAPI](https://shields.io)](https://tiangolo.com)
[![Google ADK](https://shields.io)](https://github.io)
[![Supabase](https://shields.io)](https://supabase.com)
[![License](https://shields.io)](LICENSE)

**AgriPulse AI** is a zero-cost, two-sided (**Farmer + Merchant**) agricultural decision-support platform designed for Maharashtra farmers. Built using **Python, FastAPI, Google ADK, Supabase (`pgvector`), and Gemini Multimodal APIs**, it closes the critical gap between plot-level agronomy, organic-first crop protection, and real-time APMC mandi supply-demand forecasting.

---

## 🎯 Real-World Market Gaps Solved

1. **Context-Aware Soil & Land History Onboarding:** Unlike generic advisory apps, AgriPulse captures soil snapshots alongside critical land history—such as freshly leveled plots or excavated farm-pond subsoil (*शेततळे/तलावातील माती*)—preventing wasted spending on chemical fertilizers when biological soil activation is needed first.
2. **Strict "Organic-First" Grounded Crop Doctor:** Backed by RAG (`pgvector`) over **MPKV Rahuri** and **ICAR** guidelines, the AI prioritizes low-cost cultural and bio-organic remedies (*Jeevamrut, Dashparni Ark, Trichoderma, humic/seaweed extracts*) and checks tank-mix spray compatibility before suggesting any chemical rescue option.
3. **True "Net-in-Hand" Mandi Profit & Future Price Signals:** Compares APMC rates across local and metro markets (e.g., Vita, Sangli, Karad, Pune) after deducting transport, commission, and shrinkage, while combining **arrival tonnage trends**, **Open-Meteo weather shock alerts**, and **regional sowing/seed demand** to flag upcoming price crashes or spikes.
4. **Farmer–Merchant Pre-Harvest Sync:** Allows farmers to list maturing crops 5–7 days before harvest so local traders and B2B buyers can place direct bids, reducing distress selling.

---

## 🏗️ Zero-Cost Production Architecture

| Layer | Technology | Hosting / Tier |
| :--- | :--- | :--- |
| **Backend & AI Agents** | Python 3.11, FastAPI, Google ADK, Async I/O | Hugging Face Spaces (Docker Free Tier) |
| **Database & Vector RAG** | PostgreSQL + `pgvector` + Storage + OTP Auth | Supabase Free Tier (`ap-south-1` Mumbai) |
| **Multimodal LLM & Embeddings** | Gemini 2.5 Flash & `text-embedding-004` | Google AI Studio Free Tier |
| **Automated Daily ETL** | Python, Pandas, HTTPX, Agmarknet API, Open-Meteo | GitHub Actions Scheduled Cron (`06:30 IST`) |
| **Frontend PWA** | React / Next.js (Marathi + English + Voice Input) | Vercel / Cloudflare Pages Free Tier |

---

## 🚀 Quickstart Guide

### 1. Clone & Install Dependencies
```bash
git clone https://github.com<your-username>/agripulse-agentic-ai.git
cd agripulse-agentic-ai
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure Environment Variables
Copy `.env.example` to `.env` and add your free API keys:
```env
SUPABASE_URL=https://supabase.co
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key
DATA_GOV_API_KEY=your-agmarknet-api-key
GEMINI_API_KEY=your-google-ai-studio-key
```

### 3. Initialize Supabase Database
Run `sql/01_schema.sql` followed by `sql/02_seed_crops.sql` inside your Supabase SQL Editor.

### 4. Run Daily Mandi & Weather ETL
```bash
python app/etl/fetch_daily_data.py
```

### 5. Start the FastAPI + Google ADK Server
```bash
uvicorn app.main:app --reload --port 7860
```
Open `http://localhost:7860/docs` to test the interactive Swagger API documentation.

---

## 📄 License
Distributed under the **Apache License 2.0**. See `LICENSE` for more information.
