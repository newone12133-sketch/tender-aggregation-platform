from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional

# RATE CONSTANTS — Ontario 2026
# Verified 2026-05-04 against authoritative public sources (links below each constant).
# When updating: also update the ontario_rates DB table, the landing page
# (frontend/app/(public)/landing/page.jsx), and test expectations
# (backend/tests/test_pricing.py).
# Recommend annual review every January 1st and when ESA changes (Oct 1).

@dataclass(frozen=True)
class OntarioRates:
    # ESA general minimum wage (Ontario)
    # Effective Oct 1, 2025 → Sep 30, 2026: $17.60/hr
    # Effective Oct 1, 2026 onward: $17.95/hr
    # Source: ontario.ca/document/your-guide-employment-standards-act-0/minimum-wage
    minimum_wage: float = 17.60
    minimum_wage_oct: float = 17.95

    # CPP YMPE (yearly maximum pensionable earnings) — 2026
    # Source: canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/payroll-deductions-contributions/canada-pension-plan-cpp/cpp-contribution-rates-maximums-exemptions
    cpp_ympe: float = 74_600.0
    cpp_basic_exemption: float = 3_500.0
    # CPP employer + employee rate: 5.95% each for 2026
    cpp_employee_rate: float = 0.0595
    cpp_employer_rate: float = 0.0595

    # CPP2 (Second Additional CPP) — 4% on earnings between YMPE and YAMPE
    # Source: canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/payroll-deductions-contributions/canada-pension-plan-cpp/cpp2-background
    cpp2_rate: float = 0.04
    cpp2_yampe: float = 85_000.0

    # EI — 2026
    # Employee rate: 1.63% on earnings up to $68,900 MIE
    # Employer rate: 1.63% × 1.4 = 2.282%
    # Source: canada.ca/en/employment-social-development/programs/ei/ei-list/reports/premium/rates2026.html
    ei_max_insurable: float = 68_900.0
    ei_employee_rate: float = 0.0163
    ei_employer_multiplier: float = 1.4

    # Vacation pay — ESA s.33: 4% for first 5 years of service
    # Source: ontario.ca/document/your-guide-employment-standards-act-0/vacation
    vacation_pay_rate: float = 0.04

    # WSIB Rate 631 (Building Services) — 1.69%
    # WSIB class-specific rates require login; 1.69% is the canonical value
    # for Rate 631. Average across all Ontario classes is $1.23/$100 for 2026.
    # Source: wsib.ca/en/2026premiumrates (login required for class-specific)
    wsib_rate: float = 0.0169

    # Ontario Employer Health Tax — tiered, exempt under $1M annual payroll
    # Most cleaning SMBs fall under the exemption (effective rate 0%)
    # Source: ontario.ca/document/employer-health-tax-eht
    eht_rate: float = 0.0

    # Stat holiday pay: 9 ESA stat days / 260 working days = 3.46%
    # Source: ontario.ca/document/your-guide-employment-standards-act-0/public-holidays
    stat_holiday_rate: float = 0.0346

    overhead_rate: float = 0.15
    target_margin: float = 0.12

ONTARIO_RATES_2026 = OntarioRates()

@dataclass
class ContractScope:
    hours_per_week: float
    num_workers: int
    contract_weeks: int
    hourly_rate: Optional[float] = None
    include_supplies: bool = True
    supplies_cost_per_week: float = 0.0
    include_equipment_amortization: bool = False
    equipment_total_cost: float = 0.0
    notes: str = ""
    contract_start_date: Optional[str] = None
    include_cpp2: bool = False
    vacation_pay_rate_override: Optional[float] = None

@dataclass
class EmployerPayrollCost:
    gross_wages: float = 0.0
    cpp_employer: float = 0.0
    ei_employer: float = 0.0
    vacation_pay: float = 0.0
    wsib: float = 0.0
    eht: float = 0.0
    stat_holiday: float = 0.0

    @property
    def total(self) -> float:
        return self.gross_wages + self.cpp_employer + self.ei_employer + self.vacation_pay + self.wsib + self.eht + self.stat_holiday

@dataclass
class PricingResult:
    per_worker_payroll: EmployerPayrollCost = field(default_factory=EmployerPayrollCost)
    total_direct_labour: float = 0.0
    total_supplies: float = 0.0
    total_equipment_amortization: float = 0.0
    overhead_cost: float = 0.0
    subtotal_before_margin: float = 0.0
    margin_amount: float = 0.0
    total_contract_price: float = 0.0
    total_contract_price_hst: float = 0.0
    effective_hourly_rate: float = 0.0
    total_billable_hours: float = 0.0
    contract_weeks: int = 0
    num_workers: int = 0
    hourly_rate_used: float = 0.0
    rates_snapshot: Optional[OntarioRates] = None

    def to_dict(self) -> dict:
        return {
            "per_worker_payroll": {
                "gross_wages": round(self.per_worker_payroll.gross_wages, 2),
                "cpp_employer": round(self.per_worker_payroll.cpp_employer, 2),
                "ei_employer": round(self.per_worker_payroll.ei_employer, 2),
                "vacation_pay": round(self.per_worker_payroll.vacation_pay, 2),
                "wsib": round(self.per_worker_payroll.wsib, 2),
                "eht": round(self.per_worker_payroll.eht, 2),
                "stat_holiday": round(self.per_worker_payroll.stat_holiday, 2),
                "total": round(self.per_worker_payroll.total, 2),
            },
            "total_direct_labour": round(self.total_direct_labour, 2),
            "total_supplies": round(self.total_supplies, 2),
            "total_equipment_amortization": round(self.total_equipment_amortization, 2),
            "overhead_cost": round(self.overhead_cost, 2),
            "subtotal_before_margin": round(self.subtotal_before_margin, 2),
            "margin_amount": round(self.margin_amount, 2),
            "total_contract_price": round(self.total_contract_price, 2),
            "total_contract_price_hst": round(self.total_contract_price_hst, 2),
            "effective_hourly_rate": round(self.effective_hourly_rate, 2),
            "total_billable_hours": round(self.total_billable_hours, 2),
            "contract_weeks": self.contract_weeks,
            "num_workers": self.num_workers,
            "hourly_rate_used": round(self.hourly_rate_used, 2),
            "rates_year": 2026,
        }

def _calc_cpp_employer(annual_gross: float, rates: OntarioRates) -> float:
    pensionable = min(annual_gross, rates.cpp_ympe) - rates.cpp_basic_exemption
    return max(pensionable, 0.0) * rates.cpp_employer_rate

def _calc_cpp2_employer(annual_gross: float, rates: OntarioRates) -> float:
    cpp2_pensionable = min(annual_gross, rates.cpp2_yampe) - rates.cpp_ympe
    return max(cpp2_pensionable, 0.0) * rates.cpp2_rate

def _calc_ei_employer(annual_gross: float, rates: OntarioRates) -> float:
    return min(annual_gross, rates.ei_max_insurable) * rates.ei_employee_rate * rates.ei_employer_multiplier

def _calc_wsib(annual_gross: float, rates: OntarioRates) -> float:
    return annual_gross * rates.wsib_rate

def _effective_min_wage(rates: OntarioRates, contract_start_date: Optional[str] = None) -> float:
    if contract_start_date and contract_start_date >= "2026-10-01":
        return rates.minimum_wage_oct
    return rates.minimum_wage

def calculate_contract_price(scope: ContractScope, rates: OntarioRates = ONTARIO_RATES_2026) -> PricingResult:
    min_wage = _effective_min_wage(rates, scope.contract_start_date)
    hourly_rate = scope.hourly_rate if scope.hourly_rate else min_wage
    if hourly_rate < min_wage:
        raise ValueError(f"Hourly rate ${hourly_rate:.2f} is below minimum wage ${min_wage:.2f}.")

    total_hours_per_worker = scope.hours_per_week * scope.contract_weeks
    annual_gross_per_worker = total_hours_per_worker * hourly_rate

    # Vacation and stat holiday pay are pensionable/insurable earnings in
    # Canadian payroll, so CPP/EI/WSIB must be computed on the burdened base.
    vac_rate = scope.vacation_pay_rate_override if scope.vacation_pay_rate_override is not None else rates.vacation_pay_rate
    vacation_pay = annual_gross_per_worker * vac_rate
    stat_holiday = annual_gross_per_worker * rates.stat_holiday_rate
    burdened_base = annual_gross_per_worker + vacation_pay + stat_holiday

    cpp2 = _calc_cpp2_employer(burdened_base, rates) if scope.include_cpp2 else 0.0

    per_worker = EmployerPayrollCost(
        gross_wages=annual_gross_per_worker,
        cpp_employer=_calc_cpp_employer(burdened_base, rates) + cpp2,
        ei_employer=_calc_ei_employer(burdened_base, rates),
        vacation_pay=vacation_pay,
        wsib=_calc_wsib(burdened_base, rates),
        eht=burdened_base * rates.eht_rate,
        stat_holiday=stat_holiday,
    )

    total_direct_labour = per_worker.total * scope.num_workers
    total_supplies = scope.supplies_cost_per_week * scope.contract_weeks if scope.include_supplies else 0.0
    total_equipment = scope.equipment_total_cost if scope.include_equipment_amortization else 0.0
    overhead = total_direct_labour * rates.overhead_rate
    subtotal = total_direct_labour + total_supplies + total_equipment + overhead
    margin = subtotal * rates.target_margin
    contract_price = subtotal + margin
    total_billable_hours = scope.hours_per_week * scope.contract_weeks * scope.num_workers

    return PricingResult(
        per_worker_payroll=per_worker,
        total_direct_labour=total_direct_labour,
        total_supplies=total_supplies,
        total_equipment_amortization=total_equipment,
        overhead_cost=overhead,
        subtotal_before_margin=subtotal,
        margin_amount=margin,
        total_contract_price=contract_price,
        total_contract_price_hst=contract_price * 1.13,
        effective_hourly_rate=contract_price / total_billable_hours if total_billable_hours > 0 else 0.0,
        total_billable_hours=total_billable_hours,
        contract_weeks=scope.contract_weeks,
        num_workers=scope.num_workers,
        hourly_rate_used=hourly_rate,
        rates_snapshot=rates,
    )

def calculate_from_dict(payload: dict) -> dict:
    scope = ContractScope(
        hours_per_week=float(payload["hours_per_week"]),
        num_workers=int(payload["num_workers"]),
        contract_weeks=int(payload.get("contract_weeks", 52)),
        hourly_rate=float(payload["hourly_rate"]) if payload.get("hourly_rate") else None,
        include_supplies=bool(payload.get("include_supplies", True)),
        supplies_cost_per_week=float(payload.get("supplies_cost_per_week", 0.0)),
        include_equipment_amortization=bool(payload.get("include_equipment_amortization", False)),
        equipment_total_cost=float(payload.get("equipment_total_cost", 0.0)),
        notes=str(payload.get("notes", "")),
    )
    return calculate_contract_price(scope).to_dict()

def calculate_calculator_estimate(
    sqft: float,
    prod_rate_sqft_hr: float,
    freq_per_week: int,
    hourly_wage: float,
    supply_cost_per_sqft_week: float,
    equipment_monthly: float,
    overhead_pct: float,
    margin_pct: float,
    rates: OntarioRates = ONTARIO_RATES_2026,
    contract_start_date: Optional[str] = None,
    include_cpp2: bool = False,
    vacation_pct: Optional[float] = None,
) -> dict:
    """Calculator-style estimate using proper burdened-base payroll math.

    This function is the canonical server-side calculator.  The dashboard
    frontend replicates the same arithmetic client-side for instant slider
    feedback; parity is enforced by ``TestClientServerParity`` in the test
    suite.
    """
    min_wage = _effective_min_wage(rates, contract_start_date)
    wage = max(hourly_wage, min_wage)

    monthly_hours = (sqft / prod_rate_sqft_hr) * freq_per_week * 4.33
    gross_monthly = monthly_hours * wage

    vac_rate = vacation_pct if vacation_pct is not None else rates.vacation_pay_rate
    vacation_monthly = gross_monthly * vac_rate
    stat_monthly = gross_monthly * rates.stat_holiday_rate
    burdened_monthly = gross_monthly + vacation_monthly + stat_monthly

    # Annualize for CPP/EI cap checks
    burdened_annual = burdened_monthly * 12

    cpp_monthly = _calc_cpp_employer(burdened_annual, rates) / 12
    cpp2_monthly = _calc_cpp2_employer(burdened_annual, rates) / 12 if include_cpp2 else 0.0
    ei_monthly = _calc_ei_employer(burdened_annual, rates) / 12
    wsib_monthly = burdened_monthly * rates.wsib_rate
    eht_monthly = burdened_monthly * rates.eht_rate

    loaded_monthly_labour = (
        burdened_monthly + cpp_monthly + cpp2_monthly
        + ei_monthly + wsib_monthly + eht_monthly
    )
    loaded_hourly = loaded_monthly_labour / monthly_hours if monthly_hours > 0 else 0.0

    supply_monthly = sqft * supply_cost_per_sqft_week * 4.33
    subtotal = loaded_monthly_labour + supply_monthly + equipment_monthly
    overhead = subtotal * overhead_pct
    pre_margin = subtotal + overhead
    monthly_total = pre_margin * (1 + margin_pct)
    annual = monthly_total * 12
    per_sqft = annual / sqft if sqft > 0 else 0.0

    return {
        "monthly_total": round(monthly_total, 2),
        "annual_total": round(annual, 2),
        "per_sqft_annual": round(per_sqft, 4),
        "loaded_hourly": round(loaded_hourly, 4),
        "monthly_hours": round(monthly_hours, 2),
        "breakdown": {
            "base_wage": round(wage, 2),
            "min_wage_applied": round(min_wage, 2),
            "gross_monthly": round(gross_monthly, 2),
            "vacation_monthly": round(vacation_monthly, 2),
            "stat_holiday_monthly": round(stat_monthly, 2),
            "cpp_monthly": round(cpp_monthly, 2),
            "cpp2_monthly": round(cpp2_monthly, 2),
            "ei_monthly": round(ei_monthly, 2),
            "wsib_monthly": round(wsib_monthly, 2),
            "eht_monthly": round(eht_monthly, 2),
            "loaded_monthly_labour": round(loaded_monthly_labour, 2),
            "supply_monthly": round(supply_monthly, 2),
            "equipment_monthly": round(equipment_monthly, 2),
            "subtotal": round(subtotal, 2),
            "overhead": round(overhead, 2),
            "pre_margin": round(pre_margin, 2),
            "margin_amount": round(monthly_total - pre_margin, 2),
        },
        "rates_used": {
            "minimum_wage": min_wage,
            "cpp_rate": rates.cpp_employer_rate,
            "cpp_ympe": rates.cpp_ympe,
            "cpp_basic_exemption": rates.cpp_basic_exemption,
            "cpp2_rate": rates.cpp2_rate if include_cpp2 else 0.0,
            "cpp2_yampe": rates.cpp2_yampe if include_cpp2 else 0.0,
            "ei_employee_rate": rates.ei_employee_rate,
            "ei_employer_multiplier": rates.ei_employer_multiplier,
            "ei_max_insurable": rates.ei_max_insurable,
            "wsib_rate": rates.wsib_rate,
            "vacation_pct": vac_rate,
            "stat_holiday_rate": rates.stat_holiday_rate,
            "eht_rate": rates.eht_rate,
        },
    }


# Backwards-compatibility aliases — routers import these old names
PricingInput      = ContractScope
calculate_pricing = calculate_contract_price
