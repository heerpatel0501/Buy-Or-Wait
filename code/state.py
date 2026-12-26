import calendar
import copy
import statistics
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import List, Dict, Any, Optional

import pandas as pd
from code.models import FinancialEvent, Request, FinancialProfile


def add_months_clamped(d: date, months: int, dom: int) -> date:
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    last_day = calendar.monthrange(y, m)[1]
    return date(y, m, min(dom, last_day))


def _is_ended_income_desc(desc: str) -> bool:
    dl = (desc or "").lower()
    return any(
        token in dl
        for token in (
            "final ",
            "final employer",
            "seasonal contract",
            "temporary assignment",
            "ended",
            "severance",
            "one-time",
            "one-off",
            "arrears",
            "prorated",
            "bonus",
            "prize",
            "reimbursement",
        )
    )


def _is_variable_gig_desc(desc: str) -> bool:
    dl = (desc or "").lower()
    return any(
        token in dl
        for token in (
            "platform payout",
            "weekly app earnings",
            "task marketplace",
            "driver platform",
            "delivery platform",
            "gig ",
        )
    )


class FinancialStateLayer:
    def __init__(self, exchange_rates_df=None):
        self.exchange_rates_df = exchange_rates_df if exchange_rates_df is not None else pd.DataFrame()

    def reconstruct(
        self,
        resolved_events: List[FinancialEvent],
        request: Request,
        profile: FinancialProfile,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        meta = metadata or {}
        ended_income_cats = set(meta.get("ended_income_categories", set()))
        income_overrides = meta.get("income_overrides", [])
        pct_adjustments = meta.get("percentage_adjustments", [])

        rd = request.request_date
        end_d = rd + timedelta(days=90)
        hc = profile.home_currency

        # Collect percentage multipliers per category (e.g., renewed lease rent +12%)
        cat_multipliers: Dict[str, Decimal] = {}
        for adj in pct_adjustments:
            cat = str(adj.get("category") or "").strip().lower()
            pct = adj.get("percentage_change")
            if cat and pct is not None:
                cat_multipliers[cat] = cat_multipliers.get(cat, Decimal("1")) * (
                    Decimal("1") + (Decimal(str(pct)) / Decimal("100"))
                )

        # Build explicit future & past-pending event list (never mutate input objects!)
        explicit_future: List[FinancialEvent] = []
        unresolved_blank_events: List[str] = []
        has_final_income_marker = False

        for e in resolved_events:
            status = str(e.status).lower()
            etype = str(e.event_type).lower()
            if status in ("failed", "cancelled", "unrealized"):
                continue
            if etype == "investment_valuation" or e.direction == "non_cash":
                continue
            if e.direction == "credit" and _is_ended_income_desc(e.description) and "final" in (e.description or "").lower():
                has_final_income_marker = True
            if e.has_blank_amount:
                unresolved_blank_events.append(e.event_id)
                continue

            eff_date = e.settlement_date or e.event_date
            if status == "pending":
                # Pending credits MUST be ignored per 90-day safety check
                if e.direction == "credit":
                    continue
                # Pending debits dated <= request_date still reserve cash!
                target_d = eff_date if eff_date >= rd else rd
                if target_d <= end_d:
                    cloned = copy.deepcopy(e)
                    cloned.amount = self._convert(e.amount, e.currency, hc, eff_date)
                    cloned.currency = hc
                    cloned.event_date = target_d
                    explicit_future.append(cloned)
            elif status in ("scheduled", "confirmed"):
                target_d = eff_date if (e.direction == "debit" and eff_date < rd) else eff_date
                if rd <= target_d <= end_d:
                    cloned = copy.deepcopy(e)
                    cloned.amount = self._convert(e.amount, e.currency, hc, eff_date)
                    cloned.currency = hc
                    cloned.event_date = target_d
                    explicit_future.append(cloned)

        # Separate settled historical events (<= request_date)
        exp_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        inc_groups: Dict[tuple, List[Dict[str, Any]]] = defaultdict(list)
        inc_by_cat: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

        for e in resolved_events:
            status = str(e.status).lower()
            etype = str(e.event_type).lower()
            if status != "settled":
                continue
            if etype in ("investment_purchase", "investment_sale", "investment_valuation", "refund"):
                continue
            if e.direction == "non_cash" or e.has_blank_amount:
                continue
            if e.event_date > rd:
                continue

            rate_dt = e.settlement_date or e.event_date
            converted_amt = self._convert(e.amount, e.currency, hc, rate_dt)
            min_amt = (
                self._convert(e.minimum_allowed_amount, e.currency, hc, rate_dt)
                if e.minimum_allowed_amount is not None
                else None
            )
            entry = {
                "event": e,
                "date": e.event_date,
                "amount": converted_amt,
                "min_amt": min_amt,
                "cat": str(e.category).strip(),
                "desc": str(e.description).strip(),
                "flex": str(e.flexibility).strip(),
            }
            if e.direction == "debit":
                # Group expenses by CATEGORY (fixes rotating description double-counting!)
                exp_groups[entry["cat"]].append(entry)
            elif e.direction == "credit":
                inc_groups[(entry["cat"], entry["desc"])].append(entry)
                inc_by_cat[entry["cat"]].append(entry)

        # Explicit future incomes/expenses lookup for per-occurrence deduplication
        explicit_inc_events = [e for e in explicit_future if e.direction == "credit"]
        explicit_exp_events = [e for e in explicit_future if e.direction == "debit"]

        # Helper to generate occurrence dates for a recurring stream
        def build_schedule(last_date: date, med_gap: float, dom: int, is_monthly: bool) -> List[date]:
            dates: List[date] = []
            if is_monthly:
                k = 1
                while True:
                    nd = add_months_clamped(last_date, k, dom)
                    if nd > end_d:
                        break
                    if nd >= rd:
                        dates.append(nd)
                    k += 1
            else:
                step = max(1, round(med_gap))
                nd = last_date + timedelta(days=step)
                while nd < rd:
                    nd += timedelta(days=step)
                while nd <= end_d:
                    dates.append(nd)
                    nd += timedelta(days=step)
            return dates

        # Reconstruct recurring EXPENSES by category
        recurring_expenses: List[Dict[str, Any]] = []
        for cat, items in exp_groups.items():
            if len(items) < 2:
                continue
            items.sort(key=lambda x: x["date"])
            dates = [x["date"] for x in items]
            gaps = [(dates[i] - dates[i - 1]).days for i in range(1, len(dates))]
            if not gaps:
                continue
            med_gap = float(statistics.median(gaps))
            if not (4.0 <= med_gap <= 35.0):
                continue

            is_monthly = 27.0 <= med_gap <= 32.0
            # Skip stale/stopped expenses
            if (rd - dates[-1]).days > max(45, round(1.8 * med_gap)):
                continue

            dom = round(statistics.median(d.day for d in dates))
            avg_amt = (sum((x["amount"] for x in items), Decimal("0")) / Decimal(len(items))).quantize(Decimal("0.01"))
            mult = cat_multipliers.get(cat.lower(), Decimal("1"))
            if mult != Decimal("1"):
                avg_amt = (avg_amt * mult).quantize(Decimal("0.01"))

            # Prefer the most recent flexible event in this category as target_event_id
            flex_items = [x for x in items if x["flex"] in ("stoppable", "reducible", "reducible_or_stoppable")]
            rep_item = flex_items[-1] if flex_items else items[-1]

            sched_dates = build_schedule(dates[-1], med_gap, dom, is_monthly)
            # Deduplicate per occurrence date against explicit future debits of the same category
            tol = 12 if is_monthly else max(2, round(med_gap / 2))
            dedup_dates = [
                d
                for d in sched_dates
                if not any(
                    str(xe.category).strip().lower() == cat.lower() and abs((d - xe.event_date).days) <= tol
                    for xe in explicit_exp_events
                )
            ]
            if not dedup_dates:
                continue

            recurring_expenses.append({
                "description": rep_item["desc"],
                "direction": "debit",
                "category": cat,
                "flexibility": rep_item["flex"],
                "amount": avg_amt,
                "frequency_days": 30 if is_monthly else max(1, round(med_gap)),
                "is_monthly": is_monthly,
                "day_of_month": dom,
                "next_date": dedup_dates[0],
                "scheduled_dates": dedup_dates,
                "last_event_id": rep_item["event"].event_id,
                "minimum_allowed_amount": rep_item["min_amt"],
            })

        # Reconstruct recurring INCOMES carefully
        recurring_incomes: List[Dict[str, Any]] = []
        salary_override = None
        salary_delay_date = None
        for ov in income_overrides:
            if ov.get("type") in ("update_amount", "add_income", "confirm_income") and ov.get("is_recurring"):
                salary_override = ov
            elif ov.get("type") == "delay" and ov.get("date"):
                salary_delay_date = ov["date"]

        # Case 1: Explicit scheduled/confirmed future salary exists -> project it forward monthly!
        # (Fixes user_01 with 1 prorated historical salary + 1 scheduled future salary!)
        if explicit_inc_events:
            for xe in explicit_inc_events:
                dl = (xe.description or "").lower()
                is_salary_like = (
                    str(xe.category).strip().lower() == "salary"
                    or "salary" in dl
                    or "payroll" in dl
                )
                if not is_salary_like:
                    continue
                if str(xe.category).strip().lower() in {c.lower() for c in ended_income_cats}:
                    continue
                dom = xe.event_date.day
                # Project months 2, 3, ... after the explicit future event date
                extra_dates = build_schedule(xe.event_date, 30.0, dom, True)
                extra_dates = [
                    d for d in extra_dates
                    if not any(abs((d - ox.event_date).days) <= 12 for ox in explicit_inc_events)
                ]
                if extra_dates:
                    recurring_incomes.append({
                        "description": xe.description,
                        "direction": "credit",
                        "category": xe.category,
                        "flexibility": "fixed",
                        "amount": xe.amount,
                        "frequency_days": 30,
                        "is_monthly": True,
                        "day_of_month": dom,
                        "next_date": extra_dates[0],
                        "scheduled_dates": extra_dates,
                        "last_event_id": xe.event_id,
                        "minimum_allowed_amount": None,
                    })
        # Case 2: No explicit future income -> infer from settled history ONLY when ongoing & reliable
        elif not has_final_income_marker:
            # First try exact (category, description) streams (distinguishes stopped secondary income!)
            used_cats = set()
            for (cat, desc), items in inc_groups.items():
                if cat.lower() in {c.lower() for c in ended_income_cats}:
                    continue
                if _is_ended_income_desc(desc) or _is_variable_gig_desc(desc):
                    continue
                if len(items) < 2:
                    continue
                items.sort(key=lambda x: x["date"])
                dates = [x["date"] for x in items]
                gaps = [(dates[i] - dates[i - 1]).days for i in range(1, len(dates))]
                med_gap = float(statistics.median(gaps))
                if not (25.0 <= med_gap <= 35.0):
                    continue
                if (rd - dates[-1]).days > 38:
                    continue
                dom = salary_delay_date.day if salary_delay_date else round(statistics.median(d.day for d in dates))
                amt = Decimal(str(statistics.median(x["amount"] for x in items))).quantize(Decimal("0.01"))
                if salary_override and salary_override.get("amount") is not None:
                    amt = self._convert(
                        Decimal(str(salary_override["amount"])),
                        salary_override.get("currency") or hc,
                        hc,
                        dates[-1],
                    )
                sched_dates = build_schedule(dates[-1], med_gap, dom, True)
                if sched_dates:
                    used_cats.add(cat)
                    recurring_incomes.append({
                        "description": desc,
                        "direction": "credit",
                        "category": cat,
                        "flexibility": "fixed",
                        "amount": amt,
                        "frequency_days": 30,
                        "is_monthly": True,
                        "day_of_month": dom,
                        "next_date": sched_dates[0],
                        "scheduled_dates": sched_dates,
                        "last_event_id": items[-1]["event"].event_id,
                        "minimum_allowed_amount": None,
                    })

            # Fallback for regular mixed-description non-gig incomes (e.g., user_09 retainer + project every ~15 days)
            for cat, items in inc_by_cat.items():
                if cat in used_cats or cat.lower() in {c.lower() for c in ended_income_cats}:
                    continue
                clean_items = [
                    x for x in items
                    if not _is_ended_income_desc(x["desc"]) and not _is_variable_gig_desc(x["desc"])
                ]
                if len(clean_items) < 4:
                    continue
                clean_items.sort(key=lambda x: x["date"])
                dates = [x["date"] for x in clean_items]
                gaps = [(dates[i] - dates[i - 1]).days for i in range(1, len(dates))]
                med_gap = float(statistics.median(gaps))
                if not (7.0 <= med_gap <= 35.0):
                    continue
                # Check regularity (reject sporadic/random one-offs)
                max_gap = max(gaps)
                if max_gap > max(40, round(2.2 * med_gap)):
                    continue
                if (rd - dates[-1]).days > max(38, round(1.8 * med_gap)):
                    continue
                is_monthly = 27.0 <= med_gap <= 32.0
                dom = round(statistics.median(d.day for d in dates))
                amt = Decimal(str(statistics.median(x["amount"] for x in clean_items))).quantize(Decimal("0.01"))
                sched_dates = build_schedule(dates[-1], med_gap, dom, is_monthly)
                if sched_dates:
                    recurring_incomes.append({
                        "description": clean_items[-1]["desc"],
                        "direction": "credit",
                        "category": cat,
                        "flexibility": "fixed",
                        "amount": amt,
                        "frequency_days": 30 if is_monthly else max(1, round(med_gap)),
                        "is_monthly": is_monthly,
                        "day_of_month": dom,
                        "next_date": sched_dates[0],
                        "scheduled_dates": sched_dates,
                        "last_event_id": clean_items[-1]["event"].event_id,
                        "minimum_allowed_amount": None,
                    })

        return {
            "recurring_expenses": recurring_expenses,
            "recurring_incomes": recurring_incomes,
            "explicit_future_events": explicit_future,
            "unresolved_blank_events": unresolved_blank_events,
        }

    def _convert(self, amount, from_currency, to_currency, rate_date):
        if amount is None or amount == Decimal("0.0"):
            return Decimal("0.0")
        if from_currency == to_currency:
            return amount
        if self.exchange_rates_df is None or self.exchange_rates_df.empty:
            raise ValueError(f"Missing exchange rate for {from_currency} to {to_currency} on {rate_date}")
        rates = self.exchange_rates_df
        rd_str = rate_date.strftime("%Y-%m-%d")
        match = rates[
            (rates["rate_date"] == rd_str)
            & (rates["from_currency"] == from_currency)
            & (rates["to_currency"] == to_currency)
        ]
        if not match.empty:
            rate = Decimal(str(match.iloc[0]["rate"]))
            return (amount * rate).quantize(Decimal("0.01"))
        raise ValueError(f"Missing exchange rate for {from_currency} to {to_currency} on {rd_str}")
