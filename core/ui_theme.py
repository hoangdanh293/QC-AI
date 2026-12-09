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

/* ─── Phase 3.9–3.13: Realtime AI Monitor, Routing Overview, Update Banner & Reload Card ─── */
.qc-rt-monitor {
    display: flex;
    flex-direction: column;
    gap: 8px;
}
.qc-rt-card {
    background: var(--apple-surface);
    border: 1px solid var(--apple-separator);
    border-radius: var(--apple-radius-sm);
    padding: 10px 12px;
    box-shadow: var(--shadow-xs);
    font-size: 12.5px;
    line-height: 1.45;
    color: var(--apple-text-main);
}
.qc-rt-card.qc-rt-compact {
    padding: 8px 10px;
    font-size: 12px;
}
.qc-rt-card.qc-rt-running {
    border-left: 3.5px solid var(--apple-blue);
    background: linear-gradient(135deg, #f0f7ff 0%, #ffffff 100%);
    animation: qcPulseBorder 2s ease-in-out infinite;
}
.qc-rt-card.qc-rt-done {
    border-left: 3.5px solid var(--apple-green);
    background: var(--apple-surface);
}
.qc-rt-card.qc-rt-error {
    border-left: 3.5px solid var(--apple-red);
    background: var(--apple-red-bg);
}
.qc-rt-card.qc-rt-idle {
    border-left: 3.5px solid #cbd5e1;
    background: var(--apple-surface-2);
    color: var(--apple-text-muted);
}
.qc-rt-title {
    font-weight: 600;
    color: var(--apple-text-main);
    word-break: break-word;
}
.qc-rt-sub {
    font-size: 11.5px;
    color: var(--apple-text-muted);
    margin-top: 3px;
    word-break: break-word;
}
.qc-rt-fb {
    margin-top: 4px;
    padding: 3px 8px;
    border-radius: var(--apple-radius-xs);
    background: var(--apple-orange-bg);
    color: var(--apple-orange);
    border: 1px solid rgba(217, 119, 6, 0.28);
    font-size: 11.5px;
    font-weight: 600;
    word-break: break-word;
}

.qc-routing-overview {
    background: var(--apple-surface);
    border: 1px solid var(--apple-separator);
    border-radius: var(--apple-radius-md);
    padding: 12px 14px;
    box-shadow: var(--shadow-xs);
    margin: 6px 0 10px 0;
}
.qc-routing-overview-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 10px;
}
.qc-routing-tier-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
    gap: 8px;
}
.qc-routing-tier-item {
    background: var(--apple-surface-2);
    border: 1px solid var(--apple-separator);
    border-radius: var(--apple-radius-sm);
    padding: 8px 10px;
}
.qc-routing-tier-label {
    font-size: 11.5px;
    font-weight: 600;
    color: var(--apple-text-muted);
    margin-bottom: 2px;
}
.qc-routing-tier-model {
    font-size: 12.5px;
    font-weight: 600;
    color: var(--apple-text-main);
    word-break: break-word;
}
.qc-routing-note {
    font-size: 11.5px;
    color: var(--apple-text-muted);
    margin-top: 8px;
}

.qc-reload-card {
    background: linear-gradient(135deg, #f0f7ff 0%, #ffffff 100%);
    border: 1px solid rgba(0, 113, 227, 0.25);
    border-radius: 14px;
    padding: 20px 22px;
    font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    color: #111827;
    box-shadow: 0 6px 20px rgba(15, 23, 42, 0.08);
    margin: 8px 0;
}
.qc-reload-title {
    font-size: 15px;
    font-weight: 700;
    margin-bottom: 6px;
    display: flex;
    align-items: center;
    gap: 10px;
}
.qc-reload-spinner {
    width: 16px;
    height: 16px;
    border: 2.5px solid rgba(0, 113, 227, 0.22);
    border-top-color: #0071e3;
    border-radius: 50%;
    display: inline-block;
    animation: qcSpin 0.85s linear infinite;
    flex-shrink: 0;
}
@keyframes qcSpin {
    to { transform: rotate(360deg); }
}
.qc-reload-sub {
    font-size: 13px;
    color: #374151;
    line-height: 1.5;
}
.qc-reload-fallback {
    margin-top: 12px;
    padding: 10px 12px;
    border-radius: 8px;
    background: #fffbeb;
    border: 1px solid rgba(217, 119, 6, 0.32);
    color: #92400e;
    font-size: 12.5px;
    display: none;
}
.qc-reload-fallback-btn {
    display: inline-block;
    margin-top: 6px;
    padding: 6px 14px;
    border-radius: 980px;
    background: #0071e3;
    color: #ffffff !important;
    text-decoration: none;
    font-weight: 600;
    font-size: 12.5px;
    cursor: pointer;
}

.qc-update-banner-head {
    font-size: 14px;
    font-weight: 700;
    color: var(--apple-text-main);
    margin-bottom: 4px;
}
.qc-update-banner-meta {
    font-size: 12.5px;
    color: var(--apple-text-secondary);
    line-height: 1.45;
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


def _format_monitor_fallback_line(record: dict) -> str:
    """Build escaped fallback transition notice `A → B` when `is_fallback` is True."""
    if not isinstance(record, dict) or not record.get("is_fallback"):
        return ""
    req_prov = str(record.get("requested_provider") or record.get("provider") or "").strip()
    req_model = str(record.get("requested_model") or "").strip()
    curr_prov = str(record.get("current_provider") or record.get("provider") or "").strip()
    curr_model = str(record.get("current_model") or record.get("actual_model") or "").strip()

    fb_hist = record.get("fallback_history")
    if isinstance(fb_hist, list) and fb_hist and isinstance(fb_hist[0], dict):
        from_prov = str(fb_hist[0].get("from_provider") or req_prov).strip()
        from_model = str(fb_hist[0].get("from_model") or req_model).strip()
    else:
        from_prov, from_model = req_prov, req_model

    if from_prov and curr_prov and from_prov != curr_prov:
        from_lbl = f"{from_prov} / {from_model}" if from_model else from_prov
        to_lbl = f"{curr_prov} / {curr_model}" if curr_model else curr_prov
    else:
        from_lbl = from_model or from_prov or "?"
        to_lbl = curr_model or curr_prov or "?"

    return (
        "<div class='qc-rt-fb'>"
        f"⚠️ Đã chuyển dự phòng: {html.escape(from_lbl, quote=True)} → {html.escape(to_lbl, quote=True)}"
        "</div>"
    )


def render_realtime_ai_monitor_html(snapshot: dict, compact: bool = False) -> str:
    """
    Render HTML-escaped realtime AI execution monitor from `get_runtime_snapshot()`.
    Supports multiple concurrent active calls, fallback notices, idle last-completed state,
    and clean empty state.
    """
    snap = snapshot if isinstance(snapshot, dict) else {}
    active_calls = [c for c in (snap.get("active_calls") or []) if isinstance(c, dict)]
    last_completed = snap.get("last_completed") if isinstance(snap.get("last_completed"), dict) else None
    compact_cls = " qc-rt-compact" if compact else ""

    parts: list[str] = ["<div class='qc-rt-monitor'>"]

    if active_calls:
        for call in active_calls:
            task_label = str(call.get("task_label") or call.get("task_tier") or "Tác vụ AI").strip()
            prov = str(call.get("current_provider") or call.get("provider") or "").strip()
            model = str(call.get("current_model") or call.get("requested_model") or "").strip()
            target_disp = f"{prov} / {model}" if (prov and model) else (model or prov or "Đang xác định")
            try:
                elapsed_s = float(call.get("elapsed_s") if call.get("elapsed_s") is not None else (float(call.get("elapsed_ms") or 0) / 1000.0))
            except (TypeError, ValueError):
                elapsed_s = 0.0
            elapsed_s = max(0.0, elapsed_s)

            esc_label = html.escape(task_label, quote=True)
            esc_target = html.escape(target_disp, quote=True)
            esc_elapsed = html.escape(f"{elapsed_s:.1f}s", quote=True)
            fb_html = _format_monitor_fallback_line(call)

            parts.append(
                f"<div class='qc-rt-card qc-rt-running{compact_cls}'>"
                f"<div class='qc-rt-title'>⚡ Đang chạy: {esc_label} → {esc_target}</div>"
                f"<div class='qc-rt-sub'>⏱️ Đã chạy {esc_elapsed}</div>"
                f"{fb_html}"
                f"</div>"
            )
    elif last_completed:
        status = str(last_completed.get("status") or "success").strip().lower()
        prov = str(last_completed.get("provider") or "").strip()
        model = str(last_completed.get("actual_model") or last_completed.get("requested_model") or "").strip()
        target_disp = f"{prov} / {model}" if (prov and model) else (model or prov or "AI")
        try:
            total_tokens = max(0, int(last_completed.get("total_tokens") or 0))
        except (TypeError, ValueError):
            total_tokens = 0
        try:
            latency_s = max(0.0, float(last_completed.get("latency_ms") or 0) / 1000.0)
        except (TypeError, ValueError):
            latency_s = 0.0
        task_label = str(last_completed.get("task_label") or "").strip()
        fb_html = _format_monitor_fallback_line(last_completed)

        esc_target = html.escape(target_disp, quote=True)
        esc_tokens = html.escape(f"{total_tokens:,}", quote=True)
        esc_latency = html.escape(f"{latency_s:.1f}s", quote=True)
        esc_task = html.escape(task_label, quote=True)

        if status == "error":
            raw_err = str(last_completed.get("error") or "").strip()
            short_err = (raw_err[:117] + "...") if len(raw_err) > 120 else raw_err
            sub_bits: list[str] = []
            if esc_task:
                sub_bits.append(f"Tác vụ: {esc_task}")
            if short_err:
                sub_bits.append(html.escape(short_err, quote=True))
            sub_html = f"<div class='qc-rt-sub'>{' · '.join(sub_bits)}</div>" if sub_bits else ""
            parts.append(
                f"<div class='qc-rt-card qc-rt-error{compact_cls}'>"
                f"<div class='qc-rt-title'>❌ Lỗi: {esc_target} · {esc_latency}</div>"
                f"{sub_html}"
                f"{fb_html}"
                f"</div>"
            )
        elif status == "cancelled":
            sub_html = f"<div class='qc-rt-sub'>Tác vụ: {esc_task}</div>" if esc_task else ""
            parts.append(
                f"<div class='qc-rt-card qc-rt-idle{compact_cls}'>"
                f"<div class='qc-rt-title'>⏹️ Đã hủy: {esc_target} · {esc_latency}</div>"
                f"{sub_html}"
                f"{fb_html}"
                f"</div>"
            )
        else:
            sub_html = f"<div class='qc-rt-sub'>Tác vụ: {esc_task}</div>" if esc_task else ""
            parts.append(
                f"<div class='qc-rt-card qc-rt-done{compact_cls}'>"
                f"<div class='qc-rt-title'>✅ Vừa chạy: {esc_target} · {esc_tokens} tokens · {esc_latency}</div>"
                f"{sub_html}"
                f"{fb_html}"
                f"</div>"
            )
    else:
        parts.append(
            f"<div class='qc-rt-card qc-rt-idle{compact_cls}'>"
            "<div class='qc-rt-title'>⚪ Chưa có lượt gọi AI trong phiên</div>"
            "</div>"
        )

    parts.append("</div>")
    return "".join(parts)


_OVERVIEW_TIERS: tuple[tuple[str, str], ...] = (
    ("reasoning", "Tier 1 · Đối chiếu & Suy luận"),
    ("extraction", "Tier 2 · Bóc tách & Sinh SOP"),
    ("fast", "Tier 3 · Dịch nhanh"),
)


def _resolve_tier_from_cfg_dict(
    routing_cfg: dict,
    tier_key: str,
    active_set: set[str],
    model_routing_mod,
) -> dict[str, str]:
    """Resolve effective provider/model for a tier from an in-memory routing_cfg dict."""
    tier_cfg = model_routing_mod.get_tier_config(tier_key, config=routing_cfg)
    prim = tier_cfg.get("primary") or {}
    chosen_prov = str(prim.get("provider") or "Google API").strip()
    chosen_model = str(prim.get("model") or "").strip()

    if active_set:
        candidates = [prim] + list(tier_cfg.get("fallbacks") or [])
        matched = next(
            (
                (str(c.get("provider") or "").strip(), str(c.get("model") or "").strip())
                for c in candidates
                if isinstance(c, dict)
                and str(c.get("provider") or "").strip() in active_set
                and str(c.get("model") or "").strip()
            ),
            None,
        )
        if matched is not None:
            chosen_prov, chosen_model = matched
        else:
            for fb_prov in routing_cfg.get("global_fallback_order", model_routing_mod.DEFAULT_GLOBAL_FALLBACK_ORDER):
                if fb_prov in active_set:
                    fb_models = model_routing_mod.CROSS_PROVIDER_FALLBACK_DEFAULTS.get(fb_prov, {}).get(tier_key, [])
                    if fb_models:
                        chosen_prov, chosen_model = fb_prov, fb_models[0]
                        break

    return {"provider": chosen_prov, "model": chosen_model}


def render_routing_overview_html(
    routing_cfg: dict | None = None,
    active_providers: set[str] | list[str] | tuple[str, ...] | None = None,
    tier_execs: dict[str, dict] | None = None,
) -> str:
    """
    Render read-only routing overview card for Step 1 screens.
    Resolves from `tier_execs` / `routing_cfg` / `core.model_routing` without importing `core.key_manager`.
    """
    from core import model_routing

    active_set: set[str] = set()
    if active_providers is not None:
        for p in active_providers:
            p_s = str(p or "").strip()
            if p_s:
                active_set.add(p_s)

    cfg = routing_cfg if isinstance(routing_cfg, dict) else None
    if cfg is None and not (isinstance(tier_execs, dict) and all(k in tier_execs for k, _ in _OVERVIEW_TIERS)):
        cfg = model_routing.load_routing_config()

    raw_preset = ""
    if isinstance(cfg, dict) and cfg.get("preset"):
        raw_preset = str(cfg.get("preset") or "")
    elif isinstance(tier_execs, dict):
        for t_info in tier_execs.values():
            if isinstance(t_info, dict) and t_info.get("preset"):
                raw_preset = str(t_info.get("preset") or "")
                break
    raw_preset_low = (raw_preset or "balanced").strip().lower()
    preset_label = _PRESET_DISPLAY_LABELS.get(raw_preset_low, raw_preset or "Cân bằng")
    esc_preset = html.escape(preset_label, quote=True)

    tier_cards: list[str] = []
    for tier_key, tier_title in _OVERVIEW_TIERS:
        info = None
        if isinstance(tier_execs, dict) and isinstance(tier_execs.get(tier_key), dict):
            info = tier_execs[tier_key]
        elif isinstance(cfg, dict):
            info = _resolve_tier_from_cfg_dict(cfg, tier_key, active_set, model_routing)
        else:
            info = model_routing.resolve_task_execution(tier_key, active_providers=active_providers)

        prov = str((info or {}).get("provider") or "").strip()
        model = str((info or {}).get("model") or "").strip()
        model_disp = f"{prov} / {model}" if (prov and model) else (model or prov or "Chưa cấu hình")
        warn_badge = ""
        if active_providers is not None and prov and prov not in active_set:
            warn_badge = " <span class='qc-badge qc-badge-amber'>⚠️ Thiếu key</span>"

        tier_cards.append(
            "<div class='qc-routing-tier-item'>"
            f"<div class='qc-routing-tier-label'>{html.escape(tier_title, quote=True)}</div>"
            f"<div class='qc-routing-tier-model'>{html.escape(model_disp, quote=True)}{warn_badge}</div>"
            "</div>"
        )

    note_txt = "Điều chỉnh tại 🔑 Quản Lý API Keys & Cấu hình → 🧭 Ưu tiên & Dự phòng"
    return (
        "<div class='qc-routing-overview'>"
        "<div class='qc-routing-overview-head'>"
        f"<span class='qc-badge qc-badge-blue'>🧭 Preset hiện hành: {esc_preset}</span>"
        "<span class='qc-badge qc-badge-neutral'>Tự động chạy đúng mô hình đã cấu hình</span>"
        "</div>"
        f"<div class='qc-routing-tier-grid'>{''.join(tier_cards)}</div>"
        f"<div class='qc-routing-note'>ℹ️ {html.escape(note_txt, quote=True)}</div>"
        "</div>"
    )


def render_update_reload_html(
    message: str = "Đã cập nhật mã nguồn mới. Hệ thống đang khởi động lại và tự nạp lại trang...",
    target_sha: str = "",
) -> str:
    """
    Return self-contained waiting card + polling script compatible with `st.html(..., unsafe_allow_javascript=True)`.
    Polls `/_stcore/health` every 300ms and reloads only after server restart or 6s fallback, with 40s timeout.
    """
    import uuid

    uid = uuid.uuid4().hex[:8]
    fb_id = f"qc-reload-fb-{uid}"
    status_id = f"qc-reload-status-{uid}"
    esc_msg = html.escape(str(message or "Đang khởi động lại ứng dụng..."), quote=True)
    short_sha = str(target_sha or "").strip()[:7]
    sha_badge = (
        f" <span style='display:inline-block;background:#e8f1fd;color:#0071e3;border-radius:980px;"
        f"padding:2px 9px;font-size:11.5px;font-weight:600;margin-left:6px;'>{html.escape(short_sha, quote=True)}</span>"
        if short_sha
        else ""
    )

    return (
        "<style>"
        ".qc-reload-card{background:linear-gradient(135deg,#f0f7ff 0%,#ffffff 100%);"
        "border:1px solid rgba(0,113,227,0.25);border-radius:14px;padding:18px 20px;"
        "font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;"
        "color:#111827;box-shadow:0 6px 20px rgba(15,23,42,0.08);margin:6px 0;}"
        ".qc-reload-title{font-size:15px;font-weight:700;margin-bottom:6px;display:flex;align-items:center;gap:10px;}"
        ".qc-reload-spinner{width:16px;height:16px;border:2.5px solid rgba(0,113,227,0.22);"
        "border-top-color:#0071e3;border-radius:50%;display:inline-block;animation:qcSpin 0.85s linear infinite;flex-shrink:0;}"
        "@keyframes qcSpin{to{transform:rotate(360deg);}}"
        ".qc-reload-sub{font-size:13px;color:#374151;line-height:1.5;}"
        ".qc-reload-fallback{margin-top:12px;padding:10px 12px;border-radius:8px;background:#fffbeb;"
        "border:1px solid rgba(217,119,6,0.32);color:#92400e;font-size:12.5px;display:none;}"
        ".qc-reload-fallback-btn{display:inline-block;margin-top:6px;padding:6px 14px;border-radius:980px;"
        "background:#0071e3;color:#ffffff;text-decoration:none;font-weight:600;font-size:12.5px;cursor:pointer;}"
        "</style>"
        "<div class='qc-reload-card'>"
        f"<div class='qc-reload-title'><span class='qc-reload-spinner'></span>"
        f"<span>Đang khởi động lại và triển khai phiên bản mới...{sha_badge}</span></div>"
        f"<div class='qc-reload-sub' id='{status_id}'>{esc_msg}</div>"
        f"<div class='qc-reload-fallback' id='{fb_id}'>"
        "<div>⚠️ Quá thời gian tự động nạp lại (40 giây). Vui lòng bấm nút dưới đây hoặc nhấn <b>F5 / Ctrl+R</b> để tải lại ứng dụng:</div>"
        "<a class='qc-reload-fallback-btn' href='javascript:void(0)' "
        "onclick='(window.top || window).location.reload(); return false;'>🔄 Tải lại trang ngay</a>"
        "</div>"
        "</div>"
        "<script>"
        "(function(){"
        "var startTime = Date.now();"
        "var sawDown = false;"
        "var finished = false;"
        "var POLL_MS = 300;"
        "var FALLBACK_MS = 6000;"
        "var TIMEOUT_MS = 40000;"
        f"var fbEl = document.getElementById('{fb_id}');"
        f"var stEl = document.getElementById('{status_id}');"
        "function doReload(){"
        "  try { (window.top || window).location.reload(); }"
        "  catch(e) { window.location.reload(); }"
        "}"
        "var timer = setInterval(function(){"
        "  if (finished) return;"
        "  var elapsed = Date.now() - startTime;"
        "  if (elapsed >= TIMEOUT_MS) {"
        "    finished = true;"
        "    clearInterval(timer);"
        "    if (fbEl) fbEl.style.display = 'block';"
        "    if (stEl) stEl.textContent = 'Máy chủ chưa phản hồi sau 40 giây. Vui lòng tải lại thủ công.';"
        "    return;"
        "  }"
        "  fetch('/_stcore/health', { cache: 'no-store' })"
        "    .then(function(resp){"
        "      if (finished) return;"
        "      var nowElapsed = Date.now() - startTime;"
        "      if (!resp || !resp.ok) {"
        "        sawDown = true;"
        "        return;"
        "      }"
        "      if (sawDown || nowElapsed >= FALLBACK_MS) {"
        "        finished = true;"
        "        clearInterval(timer);"
        "        doReload();"
        "      }"
        "    })"
        "    .catch(function(){"
        "      sawDown = true;"
        "    });"
        "}, POLL_MS);"
        "})();"
        "</script>"
    )
