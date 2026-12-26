import json
import os
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE_PATH = os.path.join(ROOT_DIR, ".safepay_store.json")
CONFIG_TOML_PATH = os.path.join(ROOT_DIR, ".streamlit", "config.toml")

THEME_PRESETS: Dict[str, Dict[str, Any]] = {
    "Sage Emerald": {
        "description": "Calm editorial finance workspace — deep pine hero card, soft sage canvas, emerald & coral charts.",
        "base": "light",
        "primaryColor": "#136F63",
        "backgroundColor": "#F4F7F5",
        "secondaryBackgroundColor": "#FFFFFF",
        "textColor": "#111E1C",
        "borderColor": "#E2E9E5",
        "sidebar_bg": "#EFF4F1",
        "sidebar_sec": "#E1F2ED",
        "sidebar_text": "#111E1C",
        "sidebar_border": "#DCE5E0",
        "chart_colors": ["#136F63", "#D97757", "#4A7BA7", "#174943", "#6B8E7E", "#8B5CF6", "#D97706", "#647470"],
    },
    "SafePay Light": {
        "description": "Clean fintech light mode with SafePay teal accents.",
        "base": "light",
        "primaryColor": "#157F87",
        "backgroundColor": "#F4F7FE",
        "secondaryBackgroundColor": "#FFFFFF",
        "textColor": "#1E293B",
        "borderColor": "#E2E8F0",
        "sidebar_bg": "#FFFFFF",
        "sidebar_sec": "#F1F5F9",
        "sidebar_text": "#1E293B",
        "sidebar_border": "#E2E8F0",
        "chart_colors": ["#157F87", "#059669", "#2563EB", "#D97706", "#DC2626", "#7C3AED", "#EC4899", "#64748B"],
    },
    "SafePay Dark": {
        "description": "Sleek dark trading-desk theme with crisp teal highlights.",
        "base": "dark",
        "primaryColor": "#14B8A6",
        "backgroundColor": "#0B1120",
        "secondaryBackgroundColor": "#111827",
        "textColor": "#F1F5F9",
        "borderColor": "#1E293B",
        "sidebar_bg": "#0F172A",
        "sidebar_sec": "#1E293B",
        "sidebar_text": "#F1F5F9",
        "sidebar_border": "#1E293B",
        "chart_colors": ["#2DD4BF", "#34D399", "#60A5FA", "#FBBF24", "#F87171", "#A78BFA", "#F472B6", "#94A3B8"],
    },
    "Ocean Blue": {
        "description": "Fresh light workspace with royal ocean blue accents.",
        "base": "light",
        "primaryColor": "#0969DA",
        "backgroundColor": "#F0F6FC",
        "secondaryBackgroundColor": "#FFFFFF",
        "textColor": "#0F172A",
        "borderColor": "#CBD5E1",
        "sidebar_bg": "#FFFFFF",
        "sidebar_sec": "#E2E8F0",
        "sidebar_text": "#0F172A",
        "sidebar_border": "#CBD5E1",
        "chart_colors": ["#0969DA", "#059669", "#157F87", "#EA580C", "#DC2626", "#7C3AED", "#EC4899", "#64748B"],
    },
    "Midnight Slate": {
        "description": "High-contrast dark mode inspired by market terminals.",
        "base": "dark",
        "primaryColor": "#6366F1",
        "backgroundColor": "#09090B",
        "secondaryBackgroundColor": "#18181B",
        "textColor": "#FAFAFA",
        "borderColor": "#27272A",
        "sidebar_bg": "#111113",
        "sidebar_sec": "#18181B",
        "sidebar_text": "#FAFAFA",
        "sidebar_border": "#27272A",
        "chart_colors": ["#818CF8", "#34D399", "#38BDF8", "#FBBF24", "#FB7185", "#C084FC", "#F472B6", "#A1A1AA"],
    },
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# Supported display currencies (America USD, India INR, UK GBP)
DISPLAY_CURRENCIES: Dict[str, Dict[str, Any]] = {
    "USD": {"label": "United States — USD ($)", "symbol": "$", "country": "America", "rate_per_usd": 1.0},
    "INR": {"label": "India — INR (₹)", "symbol": "₹", "country": "India", "rate_per_usd": 83.33},
    "GBP": {"label": "United Kingdom — GBP (£)", "symbol": "£", "country": "United Kingdom", "rate_per_usd": 0.79},
}

# Reference conversion rates per 1 USD (aligned with dataset/exchange_rates.csv)
USD_RATES: Dict[str, float] = {
    "USD": 1.0,
    "INR": 83.33,
    "GBP": 0.79,
    "EUR": 0.92,
    "IDR": 15833.33,
    "ZAR": 18.40,
}


def get_currency_symbol(code: str) -> str:
    info = DISPLAY_CURRENCIES.get(code)
    if info:
        return info["symbol"]
    return f"{code} "


def convert_amount(amount: float, from_currency: str, to_currency: str) -> float:
    """Converts amount from `from_currency` to `to_currency` using fixed reference FX rates."""
    try:
        val = float(amount)
    except Exception:
        return 0.0
    fc = (from_currency or "USD").strip().upper()
    tc = (to_currency or fc).strip().upper()
    if fc == tc:
        return val
    r_from = USD_RATES.get(fc)
    r_to = USD_RATES.get(tc)
    if not r_from or not r_to:
        return val
    return (val / r_from) * r_to


def format_display_money(currency: str, amount: float) -> str:
    sym = get_currency_symbol(currency)
    try:
        val = float(amount)
    except Exception:
        val = 0.0
    if abs(val - round(val)) < 0.005:
        return f"{sym}{int(round(val)):,}"
    return f"{sym}{val:,.2f}"


def _load_raw() -> Dict[str, Any]:
    if not os.path.exists(STORE_PATH):
        return {"users": {}, "theme": "Sage Emerald"}
    try:
        with open(STORE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {"users": {}, "theme": "Sage Emerald"}
        data.setdefault("users", {})
        data.setdefault("theme", "Sage Emerald")
        return data
    except Exception:
        return {"users": {}, "theme": "Sage Emerald"}


def _save_raw(data: Dict[str, Any]) -> None:
    with open(STORE_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def _default_goals_for(currency: str) -> List[Dict[str, Any]]:
    today_iso = date.today().isoformat()
    return [
        {
            "goal_id": "goal_thailand_trip",
            "name": "Thailand Trip",
            "category": "travel",
            "target_amount": 150000.0,
            "saved_amount": 45000.0,
            "target_date": "2027-06-15",
            "notes": "Flights, hotel, local travel, and activities.",
            "created_at": today_iso,
            "contributions": [
                {"date": today_iso, "amount": 45000.0, "note": "Initial savings balance"},
            ],
        },
        {
            "goal_id": "goal_new_laptop",
            "name": "New Laptop",
            "category": "purchase",
            "target_amount": 80000.0 if currency in ("INR", "IDR") else 1800.0,
            "saved_amount": 25000.0 if currency in ("INR", "IDR") else 600.0,
            "target_date": "2027-03-30",
            "notes": "Upgrade workstation for work and studies.",
            "created_at": today_iso,
            "contributions": [
                {
                    "date": today_iso,
                    "amount": 25000.0 if currency in ("INR", "IDR") else 600.0,
                    "note": "Initial savings balance",
                },
            ],
        },
    ]


def ensure_user(user_id: str, currency: str = "USD", default_budget: float = 0.0) -> Dict[str, Any]:
    data = _load_raw()
    users = data["users"]
    if user_id not in users:
        users[user_id] = {
            "profile": {
                "display_name": user_id,
                "email": f"{user_id}@safepay.local",
                "phone": "",
                "monthly_budget": round(float(default_budget), 2) if default_budget > 0 else 50000.0,
                "alerts_low_balance": True,
                "alerts_goal_milestone": True,
                "alerts_weekly_digest": False,
                "display_currency": None,
                "password_hash": None,
            },
            "goals": _default_goals_for(currency),
            "custom_transactions": [],
        }
        _save_raw(data)
    else:
        u = users[user_id]
        u.setdefault("profile", {})
        u["profile"].setdefault("display_name", user_id)
        u["profile"].setdefault("email", f"{user_id}@safepay.local")
        u["profile"].setdefault("phone", "")
        u["profile"].setdefault("monthly_budget", round(float(default_budget), 2) if default_budget > 0 else 50000.0)
        u["profile"].setdefault("alerts_low_balance", True)
        u["profile"].setdefault("alerts_goal_milestone", True)
        u["profile"].setdefault("alerts_weekly_digest", False)
        u["profile"].setdefault("display_currency", None)
        u.setdefault("goals", [])
        u.setdefault("custom_transactions", [])
    return users[user_id]


def get_user_data(user_id: str, currency: str = "USD", default_budget: float = 0.0) -> Dict[str, Any]:
    return ensure_user(user_id, currency=currency, default_budget=default_budget)


def get_stored_password_hash(user_id: str) -> Optional[str]:
    data = _load_raw()
    u = data.get("users", {}).get(user_id.strip())
    if not u:
        return None
    return u.get("profile", {}).get("password_hash")


def update_user_profile(user_id: str, updates: Dict[str, Any]) -> None:
    data = _load_raw()
    u = data["users"].setdefault(user_id, {"profile": {}, "goals": [], "custom_transactions": []})
    u.setdefault("profile", {}).update(updates)
    _save_raw(data)


def add_goal(
    user_id: str,
    name: str,
    category: str,
    target_amount: float,
    initial_saved: float,
    target_date: str,
    notes: str = "",
) -> Dict[str, Any]:
    data = _load_raw()
    u = data["users"].setdefault(user_id, {"profile": {}, "goals": [], "custom_transactions": []})
    today_iso = date.today().isoformat()
    goal = {
        "goal_id": f"goal_{uuid.uuid4().hex[:8]}",
        "name": name.strip(),
        "category": category.strip(),
        "target_amount": round(float(target_amount), 2),
        "saved_amount": round(max(0.0, float(initial_saved)), 2),
        "target_date": target_date,
        "notes": notes.strip(),
        "created_at": today_iso,
        "contributions": [],
    }
    if goal["saved_amount"] > 0:
        goal["contributions"].append({
            "date": today_iso,
            "amount": goal["saved_amount"],
            "note": "Initial savings deposit",
        })
        u.setdefault("custom_transactions", []).append({
            "txn_id": f"tx_{uuid.uuid4().hex[:8]}",
            "date": today_iso,
            "direction": "saving",
            "amount": goal["saved_amount"],
            "category": "goal_savings",
            "description": f"Saved for {goal['name']}",
            "status": "settled",
            "source": "goal",
            "created_at": _now_iso(),
        })
    u.setdefault("goals", []).append(goal)
    _save_raw(data)
    return goal


def contribute_to_goal(user_id: str, goal_id: str, amount: float, note: str = "") -> Optional[Dict[str, Any]]:
    data = _load_raw()
    u = data["users"].get(user_id)
    if not u:
        return None
    today_iso = date.today().isoformat()
    for g in u.get("goals", []):
        if g["goal_id"] == goal_id:
            new_val = max(0.0, round(float(g["saved_amount"]) + float(amount), 2))
            delta = round(new_val - float(g["saved_amount"]), 2)
            g["saved_amount"] = new_val
            if delta != 0:
                g.setdefault("contributions", []).append({
                    "date": today_iso,
                    "amount": delta,
                    "note": note.strip() or ("Added savings" if delta > 0 else "Withdrawn from goal"),
                })
                u.setdefault("custom_transactions", []).append({
                    "txn_id": f"tx_{uuid.uuid4().hex[:8]}",
                    "date": today_iso,
                    "direction": "saving" if delta > 0 else "credit",
                    "amount": abs(delta),
                    "category": "goal_savings",
                    "description": (
                        f"Saved for {g['name']}" if delta > 0 else f"Withdrawn from {g['name']}"
                    ),
                    "status": "settled",
                    "source": "goal",
                    "created_at": _now_iso(),
                })
            _save_raw(data)
            return g
    return None


def delete_goal(user_id: str, goal_id: str) -> None:
    data = _load_raw()
    u = data["users"].get(user_id)
    if not u:
        return
    u["goals"] = [g for g in u.get("goals", []) if g["goal_id"] != goal_id]
    _save_raw(data)


def reset_user_goals(user_id: str, currency: str = "USD") -> None:
    data = _load_raw()
    u = data["users"].setdefault(user_id, {"profile": {}, "goals": [], "custom_transactions": []})
    u["goals"] = _default_goals_for(currency)
    u["custom_transactions"] = []
    _save_raw(data)


def add_custom_transaction(
    user_id: str,
    txn_date: str,
    direction: str,
    amount: float,
    category: str,
    description: str,
) -> None:
    data = _load_raw()
    u = data["users"].setdefault(user_id, {"profile": {}, "goals": [], "custom_transactions": []})
    u.setdefault("custom_transactions", []).append({
        "txn_id": f"tx_{uuid.uuid4().hex[:8]}",
        "date": txn_date,
        "direction": direction,
        "amount": round(float(amount), 2),
        "category": category.strip() or "other",
        "description": description.strip(),
        "status": "settled",
        "source": "manual",
        "created_at": _now_iso(),
    })
    _save_raw(data)


def compute_saving_points(goals: List[Dict[str, Any]], currency: str = "USD") -> Dict[str, Any]:
    """Calculates Goal Saving Points, milestones achieved, and saver tier."""
    # Scale base unit so INR/IDR users get realistic point totals similar to USD/EUR
    unit = 100.0 if currency in ("USD", "EUR") else (1000.0 if currency == "ZAR" else (500.0 if currency == "INR" else 100000.0))
    total_saved = sum(float(g.get("saved_amount", 0.0)) for g in goals)
    total_target = sum(float(g.get("target_amount", 0.0)) for g in goals)

    base_points = int(total_saved // unit)
    milestones = 0
    deposit_bonus = 0
    for g in goals:
        t = float(g.get("target_amount", 0.0))
        s = float(g.get("saved_amount", 0.0))
        if t > 0:
            pct = (s / t) * 100.0
            for m in (25, 50, 75, 100):
                if pct >= m:
                    milestones += 1
        deposit_bonus += len([c for c in g.get("contributions", []) if float(c.get("amount", 0)) > 0]) * 10

    milestone_points = milestones * 50
    total_points = base_points + milestone_points + deposit_bonus

    if total_points >= 1000:
        tier, next_tier, next_pts = "Goal Master", "Max Tier", total_points
    elif total_points >= 500:
        tier, next_tier, next_pts = "Pro Saver", "Goal Master", 1000
    elif total_points >= 200:
        tier, next_tier, next_pts = "Consistent Saver", "Pro Saver", 500
    else:
        tier, next_tier, next_pts = "Starter Saver", "Consistent Saver", 200

    return {
        "total_points": total_points,
        "base_points": base_points,
        "milestone_points": milestone_points,
        "deposit_bonus": deposit_bonus,
        "milestones_unlocked": milestones,
        "total_saved": total_saved,
        "total_target": total_target,
        "tier": tier,
        "next_tier": next_tier,
        "next_tier_points": next_pts,
        "unit": unit,
    }


def get_active_theme() -> str:
    data = _load_raw()
    t = data.get("theme", "Sage Emerald")
    return t if t in THEME_PRESETS else "Sage Emerald"


def apply_theme_preset(preset_name: str) -> None:
    if preset_name not in THEME_PRESETS:
        return
    p = THEME_PRESETS[preset_name]
    os.makedirs(os.path.dirname(CONFIG_TOML_PATH), exist_ok=True)
    colors_toml = json.dumps(p["chart_colors"])
    toml_text = f"""[theme]
base = "{p['base']}"
primaryColor = "{p['primaryColor']}"
backgroundColor = "{p['backgroundColor']}"
secondaryBackgroundColor = "{p['secondaryBackgroundColor']}"
textColor = "{p['textColor']}"
borderColor = "{p['borderColor']}"
baseRadius = "10px"
buttonRadius = "10px"
paddingTop = "1rem"
paddingBottom = "2rem"
chartCategoricalColors = {colors_toml}

[theme.sidebar]
backgroundColor = "{p['sidebar_bg']}"
secondaryBackgroundColor = "{p['sidebar_sec']}"
textColor = "{p['sidebar_text']}"
borderColor = "{p['sidebar_border']}"
primaryColor = "{p['primaryColor']}"
linkColor = "{p['primaryColor']}"
"""
    with open(CONFIG_TOML_PATH, "w", encoding="utf-8") as f:
        f.write(toml_text)

    data = _load_raw()
    data["theme"] = preset_name
    _save_raw(data)
