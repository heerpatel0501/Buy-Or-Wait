from typing import List, Dict, Any, Tuple
from decimal import Decimal
from datetime import date, timedelta
from code.models import FinancialProfile


class Simulator:
    def __init__(self, profile: FinancialProfile, state: Dict[str, Any]):
        self.profile = profile
        self.state = state

    def simulate(
        self,
        start_date: date,
        payment_plan: Dict[date, Decimal],
        spending_changes: List[Dict[str, Any]] = None,
        return_timeline: bool = False,
    ):
        if spending_changes is None:
            spending_changes = []

        current_balance = Decimal(str(self.profile.current_available_balance))
        lowest_balance = current_balance
        min_required = Decimal(str(self.profile.minimum_balance_to_keep))
        end_date = start_date + timedelta(days=90)

        timeline = {start_date + timedelta(days=i): Decimal("0") for i in range(91)}

        for p_date, p_amt in (payment_plan or {}).items():
            if p_date in timeline:
                timeline[p_date] -= Decimal(str(p_amt))

        def get_modified_expense(rec_expense: Dict[str, Any]) -> Decimal:
            target_id = rec_expense.get("last_event_id")
            for change in spending_changes:
                if change["target_event_id"] == target_id:
                    if change["type"] == "stop":
                        return Decimal("0")
                    if change["type"] == "reduce_to":
                        return Decimal(str(change["new_amount"]))
            return Decimal(str(rec_expense["amount"]))

        for inc in self.state.get("recurring_incomes", []):
            amt = Decimal(str(inc["amount"]))
            if "scheduled_dates" in inc and inc["scheduled_dates"]:
                for d in inc["scheduled_dates"]:
                    if d in timeline:
                        timeline[d] += amt
            else:
                curr = inc["next_date"]
                freq = max(1, int(inc["frequency_days"]))
                while curr <= end_date:
                    if curr in timeline:
                        timeline[curr] += amt
                    curr += timedelta(days=freq)

        for exp in self.state.get("recurring_expenses", []):
            mod_amt = get_modified_expense(exp)
            if mod_amt == Decimal("0"):
                continue
            if "scheduled_dates" in exp and exp["scheduled_dates"]:
                for d in exp["scheduled_dates"]:
                    if d in timeline:
                        timeline[d] -= mod_amt
            else:
                curr = exp["next_date"]
                freq = max(1, int(exp["frequency_days"]))
                while curr <= end_date:
                    if curr in timeline:
                        timeline[curr] -= mod_amt
                    curr += timedelta(days=freq)

        for evt in self.state.get("explicit_future_events", []):
            if start_date <= evt.event_date <= end_date:
                amt = Decimal(str(evt.amount))
                if evt.direction == "credit":
                    timeline[evt.event_date] += amt
                else:
                    timeline[evt.event_date] -= amt

        history = []
        is_safe = True
        for i in range(91):
            curr_date = start_date + timedelta(days=i)
            current_balance += timeline[curr_date]
            history.append({"date": curr_date, "balance": current_balance})

            if current_balance < lowest_balance:
                lowest_balance = current_balance

            if current_balance < min_required:
                is_safe = False
                if not return_timeline:
                    return False, lowest_balance

        if return_timeline:
            return is_safe, lowest_balance, history
        return is_safe, lowest_balance
