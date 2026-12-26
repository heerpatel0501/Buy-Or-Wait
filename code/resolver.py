import copy
from decimal import Decimal
from typing import List, Dict, Any, Tuple
from code.models import FinancialEvent, ExtractedFact


# Map LLM/legacy fact types onto canonical actions
FACT_TYPE_ALIASES = {
    "cancellation": "cancellation",
    "cancel": "cancellation",
    "cancelled": "cancellation",
    "close_claim": "end_income",
    "end_income": "end_income",
    "stop_income": "end_income",
    "contract_ended": "end_income",
    "amendment": "amendment",
    "modify_amount": "amendment",
    "update_amount": "amendment",
    "set_amount": "amendment",
    "image_amount": "amendment",
    "delay": "delay",
    "postpone": "delay",
    "reschedule": "delay",
    "confirmation": "confirmation",
    "confirm_event": "confirmation",
    "confirm_income": "confirm_income",
    "add_income": "add_income",
    "new_income": "add_income",
    "resume_income": "add_income",
    "add_expense": "add_expense",
    "new_expense": "add_expense",
    "percentage_increase": "percentage_change",
    "percentage_change": "percentage_change",
    "settlement": "settlement",
    "settled": "settlement",
}


class ConflictResolver:
    def _normalize_fact_type(self, fact: ExtractedFact) -> str:
        ft = str(fact.fact_type or "").strip().lower()
        ev_text = str(fact.evidence or "").lower()
        # Guard against LLM mislabeling "claim is closed / no further scheduled payments" as confirmation
        if ft in ("confirmation", "confirm_event", "settlement") and (
            "no further scheduled" in ev_text
            or "claim is now closed" in ev_text
            or "contract has ended" in ev_text
            or "no off-season income" in ev_text
        ):
            return "end_income"
        return FACT_TYPE_ALIASES.get(ft, ft)

    def resolve(self, events: List[FinancialEvent], facts: List[ExtractedFact]) -> List[FinancialEvent]:
        resolved_events, _ = self.resolve_with_metadata(events, facts)
        return resolved_events

    def resolve_with_metadata(
        self, events: List[FinancialEvent], facts: List[ExtractedFact]
    ) -> Tuple[List[FinancialEvent], Dict[str, Any]]:
        """
        Applies precedence rules from problem_statement.md:
        1. Explicit cancellation, settlement, or amendment (from facts/images/messages)
        2. Newer record from the same source
        3. Settled event over estimate/forecast
        4. Financially safer interpretation (higher debit, lower credit)
        """
        resolved: Dict[str, FinancialEvent] = {}
        metadata: Dict[str, Any] = {
            "ended_income_categories": set(),
            "income_overrides": [],
            "expense_overrides": [],
            "percentage_adjustments": [],
            "applied_facts": 0,
            "unmatched_facts": [],
        }

        # Step 1: Index & resolve CSV-level duplicate event_ids
        for raw_e in events:
            e = copy.deepcopy(raw_e)
            if e.event_id in resolved:
                old_e = resolved[e.event_id]
                e_settled = str(e.status).lower() == "settled"
                old_settled = str(old_e.status).lower() == "settled"
                if e_settled and not old_settled:
                    resolved[e.event_id] = e
                elif old_settled and not e_settled:
                    pass
                else:
                    # Rule 4: financially safer interpretation
                    if e.direction == "debit" and old_e.direction == "debit":
                        if e.amount > old_e.amount:
                            resolved[e.event_id] = e
                    elif e.direction == "credit" and old_e.direction == "credit":
                        if e.amount < old_e.amount:
                            resolved[e.event_id] = e
            else:
                resolved[e.event_id] = e

        # Track user_id and default currency from existing events if available
        default_user_id = next((e.user_id for e in resolved.values()), "")
        default_currency = next((e.currency for e in resolved.values() if e.currency), "")

        # Step 2: Apply extracted facts (Rule 1 & Rule 2)
        synthetic_idx = 0
        for fact in facts or []:
            action = self._normalize_fact_type(fact)
            rel_id = fact.related_event_id if fact.related_event_id else None

            if rel_id and rel_id in resolved:
                e = resolved[rel_id]
                if action == "cancellation":
                    e.status = "cancelled"
                    metadata["applied_facts"] += 1
                elif action == "end_income":
                    if e.direction == "credit" and e.status != "settled":
                        e.status = "cancelled"
                    metadata["ended_income_categories"].add(e.category or "salary")
                    metadata["applied_facts"] += 1
                elif action == "amendment":
                    if fact.amount is not None:
                        e.amount = fact.amount
                        e.has_blank_amount = False
                    if fact.date is not None:
                        e.event_date = fact.date
                    if fact.currency:
                        e.currency = fact.currency
                    metadata["applied_facts"] += 1
                elif action == "delay":
                    if fact.date is not None:
                        e.event_date = fact.date
                        e.settlement_date = fact.date
                        if e.direction == "credit":
                            metadata["income_overrides"].append({
                                "type": "delay",
                                "category": e.category or "salary",
                                "date": fact.date,
                                "amount": fact.amount,
                                "currency": fact.currency or e.currency,
                                "is_recurring": fact.is_recurring,
                                "evidence": fact.evidence,
                            })
                    metadata["applied_facts"] += 1
                elif action in ("confirmation", "confirm_income"):
                    if e.status in ("estimate", "forecast", "pending", "scheduled"):
                        e.status = "confirmed"
                    if fact.amount is not None:
                        e.amount = fact.amount
                        e.has_blank_amount = False
                    if fact.date is not None:
                        e.event_date = fact.date
                        e.settlement_date = fact.date
                    metadata["applied_facts"] += 1
                elif action == "settlement":
                    e.status = "settled"
                    if fact.date is not None:
                        e.settlement_date = fact.date
                    if fact.amount is not None:
                        e.amount = fact.amount
                        e.has_blank_amount = False
                    metadata["applied_facts"] += 1
                elif action == "percentage_change" and fact.percentage_change is not None:
                    factor = Decimal("1") + (fact.percentage_change / Decimal("100"))
                    e.amount = (e.amount * factor).quantize(Decimal("0.01"))
                    metadata["percentage_adjustments"].append({
                        "category": e.category,
                        "percentage_change": fact.percentage_change,
                        "event_id": e.event_id,
                    })
                    metadata["applied_facts"] += 1
                else:
                    metadata["unmatched_facts"].append(fact)
            else:
                # Fact without a matching CSV event_id (very common for user-level messages!)
                if action in ("add_income", "confirm_income"):
                    if fact.amount is not None and fact.date is not None:
                        synthetic_idx += 1
                        syn_id = f"fact_inc_{synthetic_idx}"
                        syn_ev = FinancialEvent(
                            event_id=syn_id,
                            user_id=default_user_id,
                            event_type="income",
                            description=fact.description or "Confirmed income update",
                            category=fact.category or "salary",
                            direction="credit",
                            amount=fact.amount,
                            currency=fact.currency or default_currency,
                            event_date=fact.date,
                            settlement_date=fact.date,
                            status="confirmed",
                            linked_event_id=None,
                            flexibility="fixed",
                            minimum_allowed_amount=None,
                            provenance=fact.provenance,
                        )
                        resolved[syn_id] = syn_ev
                        metadata["income_overrides"].append({
                            "type": action,
                            "category": syn_ev.category,
                            "date": fact.date,
                            "amount": fact.amount,
                            "currency": syn_ev.currency,
                            "is_recurring": bool(fact.is_recurring) if fact.is_recurring is not None else False,
                            "evidence": fact.evidence,
                        })
                        metadata["applied_facts"] += 1
                    elif fact.amount is not None:
                        metadata["income_overrides"].append({
                            "type": "update_amount",
                            "category": fact.category or "salary",
                            "date": fact.date,
                            "amount": fact.amount,
                            "currency": fact.currency or default_currency,
                            "is_recurring": bool(fact.is_recurring) if fact.is_recurring is not None else True,
                            "evidence": fact.evidence,
                        })
                        metadata["applied_facts"] += 1
                    else:
                        metadata["unmatched_facts"].append(fact)
                elif action == "amendment" and fact.amount is not None and (fact.category or "salary") == "salary":
                    metadata["income_overrides"].append({
                        "type": "update_amount",
                        "category": fact.category or "salary",
                        "date": fact.date,
                        "amount": fact.amount,
                        "currency": fact.currency or default_currency,
                        "is_recurring": bool(fact.is_recurring) if fact.is_recurring is not None else True,
                        "evidence": fact.evidence,
                    })
                    metadata["applied_facts"] += 1
                elif action == "delay" and fact.date is not None:
                    metadata["income_overrides"].append({
                        "type": "delay",
                        "category": fact.category or "salary",
                        "date": fact.date,
                        "amount": fact.amount,
                        "currency": fact.currency or default_currency,
                        "is_recurring": True,
                        "evidence": fact.evidence,
                    })
                    metadata["applied_facts"] += 1
                elif action == "end_income":
                    metadata["ended_income_categories"].add(fact.category or "salary")
                    metadata["applied_facts"] += 1
                elif action == "add_expense" and fact.amount is not None and fact.date is not None:
                    synthetic_idx += 1
                    syn_id = f"fact_exp_{synthetic_idx}"
                    syn_ev = FinancialEvent(
                        event_id=syn_id,
                        user_id=default_user_id,
                        event_type="expense",
                        description=fact.description or "Confirmed expense update",
                        category=fact.category or "other",
                        direction="debit",
                        amount=fact.amount,
                        currency=fact.currency or default_currency,
                        event_date=fact.date,
                        settlement_date=fact.date,
                        status="confirmed",
                        linked_event_id=None,
                        flexibility="fixed",
                        minimum_allowed_amount=None,
                        provenance=fact.provenance,
                    )
                    resolved[syn_id] = syn_ev
                    metadata["applied_facts"] += 1
                elif action == "percentage_change" and fact.percentage_change is not None and fact.category:
                    metadata["percentage_adjustments"].append({
                        "category": fact.category,
                        "percentage_change": fact.percentage_change,
                        "event_id": None,
                    })
                    metadata["applied_facts"] += 1
                else:
                    metadata["unmatched_facts"].append(fact)

        return list(resolved.values()), metadata
