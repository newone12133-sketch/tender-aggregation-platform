"""
Master tender scraper — GovClean.
Fixes the critical external_id/source_id mismatch that was preventing ALL data from saving.

Sources:
  1. CanadaBuys HTML search (federal) — pages through all cleaning results
  2. BidsAndTenders — subdomain portals for 147 Ontario orgs
  3. Bonfire portals — 78 Ontario orgs
  4. Toronto Open Data CKAN — confirmed accessible
  5. Ottawa, Supply Ontario scrapers
  6. MERX Ontario-wide public solicitations search

DB schema requires:
  - external_id  (unique, required — was called source_id in old code — THIS WAS THE BUG)
  - source       one of VALID_SOURCES (see _normalize_tender)
  - title, buyer_name (required)
  - source_url, building_type, city, close_date, estimated_value, is_active, summary, raw_text
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import logging
import re
import sys
from datetime import datetime, timezone, timedelta
from typing import Optional

import httpx
from bs4 import BeautifulSoup

import sys as _sys, os as _os
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

from playwright_helper import playwright_browser, fetch_rendered
from dedup import normalize_title, match_existing_tender, merge_into_canonical
from bonfire_scraper import scrape_bonfire
from biddingo_scraper import scrape_biddingo
from toronto_scraper import scrape_toronto, scrape_toronto_solicitations
from ottawa_scraper import scrape_ottawa_merx
from supply_ontario_scraper import scrape_supply_ontario
from merx_scraper import scrape_merx
from windsor_scraper import scrape_windsor
from award_scraper import run_award_scraper
# DISABLED (Session 2.5): ottawa_open_data_scraper is fundamentally mislabeled.
# It scrapes MERX pages (merx.com/cityofottawa + Ontario-wide MERX search) but
# tags results as source='ottawa_open_data'. Its _stable_id() uses "ottawa_merx"
# as the hash prefix, producing external_ids that collide with neither the real
# MERX scraper nor canadabuys. This caused 3 mislabeled rows in production
# (all with merx.com URLs but source='ottawa_open_data'), one of which was a
# 3-way duplicate in the Window Cleaning group. Do NOT re-enable without
# rewriting the scraper to use a real Ottawa open data source (e.g., open.ottawa.ca).
_HAS_OTTAWA_OPEN_DATA = False

try:
    from federal_tenders_scraper import run_federal_tender_scraper
    _HAS_FEDERAL_TENDERS = True
except ImportError:
    _HAS_FEDERAL_TENDERS = False

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

from core.filtering import (
    CLEANING_KEYWORDS,
    EXCLUDE_WORDS,
    CONSTRUCTION_EXCLUDE,
    is_cleaning,
)

BUILDING_TYPE_MAP = {
    "school": "school", "elementary": "school", "secondary": "school",
    "university": "government", "college": "government", "campus": "government",
    "hospital": "medical", "clinic": "medical", "medical": "medical", "health": "medical",
    "ltc": "medical", "long-term": "medical", "nursing home": "medical",
    "office": "office", "administration": "office",
    "city hall": "government", "municipal": "government", "federal": "government",
    "police": "government", "library": "government", "arena": "government",
    "transit": "government", "ministry": "government", "courthouse": "government",
    "fire hall": "government", "community centre": "government", "recreation": "government",
    "warehouse": "industrial", "industrial": "industrial", "plant": "industrial",
    "retail": "retail", "mall": "retail",
}

BIDSANDTENDERS_ORGS = [
    # Major cities
    "mississauga", "brampton", "hamilton", "london", "markham", "vaughan", "kitchener",
    # windsor: slug dead, no B&T/Bonfire replacement found — see BAT_REPLACEMENT_STATUS.md
    "oakville", "burlington", "oshawa", "barrie", "waterloo", "guelph",
    "whitby", "ajax", "pickering", "newmarket", "aurora", "milton", "belleville",
    "brantford", "cornwall", "thunderbay", "timmins", "stcatharines", "welland",
    "stratford", "york", "peelregion", "niagararegion", "regionofwaterloo", "durham",
    "haltonregion", "simcoecounty", "hastingscounty", "haltonhills", "king", "mapleton",
    "georgina", "eastgwillimbury", "uxbridge", "scugog", "clarington", "caledon", "erin",
    "orangeville", "innisfil", "springwater", "orillia", "midland", "penetanguishene",
    "wasagabeach", "gravenhurst", "huntsville", "parrysound", "muskoka", "cobourg",
    "porthope", "napanee", "smithsfalls", "perth", "brockville", "norfolk", "tillsonburg",
    "ingersoll", "stthomas", "aylmer", "sarnia", "petrolia", "leamington", "kingsville",
    "lakeshore", "tecumseh", "amherstburg", "essex", "lasalle", "tiny", "severn",
    "clearview", "meaford", "owensound", "stmarys", "centrewellington", "amo",
    "cityofnorthbay", "cityofpeterborough", "cityofwoodstock",
    # toronto: covered by toronto_open_data scraper
    # ottawa: covered by ottawa_open_data scraper
    "tdsb", "ocdsb", "hwcdsb", "wrdsb", "ugdsb", "pvnccdsb", "tldsb", "lkdsb",
    "scdsb", "ocsb", "smcdsb", "hpedsb", "trca", "mvca",
    # kingston: slug dead, no B&T/Bonfire replacement found — see BAT_REPLACEMENT_STATUS.md
    "greatersudbury",
    "saultstemarie",  # replacement for saultsteemarie (single 'e' spelling)
    # Additional municipalities and regions
    "richmondhill", "niagarafalls",
    # cambridge: moved to Bonfire (cambridge.bonfirehub.ca)
    "portcolborne", "forterie", "pelham", "thorold", "grimsby",
    "chatham-kent",  # replacement for chathamkent (hyphenated slug)
    # kenora: slug dead, no B&T/Bonfire replacement found — see BAT_REPLACEMENT_STATUS.md
    # pembroke: slug dead, no B&T/Bonfire replacement found — see BAT_REPLACEMENT_STATUS.md
    # petawawa: slug dead, no B&T/Bonfire replacement found — see BAT_REPLACEMENT_STATUS.md
    # brucecounty: moved to Bonfire (brucecounty.bonfirehub.ca)
    # greycounty: moved to Bonfire (grey.bonfirehub.ca)
    "haldimandcounty",
    "thecounty",  # replacement for princeedwardcounty (Prince Edward County)
    "frontenaccounty",  # replacement for frontenac
    "lambtoncounty",  # replacement for lambton
    "elgincounty",  # replacement for elgin
    "oxfordcounty",  # replacement for oxford
    "dufferincounty",  # replacement for dufferin
    "kawarthalakes",  # replacement for kawartha
    # Additional school boards
    "ddsb", "dsbn",
    # gecdsb: slug dead, no B&T/Bonfire replacement found — see BAT_REPLACEMENT_STATUS.md
    # alcdsb: slug dead, no B&T/Bonfire replacement found — see BAT_REPLACEMENT_STATUS.md
    # School boards — expansion batch 2026-05-10
    "publicboard",  # Greater Essex County DSB (GECDSB) — new slug
    "gbsharedschoolservices",  # Bluewater DSB + Bruce-Grey Catholic DSB (shared portal)
    "kprdsb",  # Kawartha Pine Ridge DSB
    "lakeheadschools",  # Lakehead DSB
    "ldsb",  # Limestone DSB
    "nearnorthschools",  # Near North DSB
    "rainbowschools",  # Rainbow DSB (Sudbury)
    "rcdsb",  # Renfrew County DSB
    "ucdsb",  # Upper Canada DSB
    "dsb1",  # DSB Ontario North East
    "hwdsb",  # Hamilton-Wentworth DSB
    "bhncdsb",  # Brant Haldimand Norfolk Catholic DSB
    "dcdsb",  # Durham Catholic DSB
    "ldcsb",  # London District Catholic School Board
    "st-clair",  # St. Clair Catholic DSB
    "tbcschools",  # Thunder Bay Catholic DSB
    "tcdsb",  # Toronto Catholic DSB
    "wcdsb",  # Waterloo Catholic DSB
    "ycdsb",  # York Catholic DSB
    # Conservation authorities — expansion batch 2026-05-10
    "lsrca",
    # grca: slug dead, no B&T/Bonfire replacement found — see BAT_REPLACEMENT_STATUS.md
    # hrca: slug dead, no B&T/Bonfire replacement found — see BAT_REPLACEMENT_STATUS.md
    "npca",
    "cvc",  # Credit Valley Conservation
    "conservationhalton",  # Conservation Halton
    "cataraquiconservation",  # Cataraqui Region Conservation Authority
    # Universities
    "lakeheadu",  # Lakehead University
    # Housing / BPS
    "cityhousinghamilton",  # CityHousing Hamilton
]

CANADABUYS_SEARCH_TERMS = [
    "janitorial services", "custodial services", "cleaning services",
    "building cleaning", "office cleaning", "housekeeping services",
    "floor cleaning", "window cleaning", "sanitation services",
]


# ---------------------------------------------------------------------------
# Utility helpers
# ---------------------------------------------------------------------------

def _is_cleaning(title: str, description: str = "") -> bool:
    return is_cleaning(title, description)


def _detect_building_type(title: str, description: str = "") -> str:
    text = (title + " " + description).lower()
    for keyword, btype in BUILDING_TYPE_MAP.items():
        if keyword in text:
            return btype
    return "government"


def _stable_id(source: str, ref: str) -> str:
    return hashlib.md5(f"{source}:{ref}".encode()).hexdigest()


def _parse_date(raw: str) -> Optional[str]:
    if not raw:
        return None
    cleaned = raw.strip()
    # Strip leading day-of-week (e.g. "Thu Apr 30, 2026 4:00 PM (EDT)" → "Apr 30, 2026 4:00 PM (EDT)")
    cleaned = re.sub(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+", "", cleaned)
    # Strip trailing timezone in parens (e.g. "(EDT)", "(EST)")
    cleaned = re.sub(r"\s*\([A-Z]{2,5}\)\s*$", "", cleaned)
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y",
                "%B %d, %Y", "%b %d, %Y", "%b. %d, %Y", "%Y/%m/%d",
                "%b %d, %Y %I:%M:%S %p", "%b %d, %Y %I:%M %p"):
        try:
            return datetime.strptime(cleaned, fmt).strftime("%Y-%m-%dT%H:%M:%S")
        except ValueError:
            continue
    m = re.match(r"(\d{4}-\d{2}-\d{2})", cleaned)
    if m:
        return m.group(1) + "T00:00:00"
    return None


def _normalize_tender(raw: dict) -> Optional[dict]:
    """
    Normalize ANY scraper output to the tenders DB schema.
    This is the single fix for the external_id/source_id bug.

    Sub-scrapers use different field names — this maps them all to the DB schema.
    Returns None if required fields are missing.
    """
    # external_id: try external_id first, then source_id (old name)
    ext_id = (
        raw.get("external_id") or
        raw.get("source_id") or
        raw.get("id") or
        ""
    )
    if not ext_id:
        return None

    title = (raw.get("title") or raw.get("name") or "").strip()
    if not title:
        return None

    buyer = (raw.get("buyer_name") or raw.get("organization") or raw.get("city") or "Ontario").strip()

    # Each scraper sets its own distinct source value.
    # Fallback to "ontario_tenders" for unknown sources — if a new scraper forgets
    # to set source, it will land here. Monitor for unexpected ontario_tenders growth.
    VALID_SOURCES = {
        "canadabuys", "canadabuys_federal", "merx", "bidsandtenders",
        "toronto_open_data", "bonfire", "ottawa_open_data",
        "biddingo", "supply_ontario", "ontario_tenders", "windsor",
        "ontario_tenders_portal",
    }
    raw_source = (raw.get("source") or "").lower()
    if raw_source in ("canada buys",):
        source = "canadabuys"
    elif raw_source in VALID_SOURCES:
        source = raw_source
    else:
        source = "ontario_tenders"

    # URL: try source_url then url
    url = raw.get("source_url") or raw.get("url") or ""

    # Description/raw_text
    raw_text = (
        raw.get("raw_text") or
        raw.get("description") or
        raw.get("summary") or
        ""
    )
    summary = raw.get("summary") or ""

    # Date
    close_date = raw.get("close_date") or raw.get("closing_date") or raw.get("deadline")

    # Value
    est_value = raw.get("estimated_value") or raw.get("value")

    # Building type — always valid against DB constraint
    building_type = raw.get("building_type") or _detect_building_type(title, raw_text)
    valid_types = {"office", "school", "medical", "retail", "industrial", "government", "other"}
    if building_type not in valid_types:
        building_type = "government"

    # buyer_type: provincial, municipal, federal, etc.
    buyer_type = raw.get("buyer_type")

    # region: map province codes to region names, or use raw region
    province = raw.get("province")
    region = raw.get("region")
    if province and not region:
        region = {"ON": "Ontario", "QC": "Quebec", "BC": "British Columbia",
                  "AB": "Alberta"}.get(province, province)

    result = {
        "external_id": str(ext_id)[:500],
        "source": source,
        "title": title[:500],
        "buyer_name": buyer[:500],
        "city": (raw.get("city") or "Ontario")[:200],
        "building_type": building_type,
        "close_date": close_date,
        "estimated_value": est_value,
        "source_url": url[:1000] if url else None,
        "is_active": raw.get("is_active", True),
        "summary": summary[:2000] if summary else None,
        "raw_text": raw_text[:10000] if raw_text else None,
        "requirements": raw.get("requirements") or [],
        "naics_code": raw.get("naics_code", "561720"),
        "scraped_at": datetime.now(timezone.utc).isoformat(),
    }
    if buyer_type:
        result["buyer_type"] = buyer_type[:50]
    if region:
        result["region"] = region[:200]
    return result


# ---------------------------------------------------------------------------
# CanadaBuys HTML scraper — pages through search results
# ---------------------------------------------------------------------------

async def _scrape_canadabuys_html(client: httpx.AsyncClient) -> list[dict]:
    """
    Scrape CanadaBuys HTML search pages for Ontario cleaning tenders.
    Handles pagination to get ALL results, not just page 1.
    """
    results = []
    seen = set()

    for term in CANADABUYS_SEARCH_TERMS[:4]:  # top 4 terms to avoid rate limiting
        page = 1
        while page <= 10:  # max 10 pages per term
            url = (
                f"https://canadabuys.canada.ca/en/tender-opportunities"
                f"?keywords={term.replace(' ', '+')}&province=ON&status=open&page={page}"
            )
            try:
                resp = await client.get(url, timeout=20)
                if resp.status_code == 403:
                    logger.info(f"CanadaBuys: 403 (IP blocked from dev server, will work on Railway)")
                    break
                if resp.status_code != 200:
                    break

                soup = BeautifulSoup(resp.text, "html.parser")

                # Multiple selector patterns for CanadaBuys listing items
                items = (
                    soup.select("li.views-row") or
                    soup.select("div.views-row") or
                    soup.select(".tender-opportunity") or
                    soup.select("article") or
                    soup.select(".field-content a[href*='/en/tender']") or
                    []
                )

                if not items:
                    # Try finding links that look like tender detail pages
                    items = [a.parent for a in soup.find_all("a", href=re.compile(r"/en/tender-opportunities/\d+"))]

                found_on_page = 0
                for item in items:
                    link_el = item.find("a", href=re.compile(r"/tender")) or item if item.name == "a" else None
                    if not link_el:
                        continue

                    title_el = item.select_one("h3, h2, .title, .field-title") or link_el
                    title = title_el.get_text(strip=True)
                    if not title or not _is_cleaning(title):
                        continue

                    href = link_el.get("href", "") if link_el.name == "a" else ""
                    if href and not href.startswith("http"):
                        href = f"https://canadabuys.canada.ca{href}"

                    # Closing date
                    date_el = item.select_one(".closing-date, .field-closing-date, time")
                    close_raw = date_el.get_text(strip=True) if date_el else ""
                    if not close_raw and date_el:
                        close_raw = date_el.get("datetime", "")

                    # Buyer/organization
                    org_el = item.select_one(".organization, .field-organization, .buyer")
                    org = org_el.get_text(strip=True) if org_el else "Government of Canada"

                    # City
                    city_el = item.select_one(".delivery-point, .location, .field-city")
                    city = city_el.get_text(strip=True) if city_el else "Ontario"

                    ext_id = _stable_id("canadabuys_html", title + href)
                    if ext_id in seen:
                        continue
                    seen.add(ext_id)
                    found_on_page += 1

                    results.append({
                        "external_id": ext_id,
                        "source": "canadabuys",
                        "title": title[:500],
                        "buyer_name": org[:500],
                        "city": city[:200],
                        "building_type": _detect_building_type(title),
                        "close_date": _parse_date(close_raw),
                        "source_url": href or url,
                        "is_active": True,
                        "naics_code": "561720",
                    })

                if found_on_page == 0:
                    break  # no more results for this term
                page += 1

            except httpx.HTTPError as e:
                logger.warning(f"CanadaBuys HTML {term} p{page}: {e}")
                break
            except Exception as e:
                logger.error(f"CanadaBuys HTML parse error {term} p{page}: {e}")
                break

    logger.info(f"CanadaBuys HTML: {len(results)} cleaning tenders")
    return results


# ---------------------------------------------------------------------------
# CanadaBuys CSV feed (works when not IP-blocked)
# ---------------------------------------------------------------------------

async def _scrape_canadabuys_csv(client: httpx.AsyncClient) -> list[dict]:
    """
    Fetch CanadaBuys open/new tenders CSV feed + 4 historical yearly archives.
    Historical data = past cleaning tenders for market intelligence.
    Each yearly CSV has ~400k rows; streaming + early exit keeps memory bounded.
    """
    results = []
    seen = set()

    # Current feeds (small, always fresh)
    current_urls = [
        "https://canadabuys.canada.ca/opendata/pub/openTenderNotice-ouvertAvisAppelOffres.csv",
        "https://canadabuys.canada.ca/opendata/pub/newTenderNotice-nouvelAvisAppelOffres.csv",
        "https://canadabuys.canada.ca/opendata/pub/2026-2027-TenderNotice-AvisAppelOffres.csv",
    ]
    # Historical yearly archives — scrape to backfill market intelligence
    # 4 years × ~45MB each; on Railway bandwidth this completes in ~60s total
    historical_urls = [
        "https://canadabuys.canada.ca/opendata/pub/2025-2026-TenderNotice-AvisAppelOffres.csv",
        "https://canadabuys.canada.ca/opendata/pub/2024-2025-TenderNotice-AvisAppelOffres.csv",
        "https://canadabuys.canada.ca/opendata/pub/2023-2024-TenderNotice-AvisAppelOffres.csv",
        "https://canadabuys.canada.ca/opendata/pub/2022-2023-TenderNotice-AvisAppelOffres.csv",
    ]

    # UNSPSC codes for cleaning/janitorial services — catch tenders by classification
    CLEANING_UNSPSC = {"76110000", "76111500", "76111501", "76111502", "76111503"}

    def _parse_csv_row(row: dict, url_tag: str) -> Optional[dict]:
        """Map a CanadaBuys CSV row to our tender schema. Returns None if not a cleaning match."""
        title = (
            row.get("title-titre-eng", "") or
            row.get("title", "") or ""
        ).strip()
        desc = (row.get("tenderDescription-descriptionAppelOffres-eng", "") or
                row.get("description-eng", "") or "").strip()

        # Match by keywords OR by UNSPSC classification code
        unspsc = (row.get("unspsc", "") or "").strip().lstrip("*")
        is_cleaning_unspsc = any(unspsc.startswith(code) for code in CLEANING_UNSPSC) if unspsc else False

        if not _is_cleaning(title, desc) and not is_cleaning_unspsc:
            return None

        ref = (
            row.get("referenceNumber-numeroReference", "") or
            row.get("solicitationNumber-numeroSollicitation", "") or
            title
        ).strip()
        if not ref:
            return None

        ext_id = _stable_id("canadabuys", ref)
        if ext_id in seen:
            return None  # caller must check seen set

        # Province: check contracting entity province AND delivery region
        prov_entity = (row.get(
            "contractingEntityAddressProvince-entiteContractanteAdresseProvince-eng", "") or "").strip().upper()
        prov_delivery = (row.get("regionsOfDelivery-regionsLivraison-eng", "") or "").upper()
        contact_prov = (row.get("contactInfoProvince-contacterInfoProvince-eng", "") or "").strip().upper()

        is_ontario = (
            "ON" in prov_entity or "ONTARIO" in prov_entity or
            "ON" in prov_delivery or "ONTARIO" in prov_delivery or
            "ON" in contact_prov
        )
        # For federal procurement, many records have no province — keep them (they're national contracts)
        if prov_entity and not is_ontario:
            return None  # explicitly non-Ontario contracting entity

        # Title-based location filter: reject federal tenders clearly outside Ontario
        title_lower = title.lower()
        NON_ONTARIO_MARKERS = [
            "shilo", "gagetown", "esquimalt", "comox", "cold lake", "moose jaw",
            "wainwright", "suffield", "valcartier", "bagotville", "greenwood",
            "northern canada", "embassy", "high commission", "consulate",
            "pierceland", "yellowknife", "whitehorse", "iqaluit",
        ]
        if any(marker in title_lower for marker in NON_ONTARIO_MARKERS):
            return None

        close_raw = row.get("tenderClosingDate-appelOffresDateCloture", "") or ""
        city = (row.get("contractingEntityAddressCity-entiteContractanteAdresseVille-eng", "") or
                row.get("contactInfoCity-contacterInfoVille-eng", "") or "").strip()

        # Reject tenders with explicitly non-Ontario cities
        NON_ONTARIO_CITIES = [
            "gatineau",
            "montreal", "montréal", "québec", "quebec city",
            "yellowknife", "whitehorse", "iqaluit", "winnipeg", "regina",
            "saskatoon", "edmonton", "calgary", "vancouver", "victoria",
            "halifax", "fredericton", "moncton", "saint john", "st. john",
            "charlottetown", "st. john's",
        ]
        city_lower = city.lower()
        if any(c in city_lower for c in NON_ONTARIO_CITIES):
            return None
        org = (row.get("contractingEntityName-nomEntitContractante-eng", "") or
               row.get("endUserEntitiesName-nomEntitesUtilisateurFinal-eng", "") or
               "Government of Canada").strip()
        source_url = (row.get("noticeURL-URLavis-eng", "") or "").strip()

        status_raw = (row.get("tenderStatus-appelOffresStatut-eng", "") or "").lower()
        is_active = status_raw not in ("expired", "closed", "awarded", "cancelled", "cancelled - bid solicitation")

        return {
            "external_id": ext_id,
            "source": "canadabuys",
            "title": title[:500],
            "buyer_name": org[:500] or "Government of Canada",
            "city": city[:200] or "Ontario",
            "building_type": _detect_building_type(title, desc),
            "close_date": _parse_date(close_raw),
            "source_url": source_url[:1000] or None,
            "is_active": is_active,
            "raw_text": desc[:5000] or None,
            "naics_code": "561720",
        }

    # Fetch current feeds (small files, no row limit)
    for url in current_urls:
        try:
            resp = await client.get(url, timeout=30)
            if resp.status_code == 403:
                logger.info(f"CanadaBuys CSV 403 ({url.split('/')[-1]}): blocked from dev IP")
                continue
            resp.raise_for_status()
            url_tag = url.split("/")[-1]
            reader = csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig", errors="replace")))
            for row in reader:
                r = _parse_csv_row(row, url_tag)
                if r and r["external_id"] not in seen:
                    seen.add(r["external_id"])
                    results.append(r)
        except httpx.HTTPError as e:
            logger.warning(f"CanadaBuys CSV {url}: {e}")
        except Exception as e:
            logger.error(f"CanadaBuys CSV parse error {url}: {e}")

    # Fetch historical year archives — stream row-by-row, cap at 5000 matches per file
    for url in historical_urls:
        year_tag = url.split("/")[-1]
        matched_this_file = 0
        try:
            async with client.stream("GET", url, timeout=120) as resp:
                if resp.status_code == 403:
                    logger.info(f"CanadaBuys historical 403 ({year_tag}): blocked from dev IP")
                    continue
                if resp.status_code != 200:
                    logger.warning(f"CanadaBuys historical {year_tag}: HTTP {resp.status_code}")
                    continue

                raw_bytes = b""
                async for chunk in resp.aiter_bytes(chunk_size=131072):
                    raw_bytes += chunk
                    # Safety cap at 60MB — yearly files are ~45MB so this gets everything
                    if len(raw_bytes) > 60 * 1024 * 1024:
                        logger.info(f"CanadaBuys {year_tag}: read limit hit (60MB)")
                        break

                text = raw_bytes.decode("utf-8-sig", errors="replace")
                reader = csv.DictReader(io.StringIO(text))
                for row in reader:
                    r = _parse_csv_row(row, year_tag)
                    if r and r["external_id"] not in seen:
                        seen.add(r["external_id"])
                        results.append(r)
                        matched_this_file += 1
                        if matched_this_file >= 5000:
                            logger.info(f"CanadaBuys {year_tag}: 5000 match cap hit")
                            break

                logger.info(f"CanadaBuys {year_tag}: {matched_this_file} cleaning tenders")

        except httpx.HTTPError as e:
            logger.warning(f"CanadaBuys historical {year_tag}: {e}")
        except Exception as e:
            logger.error(f"CanadaBuys historical {year_tag} parse error: {e}")

    logger.info(f"CanadaBuys CSV total: {len(results)} cleaning tenders")
    return results


# ---------------------------------------------------------------------------
# BidsAndTenders scraper — try subdomain pattern with multiple selectors
# ---------------------------------------------------------------------------

async def _scrape_bidsandtenders_org(client: httpx.AsyncClient, org: str) -> list[dict]:
    """
    Scrape a single BidsAndTenders portal.
    Tries subdomain pattern: https://{org}.bidsandtenders.ca/Module/Tenders/en
    Most portals require login — but some have public listings.
    """
    results = []
    # Try subdomain URL pattern (more common) then path-based
    urls_to_try = [
        f"https://{org}.bidsandtenders.ca/Module/Tenders/en",
        f"https://www.bidsandtenders.ca/Module/Tenders/en/{org}",
    ]
    for base_url in urls_to_try:
        try:
            resp = await client.get(base_url, timeout=15)
            if resp.status_code not in (200, 301, 302):
                continue

            soup = BeautifulSoup(resp.text, "html.parser")

            # Multiple selector patterns
            rows = (
                soup.select("table tbody tr") or
                soup.select(".tender-list-item") or
                soup.select(".tenderRow") or
                soup.select("tr[class*=tender]") or
                soup.select("div[class*=tender-item]") or
                []
            )

            # Also look for links to tender detail pages
            if not rows:
                tender_links = soup.find_all(
                    "a",
                    href=re.compile(r"(Tender|tender|Bid|bid).*Detail|Detail.*[Tt]ender")
                )
                rows = [a.parent for a in tender_links if a.parent]

            found = 0
            for row in rows:
                title_el = (
                    row.select_one("a[href*='Detail']") or
                    row.select_one(".tender-title") or
                    row.select_one("td:first-child a") or
                    row.select_one("a")
                )
                if not title_el:
                    continue

                title = title_el.get_text(strip=True)
                if not title or not _is_cleaning(title):
                    continue

                href = title_el.get("href", "")
                if href and not href.startswith("http"):
                    domain = base_url.split("/Module")[0]
                    href = domain + href

                close_el = row.select_one(".closing-date, .closeDate, td:nth-child(3), td:last-child")
                close_raw = close_el.get_text(strip=True) if close_el else ""

                city_display = org.replace("-on", "").replace("-", " ").title()
                ext_id = _stable_id(f"bat_{org}", title[:120])
                found += 1

                results.append({
                    "external_id": ext_id,
                    "source": "bidsandtenders",
                    "title": title[:500],
                    "buyer_name": city_display,
                    "city": city_display,
                    "building_type": _detect_building_type(title),
                    "close_date": _parse_date(close_raw),
                    "source_url": href or base_url,
                    "is_active": True,
                    "naics_code": "561720",
                })

            if found > 0 or rows:
                break  # found something or got a response with no results — stop trying URLs

        except httpx.HTTPError:
            continue
        except Exception as e:
            logger.debug(f"BidsAndTenders {org} parse error: {e}")
            continue

    return results


async def _scrape_all_bidsandtenders(client: httpx.AsyncClient) -> list[dict]:
    """Run all BidsAndTenders org scrapers with controlled concurrency.

    NOTE: BidsAndTenders portals use Fuelux datagrid — tender data is loaded via AJAX,
    not server-rendered. HTTP 200 returns page shell but zero tender rows as of 2026-04-29.
    Needs Playwright to extract data. Keeping this active in case any portals start
    server-rendering, but expect 0 results until headless browser support is added.
    """
    sem = asyncio.Semaphore(8)

    async def _guarded(org: str) -> list[dict]:
        async with sem:
            try:
                return await _scrape_bidsandtenders_org(client, org)
            except Exception:
                return []

    tasks = [_guarded(org) for org in BIDSANDTENDERS_ORGS]
    results_nested = await asyncio.gather(*tasks, return_exceptions=False)
    flat = [item for sublist in results_nested for item in sublist]
    logger.info(f"BidsAndTenders: {len(flat)} tenders across all portals")
    return flat


# ---------------------------------------------------------------------------
# BidsAndTenders via Playwright (JS-rendered — replaces httpx version)
# ---------------------------------------------------------------------------

async def _scrape_bidsandtenders_org_playwright(browser, org: str) -> dict:
    """Scrape one bids&tenders municipality using a rendered browser."""
    url = f"https://{org}.bidsandtenders.ca/Module/Tenders/en"
    tenders = []

    try:
        html, was_blocked = await fetch_rendered(
            browser,
            url,
            wait_selector="table tbody tr, div.fuelux-table-wrapper, tr[role=row]",
            wait_timeout_ms=20000,
            extra_wait_ms=2000,
        )

        if was_blocked:
            logger.warning(f"[playwright] {org}: BLOCKED by Cloudflare")
            return {"tenders": [], "status": "blocked"}

        soup = BeautifulSoup(html, "html.parser")

        # Detect decommissioned portals (redirect to Error page)
        page_title = soup.title.get_text(strip=True) if soup.title else ""
        if page_title == "Error" or "Error?aspxerrorpath=" in html[:2000]:
            logger.warning(f"[playwright] Skipping {org}: portal returned error page (decommissioned?)")
            return {"tenders": [], "status": "decommissioned"}

        rows = (
            soup.select("table tbody tr")
            or soup.select("div.fuelux-table-wrapper tr")
            or soup.select("tr[role=row]")
            or soup.select(".tender-list-item")
            or soup.select(".tenderRow")
            # Fallbacks for older Bids&Tenders templates
            or soup.select("table.tenderlist tr")
            or soup.select("div.bidtable tr")
            or soup.select("div.tender-list-item")
            or soup.select("li[class*=tender]")
        )

        # Also try tender detail links (last resort)
        if not rows:
            tender_links = soup.find_all(
                "a",
                href=re.compile(r"(Tender|tender|Bid|bid).*Detail|Detail.*[Tt]ender|Module/Tenders.*Bid")
            )
            rows = [a.parent for a in tender_links if a.parent]

        if not rows:
            # Distinguish valid empty pages from broken selectors
            if "Bids and Tenders" in page_title:
                logger.info(f"[playwright] {org}: no current tenders")
                return {"tenders": [], "status": "empty"}
            else:
                logger.warning(f"[playwright] {org}: 0 rows and unexpected page title '{page_title[:60]}' — DOM may have changed")
                return {"tenders": [], "status": "no_rows"}

        # BidsAndTenders uses paired rows:
        #   Data row (4 tds): [title, status, close_date, days]
        #   Action row (1 td, colspan=4): [Register, Bid Details, Download links]
        # Process data rows and grab the detail link from the next row.
        city_display = org.replace("-on", "").replace("-", " ").title()
        domain = f"https://{org}.bidsandtenders.ca"

        for i, row in enumerate(rows):
            tds = row.select("td")
            if len(tds) < 3:
                continue  # skip action rows (1 td)

            title = tds[0].get_text(strip=True)
            # Strip "Bid Details - " prefix that bleeds from action rows
            title = re.sub(r'^Bid Details\s*-\s*', '', title)
            title = re.sub(r'Bid Details$', '', title).strip()
            # Check title AND full row text for cleaning keywords
            row_text = row.get_text(" ", strip=True)
            if not title or not _is_cleaning(title, row_text):
                continue

            # Close date from td[2]
            close_date = _parse_date(tds[2].get_text(strip=True)) if len(tds) >= 3 else None

            # Detail link from the next row (action row)
            href = ""
            if i + 1 < len(rows):
                next_row = rows[i + 1]
                detail_link = next_row.select_one("a[href*='Detail']")
                if detail_link:
                    href = detail_link.get("href", "")
                    if href and not href.startswith("http"):
                        href = domain + href

            ext_id = _stable_id(f"bat_{org}", title[:120])

            tenders.append({
                "external_id": ext_id,
                "source": "bidsandtenders",
                "title": title[:500],
                "buyer_name": city_display,
                "city": city_display,
                "building_type": _detect_building_type(title),
                "close_date": close_date,
                "source_url": href or url,
                "is_active": True,
                "naics_code": "561720",
            })

        logger.info(f"[playwright] {org}: {len(tenders)} cleaning tenders")
        return {"tenders": tenders, "status": "ok"}
    except Exception as e:
        logger.exception(f"[playwright] {org} FAILED: {e}")
        return {"tenders": [], "status": f"error:{type(e).__name__}"}


async def _scrape_all_bidsandtenders_playwright(supabase) -> dict:
    """
    Scrape all BidsAndTenders orgs using a single shared Playwright browser.
    Upserts per-municipality to avoid OOM from accumulating 100+ cities' data.
    Returns stats dict (NOT a tender list — that would defeat the purpose).
    """
    import gc

    logger.info("bidsandtenders scraper started")  # lowercase for Railway log filter compatibility

    total_inserted = 0
    total_updated = 0
    per_portal = {}

    async with playwright_browser() as browser:
        for org in BIDSANDTENDERS_ORGS:
            try:
                result = await _scrape_bidsandtenders_org_playwright(browser, org)
                per_portal[org] = {
                    "status": result["status"],
                    "count": len(result["tenders"]),
                }

                if result["tenders"]:
                    inserted, updated = await _upsert_and_score(result["tenders"], supabase)
                    total_inserted += inserted
                    total_updated += updated
                    logger.info(f"[playwright] {org}: {len(result['tenders'])} cleaning tenders → +{inserted} new, {updated} updated")

                # Free memory before next municipality
                del result
                gc.collect()

            except Exception as e:
                per_portal[org] = {"status": f"error:{type(e).__name__}", "count": 0}
                logger.exception(f"[playwright] {org} FAILED: {e}")
                continue

    blocked = [p for p, v in per_portal.items() if v["status"] == "blocked"]
    no_rows = [p for p, v in per_portal.items() if v["status"] == "no_rows"]
    empty = [p for p, v in per_portal.items() if v["status"] == "empty"]
    decommissioned = [p for p, v in per_portal.items() if v["status"] == "decommissioned"]
    succeeded = [p for p, v in per_portal.items() if v["status"] == "ok"]
    errors = [p for p, v in per_portal.items() if v["status"].startswith("error:")]

    logger.info(
        f"[BidsAndTenders] complete: {total_inserted} new, {total_updated} updated. "
        f"OK: {len(succeeded)}, Empty: {len(empty)}, Blocked: {len(blocked)}, "
        f"NoRows: {len(no_rows)}, Decommissioned: {len(decommissioned)}, Errors: {len(errors)}"
    )
    if blocked:
        logger.warning(f"[BidsAndTenders] Blocked orgs: {', '.join(blocked[:10])}{'...' if len(blocked) > 10 else ''}")
    if decommissioned:
        logger.warning(f"[BidsAndTenders] Decommissioned orgs: {', '.join(decommissioned[:10])}{'...' if len(decommissioned) > 10 else ''}")

    total_found = sum(v["count"] for v in per_portal.values())
    logger.info(f"bidsandtenders scraper completed — {total_found} tenders, {total_inserted} new")  # lowercase for Railway log filter

    return {
        "inserted": total_inserted,
        "updated": total_updated,
        "portals_with_data": len([p for p in per_portal.values() if p["count"] > 0]),
        "portals_failed": len(errors),
    }


# ---------------------------------------------------------------------------
# Wrapper: run each portal scraper independently
# ---------------------------------------------------------------------------

async def _run_portal(name: str, coro):
    """Run a portal scraper. Returns list[dict] or dict (for BidsAndTenders)."""
    try:
        result = await coro
        if isinstance(result, list):
            logger.info(f"[{name}] scraped {len(result)} tenders")
        else:
            logger.info(f"[{name}] completed (upserted internally)")
        return result
    except Exception as e:
        logger.error(f"[{name}] FAILED — isolated: {e}")
        return []


# ---------------------------------------------------------------------------
# Supabase: batch upsert tenders + instant match scoring
# ---------------------------------------------------------------------------

async def _upsert_and_score(tenders: list[dict], supabase) -> tuple[int, int]:
    """
    Normalize, deduplicate, upsert tenders into DB.
    For each NEW tender, score against all active companies.
    Returns (inserted, updated) counts.

    KEY FIX: uses external_id (not source_id — that column doesn't exist).
    """
    from services.match_scoring import score_tender

    inserted = 0
    updated = 0

    # Normalize all records to DB schema — this fixes the field name mismatch
    normalized = []
    for t in tenders:
        n = _normalize_tender(t)
        if n:
            normalized.append(n)

    if not normalized:
        return 0, 0

    # Fetch all active company IDs once (not once-per-tender)
    try:
        companies_resp = supabase.table("companies").select("id").execute()
        company_ids = [c["id"] for c in (companies_resp.data or [])]
    except Exception as e:
        logger.error(f"Failed to fetch companies: {e}")
        company_ids = []

    for tender in normalized:
        ext_id = tender.get("external_id")
        if not ext_id:
            continue
        try:
            existing = (
                supabase.table("tenders")
                .select("id")
                .eq("external_id", ext_id)  # FIX: was .eq("source_id", ...) — wrong column
                .execute()
            )

            if existing.data:
                # Update existing — mutable fields + scraped_at timestamp
                supabase.table("tenders").update({
                    "title": tender["title"],
                    "close_date": tender.get("close_date"),
                    "is_active": tender.get("is_active", True),
                    "raw_text": tender.get("raw_text"),
                    "scraped_at": datetime.now(timezone.utc).isoformat(),
                }).eq("external_id", ext_id).execute()
                updated += 1
            else:
                # Cross-source dedup check before INSERT (Session 2.5):
                # Same RFP on multiple portals → merge into existing canonical row
                canonical = match_existing_tender(
                    supabase,
                    title=tender.get("title", ""),
                    close_date_iso=tender.get("close_date"),
                    incoming_source=tender.get("source", ""),
                    incoming_external_id=ext_id,
                )
                if canonical:
                    merge_into_canonical(supabase, canonical["id"], canonical, tender)
                    updated += 1
                    continue

                # No dup found — INSERT new row
                new = supabase.table("tenders").insert(tender).execute()
                inserted += 1

                # Instantly score new tender against all active companies
                if new.data and company_ids:
                    tender_id = new.data[0]["id"]
                    tender_data = new.data[0]
                    score_tasks = []
                    for company_id in company_ids:
                        try:
                            company_resp = (
                                supabase.table("companies")
                                .select("*")
                                .eq("id", company_id)
                                .single()
                                .execute()
                            )
                            if company_resp.data:
                                score_tasks.append(
                                    _score_one(tender_id, tender_data, company_resp.data, supabase)
                                )
                        except Exception as e:
                            logger.debug(f"Company fetch {company_id}: {e}")
                    if score_tasks:
                        await asyncio.gather(*score_tasks, return_exceptions=True)

        except Exception as e:
            logger.error(f"Upsert failed for '{tender.get('title', '?')}': {e}")

    return inserted, updated


async def _score_one(tender_id: str, tender: dict, company: dict, supabase) -> None:
    try:
        from services.match_scoring import score_tender, _build_profile, _score_result_to_upsert
        profile = _build_profile(company)
        result = score_tender(tender=tender, company=profile)
        row = _score_result_to_upsert(result)
        supabase.table("tender_matches").upsert(
            row, on_conflict="tender_id,company_id"
        ).execute()
    except Exception as e:
        logger.debug(f"score_one failed tender={tender_id} company={company.get('id')}: {e}")


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def _ensure_logging_configured():
    """Configure root logger only if no handlers exist (no-op under uvicorn)."""
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
            stream=sys.stdout,
        )


async def run_all_scrapers(supabase) -> dict:
    """
    Run each scraper sequentially and upsert its results immediately to free memory.
    Prevents OOM from holding all sources' tenders in memory alongside Chromium.
    """
    import gc

    _ensure_logging_configured()

    logger.info("=== Tender scrape started ===")
    start = datetime.utcnow()
    scrape_start_ts = datetime.now(timezone.utc)

    total_inserted = 0
    total_updated = 0
    total_found = 0
    per_portal = {}

    async with httpx.AsyncClient(
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/121.0",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-CA,en;q=0.9",
        },
        follow_redirects=True,
        timeout=30.0,
    ) as client:
        portals = [
            ("CanadaBuys CSV", lambda: _scrape_canadabuys_csv(client)),
            ("CanadaBuys HTML", lambda: _scrape_canadabuys_html(client)),
            ("BidsAndTenders", lambda: _scrape_all_bidsandtenders_playwright(supabase)),
            ("Bonfire", lambda: scrape_bonfire(client)),
            ("Biddingo", lambda: scrape_biddingo(client)),
            # Toronto awarded contracts disabled — only historical
            # ("Toronto OpenData Awards", lambda: scrape_toronto(client)),
            ("Toronto Solicitations", lambda: scrape_toronto_solicitations(client)),
            ("Ottawa", lambda: scrape_ottawa_merx(client)),
            ("SupplyOntario", lambda: scrape_supply_ontario(client)),
            ("MERX", lambda: scrape_merx(client)),
            ("Windsor", lambda: scrape_windsor(client)),
        ]
        if _HAS_OTTAWA_OPEN_DATA:
            portals.append(("OttawaOpenData", lambda: scrape_ottawa_open_data(client)))

        # Jaggaer (Ontario Tenders Portal) — uses Playwright, runs after httpx portals
        try:
            from scrapers.jaggaer_scraper import scrape_jaggaer
            portals.append(("Jaggaer OTP", lambda: scrape_jaggaer()))
        except ImportError:
            logger.debug("Jaggaer scraper not available")

        for name, fn in portals:
            try:
                logger.info(f"=== Starting {name} ===")
                result = await _run_portal(name, fn())

                # BidsAndTenders returns a dict (already upserted per-municipality)
                # Other scrapers return a list (need to upsert here)
                if isinstance(result, dict):
                    total_inserted += result.get("inserted", 0)
                    total_updated += result.get("updated", 0)
                    per_portal[name] = result
                elif isinstance(result, list):
                    total_found += len(result)
                    if result:
                        inserted, updated = await _upsert_and_score(result, supabase)
                        total_inserted += inserted
                        total_updated += updated
                        per_portal[name] = {"tenders": len(result), "inserted": inserted, "updated": updated}
                    else:
                        per_portal[name] = {"tenders": 0, "inserted": 0, "updated": 0}

                del result
                gc.collect()
            except Exception as e:
                logger.exception(f"Portal {name} hard-failed: {e}")
                per_portal[name] = {"error": str(e)[:200]}

    logger.info(f"Portal loop done: {total_inserted} new, {total_updated} updated (internal counters)")
    logger.info(f"Per-portal: {per_portal}")

    # Federal historical tenders scraper DISABLED — national contracts, not Ontario-specific
    federal_tender_stats = {}

    # TEMP: Disabled until per-portal sequential refactor (post-launch)
    # Award scraper runs 8+ concurrent httpx requests via asyncio.gather,
    # accumulating responses while Chromium memory is still warm → OOM.
    award_stats = {}
    # try:
    #     award_stats = await run_award_scraper(supabase)
    #     logger.info(f"Award scraper: {award_stats}")
    # except Exception as e:
    #     logger.error(f"Award scraper failed (non-fatal): {e}")

    # DB-side truth for the top-level summary (captures all scrapers including federal)
    elapsed = (datetime.utcnow() - start).total_seconds()
    try:
        touched_resp = supabase.table("tenders").select("id", count="exact") \
            .gte("scraped_at", scrape_start_ts.isoformat()) \
            .execute()
        inserted_resp = supabase.table("tenders").select("id", count="exact") \
            .gte("created_at", scrape_start_ts.isoformat()) \
            .execute()
        actual_touched = touched_resp.count or 0
        actual_inserted = inserted_resp.count or 0
        actual_updated = actual_touched - actual_inserted
    except Exception as e:
        logger.error(f"DB truth query failed, falling back to internal counters: {e}")
        actual_inserted = total_inserted
        actual_updated = total_updated

    # Mark expired tenders inactive
    expired_count = 0
    try:
        expired_resp = supabase.table("tenders") \
            .update({"is_active": False}) \
            .eq("is_active", True) \
            .lt("close_date", datetime.now(timezone.utc).isoformat()) \
            .execute()
        expired_count = len(expired_resp.data) if expired_resp.data else 0
        if expired_count:
            logger.info(f"Marked {expired_count} expired tenders inactive")
    except Exception as e:
        logger.debug(f"Expired tender cleanup: {e}")

    # Re-filter pass: deactivate active tenders that don't have a cleaning signal in TITLE
    # Title must contain a cleaning/janitorial/custodial keyword — raw_text alone is not enough
    # (prevents false positives like "Pavement Markings" that mention "clean" in description)
    TITLE_CLEANING_SIGNALS = [
        "clean", "janitor", "custod", "housekeep", "mop", "sanit",
        "window wash", "duct clean", "carpet clean", "floor care",
    ]
    refilter_count = 0
    try:
        active_resp = supabase.table("tenders") \
            .select("id, title, raw_text") \
            .eq("is_active", True) \
            .execute()
        if active_resp.data:
            bad_ids = []
            for t in active_resp.data:
                title = (t.get("title") or "").lower()
                desc = t.get("raw_text") or ""
                # Must have cleaning signal in title
                has_title_signal = any(kw in title for kw in TITLE_CLEANING_SIGNALS)
                if not has_title_signal:
                    bad_ids.append(t["id"])
                elif not _is_cleaning(t.get("title") or "", desc):
                    bad_ids.append(t["id"])
            if bad_ids:
                for i in range(0, len(bad_ids), 50):
                    batch = bad_ids[i:i+50]
                    supabase.table("tenders") \
                        .update({"is_active": False}) \
                        .in_("id", batch) \
                        .execute()
                refilter_count = len(bad_ids)
                logger.info(f"Re-filter: deactivated {refilter_count} false-positive tenders")
    except Exception as e:
        logger.warning(f"Re-filter pass error: {e}")

    # Standing-offer sanity check: deactivate tenders with close_date > 1 year out
    # These are framework agreements (RISO/RFSA/PAC), not biddable tenders
    standing_offer_count = 0
    try:
        one_year = (datetime.now(timezone.utc) + timedelta(days=365)).isoformat()
        so_resp = supabase.table("tenders") \
            .update({"is_active": False}) \
            .eq("is_active", True) \
            .gt("close_date", one_year) \
            .execute()
        standing_offer_count = len(so_resp.data) if so_resp.data else 0
        if standing_offer_count:
            logger.info(f"Standing-offer cleanup: deactivated {standing_offer_count} framework tenders (close_date > 1 year)")
    except Exception as e:
        logger.warning(f"Standing-offer cleanup error: {e}")

    # Non-Ontario cleanup: deactivate tenders clearly outside Ontario
    # KEEP tenders where city is empty, "Canada", "NCR", "Various", "Ontario", or any ON city
    # KEEP all canadabuys_federal unless title explicitly names non-ON military base
    # ONLY reject when city is unambiguously a non-Ontario city
    non_ontario_count = 0
    try:
        active_all = supabase.table("tenders") \
            .select("id, city, source, title") \
            .eq("is_active", True) \
            .execute()
        if active_all.data:
            NON_ON_CITIES = [
                "montreal", "montréal", "québec", "quebec city",
                "yellowknife", "whitehorse", "iqaluit", "winnipeg", "regina",
                "saskatoon", "edmonton", "calgary", "vancouver", "victoria",
                "halifax", "fredericton", "moncton", "saint john", "charlottetown",
            ]
            # Only reject titles that name specific non-Ontario military bases
            NON_ON_TITLE_MARKERS = [
                "shilo", "gagetown", "esquimalt", "comox", "cold lake", "moose jaw",
                "wainwright", "suffield", "valcartier", "bagotville", "greenwood",
                "pierceland", "saint-hyacinthe",
            ]
            # Cities that are ambiguous or generic — always keep these
            KEEP_CITIES = [
                "canada", "ncr", "various", "ontario", "ottawa", "gatineau",
                "national capital", "multiple", "nationwide", "",
            ]
            non_on_ids = []
            for t in active_all.data:
                title_lower = (t.get("title") or "").lower()
                city_lower = (t.get("city") or "").lower().strip()
                # Always keep if city is empty or generic
                if not city_lower or any(k in city_lower for k in KEEP_CITIES):
                    # Still reject if title names a specific non-ON base
                    if any(m in title_lower for m in NON_ON_TITLE_MARKERS):
                        non_on_ids.append(t["id"])
                    continue
                # Reject by title markers (specific non-Ontario military bases)
                if any(m in title_lower for m in NON_ON_TITLE_MARKERS):
                    non_on_ids.append(t["id"])
                    continue
                # Reject by explicitly non-Ontario city
                if any(c in city_lower for c in NON_ON_CITIES):
                    non_on_ids.append(t["id"])
            if non_on_ids:
                for i in range(0, len(non_on_ids), 50):
                    batch = non_on_ids[i:i+50]
                    supabase.table("tenders") \
                        .update({"is_active": False}) \
                        .in_("id", batch) \
                        .execute()
                non_ontario_count = len(non_on_ids)
                logger.info(f"Non-Ontario cleanup: deactivated {non_ontario_count} non-Ontario tenders")
    except Exception as e:
        logger.warning(f"Non-Ontario cleanup error: {e}")

    # Cross-source dedup: collapse duplicates by normalized title
    # Keep one canonical row per logical tender (prefer merx > bonfire > bidsandtenders > canadabuys)
    dedup_count = 0
    try:
        active_resp = supabase.table("tenders") \
            .select("id, title, source, close_date") \
            .eq("is_active", True) \
            .execute()
        if active_resp.data:
            from collections import defaultdict
            def _norm(t):
                t = re.sub(r'^Bid Details\s*-\s*', '', t)
                t = re.sub(r'Bid Details$', '', t)
                return re.sub(r'[^a-z0-9]', '', t.lower().strip())

            SOURCE_PRIORITY = {"merx": 0, "bonfire": 1, "bidsandtenders": 2, "canadabuys": 3, "canadabuys_federal": 4, "ottawa_open_data": 5, "toronto_open_data": 6}

            # Group by normalized title (cross-source)
            groups = defaultdict(list)
            for t in active_resp.data:
                norm = _norm(t.get("title") or "")
                if norm:
                    groups[norm].append(t)

            dedup_ids = []
            for norm, entries in groups.items():
                if len(entries) <= 1:
                    continue
                # Keep highest-priority source, then prefer no "Bid Details" prefix
                entries.sort(key=lambda x: (
                    SOURCE_PRIORITY.get(x.get("source", ""), 9),
                    1 if "bid details" in (x.get("title") or "").lower() else 0,
                    x["id"]
                ))
                for dup in entries[1:]:
                    dedup_ids.append(dup["id"])

            if dedup_ids:
                for i in range(0, len(dedup_ids), 50):
                    batch = dedup_ids[i:i+50]
                    supabase.table("tenders") \
                        .update({"is_active": False}) \
                        .in_("id", batch) \
                        .execute()
                dedup_count = len(dedup_ids)
                logger.info(f"Within-source dedup: deactivated {dedup_count} duplicate tenders")
    except Exception as e:
        logger.warning(f"Dedup pass error: {e}")

    # Close-date enrichment: visit B&T detail pages for tenders missing close_date
    enriched_count = 0
    try:
        null_close_resp = supabase.table("tenders") \
            .select("id, source_url") \
            .eq("is_active", True) \
            .eq("source", "bidsandtenders") \
            .is_("close_date", "null") \
            .execute()
        if null_close_resp.data:
            # Only enrich tenders with detail page URLs (not list pages)
            to_enrich = [t for t in null_close_resp.data if t.get("source_url") and "/Detail/" in t["source_url"]]
            logger.info(f"Close-date enrichment: {len(to_enrich)} B&T tenders to check (of {len(null_close_resp.data)} with null close_date)")
            if to_enrich:
                from playwright_helper import playwright_browser, fetch_rendered
                async with playwright_browser() as browser:
                    for t in to_enrich[:50]:  # Cap at 50 per cycle
                        try:
                            html, blocked = await fetch_rendered(
                                browser, t["source_url"],
                                wait_selector="table, .tender-detail, .detail-info",
                                wait_timeout_ms=10000,
                                extra_wait_ms=1000,
                            )
                            if blocked:
                                continue
                            soup = BeautifulSoup(html, "html.parser")
                            # Look for close date in detail page
                            close_date = None
                            for label_text in ["closing date", "close date", "deadline", "submission deadline"]:
                                label = soup.find(string=re.compile(label_text, re.I))
                                if label:
                                    parent = label.parent
                                    if parent:
                                        # Check sibling or next element for date
                                        sibling = parent.find_next_sibling()
                                        if sibling:
                                            close_date = _parse_date(sibling.get_text(strip=True))
                                        if not close_date:
                                            # Try parent's text after the label
                                            full_text = parent.get_text(strip=True)
                                            after_label = full_text.split(label_text)[-1] if label_text in full_text.lower() else ""
                                            close_date = _parse_date(after_label.strip(": "))
                                    if close_date:
                                        break
                            if close_date:
                                supabase.table("tenders") \
                                    .update({"close_date": close_date}) \
                                    .eq("id", t["id"]) \
                                    .execute()
                                enriched_count += 1
                        except Exception as e:
                            logger.debug(f"Enrichment failed for {t['id']}: {e}")
                            continue
            logger.info(f"Close-date enrichment: updated {enriched_count} tenders with close dates")
    except Exception as e:
        logger.warning(f"Close-date enrichment error: {e}")

    logger.info(f"=== Scrape complete: {actual_inserted} new, {actual_updated} updated, {expired_count} expired, {refilter_count} refiltered, {dedup_count} deduped, {non_ontario_count} non-Ontario removed, {enriched_count} enriched in {elapsed:.1f}s ===")
    logger.info(
        f"Orchestrator internal counters: {total_inserted} new, {total_updated} updated "
        f"(DB truth: {actual_inserted}/{actual_updated})"
    )

    return {
        "total_found": total_found,
        "inserted": actual_inserted,
        "updated": actual_updated,
        "elapsed_seconds": round(elapsed, 1),
        "per_portal": per_portal,
        "federal_tenders": federal_tender_stats,
        "awards": award_stats,
    }


# Backwards-compat alias
async def run_daily_scrape(supabase=None, anthropic=None, **kwargs) -> dict:
    return await run_all_scrapers(supabase)


async def run_weekly_awards(supabase=None) -> dict:
    """
    Run the award scraper independently from the tender orchestrator.
    Designed for weekly cadence — separated to avoid OOM when Playwright is active.
    Skips if already run within the last 6 days.
    """
    if supabase is None:
        from core.db import get_supabase
        supabase = get_supabase()

    # Check last run — skip if within 6 days
    try:
        last_run = supabase.table("award_history") \
            .select("scraped_at") \
            .order("scraped_at", desc=True) \
            .limit(1) \
            .execute()
        if last_run.data:
            from datetime import datetime, timezone, timedelta
            last_ts = datetime.fromisoformat(last_run.data[0]["scraped_at"].replace("Z", "+00:00"))
            if datetime.now(timezone.utc) - last_ts < timedelta(days=6):
                logger.info("Award scraper: skipped (last run < 6 days ago)")
                return {"skipped": True, "last_run": last_ts.isoformat()}
    except Exception as e:
        logger.debug(f"Award scraper last-run check failed (proceeding): {e}")

    from scrapers.award_scraper import run_award_scraper
    stats = await run_award_scraper(supabase)
    logger.info(f"Weekly award scraper complete: {stats}")
    return stats
