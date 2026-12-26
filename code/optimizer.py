from decimal import Decimal
from typing import List, Dict, Any, Optional
from code.models import FinancialProfile, Request


def format_decimal(val: Decimal) -> str:
    if val is None:
        return "0"
    d = Decimal(str(val)).quantize(Decimal("0.01"))
    s = f"{d:.2f}"
    if s.endswith(".00"):
        return s[:-3]
    return s.rstrip("0").rstrip(".")


class Optimizer:
    def __init__(self, profile: FinancialProfile, request: Request):
        self.profile = profile
        self.request = request

    def rank_plans(self, candidates: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not candidates:
            return None

        due_date = self.request.desired_completion_date

        def rank_key(c: Dict[str, Any]):
            # 1. Complete the full request by desired_completion_date
            last_date = max(c["plan"].keys()) if c["plan"] else self.request.request_date
            c1_on_time = (last_date <= due_date) if due_date else True
            # 2. Require no spending changes
            c2_no_changes = len(c.get("spending_changes", [])) == 0
            # 3. Minimize total amount paid
            c3_total_paid = Decimal(str(c["total_paid"]))
            # 4. Start payment earlier
            c4_start_date = min(c["plan"].keys()) if c["plan"] else self.request.request_date
            # 5. Use fewer payments
            c5_num_payments = len(c["plan"])
            # 6. Lowest payment_option_id as final tie-breaker
            c6_option_id = c.get("option_id") or "zzzzzzzz"
            return (not c1_on_time, not c2_no_changes, c3_total_paid, c4_start_date, c5_num_payments, c6_option_id)

        ranked = sorted(candidates, key=rank_key)
        best = dict(ranked[0])

        plan_strs = []
        for d in sorted(best["plan"].keys()):
            amt_str = format_decimal(best["plan"][d])
            plan_strs.append(f"{d.isoformat()}:{amt_str}")
        best["plan_string"] = "|".join(plan_strs)

        return best
