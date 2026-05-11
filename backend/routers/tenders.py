"""Tenders API router."""
import logging
from fastapi import APIRouter, Depends, Query, Header, HTTPException
from typing import Optional
from postgrest.exceptions import APIError
from core.db import get_supabase
from core.auth import get_current_company_id
from jose import jwt

logger = logging.getLogger(__name__)

router = APIRouter()

def get_optional_company_id(authorization: str = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        return None
    try:
        token = authorization.split(" ")[1]
        payload = jwt.decode(token, '', algorithms=["HS256", "RS256"], options={"verify_signature": False})
        clerk_user_id = payload.get("sub")
        if not clerk_user_id:
            return None
        supabase = get_supabase()
        member = supabase.table("team_members").select("company_id").eq("clerk_user_id", clerk_user_id).single().execute()
        return member.data["company_id"] if member.data else None
    except Exception:
        return None


# ── Static routes MUST come before /{tender_id} ──────────────────────────────

@router.get("/saved")
async def list_saved_tenders(
    company_id: str = Depends(get_current_company_id),
    supabase=Depends(get_supabase),
):
    """Return all saved tender IDs for the current company."""
    result = supabase.table("saved_tenders")\
        .select("tender_id")\
        .eq("company_id", company_id)\
        .execute()
    ids = [r["tender_id"] for r in (result.data or [])]
    return {"saved_ids": ids}


@router.post("/rescore")
async def rescore_tenders(
    authorization: str = Header(None),
    supabase=Depends(get_supabase),
):
    import time
    company_id = get_optional_company_id(authorization)
    if not company_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    from services.match_scoring import rescore_company
    start = time.time()
    result = await rescore_company(company_id, supabase)
    return {"scored": result.get("count", 0), "took_ms": int((time.time() - start) * 1000)}


# ── Collection route ──────────────────────────────────────────────────────────

@router.get("/")
async def list_tenders(
    building_type: Optional[str] = None,
    city: Optional[str] = None,
    assessment: Optional[str] = None,
    tab: str = "all",
    search: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=50, le=200),
    # Legacy single-request limit (kept for backward compat — ignored when page is used)
    limit: Optional[int] = Query(default=None, le=200),
    authorization: str = Header(None),
    supabase=Depends(get_supabase),
):
    # If caller passes ?limit=N without page, treat as per_page for backward compat
    effective_per_page = limit if (limit is not None and page == 1) else per_page
    offset = (page - 1) * effective_per_page

    company_id = get_optional_company_id(authorization)

    # If company has matches, use them (paginated)
    if company_id:
        try:
            matches_q = supabase.table("tender_matches")\
                .select("*, tenders(*)")\
                .eq("company_id", company_id)

            if tab == "dismissed":
                matches_q = matches_q.eq("status", "dismissed")
            else:
                matches_q = matches_q.neq("status", "dismissed")

            if assessment:
                matches_q = matches_q.eq("bid_assessment", assessment)

            # Fetch all matches so we can filter + sort client-side (match table is bounded per company)
            result = matches_q.limit(500).execute()

            tenders = []
            for match in (result.data or []):
                tender = match.get("tenders", {})
                if not tender or not tender.get("is_active", True):
                    continue
                if building_type and tender.get("building_type") != building_type:
                    continue
                if city and city.lower() not in (tender.get("city") or "").lower():
                    continue
                if search:
                    s = search.lower()
                    if not any(s in (tender.get(f) or "").lower() for f in ["title", "buyer_name", "city", "summary"]):
                        continue
                tenders.append({
                    **tender,
                    "match_score": match.get("match_score"),
                    "match_reasons": match.get("match_reasons", []),
                    "disqualified": match.get("disqualified", False),
                    "bid_assessment": match.get("bid_assessment", "review"),
                    "assessment_notes": match.get("assessment_notes", []),
                    "status": match.get("status", "new"),
                })

            assessment_order = {"strong": 0, "review": 1, "caution": 2}
            tenders.sort(key=lambda t: (
                1 if t.get("disqualified") else 0,
                assessment_order.get(t.get("bid_assessment"), 2),
                t.get("close_date") or "9999",
            ))
            total = len(tenders)
            page_slice = tenders[offset: offset + effective_per_page]
            return {
                "tenders": page_slice,
                "count": len(page_slice),
                "total": total,
                "page": page,
                "pages": max(1, (total + effective_per_page - 1) // effective_per_page),
            }
        except Exception as e:
            logger.exception("tender_matches query failed for company_id=%s", company_id)

    # Fallback: paginated query directly from tenders table
    q = supabase.table("tenders").select("*", count="exact").eq("is_active", True)

    if building_type:
        q = q.eq("building_type", building_type)
    if search:
        q = q.ilike("title", f"%{search}%")

    q = q.order("close_date", desc=False).range(offset, offset + effective_per_page - 1)
    result = q.execute()
    total = result.count or 0

    tenders = []
    for t in (result.data or []):
        tenders.append({
            **t,
            "match_score": None,
            "match_reasons": [],
            "bid_assessment": "review",
            "assessment_notes": [],
            "status": "new",
        })

    return {
        "tenders": tenders,
        "count": len(tenders),
        "total": total,
        "page": page,
        "pages": max(1, (total + effective_per_page - 1) // effective_per_page),
    }


# ── Parameterised routes ──────────────────────────────────────────────────────

@router.get("/{tender_id}")
async def get_tender(
    tender_id: str,
    authorization: str = Header(None),
    supabase=Depends(get_supabase),
):
    company_id = get_optional_company_id(authorization)
    tender = supabase.table("tenders").select("*").eq("id", tender_id).single().execute()
    if not tender.data:
        raise HTTPException(status_code=404, detail="Tender not found")

    match = None
    if company_id:
        try:
            m = supabase.table("tender_matches").select("*").eq("tender_id", tender_id).eq("company_id", company_id).single().execute()
            match = m.data
        except APIError as e:
            # PGRST116 = .single() found no rows — expected when company has no match for this tender
            if "PGRST116" not in str(e):
                logger.warning("Unexpected error fetching tender match for tender=%s company=%s: %s", tender_id, company_id, e)
        except Exception as e:
            logger.warning("Unexpected error fetching tender match for tender=%s company=%s: %s", tender_id, company_id, e)

    awards = supabase.table("award_history").select("monthly_value").eq("building_type", tender.data.get("building_type")).not_.is_("monthly_value", "null").limit(50).execute()
    award_values = sorted([a["monthly_value"] for a in (awards.data or []) if a["monthly_value"]])
    award_comps = None
    if award_values:
        mid = len(award_values) // 2
        award_comps = {"count": len(award_values), "median": award_values[mid], "range_min": award_values[int(len(award_values)*0.25)], "range_max": award_values[int(len(award_values)*0.75)]}

    return {**tender.data, "match": match, "award_comps": award_comps}


@router.patch("/{tender_id}/status")
async def update_tender_status(
    tender_id: str,
    body: dict,
    authorization: str = Header(None),
    supabase=Depends(get_supabase),
):
    company_id = get_optional_company_id(authorization)
    if not company_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    status = body.get("status")
    if status not in ["new","saved","dismissed","bidding","submitted","won","lost"]:
        raise HTTPException(status_code=400, detail="Invalid status")
    supabase.table("tender_matches").update({"status": status}).eq("tender_id", tender_id).eq("company_id", company_id).execute()
    return {"ok": True}


@router.post("/{tender_id}/save")
async def save_tender(
    tender_id: str,
    company_id: str = Depends(get_current_company_id),
    supabase=Depends(get_supabase),
):
    """Save a tender for the current company."""
    try:
        supabase.table("saved_tenders").upsert(
            {"company_id": company_id, "tender_id": tender_id},
            on_conflict="company_id,tender_id",
        ).execute()
    except Exception:
        pass
    return {"ok": True, "saved": True}


@router.delete("/{tender_id}/save")
async def unsave_tender(
    tender_id: str,
    company_id: str = Depends(get_current_company_id),
    supabase=Depends(get_supabase),
):
    """Remove a saved tender for the current company."""
    supabase.table("saved_tenders")\
        .delete()\
        .eq("company_id", company_id)\
        .eq("tender_id", tender_id)\
        .execute()
    return {"ok": True, "saved": False}
