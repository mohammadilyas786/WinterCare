# WinterCare — Hackathon Submission Package

- **Team:** `[Add team member names and roles]`
- **Repository:** https://github.com/mohammadilyas786/WinterCare
- **Demo Video (< 3 min):** `[Add YouTube demo URL]`
- **Event:** WeMakeDevs × AWS Winter Hacks 2026

---

## Project Writeup

**WinterCare – Intelligent Winter Relief and Donation Management Platform** (*Share Warmth. Change Lives.*) solves critical winter donation bottlenecks: poor inventory visibility, unprioritized shelter demand, and double-allocated or stalled deliveries.

Built with **Python Flask**, **Boto3**, **AWS DynamoDB** (emulated locally via **LocalStack**), **Chart.js**, **Leaflet**, and the free **Open-Meteo API**, WinterCare delivers:
1. **Explainable Weighted Smart Matching (35/25/20/10/10):** Deterministic rule-based scoring (explicitly *not* ML) supporting partial fulfillment, multi-donor allocations, and manual approval before execution.
2. **Winter Priority Index (WPI):** Transparent 0–100 composite priority score factoring urgency, beneficiaries, pending demand, waiting duration, required-by deadline, and live cold-weather risk when reachable.
3. **Atomic Concurrency Safety:** DynamoDB `transact_write_items` and conditional `update_item` calls prevent negative inventory, duplicate allocations, and double-claimed volunteer deliveries.
4. **End-to-End Transparency:** Public tracking IDs (`WC-DON-...`, `WC-REQ-...`, `WC-DEL-...`), printable non-official acknowledgments, formula-safe CSV exports, interactive regional map, and live `/aws-status` diagnostics.

---

## Demo Video Script (Under 3 Minutes)

- **0:00–0:20 · Hook & Problem:** Introduce the team and the winter relief problem (donations miss urgent shelters due to blind allocation). Show the redesigned WinterCare landing page and dark/light theme toggle.
- **0:20–0:50 · Donor & Shelter Flow:** Submit a quick donation via the 3-step wizard (show unique tracking ID & non-official acknowledgment). Show the Shelter Requests page highlighting Critical/High urgency and WPI badges.
- **0:50–1:20 · Innovation (WPI & Weather):** Open `/wpi` to show the transparent 0–100 Winter Priority Index formula breakdown alongside live Open-Meteo city cold-weather indicators (or clean fallback).
- **1:20–1:55 · Explainable Smart Matching & Atomicity:** Open `/matching`. Highlight the rule-based weighted score bars and plain-English explanation. Approve selected matches to trigger DynamoDB `transact_write_items`, then show that re-running creates zero duplicates.
- **1:55–2:20 · Delivery Coordination & Public Tracking:** Open `/deliveries`, claim a task with a registered volunteer (conditional lock), advance status to Delivered, and look up the tracking ID on `/track`.
- **2:20–2:45 · Dashboard, Map & AWS Status:** Tour `/dashboard` (9 KPIs, 7 interactive Chart.js charts, CSV export), `/map`, and `/aws-status` (5 DynamoDB tables, session transaction counts, LocalStack notice).
- **2:45–2:55 · Closing:** Briefly state limitations (local LocalStack emulation, heuristic scores, demo data) and future roadmap.

---

## AI Tool Usage Disclosure
Initial prototype scaffold and notes were generated with ChatGPT. The full-stack redesign, upgraded matching engine, WPI, weather integration, volunteer delivery coordination, automated tests, and submission docs were developed with assistance from Google Antigravity. Update this section with any additional tools you use before submitting.

---

## Final Submission Checklist
- [ ] Add team member names and roles in `README.md` and `SUBMISSION.md`.
- [ ] Add public GitHub repository URL (verify `.env` and tokens are NOT committed).
- [ ] Capture actual screenshots of `/`, `/dashboard`, `/matching`, `/wpi`, and `/map`.
- [ ] Record and link the under-3-minute YouTube demo video.
- [ ] Verify `powershell -ExecutionPolicy Bypass -File .\start.ps1` runs cleanly on your machine.
- [ ] Verify `.\venv\Scripts\python.exe seed_demo.py` is idempotent.
- [ ] Confirm official WeMakeDevs × AWS Winter Hacks 2026 submission form rules and AI disclosure fields.
