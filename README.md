# WinterCare — Intelligent Winter Relief & Donation Management Platform

> **Share Warmth. Change Lives.**  
> Built for **WeMakeDevs × AWS Winter Hacks 2026** · Powered by **Python Flask**, **Boto3**, and **AWS DynamoDB** (emulated locally via **LocalStack**).

WinterCare connects **donors**, **shelters**, and **volunteers** through transparent inventory visibility, an explainable weighted smart matching engine, a **Winter Priority Index (WPI)**, live **Open-Meteo** weather awareness, interactive **Leaflet** mapping, and **atomic DynamoDB transactions** that prevent over-allocation and duplicate claims.

> **Important Transparency Notice:** All AWS services run locally through **LocalStack** inside Docker Compose — no paid AWS account or real AWS billing is required. Fictional demonstration records are explicitly labeled **Demo Data**. All impact figures are calculated dynamically from recorded application units, never fabricated real-world outcomes.

---

## Screenshots

| Landing Page | Operations Dashboard |
|---|---|
| ![WinterCare Landing Page](screenshots/home.png) | ![WinterCare Operations Dashboard](screenshots/dashboard.png) |

| Explainable Smart Matching Console | Winter Priority Index & Live Weather |
|---|---|
| ![WinterCare Smart Matching Console](screenshots/matching.png) | ![WinterCare WPI and Live Weather](screenshots/wpi.png) |

| Interactive Relief Map | Shelter Requests Priority Queue |
|---|---|
| ![WinterCare Interactive Map](screenshots/map.png) | ![WinterCare Shelter Requests](screenshots/requests.png) |

| Donation Wizard | AWS / LocalStack Diagnostics |
|---|---|
| ![WinterCare Donation Wizard](screenshots/donate.png) | ![WinterCare AWS Status](screenshots/aws_status.png) |

| Mobile Landing Page | Mobile Dashboard |
|---|---|
| ![WinterCare Mobile Home](screenshots/mobile_home.png) | ![WinterCare Mobile Dashboard](screenshots/mobile_dashboard.png) |

---

## Architecture

```mermaid
flowchart LR
    U["Browser UI\n(Jinja2 + Chart.js + Leaflet + Lucide)"] --> F["Flask Web & API Server\n(CSRF, Validation, Security Headers)"]
    F --> M["Explainable Smart Matching\n(35/25/20/10/10 Rule-Based Engine)"]
    F --> W["Winter Priority Index (WPI)\n(0-100 Transparent Heuristic)"]
    W --> WX["Open-Meteo Free API\n(Cached 30m, Graceful Fallback)"]
    F --> B["AWS Boto3 SDK\n(Conditional Writes & Transactions)"]
    M --> B
    B --> D["LocalStack DynamoDB\n(5 PAY_PER_REQUEST Tables)"]
    D --> T1["WinterCareDonations"]
    D --> T2["WinterCareRequests"]
    D --> T3["WinterCareMatches"]
    D --> T4["WinterCareVolunteers"]
    D --> T5["WinterCareEvents"]
```

---

## Key Features

### 1. Premium Winter-Inspired SaaS UI/UX
- Responsive light & dark themes persisted in `localStorage`.
- Typography: `Plus Jakarta Sans` + `Inter` with system fallbacks and Lucide vector icons.
- Accessible focus indicators, skip-to-content link, toast notifications, empty states, and print stylesheet (`@media print`).

### 2. Advanced Donor Module (`/donate`, `/donations`, `/donations/<id>/confirm`)
- 3-step guided donation wizard with client & server validation and duplicate-submit nonce protection.
- Captures category, quantity, condition, city/area, pickup/drop-off preference, availability date, masked optional contact, and notes.
- Generates unique tracking IDs (`WC-DON-...`) and printable **non-official acknowledgments** (clearly marked *not a tax receipt*).
- Derives donation status strictly from actual match/delivery records: `Available → Partially Allocated → Fully Allocated → In Transit → Delivered`.

### 3. Enhanced Shelter Request Module (`/request`, `/requests`)
- Captures shelter name, city/area, required category, quantity, beneficiaries count, urgency (`Critical`, `High`, `Medium`, `Low`), required-by date, and notes.
- Highlights Critical and High requests prominently with fulfillment progress bars and pending quantities.
- Generates tracking IDs (`WC-REQ-...`).

### 4. Explainable Smart Matching Engine (`/matching`)
Rule-based deterministic weighted scoring (**not machine learning**):
- **Urgency:** 35%
- **Location compatibility:** 25% (exact city+area > same city > optional nearby city ≤350 km)
- **Quantity compatibility:** 20% (rewards high utilization of both donor batch and shelter demand)
- **Waiting duration:** 10%
- **Required-by date proximity:** 10%

Supports partial fulfillment, multiple donors per shelter, one donor supporting multiple shelters, deterministic tie-breaking, recommended preview before confirmation, manual pair approval, and atomic `transact_write_items` with conditional writes preventing duplicate or negative inventory.

### 5. Winter Priority Index (WPI) & Weather Intelligence (`/wpi`)
Transparent 0–100 composite score (**decision-support heuristic, not a validated humanitarian risk assessment**):

| Factor | Max Points | Basis |
|---|---|---|
| Shelter urgency | 30 | Critical=30, High=22, Medium=13, Low=5 |
| Beneficiaries affected | 20 | Linearly scaled up to 200 beneficiaries |
| Unfulfilled demand | 20 | Pending ratio (14 pts) + pending volume up to 100 (6 pts) |
| Waiting duration | 10 | Days waiting, capped at 14 days |
| Required-by proximity | 10 | Overdue/today=10, ≤2d=9, ≤5d=7, ≤10d=4.5, >10d=2 |
| Weather severity (optional) | 10 | Free Open-Meteo API min temperature forecast (30m cache) |

When Open-Meteo is unreachable, the app never invents readings: the 90 available points are normalized to 100 and the UI displays an explicit unavailable fallback state.

Tiers: **80–100 Critical** · **60–79 High** · **40–59 Moderate** · **0–39 Low**.

### 6. Operations Analytics Dashboard (`/dashboard`)
- Sidebar layout with 9 dynamic KPI cards, critical alerts, recommended next actions, and activity timeline.
- 7 interactive **Chart.js** visualizations (trends, supply vs demand, category donut, urgency distribution, delivery stages, location distribution, city fulfillment %).
- Filters by date range, city, and category; formula-safe **CSV export** (`/report.csv?type=allocations|donations|requests`); print-friendly report view.

### 7. Volunteer & Delivery Coordination (`/volunteers`, `/deliveries`)
- Volunteer registration with masked contact storage.
- Conditional DynamoDB `update_item` prevents two volunteers from claiming the same delivery task.
- Full status lifecycle with timeline: `Allocated → Assigned → Picked Up → In Transit → Delivered`.

### 8. Public Tracking, Interactive Map & AWS Diagnostics
- **`/track`**: Public tracking lookup for `WC-DON-...`, `WC-REQ-...`, and `WC-DEL-...` (public-safe fields only).
- **`/map`**: Interactive **Leaflet + OpenStreetMap** map showing reference city centroids, urgency zones, attribution, and an always-available list fallback.
- **`/aws-status`**: Live architecture diagram, DynamoDB table status & counts, latency, in-session operation metrics, and honest reporting of optional disabled services (S3, SQS, SNS).
- **`/demo-guide`**: Interactive 9-step judge evaluation checklist backed by live DB checks.

---

## DynamoDB Schema

All tables use `PAY_PER_REQUEST` billing mode and string partition keys:

| Table Name | Partition Key | Purpose |
|---|---|---|
| `WinterCareDonations` | `donation_id` | Donation inventory, remaining stock, condition, handover mode, masked contact |
| `WinterCareRequests` | `request_id` | Shelter requests, beneficiaries, urgency, deadline, pending demand |
| `WinterCareMatches` | `match_id` | Atomic allocations, weighted score, WPI snapshot, volunteer assignment, delivery timeline |
| `WinterCareVolunteers` | `volunteer_id` | Registered volunteers, operating city, vehicle, completed delivery count |
| `WinterCareEvents` | `event_id` | Operational audit log powering the dashboard activity timeline |

---

## Windows Setup & Quick Start

### Prerequisites
- Windows 10/11
- Docker Desktop (WSL2 backend)
- Python 3.10+ (tested on Python 3.12)
- A LocalStack Auth Token (saved locally in `.env`, **never commit `.env`**)

### Option A: Existing Startup Script (Recommended)
```powershell
Copy-Item .env.example .env
# Edit .env and replace replace_with_your_token with your LocalStack auth token
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

### Option B: Manual Steps
```powershell
Copy-Item .env.example .env
# Edit .env with your LocalStack auth token

docker compose up -d
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe setup_db.py
.\venv\Scripts\python.exe seed_demo.py
.\venv\Scripts\python.exe app.py
```

Open **http://127.0.0.1:5000** in your browser.

---

## Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `LOCALSTACK_AUTH_TOKEN` | Yes (Docker) | — | LocalStack token used by `docker-compose.yml` (never displayed in app) |
| `DYNAMODB_ENDPOINT` | No | `http://localhost:4566` | LocalStack DynamoDB endpoint URL |
| `AWS_REGION` | No | `ap-south-1` | Region name passed to Boto3 client |
| `FLASK_SECRET_KEY` | Recommended | random per startup | Session & CSRF signing key |
| `FLASK_DEBUG` | No | `0` | Set to `1` only for local debugging |

---

## Key HTTP & JSON Endpoints

| Method & Path | Description |
|---|---|
| `GET /` | Landing page with dynamic DB KPIs, urgent requests, categories, and city summary |
| `GET, POST /donate` | Multi-step donation form with CSRF & duplicate-submit nonce |
| `GET /donations` | Searchable, filterable donation history & remaining inventory |
| `GET, POST /request` | Shelter request form with beneficiaries, urgency, and deadline |
| `GET /requests` | Priority-ranked shelter requests directory |
| `GET /matching` | Explainable smart matching console & manual approval UI |
| `POST /matching/confirm` | Execute selected allocations atomically via DynamoDB transactions |
| `POST /match` | Execute all optimal compatible allocations atomically |
| `GET /wpi` | Winter Priority Index breakdown & cached Open-Meteo weather intelligence |
| `GET /dashboard` | Operations dashboard with 9 KPIs & 7 Chart.js visualizations |
| `GET, POST /volunteers` | Volunteer registration & overview |
| `GET /deliveries` | Delivery lifecycle coordination queue |
| `POST /deliveries/<id>/claim` | Atomic conditional volunteer claim |
| `POST /deliveries/<id>/status` | Forward-only conditional status update |
| `GET /track` / `/track/<id>` | Public relief tracking page |
| `GET /acknowledgment/<donation_id>` | Printable non-official donation acknowledgment |
| `GET /map` | Interactive Leaflet + OpenStreetMap relief map with list fallback |
| `GET /demo-guide` | Interactive 9-step hackathon judge walkthrough |
| `GET /aws-status` | AWS / LocalStack diagnostics page (`?format=json` for raw JSON) |
| `GET /report.csv` | Formula-safe CSV export (`?type=allocations\|donations\|requests`) |
| `GET /api/health` | Service health check JSON |
| `GET /api/dashboard-data` | Filtered dashboard analytics JSON |
| `GET /api/matches/recommend` | Rule-based recommended matches JSON |
| `GET /api/wpi` | Ranked WPI scores JSON (`?weather=1` for live Open-Meteo) |
| `GET /api/weather` | Cached Open-Meteo weather JSON |

---

## Testing

Run the automated test suite (tests validation, CSRF, smart matching, partial fulfillment, duplicate/concurrency safety, WPI, weather fallback, delivery claiming, CSV export, and all page routes):

```powershell
.\venv\Scripts\python.exe -m unittest tests/test_wintercare.py -v
```

---

## Known Limitations
- Local emulation prototype via LocalStack; not deployed to production AWS.
- No user account authentication / RBAC login flow (designed for immediate judge exploration without hardcoded passwords).
- Optional AWS services (`S3`, `SQS`, `SNS`) are currently disabled in `docker-compose.yml` so the project stays lightweight and 100% verified against the running DynamoDB emulator.
- Shelter map markers represent city reference centroids rather than real street addresses.
- WPI and Smart Matching scores are deterministic rule-based heuristics, not ML models or certified humanitarian metrics.

## Future Enhancements
- Cognito / OAuth authentication separating Donor, Shelter, Volunteer, and Admin roles.
- Enable S3 archival for generated PDF acknowledgments and SQS/SNS async notifications.
- Verified shelter onboarding and NGO audit trails.
- Persistent Docker volume mounts for LocalStack state across container restarts.
- Automated multi-city logistics routing optimization.

---

## Team & Submission
- **Team Members:** `[Add team member names and roles]`
- **GitHub Repository:** https://github.com/mohammadilyas786/WinterCare
- **YouTube Demo Video:** `[Add YouTube demo URL]`

## AI Tool Usage Disclosure
Initial prototype scaffold and documentation were assisted with ChatGPT. The comprehensive full-stack redesign, backend upgrades (weighted matching engine, WPI, Open-Meteo integration, CSRF/nonce security, volunteer/delivery coordination, Leaflet map, Chart.js dashboard), automated test suite, and updated documentation were assisted with **Google Antigravity**. Review hackathon rules and disclose all AI tools used in your submission form.
