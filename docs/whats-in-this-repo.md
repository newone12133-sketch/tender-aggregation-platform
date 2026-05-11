# What's in this repo

This is a curated subset of the GovClean codebase, selected to demonstrate backend engineering without exposing proprietary business logic or secrets.

## Included

- **Filtering engine** (`backend/core/filtering.py`) — Builds dynamic Supabase queries from user-facing filter parameters. Handles province, category, value range, deadline, keyword, and saved-tender filters.

- **Tender scraper** (`backend/scrapers/tender_scraper.py`) — One of 15+ scrapers in the full system. Shows the pattern: fetch → parse → normalize → upsert.

- **Pricing engine** (`backend/services/pricing_engine.py`) — Calculates competitive bids using Ontario ESA (Employment Standards Act) rates, regional cost adjustments, and margin targets.

- **Match scoring** (`backend/services/match_scoring.py`) — Scores how well a tender matches a company's capabilities. Factors: service overlap, geographic proximity, contract size fit, certification match, historical win rate.

- **Proposal generator** (`backend/services/proposal_generator.py`) — Orchestrates AI-powered RFP response generation. Prompt templates have been redacted.

- **Tenders API** (`backend/routers/tenders.py`) — FastAPI router showing auth, pagination, filtering, and CRUD patterns.

- **Schema** (`supabase/migrations/001_initial_schema.sql`) — The initial database schema. Shows table design, RLS policies, and indexing strategy.

## Not included

- Frontend (Next.js 14 / React)
- Authentication system (Clerk integration)
- Stripe billing integration
- Email alert service
- 14 other scrapers
- Admin tools
- Deployment configuration
