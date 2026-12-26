from decimal import Decimal
from typing import Dict, Any, Optional, List
from code.models import FinancialProfile, Request
from code.optimizer import format_decimal


def _fmt_money(currency: str, amount: Decimal) -> str:
    d = Decimal(str(amount))
    if d == d.to_integral_value():
        return f"{currency} {int(d):,}"
    return f"{currency} {d:,.2f}"


def build_explanation(
    profile: FinancialProfile,
    request: Request,
    amount_safe: Decimal,
    status: str,
    method: str,
    best_plan: Optional[Dict[str, Any]],
    earliest_full: str,
    lowest_balance: Optional[Decimal],
) -> str:
    cur = profile.home_currency
    min_bal_s = _fmt_money(cur, profile.minimum_balance_to_keep)
    req_s = _fmt_money(cur, request.requested_amount)
    safe_s = _fmt_money(cur, amount_safe)
    due_s = request.desired_completion_date.isoformat() if request.desired_completion_date else "the deadline"

    if status == "affordable_now" and method == "full_payment":
        low_s = _fmt_money(cur, lowest_balance) if lowest_balance is not None else min_bal_s
        return (
            f"Pay {req_s} today. This keeps your balance at or above {low_s} "
            f"(minimum required: {min_bal_s}) over the next 90 days."
        )

    if status == "affordable_with_plan" and best_plan:
        sc_list: List[Dict[str, Any]] = best_plan.get("spending_changes", [])
        sc_clause = ""
        if sc_list:
            bits = []
            for ch in sc_list:
                desc = ch.get("description") or ch["target_event_id"]
                if ch["type"] == "stop":
                    bits.append(f"stop {desc} ({ch['target_event_id']})")
                else:
                    bits.append(
                        f"reduce {desc} ({ch['target_event_id']}) to {_fmt_money(cur, ch['new_amount'])}"
                    )
            sc_clause = "After you " + " and ".join(bits) + ", "

        if method == "full_payment":
            return (
                f"{sc_clause}pay {req_s} today. Without optional spending changes only {safe_s} is safe today, "
                f"but this plan keeps the {min_bal_s} minimum protected over 90 days."
            )

        if method == "partial_payment":
            rem = request.requested_amount - amount_safe
            return (
                f"Pay {safe_s} today and the remaining {_fmt_money(cur, rem)} on {earliest_full}. "
                f"This completes the full {req_s} request by {due_s} while keeping at least {min_bal_s} available."
            )

        if method == "installments":
            plan_dict = best_plan.get("plan", {})
            n = len(plan_dict)
            dates = sorted(plan_dict.keys())
            first_amt = _fmt_money(cur, plan_dict[dates[0]])
            total_s = _fmt_money(cur, best_plan.get("total_paid", request.requested_amount))
            if sc_clause:
                lead = f"{sc_clause}use"
            else:
                lead = "Use"
            if amount_safe >= request.requested_amount:
                detail = f"This matches your preferred payment methods and keeps your {min_bal_s} minimum protected."
            else:
                detail = f"Only {safe_s} is safe upfront today, and this plan protects your {min_bal_s} minimum."
            return f"{lead} {n} installments of {first_amt} starting {dates[0].isoformat()} (total {total_s}). {detail}"

    if status == "affordable_later" and method == "wait":
        return (
            f"Wait until {earliest_full}, then pay {req_s} in full. Only {safe_s} is safe today, "
            f"and paying sooner would dip below your {min_bal_s} minimum balance."
        )

    if amount_safe > Decimal("0"):
        return (
            f"Do not proceed with the {req_s} request by {due_s}. Although {safe_s} is safe today, "
            f"no eligible plan completes the full amount while protecting the {min_bal_s} minimum over 90 days."
        )
    return (
        f"Do not make this {req_s} payment by {due_s}. None of the available options keeps "
        f"your {min_bal_s} minimum balance protected over the next 90 days."
    )
