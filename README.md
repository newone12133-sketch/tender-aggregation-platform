# GovClean

**Stack:** Next.js (App Router), FastAPI, Supabase (Postgres + Row-Level Security), Clerk org-based auth, Stripe, Anthropic Claude Sonnet 4.6, Railway for deployment, AWS EC2 for the scraper host.

---

## The interesting engineering

### 1. Coverage: 9 procurement portals, ~6,600 tenders

There is no single API for Ontario government tenders. Federal contracts come from canadabuys.canada.ca. Provincial bids live on a mix of MERX, Bonfire, Bids & Tenders, and Jaggaer instances. Each municipality picks its own. So coverage means writing and maintaining nine separate scrapers, each with its own pagination, rate limits, and HTML structure.

Current state: 9 working sources, 6,589 indexed tenders, with both canary records preserved and zero foreign-key orphans across 6 dependent tables. Estimated coverage of active Ontario cleaning tenders is around 25-35%, with a documented path to 80% via additional Bonfire orgs and the Ontario Tenders Portal once their WAF rules can be worked around.

### 2. The RFP reading agent

Each new tender goes through an AI agent twice a day on a cron. The agent runs on Claude Sonnet 4.6, reads the full PDF (80+ pages is common), and writes structured output to Postgres: mandatory requirements (with citations to page numbers), rated criteria with weights, scope description, and explicit disqualifiers. There's a three-consecutive-errors circuit breaker so a malformed PDF or an API outage can't burn through the month's budget in one afternoon. Worst case it costs about $12/month. Actual spend on a recent shipping day was $0.034.

### 3. Competitor intelligence with deduplication

Award history data comes back with inconsistent vendor names. "ABC Cleaning Services Inc.," "ABC Cleaning Services," and "A.B.C. Cleaning" are the same company. The dedup pipeline takes raw award records, normalizes vendor names, links them to canonical competitor entities, and tracks wins, average bid values, and geographic footprint per competitor. 2,761 canonical competitor profiles right now.

### 4. Tenant isolation with Clerk + RLS

Every cleaning company is its own Clerk org with a `clerk_org_id`. Every Supabase table that holds company-specific data (bids, references, proposal drafts, saved tenders) has Row-Level Security policies tied to that org id. A user can only ever read or write data scoped to their own organization, enforced at the database layer rather than in application code.

### 5. Test coverage that actually catches regressions

333 backend pytest tests across the scrapers, AI agent, dedup pipeline, and API routes. Tests run on every commit. The most useful tests are the ones that pin scraper output against a saved snapshot, so if a portal silently changes their HTML and breaks parsing, the test fails the next day instead of in production three weeks later.

---

## Current state (May 2026)

- 9 working scrapers, ~6,600 tenders indexed
- RFP reading agent live in production on a 2x-daily cron
- Competitor intelligence with 2,761 deduped profiles
- Stripe billing live at $299 / $899 CAD per month
- 3 Ontario cleaning operators in beta, using it for free
- First paid conversion is the next milestone

---

## What I'd do differently

I built scrapers first because I told myself coverage was the moat. It wasn't. The thing that gets a small cleaning operator to pull out a credit card is the AI reading a 90-page RFP in 90 seconds and telling them whether they can actually win it. I should have shipped one portal plus the AI agent end-to-end in week two, charged for it, and let paying customers tell me which scrapers to build next. I confused thorough with useful.

---

## About this repository

This is a public technical overview. The production code lives in a private repo. Anything here is high-level architecture and engineering write-up, not the working codebase. Happy to walk through the actual system on a call.

---

## Reach me

- Other pinned projects: Polymarket trading engine, InvisiMint (DTC on Shopify)
- GitHub: github.com/newone12133-sketch
