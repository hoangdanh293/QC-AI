"""
Shared Design System & Motion Tokens for QC AI CPC1HN.
Combines clean Apple HIG surface hierarchy with accessible contrast,
GPU-composited micro-interactions, and reduced-motion support.
"""
import html
import streamlit as st

_THEME_CSS = """
<style>
:root {
    --font-apple: "Inter", -apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", Roboto, sans-serif;

    /* Surface & Canvas */
    --apple-bg: #f4f5f7;
    --apple-surface: #ffffff;
    --apple-surface-2: #f8f9fb;
    --apple-surface-hover: #f1f3f6;

    /* Typography */
    --apple-text-main: #111827;
    --apple-text-secondary: #374151;
    --apple-text-muted: #525866;
    --apple-text-placeholder: #525866;

    /* Brand & Semantic */
    --apple-blue: #0071e3;
    --apple-blue-hover: #0062c4;
    --apple-blue-light: #e8f1fd;
    --apple-green: #16a34a;
    --apple-green-bg: #ecfdf3;
    --apple-red: #dc2626;
    --apple-red-bg: #fef2f2;
    --apple-orange: #d97706;
    --apple-orange-bg: #fffbeb;

    /* Borders & Radii */
    --apple-separator: rgba(15, 23, 42, 0.10);
    --apple-separator-strong: rgba(15, 23, 42, 0.16);
    --apple-radius-xs: 6px;
    --apple-radius-sm: 10px;
    --apple-radius-md: 13px;
    --apple-radius-lg: 18px;
    --apple-radius-xl: 24px;

    /* Elevation */
    --shadow-xs: 0 1px 2px rgba(15, 23, 42, 0.04);
    --shadow-sm: 0 2px 8px rgba(15, 23, 42, 0.06), 0 1px 2px rgba(15, 23, 42, 0.04);
    --shadow-md: 0 6px 20px rgba(15, 23, 42, 0.08), 0 2px 6px rgba(15, 23, 42, 0.04);

    /* Motion Tokens */
    --ease-out-expo: cubic-bezier(0.22, 1, 0.36, 1);
    --dur-press: 120ms;
    --dur-hover: 160ms;
    --dur-enter: 220ms;
}

@keyframes qcFadeSlideIn {
    from {
        opacity: 0;
        transform: translateY(6px);
    }
    to {
        opacity: 1;
        transform: translateY(0);
    }
}

@keyframes qcPulseBorder {
    0%, 100% { box-shadow: 0 0 0 0 rgba(0, 113, 227, 0.16); }
    50% { box-shadow: 0 0 0 4px rgba(0, 113, 227, 0.06); }
}

/* ─── Base ─── */
.stApp, html, body {
    background-color: var(--apple-bg) !important;
    color: var(--apple-text-main) !important;
    font-family: var(--font-apple) !important;
    -webkit-font-smoothing: antialiased;
    -moz-osx-font-smoothing: grayscale;
}
.block-container {
    padding-top: 3rem !important;
    padding-bottom: 3rem !important;
    max-width: 94% !important;
}
header[data-testid="stHeader"] {
    background-color: transparent !important;
}
div[data-testid="stVerticalBlock"] {
    gap: 0.45rem !important;
}

/* ─── Cards & Containers ─── */
.qc-card {
    background-color: var(--apple-surface) !important;
    border-radius: var(--apple-radius-md) !important;
    border: 1px solid var(--apple-separator) !important;
    box-shadow: var(--shadow-xs) !important;
    padding: 16px !important;
}
.qc-card .qc-card {
    padding: 10px !important;
    margin: 0 !important;
}
div[data-testid="stExpander"] {
    background-color: var(--apple-surface) !important;
    border-radius: var(--apple-radius-md) !important;
    border: 1px solid var(--apple-separator) !important;
    box-shadow: var(--shadow-xs) !important;
    overflow: hidden;
    transition: border-color var(--dur-hover) var(--ease-out-expo),
                box-shadow var(--dur-hover) var(--ease-out-expo);
}
div[data-testid="stExpander"] summary {
    font-weight: 600 !important;
    font-size: 14px !important;
    color: var(--apple-text-main) !important;
    padding: 13px 16px !important;
}
@media (hover: hover) and (pointer: fine) {
    div[data-testid="stExpander"]:hover {
        border-color: var(--apple-separator-strong) !important;
        box-shadow: var(--shadow-sm) !important;
    }
}

/* ─── Inputs & Focus Ring (WCAG AA) ─── */
.stTextInput input,
div[data-testid="stNumberInput"] input {
    background-color: var(--apple-surface) !important;
    border: 1px solid var(--apple-separator) !important;
    border-radius: var(--apple-radius-sm) !important;
    color: var(--apple-text-main) !important;
    font-size: 14.5px !important;
    font-weight: 400 !important;
    height: 40px !important;
    padding: 0 12px !important;
    transition: border-color var(--dur-hover) ease, box-shadow var(--dur-hover) ease;
}
.stTextInput input:focus,
div[data-testid="stNumberInput"] input:focus {
    border-color: var(--apple-blue) !important;
    box-shadow: 0 0 0 3px rgba(0, 113, 227, 0.18) !important;
    outline: none !important;
}
.stTextInput input::placeholder {
    color: var(--apple-text-placeholder) !important;
}

.stTextArea textarea {
    background-color: var(--apple-surface) !important;
    border: 1px solid var(--apple-separator) !important;
    border-radius: var(--apple-radius-sm) !important;
    color: var(--apple-text-main) !important;
    font-size: 14px !important;
    line-height: 1.6 !important;
    padding: 10px 12px !important;
    transition: border-color var(--dur-hover) ease, box-shadow var(--dur-hover) ease;
}
.stTextArea textarea:focus {
    border-color: var(--apple-blue) !important;
    box-shadow: 0 0 0 3px rgba(0, 113, 227, 0.18) !important;
}
div[data-baseweb="textarea"][disabled] textarea,
.stTextArea textarea:disabled {
    background-color: var(--apple-surface-2) !important;
    color: var(--apple-text-secondary) !important;
    cursor: default !important;
}

/* ─── Selectbox ─── */
.stSelectbox div[data-baseweb="select"] {
    background-color: var(--apple-surface) !important;
    border: 1px solid var(--apple-separator) !important;
    border-radius: var(--apple-radius-sm) !important;
    font-size: 14.5px !important;
}
.stSelectbox div[data-baseweb="select"]:focus-within {
    border-color: var(--apple-blue) !important;
    box-shadow: 0 0 0 3px rgba(0, 113, 227, 0.18) !important;
}

/* ─── Labels & Typography ─── */
.stTextInput label, .stSelectbox label, .stFileUploader label,
.stTextArea label, .stNumberInput label, .stSlider label {
    font-size: 13px !important;
    font-weight: 600 !important;
    letter-spacing: -0.01em !important;
    color: var(--apple-text-secondary) !important;
    margin-bottom: 4px !important;
}
.stMarkdown p strong {
    color: var(--apple-text-main) !important;
}
.stMarkdown p {
    color: var(--apple-text-secondary);
    font-size: 14px !important;
    line-height: 1.55;
}
h1, h2, h3, h4 {
    letter-spacing: -0.025em !important;
    color: var(--apple-text-main);
}

/* ─── Checkboxes ─── */
div[data-testid="stCheckbox"] label span,
div[data-testid="stCheckbox"] label div,
div[data-testid="stCheckbox"] label p {
    color: var(--apple-text-main) !important;
    font-size: 14px !important;
    font-weight: 500 !important;
}

/* ─── File Uploader ─── */
div[data-testid="stFileUploadDropzone"] {
    background-color: var(--apple-surface) !important;
    border: 2px dashed var(--apple-separator-strong) !important;
    border-radius: var(--apple-radius-md) !important;
    transition: border-color var(--dur-hover) ease, background-color var(--dur-hover) ease;
}
div[data-testid="stFileUploadDropzone"]:hover {
    border-color: var(--apple-blue) !important;
    background-color: var(--apple-blue-light) !important;
}

/* ─── Buttons (Press vs Hover fixed) ─── */
.stButton > button,
.stFormSubmitButton > button {
    min-height: 40px !important;
    font-weight: 600 !important;
    font-size: 14px !important;
    font-family: var(--font-apple) !important;
    border-radius: 980px !important;
    cursor: pointer;
    transition:
        background-color var(--dur-hover) var(--ease-out-expo),
        border-color var(--dur-hover) var(--ease-out-expo),
        box-shadow var(--dur-hover) var(--ease-out-expo),
        transform var(--dur-press) var(--ease-out-expo) !important;
    letter-spacing: -0.01em !important;
}

.stButton > button[kind="primary"],
.stFormSubmitButton > button[kind="primary"] {
    background-color: var(--apple-blue) !important;
    color: #ffffff !important;
    border: 1px solid transparent !important;
    box-shadow: 0 1px 3px rgba(0, 113, 227, 0.28) !important;
}
@media (hover: hover) and (pointer: fine) {
    .stButton > button[kind="primary"]:hover,
    .stFormSubmitButton > button[kind="primary"]:hover {
        background-color: var(--apple-blue-hover) !important;
        box-shadow: 0 4px 12px rgba(0, 113, 227, 0.30) !important;
    }
}

.stButton > button[kind="secondary"],
.stFormSubmitButton > button[kind="secondary"] {
    background-color: var(--apple-surface) !important;
    color: var(--apple-text-main) !important;
    border: 1px solid var(--apple-separator-strong) !important;
    box-shadow: var(--shadow-xs) !important;
}
@media (hover: hover) and (pointer: fine) {
    .stButton > button[kind="secondary"]:hover,
    .stFormSubmitButton > button[kind="secondary"]:hover {
        background-color: var(--apple-surface-hover) !important;
        border-color: rgba(15, 23, 42, 0.25) !important;
    }
}

.stButton > button:active,
.stFormSubmitButton > button:active {
    transform: scale(0.97) !important;
}
.stButton > button:focus-visible,
.stFormSubmitButton > button:focus-visible {
    outline: 2px solid var(--apple-blue) !important;
    outline-offset: 2px !important;
}

/* Sidebar buttons */
section[data-testid="stSidebar"] .stButton > button {
    min-height: 36px !important;
    height: 36px !important;
    font-size: 13px !important;
    border-radius: var(--apple-radius-sm) !important;
}

/* ─── Sidebar Navigation ─── */
section[data-testid="stSidebar"] {
    background-color: #f8f9fb !important;
    border-right: 1px solid var(--apple-separator) !important;
}
section[data-testid="stSidebar"] [data-testid="stRadio"] div[role="radiogroup"] {
    gap: 3px !important;
}
section[data-testid="stSidebar"] [data-testid="stRadio"] label {
    font-size: 13.5px !important;
    font-weight: 500 !important;
    color: var(--apple-text-secondary) !important;
    padding: 7px 10px !important;
    border-radius: var(--apple-radius-sm) !important;
    transition: background-color var(--dur-hover) ease, color var(--dur-hover) ease !important;
    margin: 0 !important;
}
@media (hover: hover) and (pointer: fine) {
    section[data-testid="stSidebar"] [data-testid="stRadio"] label:hover {
        background-color: rgba(0, 113, 227, 0.06) !important;
        color: var(--apple-text-main) !important;
    }
}
section[data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) {
    background-color: var(--apple-blue-light) !important;
    color: var(--apple-blue) !important;
    font-weight: 600 !important;
}

/* ─── Progress Bar ─── */
.apple-progress-container {
    background-color: #e5e7eb;
    border-radius: 980px;
    height: 6px;
    width: 100%;
    overflow: hidden;
    margin-top: 8px;
    margin-bottom: 20px;
}
.apple-progress-bar {
    background: linear-gradient(90deg, var(--apple-blue), #38bdf8);
    height: 100%;
    border-radius: 980px;
    transition: width 0.45s var(--ease-out-expo);
}

/* ─── Node Cards (Existing workflow screens) ─── */
.node-card {
    background-color: var(--apple-surface);
    border: 1px solid var(--apple-separator);
    border-radius: var(--apple-radius-md);
    padding: 14px 18px;
    margin-bottom: 10px;
    box-shadow: var(--shadow-xs);
    display: flex;
    align-items: center;
    gap: 14px;
    animation: qcFadeSlideIn var(--dur-enter) var(--ease-out-expo) both;
    transition: border-color var(--dur-hover) ease, box-shadow var(--dur-hover) ease, opacity var(--dur-hover) ease;
}
.node-card.pending { opacity: 0.48; filter: grayscale(70%); }
.node-card.running {
    border-left: 4px solid var(--apple-blue);
    background: linear-gradient(135deg, #f0f7ff 0%, #ffffff 100%);
    animation: qcPulseBorder 2s ease-in-out infinite;
}
.node-card.success { border-left: 4px solid var(--apple-green); }
.node-card.error { border-left: 4px solid var(--apple-red); background-color: var(--apple-red-bg); }
.node-icon { font-size: 22px; flex-shrink: 0; }
.node-text-title { font-weight: 600; font-size: 14px; color: var(--apple-text-main); margin-bottom: 2px; letter-spacing: -0.01em; }
.node-text-desc { font-size: 12.5px; color: var(--apple-text-muted); line-height: 1.4; }

/* ─── Translated Box ─── */
.translated-box {
    background-color: var(--apple-surface);
    padding: 20px;
    border-radius: var(--apple-radius-lg);
    border: 1px solid var(--apple-separator);
    box-shadow: var(--shadow-sm);
    font-size: 14px;
    max-height: 400px;
    overflow-y: auto;
    white-space: pre-wrap;
    margin-bottom: 20px;
    color: var(--apple-text-main);
    line-height: 1.65;
}

/* ─── Enterprise UI Helpers (KPI, Badges, Empty State) ─── */
.qc-kpi-card {
    background: var(--apple-surface);
    border: 1px solid var(--apple-separator);
    border-radius: var(--apple-radius-md);
    padding: 14px 16px;
    box-shadow: var(--shadow-xs);
    animation: qcFadeSlideIn var(--dur-enter) var(--ease-out-expo) both;
}
.qc-kpi-label {
    font-size: 12px;
    font-weight: 600;
    color: var(--apple-text-muted);
    margin-bottom: 4px;
}
.qc-kpi-value {
    font-size: 22px;
    font-weight: 700;
    color: var(--apple-text-main);
    letter-spacing: -0.02em;
    line-height: 1.2;
}
.qc-kpi-sub {
    font-size: 11.5px;
    color: var(--apple-text-muted);
    margin-top: 4px;
}

.qc-badge {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    border-radius: 980px;
    padding: 3px 10px;
    font-size: 11.5px;
    font-weight: 600;
    white-space: nowrap;
}
.qc-badge-blue { background: var(--apple-blue-light); color: var(--apple-blue); }
.qc-badge-green { background: var(--apple-green-bg); color: var(--apple-green); }
.qc-badge-red { background: var(--apple-red-bg); color: var(--apple-red); }
.qc-badge-amber { background: var(--apple-orange-bg); color: var(--apple-orange); }
.qc-badge-neutral { background: #f3f4f6; color: var(--apple-text-secondary); }

.qc-empty-state {
    background: var(--apple-surface);
    border: 1px dashed var(--apple-separator-strong);
    border-radius: var(--apple-radius-md);
    padding: 28px 20px;
    text-align: center;
    color: var(--apple-text-muted);
    animation: qcFadeSlideIn var(--dur-enter) var(--ease-out-expo) both;
}

.qc-version-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    background: #eef2f6;
    color: var(--apple-text-secondary);
    border: 1px solid var(--apple-separator);
    border-radius: 980px;
    padding: 3px 10px;
    font-size: 11.5px;
    font-weight: 600;
}

/* ─── Alerts / Tabs / DataEditor / Scrollbar ─── */
div[data-testid="stAlert"] {
    border-radius: var(--apple-radius-sm) !important;
    font-size: 14px !important;
    animation: qcFadeSlideIn var(--dur-enter) var(--ease-out-expo) both;
}
div[data-testid="stDataEditor"] {
    border-radius: var(--apple-radius-sm) !important;
    overflow: hidden;
    border: 1px solid var(--apple-separator) !important;
}
div[data-testid="stTabs"] button {
    font-size: 14px !important;
    font-weight: 600 !important;
    letter-spacing: -0.01em !important;
}
div[data-testid="stTabs"] [data-baseweb="tab-panel"] {
    animation: qcFadeSlideIn 180ms var(--ease-out-expo) both;
}
hr {
    border-color: var(--apple-separator) !important;
    margin: 14px 0 !important;
}
::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: #cbd5e1; border-radius: 10px; }
::-webkit-scrollbar-thumb:hover { background: #94a3b8; }

/* Card Action Column Fix */
div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {
    display: flex !important;
    flex-direction: column !important;
    justify-content: flex-start !important;
}
div[data-testid="stColumn"]:last-child .stButton > button {
    min-height: 38px !important;
    height: auto !important;
    padding: 6px 12px !important;
}

/* ─── Consolidated Module Styles (Reagent, Drive, Libraries) ─── */
.rg-container { margin-bottom: 12px; }
.rg-action-col {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: flex-start;
    padding-top: 4px;
    gap: 6px;
}
div[data-testid="stVerticalBlock"] > div[data-testid="element-container"] {
    margin-bottom: 0 !important;
}

/* Drive Cards */
.drive-card {
    background: #ffffff;
    border: 1px solid rgba(60, 60, 67, 0.12);
    border-radius: 13px;
    padding: 14px 18px;
    margin-bottom: 8px;
    display: flex;
    align-items: center;
    gap: 14px;
    transition: all 0.18s ease;
    cursor: pointer;
}
.drive-card:hover {
    border-color: rgba(0, 113, 227, 0.35);
    box-shadow: 0 4px 16px rgba(0, 113, 227, 0.08);
    transform: translateY(-1px);
}
.drive-folder-card {
    background: linear-gradient(135deg, #fffbf0 0%, #ffffff 100%);
    border-left: 4px solid #ff9500;
}
.drive-file-card {
    border-left: 4px solid #0071e3;
}
.drive-icon { font-size: 26px; flex-shrink: 0; }
.drive-title {
    font-weight: 600;
    font-size: 14px;
    color: var(--apple-text-main);
    letter-spacing: -0.01em;
    margin-bottom: 2px;
}
.drive-meta {
    font-size: 12px;
    color: var(--apple-text-muted);
    line-height: 1.4;
}
.drive-badge {
    display: inline-flex;
    align-items: center;
    background: #e8f1fd;
    color: #0071e3;
    border-radius: 980px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 600;
    margin-left: 6px;
}
.drive-badge-green { background: #e8fdf0; color: #1a7f37; }
.drive-badge-orange { background: #fff3e0; color: #c2410c; }

/* Breadcrumb */
.breadcrumb {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 4px;
    padding: 10px 14px;
    background: #f9f9fb;
    border-radius: 10px;
    border: 1px solid rgba(60, 60, 67, 0.08);
    margin-bottom: 12px;
    font-size: 13px;
}
.breadcrumb-sep { color: var(--apple-text-muted); }
.breadcrumb-item { color: #0071e3; font-weight: 500; }
.breadcrumb-current { color: var(--apple-text-main); font-weight: 600; }

/* Auth Card */
.auth-card {
    background: linear-gradient(135deg, #f0f7ff 0%, #ffffff 100%);
    border: 1px solid rgba(0, 113, 227, 0.15);
    border-radius: 18px;
    padding: 28px 32px;
    margin-bottom: 20px;
    box-shadow: 0 4px 20px rgba(0, 113, 227, 0.07);
}
.auth-step {
    display: flex;
    align-items: flex-start;
    gap: 12px;
    padding: 12px 16px;
    border-radius: 10px;
    background: #f9f9fb;
    margin-bottom: 8px;
    border: 1px solid rgba(60, 60, 67, 0.08);
    font-size: 13px;
    line-height: 1.5;
}
.auth-step-num {
    background: #0071e3;
    color: #ffffff;
    border-radius: 50%;
    width: 22px;
    height: 22px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 12px;
    font-weight: 700;
    flex-shrink: 0;
}

/* Print Panel & Search Highlight */
.print-panel {
    background: linear-gradient(135deg, #f0fff8 0%, #ffffff 100%);
    border: 1px solid rgba(52, 199, 89, 0.25);
    border-radius: 13px;
    padding: 16px 20px;
    margin-top: 12px;
}
.search-result-name { font-weight: 600; color: #0071e3; }
.search-highlight { background: #fff3cd; border-radius: 3px; padding: 0 2px; }

/* ─── Phase 3: Review-by-Exception, Collapsible Stepper, Routing & Budget Pills ─── */
.qc-stepper-bar {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    padding: 8px 4px;
}
.qc-step-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 6px 12px;
    border-radius: 980px;
    font-size: 12.5px;
    font-weight: 600;
    border: 1px solid var(--apple-separator);
    background: var(--apple-surface-2);
    color: var(--apple-text-muted);
}
.qc-step-pill.is-done {
    background: var(--apple-green-bg);
    border-color: rgba(22, 163, 74, 0.28);
    color: var(--apple-green);
}
.qc-step-pill.is-active {
    background: var(--apple-blue-light);
    border-color: rgba(0, 113, 227, 0.35);
    color: var(--apple-blue);
    box-shadow: var(--shadow-xs);
}
.qc-step-sep {
    color: var(--apple-text-muted);
    font-size: 13px;
    font-weight: 600;
}

.qc-exc-red {
    background: var(--apple-red-bg);
    color: var(--apple-red);
    border: 1px solid rgba(220, 38, 38, 0.25);
}
.qc-exc-yellow {
    background: var(--apple-orange-bg);
    color: var(--apple-orange);
    border: 1px solid rgba(217, 119, 6, 0.28);
}
.qc-exc-green {
    background: var(--apple-green-bg);
    color: var(--apple-green);
    border: 1px solid rgba(22, 163, 74, 0.25);
}

.qc-routing-pill {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    background: var(--apple-surface);
    color: var(--apple-text-secondary);
    border: 1px solid var(--apple-separator-strong);
    border-radius: 980px;
    padding: 4px 12px;
    font-size: 12px;
    font-weight: 600;
    box-shadow: var(--shadow-xs);
    white-space: nowrap;
}
.qc-routing-pill-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--apple-blue);
    display: inline-block;
}

.qc-budget-ok {
    background: var(--apple-green-bg);
    color: var(--apple-green);
    border: 1px solid rgba(22, 163, 74, 0.25);
}
.qc-budget-warning {
    background: var(--apple-orange-bg);
    color: var(--apple-orange);
    border: 1px solid rgba(217, 119, 6, 0.30);
}
.qc-budget-exceeded {
    background: var(--apple-red-bg);
    color: var(--apple-red);
    border: 1px solid rgba(220, 38, 38, 0.30);
}

/* ─── Reduced Motion (Accessibility) ─── */
@media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {
        animation-duration: 0.01ms !important;
        animation-iteration-count: 1 !important;
        transition-duration: 0.01ms !important;
    }
    .stButton > button:active,
    .stFormSubmitButton > button:active {
        transform: none !important;
    }
}
</style>
"""


def inject_theme() -> None:
    """Inject global design system and motion tokens into Streamlit."""
    st.markdown(_THEME_CSS, unsafe_allow_html=True)


def render_kpi_card(label: str, value: str, sub: str = "") -> str:
    """Return HTML markup for a compact KPI summary card."""
    esc_label = html.escape(str(label or ""), quote=True)
    esc_value = html.escape(str(value or ""), quote=True)
    sub_html = f"<div class='qc-kpi-sub'>{html.escape(str(sub), quote=True)}</div>" if sub else ""
    return (
        f"<div class='qc-kpi-card'>"
        f"<div class='qc-kpi-label'>{esc_label}</div>"
        f"<div class='qc-kpi-value'>{esc_value}</div>"
        f"{sub_html}"
        f"</div>"
    )


def classify_exception_bucket(status_code: str, eval_badge: str = "") -> str:
    """Classify a comparison row into 'red', 'yellow', or 'green' review buckets."""
    code = str(status_code or "").strip().lower()
    badge = str(eval_badge or "").strip()
    badge_low = badge.lower()

    if code in ("coa_looser", "dd_only", "coa_only"):
        return "red"
    if code in ("coa_stricter", "diff_text", "manual"):
        return "yellow"
    if code == "equivalent":
        return "green"

    if any(tok in badge for tok in ("🔴", "🔵", "🟣")) or any(
        kw in badge_low for kw in ("coa nới lỏng", "chỉ có dược điển", "chỉ có coa")
    ):
        return "red"
    if any(tok in badge for tok in ("🟡", "🔍")) or any(
        kw in badge_low for kw in ("coa nghiêm ngặt", "khác biệt", "nhập thủ công")
    ):
        return "yellow"
    if "🟢" in badge or "tương đương" in badge_low:
        return "green"

    return "yellow"


_PRESET_DISPLAY_LABELS = {
    "balanced": "Cân bằng",
    "economy": "Tiết kiệm",
    "max_accuracy": "Chính xác tối đa",
    "custom": "Tùy chỉnh",
}


def render_routing_session_badge(preset_name: str, session_tokens: int) -> str:
    """Return HTML-escaped compact routing preset and session token status pill."""
    raw_preset = str(preset_name or "balanced").strip().lower()
    preset_label = _PRESET_DISPLAY_LABELS.get(raw_preset, str(preset_name or "balanced"))
    try:
        tok_int = max(0, int(session_tokens))
    except Exception:
        tok_int = 0
    esc_preset = html.escape(preset_label, quote=True)
    esc_tokens = html.escape(f"{tok_int:,}", quote=True)
    return (
        "<span class='qc-routing-pill'>"
        "<span class='qc-routing-pill-dot'></span>"
        f"<span>🧭 {esc_preset}</span>"
        "<span>•</span>"
        f"<span>🪙 {esc_tokens} tok</span>"
        "</span>"
    )


def render_stepper_html(steps: list[tuple[str, str]], current_idx: int) -> str:
    """Return HTML-escaped 4-step progress bar markup."""
    parts = ["<div class='qc-stepper-bar'>"]
    for idx, (num_label, title) in enumerate(steps):
        if idx > 0:
            parts.append("<span class='qc-step-sep'>›</span>")
        if idx < current_idx:
            cls = "is-done"
            prefix = "✅"
        elif idx == current_idx:
            cls = "is-active"
            prefix = "🔵"
        else:
            cls = "is-pending"
            prefix = "⚪"
        esc_num = html.escape(str(num_label), quote=True)
        esc_title = html.escape(str(title), quote=True)
        parts.append(
            f"<span class='qc-step-pill {cls}'>{prefix} {esc_num}: {esc_title}</span>"
        )
    parts.append("</div>")
    return "".join(parts)
