# Tender Aggregation & Bid-Drafting Platform

**A custom-built SaaS tool delivered for an Ontario commercial cleaning contractor — automates discovery, evaluation, and initial drafting of government tender bids across 9 public procurement portals.**

> Built as a paid freelance engagement. Client name and bid data are anonymized. This repository is a sanitized technical overview; the production codebase contains client-specific logic and data and is not public. For a live walkthrough, contact me directly.

---

## The Problem

Public-sector cleaning contracts in Ontario are scattered across dozens of separate procurement portals — MERX, Bonfire (38+ separate university, college, hospital, and BPS instances), the City of Toronto, the City of Ottawa, individual school boards, and provincial agencies. Every portal has a different format, a different login flow, and a different update cadence.

For a small or mid-size cleaning contractor that wants to bid on public work, the manual process is:

1. Check 10+ portals daily for new tenders.
2. Filter out the ~95% of postings that aren't cleaning-related.
3. Read each RFP document to extract scope, deadlines, and submission requirements.
4. Track which tenders were bid on and which were won.

The client engaged me to automate steps 1–3 and provide workflow tooling for step 4.

---

## What It Does

- **Aggregates** active cleaning tenders from 9 distinct procurement sources into a single normalized database (~6,500 active tenders at any given time).
- **Filters** non-cleaning postings using a centralized classification module shared across all scrapers.
- **Surfaces** opportunities through a Next.js web app with full-text search, URL-shareable filters, keyboard shortcuts (Cmd+K), and per-user notifications.
- **Drafts** initial bid responses by cross-referencing the client's company profile against RFP documents.
- **Tracks** bid history (submitted → won/lost) with auto-history triggered on outcome events.

---

## Architecture

```
┌──────────────────┐     ┌──────────────────┐     ┌──────────────────┐
│  Next.js (App)   │────▶│  FastAPI         │────▶│  Supabase        │
│  Frontend        │     │  Backend         │     │  (Postgres)      │
│  React + Tailwind│     │  REST API        │     │                  │
└──────────────────┘     └──────────────────┘     └──────────────────┘
        │                       │                          ▲
        │                       │                          │
        ▼                       ▼                          │
┌──────────────────┐     ┌──────────────────┐              │
│  Clerk           │     │  Scraper Suite   │──────────────┘
│  (Auth)          │     │  (9 sources)     │
└──────────────────┘     └──────────────────┘
        │
        ▼
   Railway (CI/CD on git push, auto-deploy backend)
```

**Stack**

| Layer | Technology |
|---|---|
| Frontend | Next.js, React, Tailwind, SWR (caching) |
| Backend | FastAPI (Python), REST API |
| Database | Supabase / PostgreSQL |
| Auth | Clerk |
| Hosting | Railway (auto-deploy backend on push, manual deploy for frontend) |
| Scrapers | Python — `requests`, `BeautifulSoup`, `Playwright` |
| AI in workflow | LLM-assisted code generation, refactoring, and documentation throughout the build |

---

## Engineering Decisions Worth Calling Out

### 1. Centralized filtering logic

Early on, every scraper had its own copy of "is this posting actually about cleaning?" That meant 11 places to update each time a new edge case appeared (postings titled *Janitorial and Snow Removal*, ambiguous terms like *Custodial Services for Sports Facilities*, etc.).

I extracted a single `_is_cleaning()` function into `backend/core/filtering.py` and refactored all 11 scrapers to import from it. One source of truth. One place to fix bugs. New edge cases get a unit test and a one-line update — not 11.

### 2. Scraper resilience and silent-failure detection

Public procurement portals change their HTML constantly and provide no API contracts. The scrapers are written defensively:

- Each scraper logs the count of tenders it expected vs. found.
- A post-scrape job removes expired tenders so the active set stays clean.
- A separate health check flags any scraper that returns zero results when the historical baseline is non-zero.

Silent failures — the scraper "runs," returns nothing, looks fine in logs — are the worst class of bug in a system that users trust to be comprehensive. The architecture explicitly checks for them rather than assuming "no exception" means "working."

### 3. Coverage tracking and honest gaps

Not every portal is scrapeable. Biddingo and Supply Ontario sit behind WAFs (Web Application Firewalls). OPG uses SAP Ariba which requires invited-vendor authentication. Rather than pretend coverage is 100%, the system tracks:

- Known sources (currently 9, indexed)
- Known gaps (8 organizations with no public portal — Kingston, Kenora, Pembroke, Petawawa, GECDSB, ALCDSB, GRCA, HRCA — and 3 confirmed not coverable due to WAF/auth)
- Estimated coverage: ~25–35% of active Ontario cleaning tenders, with a roadmap to ~80%

The client gets an honest picture of what they're seeing, which is more valuable than a marketing claim of completeness.

### 4. Foreign-key discipline at scale

With 6,500+ tenders and constant inserts/updates across 9 sources, FK orphans were a real risk early on (a tender getting deleted while a `bids` row still pointed at it, or a scraper inserting child rows before the parent). Current verified state: zero orphans across the database. Achieved through:

- Upserts keyed on the source's canonical tender ID rather than internal IDs
- Deliberate ordering of inserts within each scraper run
- Cascading deletes only where the data model justifies them

### 5. AI-assisted development workflow

The build leaned heavily on LLM-assisted code generation, particularly for:

- Writing the initial scraper for each new source (HTML inspection → extraction logic)
- Generating test cases for the classification function
- Drafting documentation and migration notes
- Refactoring the 11 scrapers to use the centralized filtering module

This is the same workflow the Obsidi® Academy curriculum teaches under "AI Across the Stack" — using AI to plan, code, test, and document, while staying responsible for the architecture and the final review.

---

## What's in This Repo

- High-level architecture diagram (above)
- Database schema (DDL only, no client data)
- The classification module with test cases
- One sanitized scraper showing the shared interface pattern
- Coverage tracking notes (sources covered, gaps, roadmap)

The full production codebase is private under the engagement agreement.

---

## Status

Active development. Current focus: porting a custom design system into the live Next.js app, expanding tender coverage from ~25–35% to ~80% of active Ontario cleaning tenders, and building out a separate lead-generation module (5,000+ Ontario cleaning companies indexed from public sources).
