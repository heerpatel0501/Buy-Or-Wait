from datetime import date
from decimal import Decimal
from typing import Dict, Any, Optional, List

from code.models import Request, PaymentOption
from code.simulator import Simulator


class Verifier:
    def __init__(
        self,
        simulator: Simulator,
        request: Request,
        payment_options: Optional[List[PaymentOption]] = None,
    ):
        self.simulator = simulator
        self.request = request
        self.payment_options = payment_options or []

    def verify(self, output_row: Dict[str, str], best_plan: Optional[Dict[str, Any]]) -> bool:
        try:
            amt_safe = Decimal(str(output_row["amount_safe_to_pay"]))
            if not (Decimal("0") <= amt_safe <= self.request.requested_amount):
                return False

            status = output_row["affordability_status"]
            method = output_row.get("recommended_payment_method", "")
            plan_str = output_row.get("payment_plan", "")
            ed_str = output_row.get("earliest_date_for_full_payment", "")
            sc_str = output_row.get("spending_changes_needed", "none")

            if status == "not_affordable":
                return method == "not_recommended" and plan_str == "none" and sc_str == "none"

            if status == "affordable_now":
                if method != "full_payment":
                    return False
                if ed_str != self.request.request_date.isoformat():
                    return False
                if abs(amt_safe - self.request.requested_amount) > Decimal("0.01"):
                    return False
            elif status == "affordable_later":
                if method != "wait":
                    return False
                if not ed_str or ed_str <= self.request.request_date.isoformat():
                    return False
                if sc_str != "none":
                    return False
            elif status == "affordable_with_plan":
                if method not in ("full_payment", "partial_payment", "installments"):
                    return False
            else:
                return False

            # Validate spending_changes_needed format & uniqueness & max 3
            if sc_str and sc_str != "none":
                parts = sc_str.split("|")
                if len(parts) > 3:
                    return False
                seen_ids = set()
                flex_by_id = {
                    e.get("last_event_id"): str(e.get("flexibility") or "").lower()
                    for e in self.simulator.state.get("recurring_expenses", [])
                }
                for p in parts:
                    toks = p.split(":")
                    if toks[0] == "stop" and len(toks) == 2:
                        eid = toks[1]
                        if eid in seen_ids or flex_by_id.get(eid) not in ("stoppable", "reducible_or_stoppable"):
                            return False
                        seen_ids.add(eid)
                    elif toks[0] == "reduce_to" and len(toks) == 3:
                        eid = toks[1]
                        if eid in seen_ids or flex_by_id.get(eid) not in ("reducible", "reducible_or_stoppable"):
                            return False
                        Decimal(toks[2])
                        seen_ids.add(eid)
                    else:
                        return False

            if best_plan:
                plan_dict = best_plan.get("plan", {})
                if not plan_dict:
                    return False
                bm = best_plan.get("method")
                if bm in ("full_payment", "partial_payment", "wait"):
                    total = sum(Decimal(str(v)) for v in plan_dict.values())
                    if abs(total - self.request.requested_amount) > Decimal("0.01"):
                        return False
                if bm == "partial_payment":
                    if len(plan_dict) != 2 or not self.request.allows_partial_payment:
                        return False
                if bm == "installments":
                    max_m = self.simulator.profile.max_installment_months
                    if max_m is not None and len(plan_dict) > max_m:
                        return False

                sc_list = best_plan.get("spending_changes", [])
                is_safe, _ = self.simulator.simulate(self.request.request_date, plan_dict, sc_list)
                if not is_safe:
                    return False

                if self.request.desired_completion_date:
                    last_date = max(plan_dict.keys())
                    if last_date > self.request.desired_completion_date:
                        return False

            return True
        except Exception:
            return False
