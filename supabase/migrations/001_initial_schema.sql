-- ============================================================
-- GovClean — Initial Schema
-- All data stored in ca-central-1 (Toronto)
-- ============================================================

-- ── Extensions ───────────────────────────────────────────────
create extension if not exists "uuid-ossp";
create extension if not exists "pg_trgm"; -- fuzzy text search on tenders

-- ── Ontario compliance rates (admin-maintained, never hardcoded) ──
create table ontario_rates (
  id           uuid primary key default uuid_generate_v4(),
  rate_key     text unique not null,  -- e.g. 'minimum_wage', 'wsib_631', 'cpp_rate'
  rate_value   numeric(10,6) not null,
  description  text not null,
  source_url   text,
  effective_date date not null,
  updated_at   timestamptz default now()
);

-- Seed current Ontario rates (2024)
insert into ontario_rates (rate_key, rate_value, description, source_url, effective_date) values
  ('minimum_wage',      17.20,   'Ontario minimum wage ($/hr)',                    'https://www.ontario.ca/page/your-guide-employment-standards-act-0', '2024-10-01'),
  ('vacation_pay_pct',   0.04,   'Vacation pay — 4% of gross (ESA)',               'https://www.ontario.ca/page/your-guide-employment-standards-act-0', '2024-01-01'),
  ('stat_holiday_pct',   0.036,  'Stat holiday pay — 3.6% of gross (ESA)',         'https://www.ontario.ca/page/your-guide-employment-standards-act-0', '2024-01-01'),
  ('wsib_rate_631',      1.89,   'WSIB Rate Group 631 — Cleaning/Janitorial (per $100)', 'https://www.wsib.ca/en/businesses/rates-and-insurance',        '2024-01-01'),
  ('cpp_rate',           0.0595, 'CPP employer contribution rate',                  'https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/payroll-deductions-contributions/cpp-qpp-premiums.html', '2024-01-01'),
  ('cpp_ympe',       68500.00,   'CPP Year Maximum Pensionable Earnings',           'https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/payroll-deductions-contributions/cpp-qpp-premiums.html', '2024-01-01'),
  ('ei_employer_factor', 1.4,    'EI employer multiplier (1.4x employee rate)',     'https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/payroll-deductions-contributions/employment-insurance-ei-premiums.html', '2024-01-01'),
  ('ei_employee_rate',   0.0166, 'EI employee premium rate',                        'https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/payroll-deductions-contributions/employment-insurance-ei-premiums.html', '2024-01-01'),
  ('ei_max_insurable', 63200.00, 'EI maximum annual insurable earnings',            'https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/payroll-deductions-contributions/employment-insurance-ei-premiums.html', '2024-01-01'),
  ('eht_threshold',   1000000.0, 'Ontario EHT exemption threshold',                 'https://www.ontario.ca/page/employer-health-tax',                  '2024-01-01'),
  ('eht_rate',           0.0195, 'Ontario EHT rate (over threshold)',               'https://www.ontario.ca/page/employer-health-tax',                  '2024-01-01'),
  ('overnight_premium',  0.15,   'Overnight shift premium (15%)',                   'Industry standard Ontario',                                        '2024-01-01'),
  ('evening_premium',    0.08,   'Evening shift premium (8%)',                      'Industry standard Ontario',                                        '2024-01-01'),
  ('union_liuna_base',   24.50,  'LIUNA Local 183 base rate ($/hr)',                'https://liuna183.ca',                                              '2024-01-01'),
  ('overhead_default',   0.15,   'Default overhead percentage',                     'Industry standard',                                                '2024-01-01'),
  ('margin_default',     0.15,   'Default target profit margin',                    'Industry standard',                                                '2024-01-01');

-- ── Companies ─────────────────────────────────────────────────
create table companies (
  id                  uuid primary key default uuid_generate_v4(),
  clerk_org_id        text unique,               -- Clerk organization ID
  legal_name          text not null,
  operating_name      text,
  city                text not null,
  region              text not null default 'Ontario',
  address             text,
  phone               text,
  website             text,
  years_in_business   int,
  employee_count      int,
  annual_bids         text check (annual_bids in ('0','1-5','6+')),
  is_unionized        boolean default false,
  wsib_account        text,
  insurance_amount    numeric(12,2),             -- liability coverage amount
  insurance_expiry    date,
  hst_number          text,
  logo_url            text,
  -- Service capabilities (Ontario building types)
  does_office         boolean default false,
  does_school         boolean default false,
  does_medical        boolean default false,
  does_retail         boolean default false,
  does_industrial     boolean default false,
  does_government     boolean default false,
  -- Certifications
  has_whmis           boolean default false,
  has_vulnerable_sector boolean default false,
  has_green_cert      boolean default false,
  -- Onboarding state
  onboarding_step     int default 0,
  profile_complete    boolean default false,
  created_at          timestamptz default now(),
  updated_at          timestamptz default now()
);

-- ── Users / Team Members ──────────────────────────────────────
create table team_members (
  id          uuid primary key default uuid_generate_v4(),
  company_id  uuid not null references companies(id) on delete cascade,
  clerk_user_id text unique not null,
  email       text not null,
  name        text,
  role        text not null default 'manager' check (role in ('owner','manager','viewer')),
  invited_by  uuid references team_members(id),
  accepted_at timestamptz,
  created_at  timestamptz default now()
);

-- ── Tenders (scraped from CanadaBuys / MERX / Ontario) ───────
create table tenders (
  id                uuid primary key default uuid_generate_v4(),
  external_id       text unique not null,         -- source system ID
  source            text not null check (source in ('canadabuys','merx','ontario_tenders')),
  title             text not null,
  buyer_name        text not null,
  buyer_type        text check (buyer_type in ('federal','provincial','municipal','school_board','hospital','other')),
  city              text,
  region            text default 'Ontario',
  building_type     text check (building_type in ('office','school','medical','retail','industrial','government','other')),
  sq_footage        int,
  cleaning_freq     text,                          -- raw text from tender
  close_date        timestamptz,
  estimated_value   numeric(12,2),                 -- computed from sq footage + rates
  value_min         numeric(12,2),                 -- from award history
  value_max         numeric(12,2),
  raw_text          text,                          -- original tender document text
  summary           text,                          -- Claude-generated plain English summary
  requirements      jsonb default '[]',            -- extracted requirements array
  disqualifiers     jsonb default '[]',            -- hard disqualifying requirements
  naics_code        text default '561720',
  source_url        text,
  is_active         boolean default true,
  scraped_at        timestamptz default now(),
  created_at        timestamptz default now()
);

-- Full-text search on tenders
create index tenders_fts on tenders using gin(to_tsvector('english', coalesce(title,'') || ' ' || coalesce(buyer_name,'') || ' ' || coalesce(summary,'')));
create index tenders_close_date on tenders(close_date);
create index tenders_city on tenders(city);
create index tenders_building_type on tenders(building_type);
create index tenders_active on tenders(is_active) where is_active = true;

-- ── Tender Matches (per company) ─────────────────────────────
create table tender_matches (
  id              uuid primary key default uuid_generate_v4(),
  tender_id       uuid not null references tenders(id) on delete cascade,
  company_id      uuid not null references companies(id) on delete cascade,
  match_score     int check (match_score between 0 and 100),
  match_reasons   jsonb default '[]',             -- why it matched
  disqualified    boolean default false,
  disqualify_reasons jsonb default '[]',          -- specific disqualifying factors
  bid_assessment  text check (bid_assessment in ('strong','review','caution')),
  assessment_notes jsonb default '[]',
  status          text default 'new' check (status in ('new','saved','dismissed','bidding','submitted','won','lost')),
  saved_at        timestamptz,
  created_at      timestamptz default now(),
  unique(tender_id, company_id)
);

-- ── Contract History (uploaded past jobs) ────────────────────
create table contract_history (
  id              uuid primary key default uuid_generate_v4(),
  company_id      uuid not null references companies(id) on delete cascade,
  building_type   text,
  building_name   text,
  city            text,
  sq_footage      int,
  cleaning_freq   text,
  monthly_value   numeric(10,2),
  annual_value    numeric(12,2),
  start_date      date,
  end_date        date,
  won_via         text check (won_via in ('bid','referral','renewal','other')),
  outcome         text check (outcome in ('active','completed','lost','cancelled')),
  notes           text,
  -- File upload
  file_path       text,                           -- Supabase storage path
  file_name       text,
  parse_status    text default 'pending' check (parse_status in ('pending','processing','complete','failed')),
  parsed_data     jsonb,                          -- raw extraction from LlamaParse
  data_quality    int check (data_quality between 0 and 100), -- % fields successfully extracted
  created_at      timestamptz default now(),
  updated_at      timestamptz default now()
);

-- ── Proposals ────────────────────────────────────────────────
create table proposals (
  id              uuid primary key default uuid_generate_v4(),
  company_id      uuid not null references companies(id) on delete cascade,
  tender_id       uuid references tenders(id),
  created_by      uuid references team_members(id),
  title           text not null,
  status          text default 'draft' check (status in ('draft','review','exported','submitted')),
  version         int default 1,
  -- Bid details
  recommended_price  numeric(10,2),
  final_price        numeric(10,2),
  price_basis        jsonb,                       -- full ESA breakdown stored as JSON
  comparable_awards  int,                        -- number of comps used
  -- Compliance
  compliance_score   int,
  compliance_flags   jsonb default '[]',
  compliance_fixed   jsonb default '[]',          -- issues auto-fixed by linter
  -- Metadata
  exported_at     timestamptz,
  submitted_at    timestamptz,
  created_at      timestamptz default now(),
  updated_at      timestamptz default now()
);

-- ── Proposal Sections ────────────────────────────────────────
create table proposal_sections (
  id              uuid primary key default uuid_generate_v4(),
  proposal_id     uuid not null references proposals(id) on delete cascade,
  section_key     text not null,                 -- 'cover_letter', 'methodology', etc.
  display_order   int not null,
  -- Plain English label (shown to Mike)
  user_label      text not null,
  -- Formal procurement label (used in PDF export)
  formal_label    text not null,
  content         text,
  word_count      int,
  is_complete     boolean default false,
  last_edited_by  uuid references team_members(id),
  created_at      timestamptz default now(),
  updated_at      timestamptz default now(),
  unique(proposal_id, section_key)
);

-- ── Award History (CanadaBuys public data) ───────────────────
create table award_history (
  id              uuid primary key default uuid_generate_v4(),
  external_id     text unique,
  buyer_name      text,
  buyer_type      text,
  city            text,
  building_type   text,
  sq_footage      int,
  awarded_to      text,                           -- company name (anonymized in UI)
  award_value     numeric(12,2),
  monthly_value   numeric(10,2),
  contract_start  date,
  contract_end    date,
  naics_code      text default '561720',
  source_url      text,
  scraped_at      timestamptz default now()
);

create index award_history_building on award_history(building_type, city);
create index award_history_expiry on award_history(contract_end);
create index award_history_buyer on award_history(buyer_name);

-- ── Notifications queue ───────────────────────────────────────
create table notifications (
  id              uuid primary key default uuid_generate_v4(),
  company_id      uuid not null references companies(id) on delete cascade,
  type            text not null check (type in ('new_tender','deadline_7d','deadline_3d','deadline_1d','award_posted','contract_expiring')),
  title           text not null,
  body            text,
  tender_id       uuid references tenders(id),
  sent_at         timestamptz,
  read_at         timestamptz,
  created_at      timestamptz default now()
);

-- ── Notification preferences ──────────────────────────────────
create table notification_prefs (
  company_id          uuid primary key references companies(id) on delete cascade,
  notify_new_tender   boolean default true,
  notify_deadline_7d  boolean default true,
  notify_deadline_3d  boolean default true,
  notify_deadline_1d  boolean default true,
  notify_award        boolean default false,
  min_match_score     int default 60,
  notification_email  text,
  updated_at          timestamptz default now()
);

-- ── Subscriptions ─────────────────────────────────────────────
create table subscriptions (
  id              uuid primary key default uuid_generate_v4(),
  company_id      uuid unique not null references companies(id) on delete cascade,
  plan            text not null default 'free' check (plan in ('free','starter','pro','enterprise')),
  stripe_customer_id   text,
  stripe_subscription_id text,
  current_period_end   timestamptz,
  proposals_used  int default 0,
  proposals_limit int default 1,
  created_at      timestamptz default now(),
  updated_at      timestamptz default now()
);

-- ── RLS Policies ──────────────────────────────────────────────
alter table companies           enable row level security;
alter table team_members        enable row level security;
alter table tender_matches      enable row level security;
alter table contract_history    enable row level security;
alter table proposals           enable row level security;
alter table proposal_sections   enable row level security;
alter table notifications       enable row level security;
alter table notification_prefs  enable row level security;
alter table subscriptions       enable row level security;

-- Companies: members can see their own company
create policy "company_access" on companies
  for all using (
    id in (select company_id from team_members where clerk_user_id = auth.uid()::text)
  );

-- Team members: can see teammates in same company
create policy "team_access" on team_members
  for all using (
    company_id in (select company_id from team_members where clerk_user_id = auth.uid()::text)
  );

-- Everything else: scoped to company
create policy "tender_matches_access"   on tender_matches   for all using (company_id in (select company_id from team_members where clerk_user_id = auth.uid()::text));
create policy "contract_history_access" on contract_history for all using (company_id in (select company_id from team_members where clerk_user_id = auth.uid()::text));
create policy "proposals_access"        on proposals        for all using (company_id in (select company_id from team_members where clerk_user_id = auth.uid()::text));
create policy "proposal_sections_access" on proposal_sections for all using (proposal_id in (select id from proposals where company_id in (select company_id from team_members where clerk_user_id = auth.uid()::text)));
create policy "notifications_access"    on notifications    for all using (company_id in (select company_id from team_members where clerk_user_id = auth.uid()::text));
create policy "notif_prefs_access"      on notification_prefs for all using (company_id in (select company_id from team_members where clerk_user_id = auth.uid()::text));
create policy "subscriptions_access"    on subscriptions    for all using (company_id in (select company_id from team_members where clerk_user_id = auth.uid()::text));

-- Tenders and awards are public (read-only for all authenticated users)
alter table tenders       enable row level security;
alter table award_history enable row level security;
alter table ontario_rates enable row level security;
create policy "tenders_read"       on tenders       for select using (auth.role() = 'authenticated');
create policy "awards_read"        on award_history for select using (auth.role() = 'authenticated');
create policy "rates_read"         on ontario_rates for select using (auth.role() = 'authenticated');

-- ── Updated_at triggers ───────────────────────────────────────
create or replace function update_updated_at()
returns trigger as $$
begin new.updated_at = now(); return new; end;
$$ language plpgsql;

create trigger trg_companies_updated        before update on companies           for each row execute function update_updated_at();
create trigger trg_contract_history_updated before update on contract_history    for each row execute function update_updated_at();
create trigger trg_proposals_updated        before update on proposals           for each row execute function update_updated_at();
create trigger trg_proposal_sections_updated before update on proposal_sections  for each row execute function update_updated_at();
create trigger trg_subscriptions_updated    before update on subscriptions       for each row execute function update_updated_at();
