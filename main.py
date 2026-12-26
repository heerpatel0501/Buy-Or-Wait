import argparse
import os
from datetime import datetime
from decimal import Decimal

import pandas as pd

from code.explanation import build_explanation
from code.llm import LLMProvider
from code.models import FinancialEvent, FinancialProfile, PaymentOption, Request
from code.optimizer import Optimizer, format_decimal
from code.resolver import ConflictResolver
from code.simulator import Simulator
from code.solver import Solver
from code.state import FinancialStateLayer
from code.verifier import Verifier

REQUIRED_COLS = [
    "request_id",
    "amount_safe_to_pay",
    "affordability_status",
    "recommended_payment_method",
    "payment_plan",
    "earliest_date_for_full_payment",
    "spending_changes_needed",
    "decision_explanation",
]


def load_datasets(dataset_dir: str):
    data = {}
    for filename in os.listdir(dataset_dir):
        if filename.endswith(".csv"):
            name = filename.replace(".csv", "")
            df = pd.read_csv(os.path.join(dataset_dir, filename))
            for col in ("user_id", "request_id", "related_event_id"):
                if col in df.columns:
                    df[col] = df[col].fillna("").astype(str).str.strip()
            data[name] = df.fillna("")
    return data


def parse_profile(row) -> FinancialProfile:
    def parse_list(s):
        if not s:
            return []
        return [x.strip() for x in str(s).split("|") if x.strip()]

    return FinancialProfile(
        user_id=str(row["user_id"]).strip(),
        home_currency=str(row["home_currency"]).strip(),
        current_available_balance=Decimal(str(row["current_available_balance"])),
        minimum_balance_to_keep=Decimal(str(row["minimum_balance_to_keep"])),
        financial_priorities=parse_list(row["financial_priorities"]),
        expense_categories_to_protect=parse_list(row["expense_categories_to_protect"]),
        expense_categories_user_is_willing_to_reduce=parse_list(row["expense_categories_user_is_willing_to_reduce"]),
        expense_categories_user_is_willing_to_stop=parse_list(row["expense_categories_user_is_willing_to_stop"]),
        payment_methods_user_will_consider=parse_list(row["payment_methods_user_will_consider"]),
        max_installment_months=int(row["max_installment_months"]) if str(row["max_installment_months"]).strip() else None,
    )


def parse_event(row) -> FinancialEvent:
    raw_amt = row["amount"]
    has_blank = raw_amt is None or str(raw_amt).strip() == ""
    return FinancialEvent(
        event_id=str(row["event_id"]).strip(),
        user_id=str(row["user_id"]).strip(),
        event_type=str(row["event_type"]).strip(),
        description=str(row["description"]),
        category=str(row["category"]).strip(),
        direction=str(row["direction"]).strip(),
        amount=Decimal("0.0") if has_blank else Decimal(str(raw_amt)),
        currency=str(row["currency"]).strip(),
        event_date=datetime.strptime(str(row["event_date"]), "%Y-%m-%d").date(),
        settlement_date=datetime.strptime(str(row["settlement_date"]), "%Y-%m-%d").date() if str(row["settlement_date"]).strip() else None,
        status=str(row["status"]).strip(),
        linked_event_id=str(row["linked_event_id"]).strip() if str(row["linked_event_id"]).strip() else None,
        flexibility=str(row["flexibility"]).strip(),
        minimum_allowed_amount=Decimal(str(row["minimum_allowed_amount"])) if str(row["minimum_allowed_amount"]).strip() else None,
        has_blank_amount=has_blank,
    )


def parse_request(row) -> Request:
    return Request(
        request_id=str(row["request_id"]).strip(),
        user_id=str(row["user_id"]).strip(),
        request_date=datetime.strptime(str(row["request_date"]), "%Y-%m-%d").date(),
        request_type=str(row["request_type"]).strip(),
        requested_amount=Decimal(str(row["requested_amount"])),
        desired_completion_date=datetime.strptime(str(row["desired_completion_date"]), "%Y-%m-%d").date() if str(row["desired_completion_date"]).strip() else None,
        allows_partial_payment=str(row["allows_partial_payment"]).strip().lower() == "true",
        request_text=str(row["request_text"]),
    )


def parse_payment_option(row) -> PaymentOption:
    return PaymentOption(
        payment_option_id=str(row["payment_option_id"]).strip(),
        payment_method=str(row["payment_method"]).strip(),
        payment_amount=Decimal(str(row["payment_amount"])),
        number_of_payments=int(row["number_of_payments"]),
        first_payment_date=datetime.strptime(str(row["first_payment_date"]), "%Y-%m-%d").date(),
        payment_frequency_days=int(row["payment_frequency_days"]) if str(row["payment_frequency_days"]).strip() else None,
        total_payable_amount=Decimal(str(row["total_payable_amount"])),
    )


def evaluate_request(row, data, state_layer, resolver, llm_provider, image_dir):
    request_id = str(row["request_id"]).strip()
    user_id = str(row["user_id"]).strip()

    req_obj = parse_request(row)
    prof_row = data["financial_profiles"][data["financial_profiles"]["user_id"] == user_id].iloc[0]
    profile_obj = parse_profile(prof_row)

    events_df = data["financial_events"][data["financial_events"]["user_id"] == user_id]
    raw_events = [parse_event(r) for _, r in events_df.iterrows()]

    opts_df = data["request_payment_options"][data["request_payment_options"]["request_id"] == request_id]
    payment_opts = [parse_payment_option(r) for _, r in opts_df.iterrows()]

    messages_df = data.get("messages", pd.DataFrame())
    if not messages_df.empty:
        messages_df = messages_df[
            (messages_df["user_id"] == user_id)
            & ((messages_df["request_id"] == request_id) | (messages_df["request_id"] == ""))
        ]

    # Strict user_id scoping fixes cross-user image leak bug!
    images_df = data.get("images", pd.DataFrame())
    if not images_df.empty:
        images_df = images_df[
            (images_df["user_id"] == user_id)
            & ((images_df["request_id"] == request_id) | (images_df["request_id"] == ""))
        ]

    extracted_facts = []
    if llm_provider is not None:
        extracted_facts = llm_provider.extract_facts(request_id, messages_df, images_df, events_df, image_dir)

    resolved_events, metadata = resolver.resolve_with_metadata(raw_events, extracted_facts)

    try:
        current_state = state_layer.reconstruct(resolved_events, req_obj, profile_obj, metadata=metadata)
        simulator = Simulator(profile_obj, current_state)
        solver = Solver(simulator, req_obj, payment_opts)
        candidates, amount_safe, earliest_full = solver.generate_candidate_plans()

        optimizer = Optimizer(profile_obj, req_obj)
        best_plan = optimizer.rank_plans(candidates)

        if not best_plan:
            out_status = "not_affordable"
            out_method = "not_recommended"
            out_plan = "none"
            sc_needed = "none"
            sc_changes = []
            _, lowest_bal = simulator.simulate(req_obj.request_date, {}, [])
        else:
            out_method = best_plan["method"]
            out_plan = best_plan["plan_string"]
            sc_changes = best_plan.get("spending_changes", [])
            if sc_changes:
                sc_strs = [
                    f"stop:{ch['target_event_id']}"
                    if ch["type"] == "stop"
                    else f"reduce_to:{ch['target_event_id']}:{format_decimal(ch['new_amount'])}"
                    for ch in sc_changes
                ]
                sc_needed = "|".join(sc_strs)
            else:
                sc_needed = "none"

            if out_method == "full_payment":
                # full_payment WITH spending changes MUST be affordable_with_plan!
                out_status = "affordable_now" if not sc_changes else "affordable_with_plan"
            elif out_method == "wait":
                out_status = "affordable_later"
            else:
                out_status = "affordable_with_plan"

            _, lowest_bal = simulator.simulate(req_obj.request_date, best_plan["plan"], sc_changes)

        output_row = {
            "request_id": request_id,
            "amount_safe_to_pay": format_decimal(amount_safe),
            "affordability_status": out_status,
            "recommended_payment_method": out_method,
            "payment_plan": out_plan,
            "earliest_date_for_full_payment": earliest_full if earliest_full else "",
            "spending_changes_needed": sc_needed,
            "decision_explanation": build_explanation(
                profile_obj, req_obj, amount_safe, out_status, out_method, best_plan, earliest_full, lowest_bal
            ),
        }

        verifier = Verifier(simulator, req_obj, payment_opts)
        if not verifier.verify(output_row, best_plan):
            _, base_low = simulator.simulate(req_obj.request_date, {}, [])
            output_row["affordability_status"] = "not_affordable"
            output_row["recommended_payment_method"] = "not_recommended"
            output_row["payment_plan"] = "none"
            output_row["spending_changes_needed"] = "none"
            output_row["decision_explanation"] = build_explanation(
                profile_obj, req_obj, amount_safe, "not_affordable", "not_recommended", None, earliest_full, base_low
            )
    except ValueError as err:
        output_row = {
            "request_id": request_id,
            "amount_safe_to_pay": "0",
            "affordability_status": "not_affordable",
            "recommended_payment_method": "not_recommended",
            "payment_plan": "none",
            "earliest_date_for_full_payment": "",
            "spending_changes_needed": "none",
            "decision_explanation": f"Failed closed: {err}",
        }

    return output_row


def write_usage_report(base_dir: str, llm_provider: LLMProvider, num_requests: int):
    usage = llm_provider.get_usage() if llm_provider else {
        "prompt_tokens": 0, "candidates_tokens": 0, "total_tokens": 0, "api_calls": 0, "cache_hits": 0, "errors": 0
    }
    in_tok = usage["prompt_tokens"]
    out_tok = usage["candidates_tokens"]
    total_tok = usage["total_tokens"]
    calls = usage["api_calls"]
    cache_hits = usage.get("cache_hits", 0)
    errors = usage.get("errors", 0)
    avg_in = (in_tok / num_requests) if num_requests else 0.0
    avg_out = (out_tok / num_requests) if num_requests else 0.0
    avg_tot = (total_tok / num_requests) if num_requests else 0.0
    # Standard Gemini 2.5 Flash pricing estimate ($0.30/1M input, $2.50/1M output? Keep formula explicit)
    in_cost = (in_tok / 1_000_000.0) * 0.30
    out_cost = (out_tok / 1_000_000.0) * 2.50
    total_cost = in_cost + out_cost
    per_req_cost = (total_cost / num_requests) if num_requests else 0.0

    report = f"""# API Usage Report

## Model Details
- **Provider:** Google
- **Model:** `gemini-2.5-flash`
- **Purpose:** Extracting structured financial facts from unstructured messages and images.

## Actual Recorded Token Usage (`token_usage.json`)
- **Requests Processed:** {num_requests}
- **Live API Calls Recorded:** {calls}
- **Cache Hits:** {cache_hits}
- **API Errors (safely handled):** {errors}
- **Total Prompt Tokens:** {in_tok:,}
- **Total Output (Candidates) Tokens:** {out_tok:,}
- **Total Tokens:** {total_tok:,}

## Average Per Request
- **Average Prompt Tokens:** {avg_in:.1f}
- **Average Output Tokens:** {avg_out:.1f}
- **Average Total Tokens:** {avg_tot:.1f}

## Cost Estimate
Calculated from the recorded counts above (using `gemini-2.5-flash` rates of $0.30 / 1M input tokens and $2.50 / 1M output tokens; verify against current Google AI pricing):
- **Input Cost:** ${in_cost:.6f}
- **Output Cost:** ${out_cost:.6f}
- **Total Estimated Cost:** ${total_cost:.6f}
- **Estimated Cost Per Request:** ${per_req_cost:.6f}
"""
    eval_dir = os.path.join(base_dir, "evaluation")
    os.makedirs(eval_dir, exist_ok=True)
    with open(os.path.join(eval_dir, "usage_report.md"), "w", encoding="utf-8") as f:
        f.write(report)


def main():
    parser = argparse.ArgumentParser(description="Buy or Wait? Hybrid AI + Deterministic Financial Agent")
    parser.add_argument("--no-llm", action="store_true", help="Skip Gemini API calls and run deterministic engine only.")
    parser.add_argument("--samples", action="store_true", help="Evaluate against dataset/sample_requests.csv instead of requests.csv.")
    parser.add_argument("--output", default="output.csv", help="Output CSV filename relative to repo root.")
    args = parser.parse_args()

    from dotenv import load_dotenv
    load_dotenv()

    llm_provider = None
    if not args.no_llm:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            print("GEMINI_API_KEY is not set. Set it in .env or re-run with --no-llm.")
            return
        llm_provider = LLMProvider(api_key=api_key)

    resolver = ConflictResolver()
    base_dir = os.path.dirname(os.path.abspath(__file__))
    dataset_dir = os.path.join(base_dir, "dataset")
    image_dir = os.path.join(dataset_dir, "media", "images")

    data = load_datasets(dataset_dir)
    target_key = "sample_requests" if args.samples else "requests"
    reqs = data.get(target_key, pd.DataFrame())
    if reqs.empty:
        print(f"No rows found in {target_key}.csv")
        return

    print(f"Processing {len(reqs)} requests from {target_key}.csv...")
    state_layer = FinancialStateLayer(data.get("exchange_rates", pd.DataFrame()))
    output_rows = []

    for _, row in reqs.iterrows():
        out_row = evaluate_request(row, data, state_layer, resolver, llm_provider, image_dir)
        output_rows.append(out_row)
        print(f"Processed {out_row['request_id']} -> {out_row['affordability_status']} / {out_row['recommended_payment_method']}")

    output_df = pd.DataFrame(output_rows)[REQUIRED_COLS]
    out_path = os.path.join(base_dir, args.output)
    output_df.to_csv(out_path, index=False)
    print(f"Saved {len(output_df)} rows to {out_path}")

    if not args.samples and llm_provider is not None:
        write_usage_report(base_dir, llm_provider, len(reqs))


if __name__ == "__main__":
    main()
