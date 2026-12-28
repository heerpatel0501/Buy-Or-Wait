import html
import io
import json
import os
import sys
import textwrap
from datetime import date, datetime
from decimal import Decimal

import pandas as pd
import streamlit as st
from docx import Document
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

# Must be the first Streamlit command
st.set_page_config(
    layout="wide",
    page_title="SafePay — Buy or Wait?",
    page_icon=":material/account_balance:",
    initial_sidebar_state="collapsed",
)

# Add repo root to sys.path so `code.*` resolves cleanly without stdlib shadowing
root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from code.auth import authenticate, update_password
from code.data_loader import SecureDataLoader
from code.models import FinancialEvent, FinancialProfile, PaymentOption, Request
from code.security import SecurityContext
from code.user_store import (
    DISPLAY_CURRENCIES,
    THEME_PRESETS,
    USD_RATES,
    add_custom_transaction,
    add_goal,
    apply_theme_preset,
    compute_saving_points,
    contribute_to_goal,
    convert_amount,
    delete_goal,
    format_display_money,
    get_active_theme,
    get_currency_symbol,
    get_user_data,
    reset_user_goals,
    update_user_profile,
)


@st.cache_resource
def get_loader():
    return SecureDataLoader(os.path.join(root_dir, "dataset"))


loader = get_loader()


# ---------------------------------------------------------
# EXPORT GENERATORS (PDF & DOCX)
# ---------------------------------------------------------
def _safe_float(val, default=0.0) -> float:
    try:
        return float(val)
    except Exception:
        return default


def _fmt_money(currency: str, amount: float) -> str:
    return format_display_money(currency, amount)


def _fx_note(base_currency: str, display_currency: str) -> str:
    if base_currency == display_currency:
        return f"Currency: {display_currency}"
    sample = convert_amount(1.0, base_currency, display_currency)
    return f"Display: {display_currency} (1 {base_currency} ≈ {sample:,.4f} {display_currency})"


def _inject_logo_toggle_css(is_pinned: bool, active_theme_name: str):
    t = THEME_PRESETS.get(active_theme_name, THEME_PRESETS["Sage Emerald"])
    is_dark = t["base"] == "dark"
    rail_bg = t["sidebar_bg"]
    rail_border = t["sidebar_border"]
    rail_text = t["sidebar_text"]
    rail_hover_bg = t["sidebar_sec"]
    primary = t["primaryColor"]
    canvas_bg = t["backgroundColor"]
    card_bg = t["secondaryBackgroundColor"]
    card_border = t["borderColor"]
    text_main = t["textColor"]
    muted = "#94A3B8" if is_dark else "#647470"
    active_bg = "rgba(20, 184, 166, 0.16)" if is_dark else "#E1F2ED"
    active_fg = "#5EEAD4" if is_dark else "#0F5E55"
    shadow_col = "rgba(0, 0, 0, 0.45)" if is_dark else "rgba(17, 30, 28, 0.08)"
    hero_bg = "linear-gradient(135deg, #174943 0%, #1F5C53 60%, #1A524B 100%)"
    pill_mint_bg = "rgba(19, 111, 99, 0.22)" if is_dark else "#E6F4F0"
    pill_mint_fg = "#5EEAD4" if is_dark else "#0F5E55"
    pill_coral_bg = "rgba(217, 119, 87, 0.22)" if is_dark else "#FDEEE9"
    pill_coral_fg = "#FCA588" if is_dark else "#B85334"
    pill_blue_bg = "rgba(74, 123, 167, 0.22)" if is_dark else "#EAF1F7"
    pill_blue_fg = "#93C5FD" if is_dark else "#35618A"
    block_empty = "rgba(255,255,255,0.10)" if is_dark else "#E6ECE9"
    rail_w = "240px" if is_pinned else "66px"
    label_opacity = "1" if is_pinned else "0"
    label_tx = "0px" if is_pinned else "-6px"
    main_pad_left = "262px" if is_pinned else "88px"

    st.html(
        f"""
        <style>
        /* Hide Streamlit's default >> sidebar button & native sidebar */
        [data-testid="stSidebar"],
        [data-testid="stExpandSidebarButton"],
        [data-testid="stSidebarCollapsedControl"],
        button[kind="headerNoPadding"][data-testid="stBaseButton-headerNoPadding"] {{
            display: none !important;
        }}

        /* Soft sage canvas */
        .stApp {{
            background-color: {canvas_bg} !important;
        }}

        /* Shift main workspace cleanly to clear the left icon rail */
        section.main .block-container,
        [data-testid="stMainBlockContainer"] {{
            padding-left: {main_pad_left} !important;
            padding-right: 1.6rem !important;
            padding-top: 1.2rem !important;
            max-width: 100% !important;
            transition: padding-left 0.28s cubic-bezier(0.4, 0, 0.2, 1);
        }}

        /* Crisp white bordered containers */
        div[data-testid="stVerticalBlockBorderWrapper"] {{
            background-color: {card_bg} !important;
            border: 1px solid {card_border} !important;
            border-radius: 16px !important;
            box-shadow: 0 1px 3px rgba(17, 30, 28, 0.03) !important;
        }}

        /* Floating sleek sage-mint left navigation rail */
        .st-key-sp_nav_rail {{
            position: fixed !important;
            top: 0px !important;
            left: 0px !important;
            bottom: 0px !important;
            width: {rail_w} !important;
            background: {rail_bg} !important;
            border-right: 1px solid {rail_border} !important;
            border-radius: 0px !important;
            padding: 16px 10px !important;
            box-shadow: 2px 0 18px {shadow_col} !important;
            overflow-x: hidden !important;
            overflow-y: auto !important;
            z-index: 9999 !important;
            display: flex !important;
            flex-direction: column !important;
            gap: 4px !important;
            transition: width 0.28s cubic-bezier(0.4, 0, 0.2, 1), box-shadow 0.28s ease !important;
        }}

        .st-key-sp_nav_rail:hover {{
            width: 240px !important;
            box-shadow: 8px 0 36px {shadow_col} !important;
        }}

        .st-key-sp_nav_rail > div {{
            gap: 4px !important;
        }}

        .st-key-sp_nav_rail::-webkit-scrollbar {{
            width: 0px;
        }}

        /* Profile header inside rail */
        .sp-rail-profile {{
            display: flex;
            align-items: center;
            gap: 12px;
            padding: 8px 4px 12px 4px;
            margin-bottom: 4px;
            border-bottom: 1px solid {rail_border};
            white-space: nowrap;
            overflow: hidden;
        }}
        .sp-rail-avatar {{
            position: relative;
            flex-shrink: 0;
            width: 38px;
            height: 38px;
            border-radius: 999px;
            background: {active_bg};
            color: {active_fg};
            border: 1px solid {rail_border};
            font-weight: 800;
            font-size: 0.85rem;
            display: flex;
            align-items: center;
            justify-content: center;
        }}
        .sp-rail-dot {{
            position: absolute;
            right: -1px;
            bottom: -1px;
            width: 10px;
            height: 10px;
            border-radius: 999px;
            background: #10B981;
            border: 2px solid {rail_bg};
        }}
        .sp-rail-meta {{
            opacity: {label_opacity};
            transform: translateX({label_tx});
            transition: opacity 0.18s ease, transform 0.24s ease;
            overflow: hidden;
        }}
        .sp-rail-name {{
            font-size: 0.88rem;
            font-weight: 700;
            color: {rail_text};
            line-height: 1.2;
        }}
        .sp-rail-role {{
            font-size: 0.72rem;
            color: {muted};
            line-height: 1.2;
        }}
        .st-key-sp_nav_rail:hover .sp-rail-meta {{
            opacity: 1 !important;
            transform: translateX(0px) !important;
        }}

        .sp-rail-section-label {{
            font-size: 0.65rem;
            font-weight: 700;
            letter-spacing: 0.08em;
            color: {muted};
            text-transform: uppercase;
            padding: 8px 10px 2px 10px;
            white-space: nowrap;
            opacity: {label_opacity};
            transition: opacity 0.16s ease;
        }}
        .st-key-sp_nav_rail:hover .sp-rail-section-label {{
            opacity: 1 !important;
        }}

        .sp-rail-divider {{
            height: 1px;
            background: {rail_border};
            margin: 6px 4px;
        }}

        /* Nav buttons matching mint active bar */
        .st-key-sp_nav_rail button {{
            display: flex !important;
            align-items: center !important;
            justify-content: flex-start !important;
            width: 100% !important;
            min-height: 40px !important;
            padding: 0.45rem 0.72rem !important;
            border-radius: 10px !important;
            border: none !important;
            border-left: 3px solid transparent !important;
            white-space: nowrap !important;
            overflow: hidden !important;
            gap: 12px !important;
            transition: background-color 0.2s ease, transform 0.16s ease, color 0.18s ease !important;
        }}

        .st-key-sp_nav_rail button[kind="secondary"] {{
            background: transparent !important;
            color: {rail_text} !important;
            box-shadow: none !important;
        }}

        .st-key-sp_nav_rail button[kind="secondary"]:hover {{
            background: {rail_hover_bg} !important;
            color: {active_fg} !important;
            transform: translateX(2px) !important;
        }}

        .st-key-sp_nav_rail button[kind="primary"] {{
            background: {active_bg} !important;
            color: {active_fg} !important;
            border-left: 3px solid {primary} !important;
            box-shadow: none !important;
        }}

        .st-key-safepay_logo_toggle button {{
            background: transparent !important;
            color: {rail_text} !important;
            border-left: 3px solid transparent !important;
            font-weight: 800 !important;
            font-size: 1rem !important;
            letter-spacing: -0.02em !important;
            padding-left: 0.5rem !important;
        }}
        .st-key-safepay_logo_toggle button span[data-testid="stIconMaterial"] {{
            background: {primary} !important;
            color: #FFFFFF !important;
            border-radius: 9px !important;
            padding: 6px !important;
            font-size: 1.05rem !important;
        }}

        .st-key-sp_nav_rail button p {{
            opacity: {label_opacity} !important;
            transform: translateX({label_tx}) !important;
            transition: opacity 0.16s ease, transform 0.22s ease !important;
            margin: 0 !important;
            font-size: 0.86rem !important;
            font-weight: 600 !important;
        }}
        .st-key-sp_nav_rail:hover button p {{
            opacity: 1 !important;
            transform: translateX(0px) !important;
        }}
        .st-key-sp_nav_rail button span[data-testid="stIconMaterial"] {{
            flex-shrink: 0 !important;
            font-size: 1.15rem !important;
        }}

        /* Editorial typography & bento cards */
        .sp-eyebrow {{
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.09em;
            text-transform: uppercase;
            color: {muted};
            margin-bottom: 2px;
        }}
        .sp-page-title {{
            font-size: 1.9rem;
            font-weight: 800;
            letter-spacing: -0.03em;
            color: {text_main};
            line-height: 1.12;
            margin: 0;
        }}
        .sp-page-sub {{
            font-size: 0.9rem;
            color: {muted};
            margin-top: 3px;
        }}

        /* Deep Pine Hero Card (Available balance) */
        .sp-hero-card {{
            background: {hero_bg};
            border-radius: 16px;
            padding: 18px 20px 14px 20px;
            color: #FFFFFF;
            height: 100%;
            box-shadow: 0 6px 20px rgba(23, 73, 67, 0.18);
        }}
        .sp-hero-label {{
            font-size: 0.84rem;
            color: rgba(255,255,255,0.78);
            font-weight: 500;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }}
        .sp-hero-val {{
            font-size: 2rem;
            font-weight: 800;
            letter-spacing: -0.03em;
            color: #FFFFFF;
            margin: 6px 0 2px 0;
            font-variant-numeric: tabular-nums;
        }}
        .sp-hero-cur {{
            font-size: 0.78rem;
            font-weight: 600;
            color: rgba(255,255,255,0.68);
            margin-left: 6px;
        }}
        .sp-hero-foot {{
            display: flex;
            justify-content: space-between;
            gap: 12px;
            border-top: 1px solid rgba(255,255,255,0.14);
            padding-top: 10px;
            margin-top: 10px;
            font-size: 0.78rem;
            color: rgba(255,255,255,0.82);
        }}
        .sp-dot-mint {{
            display: inline-block; width: 7px; height: 7px; border-radius: 99px; background: #6EE7B7; margin-right: 5px;
        }}
        .sp-dot-teal {{
            display: inline-block; width: 7px; height: 7px; border-radius: 99px; background: #93C5FD; margin-right: 5px;
        }}

        /* White KPI card */
        .sp-kpi-top {{
            font-size: 0.82rem;
            color: {muted};
            font-weight: 600;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }}
        .sp-kpi-val {{
            font-size: 1.55rem;
            font-weight: 800;
            letter-spacing: -0.025em;
            color: {text_main};
            margin: 4px 0 0 0;
            font-variant-numeric: tabular-nums;
        }}
        .sp-kpi-sub {{
            font-size: 0.76rem;
            color: {muted};
            margin-top: 2px;
        }}

        /* Soft semantic pills */
        .sp-pill {{
            display: inline-block;
            padding: 3px 9px;
            border-radius: 999px;
            font-size: 0.72rem;
            font-weight: 700;
            white-space: nowrap;
        }}
        .sp-pill-mint {{ background: {pill_mint_bg}; color: {pill_mint_fg}; }}
        .sp-pill-coral {{ background: {pill_coral_bg}; color: {pill_coral_fg}; }}
        .sp-pill-blue {{ background: {pill_blue_bg}; color: {pill_blue_fg}; }}

        /* Card header */
        .sp-card-hdr {{
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            margin-bottom: 10px;
        }}
        .sp-card-title {{
            font-size: 1.05rem;
            font-weight: 800;
            color: {text_main};
            line-height: 1.2;
        }}
        .sp-card-sub {{
            font-size: 0.76rem;
            color: {muted};
            margin-top: 2px;
        }}

        /* Spending plan horizontal bar */
        .sp-plan-row {{
            margin-bottom: 12px;
        }}
        .sp-plan-top {{
            display: flex;
            justify-content: space-between;
            font-size: 0.82rem;
            margin-bottom: 5px;
        }}
        .sp-plan-cat {{ font-weight: 700; color: {text_main}; }}
        .sp-plan-amt {{ font-weight: 600; color: {muted}; font-variant-numeric: tabular-nums; }}
        .sp-plan-track {{
            width: 100%; height: 6px; border-radius: 99px; background: {block_empty}; overflow: hidden;
        }}
        .sp-plan-fill {{ height: 100%; border-radius: 99px; }}
        .sp-plan-left {{
            text-align: right; font-size: 0.7rem; color: {muted}; margin-top: 3px;
        }}

        /* Segmented block progress bar (Savings goals) */
        .sp-seg-row {{
            margin-bottom: 14px;
        }}
        .sp-seg-hdr {{
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            margin-bottom: 2px;
        }}
        .sp-seg-name {{ font-size: 0.84rem; font-weight: 700; color: {text_main}; }}
        .sp-seg-pct {{ font-size: 0.78rem; font-weight: 800; }}
        .sp-seg-meta {{ font-size: 0.72rem; color: {muted}; margin-bottom: 6px; }}
        .sp-seg-bar {{
            display: flex;
            gap: 3px;
            align-items: center;
        }}
        .sp-seg-b {{
            flex: 1;
            height: 7px;
            border-radius: 2px;
            background: {block_empty};
        }}

        /* Recent transactions table */
        .sp-tx-table {{
            width: 100%;
            border-collapse: collapse;
            font-size: 0.82rem;
        }}
        .sp-tx-table th {{
            text-align: left;
            font-size: 0.68rem;
            font-weight: 700;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            color: {muted};
            padding: 8px 6px;
            border-bottom: 1px solid {card_border};
        }}
        .sp-tx-table td {{
            padding: 10px 6px;
            border-bottom: 1px solid {card_border};
            vertical-align: middle;
            color: {text_main};
        }}
        .sp-tx-table tr:last-child td {{ border-bottom: none; }}
        .sp-tx-title {{ font-weight: 700; color: {text_main}; }}
        .sp-tx-sub {{ font-size: 0.71rem; color: {muted}; }}
        .sp-tx-amt-pos {{ font-weight: 800; color: {primary}; text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
        .sp-tx-amt-neg {{ font-weight: 800; color: {text_main}; text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}

        /* Upcoming payments mini cards */
        .sp-bill-grid {{
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 10px;
            margin-top: 4px;
        }}
        .sp-bill-card {{
            border: 1px solid {card_border};
            border-radius: 12px;
            padding: 12px;
            background: {card_bg};
        }}
        .sp-date-pill {{
            display: inline-flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            background: {canvas_bg};
            border: 1px solid {card_border};
            border-radius: 8px;
            padding: 4px 8px;
            line-height: 1.05;
            margin-bottom: 10px;
        }}
        .sp-date-day {{ font-size: 0.92rem; font-weight: 800; color: {text_main}; }}
        .sp-date-mon {{ font-size: 0.62rem; font-weight: 700; color: {muted}; text-transform: uppercase; }}
        .sp-bill-name {{ font-size: 0.8rem; font-weight: 700; color: {text_main}; margin-bottom: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
        .sp-bill-amt {{ font-size: 0.92rem; font-weight: 800; color: {text_main}; font-variant-numeric: tabular-nums; }}
        .sp-bill-foot {{ font-size: 0.68rem; color: {muted}; margin-top: 6px; }}

        .sp-footer-row {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-top: 1px solid {card_border};
            padding-top: 10px;
            margin-top: 10px;
            font-size: 0.8rem;
            color: {muted};
        }}
        .sp-footer-strong {{
            font-weight: 800;
            color: {text_main};
            font-variant-numeric: tabular-nums;
        }}
        </style>
        """
    )


def _fmt_pdf_money(currency: str, amount_str: str) -> str:
    val = _safe_float(amount_str, None)
    if val is None:
        return f"{currency} {amount_str}".strip()
    if abs(val - round(val)) < 0.005:
        return f"{currency} {int(round(val)):,}"
    return f"{currency} {val:,.2f}"


def generate_pdf(data_dict: dict, req_id: str, currency: str = "", req_text: str = "", base_currency: str = "") -> io.BytesIO:
    src_cur = base_currency or currency
    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter
    y = height - 55

    p.setFont("Helvetica-Bold", 18)
    p.drawString(50, y, "SafePay Financial Decision Report")
    y -= 24

    p.setFont("Helvetica", 10)
    p.drawString(50, y, f"Request ID: {req_id}    |    Currency: {currency}    |    Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    y -= 18
    p.line(50, y, width - 50, y)
    y -= 22

    if req_text:
        p.setFont("Helvetica-Bold", 11)
        p.drawString(50, y, "Request Question")
        y -= 16
        p.setFont("Helvetica", 10)
        for line in textwrap.wrap(str(req_text), width=92):
            p.drawString(60, y, line)
            y -= 14
        y -= 10

    safe_disp = convert_amount(_safe_float(data_dict.get("amount_safe_to_pay", "0")), src_cur, currency)
    p.setFont("Helvetica-Bold", 12)
    p.drawString(50, y, "Decision Summary")
    y -= 18
    p.setFont("Helvetica", 10)
    fields = [
        ("Affordability Status", str(data_dict.get("affordability_status", "")).replace("_", " ").title()),
        ("Recommended Method", str(data_dict.get("recommended_payment_method", "")).replace("_", " ").title()),
        ("Amount Safe to Pay Today", _fmt_pdf_money(currency, str(safe_disp))),
        ("Earliest Date for Full Payment", str(data_dict.get("earliest_date_for_full_payment", "")) or "Not within 90 days"),
        ("Spending Changes Needed", str(data_dict.get("spending_changes_needed", "none"))),
    ]
    for label, val in fields:
        p.setFont("Helvetica-Bold", 10)
        p.drawString(60, y, f"{label}:")
        p.setFont("Helvetica", 10)
        p.drawString(235, y, val[:70])
        y -= 16

    y -= 8
    p.setFont("Helvetica-Bold", 12)
    p.drawString(50, y, "Payment Plan Schedule")
    y -= 18
    p.setFont("Helvetica", 10)
    pp = str(data_dict.get("payment_plan", "none"))
    if pp and pp != "none":
        for i, part in enumerate(pp.split("|"), start=1):
            if ":" in part:
                dt, amt = part.split(":", 1)
                amt_conv = convert_amount(_safe_float(amt), src_cur, currency)
                p.drawString(60, y, f"Payment {i}: {dt}  -  {_fmt_pdf_money(currency, str(amt_conv))}")
                y -= 14
    else:
        p.drawString(60, y, "No payment recommended.")
        y -= 14

    y -= 10
    p.setFont("Helvetica-Bold", 12)
    p.drawString(50, y, "Reasoning & Financial Facts")
    y -= 16
    p.setFont("Helvetica", 10)
    for line in textwrap.wrap(str(data_dict.get("decision_explanation", "")), width=92):
        p.drawString(60, y, line)
        y -= 14

    y -= 12
    p.setFont("Helvetica-Bold", 12)
    p.drawString(50, y, "Deterministic Verification Proof")
    y -= 16
    p.setFont("Helvetica", 10)
    is_verif = bool(data_dict.get("is_verified", False))
    p.drawString(60, y, f"Verification Status: {'PASS' if is_verif else 'FAIL'}")
    y -= 14
    proof_text = (
        "Evaluated 90-day daily cash-flow projection against the minimum balance requirement, "
        "payment option schedule, max installment months, and flexible-only spending changes."
    )
    for line in textwrap.wrap(proof_text, width=92):
        p.drawString(60, y, line)
        y -= 14

    p.showPage()
    p.save()
    buffer.seek(0)
    return buffer


def generate_docx(data_dict: dict, req_id: str, currency: str = "", req_text: str = "", base_currency: str = "") -> io.BytesIO:
    src_cur = base_currency or currency
    safe_disp = convert_amount(_safe_float(data_dict.get("amount_safe_to_pay", "0")), src_cur, currency)
    doc = Document()
    doc.add_heading("SafePay Financial Decision Report", level=0)
    doc.add_paragraph(
        f"Request ID: {req_id} | Currency: {currency} | Date Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    )

    if req_text:
        doc.add_heading("Request Question", level=2)
        doc.add_paragraph(str(req_text))

    doc.add_heading("Decision Summary", level=2)
    table = doc.add_table(rows=5, cols=2)
    table.style = "Table Grid"
    rows = [
        ("Affordability Status", str(data_dict.get("affordability_status", "")).replace("_", " ").title()),
        ("Recommended Method", str(data_dict.get("recommended_payment_method", "")).replace("_", " ").title()),
        ("Amount Safe to Pay Today", _fmt_money(currency, safe_disp)),
        ("Earliest Date for Full Payment", str(data_dict.get("earliest_date_for_full_payment", "")) or "Not within 90 days"),
        ("Spending Changes Needed", str(data_dict.get("spending_changes_needed", "none"))),
    ]
    for i, (k, v) in enumerate(rows):
        table.cell(i, 0).text = k
        table.cell(i, 1).text = v

    doc.add_heading("Payment Plan Schedule", level=2)
    pp = str(data_dict.get("payment_plan", "none"))
    if pp and pp != "none":
        ptable = doc.add_table(rows=1, cols=3)
        ptable.style = "Table Grid"
        ptable.cell(0, 0).text = "#"
        ptable.cell(0, 1).text = "Date"
        ptable.cell(0, 2).text = "Amount"
        for i, part in enumerate(pp.split("|"), start=1):
            if ":" in part:
                dt, amt = part.split(":", 1)
                amt_conv = convert_amount(_safe_float(amt), src_cur, currency)
                rc = ptable.add_row().cells
                rc[0].text = str(i)
                rc[1].text = dt
                rc[2].text = _fmt_money(currency, amt_conv)
    else:
        doc.add_paragraph("No payment recommended.")

    doc.add_heading("Reasoning & Financial Facts", level=2)
    doc.add_paragraph(str(data_dict.get("decision_explanation", "")))

    doc.add_heading("Deterministic Verification Proof", level=2)
    is_verif = bool(data_dict.get("is_verified", False))
    doc.add_paragraph(f"Pass/Fail: {'PASS' if is_verif else 'FAIL'}")
    doc.add_paragraph(
        "Checks executed: 90-day deterministic balance trajectory, minimum balance safety check, "
        "payment-option match, max installment months, and flexible-only spending changes."
    )

    buffer = io.BytesIO()
    doc.save(buffer)
    buffer.seek(0)
    return buffer


# ---------------------------------------------------------
# BACKEND ENGINE WRAPPER
# ---------------------------------------------------------
def parse_profile(row) -> FinancialProfile:
    def parse_list(s):
        if not s:
            return []
        return [x.strip() for x in str(s).split("|") if x.strip()]

    return FinancialProfile(
        user_id=row["user_id"],
        home_currency=row["home_currency"],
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
        event_id=row["event_id"],
        user_id=row["user_id"],
        event_type=row["event_type"],
        description=row["description"],
        category=row["category"],
        direction=row["direction"],
        amount=Decimal("0.0") if has_blank else Decimal(str(raw_amt)),
        currency=row["currency"],
        event_date=datetime.strptime(str(row["event_date"]), "%Y-%m-%d").date(),
        settlement_date=datetime.strptime(str(row["settlement_date"]), "%Y-%m-%d").date() if str(row["settlement_date"]).strip() else None,
        status=row["status"],
        linked_event_id=row["linked_event_id"] if str(row["linked_event_id"]).strip() else None,
        flexibility=row["flexibility"],
        minimum_allowed_amount=Decimal(str(row["minimum_allowed_amount"])) if str(row["minimum_allowed_amount"]).strip() else None,
        has_blank_amount=has_blank,
    )


def parse_request(row) -> Request:
    return Request(
        request_id=row["request_id"],
        user_id=row["user_id"],
        request_date=datetime.strptime(str(row["request_date"]), "%Y-%m-%d").date(),
        request_type=row["request_type"],
        requested_amount=Decimal(str(row["requested_amount"])),
        desired_completion_date=datetime.strptime(str(row["desired_completion_date"]), "%Y-%m-%d").date() if str(row["desired_completion_date"]).strip() else None,
        allows_partial_payment=str(row["allows_partial_payment"]).lower() == "true",
        request_text=row["request_text"],
    )


def parse_payment_option(row) -> PaymentOption:
    return PaymentOption(
        payment_option_id=row["payment_option_id"],
        payment_method=row["payment_method"],
        payment_amount=Decimal(str(row["payment_amount"])),
        number_of_payments=int(row["number_of_payments"]),
        first_payment_date=datetime.strptime(str(row["first_payment_date"]), "%Y-%m-%d").date(),
        payment_frequency_days=int(row["payment_frequency_days"]) if str(row["payment_frequency_days"]).strip() else None,
        total_payable_amount=Decimal(str(row["total_payable_amount"])),
    )


def run_backend(req_row, prof_row, events_df, opts_df, messages_df, images_df, rates_df):
    from code.explanation import build_explanation
    from code.llm import LLMProvider
    from code.optimizer import Optimizer, format_decimal
    from code.resolver import ConflictResolver
    from code.simulator import Simulator
    from code.solver import Solver
    from code.state import FinancialStateLayer
    from code.verifier import Verifier

    api_key = os.environ.get("GEMINI_API_KEY")
    req_obj = parse_request(req_row)
    prof_obj = parse_profile(prof_row)
    event_objs = [parse_event(r) for _, r in events_df.iterrows()]
    payment_opts = [parse_payment_option(r) for _, r in opts_df.iterrows()]

    resolver = ConflictResolver()
    state_layer = FinancialStateLayer(rates_df)

    extracted_facts = []
    if api_key:
        try:
            llm_provider = LLMProvider(api_key=api_key)
            image_dir = os.path.join(root_dir, "dataset", "media", "images")
            extracted_facts = llm_provider.extract_facts(req_obj.request_id, messages_df, images_df, events_df, image_dir)
        except Exception as e:
            print(f"LLM extraction error safely handled: {type(e).__name__}")

    resolved_events, metadata = resolver.resolve_with_metadata(event_objs, extracted_facts)
    current_state = state_layer.reconstruct(resolved_events, req_obj, prof_obj, metadata=metadata)

    simulator = Simulator(prof_obj, current_state)
    solver = Solver(simulator, req_obj, payment_opts)
    candidates, amt_safe, earliest_full = solver.generate_candidate_plans()

    optimizer = Optimizer(prof_obj, req_obj)
    best_plan = optimizer.rank_plans(candidates)
    verifier = Verifier(simulator, req_obj, payment_opts)

    output_row = {
        "request_id": req_obj.request_id,
        "amount_safe_to_pay": format_decimal(amt_safe),
        "earliest_date_for_full_payment": earliest_full if earliest_full else "",
        "spending_changes_needed": "none",
    }

    if not best_plan:
        output_row["affordability_status"] = "not_affordable"
        output_row["recommended_payment_method"] = "not_recommended"
        output_row["payment_plan"] = "none"
        is_verified = verifier.verify(output_row, best_plan)
        _, lowest_bal, history = simulator.simulate(req_obj.request_date, {}, [], return_timeline=True)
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
            output_row["spending_changes_needed"] = "|".join(sc_strs)

        if out_method == "full_payment":
            output_row["affordability_status"] = "affordable_now" if not sc_changes else "affordable_with_plan"
        elif out_method == "wait":
            output_row["affordability_status"] = "affordable_later"
        else:
            output_row["affordability_status"] = "affordable_with_plan"

        output_row["recommended_payment_method"] = out_method
        output_row["payment_plan"] = out_plan

        is_verified = verifier.verify(output_row, best_plan)
        if not is_verified:
            output_row["affordability_status"] = "not_affordable"
            output_row["recommended_payment_method"] = "not_recommended"
            output_row["payment_plan"] = "none"
            output_row["spending_changes_needed"] = "none"
            _, lowest_bal, history = simulator.simulate(req_obj.request_date, {}, [], return_timeline=True)
        else:
            _, lowest_bal, history = simulator.simulate(req_obj.request_date, best_plan["plan"], sc_changes, return_timeline=True)

    output_row["decision_explanation"] = build_explanation(
        prof_obj,
        req_obj,
        amt_safe,
        output_row["affordability_status"],
        output_row["recommended_payment_method"],
        best_plan if is_verified else None,
        earliest_full,
        lowest_bal,
    )
    return output_row, is_verified, history


@st.cache_data(show_spinner=False)
def run_deterministic_engine_cached(req_dict, prof_dict, events_json, opts_json, msgs_json, imgs_json, rates_json):
    events_df = pd.DataFrame(json.loads(events_json))
    opts_df = pd.DataFrame(json.loads(opts_json))
    messages_df = pd.DataFrame(json.loads(msgs_json))
    images_df = pd.DataFrame(json.loads(imgs_json))
    rates_df = pd.DataFrame(json.loads(rates_json))
    return run_backend(req_dict, prof_dict, events_df, opts_df, messages_df, images_df, rates_df)


def build_unified_transactions(events_df: pd.DataFrame, custom_txns: list, base_currency: str, display_currency: str = None) -> pd.DataFrame:
    target_cur = display_currency or base_currency
    rows = []
    if events_df is not None and not events_df.empty:
        for _, r in events_df.iterrows():
            amt_raw = r.get("amount", "")
            if str(amt_raw).strip() == "":
                continue
            ev_cur = str(r.get("currency", base_currency))
            rows.append({
                "date": str(r.get("event_date", "")),
                "direction": str(r.get("direction", "debit")),
                "amount": round(convert_amount(_safe_float(amt_raw), ev_cur, target_cur), 2),
                "currency": target_cur,
                "category": str(r.get("category", "other")),
                "description": str(r.get("description", "")),
                "status": str(r.get("status", "settled")),
                "event_type": str(r.get("event_type", "expense")),
                "source": "bank",
            })
    for tx in custom_txns or []:
        rows.append({
            "date": str(tx.get("date", date.today().isoformat())),
            "direction": str(tx.get("direction", "debit")),
            "amount": round(convert_amount(_safe_float(tx.get("amount", 0.0)), base_currency, target_cur), 2),
            "currency": target_cur,
            "category": str(tx.get("category", "goal_savings")),
            "description": str(tx.get("description", "")),
            "status": str(tx.get("status", "settled")),
            "event_type": str(tx.get("source", "manual")),
            "source": str(tx.get("source", "manual")),
        })
    if not rows:
        return pd.DataFrame(
            columns=["date", "direction", "amount", "currency", "category", "description", "status", "event_type", "source"]
        )
    df = pd.DataFrame(rows)
    df["date_dt"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.sort_values("date_dt", ascending=False).reset_index(drop=True)
    return df


# ---------------------------------------------------------
# LANDING PAGE (FRONT PAGE) & LOGIN PAGE (Sage Emerald)
# ---------------------------------------------------------
def _brand_bars_svg(bar_color: str = "#0E6B5D", accent: str = "#34D399", size: int = 28) -> str:
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg">'
        f'<rect x="3" y="21" width="5" height="8" rx="2" fill="{accent}"/>'
        f'<rect x="10.5" y="15" width="5" height="14" rx="2" fill="{bar_color}"/>'
        f'<rect x="18" y="9" width="5" height="20" rx="2" fill="{bar_color}"/>'
        f'<rect x="25.5" y="4" width="5" height="25" rx="2" fill="{accent}"/>'
        f'</svg>'
    )


def _inject_public_page_css():
    st.html(
        """
        <style>
        /* Clean full-bleed public shell (no default >> sidebar chrome) */
        [data-testid="stSidebar"],
        [data-testid="stExpandSidebarButton"],
        [data-testid="stSidebarCollapsedControl"],
        button[kind="headerNoPadding"][data-testid="stBaseButton-headerNoPadding"] {
            display: none !important;
        }
        [data-testid="stHeader"] {
            background: transparent !important;
        }
        .stApp {
            background: radial-gradient(circle at 78% 26%, #E2F3EC 0%, #F1F8F5 38%, #F6FAF8 100%) !important;
        }
        [data-testid="stMainBlockContainer"] {
            max-width: 1180px !important;
            padding-top: 1.4rem !important;
            padding-bottom: 3rem !important;
            margin: 0 auto !important;
        }

        /* Navbar */
        .sp-pub-nav {
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 8px 4px 14px 4px;
        }
        .sp-pub-brand {
            display: inline-flex;
            align-items: center;
            gap: 10px;
            font-size: 1.45rem;
            font-weight: 800;
            letter-spacing: -0.03em;
            color: #0B2E29;
        }
        .sp-pub-links {
            display: flex;
            align-items: center;
            gap: 28px;
        }
        .sp-pub-links a {
            color: #1F3D37 !important;
            text-decoration: none !important;
            font-size: 0.92rem;
            font-weight: 600;
        }
        .sp-pub-links a:hover {
            color: #0E6B5D !important;
        }

        /* Pill buttons */
        .st-key-land_try_top button,
        .st-key-land_try_hero button {
            background: linear-gradient(135deg, #0B4A40, #0F6B5D) !important;
            color: #FFFFFF !important;
            border: none !important;
            border-radius: 999px !important;
            font-weight: 700 !important;
            padding: 0.62rem 1.35rem !important;
            box-shadow: 0 8px 20px rgba(11, 74, 64, 0.22) !important;
        }
        .st-key-land_try_top button:hover,
        .st-key-land_try_hero button:hover {
            background: linear-gradient(135deg, #083931, #0C5A4E) !important;
            transform: translateY(-1px);
        }
        .sp-outline-cta {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            padding: 0.60rem 1.35rem;
            border-radius: 999px;
            border: 1.5px solid #0E4D43;
            color: #0E4D43 !important;
            font-weight: 700;
            font-size: 0.92rem;
            text-decoration: none !important;
            background: rgba(255,255,255,0.72);
            height: 44px;
            width: 100%;
            box-sizing: border-box;
        }
        .sp-outline-cta:hover {
            background: #E4F3EE;
        }

        /* Hero typography */
        .sp-hero-h1 {
            font-size: 3.15rem;
            line-height: 1.08;
            font-weight: 800;
            letter-spacing: -0.04em;
            color: #082F29;
            margin: 18px 0 14px 0;
        }
        .sp-hero-p {
            font-size: 1.12rem;
            line-height: 1.55;
            color: #36524C;
            max-width: 470px;
            margin-bottom: 24px;
        }
        .sp-trust-row {
            display: flex;
            flex-wrap: wrap;
            gap: 20px;
            margin-top: 22px;
            font-size: 0.85rem;
            font-weight: 600;
            color: #264A42;
        }
        .sp-trust-item {
            display: inline-flex;
            align-items: center;
            gap: 6px;
        }

        /* Laptop Dashboard Preview Mockup */
        .sp-stage {
            position: relative;
            padding: 28px 18px 22px 18px;
            min-height: 360px;
            display: flex;
            align-items: center;
            justify-content: center;
        }
        .sp-halo {
            position: absolute;
            width: 330px;
            height: 330px;
            border-radius: 999px;
            background: radial-gradient(circle, rgba(16, 130, 108, 0.20) 0%, rgba(16, 130, 108, 0.04) 68%, transparent 100%);
            top: 8px;
            right: 40px;
        }
        .sp-laptop {
            position: relative;
            width: 100%;
            max-width: 430px;
            z-index: 2;
        }
        .sp-laptop-screen {
            background: #FFFFFF;
            border: 8px solid #162321;
            border-radius: 14px 14px 6px 6px;
            padding: 12px;
            box-shadow: 0 22px 48px rgba(10, 48, 41, 0.20);
        }
        .sp-mock-grid {
            display: grid;
            grid-template-columns: 74px 1fr;
            gap: 8px;
        }
        .sp-mock-rail {
            background: #EFF5F2;
            border-radius: 8px;
            padding: 8px 6px;
        }
        .sp-mock-dot { height: 7px; border-radius: 4px; background: #CBE0D9; margin-bottom: 7px; }
        .sp-mock-dot.act { background: #0E6B5D; width: 85%; }
        .sp-mock-top {
            background: linear-gradient(135deg, #174943, #1F5C53);
            color: #FFF;
            border-radius: 8px;
            padding: 9px 10px;
            margin-bottom: 8px;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }
        .sp-mock-bars {
            display: flex;
            align-items: flex-end;
            gap: 5px;
            height: 62px;
            padding: 8px;
            border: 1px solid #E6EEEC;
            border-radius: 8px;
            background: #FAFCFB;
        }
        .sp-mb { flex: 1; border-radius: 3px 3px 0 0; }
        .sp-laptop-base {
            height: 12px;
            width: 112%;
            margin-left: -6%;
            background: linear-gradient(180deg, #DDE5E2 0%, #B8C7C1 100%);
            border-radius: 0 0 12px 12px;
            box-shadow: 0 10px 24px rgba(10, 48, 41, 0.14);
        }
        .sp-float-card {
            position: absolute;
            z-index: 3;
            background: #FFFFFF;
            border: 1px solid #E2ECE8;
            border-radius: 14px;
            padding: 10px 14px;
            box-shadow: 0 14px 30px rgba(10, 48, 41, 0.14);
            font-size: 0.80rem;
            color: #0B2E29;
            font-weight: 700;
            display: flex;
            flex-direction: column;
            gap: 6px;
        }
        .sp-float-tr { top: 8px; right: -4px; }
        .sp-float-br { bottom: 26px; right: -8px; flex-direction: row; align-items: center; gap: 10px; padding: 12px 16px; }
        .sp-fc-row { display: flex; align-items: center; gap: 7px; font-weight: 700; }
        .sp-fc-ico {
            width: 24px; height: 24px; border-radius: 99px;
            background: #E1F2ED; color: #0E6B5D;
            display: inline-flex; align-items: center; justify-content: center; font-size: 0.78rem;
        }

        /* 4-Feature Bottom Strip */
        .sp-feature-strip {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 12px;
            background: rgba(255, 255, 255, 0.90);
            border: 1px solid #E2ECE8;
            border-radius: 18px;
            padding: 18px 22px;
            box-shadow: 0 10px 28px rgba(11, 46, 41, 0.06);
            margin-top: 26px;
        }
        .sp-fs-item {
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 10px;
            font-weight: 700;
            font-size: 0.92rem;
            color: #0B2E29;
            border-right: 1px solid #E7EFEC;
        }
        .sp-fs-item:last-child { border-right: none; }
        .sp-fs-badge {
            width: 34px; height: 34px; border-radius: 10px;
            background: #E1F2ED; color: #0E6B5D;
            display: inline-flex; align-items: center; justify-content: center;
            font-size: 1rem;
        }

        /* Lower sections */
        .sp-sec {
            margin-top: 48px;
            padding-top: 12px;
        }
        .sp-sec-kicker {
            font-size: 0.74rem;
            font-weight: 700;
            letter-spacing: 0.1em;
            text-transform: uppercase;
            color: #0E6B5D;
        }
        .sp-sec-title {
            font-size: 1.75rem;
            font-weight: 800;
            color: #082F29;
            letter-spacing: -0.025em;
            margin: 4px 0 18px 0;
        }
        .sp-info-card {
            background: #FFFFFF;
            border: 1px solid #E2ECE8;
            border-radius: 16px;
            padding: 20px;
            height: 100%;
            box-shadow: 0 4px 14px rgba(11, 46, 41, 0.04);
        }
        .sp-info-card h4 { margin: 0 0 6px 0; color: #082F29; font-size: 1rem; font-weight: 800; }
        .sp-info-card p { margin: 0; color: #4A635D; font-size: 0.88rem; line-height: 1.5; }

        /* Login Split-Pane Card */
        .sp-login-left {
            background: linear-gradient(155deg, #05332C 0%, #0B5548 55%, #0F6E5D 100%);
            border-radius: 22px;
            padding: 38px 34px 28px 34px;
            color: #FFFFFF;
            min-height: 510px;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            position: relative;
            overflow: hidden;
            box-shadow: 0 22px 48px rgba(5, 51, 44, 0.24);
        }
        .sp-login-brand {
            display: inline-flex;
            align-items: center;
            gap: 10px;
            font-size: 1.65rem;
            font-weight: 800;
            color: #FFFFFF;
            letter-spacing: -0.02em;
        }
        .sp-login-headline {
            font-size: 2rem;
            font-weight: 800;
            line-height: 1.18;
            margin: 26px 0 12px 0;
            color: #FFFFFF;
        }
        .sp-login-sub {
            font-size: 0.96rem;
            color: rgba(255,255,255,0.82);
            line-height: 1.5;
        }
        .sp-login-bars {
            margin-top: 26px;
            opacity: 0.95;
        }
        div[data-testid="stVerticalBlockBorderWrapper"] {
            background: #FFFFFF !important;
            border: 1px solid #E2ECE8 !important;
            border-radius: 22px !important;
            box-shadow: 0 16px 40px rgba(10, 48, 41, 0.08) !important;
        }
        .st-key-login_form button[type="submit"],
        div[data-testid="stFormSubmitButton"] button {
            background: linear-gradient(135deg, #0B5548, #0F766E) !important;
            color: #FFFFFF !important;
            border: none !important;
            border-radius: 12px !important;
            font-weight: 700 !important;
            min-height: 44px !important;
        }
        .st-key-login_form button[type="submit"]:hover,
        div[data-testid="stFormSubmitButton"] button:hover {
            background: linear-gradient(135deg, #084339, #0C625B) !important;
        }
        </style>
        """
    )


def landing_ui():
    _inject_public_page_css()

    # ---- TOP NAVBAR ----
    n_brand, n_links, n_cta = st.columns([1.4, 3.0, 1.0], vertical_alignment="center")
    with n_brand:
        st.html(f'<div class="sp-pub-brand">{_brand_bars_svg("#0E6B5D", "#34D399", 28)}<span>SafePay</span></div>')
    with n_links:
        st.html(
            '<div class="sp-pub-links" style="justify-content:center;">'
            '<a href="#features">Features</a>'
            '<a href="#how-it-works">How It Works</a>'
            '<a href="#testimonials">Testimonials</a>'
            '<a href="#faq">FAQ</a>'
            '</div>'
        )
    with n_cta:
        if st.button("Try Demo →", key="land_try_top", width="stretch"):
            st.session_state["auth_view"] = "login"
            st.rerun()

    st.space("small")

    # ---- HERO SECTION ----
    h_left, h_right = st.columns([1.1, 1.15], gap="large", vertical_alignment="center")
    with h_left:
        st.html(
            """
            <div class="sp-hero-h1">Make every<br>financial decision<br>count.</div>
            <div class="sp-hero-p">
                AI-powered personal finance platform that helps you plan, spend and save smarter — backed by a deterministic 90-day safety check.
            </div>
            """
        )
        c_try, c_learn, _ = st.columns([1.3, 1.25, 0.8], vertical_alignment="center")
        with c_try:
            if st.button("Try Live Demo →", key="land_try_hero", width="stretch"):
                st.session_state["auth_view"] = "login"
                st.rerun()
        with c_learn:
            st.html('<a class="sp-outline-cta" href="#features">Learn More ↓</a>')

        st.html(
            """
            <div class="sp-trust-row">
                <span class="sp-trust-item">🔒 Secure &amp; Private</span>
                <span class="sp-trust-item">✨ AI-Powered</span>
                <span class="sp-trust-item">🛡️ 90-Day Verified</span>
            </div>
            """
        )

    with h_right:
        st.html(
            """
            <div class="sp-stage">
                <div class="sp-halo"></div>
                <div class="sp-float-card sp-float-tr">
                    <div class="sp-fc-row"><span class="sp-fc-ico">⇄</span><span>Buy or Wait?</span></div>
                    <div class="sp-fc-row"><span class="sp-fc-ico">✓</span><span>Get Safe Advice</span></div>
                </div>
                <div class="sp-laptop">
                    <div class="sp-laptop-screen">
                        <div class="sp-mock-grid">
                            <div class="sp-mock-rail">
                                <div class="sp-mock-dot act"></div>
                                <div class="sp-mock-dot"></div>
                                <div class="sp-mock-dot"></div>
                                <div class="sp-mock-dot"></div>
                                <div class="sp-mock-dot"></div>
                            </div>
                            <div>
                                <div class="sp-mock-top">
                                    <div>
                                        <div style="font-size:0.60rem;opacity:0.75;">Available balance</div>
                                        <div style="font-size:1.05rem;font-weight:800;">$12,480</div>
                                    </div>
                                    <span style="background:#34D399;color:#05332C;font-size:0.58rem;font-weight:800;padding:3px 7px;border-radius:99px;">SAFE</span>
                                </div>
                                <div class="sp-mock-bars">
                                    <div class="sp-mb" style="height:46%;background:#136F63;"></div>
                                    <div class="sp-mb" style="height:30%;background:#D97757;"></div>
                                    <div class="sp-mb" style="height:68%;background:#136F63;"></div>
                                    <div class="sp-mb" style="height:40%;background:#D97757;"></div>
                                    <div class="sp-mb" style="height:82%;background:#136F63;"></div>
                                    <div class="sp-mb" style="height:50%;background:#D97757;"></div>
                                    <div class="sp-mb" style="height:95%;background:#0F766E;"></div>
                                </div>
                                <div style="display:flex;gap:6px;margin-top:8px;">
                                    <div style="flex:1;height:20px;border-radius:5px;background:#E1F2ED;"></div>
                                    <div style="flex:1;height:20px;border-radius:5px;background:#FDEEE9;"></div>
                                    <div style="flex:1;height:20px;border-radius:5px;background:#EAF1F7;"></div>
                                </div>
                            </div>
                        </div>
                    </div>
                    <div class="sp-laptop-base"></div>
                </div>
                <div class="sp-float-card sp-float-br">
                    <span class="sp-fc-ico" style="width:34px;height:34px;font-size:1rem;">🎯</span>
                    <div>
                        <div style="font-size:0.86rem;color:#082F29;font-weight:800;">Reach Your Goals</div>
                        <div style="font-size:0.70rem;color:#52706A;font-weight:600;">Thailand Trip · 70% saved</div>
                    </div>
                </div>
            </div>
            """
        )

    # ---- 4-FEATURE STRIP ----
    st.html(
        """
        <div class="sp-feature-strip" id="features">
            <div class="sp-fs-item"><span class="sp-fs-badge">📊</span>Smart Decisions</div>
            <div class="sp-fs-item"><span class="sp-fs-badge">💳</span>Budget Control</div>
            <div class="sp-fs-item"><span class="sp-fs-badge">🎯</span>Savings Goals</div>
            <div class="sp-fs-item"><span class="sp-fs-badge">📈</span>Financial Freedom</div>
        </div>
        """
    )

    # ---- FEATURES / HOW IT WORKS ----
    st.html('<div class="sp-sec" id="how-it-works"><div class="sp-sec-kicker">How it works</div><div class="sp-sec-title">Hybrid AI + deterministic safety in 3 steps</div></div>')
    s1, s2, s3 = st.columns(3, gap="medium")
    with s1:
        st.html('<div class="sp-info-card"><h4>1. Read every clue</h4><p>SafePay scans messages (English &amp; Indonesian) and receipt images to extract salary changes, cancellations, and bills.</p></div>')
    with s2:
        st.html('<div class="sp-info-card"><h4>2. Simulate 90 days</h4><p>A pure Decimal engine projects recurring category expenses, confirmed income, and pending debits day by day.</p></div>')
    with s3:
        st.html('<div class="sp-info-card"><h4>3. Decide &amp; export</h4><p>See your exact safe-to-pay amount, best payment option, goal tracking, and download PDF, DOCX, or CSV reports.</p></div>')

    # ---- TESTIMONIALS ----
    st.html('<div class="sp-sec" id="testimonials"><div class="sp-sec-kicker">Why users trust SafePay</div><div class="sp-sec-title">Built for clarity, not guesswork</div></div>')
    t1, t2, t3 = st.columns(3, gap="medium")
    with t1:
        st.html('<div class="sp-info-card"><h4>“No more overdraft surprises.”</h4><p>Knowing my exact safe-to-pay amount after rent, utilities, and pending bills made big purchases stress-free.</p></div>')
    with t2:
        st.html('<div class="sp-info-card"><h4>“Multi-currency just works.”</h4><p>Switching between USD, INR, and GBP updates every budget, chart, and export instantly.</p></div>')
    with t3:
        st.html('<div class="sp-info-card"><h4>“Love the goal tracking.”</h4><p>Tracking my Thailand Trip savings target with points and progress bars kept me consistent every month.</p></div>')

    # ---- FAQ ----
    st.html('<div class="sp-sec" id="faq"><div class="sp-sec-kicker">FAQ</div><div class="sp-sec-title">Quick answers</div></div>')
    with st.expander("How is 'Safe to pay today' calculated?"):
        st.write("SafePay runs an exact integer-cent binary search through a 90-day daily balance simulation to find the maximum upfront payment that keeps your balance above your minimum floor every single day.")
    with st.expander("What demo credentials can I use?"):
        st.write("Click **Try Demo →** and sign in with `user_01` or `user_26`, password `SafePay2026!`.")
    with st.expander("Are my API keys or passwords exposed?"):
        st.write("No. `GEMINI_API_KEY` stays server-side in `.env`, passwords use Argon2id hashing, and every request enforces strict per-user ownership checks.")


def login_ui():
    _inject_public_page_css()

    _, center, _ = st.columns([0.22, 1.56, 0.22])
    with center:
        if st.button("← Back to home", key="login_back_home", width="content"):
            st.session_state["auth_view"] = "landing"
            st.rerun()

        col_l, col_r = st.columns([0.96, 1.18], gap="medium", vertical_alignment="center")
        with col_l:
            st.html(
                f"""
                <div class="sp-login-left">
                    <div>
                        <div class="sp-login-brand">
                            {_brand_bars_svg("#34D399", "#A7F3D0", 34)}
                            <span>SafePay</span>
                        </div>
                        <div class="sp-login-headline">Your Personal<br>Finance Partner</div>
                        <div class="sp-login-sub">Plan smarter. Spend wisely.<br>Achieve more.</div>
                    </div>
                    <div class="sp-login-bars">
                        <svg width="100%" height="145" viewBox="0 0 320 145" fill="none" xmlns="http://www.w3.org/2000/svg">
                            <defs>
                                <linearGradient id="bgWave" x1="0" y1="0" x2="320" y2="145" gradientUnits="userSpaceOnUse">
                                    <stop stop-color="#34D399" stop-opacity="0.38"/>
                                    <stop offset="1" stop-color="#059669" stop-opacity="0.06"/>
                                </linearGradient>
                            </defs>
                            <rect x="148" y="68" width="22" height="62" rx="4" fill="#34D399" fill-opacity="0.30"/>
                            <rect x="182" y="46" width="22" height="84" rx="4" fill="#34D399" fill-opacity="0.48"/>
                            <rect x="216" y="22" width="22" height="108" rx="4" fill="#6EE7B7" fill-opacity="0.65"/>
                            <path d="M0 112 C70 72, 140 132, 220 96 C265 76, 295 88, 320 74 L320 145 L0 145 Z" fill="url(#bgWave)"/>
                        </svg>
                    </div>
                </div>
                """
            )

        with col_r:
            with st.container(border=True):
                st.markdown("## Welcome Back")
                st.caption("Sign in to continue to your account")
                st.space("small")

                with st.form("login_form"):
                    username = st.text_input("Email or User ID", placeholder="user_01 or user_01@safepay.local")
                    password = st.text_input("Password", type="password", placeholder="Enter your password")
                    opt_l, opt_r = st.columns([1.2, 1])
                    with opt_l:
                        st.checkbox("Remember me", value=True, key="login_remember")
                    with opt_r:
                        st.html('<div style="text-align:right;padding-top:8px;font-size:0.84rem;color:#0E6B5D;font-weight:600;">Demo: SafePay2026!</div>')
                    submitted = st.form_submit_button("Sign In →", type="primary", width="stretch")

                    if submitted:
                        raw_user = (username or "").strip()
                        if "@" in raw_user:
                            raw_user = raw_user.split("@", 1)[0].strip()
                        if raw_user and password:
                            uuid_val = authenticate(raw_user, password)
                            if uuid_val:
                                st.session_state["authenticated_uuid"] = uuid_val
                                st.session_state["dataset_user_id"] = raw_user
                                st.session_state["active_page"] = "Dashboard"
                                st.rerun()
                            else:
                                st.error("Invalid User ID or password.", title="Authentication failed")
                        else:
                            st.error("Please enter both User ID and password.")

                st.html(
                    '<div style="display:flex;align-items:center;gap:10px;margin:14px 0 10px 0;color:#647470;font-size:0.80rem;">'
                    '<div style="flex:1;height:1px;background:#E2ECE8;"></div>'
                    '<span>or continue with</span>'
                    '<div style="flex:1;height:1px;background:#E2ECE8;"></div>'
                    '</div>'
                )
                o1, o2 = st.columns(2, gap="small")
                with o1:
                    if st.button("Google", icon=":material/account_circle:", key="oauth_google", width="stretch"):
                        st.info("Google OAuth is not configured in this local demo. Sign in with `user_01` or `user_26` and password `SafePay2026!`.")
                with o2:
                    if st.button("GitHub", icon=":material/code:", key="oauth_github", width="stretch"):
                        st.info("GitHub OAuth is not configured in this local demo. Sign in with `user_01` or `user_26` and password `SafePay2026!`.")

                st.caption("Demo accounts: `user_01` or `user_26` · Password: `SafePay2026!` (or `SAFEPAY_DEMO_PASSWORD`).")


# ---------------------------------------------------------
# SHARED CHARTS & HELPERS
# ---------------------------------------------------------
def render_balance_projection_chart(history: list, min_bal: float, currency: str, height: int = 300, base_currency: str = None):
    if not history:
        st.info("No projected timeline available for this request.")
        return
    src_cur = base_currency or currency
    sym = get_currency_symbol(currency)
    df_hist = pd.DataFrame(history)
    df_hist["date_str"] = df_hist["date"].astype(str)
    df_hist["balance_num"] = df_hist["balance"].astype(float).apply(
        lambda v: round(convert_amount(v, src_cur, currency), 2)
    )
    min_disp = round(convert_amount(float(min_bal), src_cur, currency), 2)

    st.echarts_chart(
        {
            "tooltip": {"trigger": "axis"},
            "grid": {"left": 70, "right": 24, "top": 24, "bottom": 40},
            "dataset": {"source": df_hist[["date_str", "balance_num"]]},
            "xAxis": {"type": "category"},
            "yAxis": {"type": "value", "scale": True},
            "series": [
                {
                    "name": f"Projected Balance ({currency})",
                    "type": "line",
                    "smooth": True,
                    "showSymbol": False,
                    "areaStyle": {"opacity": 0.16},
                    "encode": {"x": "date_str", "y": "balance_num"},
                    "markLine": {
                        "symbol": "none",
                        "data": [{"yAxis": min_disp, "name": "Minimum balance"}],
                        "label": {"formatter": f"Min {sym}{min_disp:,.0f}"},
                    },
                }
            ],
        },
        height=height,
        alt="90-day projected account balance compared against minimum balance threshold",
    )


def render_gpay_feed(df: pd.DataFrame, currency: str, limit: int = 25, compact: bool = False):
    if df.empty:
        st.info("No transactions match the current filter.")
        return
    shown = df.head(limit)
    if compact:
        for i, (_, row) in enumerate(shown.iterrows()):
            direction = str(row["direction"])
            if direction == "credit":
                icon = ":material/arrow_downward:"
                amt_txt = f":green[**+{_fmt_money(currency, row['amount'])}**]"
            elif direction == "saving":
                icon = ":material/savings:"
                amt_txt = f":blue[**{_fmt_money(currency, row['amount'])}**]"
            else:
                icon = ":material/arrow_upward:"
                amt_txt = f":red[**-{_fmt_money(currency, row['amount'])}**]"
            c_ico, c_info, c_amt = st.columns([0.45, 3.3, 1.8], vertical_alignment="center")
            with c_ico:
                st.markdown(icon)
            with c_info:
                st.markdown(f"**{row['description']}**")
                st.caption(f"{row['date']} · {row['category']}")
            with c_amt:
                st.markdown(f"<div style='text-align:right'>{amt_txt}</div>", unsafe_allow_html=True)
            if i < len(shown) - 1:
                st.divider()
        return

    last_date = None
    for _, row in shown.iterrows():
        dt_str = str(row["date"])
        if dt_str != last_date:
            st.caption(f"**{dt_str}**")
            last_date = dt_str
        direction = str(row["direction"])
        if direction == "credit":
            icon = ":material/arrow_downward:"
            amt_txt = f":green[**+{_fmt_money(currency, row['amount'])}**]"
            badge = ":green-badge[Received]"
        elif direction == "saving":
            icon = ":material/savings:"
            amt_txt = f":blue[**{_fmt_money(currency, row['amount'])}**]"
            badge = ":blue-badge[Goal Save]"
        else:
            icon = ":material/arrow_upward:"
            amt_txt = f":red[**-{_fmt_money(currency, row['amount'])}**]"
            badge = ":orange-badge[Paid]"

        with st.container(border=True):
            c_ico, c_info, c_amt = st.columns([0.5, 4.5, 2.2], vertical_alignment="center")
            with c_ico:
                st.markdown(f"### {icon}")
            with c_info:
                st.markdown(f"**{row['description']}**  {badge}")
                st.caption(f"{row['category']} · {row['status']} · {row['source']}")
            with c_amt:
                st.markdown(f"<div style='text-align:right'>{amt_txt}</div>", unsafe_allow_html=True)


# ---------------------------------------------------------
# INDIVIDUAL PAGES
# ---------------------------------------------------------
def _mini_sparkline(values: list, color: str, height: int = 44, area_opacity: float = 0.08):
    if not values or len(values) < 2:
        values = [0, 0]
    sdf = pd.DataFrame({"x": [str(i) for i in range(len(values))], "y": [round(float(v), 2) for v in values]})
    st.echarts_chart(
        {
            "animation": False,
            "grid": {"left": 2, "right": 2, "top": 4, "bottom": 2},
            "dataset": {"source": sdf},
            "xAxis": {"type": "category", "show": False},
            "yAxis": {"type": "value", "show": False, "scale": True},
            "series": [
                {
                    "type": "line",
                    "smooth": True,
                    "showSymbol": False,
                    "lineStyle": {"color": color, "width": 2},
                    "areaStyle": {"color": color, "opacity": area_opacity},
                    "encode": {"x": "x", "y": "y"},
                }
            ],
        },
        height=height,
        alt="Mini trend sparkline",
    )


def _segmented_bar_html(pct: float, color: str, segments: int = 20) -> str:
    filled = int(round((max(0.0, min(100.0, pct)) / 100.0) * segments))
    blocks = []
    for i in range(segments):
        style = f"background:{color};" if i < filled else ""
        blocks.append(f'<div class="sp-seg-b" style="{style}"></div>')
    return f'<div class="sp-seg-bar">{"".join(blocks)}</div>'


def page_dashboard(
    dataset_user_id: str,
    user_requests: list,
    selected_request: str,
    req_row,
    prof_row,
    events_df: pd.DataFrame,
    decision: dict,
    history: list,
    user_data: dict,
    currency: str,
    base_currency: str,
):
    bal = convert_amount(_safe_float(prof_row["current_available_balance"]), base_currency, currency)
    min_bal = convert_amount(_safe_float(prof_row["minimum_balance_to_keep"]), base_currency, currency)
    goals = user_data.get("goals", [])
    goal_reserve = convert_amount(sum(float(g["saved_amount"]) for g in goals), base_currency, currency)
    everyday_bal = max(0.0, bal)
    monthly_budget = max(1.0, convert_amount(_safe_float(user_data["profile"].get("monthly_budget", 50000.0)), base_currency, currency))

    df = build_unified_transactions(events_df, user_data.get("custom_transactions", []), base_currency, currency)
    df["month"] = df["date"].str[:7]
    months_all = sorted([m for m in df["month"].dropna().unique().tolist() if m]) if not df.empty else [date.today().strftime("%Y-%m")]
    latest_m = months_all[-1]

    inc_by_m = df[df["direction"] == "credit"].groupby("month")["amount"].sum() if not df.empty else pd.Series(dtype=float)
    exp_by_m = df[df["direction"] == "debit"].groupby("month")["amount"].sum() if not df.empty else pd.Series(dtype=float)
    latest_inc = float(inc_by_m.get(latest_m, 0.0))
    latest_exp = float(exp_by_m.get(latest_m, 0.0))
    # Fallback to most recent full month if current partial month has zero income
    if latest_inc == 0.0 and len(months_all) >= 2:
        full_m = months_all[-2]
        latest_inc = float(inc_by_m.get(full_m, 0.0))
        latest_exp = float(exp_by_m.get(full_m, 0.0))
        display_m = full_m
    else:
        display_m = latest_m

    net_saved = latest_inc - latest_exp
    savings_rate = (net_saved / latest_inc * 100.0) if latest_inc > 0 else 0.0
    budget_pct = (latest_exp / monthly_budget * 100.0) if monthly_budget > 0 else 0.0

    inc_series = [float(inc_by_m.get(m, 0.0)) for m in months_all[-6:]] or [0, 0]
    exp_series = [float(exp_by_m.get(m, 0.0)) for m in months_all[-6:]] or [0, 0]
    net_series = [i - e for i, e in zip(inc_series, exp_series)]
    bal_spark = [round(convert_amount(float(h["balance"]), base_currency, currency), 2) for h in (history[:30] if history else [])]
    if len(bal_spark) < 2:
        bal_spark = [bal * 0.96, bal * 0.98, bal]

    # ---------- ROW 1: HERO AVAILABLE BALANCE + 3 KPI CARDS ----------
    k_hero, k_inc, k_exp, k_net = st.columns([1.65, 1.0, 1.0, 1.0], gap="medium")
    with k_hero:
        st.html(
            f"""
            <div class="sp-hero-card">
                <div class="sp-hero-label">
                    <span>Available balance</span>
                    <span style="font-size:0.72rem; opacity:0.75;">90-day safe floor: {html.escape(_fmt_money(currency, min_bal))}</span>
                </div>
                <div class="sp-hero-val">{html.escape(_fmt_money(currency, everyday_bal))}<span class="sp-hero-cur">{html.escape(currency)}</span></div>
                <div style="font-size:0.78rem; color:rgba(255,255,255,0.78); margin-top:4px;">
                    Safe to pay today for <strong>{html.escape(selected_request)}</strong>: <strong>{html.escape(_fmt_money(currency, convert_amount(_safe_float(decision.get('amount_safe_to_pay', 0)), base_currency, currency)))}</strong>
                </div>
                <div class="sp-hero-foot">
                    <div><span class="sp-dot-mint"></span>Everyday &nbsp;<strong>{html.escape(_fmt_money(currency, everyday_bal))}</strong></div>
                    <div><span class="sp-dot-teal"></span>Goal reserve &nbsp;<strong>{html.escape(_fmt_money(currency, goal_reserve))}</strong></div>
                </div>
            </div>
            """
        )

    with k_inc:
        with st.container(border=True):
            st.html(
                f"""
                <div class="sp-kpi-top"><span>↙ Income</span><span class="sp-pill sp-pill-mint">{html.escape(currency)}</span></div>
                <div class="sp-kpi-val">{html.escape(_fmt_money(currency, latest_inc))}</div>
                """
            )
            _mini_sparkline(inc_series, "#136F63", height=38, area_opacity=0.10)
            st.html('<div class="sp-kpi-sub">Salary and other inflows</div>')

    with k_exp:
        with st.container(border=True):
            st.html(
                f"""
                <div class="sp-kpi-top"><span>↗ Spending</span><span class="sp-pill sp-pill-coral">{budget_pct:.0f}%</span></div>
                <div class="sp-kpi-val">{html.escape(_fmt_money(currency, latest_exp))}</div>
                """
            )
            _mini_sparkline(exp_series, "#D97757", height=38, area_opacity=0.10)
            st.html(f'<div class="sp-kpi-sub">{budget_pct:.0f}% of {html.escape(_fmt_money(currency, monthly_budget))} plan</div>')

    with k_net:
        with st.container(border=True):
            st.html(
                f"""
                <div class="sp-kpi-top"><span>◎ Net saved</span><span class="sp-pill sp-pill-blue">{savings_rate:.1f}%</span></div>
                <div class="sp-kpi-val">{html.escape(_fmt_money(currency, net_saved))}</div>
                """
            )
            _mini_sparkline(net_series, "#4A7BA7", height=38, area_opacity=0.10)
            st.html(f'<div class="sp-kpi-sub">{savings_rate:.1f}% of monthly income</div>')

    st.space("small")

    # ---------- ROW 2: CASH FLOW | SPENDING PLAN | SAVINGS GOALS ----------
    c_cf, c_sp, c_sg = st.columns([1.95, 1.15, 1.15], gap="medium")

    with c_cf:
        with st.container(border=True):
            cf_h1, cf_h2 = st.columns([1.8, 1.2], vertical_alignment="center")
            with cf_h1:
                st.html(
                    '<div class="sp-card-hdr"><div>'
                    '<div class="sp-card-title">Cash flow</div>'
                    '<div class="sp-card-sub">Monthly inflow, outflow and net saved</div>'
                    '</div></div>'
                )
            with cf_h2:
                cf_rng = st.segmented_control("Period", ["3M", "6M", "1Y"], default="6M", key="ov_cf_rng", label_visibility="collapsed")
            n_months = {"3M": 3, "6M": 6, "1Y": 12}.get(cf_rng or "6M", 6)
            sel_m = months_all[-n_months:] if months_all else [latest_m]
            cf_df = pd.DataFrame({
                "month": [datetime.strptime(m, "%Y-%m").strftime("%b") if len(m) == 7 else m for m in sel_m],
                "Income": [round(float(inc_by_m.get(m, 0.0)), 2) for m in sel_m],
                "Spending": [round(float(exp_by_m.get(m, 0.0)), 2) for m in sel_m],
                "Net saved": [round(float(inc_by_m.get(m, 0.0) - exp_by_m.get(m, 0.0)), 2) for m in sel_m],
            })
            st.echarts_chart(
                {
                    "tooltip": {"trigger": "axis"},
                    "legend": {"top": 0, "left": 0, "itemWidth": 10, "itemHeight": 10, "icon": "roundRect"},
                    "grid": {"left": 56, "right": 14, "top": 36, "bottom": 28},
                    "dataset": {"source": cf_df},
                    "xAxis": {"type": "category"},
                    "yAxis": {"type": "value"},
                    "series": [
                        {
                            "name": "Income",
                            "type": "bar",
                            "barMaxWidth": 22,
                            "itemStyle": {"color": "#136F63", "borderRadius": [4, 4, 0, 0]},
                            "encode": {"x": "month", "y": "Income"},
                        },
                        {
                            "name": "Spending",
                            "type": "bar",
                            "barMaxWidth": 22,
                            "itemStyle": {"color": "#D97757", "borderRadius": [4, 4, 0, 0]},
                            "encode": {"x": "month", "y": "Spending"},
                        },
                        {
                            "name": "Net saved",
                            "type": "line",
                            "smooth": True,
                            "symbolSize": 7,
                            "lineStyle": {"color": "#174943", "width": 2.2},
                            "itemStyle": {"color": "#174943"},
                            "encode": {"x": "month", "y": "Net saved"},
                        },
                    ],
                },
                height=230,
                alt="Monthly income, spending, and net saved cash flow chart",
            )
            avg_inc = float(cf_df["Income"].mean()) if not cf_df.empty else 0.0
            avg_exp = float(cf_df["Spending"].mean()) if not cf_df.empty else 0.0
            sr = ((avg_inc - avg_exp) / avg_inc * 100.0) if avg_inc > 0 else 0.0
            st.html(
                f"""
                <div class="sp-footer-row" style="gap:16px;">
                    <div><div>Average income</div><div class="sp-footer-strong">{html.escape(_fmt_money(currency, avg_inc))}</div></div>
                    <div><div>Average spending</div><div class="sp-footer-strong">{html.escape(_fmt_money(currency, avg_exp))}</div></div>
                    <div><div>Savings rate</div><div class="sp-footer-strong">{sr:.1f}%</div></div>
                </div>
                """
            )

    with c_sp:
        with st.container(border=True):
            pill_cls = "sp-pill-mint" if budget_pct <= 95 else "sp-pill-coral"
            st.html(
                f"""
                <div class="sp-card-hdr">
                    <div>
                        <div class="sp-card-title">Spending plan</div>
                        <div class="sp-card-sub">{html.escape(display_m)} allocation</div>
                    </div>
                    <span class="sp-pill {pill_cls}">{budget_pct:.0f}% used</span>
                </div>
                """
            )
            m_debits = df[(df["month"] == display_m) & (df["direction"] == "debit")] if not df.empty else pd.DataFrame()
            if not m_debits.empty:
                cat_spend = m_debits.groupby("category")["amount"].sum().sort_values(ascending=False).head(5)
                bar_colors = ["#136F63", "#0F766E", "#4A7BA7", "#D97757", "#334155"]
                plan_html = ""
                for idx, (cat, val) in enumerate(cat_spend.items()):
                    share_budget = max(float(val) * 1.1, monthly_budget * (float(val) / max(1.0, latest_exp)))
                    pct_w = min(100.0, (float(val) / share_budget) * 100.0)
                    left_amt = max(0.0, share_budget - float(val))
                    cname = str(cat).replace("_", " ").title()
                    col_hex = bar_colors[idx % len(bar_colors)]
                    plan_html += f"""
                    <div class="sp-plan-row">
                        <div class="sp-plan-top">
                            <span class="sp-plan-cat">{html.escape(cname)}</span>
                            <span class="sp-plan-amt">{html.escape(_fmt_money(currency, val))} / {html.escape(_fmt_money(currency, share_budget))}</span>
                        </div>
                        <div class="sp-plan-track"><div class="sp-plan-fill" style="width:{pct_w:.1f}%; background:{col_hex};"></div></div>
                        <div class="sp-plan-left">{html.escape(_fmt_money(currency, left_amt))} left</div>
                    </div>
                    """
                st.html(plan_html)
            else:
                st.caption("No spending entries for this month.")

            rem_total = max(0.0, monthly_budget - latest_exp)
            st.html(
                f"""
                <div class="sp-footer-row">
                    <span class="sp-footer-strong">{html.escape(_fmt_money(currency, latest_exp))} / {html.escape(_fmt_money(currency, monthly_budget))}</span>
                    <span class="sp-pill sp-pill-mint">{html.escape(_fmt_money(currency, rem_total))} left</span>
                </div>
                """
            )

    with c_sg:
        with st.container(border=True):
            sg1, sg2 = st.columns([3.2, 0.9], vertical_alignment="center")
            with sg1:
                st.html(
                    '<div class="sp-card-hdr" style="margin-bottom:2px;"><div>'
                    '<div class="sp-card-title">Savings goals</div>'
                    '<div class="sp-card-sub">Small steps. Clear progress.</div>'
                    '</div></div>'
                )
            with sg2:
                if st.button("", icon=":material/add:", key="ov_add_goal", width="stretch"):
                    st.session_state["active_page"] = "Goals"
                    st.rerun()

            if goals:
                seg_colors = ["#136F63", "#4A7BA7", "#D97757"]
                g_html = ""
                for idx, g in enumerate(goals[:3]):
                    tgt = max(1.0, convert_amount(float(g["target_amount"]), base_currency, currency))
                    sav = convert_amount(float(g["saved_amount"]), base_currency, currency)
                    gpct = min(100.0, (sav / tgt) * 100.0)
                    col_hex = seg_colors[idx % len(seg_colors)]
                    g_html += f"""
                    <div class="sp-seg-row">
                        <div class="sp-seg-hdr">
                            <span class="sp-seg-name">{html.escape(g['name'])}</span>
                            <span class="sp-seg-pct" style="color:{col_hex};">{gpct:.0f}%</span>
                        </div>
                        <div class="sp-seg-meta">{html.escape(_fmt_money(currency, sav))} of {html.escape(_fmt_money(currency, tgt))}</div>
                        {_segmented_bar_html(gpct, col_hex, segments=20)}
                    </div>
                    """
                st.html(g_html)
            else:
                st.caption("No goals yet.")

            st.html(
                f"""
                <div class="sp-footer-row">
                    <span>Goal reserve</span>
                    <span class="sp-footer-strong">{html.escape(_fmt_money(currency, goal_reserve))}</span>
                </div>
                """
            )

    st.space("small")

    # ---------- ROW 3: RECENT TRANSACTIONS | UPCOMING PAYMENTS ----------
    r_tx, r_up = st.columns([1.35, 1.1], gap="medium")

    with r_tx:
        with st.container(border=True):
            th1, th2, th3 = st.columns([2.2, 1.2, 0.9], vertical_alignment="center")
            with th1:
                st.html(
                    '<div class="sp-card-hdr" style="margin-bottom:0;"><div>'
                    '<div class="sp-card-title">Recent transactions</div>'
                    '<div class="sp-card-sub">Latest entries from your accounts</div>'
                    '</div></div>'
                )
            with th2:
                tx_type = st.selectbox("Filter", ["All types", "credit", "debit", "saving"], key="ov_tx_type", label_visibility="collapsed")
            with th3:
                if st.button("View all", key="dash_see_tx", width="stretch"):
                    st.session_state["active_page"] = "Transactions"
                    st.rerun()

            view_df = df if tx_type == "All types" else df[df["direction"] == tx_type]
            rows_html = ""
            for _, row in view_df.head(5).iterrows():
                d = str(row["direction"])
                if d == "credit":
                    amt_html = f'<td class="sp-tx-amt-pos">+{html.escape(_fmt_money(currency, row["amount"]))}</td>'
                    st_pill = '<span class="sp-pill sp-pill-mint">● Completed</span>'
                    acct = "Everyday"
                elif d == "saving":
                    amt_html = f'<td class="sp-tx-amt-neg">{html.escape(_fmt_money(currency, row["amount"]))}</td>'
                    st_pill = '<span class="sp-pill sp-pill-blue">● Transferred</span>'
                    acct = "Goal reserve"
                else:
                    amt_html = f'<td class="sp-tx-amt-neg">-{html.escape(_fmt_money(currency, row["amount"]))}</td>'
                    st_pill = '<span class="sp-pill sp-pill-mint">● Settled</span>' if row["status"] == "settled" else '<span class="sp-pill sp-pill-coral">● Pending</span>'
                    acct = "Everyday"
                rows_html += f"""
                <tr>
                    <td>
                        <div class="sp-tx-title">{html.escape(str(row["description"]))}</div>
                        <div class="sp-tx-sub">{html.escape(str(row["date"]))} · {html.escape(str(row["category"]).replace("_", " ").title())}</div>
                    </td>
                    <td style="color:#647470;">{acct}</td>
                    <td>{st_pill}</td>
                    {amt_html}
                </tr>
                """
            st.html(
                f"""
                <table class="sp-tx-table">
                    <thead><tr><th>Transaction</th><th>Account</th><th>Status</th><th style="text-align:right;">Amount</th></tr></thead>
                    <tbody>{rows_html}</tbody>
                </table>
                """
            )

    with r_up:
        with st.container(border=True):
            uh1, uh2 = st.columns([2.5, 1.3], vertical_alignment="center")
            with uh1:
                st.html(
                    '<div class="sp-card-hdr" style="margin-bottom:0;"><div>'
                    '<div class="sp-card-title">Upcoming payments</div>'
                    '<div class="sp-card-sub">Decision &amp; scheduled commitments</div>'
                    '</div></div>'
                )
            with uh2:
                if st.button("Result View", type="primary", key="dash_to_result", width="stretch"):
                    st.session_state["active_page"] = "Result View"
                    st.rerun()

            # Build 3 upcoming payment cards from payment_plan first, then recurring/pending debits
            upcoming = []
            pp = str(decision.get("payment_plan", "none"))
            if pp and pp != "none":
                for part in pp.split("|")[:3]:
                    if ":" in part:
                        dt_s, amt_s = part.split(":", 1)
                        upcoming.append((dt_s, f"Plan ({selected_request})", convert_amount(_safe_float(amt_s), base_currency, currency), decision["recommended_payment_method"].replace("_", " ").title()))
            if len(upcoming) < 3 and events_df is not None and not events_df.empty:
                pend = events_df[(events_df["direction"] == "debit") & (events_df["status"].isin(["pending", "scheduled"]))].head(3 - len(upcoming))
                for _, er in pend.iterrows():
                    amt_v = _safe_float(er.get("amount", 0))
                    if amt_v > 0:
                        upcoming.append((str(er["event_date"]), str(er["description"]), convert_amount(amt_v, str(er.get("currency", base_currency)), currency), str(er["status"]).title()))
            if len(upcoming) < 3 and not df.empty:
                rec_deb = df[(df["direction"] == "debit") & (df["category"].isin(["rent", "utilities", "debt_repayment", "streaming", "insurance"]))].head(3 - len(upcoming))
                for _, rr in rec_deb.iterrows():
                    upcoming.append((str(rr["date"]), str(rr["description"]), float(rr["amount"]), "Recurring"))

            cards_html = ""
            total_due = 0.0
            for dt_s, nm, am, st_lbl in upcoming[:3]:
                total_due += am
                try:
                    dt_obj = datetime.strptime(dt_s[:10], "%Y-%m-%d")
                    day_s, mon_s = dt_obj.strftime("%d"), dt_obj.strftime("%b").upper()
                except Exception:
                    day_s, mon_s = "--", "---"
                cards_html += f"""
                <div class="sp-bill-card">
                    <div class="sp-date-pill">
                        <span class="sp-date-day">{day_s}</span>
                        <span class="sp-date-mon">{mon_s}</span>
                    </div>
                    <div class="sp-bill-name">{html.escape(nm)}</div>
                    <div class="sp-bill-amt">{html.escape(_fmt_money(currency, am))}</div>
                    <div class="sp-bill-foot">● {html.escape(st_lbl)}</div>
                </div>
                """
            st.html(f'<div class="sp-bill-grid">{cards_html}</div>')
            st.html(
                f"""
                <div class="sp-footer-row">
                    <span>{len(upcoming[:3])} payments highlighted · Status: <strong>{html.escape(decision['affordability_status'].replace('_', ' ').title())}</strong></span>
                    <span class="sp-footer-strong">Total: {html.escape(_fmt_money(currency, total_due))}</span>
                </div>
                """
            )


def page_result_view(
    selected_request: str,
    req_row,
    prof_row,
    opts_df: pd.DataFrame,
    decision: dict,
    history: list,
    currency: str,
    base_currency: str,
    dataset_user_id: str,
):
    sym = get_currency_symbol(currency)
    st.subheader(":material/fact_check: Result view & report exports")
    st.caption(f"Complete verified output and downloadable reports for **{selected_request}** · {_fx_note(base_currency, currency)}")

    # Prominent export action bar
    ex1, ex2, ex3, ex4 = st.columns([1.2, 1.2, 1.2, 2.4])
    with ex1:
        pdf_data = generate_pdf(decision, selected_request, currency, req_row["request_text"], base_currency)
        st.download_button(
            "Download PDF",
            data=pdf_data,
            file_name=f"{selected_request}_safepay_report.pdf",
            mime="application/pdf",
            type="primary",
            icon=":material/picture_as_pdf:",
            width="stretch",
            key="res_dl_pdf",
        )
    with ex2:
        docx_data = generate_docx(decision, selected_request, currency, req_row["request_text"], base_currency)
        st.download_button(
            "Download DOCX",
            data=docx_data,
            file_name=f"{selected_request}_safepay_report.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            icon=":material/description:",
            width="stretch",
            key="res_dl_docx",
        )
    with ex3:
        csv_bytes = pd.DataFrame([decision]).to_csv(index=False).encode("utf-8")
        st.download_button(
            "Download CSV",
            data=csv_bytes,
            file_name=f"{selected_request}_result.csv",
            mime="text/csv",
            icon=":material/table_view:",
            width="stretch",
            key="res_dl_csv",
        )
    with ex4:
        if decision.get("is_verified"):
            st.success("Deterministic 90-day verification: PASS", icon=":material/verified:")
        else:
            st.error("Deterministic verification: FAIL (failed closed)", icon=":material/error:")

    st.space("small")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric("Requested amount", _fmt_money(currency, convert_amount(_safe_float(req_row["requested_amount"]), base_currency, currency)), border=True)
    with c2:
        st.metric("Safe to pay today", _fmt_money(currency, convert_amount(_safe_float(decision.get("amount_safe_to_pay", 0)), base_currency, currency)), border=True)
    with c3:
        st.metric("Affordability status", decision["affordability_status"].replace("_", " ").title(), border=True)
    with c4:
        st.metric("Payment method", decision["recommended_payment_method"].replace("_", " ").title(), border=True)

    col_l, col_r = st.columns([1.3, 1.7], gap="medium")
    with col_l:
        with st.container(border=True):
            st.markdown("#### Decision summary")
            st.table(
                {
                    "Request ID": selected_request,
                    "Request date": str(req_row["request_date"]),
                    "Desired completion": str(req_row["desired_completion_date"]),
                    "Partial payment allowed": str(req_row["allows_partial_payment"]),
                    "Earliest full-payment date": decision.get("earliest_date_for_full_payment") or "Not within 90 days",
                    "Spending changes needed": decision.get("spending_changes_needed", "none"),
                },
                border="horizontal",
            )
            st.markdown("#### Explanation")
            st.info(decision["decision_explanation"], icon=":material/info:")

    with col_r:
        with st.container(border=True):
            st.markdown("#### 90-day balance safety check")
            render_balance_projection_chart(history, _safe_float(prof_row["minimum_balance_to_keep"]), currency, height=280, base_currency=base_currency)

    st.space("small")
    p_col, o_col = st.columns([1, 1.4], gap="medium")
    with p_col:
        with st.container(border=True):
            st.markdown("#### Recommended payment plan")
            pp = str(decision.get("payment_plan", "none"))
            if pp and pp != "none":
                sched = []
                cum = 0.0
                for idx, part in enumerate(pp.split("|"), start=1):
                    if ":" in part:
                        dt, amt = part.split(":", 1)
                        val = round(convert_amount(_safe_float(amt), base_currency, currency), 2)
                        cum = round(cum + val, 2)
                        sched.append({"Payment #": idx, "Date": dt, "Amount": val, "Cumulative": cum})
                st.dataframe(
                    pd.DataFrame(sched),
                    column_config={
                        "Amount": st.column_config.NumberColumn("Amount", format=f"{sym}%.2f"),
                        "Cumulative": st.column_config.NumberColumn("Cumulative", format=f"{sym}%.2f"),
                    },
                    hide_index=True,
                    alt="Recommended chronological payment plan",
                )
            else:
                st.warning("No payment plan is recommended for this request.")

    with o_col:
        with st.container(border=True):
            st.markdown("#### Available payment options")
            if opts_df is not None and not opts_df.empty:
                disp_opts = opts_df[["payment_option_id", "payment_method", "number_of_payments", "payment_amount", "first_payment_date", "total_payable_amount"]].copy()
                disp_opts["payment_amount"] = disp_opts["payment_amount"].apply(lambda v: round(convert_amount(_safe_float(v), base_currency, currency), 2))
                disp_opts["total_payable_amount"] = disp_opts["total_payable_amount"].apply(lambda v: round(convert_amount(_safe_float(v), base_currency, currency), 2))
                st.dataframe(
                    disp_opts,
                    column_config={
                        "payment_option_id": st.column_config.TextColumn("Option ID"),
                        "payment_method": st.column_config.TextColumn("Method"),
                        "number_of_payments": st.column_config.NumberColumn("# Payments"),
                        "payment_amount": st.column_config.NumberColumn("Installment", format=f"{sym}%.2f"),
                        "first_payment_date": st.column_config.TextColumn("First Date"),
                        "total_payable_amount": st.column_config.NumberColumn("Total", format=f"{sym}%.2f"),
                    },
                    hide_index=True,
                    alt="Supplied payment options for the selected request",
                )
            else:
                st.info("No external payment options supplied for this request.")

    out_csv_path = os.path.join(root_dir, "output.csv")
    if os.path.exists(out_csv_path):
        with st.expander("Saved batch output.csv record (current user only)"):
            out_df = pd.read_csv(out_csv_path).fillna("")
            match = out_df[out_df["request_id"] == selected_request]
            if not match.empty:
                st.dataframe(match, hide_index=True, alt="Saved batch output row for selected request")
            else:
                st.caption("This request is a sample or not yet in output.csv.")


def page_transactions(events_df: pd.DataFrame, user_data: dict, currency: str, base_currency: str):
    sym = get_currency_symbol(currency)
    st.subheader(":material/swap_horiz: Transactions")
    df = build_unified_transactions(events_df, user_data.get("custom_transactions", []), base_currency, currency)
    if df.empty:
        st.info("No transactions found.")
        return

    with st.container(border=True):
        f1, f2, f3, f4 = st.columns([2, 1.2, 1.4, 1.2])
        with f1:
            q = st.text_input("Search description or category", placeholder="Search merchant, rent, salary...")
        with f2:
            dir_filter = st.selectbox("Direction", ["All", "debit", "credit", "saving"])
        with f3:
            cats = sorted(df["category"].dropna().unique().tolist())
            sel_cats = st.multiselect("Categories", cats)
        with f4:
            statuses = sorted(df["status"].dropna().unique().tolist())
            sel_status = st.multiselect("Status", statuses)

    filtered = df.copy()
    if q:
        ql = q.lower()
        filtered = filtered[
            filtered["description"].str.lower().str.contains(ql, na=False)
            | filtered["category"].str.lower().str.contains(ql, na=False)
        ]
    if dir_filter != "All":
        filtered = filtered[filtered["direction"] == dir_filter]
    if sel_cats:
        filtered = filtered[filtered["category"].isin(sel_cats)]
    if sel_status:
        filtered = filtered[filtered["status"].isin(sel_status)]

    inflow = filtered[filtered["direction"] == "credit"]["amount"].sum()
    outflow = filtered[filtered["direction"] == "debit"]["amount"].sum()
    saved_total = filtered[filtered["direction"] == "saving"]["amount"].sum()

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Transactions", f"{len(filtered):,}", border=True)
    k2.metric("Total inflow", _fmt_money(currency, inflow), border=True)
    k3.metric("Total outflow", _fmt_money(currency, outflow), border=True)
    k4.metric("Goal saves", _fmt_money(currency, saved_total), border=True)

    c_tbl, c_dl = st.columns([4, 1], vertical_alignment="center")
    with c_dl:
        st.download_button(
            "Export CSV",
            data=filtered.drop(columns=["date_dt"], errors="ignore").to_csv(index=False).encode("utf-8"),
            file_name="safepay_transactions.csv",
            mime="text/csv",
            icon=":material/download:",
            width="stretch",
        )

    st.dataframe(
        filtered[["date", "description", "category", "direction", "status", "source", "amount"]],
        column_config={
            "date": st.column_config.TextColumn("Date"),
            "description": st.column_config.TextColumn("Description"),
            "category": st.column_config.TextColumn("Category"),
            "direction": st.column_config.TextColumn("Type"),
            "status": st.column_config.TextColumn("Status"),
            "source": st.column_config.TextColumn("Source"),
            "amount": st.column_config.NumberColumn("Amount", format=f"{sym}%.2f"),
        },
        hide_index=True,
        alt="Filtered transaction history table",
    )


def page_wallet(dataset_user_id: str, prof_row, events_df: pd.DataFrame, user_data: dict, currency: str, base_currency: str):
    st.subheader(":material/account_balance_wallet: Wallet")
    bal = convert_amount(_safe_float(prof_row["current_available_balance"]), base_currency, currency)
    min_bal = convert_amount(_safe_float(prof_row["minimum_balance_to_keep"]), base_currency, currency)
    monthly_budget = convert_amount(_safe_float(user_data["profile"].get("monthly_budget", 0.0)), base_currency, currency)
    goals = user_data.get("goals", [])
    pts = compute_saving_points(goals, base_currency)
    total_saved_disp = convert_amount(pts["total_saved"], base_currency, currency)

    df = build_unified_transactions(events_df, user_data.get("custom_transactions", []), base_currency, currency)
    latest_month = df["date"].str[:7].max() if not df.empty else date.today().strftime("%Y-%m")
    spent_this_month = float(
        df[(df["date"].str[:7] == latest_month) & (df["direction"] == "debit")]["amount"].sum()
    ) if not df.empty else 0.0
    remaining_budget = monthly_budget - spent_this_month
    free_cash = max(0.0, bal - min_bal - total_saved_disp)

    w1, w2, w3, w4 = st.columns(4)
    w1.metric("Wallet balance", _fmt_money(currency, bal), border=True)
    w2.metric("Total budget", _fmt_money(currency, monthly_budget), delta=f"{_fmt_money(currency, remaining_budget)} left", border=True)
    w3.metric("Total in goals", _fmt_money(currency, total_saved_disp), delta=f"{len(goals)} active goals", border=True)
    w4.metric("Goal saving points", f"{pts['total_points']:,} pts", delta=pts["tier"], border=True)

    st.space("small")
    left, right = st.columns([1.3, 1.7], gap="medium")
    with left:
        with st.container(border=True):
            st.markdown("#### Rewards & saving points")
            st.markdown(f"**Tier:** :green-badge[{pts['tier']}]  →  Next: **{pts['next_tier']}**")
            prog = min(1.0, pts["total_points"] / max(1, pts["next_tier_points"]))
            st.progress(prog, text=f"{pts['total_points']} / {pts['next_tier_points']} pts")
            st.table(
                {
                    "Savings base points": f"{pts['base_points']:,} pts",
                    "Milestone bonuses": f"{pts['milestone_points']:,} pts ({pts['milestones_unlocked']} milestones)",
                    "Deposit streak bonus": f"{pts['deposit_bonus']:,} pts",
                    "Free cash after min & goals": _fmt_money(currency, free_cash),
                },
                border="horizontal",
            )

        with st.container(border=True):
            st.markdown("#### Quick log transaction")
            with st.form("wallet_quick_tx", clear_on_submit=True):
                tx_desc = st.text_input("Merchant / Note", placeholder="e.g. Coffee shop, Freelance bonus")
                tx_dir = st.segmented_control("Type", ["debit", "credit"], default="debit")
                tx_cat = st.selectbox("Category", ["groceries", "dining", "transport", "travel", "shopping", "utilities", "salary", "other"])
                tx_amt = st.number_input(f"Amount ({currency})", min_value=0.01, value=100.0, step=50.0)
                if st.form_submit_button("Add to wallet history", type="primary", width="stretch"):
                    if tx_desc.strip():
                        base_amt = convert_amount(tx_amt, currency, base_currency)
                        add_custom_transaction(dataset_user_id, date.today().isoformat(), tx_dir or "debit", base_amt, tx_cat, tx_desc)
                        st.success(f"Logged {tx_dir} of {_fmt_money(currency, tx_amt)}.")
                        st.rerun()
                    else:
                        st.error("Please enter a description.")

    with right:
        with st.container(border=True):
            st.markdown("#### Spend allocation by category")
            debits = df[df["direction"] == "debit"]
            if not debits.empty:
                cat_df = debits.groupby("category", as_index=False)["amount"].sum().sort_values("amount", ascending=False).head(8)
                cat_df["amount"] = cat_df["amount"].round(2)
                total_deb = float(cat_df["amount"].sum()) or 1.0
                sym = get_currency_symbol(currency)
                # Build crisp label map with clean display names + percentage for the vertical legend
                cat_df["label"] = cat_df["category"].str.replace("_", " ").str.title()
                st.echarts_chart(
                    {
                        "color": [
                            "#001219",
                            "#005F73",
                            "#0A9396",
                            "#94D2BD",
                            "#E9D8A6",
                            "#EE9B00",
                            "#CA6702",
                            "#BB3E03",
                            "#AE2012",
                            "#9B2226",
                        ],
                        "tooltip": {
                            "trigger": "item",
                            "formatter": f"{{b}}: {sym}{{c}} ({{d}}%)",
                        },
                        "legend": {
                            "orient": "vertical",
                            "right": 8,
                            "top": "middle",
                            "itemWidth": 12,
                            "itemHeight": 12,
                            "itemGap": 10,
                            "icon": "roundRect",
                        },
                        "dataset": {"source": cat_df[["label", "amount"]]},
                        "series": [
                            {
                                "name": "Spend",
                                "type": "pie",
                                "center": ["34%", "50%"],
                                "radius": ["48%", "76%"],
                                "padAngle": 0,
                                "avoidLabelOverlap": True,
                                "itemStyle": {"borderRadius": 0, "borderWidth": 0},
                                "encode": {"itemName": "label", "value": "amount"},
                                "label": {
                                    "show": False,
                                    "position": "center",
                                },
                                "emphasis": {
                                    "label": {
                                        "show": True,
                                        "fontSize": 14,
                                        "fontWeight": "bold",
                                        "formatter": "{b}\n{d}%",
                                    }
                                },
                                "labelLine": {"show": False},
                            }
                        ],
                    },
                    height=275,
                    alt="Clean donut chart of spending distribution across top eight expense categories",
                )
                st.caption(f"Total tracked spend (top 8 categories): **{_fmt_money(currency, total_deb)}**")
            else:
                st.info("No debit transactions available.")

        with st.container(border=True):
            wh1, wh2 = st.columns([3, 1.3], vertical_alignment="center")
            with wh1:
                st.markdown("#### Recent wallet & goal history")
            with wh2:
                if st.button("See all", key="wallet_see_all", width="stretch"):
                    st.session_state["active_page"] = "Budget"
                    st.rerun()
            with st.container(height=285, border=False):
                render_gpay_feed(df, currency, limit=12, compact=True)


def page_goals(dataset_user_id: str, user_data: dict, currency: str, base_currency: str):
    sym = get_currency_symbol(currency)
    st.subheader(":material/track_changes: Savings goals")
    st.caption(f"Set a target price (e.g., **Thailand Trip — {sym}150,000**), track collected vs. remaining amount, and add savings anytime.")

    goals = user_data.get("goals", [])
    pts = compute_saving_points(goals, base_currency)
    total_target = convert_amount(pts["total_target"], base_currency, currency)
    total_saved = convert_amount(pts["total_saved"], base_currency, currency)
    total_left = max(0.0, total_target - total_saved)

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total targeted", _fmt_money(currency, total_target), border=True)
    k2.metric("Total collected", _fmt_money(currency, total_saved), border=True)
    k3.metric("Still required", _fmt_money(currency, total_left), border=True)
    k4.metric("Goal saving points", f"{pts['total_points']:,} pts", delta=pts["tier"], border=True)

    with st.expander("Create a new savings goal", icon=":material/add_circle:"):
        with st.form("new_goal_form", clear_on_submit=True):
            g1, g2 = st.columns(2)
            with g1:
                g_name = st.text_input("Goal name / target item", placeholder="e.g. Thailand Trip, iPhone, Bike")
                g_target = st.number_input(f"Total target amount needed ({currency})", min_value=1.0, value=150000.0 if currency == "INR" else 2000.0, step=100.0)
                g_saved = st.number_input(f"Already saved / collected ({currency})", min_value=0.0, value=0.0, step=50.0)
            with g2:
                g_cat = st.selectbox("Category", ["travel", "purchase", "education", "emergency_expense", "housing", "investment", "other"])
                g_date = st.date_input("Target completion date", value=date(2027, 6, 15))
                g_notes = st.text_input("Notes (optional)", placeholder="Plan details or product link")
            if st.form_submit_button("Create goal", type="primary"):
                if g_name.strip():
                    add_goal(
                        dataset_user_id,
                        g_name,
                        g_cat,
                        convert_amount(g_target, currency, base_currency),
                        convert_amount(g_saved, currency, base_currency),
                        g_date.isoformat(),
                        g_notes,
                    )
                    st.success(f"Created goal '{g_name}' targeting {_fmt_money(currency, g_target)}!")
                    st.rerun()
                else:
                    st.error("Please enter a goal name.")

    if not goals:
        st.info("No goals yet. Use **Create a new savings goal** above to add one!")
        return

    chart_df = pd.DataFrame([
        {
            "goal": g["name"],
            "Saved": round(convert_amount(float(g["saved_amount"]), base_currency, currency), 2),
            "Remaining": round(max(0.0, convert_amount(float(g["target_amount"]) - float(g["saved_amount"]), base_currency, currency)), 2),
        }
        for g in goals
    ])
    with st.container(border=True):
        st.markdown("#### Goals progress overview")
        st.echarts_chart(
            {
                "tooltip": {"trigger": "axis"},
                "legend": {},
                "grid": {"left": 70, "right": 24, "top": 36, "bottom": 36},
                "dataset": {"source": chart_df},
                "xAxis": {"type": "category"},
                "yAxis": {"type": "value"},
                "series": [
                    {"type": "bar", "stack": "total", "name": "Saved", "encode": {"x": "goal", "y": "Saved"}},
                    {"type": "bar", "stack": "total", "name": "Remaining", "encode": {"x": "goal", "y": "Remaining"}},
                ],
            },
            height=260,
            alt="Stacked bar chart comparing saved versus remaining amount for each goal",
        )

    st.space("small")
    for g in goals:
        gid = g["goal_id"]
        target = max(1.0, convert_amount(float(g["target_amount"]), base_currency, currency))
        saved = convert_amount(float(g["saved_amount"]), base_currency, currency)
        remaining = max(0.0, target - saved)
        pct = min(100.0, (saved / target) * 100.0)

        with st.container(border=True):
            top_l, top_r = st.columns([3, 1], vertical_alignment="center")
            with top_l:
                status_badge = ":green-badge[Completed]" if remaining <= 0 else f":blue-badge[{g['category']}]"
                st.markdown(f"### {g['name']}  {status_badge}")
                if g.get("notes"):
                    st.caption(g["notes"])
            with top_r:
                st.caption(f"Target date: **{g.get('target_date', '—')}**")
                if st.button("Delete goal", key=f"del_{gid}", icon=":material/delete:", width="content"):
                    delete_goal(dataset_user_id, gid)
                    st.rerun()

            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Target price", _fmt_money(currency, target))
            m2.metric("Collected", _fmt_money(currency, saved))
            m3.metric("Required", _fmt_money(currency, remaining))
            m4.metric("Completed", f"{pct:.1f}%")

            st.progress(min(1.0, pct / 100.0), text=f"{pct:.1f}% saved toward {g['name']}")

            a1, a2, a3, a4 = st.columns([1.4, 1.8, 1.0, 1.0], vertical_alignment="bottom")
            default_step = 5000.0 if currency in ("INR", "IDR", "ZAR") else 100.0
            with a1:
                add_amt = st.number_input(
                    f"Amount ({currency})",
                    min_value=1.0,
                    value=default_step,
                    step=500.0 if currency in ("INR", "IDR", "ZAR") else 25.0,
                    key=f"amt_{gid}",
                )
            with a2:
                add_note = st.text_input("Note", value="Monthly saving", key=f"note_{gid}")
            with a3:
                if st.button("Add savings", type="primary", icon=":material/add:", key=f"save_{gid}", width="stretch"):
                    contribute_to_goal(dataset_user_id, gid, convert_amount(add_amt, currency, base_currency), add_note)
                    st.success(f"Added {_fmt_money(currency, add_amt)} to {g['name']}!")
                    st.rerun()
            with a4:
                if st.button("Withdraw", key=f"wd_{gid}", width="stretch"):
                    contribute_to_goal(dataset_user_id, gid, -convert_amount(add_amt, currency, base_currency), f"Withdraw: {add_note}")
                    st.rerun()

            q_vals = [1000, 5000, 10000, 25000] if currency in ("INR", "IDR", "ZAR") else [50, 100, 250, 500]
            qcols = st.columns(len(q_vals))
            for idx, qv in enumerate(q_vals):
                with qcols[idx]:
                    if st.button(f"+{sym}{qv:,}", key=f"q_{gid}_{qv}", width="stretch"):
                        contribute_to_goal(dataset_user_id, gid, convert_amount(float(qv), currency, base_currency), f"Quick save +{qv}")
                        st.rerun()

            contribs = g.get("contributions", [])
            if contribs:
                with st.expander(f"Contribution history ({len(contribs)} entries)"):
                    cdf = pd.DataFrame([
                        {
                            "date": c.get("date", ""),
                            "amount": round(convert_amount(float(c.get("amount", 0.0)), base_currency, currency), 2),
                            "note": c.get("note", ""),
                        }
                        for c in contribs[::-1]
                    ])
                    st.dataframe(
                        cdf,
                        column_config={
                            "date": st.column_config.TextColumn("Date"),
                            "amount": st.column_config.NumberColumn("Amount", format=f"{sym}%.2f"),
                            "note": st.column_config.TextColumn("Note"),
                        },
                        hide_index=True,
                        alt=f"Contribution history for {g['name']}",
                    )


def page_budget(dataset_user_id: str, prof_row, events_df: pd.DataFrame, user_data: dict, currency: str, base_currency: str):
    st.subheader(":material/savings: Budget & payment history")
    bal = convert_amount(_safe_float(prof_row["current_available_balance"]), base_currency, currency)
    min_bal = convert_amount(_safe_float(prof_row["minimum_balance_to_keep"]), base_currency, currency)
    saved_in_goals = convert_amount(sum(float(g["saved_amount"]) for g in user_data.get("goals", [])), base_currency, currency)
    real_spendable = max(0.0, bal - min_bal)
    monthly_budget = convert_amount(_safe_float(user_data["profile"].get("monthly_budget", 50000.0)), base_currency, currency)

    df = build_unified_transactions(events_df, user_data.get("custom_transactions", []), base_currency, currency)
    latest_month = df["date"].str[:7].max() if not df.empty else date.today().strftime("%Y-%m")
    month_spent = float(df[(df["date"].str[:7] == latest_month) & (df["direction"] == "debit")]["amount"].sum()) if not df.empty else 0.0
    month_income = float(df[(df["date"].str[:7] == latest_month) & (df["direction"] == "credit")]["amount"].sum()) if not df.empty else 0.0

    b1, b2, b3, b4 = st.columns(4)
    b1.metric("Real balance", _fmt_money(currency, bal), delta=f"Min keep: {_fmt_money(currency, min_bal)}", border=True)
    b2.metric("Spendable above min", _fmt_money(currency, real_spendable), border=True)
    b3.metric(f"Spent ({latest_month})", _fmt_money(currency, month_spent), delta=f"Budget: {_fmt_money(currency, monthly_budget)}", delta_color="off", border=True)
    b4.metric(f"Received ({latest_month})", _fmt_money(currency, month_income), border=True)

    with st.container(border=True):
        bc1, bc2 = st.columns([2.2, 1.2], vertical_alignment="bottom")
        with bc1:
            pct = min(1.0, month_spent / max(1.0, monthly_budget))
            state_txt = "On track" if month_spent <= monthly_budget else "Over budget"
            st.markdown(f"**Monthly budget usage ({latest_month}):** {_fmt_money(currency, month_spent)} / {_fmt_money(currency, monthly_budget)}  —  **{state_txt}**")
            st.progress(pct, text=f"{pct * 100:.1f}% of budget used · Reserved in goals: {_fmt_money(currency, saved_in_goals)}")
        with bc2:
            with st.form("update_budget_form"):
                new_b = st.number_input(f"Edit monthly budget ({currency})", min_value=1.0, value=round(float(monthly_budget), 2), step=500.0 if currency == "INR" else 50.0)
                if st.form_submit_button("Save budget", type="primary", width="stretch"):
                    update_user_profile(dataset_user_id, {"monthly_budget": convert_amount(float(new_b), currency, base_currency)})
                    st.success("Monthly budget updated.")
                    st.rerun()

    st.space("small")
    st.markdown("### Payment history")
    fc1, fc2 = st.columns([2, 1.5], vertical_alignment="center")
    with fc1:
        mode = st.segmented_control("Filter", ["All", "Paid", "Received", "Goal Saves"], default="All", key="gpay_mode")
    with fc2:
        search_q = st.text_input("Search transactions", placeholder="Filter by merchant or category", label_visibility="collapsed")

    feed_df = df.copy()
    if mode == "Paid":
        feed_df = feed_df[feed_df["direction"] == "debit"]
    elif mode == "Received":
        feed_df = feed_df[feed_df["direction"] == "credit"]
    elif mode == "Goal Saves":
        feed_df = feed_df[feed_df["direction"] == "saving"]
    if search_q:
        sq = search_q.lower()
        feed_df = feed_df[
            feed_df["description"].str.lower().str.contains(sq, na=False)
            | feed_df["category"].str.lower().str.contains(sq, na=False)
        ]

    render_gpay_feed(feed_df, currency, limit=25)


def page_analytics(prof_row, events_df: pd.DataFrame, user_data: dict, currency: str, base_currency: str):
    sym = get_currency_symbol(currency)
    st.subheader(":material/candlestick_chart: Market-style analytics")
    st.caption(f"Historical running balance candlestick chart (Open / High / Low / Close), cash-flow volume, and category trends · {_fx_note(base_currency, currency)}")

    df = build_unified_transactions(events_df, user_data.get("custom_transactions", []), base_currency, currency)
    if df.empty:
        st.info("Not enough transaction history for analytics.")
        return

    c1, c2 = st.columns([1.2, 1.2])
    with c1:
        timeframe = st.segmented_control("Interval", ["Daily", "Weekly", "Monthly"], default="Weekly", key="an_interval")
    with c2:
        rng = st.segmented_control("Range", ["1M", "3M", "6M", "All"], default="All", key="an_range")

    settled = df[df["status"].isin(["settled", "confirmed"])].copy()
    settled = settled.dropna(subset=["date_dt"]).sort_values("date_dt", ascending=True).reset_index(drop=True)
    if settled.empty:
        settled = df.dropna(subset=["date_dt"]).sort_values("date_dt", ascending=True).reset_index(drop=True)

    settled["signed"] = settled.apply(
        lambda r: r["amount"] if r["direction"] == "credit" else -r["amount"], axis=1
    )
    end_bal = convert_amount(_safe_float(prof_row["current_available_balance"]), base_currency, currency)
    total_net = float(settled["signed"].sum())
    settled["balance"] = (end_bal - total_net) + settled["signed"].cumsum()

    if rng != "All" and not settled.empty:
        max_dt = settled["date_dt"].max()
        days_map = {"1M": 30, "3M": 90, "6M": 180}
        cutoff = max_dt - pd.Timedelta(days=days_map[rng])
        settled = settled[settled["date_dt"] >= cutoff].copy()

    if settled.empty:
        st.warning("No transactions in this range.")
        return

    freq_map = {"Daily": "D", "Weekly": "W", "Monthly": "ME"}
    freq = freq_map.get(timeframe or "Weekly", "W")
    settled = settled.set_index("date_dt")

    ohlc = settled["balance"].resample(freq).agg(["first", "max", "min", "last"]).dropna()
    ohlc.columns = ["open", "high", "low", "close"]
    vol = settled["amount"].resample(freq).sum().reindex(ohlc.index).fillna(0.0)
    ohlc["volume"] = vol.round(2)
    ohlc["open"] = ohlc["open"].round(2)
    ohlc["high"] = ohlc["high"].round(2)
    ohlc["low"] = ohlc["low"].round(2)
    ohlc["close"] = ohlc["close"].round(2)
    ohlc["period"] = ohlc.index.strftime("%Y-%m-%d")
    ohlc["ma"] = ohlc["close"].rolling(window=min(4, max(1, len(ohlc))), min_periods=1).mean().round(2)
    ohlc = ohlc.reset_index(drop=True)

    last_close = float(ohlc["close"].iloc[-1])
    first_open = float(ohlc["open"].iloc[0])
    pct_chg = ((last_close - first_open) / max(1.0, abs(first_open))) * 100.0
    high_all = float(ohlc["high"].max())
    low_all = float(ohlc["low"].min())

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Latest close", _fmt_money(currency, last_close), delta=f"{pct_chg:+.2f}%", border=True)
    k2.metric("Period high", _fmt_money(currency, high_all), border=True)
    k3.metric("Period low", _fmt_money(currency, low_all), border=True)
    k4.metric("Total volume", _fmt_money(currency, float(ohlc["volume"].sum())), border=True)

    with st.container(border=True):
        st.markdown(f"#### Balance candlestick chart ({timeframe}, {currency})")
        st.echarts_chart(
            {
                "tooltip": {"trigger": "axis", "axisPointer": {"type": "cross"}},
                "legend": {"top": 0},
                "axisPointer": {"link": [{"xAxisIndex": "all"}]},
                "dataZoom": [
                    {"type": "inside", "xAxisIndex": [0, 1], "start": 0, "end": 100},
                    {"show": True, "xAxisIndex": [0, 1], "type": "slider", "bottom": 4, "height": 22},
                ],
                "grid": [
                    {"left": 78, "right": 24, "top": 36, "height": "54%"},
                    {"left": 78, "right": 24, "top": "74%", "height": "14%"},
                ],
                "dataset": {"source": ohlc[["period", "open", "close", "low", "high", "ma", "volume"]]},
                "xAxis": [
                    {"type": "category", "gridIndex": 0, "axisLine": {"onZero": False}, "axisLabel": {"show": False}},
                    {"type": "category", "gridIndex": 1},
                ],
                "yAxis": [
                    {"type": "value", "scale": True, "gridIndex": 0},
                    {"type": "value", "scale": True, "gridIndex": 1, "splitNumber": 2},
                ],
                "series": [
                    {
                        "name": "OHLC Balance",
                        "type": "candlestick",
                        "xAxisIndex": 0,
                        "yAxisIndex": 0,
                        "encode": {"x": "period", "y": ["open", "close", "low", "high"]},
                        "itemStyle": {
                            "color": "#05CD99",
                            "color0": "#EE5D50",
                            "borderColor": "#05CD99",
                            "borderColor0": "#EE5D50",
                        },
                    },
                    {
                        "name": "Moving Avg",
                        "type": "line",
                        "smooth": True,
                        "showSymbol": False,
                        "xAxisIndex": 0,
                        "yAxisIndex": 0,
                        "encode": {"x": "period", "y": "ma"},
                    },
                    {
                        "name": "Txn Volume",
                        "type": "bar",
                        "xAxisIndex": 1,
                        "yAxisIndex": 1,
                        "encode": {"x": "period", "y": "volume"},
                    },
                ],
            },
            height=460,
            alt="Stock-market-style OHLC candlestick chart of historical account balance with moving average and transaction volume",
        )

    col1, col2 = st.columns([1.35, 1], gap="medium")
    with col1:
        with st.container(border=True):
            st.markdown("#### Monthly income vs expense")
            df_m = df.copy()
            df_m["month"] = df_m["date"].str[:7]
            inc_m = df_m[df_m["direction"] == "credit"].groupby("month")["amount"].sum()
            exp_m = df_m[df_m["direction"] == "debit"].groupby("month")["amount"].sum()
            months = sorted(set(inc_m.index).union(set(exp_m.index)))
            m_df = pd.DataFrame({
                "month": [str(m) for m in months],
                "Income": [round(float(inc_m.get(m, 0.0)), 2) for m in months],
                "Expense": [round(float(exp_m.get(m, 0.0)), 2) for m in months],
                "Net": [round(float(inc_m.get(m, 0.0) - exp_m.get(m, 0.0)), 2) for m in months],
            })
            st.echarts_chart(
                {
                    "tooltip": {"trigger": "axis"},
                    "legend": {},
                    "grid": {"left": 70, "right": 20, "top": 36, "bottom": 36},
                    "dataset": {"source": m_df},
                    "xAxis": {"type": "category"},
                    "yAxis": {"type": "value"},
                    "series": [
                        {"type": "bar", "name": "Income", "encode": {"x": "month", "y": "Income"}},
                        {"type": "bar", "name": "Expense", "encode": {"x": "month", "y": "Expense"}},
                        {"type": "line", "name": "Net Cashflow", "smooth": True, "encode": {"x": "month", "y": "Net"}},
                    ],
                },
                height=310,
                alt="Monthly income, expense, and net cashflow comparison",
            )

    with col2:
        with st.container(border=True):
            st.markdown("#### Top expense categories")
            deb = df[df["direction"] == "debit"]
            if not deb.empty:
                c_df = deb.groupby("category", as_index=False)["amount"].sum().sort_values("amount", ascending=False).head(8)
                st.echarts_chart(
                    {
                        "tooltip": {"trigger": "axis"},
                        "grid": {"left": 110, "right": 20, "top": 12, "bottom": 28},
                        "dataset": {"source": c_df.iloc[::-1]},
                        "xAxis": {"type": "value"},
                        "yAxis": {"type": "category"},
                        "series": [{"type": "bar", "encode": {"x": "amount", "y": "category"}}],
                    },
                    height=310,
                    alt="Horizontal bar chart of top eight expense categories",
                )

    with st.expander("View OHLC historical data table"):
        st.dataframe(
            ohlc,
            column_config={
                "open": st.column_config.NumberColumn("Open", format=f"{sym}%.2f"),
                "high": st.column_config.NumberColumn("High", format=f"{sym}%.2f"),
                "low": st.column_config.NumberColumn("Low", format=f"{sym}%.2f"),
                "close": st.column_config.NumberColumn("Close", format=f"{sym}%.2f"),
                "ma": st.column_config.NumberColumn("Moving Avg", format=f"{sym}%.2f"),
                "volume": st.column_config.NumberColumn("Volume", format=f"{sym}%.2f"),
            },
            hide_index=True,
            alt="Historical OHLC balance summary table",
        )


def page_settings(dataset_user_id: str, uuid_val: str, user_data: dict, currency: str, base_currency: str):
    st.subheader(":material/settings: Settings")
    tab_theme, tab_account, tab_logout = st.tabs([
        ":material/palette: Theme & currency",
        ":material/manage_accounts: Account management",
        ":material/logout: Session & logout",
    ])

    with tab_theme:
        # ---- COUNTRY CURRENCY SELECTOR ----
        with st.container(border=True):
            st.markdown("#### :material/currency_exchange: Country & currency")
            st.caption(
                f"All balances, budgets, goals, charts, and reports automatically convert from your account's "
                f"base currency (**{base_currency}**) into your selected currency."
            )
            cur_cols = st.columns(3, gap="medium")
            for idx, (code, info) in enumerate(DISPLAY_CURRENCIES.items()):
                is_selected = currency == code
                with cur_cols[idx]:
                    with st.container(border=True):
                        preview = convert_amount(1000.0, base_currency, code)
                        st.markdown(
                            f"#### {info['symbol']} {info['country']}"
                            + ("  :green-badge[Active]" if is_selected else "")
                        )
                        st.caption(f"{info['label']} · 1,000 {base_currency} ≈ {format_display_money(code, preview)}")
                        if st.button(
                            "Active" if is_selected else f"Use {code} ({info['symbol']})",
                            type="secondary" if is_selected else "primary",
                            disabled=is_selected,
                            key=f"cur_btn_{code}",
                            width="stretch",
                        ):
                            update_user_profile(dataset_user_id, {"display_currency": code})
                            st.success(f"Currency switched to {info['label']}!")
                            st.rerun()

            if currency != base_currency:
                if st.button(
                    f"Reset to account default ({base_currency})",
                    icon=":material/restart_alt:",
                    key="cur_reset_default",
                ):
                    update_user_profile(dataset_user_id, {"display_currency": None})
                    st.rerun()

        st.space("small")
        # ---- THEME PRESETS ----
        current_theme = get_active_theme()
        st.markdown("#### Theme & appearance")
        st.write(f"Active theme: **{current_theme}**")
        st.caption("Choosing a theme updates `.streamlit/config.toml` and reloads the app immediately.")

        cols = st.columns(2, gap="medium")
        for idx, (name, cfg) in enumerate(THEME_PRESETS.items()):
            with cols[idx % 2]:
                with st.container(border=True):
                    swatches = f"`{cfg['primaryColor']}` · `{cfg['backgroundColor']}` · `{cfg['base'].upper()}`"
                    st.markdown(f"#### {name}" + ("  :green-badge[Active]" if name == current_theme else ""))
                    st.caption(cfg["description"])
                    st.markdown(swatches)
                    if st.button(
                        "Apply theme" if name != current_theme else "Active",
                        type="primary" if name != current_theme else "secondary",
                        disabled=(name == current_theme),
                        key=f"theme_{name}",
                        width="stretch",
                    ):
                        apply_theme_preset(name)
                        st.success(f"Switched theme to {name}. Refresh page if sidebar colors don't update immediately.")
                        st.rerun()

    with tab_account:
        prof = user_data.get("profile", {})
        cur_budget_disp = convert_amount(float(prof.get("monthly_budget", 50000.0)), base_currency, currency)
        with st.container(border=True):
            st.markdown("#### Profile & preferences")
            with st.form("account_profile_form"):
                a1, a2 = st.columns(2)
                with a1:
                    disp_name = st.text_input("Display name", value=prof.get("display_name", dataset_user_id))
                    email = st.text_input("Email", value=prof.get("email", f"{dataset_user_id}@safepay.local"))
                    phone = st.text_input("Phone number", value=prof.get("phone", ""))
                with a2:
                    m_budget = st.number_input(
                        f"Default monthly budget ({currency})",
                        min_value=1.0,
                        value=round(cur_budget_disp, 2),
                        step=500.0 if currency == "INR" else 50.0,
                    )
                    n_low = st.toggle("Low-balance alerts", value=bool(prof.get("alerts_low_balance", True)))
                    n_goal = st.toggle("Goal milestone notifications", value=bool(prof.get("alerts_goal_milestone", True)))
                    n_week = st.toggle("Weekly summary digest", value=bool(prof.get("alerts_weekly_digest", False)))

                if st.form_submit_button("Save account settings", type="primary"):
                    update_user_profile(dataset_user_id, {
                        "display_name": disp_name.strip() or dataset_user_id,
                        "email": email.strip(),
                        "phone": phone.strip(),
                        "monthly_budget": convert_amount(float(m_budget), currency, base_currency),
                        "alerts_low_balance": n_low,
                        "alerts_goal_milestone": n_goal,
                        "alerts_weekly_digest": n_week,
                    })
                    st.success("Account settings saved!")
                    st.rerun()

        with st.container(border=True):
            st.markdown("#### Change password (Argon2id)")
            with st.form("change_pw_form", clear_on_submit=True):
                cur_pw = st.text_input("Current password", type="password")
                new_pw = st.text_input("New password (min 8 chars)", type="password")
                conf_pw = st.text_input("Confirm new password", type="password")
                if st.form_submit_button("Update password", type="primary"):
                    if new_pw != conf_pw:
                        st.error("New password and confirmation do not match.")
                    else:
                        ok, msg = update_password(dataset_user_id, cur_pw, new_pw)
                        if ok:
                            st.success(msg)
                        else:
                            st.error(msg)

        with st.container(border=True):
            st.markdown("#### Data & maintenance")
            d1, d2 = st.columns(2)
            with d1:
                export_payload = {k: v for k, v in user_data.items()}
                export_prof = dict(export_payload.get("profile", {}))
                export_prof.pop("password_hash", None)
                export_payload["profile"] = export_prof
                st.download_button(
                    "Export my account data (JSON)",
                    data=json.dumps(export_payload, indent=2).encode("utf-8"),
                    file_name=f"{dataset_user_id}_safepay_data.json",
                    mime="application/json",
                    icon=":material/download:",
                    width="stretch",
                )
            with d2:
                if st.button("Reset goals to demo defaults", icon=":material/restart_alt:", width="stretch"):
                    reset_user_goals(dataset_user_id, base_currency)
                    st.success("Goals and custom entries reset.")
                    st.rerun()

    with tab_logout:
        with st.container(border=True):
            st.markdown("#### Active session")
            st.table(
                {
                    "Authenticated User ID": dataset_user_id,
                    "Account UUID": uuid_val,
                    "Base account currency": base_currency,
                    "Display currency": currency,
                    "Active theme": get_active_theme(),
                },
                border="horizontal",
            )
            st.space("small")
            c1, c2 = st.columns(2)
            with c1:
                if st.button("Clear cached calculations", icon=":material/cleaning_services:", width="stretch"):
                    st.cache_data.clear()
                    st.success("Cleared cached financial calculations.")
            with c2:
                if st.button("Log out now", type="primary", icon=":material/logout:", width="stretch", key="settings_logout_btn"):
                    st.session_state.clear()
                    st.rerun()


def page_help():
    st.subheader(":material/help: Help & guide")
    with st.container(border=True):
        st.markdown("#### How SafePay calculates decisions")
        st.write(
            "SafePay combines structured fact extraction from messages/images with a deterministic "
            "90-day daily balance simulator. A payment plan is approved only if your projected balance "
            "never falls below your `minimum_balance_to_keep` across the next 90 days."
        )
        st.table(
            {
                "amount_safe_to_pay": "Maximum amount safe to pay today without optional spending changes.",
                "affordability_status": "`affordable_now`, `affordable_with_plan`, `affordable_later`, or `not_affordable`.",
                "earliest_date_for_full_payment": "First date the full request passes the 90-day check with no spending changes.",
                "spending_changes_needed": "Flexible recurring expenses to stop or reduce (max 3).",
                "Goal Saving Points": "Earned from total saved in Goals (+1 pt per unit, +50 bonus per 25/50/75/100% milestone, +10 per deposit).",
            },
            border="horizontal",
        )
    with st.container(border=True):
        st.markdown("#### Sidebar guide")
        st.markdown(
            "- **Dashboard:** Quick overview, 90-day balance forecast, and fast exports.\n"
            "- **Result View:** Full verified decision breakdown, payment options comparison, and **PDF / DOCX / CSV downloads**.\n"
            "- **Transactions:** Searchable, filterable bank + goal ledger with CSV export.\n"
            "- **Wallet:** Total budget, Goal Saving Points, spend allocation, and quick transaction logging.\n"
            "- **Goals:** Targeted savings goals (e.g., **Thailand Trip — 150,000**) with deposits, withdrawals, and progress bars.\n"
            "- **Budget:** Real balance, editable monthly budget, and **Google Pay–style** payment feed.\n"
            "- **Analytics:** **Stock-market-style** OHLC candlestick chart with zoom slider, moving average, volume bars, and monthly cash flow.\n"
            "- **Settings:** Switch **Theme** (Light/Dark/Ocean/Midnight), manage **Account & Password**, or **Log out**."
        )


# ---------------------------------------------------------
# MAIN APPLICATION SHELL
# ---------------------------------------------------------
NAV_ITEMS = [
    ("Dashboard", ":material/dashboard:"),
    ("Result View", ":material/fact_check:"),
    ("Transactions", ":material/swap_horiz:"),
    ("Wallet", ":material/account_balance_wallet:"),
    ("Goals", ":material/track_changes:"),
    ("Budget", ":material/savings:"),
    ("Analytics", ":material/candlestick_chart:"),
    ("Settings", ":material/settings:"),
    ("Help", ":material/help:"),
]


def main_dashboard():
    uuid_val = st.session_state.get("authenticated_uuid")
    dataset_user_id = st.session_state.get("dataset_user_id")

    if not uuid_val or not dataset_user_id:
        st.session_state.setdefault("auth_view", "landing")
        if st.session_state["auth_view"] == "login":
            login_ui()
        else:
            landing_ui()
        return

    security_context = SecurityContext(uuid_val, dataset_user_id)
    active_page = st.session_state.get("active_page", "Dashboard")
    # Default False = sleek collapsed mini icon rail that smoothly slides out on hover!
    # Clicking SafePay logo pins/unpins it open.
    st.session_state.setdefault("sidebar_open", False)
    active_theme = get_active_theme()
    _inject_logo_toggle_css(bool(st.session_state["sidebar_open"]), active_theme)

    # ------------------- LOAD USER CONTEXT -------------------
    user_requests = loader.get_user_requests(security_context)
    if not user_requests:
        st.info("No financial requests found for this user.")
        return

    if st.session_state.get("selected_request") not in user_requests:
        st.session_state["selected_request"] = user_requests[0]

    try:
        selected_request = st.session_state["selected_request"]
        req_row, prof_row, events_df, opts_df, messages_df, images_df, rates_df = loader.get_request_context(
            selected_request, security_context
        )
        base_currency = str(prof_row["home_currency"])

        default_budget = 0.0
        if not events_df.empty:
            deb = events_df[events_df["direction"] == "debit"].copy()
            deb["amt_f"] = pd.to_numeric(deb["amount"], errors="coerce").fillna(0.0)
            deb["ym"] = deb["event_date"].astype(str).str[:7]
            if not deb.empty:
                default_budget = float(deb.groupby("ym")["amt_f"].sum().median())
        user_data = get_user_data(dataset_user_id, currency=base_currency, default_budget=default_budget)
        display_name = user_data.get("profile", {}).get("display_name", dataset_user_id)
        currency = user_data.get("profile", {}).get("display_currency") or base_currency
        initials = (str(display_name)[:2] or "SP").upper()

        # ------------------- HOVER-TO-EXPAND LEFT NAVIGATION RAIL -------------------
        with st.container(key="sp_nav_rail"):
            st.html(
                f"""
                <div class="sp-rail-profile">
                    <div class="sp-rail-avatar">{html.escape(initials)}<span class="sp-rail-dot"></span></div>
                    <div class="sp-rail-meta">
                        <div class="sp-rail-name">{html.escape(str(display_name))}</div>
                        <div class="sp-rail-role">SafePay · {html.escape(dataset_user_id)}</div>
                    </div>
                </div>
                """
            )
            # Clicking SafePay logo pins/unpins the left navigation rail (no tooltip tag)
            if st.button(
                "SafePay",
                icon=":material/account_balance:",
                type="primary" if st.session_state["sidebar_open"] else "secondary",
                key="safepay_logo_toggle",
                width="stretch",
            ):
                st.session_state["sidebar_open"] = not st.session_state["sidebar_open"]
                st.rerun()

            st.html('<div class="sp-rail-divider"></div>')

            st.html('<div class="sp-rail-section-label">Workspace</div>')
            primary_nav = NAV_ITEMS[:7]   # Dashboard .. Analytics
            footer_nav = NAV_ITEMS[7:]    # Settings, Help

            for label, icon in primary_nav:
                if st.button(
                    label,
                    icon=icon,
                    type="primary" if active_page == label else "secondary",
                    width="stretch",
                    key=f"nav_{label}",
                ):
                    st.session_state["active_page"] = label
                    st.rerun()

            st.html('<div class="sp-rail-divider"></div>')

            for label, icon in footer_nav:
                if st.button(
                    label,
                    icon=icon,
                    type="primary" if active_page == label else "secondary",
                    width="stretch",
                    key=f"nav_{label}",
                ):
                    st.session_state["active_page"] = label
                    st.rerun()

            if st.button(
                "Log out",
                icon=":material/logout:",
                type="secondary",
                width="stretch",
                key="sidebar_logout",
            ):
                st.session_state.clear()
                st.rerun()

        # ------------------- EDITORIAL TOP BAR (matches reference) -------------------
        top_title, top_req, top_add = st.columns([2.6, 1.15, 0.95], vertical_alignment="center")
        with top_title:
            if active_page == "Dashboard":
                st.html(
                    f"""
                    <div class="sp-eyebrow">PERSONAL FINANCE / OVERVIEW · {html.escape(_fx_note(base_currency, currency))}</div>
                    <div class="sp-page-title">Your money, in focus.</div>
                    <div class="sp-page-sub">A clear view of your accounts, plans and next moves.</div>
                    """
                )
            else:
                st.html(
                    f"""
                    <div class="sp-eyebrow">PERSONAL FINANCE / {html.escape(active_page.upper())} · {html.escape(_fx_note(base_currency, currency))}</div>
                    <div class="sp-page-title">{html.escape(active_page)}</div>
                    """
                )
        with top_req:
            chosen = st.selectbox(
                "Active request",
                user_requests,
                index=user_requests.index(selected_request),
                key="global_req_select",
            )
            if chosen != selected_request:
                st.session_state["selected_request"] = chosen
                st.rerun()
        with top_add:
            with st.popover("Add transaction", icon=":material/add:", type="primary", width="stretch"):
                with st.form("top_quick_tx_form", clear_on_submit=True):
                    qt_desc = st.text_input("Description", placeholder="e.g. Grocery basket")
                    qt_dir = st.segmented_control("Type", ["debit", "credit"], default="debit")
                    qt_cat = st.selectbox("Category", ["groceries", "dining", "transport", "rent", "utilities", "shopping", "travel", "salary", "other"])
                    qt_amt = st.number_input(f"Amount ({currency})", min_value=0.01, value=100.0, step=25.0)
                    if st.form_submit_button("Save transaction", type="primary", width="stretch"):
                        if qt_desc.strip():
                            add_custom_transaction(
                                dataset_user_id,
                                date.today().isoformat(),
                                qt_dir or "debit",
                                convert_amount(qt_amt, currency, base_currency),
                                qt_cat,
                                qt_desc,
                            )
                            st.success("Transaction added!")
                            st.rerun()
                        else:
                            st.error("Enter a description.")

        st.divider()

        # ------------------- MAIN CONTENT AREA -------------------
        decision = None
        history = []
        if active_page in ("Dashboard", "Result View"):
            with st.spinner("Evaluating 90-day cash-flow constraints..."):
                decision, is_verified, history = run_deterministic_engine_cached(
                    req_row.to_dict(),
                    prof_row.to_dict(),
                    events_df.to_json(orient="records"),
                    opts_df.to_json(orient="records"),
                    messages_df.to_json(orient="records"),
                    images_df.to_json(orient="records"),
                    rates_df.to_json(orient="records"),
                )
            decision = dict(decision)
            decision["is_verified"] = is_verified

        if active_page == "Dashboard":
            page_dashboard(dataset_user_id, user_requests, selected_request, req_row, prof_row, events_df, decision, history, user_data, currency, base_currency)
        elif active_page == "Result View":
            page_result_view(selected_request, req_row, prof_row, opts_df, decision, history, currency, base_currency, dataset_user_id)
        elif active_page == "Transactions":
            page_transactions(events_df, user_data, currency, base_currency)
        elif active_page == "Wallet":
            page_wallet(dataset_user_id, prof_row, events_df, user_data, currency, base_currency)
        elif active_page == "Goals":
            page_goals(dataset_user_id, user_data, currency, base_currency)
        elif active_page == "Budget":
            page_budget(dataset_user_id, prof_row, events_df, user_data, currency, base_currency)
        elif active_page == "Analytics":
            page_analytics(prof_row, events_df, user_data, currency, base_currency)
        elif active_page == "Settings":
            page_settings(dataset_user_id, uuid_val, user_data, currency, base_currency)
        elif active_page == "Help":
            page_help()

    except PermissionError:
        st.error("Access denied: you do not own this resource.")
    except Exception:
        st.error("Unable to evaluate this request safely. Please verify dataset configuration.")


if __name__ == "__main__":
    main_dashboard()
