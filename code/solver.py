import itertools
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP, ROUND_DOWN
from typing import List, Dict, Any, Tuple, Optional

from code.models import Request, PaymentOption
from code.simulator import Simulator


def _quantize_cent_down(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_DOWN)


class Solver:
    def __init__(
        self,
        simulator: Simulator,
        request: Request,
        payment_options: List[PaymentOption],
    ):
        self.simulator = simulator
        self.request = request
        self.payment_options = payment_options

    def generate_candidate_plans(self) -> Tuple[List[Dict[str, Any]], Decimal, str]:
        amount_safe = self._find_amount_safe(spending_changes=[])
        earliest_full_date = self._find_earliest_full(spending_changes=[])

        candidates: List[Dict[str, Any]] = []
        profile = self.simulator.profile
        state = self.simulator.state
        methods = {m.strip().lower() for m in profile.payment_methods_user_will_consider if m}
        due_date = self.request.desired_completion_date or (self.request.request_date + timedelta(days=90))

        # Build valid single spending changes (flexible recurring expenses only)
        single_changes: List[Dict[str, Any]] = []
        flex_reduce_clean = {c.strip().lower() for c in profile.expense_categories_user_is_willing_to_reduce if c}
        flex_stop_clean = {c.strip().lower() for c in profile.expense_categories_user_is_willing_to_stop if c}

        seen_targets = set()
        for exp in state.get("recurring_expenses", []):
            eid = exp.get("last_event_id")
            if not eid or eid in seen_targets:
                continue
            flex = str(exp.get("flexibility") or "").strip().lower()
            can_stop = flex in ("stoppable", "reducible_or_stoppable")
            can_reduce = flex in ("reducible", "reducible_or_stoppable")
            cat = str(exp.get("category") or "").strip().lower()
            cur_amt = Decimal(str(exp.get("amount", "0")))
            min_amt = exp.get("minimum_allowed_amount")

            if can_stop and cat in flex_stop_clean:
                single_changes.append({"type": "stop", "target_event_id": eid, "description": exp.get("description", cat)})
                seen_targets.add(eid)

            if can_reduce and cat in flex_reduce_clean and min_amt is not None:
                min_dec = Decimal(str(min_amt)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if Decimal("0") <= min_dec < cur_amt:
                    single_changes.append({
                        "type": "reduce_to",
                        "target_event_id": eid,
                        "new_amount": min_dec,
                        "description": exp.get("description", cat),
                    })

        # Sort deterministically by event_id then type
        single_changes.sort(key=lambda c: (c["target_event_id"], 0 if c["type"] == "stop" else 1))

        # Generate valid combinations of up to 3 spending changes (no duplicate target event IDs)
        possible_changes: List[List[Dict[str, Any]]] = [[]]
        for i in range(1, min(4, len(single_changes) + 1)):
            for combo in itertools.combinations(single_changes, i):
                targets = [c["target_event_id"] for c in combo]
                if len(targets) == len(set(targets)):
                    possible_changes.append(list(combo))

        # Track whether any no-change plan finishes on time so we don't needlessly evaluate massive combos
        max_months = profile.max_installment_months

        for sc in possible_changes:
            # 1. full_payment (with or without spending changes)
            if "full_payment" in methods:
                plan_full = {self.request.request_date: self.request.requested_amount}
                is_full, _ = self.simulator.simulate(self.request.request_date, plan_full, sc)
                if is_full and self.request.request_date <= due_date:
                    candidates.append({
                        "method": "full_payment",
                        "plan": plan_full,
                        "total_paid": self.request.requested_amount,
                        "spending_changes": sc,
                        "option_id": None,
                    })

            # 2. partial_payment (STRICT spec rule: NO spending changes, uses base amount_safe & earliest_full_date)
            if (
                not sc
                and "partial_payment" in methods
                and self.request.allows_partial_payment
                and amount_safe > Decimal("0")
                and amount_safe < self.request.requested_amount
                and earliest_full_date
            ):
                ed = date.fromisoformat(earliest_full_date)
                if self.request.request_date < ed <= due_date:
                    remainder = (self.request.requested_amount - amount_safe).quantize(Decimal("0.01"))
                    plan_part = {
                        self.request.request_date: amount_safe,
                        ed: remainder,
                    }
                    is_part, _ = self.simulator.simulate(self.request.request_date, plan_part, [])
                    if is_part:
                        candidates.append({
                            "method": "partial_payment",
                            "plan": plan_part,
                            "total_paid": self.request.requested_amount,
                            "spending_changes": [],
                            "option_id": None,
                        })

            # 3. installments (must match supplied option & respect max_installment_months)
            if "installments" in methods:
                for opt in self.payment_options:
                    if opt.payment_method != "installments":
                        continue
                    if max_months is not None and opt.number_of_payments > max_months:
                        continue
                    plan_inst: Dict[date, Decimal] = {}
                    freq = opt.payment_frequency_days or 30
                    for i in range(opt.number_of_payments):
                        p_date = opt.first_payment_date + timedelta(days=i * freq)
                        plan_inst[p_date] = plan_inst.get(p_date, Decimal("0")) + opt.payment_amount
                    last_date = max(plan_inst.keys()) if plan_inst else self.request.request_date
                    if last_date > due_date:
                        continue
                    is_inst, _ = self.simulator.simulate(self.request.request_date, plan_inst, sc)
                    if is_inst:
                        candidates.append({
                            "method": "installments",
                            "plan": plan_inst,
                            "total_paid": opt.total_payable_amount,
                            "spending_changes": sc,
                            "option_id": opt.payment_option_id,
                        })

            # 4. wait (STRICT spec rule: NO spending changes, eligible ONLY when user accepts full_payment)
            if not sc and "full_payment" in methods and earliest_full_date:
                ed = date.fromisoformat(earliest_full_date)
                if self.request.request_date < ed <= due_date:
                    plan_wait = {ed: self.request.requested_amount}
                    is_wait, _ = self.simulator.simulate(self.request.request_date, plan_wait, [])
                    if is_wait:
                        candidates.append({
                            "method": "wait",
                            "plan": plan_wait,
                            "total_paid": self.request.requested_amount,
                            "spending_changes": [],
                            "option_id": None,
                        })

        return candidates, amount_safe, earliest_full_date

    def _find_amount_safe(self, spending_changes: Optional[List[Dict[str, Any]]] = None) -> Decimal:
        """Exact integer-cent binary search; guarantees 0 <= result <= requested_amount."""
        sc = spending_changes or []
        req_amt = Decimal(str(self.request.requested_amount))

        # Check exact full requested amount first (avoids rounding shortfall like 404.22 vs 404.23!)
        ok_full, _ = self.simulator.simulate(
            self.request.request_date, {self.request.request_date: req_amt}, sc
        )
        if ok_full:
            return req_amt

        ok_zero, _ = self.simulator.simulate(
            self.request.request_date, {self.request.request_date: Decimal("0")}, sc
        )
        if not ok_zero:
            return Decimal("0")

        low_c = 0
        high_c = int(_quantize_cent_down(req_amt) * 100)
        best_c = 0

        while low_c <= high_c:
            mid_c = (low_c + high_c) // 2
            mid_amt = Decimal(mid_c) / Decimal(100)
            is_safe, _ = self.simulator.simulate(
                self.request.request_date, {self.request.request_date: mid_amt}, sc
            )
            if is_safe:
                best_c = mid_c
                low_c = mid_c + 1
            else:
                high_c = mid_c - 1

        return (Decimal(best_c) / Decimal(100)).normalize() if best_c % 100 == 0 else (Decimal(best_c) / Decimal(100))

    def _find_earliest_full(self, spending_changes: Optional[List[Dict[str, Any]]] = None) -> str:
        """First date in [request_date, request_date + 90] where full requested_amount is safe."""
        sc = spending_changes or []
        req_amt = Decimal(str(self.request.requested_amount))
        for i in range(91):
            d = self.request.request_date + timedelta(days=i)
            is_safe, _ = self.simulator.simulate(self.request.request_date, {d: req_amt}, sc)
            if is_safe:
                return d.isoformat()
        return ""
