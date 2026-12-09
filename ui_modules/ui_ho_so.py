import streamlit as st
import base64
import html
import json
import os
import time
import traceback
import uuid
import pandas as pd
import unicodedata
import re
import concurrent.futures

from core.custom_components import _drag_drop_reorder
from core.doc_processor import (
    tcnl_scan_criteria_and_limits,
    tcnl_ai_semantic_reconciliation,
    clean_bilingual_slashes_to_vietnamese,
    node_phase_2_deep_extract,
    node_phase_2_deep_extract_v2,
    prepare_file_for_ai,
    safe_json_loads,
    invalidate_instruction_cache,
)
from core.processing.file_ingestion import render_pdf_pages_to_images
from core.processing.tcnl_ui_logic import (
    _extract_relevant_snippets,
    _find_matched_sop,
    _highlight_keywords_in_text,
    _load_master as _core_load_master,
    _match_name_to_master_id as _core_match_name_to_master_id,
    _merge_criteria_union,
    _normalize_name,
    extract_raw_docs_pages,
    load_sop_lib,
)
from core.ui_theme import classify_exception_bucket, render_routing_session_badge, render_stepper_html
from core.model_routing import load_routing_config
from core.token_tracker import get_session_token_total
from core.word_exporter import node_4_generate_word
from core.key_manager import load_model_config, get_default_model_for_task
from core.storage import atomic_write_json, resolve_repo_path, safe_read_json
from core.ai_handler import (
    call_ai_engine,
    clean_translation_prefix,
    translate_text_to_bilingual,
    translate_text_to_vietnamese_only,
)


def _ensure_ho_so_state() -> None:
    """Khởi tạo các biến session state cơ sở và phase cho ui_ho_so."""
    defaults = {
        "is_done": False,
        "translated_text": "",
        "extra_text_display": "",
        "json_data": {},
        "final_io": None,
        "file_name": "KQ.docx",
        "ho_so_phase": 0,
        "ho_so_chot_done": False,
        "ho_so_sop_done": False,
        "ho_so_exception_filter": "Tất cả",
        "ho_so_reviewed_row_ids": [],
        "ho_so_exception_cursor": 0,
        "ho_so_confirm_reset": False,
        "_ho_so_manual_p3_override": False,
        "ho_so_raw_docs_images": {},
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _extract_raw_docs_images(source_buckets: dict) -> dict[str, list[dict]]:
    """Render PDF pages and encode uploaded image files for Dual PDF Image Inspector."""
    images_by_source: dict[str, list[dict]] = {}
    ext_mime = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }
    for label, files in (source_buckets or {}).items():
        src_imgs: list[dict] = []
        for f in files or []:
            fname = getattr(f, "name", "file")
            low = fname.lower()
            try:
                if hasattr(f, "seek"):
                    f.seek(0)
                content_bytes = f.getvalue() if hasattr(f, "getvalue") else f.read()
                if hasattr(f, "seek"):
                    f.seek(0)
                if not content_bytes:
                    continue
                if low.endswith(".pdf"):
                    src_imgs.extend(
                        render_pdf_pages_to_images(
                            content_bytes, max_pages=6, dpi=150, file_name=fname
                        )
                    )
                else:
                    for ext, mime in ext_mime.items():
                        if low.endswith(ext):
                            src_imgs.append({
                                "file_name": fname,
                                "page": 1,
                                "mime_type": mime,
                                "data": base64.b64encode(content_bytes).decode("utf-8"),
                            })
                            break
            except Exception:
                pass
        images_by_source[label] = src_imgs
    return images_by_source

# Callbacks for bilingual translations to avoid StreamlitAPIException
def translate_ho_so_name_callback(key):
    _def_p, _def_m = get_default_model_for_task("fast", provider_preference=st.session_state.get("ho_so_p3"))
    p3 = st.session_state.get("ho_so_p3") or _def_p
    m3 = st.session_state.get("ho_so_m3") or _def_m
    current_name = st.session_state[f"edit_crit_name_{key}"]
    st.session_state[f"edit_crit_name_{key}"] = translate_text_to_bilingual(current_name, p3, m3, "criteria")

def translate_ho_so_sop_callback(key):
    _def_p, _def_m = get_default_model_for_task("fast", provider_preference=st.session_state.get("ho_so_p3"))
    p3 = st.session_state.get("ho_so_p3") or _def_p
    m3 = st.session_state.get("ho_so_m3") or _def_m
    current_text = st.session_state[f"edit_crit_{key}"]
    st.session_state[f"edit_crit_{key}"] = translate_text_to_bilingual(current_text, p3, m3, "sop")

# Callbacks for SOP templates selection to avoid StreamlitAPIException
def on_sop_change_mapped(k, display_idx):
    sel_key = f"change_sop_select_{k}_{display_idx}"
    val = st.session_state.get(sel_key)
    if val and val != "-- Chọn phương pháp mẫu thay thế (SOP Library) --":
        sop_lib = load_sop_lib()
        if val in sop_lib:
            lib_sop = sop_lib[val].get("noi_dung_sop", "")
            if not st.session_state.get("ho_so_bilingual", True):
                lib_sop = clean_bilingual_slashes_to_vietnamese(lib_sop)
            st.session_state[f"edit_crit_{k}"] = lib_sop

def on_sop_change_hsnl(hk):
    sel_key = f"hsnl_sop_select_{hk}"
    val = st.session_state.get(sel_key)
    if val and val != "-- Chọn phương pháp mẫu (SOP Library) --":
        sop_lib = load_sop_lib()
        if val in sop_lib:
            lib_sop = sop_lib[val].get("noi_dung_sop", "")
            if not st.session_state.get("ho_so_bilingual", True):
                lib_sop = clean_bilingual_slashes_to_vietnamese(lib_sop)
            st.session_state[f"edit_hsnl_pp_{hk}"] = lib_sop


def _ensure_row_ids(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or not isinstance(df, pd.DataFrame):
        return df
    if "_row_id" not in df.columns:
        df = df.copy()
        df["_row_id"] = [str(uuid.uuid4()) for _ in range(len(df))]
        return df
    seen = set()
    needs_fix = False
    new_ids = []
    for val in df["_row_id"]:
        s = "" if pd.isna(val) else str(val).strip()
        if not s or s in seen:
            needs_fix = True
            s = str(uuid.uuid4())
        seen.add(s)
        new_ids.append(s)
    if needs_fix:
        df = df.copy()
        df["_row_id"] = new_ids
    return df


def _on_ho_so_card_chk_change(row_id: str):
    df = st.session_state.get("ho_so_scan_df")
    if df is None or df.empty or "_row_id" not in df.columns:
        return
    mask = df["_row_id"].astype(str) == str(row_id)
    if mask.any():
        df.loc[mask, "✅ Chọn"] = bool(st.session_state.get(f"chk_ho_so_card_{row_id}", True))


def _on_ho_so_card_txt_change(row_id: str):
    df = st.session_state.get("ho_so_scan_df")
    if df is None or df.empty or "_row_id" not in df.columns:
        return
    mask = df["_row_id"].astype(str) == str(row_id)
    if mask.any():
        df.loc[mask, "Giới hạn chốt"] = st.session_state.get(f"txt_ho_so_final_{row_id}", "")


def _on_ho_so_apply_single_limit(row_id: str, new_val: str):
    df = st.session_state.get("ho_so_scan_df")
    if df is None or df.empty or "_row_id" not in df.columns:
        return
    mask = df["_row_id"].astype(str) == str(row_id)
    if mask.any():
        df.loc[mask, "Giới hạn chốt"] = new_val
    st.session_state[f"txt_ho_so_final_{row_id}"] = str(new_val)
    st.session_state["_ho_so_editor_ver"] = st.session_state.get("_ho_so_editor_ver", 0) + 1


def _on_ho_so_delete_card(row_id: str):
    df = st.session_state.get("ho_so_scan_df")
    if df is None or df.empty or "_row_id" not in df.columns:
        return
    df_new = df[df["_row_id"].astype(str) != str(row_id)].copy().reset_index(drop=True)
    for i in range(len(df_new)):
        df_new.at[i, "STT"] = i + 1
    st.session_state.ho_so_scan_df = df_new
    st.session_state.pop(f"chk_ho_so_card_{row_id}", None)
    st.session_state.pop(f"txt_ho_so_final_{row_id}", None)
    st.session_state["_ho_so_editor_ver"] = st.session_state.get("_ho_so_editor_ver", 0) + 1


def _on_ho_so_apply_bulk_mode(mode: str):
    _sync_ho_so_comparison_editor_data()
    df_curr = _ensure_row_ids(st.session_state.get("ho_so_scan_df"))
    if df_curr is None or df_curr.empty:
        return
    df_curr = df_curr.copy()
    if mode == "tightest":
        for idx in range(len(df_curr)):
            tight = df_curr.at[idx, "_tightest_limit"] if "_tightest_limit" in df_curr.columns else ""
            if tight:
                df_curr.at[idx, "Giới hạn chốt"] = tight
                rid = str(df_curr.at[idx, "_row_id"])
                st.session_state[f"txt_ho_so_final_{rid}"] = str(tight)
        st.session_state["_ho_so_quick_notice"] = ("success", "✅ Đã áp dụng mức giới hạn nghiêm ngặt nhất cho toàn bộ chỉ tiêu!")
    elif mode == "dd" and "Dược điển" in df_curr.columns:
        for idx in range(len(df_curr)):
            dd_v = df_curr.at[idx, "Dược điển"]
            if pd.notna(dd_v) and str(dd_v).strip() and str(dd_v).strip() != "Nhập thủ công":
                df_curr.at[idx, "Giới hạn chốt"] = dd_v
                rid = str(df_curr.at[idx, "_row_id"])
                st.session_state[f"txt_ho_so_final_{rid}"] = str(dd_v)
        st.session_state["_ho_so_quick_notice"] = ("info", "📘 Đã đồng bộ tất cả theo mức quy định của Dược điển!")
    elif mode == "coa" and "COA" in df_curr.columns:
        for idx in range(len(df_curr)):
            coa_v = df_curr.at[idx, "COA"]
            if pd.notna(coa_v) and str(coa_v).strip() and str(coa_v).strip() != "Nhập thủ công":
                df_curr.at[idx, "Giới hạn chốt"] = coa_v
                rid = str(df_curr.at[idx, "_row_id"])
                st.session_state[f"txt_ho_so_final_{rid}"] = str(coa_v)
        st.session_state["_ho_so_quick_notice"] = ("warning", "📙 Đã đồng bộ tất cả theo mức phiếu kiểm nghiệm COA!")
    st.session_state.ho_so_scan_df = df_curr
    st.session_state["_ho_so_editor_ver"] = st.session_state.get("_ho_so_editor_ver", 0) + 1


def sync_ho_so_comparison_editor_callback():
    ver = st.session_state.get("_ho_so_editor_ver", 0)
    editor_key = f"ho_so_comparison_editor_{ver}"
    editor_state = st.session_state.get(editor_key, None)
    if not editor_state:
        return

    edited_rows = editor_state.get("edited_rows", {})
    deleted_rows_raw = editor_state.get("deleted_rows", [])
    added_rows = editor_state.get("added_rows", [])
    if not edited_rows and not deleted_rows_raw and not added_rows:
        return

    df = _ensure_row_ids(st.session_state.ho_so_scan_df).copy()
    source_labels = st.session_state.get("ho_so_source_labels", ["Dược điển", "Tiêu chuẩn nguyên liệu", "COA", "MOA"])
    visible_map = st.session_state.get("_ho_so_visible_indices")

    def _map_idx(disp_idx: int) -> int:
        if isinstance(visible_map, list) and 0 <= disp_idx < len(visible_map):
            return int(visible_map[disp_idx])
        return disp_idx

    # 1. Apply edits
    for idx_str, changes in edited_rows.items():
        idx = _map_idx(int(idx_str))
        if 0 <= idx < len(df):
            rid = str(df.at[idx, "_row_id"])
            for col, val in changes.items():
                if col == "✅ Chọn":
                    val = bool(val)
                df.at[idx, col] = val
                if col == "Giới hạn chốt":
                    st.session_state[f"txt_ho_so_final_{rid}"] = "" if val is None else str(val)
                elif col == "✅ Chọn":
                    st.session_state[f"chk_ho_so_card_{rid}"] = bool(val)

    # 2. Apply deletes
    deleted_rows = sorted([_map_idx(int(i)) for i in deleted_rows_raw], reverse=True)
    for idx in deleted_rows:
        if 0 <= idx < len(df):
            rid = str(df.at[idx, "_row_id"])
            st.session_state.pop(f"chk_ho_so_card_{rid}", None)
            st.session_state.pop(f"txt_ho_so_final_{rid}", None)
            df = df.drop(df.index[idx])
    df = df.reset_index(drop=True)

    # 3. Apply adds
    for row in added_rows:
        if not df.empty:
            max_stt = pd.to_numeric(df["STT"], errors="coerce").max()
            next_stt = (int(max_stt) if pd.notna(max_stt) else len(df)) + 1
        else:
            next_stt = 1

        new_row = {
            "_row_id": str(uuid.uuid4()),
            "STT": next_stt,
            "Tên Chỉ Tiêu": row.get("Tên Chỉ Tiêu") or "",
            "✅ Chọn": row.get("✅ Chọn") if row.get("✅ Chọn") is not None else True,
            "Giới hạn chốt": row.get("Giới hạn chốt") or "",
            "Đánh giá & Khuyến nghị": "Nhập thủ công",
            "_recommendation": "Chỉ tiêu do người dùng bổ sung thủ công.",
            "_tightest_limit": row.get("Giới hạn chốt") or "",
            "_status_code": "manual"
        }
        for src in source_labels:
            new_row[src] = row.get(src) or "Nhập thủ công"

        df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)

    # Recalculate STT
    for idx in range(len(df)):
        df.at[idx, "STT"] = idx + 1

    st.session_state.ho_so_scan_df = df
    st.session_state["_ho_so_editor_ver"] = ver + 1
    st.session_state.pop(editor_key, None)

def _sync_ho_so_comparison_editor_data():
    sync_ho_so_comparison_editor_callback()


DINH_TINH_KEYS = [
    "dinh_tinh",
    "dinh_tinh_a", "dinh_tinh_b", "dinh_tinh_c",
    "dinh_tinh_d", "dinh_tinh_e", "dinh_tinh_f"
]

MASTER_FILE = resolve_repo_path("criteria_master.json")
METHOD_FILE = resolve_repo_path("method_library.json")

# =====================================================================
# TIỆN ÍCH
# =====================================================================
def _load_master():
    def _on_err(msg: str):
        try:
            st.error(msg)
        except Exception:
            pass
    return _core_load_master(MASTER_FILE, on_error=_on_err)

MAX_HSNL_SLOTS = 50  # Số slot tối đa cho chỉ tiêu không có bảng

TEMPLATE_SUPPORTED_CRITERIA = {
    "cam_quan", "do_tan", "dinh_tinh", "dinh_tinh_a", "dinh_tinh_b", 
    "dinh_tinh_c", "dinh_tinh_d", "dinh_tinh_e", "dinh_tinh_f", 
    "cam_quan_dung_dich", "acid_kiem", "mat_khoi_luong_do_say", 
    "tro_sulfat", "can_sau_nung", "ham_luong_nuoc", "ty_trong", 
    "goc_quay_cuc_rieng", "chi_so_acid", "chi_so_iodine", "chi_so_peroxide", 
    "chi_so_hydroxyl", "chi_so_xa_phong_hoa", "chat_khong_xa_phong_hoa", 
    "chat_khong_tan_trong_nuoc", "chat_co_the_chiet_bang_ether", 
    "dinh_luong", "dinh_luong_hplc", "tap_chat_lien_quan"
}

def _criteria_has_table(ma_id, master_data):
    """Kiểm tra chỉ tiêu có bảng thiết kế sẵn (bang_di_kem) trong master không."""
    if ma_id not in master_data:
        return False
    return bool(master_data[ma_id].get("bang_di_kem", ""))


def _match_name_to_master_id(name, master_data):
    """Tìm Mã ID trong criteria_master.json khớp với tên chỉ tiêu AI quét được.
    Ủy quyền về core.processing.tcnl_ui_logic._match_name_to_master_id.
    """
    return _core_match_name_to_master_id(name, master_data)

def draw_progress(placeholder, percent, text_status):
    esc_percent = html.escape(str(percent), quote=True)
    esc_status = html.escape(str(text_status or ""), quote=True)
    markup = (
        f"<div style='font-weight: 600; font-size: 14px; color: var(--apple-text-main); margin-bottom: 5px;'>"
        f"Tiến trình: {esc_percent}%</div>"
        f"<div style='font-size: 13px; color: var(--apple-text-muted); margin-bottom: 8px;'>{esc_status}</div>"
        f"<div class='apple-progress-container'><div class='apple-progress-bar' style='width: {esc_percent}%;'></div></div>"
    )
    placeholder.markdown(markup, unsafe_allow_html=True)

def draw_node(placeholder, status, title, desc=""):
    icon = "🔄" if status == "running" else "✅" if status == "success" else "❌" if status == "error" else "⏸️"
    esc_status = html.escape(str(status or ""), quote=True)
    esc_title = html.escape(str(title or ""), quote=True)
    esc_desc = html.escape(str(desc or ""), quote=True)
    markup = (
        f"<div class='node-card {esc_status}'><div class='node-icon'>{icon}</div>"
        f"<div><div class='node-text-title'>{esc_title}</div>"
        f"<div class='node-text-desc'>{esc_desc}</div></div></div>"
    )
    placeholder.markdown(markup, unsafe_allow_html=True)

# =====================================================================
# PHASE 1: BẢNG TÍCH CHỌN CHỈ TIÊU (ĐỐI CHIẾU ĐA NGUỒN)
# =====================================================================
def render_ho_so_phase_1():
    """Hiển thị bảng chỉ tiêu AI đã quét để user tích chọn, gán SOP và sắp xếp (Bước 2a, 2ab, 2b)."""
    _ensure_ho_so_state()
    st.divider()
    
    # Khởi tạo subphase
    if "ho_so_chot_done" not in st.session_state:
        st.session_state.ho_so_chot_done = False
    if "ho_so_sop_done" not in st.session_state:
        st.session_state.ho_so_sop_done = False

    st.session_state.ho_so_scan_df = _ensure_row_ids(st.session_state.ho_so_scan_df)
    scan_df = st.session_state.ho_so_scan_df
    source_labels = st.session_state.get("ho_so_source_labels", ["Dược điển", "Tiêu chuẩn nguyên liệu", "COA", "MOA"])

    # Load SOP Library
    sop_library = load_sop_lib()

    # --- BƯỚC 2A: CHỐT CHỈ TIÊU & GIỚI HẠN ---
    if not st.session_state.ho_so_chot_done:
        st.markdown("<h3 style='color: #0071e3;'>📊 Bước 2a: Đối Chiếu, Đánh Giá & Chốt Giới Hạn</h3>", unsafe_allow_html=True)
        st.info("Hệ thống đã tự động đối chiếu ngữ nghĩa giữa các nguồn tài liệu. Bạn có thể sử dụng thanh công cụ chọn nhanh bên dưới hoặc xem đối chiếu trực tiếp văn bản gốc để đưa ra quyết định.")
        
        # ── 1. THỐNG KÊ MA TRẬN ĐÁNH GIÁ (Decision Summary Cards) ──
        if "Đánh giá & Khuyến nghị" in scan_df.columns:
            counts = scan_df["Đánh giá & Khuyến nghị"].value_counts()
            eq_cnt = sum(c for k, c in counts.items() if "Tương đương" in k)
            coa_stricter_cnt = sum(c for k, c in counts.items() if "COA nghiêm ngặt" in k)
            coa_looser_cnt = sum(c for k, c in counts.items() if "COA nới lỏng" in k)
            dd_only_cnt = sum(c for k, c in counts.items() if "Chỉ có Dược điển" in k)
            coa_only_cnt = sum(c for k, c in counts.items() if "Chỉ có COA" in k)
            
            st.markdown(f"""
            <div style='display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 15px;'>
                <div style='background: #e8f5e9; border: 1px solid #c8e6c9; border-radius: 8px; padding: 6px 12px; font-size: 13px; font-weight: 600; color: #2e7d32;'>
                    🟢 Tương đương: {eq_cnt}
                </div>
                <div style='background: #fff9c4; border: 1px solid #fff59d; border-radius: 8px; padding: 6px 12px; font-size: 13px; font-weight: 600; color: #f57f17;'>
                    🟡 COA nghiêm ngặt hơn: {coa_stricter_cnt}
                </div>
                <div style='background: #ffebee; border: 1px solid #ffcdd2; border-radius: 8px; padding: 6px 12px; font-size: 13px; font-weight: 600; color: #c62828;'>
                    🔴 COA nới lỏng hơn (Cảnh báo): {coa_looser_cnt}
                </div>
                <div style='background: #e3f2fd; border: 1px solid #bbdefb; border-radius: 8px; padding: 6px 12px; font-size: 13px; font-weight: 600; color: #1565c0;'>
                    🔵 Chỉ có Dược điển: {dd_only_cnt}
                </div>
                <div style='background: #f3e5f5; border: 1px solid #e1bee7; border-radius: 8px; padding: 6px 12px; font-size: 13px; font-weight: 600; color: #6a1b9a;'>
                    🟣 Chỉ có COA: {coa_only_cnt}
                </div>
            </div>
            """, unsafe_allow_html=True)
            
        # ── 2. THANH CÔNG CỤ CHỌN NHANH TOÀN BẢNG (Quick Action Buttons) ──
        quick_notice = st.session_state.pop("_ho_so_quick_notice", None)
        if quick_notice:
            n_kind, n_msg = quick_notice
            if n_kind == "success":
                st.success(n_msg)
            elif n_kind == "info":
                st.info(n_msg)
            elif n_kind == "warning":
                st.warning(n_msg)

        b_c1, b_c2, b_c3, b_c4 = st.columns([1, 1, 1, 1.2])
        with b_c1:
            st.button(
                "⚡ Nghiêm ngặt nhất",
                key="btn_ho_so_tightest",
                width="stretch",
                help="Tự động áp dụng giới hạn có khoảng hẹp hơn / mức tạp thấp hơn",
                on_click=_on_ho_so_apply_bulk_mode,
                args=("tightest",),
            )
        with b_c2:
            st.button(
                "📘 Theo Dược điển",
                key="btn_ho_so_all_dd",
                width="stretch",
                help="Áp dụng toàn bộ giới hạn theo quy định Dược điển",
                on_click=_on_ho_so_apply_bulk_mode,
                args=("dd",),
            )
        with b_c3:
            st.button(
                "📙 Theo COA",
                key="btn_ho_so_all_coa",
                width="stretch",
                help="Áp dụng toàn bộ giới hạn theo phiếu kiểm nghiệm COA",
                on_click=_on_ho_so_apply_bulk_mode,
                args=("coa",),
            )
        with b_c4:
            if st.button("🔍 AI Quét bù chỉ tiêu sót", key="btn_ho_so_ai_audit", width="stretch", help="AI sẽ rà soát lại toàn bộ tài liệu gốc theo từng dòng để phát hiện và bổ sung bất kỳ chỉ tiêu nào bị bỏ sót"):
                _sync_ho_so_comparison_editor_data()
                with st.spinner("🔍 AI đang kiểm toán lại toàn bộ tài liệu gốc để tìm các chỉ tiêu bị bỏ sót..."):
                    try:
                        _def_p2, _def_m2 = get_default_model_for_task("extraction", provider_preference=st.session_state.get("ho_so_p2"))
                        p2 = st.session_state.get("ho_so_p2") or _def_p2
                        m2 = st.session_state.get("ho_so_m2") or _def_m2
                        g_keys = st.session_state.get("google_api_keys", []) if p2 == "Google API" else None
                        o_keys = st.session_state.get("openai_api_keys", []) if p2 == "OpenAI" else None
                        bilingual = st.session_state.get("ho_so_bilingual", False)
                        files_by_source = st.session_state.get("ho_so_files_by_source", {})
                        
                        df_curr = _ensure_row_ids(st.session_state.ho_so_scan_df).copy()
                        existing_names = [str(x).strip() for x in df_curr["Tên Chỉ Tiêu"].tolist() if pd.notna(x)]
                        
                        new_items_found = []
                        for src_label, f_data in files_by_source.items():
                            if not f_data: continue
                            audit_prompt = f"""Bạn là Chuyên gia Kiểm toán QC Dược phẩm (Senior QC/QA Auditor).
NHIỆM VỤ: So sánh kỹ lưỡng từng dòng/từng hàng trong bảng kiểm nghiệm của tài liệu {src_label} với danh sách chỉ tiêu hiện tại để TÌM CÁC CHỈ TIÊU BỊ BỎ SÓT.

DANH SÁCH CHỈ TIÊU ĐANG CÓ ({len(existing_names)} chỉ tiêu):
{json.dumps(existing_names, ensure_ascii=False, indent=2)}

QUY TẮC:
1. Đọc lại toàn bộ tài liệu {src_label}.
2. Tìm kiếm các phép thử, chỉ tiêu riêng lẻ, dung môi tồn dư, tạp chất cụ thể, nitrosamine, cắn nung, kim loại... có trong tài liệu nhưng CHƯA CÓ trong danh sách trên.
3. Nếu phát hiện chỉ tiêu BỊ BỎ SÓT: trích xuất {{"ten_chi_tieu": "...", "gioi_han": "..."}} ({'Song ngữ Việt / Anh' if bilingual else 'Tiếng Việt chuẩn Dược điển'}).
4. Nếu KHÔNG bỏ sót, trả về: []

KẾT QUẢ: Trả về JSON Array:
[
  {{"ten_chi_tieu": "Tên chỉ tiêu bị sót", "gioi_han": "Giới hạn tương ứng"}}
]
"""
                            aud_res_text = call_ai_engine(
                                audit_prompt,
                                f"Kiểm toán tài liệu {src_label} tìm chỉ tiêu sót",
                                p2, m2, g_keys, o_keys, is_json=True, temperature=0.0, files=f_data,
                                task_tier="extraction",
                            )
                            if aud_res_text:
                                aud_list = safe_json_loads(aud_res_text, expected_type="list") or []
                                if isinstance(aud_list, list):
                                    for item in aud_list:
                                        if isinstance(item, dict) and item.get("ten_chi_tieu"):
                                            item["_source"] = src_label
                                            new_items_found.append(item)
                        
                        if new_items_found:
                            added_names = []
                            for it in new_items_found:
                                t_name = clean_translation_prefix(it.get("ten_chi_tieu", "")).strip()
                                t_limit = clean_translation_prefix(it.get("gioi_han", "")).strip()
                                src_lbl = it.get("_source", "COA")
                                
                                t_name_clean = t_name.split("/")[0].strip().lower()
                                # Bỏ qua các đặc tính Cảm quan (Trạng thái, Màu sắc, Appearance, Color) nếu Cảm quan đã có trong bảng
                                if any(cq_w in t_name_clean for cq_w in ["trạng thái", "màu sắc", "màu", "mùi", "appearance", "color", "colour", "state", "odour", "cảm quan", "tính chất", "characters"]):
                                    if any(any(cq_t in str(x).lower() for cq_t in ["cảm quan", "tính chất", "appearance", "characters"]) for x in df_curr["Tên Chỉ Tiêu"]):
                                        continue

                                # Bỏ qua định tính con nếu Định tính đã có
                                if any(dt_w in t_name_clean for dt_w in ["định tính", "identification", "dinh tinh"]):
                                    if any(any(dt_t in str(x).lower() for dt_t in ["định tính", "identification"]) for x in df_curr["Tên Chỉ Tiêu"]):
                                        continue

                                # Kiểm tra xem đã có trong bảng chưa
                                norm_t = _normalize_name(t_name)
                                if not any(_normalize_name(x) == norm_t for x in df_curr["Tên Chỉ Tiêu"]):
                                    new_row = {
                                        "_row_id": str(uuid.uuid4()),
                                        "STT": len(df_curr) + 1,
                                        "Tên Chỉ Tiêu": t_name,
                                        "✅ Chọn": True,
                                        "Giới hạn chốt": t_limit,
                                        "Đánh giá & Khuyến nghị": f"🟣 Chỉ có {src_lbl}" if src_lbl == "COA" else f"🔵 Chỉ có {src_lbl}",
                                        "_recommendation": f"Chỉ tiêu bổ sung sau kiểm toán từ {src_lbl}",
                                        "_tightest_limit": t_limit,
                                        "_status_code": "coa_only" if src_lbl == "COA" else "dd_only"
                                    }
                                    for s in source_labels:
                                        new_row[s] = t_limit if s == src_lbl else ""
                                    df_curr = pd.concat([df_curr, pd.DataFrame([new_row])], ignore_index=True)
                                    added_names.append(t_name)
                            
                            if added_names:
                                st.session_state.ho_so_scan_df = df_curr
                                st.session_state["_ho_so_editor_ver"] = st.session_state.get("_ho_so_editor_ver", 0) + 1
                                msg = f"🎉 AI đã rà soát và bổ sung thành công {len(added_names)} chỉ tiêu bị sót: {', '.join(added_names)}"
                                st.session_state["_ho_so_quick_notice"] = ("success", msg)
                                st.toast(f"🎉 Đã bổ sung {len(added_names)} chỉ tiêu!")
                                st.rerun()
                            else:
                                st.info("✅ AI đã kiểm tra toàn bộ tài liệu: Tất cả chỉ tiêu đều đã được bóc tách đầy đủ!")
                        else:
                            st.info("✅ AI đã kiểm tra toàn bộ tài liệu: Không phát hiện chỉ tiêu nào bị bỏ sót!")
                    except Exception as e_aud_ui:
                        st.error(f"⚠️ Lỗi kiểm toán: {str(e_aud_ui)}")

        st.markdown("<div style='margin-top: 15px;'></div>", unsafe_allow_html=True)

        # ── 2b. REVIEW-BY-EXCEPTION: BỘ LỌC 3 MÀU & NHẢY TỚI NGOẠI LỆ ──
        _exc_filter_options = [
            "Tất cả",
            "🔴 Ngoại lệ / Thiếu / COA nới lỏng",
            "🟡 Cần rà soát / Khác biệt",
            "🟢 Khớp chuẩn 100%",
        ]
        _exc_filter_map = {
            "🔴 Ngoại lệ / Thiếu / COA nới lỏng": "red",
            "🟡 Cần rà soát / Khác biệt": "yellow",
            "🟢 Khớp chuẩn 100%": "green",
        }
        _reviewed_list = list(st.session_state.get("ho_so_reviewed_row_ids") or [])
        _reviewed_set = set(str(x) for x in _reviewed_list)

        _row_buckets = {}
        _exception_rows = []
        for _idx in range(len(scan_df)):
            _r = scan_df.iloc[_idx]
            _rid = str(_r.get("_row_id", ""))
            _sc = str(_r.get("_status_code", "") or "")
            _eb = str(_r.get("Đánh giá & Khuyến nghị", "") or "")
            _bkt = classify_exception_bucket(_sc, _eb)
            _row_buckets[_idx] = _bkt
            if _bkt in ("red", "yellow"):
                _exception_rows.append((_idx, _rid, str(_r.get("Tên Chỉ Tiêu", "") or "")))

        _unresolved_rows = [it for it in _exception_rows if it[1] not in _reviewed_set]
        _c_filt, _c_jump = st.columns([3.0, 1.4])
        with _c_filt:
            _cur_filt = st.session_state.get("ho_so_exception_filter", "Tất cả")
            if _cur_filt not in _exc_filter_options:
                _cur_filt = "Tất cả"
                st.session_state["ho_so_exception_filter"] = _cur_filt
            selected_exc_filter = st.radio(
                "Bộ lọc Review-by-Exception (3 nhóm):",
                options=_exc_filter_options,
                horizontal=True,
                key="ho_so_exception_filter",
            )
        with _c_jump:
            st.caption(
                f"Ngoại lệ chưa rà soát: **{len(_unresolved_rows)}/{len(_exception_rows)}**"
            )
            if st.button(
                "⏭️ Nhảy tới ngoại lệ chưa xử lý tiếp theo",
                key="btn_ho_so_jump_next_exc",
                width="stretch",
                disabled=(len(_exception_rows) == 0),
            ):
                _pool = _unresolved_rows if _unresolved_rows else _exception_rows
                if _pool:
                    _cur_ptr = int(st.session_state.get("ho_so_exception_cursor", 0) or 0)
                    _picked_idx, _picked_rid, _picked_name = _pool[_cur_ptr % len(_pool)]
                    if _picked_rid and _picked_rid not in _reviewed_set:
                        _reviewed_list.append(_picked_rid)
                        st.session_state["ho_so_reviewed_row_ids"] = _reviewed_list
                    st.session_state["ho_so_exception_cursor"] = _cur_ptr + 1
                    st.session_state["ho_so_dual_inspector_selector"] = _picked_name
                    st.toast(f"⏭️ Đang soi ngoại lệ: {_picked_name}")
                    st.rerun()

        _target_bucket = _exc_filter_map.get(selected_exc_filter)
        _visible_indices = [
            _idx for _idx in range(len(scan_df))
            if _target_bucket is None or _row_buckets.get(_idx) == _target_bucket
        ]

        st.markdown("<div style='margin-top: 8px;'></div>", unsafe_allow_html=True)
        
        # ── 3. BẢNG SO SÁNH (HỖ TRỢ XUỐNG DÒNG ĐẦY ĐỦ & BẢNG LƯỚI) ──
        c_mode_hdr, c_mode_ctrl = st.columns([1.8, 2.2])
        with c_mode_hdr:
            st.markdown("<div style='font-size: 15px; font-weight: 700; color: var(--apple-text-main); padding-top: 6px;'>📑 Bảng Đối Chiếu & Chốt Hồ Sơ</div>", unsafe_allow_html=True)
        with c_mode_ctrl:
            tbl_view_mode = st.radio(
                "Chế độ hiển thị bảng:",
                options=["📑 Xuống dòng đầy đủ (Xem chi tiết 100%)", "📊 Bảng lưới gọn (Grid Editor)"],
                horizontal=True,
                key="ho_so_table_display_mode",
                label_visibility="collapsed"
            )

        st.markdown("<div style='margin-top: 10px;'></div>", unsafe_allow_html=True)

        if tbl_view_mode == "📑 Xuống dòng đầy đủ (Xem chi tiết 100%)":
            # Đồng bộ dữ liệu từ Grid sang Card View trước khi render
            _sync_ho_so_comparison_editor_data()
            
            # ── CHẾ ĐỘ XEM ĐẦY ĐỦ XUỐNG DÒNG (NATIVE SPACIOUS CARD VIEW) ──
            st.caption("💡 Chế độ xem chi tiết: Các ô nội dung tự động xuống dòng và mở rộng linh hoạt, giúp bạn đọc và chỉnh sửa dễ dàng toàn bộ phép thử (nhóm định tính, tạp chất, vi sinh...).")
            
            # Thanh công cụ & Nút Thêm Chỉ Tiêu Mới Nổi Bật
            c_tb_left, c_tb_right = st.columns([3, 1.5])
            with c_tb_left:
                st.markdown("<div style='font-size: 14px; font-weight: 700; color: #1e293b; padding-top: 6px;'>📋 Danh Sách Các Thẻ Chỉ Tiêu:</div>", unsafe_allow_html=True)
            with c_tb_right:
                show_add_card = st.toggle("➕ Thêm chỉ tiêu mới", value=False, key="ho_so_toggle_add_card")

            # Khung Thêm Chỉ Tiêu Mới Mở Rộng Rõ Ràng
            if show_add_card:
                with st.container(border=True):
                    st.markdown("<div style='font-size: 15px; font-weight: 700; color: #0284c7; margin-bottom: 8px;'>➕ NHẬP CHỈ TIÊU MỚI BỔ SUNG</div>", unsafe_allow_html=True)
                    st.caption("Nhập các chỉ tiêu kiểm nghiệm đặc thù (như Giới hạn nhiễm khuẩn, Độ mịn, Điểm chảy...). Chỉ tiêu sẽ lập tức được chèn vào danh sách.")
                    
                    c_add_name, c_add_chk = st.columns([3.5, 1.5])
                    with c_add_name:
                        new_add_name = st.text_input("Tên chỉ tiêu mới (* Bắt buộc):", key="ho_so_card_add_name_inp", placeholder="Ví dụ: Giới hạn nhiễm khuẩn, Độ mịn...")
                    with c_add_chk:
                        new_add_chk = st.checkbox("Đưa vào hồ sơ", value=True, key="ho_so_card_add_chk_inp")
                        
                    c_add_dd, c_add_coa = st.columns(2)
                    with c_add_dd:
                        new_add_dd = st.text_area("Quy định Dược điển (nếu có):", key="ho_so_card_add_dd_inp", placeholder="Nội dung Dược điển...")
                    with c_add_coa:
                        new_add_coa = st.text_area("Quy định COA NSX (nếu có):", key="ho_so_card_add_coa_inp", placeholder="Nội dung COA...")
                        
                    new_add_final = st.text_area("Giới hạn chốt cho Hồ sơ (* Bắt buộc):", key="ho_so_card_add_final_inp", placeholder="Nhập giới hạn chốt...")
                    
                    if st.button("💾 Lưu & Thêm Chỉ Tiêu Này Vào Danh Sách", type="primary", width="stretch", key="btn_ho_so_save_new_crit"):
                        if not new_add_name.strip():
                            st.error("⚠️ Vui lòng nhập tên chỉ tiêu trước khi lưu!")
                        else:
                            df_curr = _ensure_row_ids(st.session_state.ho_so_scan_df).copy()
                            next_stt = len(df_curr) + 1
                            new_row_dict = {
                                "_row_id": str(uuid.uuid4()),
                                "STT": next_stt,
                                "Tên Chỉ Tiêu": new_add_name.strip(),
                                "✅ Chọn": new_add_chk,
                                "Giới hạn chốt": new_add_final.strip() or new_add_name.strip(),
                                "Đánh giá & Khuyến nghị": "Nhập thủ công",
                                "Dược điển": new_add_dd.strip() or "Nhập thủ công",
                                "Tiêu chuẩn nguyên liệu": "Nhập thủ công",
                                "COA": new_add_coa.strip() or "Nhập thủ công",
                                "MOA": "Nhập thủ công",
                                "_recommendation": "Chỉ tiêu do người dùng bổ sung thủ công.",
                                "_tightest_limit": new_add_final.strip(),
                                "_status_code": "manual"
                            }
                            for src in source_labels:
                                if src not in new_row_dict:
                                    new_row_dict[src] = "Nhập thủ công"
                            
                            st.session_state.ho_so_scan_df = pd.concat([df_curr, pd.DataFrame([new_row_dict])], ignore_index=True)
                            st.session_state["_ho_so_editor_ver"] = st.session_state.get("_ho_so_editor_ver", 0) + 1
                            st.success(f"✅ Đã thêm thành công chỉ tiêu #{next_stt}. {new_add_name.strip()}!")
                            st.rerun()

            st.markdown("<div style='margin-top: 10px;'></div>", unsafe_allow_html=True)

            df_curr = _ensure_row_ids(st.session_state.ho_so_scan_df)
            st.session_state.ho_so_scan_df = df_curr

            # Xác định các nguồn tài liệu đang có trong scan_df
            active_sources = [s for s in source_labels if s in df_curr.columns]
            if not active_sources:
                active_sources = ["Dược điển", "COA"]

            if not _visible_indices:
                st.info("ℹ️ Không có chỉ tiêu nào khớp với bộ lọc ngoại lệ đang chọn.")

            for idx in _visible_indices:
                if idx >= len(df_curr):
                    continue
                row = df_curr.iloc[idx]
                row_id = str(row["_row_id"])
                stt = row.get("STT", idx + 1)
                ten_ct = row.get("Tên Chỉ Tiêu", "")
                eval_badge = row.get("Đánh giá & Khuyến nghị", "")
                is_checked = bool(row.get("✅ Chọn", True))
                final_val = str(row.get("Giới hạn chốt", "") or "").strip()

                esc_stt = html.escape(str(stt), quote=True)
                esc_ten_ct = html.escape(str(ten_ct), quote=True) if ten_ct else "— (Chưa đặt tên) —"
                esc_eval_badge = html.escape(str(eval_badge or ""), quote=True)

                # Card Container viền chuẩn Streamlit (Tuyệt đối không đè khung hay lộn xộn)
                with st.container(border=True):
                    # 1. HEADER CARD: TÊN CHỈ TIÊU & ĐÁNH GIÁ
                    c_hdr_title, c_hdr_badge = st.columns([3.2, 1.8])
                    with c_hdr_title:
                        st.markdown(f"<div style='font-size: 16px; font-weight: 700; color: #0f172a; padding: 2px 0;'>#{esc_stt}. {esc_ten_ct}</div>", unsafe_allow_html=True)
                    with c_hdr_badge:
                        st.markdown(f"<div style='text-align: right; font-size: 13px;'>{esc_eval_badge}</div>", unsafe_allow_html=True)
                    
                    st.markdown("<hr style='margin: 8px 0 14px 0; border: none; border-top: 1px solid #f1f5f9;'>", unsafe_allow_html=True)

                    # 2. TẦNG 1: SO SÁNH SONG SONG ĐA NGUỒN TÀI LIỆU
                    src_cols = st.columns(len(active_sources))
                    source_box_styles = {
                        "Dược điển": {"hdr": "📘 DƯỢC ĐIỂN", "hdr_c": "#0284c7", "bg": "#f0f9ff", "bdr": "#bae6fd", "txt": "#0369a1"},
                        "Tiêu chuẩn nguyên liệu": {"hdr": "📄 TIÊU CHUẨN NGUYÊN LIỆU", "hdr_c": "#4f46e5", "bg": "#eef2ff", "bdr": "#c7d2fe", "txt": "#3730a3"},
                        "COA": {"hdr": "📙 COA NHÀ SẢN XUẤT", "hdr_c": "#ea580c", "bg": "#fff7ed", "bdr": "#fed7aa", "txt": "#c2410c"},
                        "MOA": {"hdr": "📗 PHƯƠNG PHÁP THỬ (MOA)", "hdr_c": "#059669", "bg": "#ecfdf5", "bdr": "#a7f3d0", "txt": "#047857"}
                    }
                    
                    for s_idx, src_name in enumerate(active_sources):
                        with src_cols[s_idx]:
                            style = source_box_styles.get(src_name, {"hdr": f"📑 {src_name}", "hdr_c": "#475569", "bg": "#f8fafc", "bdr": "#cbd5e1", "txt": "#334155"})
                            val_src = str(row.get(src_name, "") or "").strip()
                            esc_hdr = html.escape(str(style['hdr']), quote=True)
                            esc_val_src = html.escape(str(val_src), quote=True)
                            esc_src_name = html.escape(str(src_name), quote=True)
                            st.markdown(f"<div style='font-size: 13px; font-weight: 700; color: {style['hdr_c']}; margin-bottom: 6px;'>{esc_hdr}</div>", unsafe_allow_html=True)
                            if val_src and val_src != "Nhập thủ công":
                                st.markdown(f"<div style='background: {style['bg']}; border: 1px solid {style['bdr']}; border-radius: 8px; padding: 12px 14px; font-size: 13.5px; color: {style['txt']}; white-space: pre-wrap; line-height: 1.6;'>{esc_val_src}</div>", unsafe_allow_html=True)
                            else:
                                st.markdown(f"<div style='background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 8px; padding: 12px 14px; font-size: 13px; color: #94a3b8;'>— Không có trên {esc_src_name} —</div>", unsafe_allow_html=True)

                    # 3. TẦNG 2: GIỚI HẠN CHỐT CHO HỒ SƠ KIỂM NGHIỆM
                    st.markdown("<div style='margin-top: 14px;'></div>", unsafe_allow_html=True)
                    c_hs_title, c_hs_chk = st.columns([3.2, 1.8])
                    with c_hs_title:
                        st.markdown("<div style='font-size: 13px; font-weight: 700; color: #16a34a; padding-top: 4px;'>🎯 GIỚI HẠN CHỐT (HỒ SƠ KIỂM NGHIỆM)</div>", unsafe_allow_html=True)
                    with c_hs_chk:
                        chk_key = f"chk_ho_so_card_{row_id}"
                        st.session_state.setdefault(chk_key, is_checked)
                        st.checkbox(
                            "Đưa vào hồ sơ",
                            key=chk_key,
                            on_change=_on_ho_so_card_chk_change,
                            args=(row_id,),
                        )

                    # Tính toán chiều cao ô nhập liệu
                    txt_key = f"txt_ho_so_final_{row_id}"
                    st.session_state.setdefault(txt_key, final_val)
                    current_txt_val = str(st.session_state.get(txt_key, final_val) or "")
                    num_lines = max(1, len(current_txt_val.split("\n")))
                    calc_height = min(220, max(75, num_lines * 24 + 20))

                    st.text_area(
                        f"Nội dung giới hạn chốt (#{stt}):",
                        height=calc_height,
                        key=txt_key,
                        on_change=_on_ho_so_card_txt_change,
                        args=(row_id,),
                        label_visibility="collapsed"
                    )
                    
                    # Nút bấm hành động nhanh đặt gọn gàng phía dưới ô nhập liệu
                    action_cols = st.columns(len(active_sources) + 2)
                    for s_idx, src_name in enumerate(active_sources):
                        val_src = str(row.get(src_name, "") or "").strip()
                        btn_label = f"📘 Áp dụng DĐ" if src_name == "Dược điển" else f"📄 Áp dụng TCNL" if src_name == "Tiêu chuẩn nguyên liệu" else f"📙 Áp dụng COA" if src_name == "COA" else f"📗 Áp dụng MOA"
                        with action_cols[s_idx]:
                            if val_src and val_src != "Nhập thủ công":
                                st.button(
                                    btn_label,
                                    key=f"btn_get_src_{src_name}_{row_id}",
                                    width="stretch",
                                    on_click=_on_ho_so_apply_single_limit,
                                    args=(row_id, val_src),
                                )
                                
                    with action_cols[-2]:
                        st.button(
                            "🗑️ Xóa",
                            key=f"btn_ho_so_del_card_{row_id}",
                            width="stretch",
                            help="Xóa chỉ tiêu này khỏi hồ sơ",
                            on_click=_on_ho_so_delete_card,
                            args=(row_id,),
                        )

                st.markdown("<div style='margin-bottom: 8px;'></div>", unsafe_allow_html=True)
        else:
            # ── CHẾ ĐỘ BẢNG LƯỚI GỌN (GRID EDITOR) ──
            col_config = {}
            col_config["STT"] = st.column_config.NumberColumn("STT", width="small", min_value=1, format="%d", disabled=True)
            col_config["Tên Chỉ Tiêu"] = st.column_config.TextColumn("Tên Chỉ Tiêu", width="large")
            for src in source_labels:
                col_config[src] = st.column_config.TextColumn(src, width="medium")
            if "Đánh giá & Khuyến nghị" in scan_df.columns:
                col_config["Đánh giá & Khuyến nghị"] = st.column_config.TextColumn("Đánh giá & Khuyến nghị", width="medium", disabled=True)
            col_config["✅ Chọn"] = st.column_config.CheckboxColumn("✅ Chọn", default=True)
            col_config["Giới hạn chốt"] = st.column_config.TextColumn("Giới hạn chốt", width="large")
            
            # Ẩn các cột nội bộ
            display_cols = [c for c in scan_df.columns if not c.startswith("_")]
            editor_ver = st.session_state.get("_ho_so_editor_ver", 0)
            if _target_bucket is None:
                st.session_state.pop("_ho_so_visible_indices", None)
                grid_df = scan_df[display_cols]
            else:
                st.session_state["_ho_so_visible_indices"] = _visible_indices
                grid_df = scan_df.iloc[_visible_indices][display_cols].reset_index(drop=True)

            st.data_editor(
                grid_df,
                column_config=col_config,
                disabled=source_labels + (["Đánh giá & Khuyến nghị"] if "Đánh giá & Khuyến nghị" in display_cols else []),
                num_rows="dynamic",
                hide_index=True,
                width="stretch",
                key=f"ho_so_comparison_editor_{editor_ver}",
                on_change=sync_ho_so_comparison_editor_callback,
            )
        
        # ── 4. BỘ XEM & SOI TÀI LIỆU SONG SONG (4 Nguồn + Ảnh PDF/Scan) ──
        st.markdown("<div style='margin-top: 20px;'></div>", unsafe_allow_html=True)
        with st.expander("🔍 **Bộ Soi & Đối Chiếu Văn Bản Gốc Song Song (Dược Điển / TCNL / COA / MOA)**", expanded=True):
            st.caption("Xem đối chiếu trực quan văn bản gốc hoặc ảnh trang PDF/Scan từ cả 4 nguồn tài liệu. Hệ thống tự động lọc bỏ thông tin rác và làm nổi bật đoạn quy định chỉ tiêu.")
            
            raw_docs_text = st.session_state.get("ho_so_raw_docs_text", {})
            raw_docs_images = st.session_state.get("ho_so_raw_docs_images", {})
            criteria_options = scan_df["Tên Chỉ Tiêu"].tolist()
            inspector_sources = [
                s for s in source_labels
                if s in raw_docs_text or s in raw_docs_images or s in scan_df.columns
            ]
            if not inspector_sources:
                inspector_sources = ["Dược điển", "COA"]
            
            if criteria_options:
                c_sel1, c_sel2 = st.columns([2.2, 1.8])
                with c_sel1:
                    cur_sel_insp = st.session_state.get("ho_so_dual_inspector_selector")
                    if cur_sel_insp not in criteria_options:
                        st.session_state["ho_so_dual_inspector_selector"] = criteria_options[0]
                    selected_inspect_name = st.selectbox(
                        "📌 Chọn chỉ tiêu cần soi:",
                        options=criteria_options,
                        key="ho_so_dual_inspector_selector"
                    )
                with c_sel2:
                    insp_view_mode = st.radio(
                        "Kiểu xem văn bản:",
                        options=["📑 Đoạn trích rút gọn", "📜 Toàn văn trang", "🖼️ Ảnh trang gốc (PDF/Scan)"],
                        horizontal=True,
                        key="ho_so_inspector_view_mode"
                    )

                c_src_l, c_src_r = st.columns(2)
                default_left = "Dược điển" if "Dược điển" in inspector_sources else inspector_sources[0]
                default_right = (
                    "COA" if "COA" in inspector_sources
                    else (inspector_sources[1] if len(inspector_sources) > 1 else inspector_sources[0])
                )
                with c_src_l:
                    if st.session_state.get("ho_so_insp_src_left") not in inspector_sources:
                        st.session_state["ho_so_insp_src_left"] = default_left
                    left_src = st.selectbox("Nguồn cột trái:", options=inspector_sources, key="ho_so_insp_src_left")
                with c_src_r:
                    if st.session_state.get("ho_so_insp_src_right") not in inspector_sources:
                        st.session_state["ho_so_insp_src_right"] = default_right
                    right_src = st.selectbox("Nguồn cột phải:", options=inspector_sources, key="ho_so_insp_src_right")
                
                # Tìm dòng chỉ tiêu tương ứng
                matched_rows = scan_df[scan_df["Tên Chỉ Tiêu"] == selected_inspect_name]
                if not matched_rows.empty:
                    target_row = matched_rows.iloc[0]
                    
                    keywords_to_highlight = []
                    name_parts = selected_inspect_name.replace("/", " ").replace("-", " ").replace("(", " ").replace(")", " ").split()
                    keywords_to_highlight.extend([p.strip() for p in name_parts if len(p.strip()) >= 3])
                    keywords_to_highlight.extend(["Assay", "Appearance", "Identification", "Alkalinity", "Acidity", "Loss on drying", "Aldehyde", "Lead", "Heavy metals", "Arsenic", "Mercury", "Solubility", "Water", "Chì", "Định lượng", "Tính chất", "Định tính", "Độ kiềm", "Mất khối lượng", "Sấy", "Aldehyd", "Kim loại nặng", "Procedure 1", "Procedure 2", "Definition"])

                    src_theme = {
                        "Dược điển": ("📘", "#e3f2fd", "#1565c0", "#bbdefb", "#1976d2"),
                        "Tiêu chuẩn nguyên liệu": ("📄", "#eef2ff", "#3730a3", "#c7d2fe", "#4f46e5"),
                        "COA": ("📙", "#fff3e0", "#e65100", "#ffe0b2", "#e65100"),
                        "MOA": ("📗", "#ecfdf5", "#047857", "#a7f3d0", "#059669"),
                    }

                    def _render_ho_so_inspector_col(col_obj, src_name: str, side_key: str):
                        icon_s, hdr_bg, hdr_fg, card_bdr, accent = src_theme.get(
                            src_name, ("📑", "#f1f5f9", "#334155", "#cbd5e1", "#475569")
                        )
                        esc_s = html.escape(str(src_name), quote=True)
                        with col_obj:
                            st.markdown(
                                f"<div style='background: {hdr_bg}; padding: 8px 12px; border-radius: 6px; "
                                f"font-weight: 700; color: {hdr_fg}; margin-bottom: 8px;'>{icon_s} {esc_s} (Văn bản gốc)</div>",
                                unsafe_allow_html=True,
                            )
                            src_limit = str(target_row.get(src_name, "") or "").strip()
                            if src_limit and src_limit != "—" and src_limit != "Nhập thủ công":
                                esc_insp_name = html.escape(str(selected_inspect_name), quote=True)
                                esc_src_limit = html.escape(str(src_limit), quote=True)
                                st.markdown(f"""
                                <div style='background: #ffffff; border: 1px solid {card_bdr}; border-left: 3px solid {accent}; border-radius: 6px; padding: 10px 12px; margin-bottom: 8px; font-size: 13px; line-height: 1.6;'>
                                    <div style='color: {accent}; font-weight: 600; font-size: 11px; margin-bottom: 4px;'>📑 Dữ Liệu Bóc Tách Từ {esc_s}</div>
                                    <div style='color: #1d1d1f;'>
                                        • <b>Chỉ tiêu:</b> {esc_insp_name}<br>
                                        • <b>Tiêu chuẩn (Specification):</b> <span style='color: {accent}; font-weight: 600;'>{esc_src_limit}</span>
                                    </div>
                                </div>
                                """, unsafe_allow_html=True)

                            if insp_view_mode == "🖼️ Ảnh trang gốc (PDF/Scan)":
                                src_imgs = raw_docs_images.get(src_name, [])
                                if src_imgs:
                                    if len(src_imgs) > 1:
                                        page_labels = [
                                            f"Trang {im.get('page', i + 1)} — {im.get('file_name', '')}"
                                            for i, im in enumerate(src_imgs)
                                        ]
                                        sel_lbl = st.selectbox(
                                            f"Chọn trang ({src_name}):",
                                            options=page_labels,
                                            key=f"ho_so_insp_img_{side_key}_{src_name}",
                                        )
                                        sel_idx = page_labels.index(sel_lbl)
                                    else:
                                        sel_idx = 0
                                    img_item = src_imgs[sel_idx]
                                    try:
                                        img_bytes = base64.b64decode(img_item.get("data", ""))
                                        st.image(
                                            img_bytes,
                                            caption=f"{src_name} — Trang {img_item.get('page', 1)} ({img_item.get('file_name', '')})",
                                            width="stretch",
                                        )
                                    except Exception as img_err:
                                        st.warning(f"Không thể hiển thị ảnh trang gốc: {img_err}")
                                else:
                                    st.info(f"ℹ️ Chưa có ảnh trang gốc cho {src_name} (chỉ tạo ảnh từ PDF hoặc file ảnh).")
                                return

                            src_pages = raw_docs_text.get(src_name, [])
                            if src_pages:
                                found_any = False
                                for page_info in src_pages:
                                    p_num = page_info.get("page", 1)
                                    p_txt = page_info.get("text", "")
                                    norm_p = _normalize_name(p_txt)
                                    if any(kw in norm_p for kw in [_normalize_name(k) for k in keywords_to_highlight if len(k) >= 3]) or len(src_pages) <= 2:
                                        found_any = True
                                        if insp_view_mode == "📑 Đoạn trích rút gọn":
                                            snippets = _extract_relevant_snippets(p_txt, keywords_to_highlight)
                                            for snip in snippets:
                                                highlighted_html = _highlight_keywords_in_text(snip, keywords_to_highlight)
                                                st.markdown(f"""
                                                <div style='background: #ffffff; border: 1px solid #e0e0e0; border-radius: 6px; padding: 10px; margin-bottom: 8px; font-family: monospace; font-size: 12px; line-height: 1.6;'>
                                                    <div style='color: {accent}; font-weight: 600; font-size: 11px; margin-bottom: 4px;'>📄 Trang {p_num} (Trích đoạn liên quan)</div>
                                                    <div style='color: #1d1d1f; white-space: pre-wrap;'>{highlighted_html}</div>
                                                </div>
                                                """, unsafe_allow_html=True)
                                        else:
                                            highlighted_html = _highlight_keywords_in_text(p_txt, keywords_to_highlight)
                                            st.markdown(f"""
                                            <div style='background: #ffffff; border: 1px solid #e0e0e0; border-radius: 6px; padding: 10px; margin-bottom: 8px; max-height: 320px; overflow-y: auto; font-family: monospace; font-size: 12px; line-height: 1.6; white-space: pre-wrap;'>
                                                <div style='color: {accent}; font-weight: 600; font-size: 11px; margin-bottom: 4px; border-bottom: 1px dashed #e0e0e0; padding-bottom: 2px;'>📄 Toàn văn Trang {p_num}</div>
{highlighted_html}
                                            </div>
                                            """, unsafe_allow_html=True)
                                if not found_any:
                                    st.info(f"ℹ️ Không tìm thấy đoạn văn bản trực tiếp trong {src_name}.")
                            else:
                                st.caption(f"Chưa có nội dung văn bản {src_name} để hiển thị.")

                    insp_col_left, insp_col_right = st.columns(2)
                    _render_ho_so_inspector_col(insp_col_left, left_src, "left")
                    _render_ho_so_inspector_col(insp_col_right, right_src, "right")
            else:
                st.caption("Chưa có danh sách chỉ tiêu để thực hiện đối chiếu văn bản.")

        st.markdown("<div style='margin-top: 15px;'></div>", unsafe_allow_html=True)
        
        # Nút quay lại Bước 1 (non-destructive) & chuyển sang bước gán SOP mẫu
        c_2a_back, c_2a_next = st.columns([1, 2.2])
        with c_2a_back:
            if st.button("⬅️ Quay lại Bước 1", key="btn_ho_so_back_to_step1", width="stretch", help="Quay lại Bước 1 mà không làm mất kết quả đã quét"):
                st.session_state.ho_so_phase = 0
                st.rerun()
        with c_2a_next:
            btn_confirm_chot = st.button("➡️ Xác Nhận Chốt & Chọn Phương Pháp Mẫu", type="primary", width="stretch")

        if btn_confirm_chot:
            if tbl_view_mode != "📑 Xuống dòng đầy đủ (Xem chi tiết 100%)":
                _sync_ho_so_comparison_editor_data()
            df_to_save = _ensure_row_ids(st.session_state.ho_so_scan_df).copy().reset_index(drop=True)

            for idx in range(len(df_to_save)):
                df_to_save.at[idx, "STT"] = idx + 1
                for src in source_labels:
                    if pd.isna(df_to_save.at[idx, src]) or df_to_save.at[idx, src] is None or df_to_save.at[idx, src] == "":
                        df_to_save.at[idx, src] = "Nhập thủ công"
            
            st.session_state.ho_so_scan_df = df_to_save
            
            # Lọc những chỉ tiêu được chốt
            checked_df = df_to_save[df_to_save["✅ Chọn"] == True].copy().reset_index(drop=True)
            if checked_df.empty:
                st.error("⚠️ Vui lòng tích chọn ít nhất 1 chỉ tiêu!")
                st.stop()
                
            # Đánh lại STT từ 1
            for idx in range(len(checked_df)):
                checked_df.at[idx, "STT"] = idx + 1
                
            # Xác định key cho từng chỉ tiêu (neo theo _row_id bền vững qua drag-drop)
            master_data = _load_master()
            used_master_ids = set()
            hsnl_keys = []
            
            for idx, row in checked_df.iterrows():
                ten = row["Tên Chỉ Tiêu"]
                row_id = str(row["_row_id"])
                ma_id, _ = _match_name_to_master_id(ten, master_data)
                if ma_id and ma_id in TEMPLATE_SUPPORTED_CRITERIA and ma_id not in used_master_ids:
                    used_master_ids.add(ma_id)
                    hsnl_keys.append(ma_id)
                else:
                    ukey = f"__unmapped_{row_id}"
                    hsnl_keys.append(ukey)
            
            checked_df["_hsnl_key"] = hsnl_keys
            st.session_state.ho_so_sorted_df = checked_df
            st.session_state.ho_so_chot_done = True
            st.session_state.ho_so_sop_done = False
            st.rerun()

    # --- BƯỚC 2AB: CHỌN PHƯƠNG PHÁP MẪU TỪ THƯ VIỆN SOP ---
    elif not st.session_state.ho_so_sop_done:
        st.markdown("<h3 style='color: #0071e3;'>📋 Bước 2ab: Chọn Phương Pháp Mẫu Từ Thư Viện SOP</h3>", unsafe_allow_html=True)
        st.info("Hệ thống sẽ đối chiếu và gợi ý sẵn phương pháp mẫu từ thư viện SOP cho các chỉ tiêu phù hợp. Bạn có thể thay đổi hoặc chọn [AI tự bóc tách phương pháp].")
        
        sorted_df = _ensure_row_ids(st.session_state.ho_so_sorted_df)
        st.session_state.ho_so_sorted_df = sorted_df
        
        if "ho_so_selected_sops" not in st.session_state:
            st.session_state.ho_so_selected_sops = {}
            
        sop_options = ["(AI tự bóc tách phương pháp)"] + list(sop_library.keys())
        def format_sop_option(op):
            if op == "(AI tự bóc tách phương pháp)":
                return op
            return f"{sop_library[op].get('ten_hien_thi', op)} ({op})"
            
        # Hiển thị từng chỉ tiêu kèm chọn lựa SOP mẫu (khóa theo _row_id)
        with st.container(border=True):
            for idx, row in sorted_df.iterrows():
                ten_ct = row["Tên Chỉ Tiêu"]
                row_id = str(row["_row_id"])
                if row_id not in st.session_state.ho_so_selected_sops:
                    if ten_ct in st.session_state.ho_so_selected_sops:
                        st.session_state.ho_so_selected_sops[row_id] = st.session_state.ho_so_selected_sops[ten_ct]
                    else:
                        auto_matched = _find_matched_sop(ten_ct, sop_library)
                        st.session_state.ho_so_selected_sops[row_id] = auto_matched if auto_matched else "(AI tự bóc tách phương pháp)"
                    
                current_sel = st.session_state.ho_so_selected_sops[row_id]
                if current_sel not in sop_options:
                    current_sel = "(AI tự bóc tách phương pháp)"
                    
                st.session_state.ho_so_selected_sops[row_id] = st.selectbox(
                    f"Chỉ tiêu {idx+1}: {ten_ct}",
                    options=sop_options,
                    index=sop_options.index(current_sel),
                    format_func=format_sop_option,
                    key=f"ho_so_sel_sop_{row_id}"
                )
        
        c_back, c_next = st.columns(2)
        with c_back:
            if st.button("⬅️ Quay lại Bước 2a: Chốt lại chỉ tiêu", width="stretch"):
                st.session_state.ho_so_chot_done = False
                st.rerun()
        with c_next:
            if st.button("➡️ Xác Nhận Phương Pháp & Tiếp Tục Sắp Xếp", type="primary", width="stretch"):
                for idx, row in sorted_df.iterrows():
                    row_id = str(row["_row_id"])
                    st.session_state.ho_so_selected_sops[row_id] = st.session_state[f"ho_so_sel_sop_{row_id}"]
                st.session_state.ho_so_sop_done = True
                st.rerun()

    # --- BƯỚC 2B: SẮP XẾP THỨ TỰ CHỈ TIÊU ĐÃ CHỌN ---
    else:
        st.markdown("<h3 style='color: #0071e3;'>🔄 Bước 2b: Sắp Xếp Thứ Tự Chỉ Tiêu Đã Chọn</h3>", unsafe_allow_html=True)
        st.info("Kéo thả danh sách dưới đây để thay đổi thứ tự hiển thị của chỉ tiêu khi xuất file Word.")
        
        sorted_df = st.session_state.ho_so_sorted_df
        criteria_names = sorted_df["Tên Chỉ Tiêu"].tolist()
        
        # Gọi component kéo thả
        new_order = _drag_drop_reorder(items=criteria_names, key="ho_so_dnd_reorder", default=criteria_names)
        
        # Nếu có sự thay đổi thứ tự từ kéo thả
        if new_order and new_order != criteria_names:
            valid_new_order = [name for name in new_order if name in criteria_names]
            for name in criteria_names:
                if name not in valid_new_order:
                    valid_new_order.append(name)
            
            name_to_index = {name: idx for idx, name in enumerate(valid_new_order)}
            sorted_df["_sort_order"] = sorted_df["Tên Chỉ Tiêu"].map(name_to_index)
            sorted_df = sorted_df.sort_values(by="_sort_order").drop(columns=["_sort_order"]).reset_index(drop=True)
            for idx in range(len(sorted_df)):
                sorted_df.at[idx, "STT"] = idx + 1
            st.session_state.ho_so_sorted_df = sorted_df
            st.rerun()
            
        # Hiển thị bảng xem trước thứ tự (read-only)
        st.markdown("##### 👁️ Bảng xem trước thứ tự chỉ tiêu:")
        preview_df = sorted_df[["STT", "Tên Chỉ Tiêu", "Giới hạn chốt"]].copy()
        st.dataframe(preview_df, width="stretch", hide_index=True)
        
        c_back, c_next = st.columns(2)
        with c_back:
            if st.button("⬅️ Quay lại Bước 2ab: Chọn lại phương pháp mẫu", width="stretch"):
                st.session_state.ho_so_sop_done = False
                st.rerun()
                
        with c_next:
            if st.button("🚀 Bước 2: Chốt & Bóc Tách Chi Tiết", type="primary", width="stretch"):
                # Thu thập chỉ tiêu đã sắp xếp
                sorted_df = _ensure_row_ids(sorted_df)
                selected = []
                for _, row in sorted_df.iterrows():
                    selected.append({
                        "_row_id": str(row["_row_id"]),
                        "_hsnl_key": str(row.get("_hsnl_key", "") or ""),
                        "ten": row["Tên Chỉ Tiêu"],
                        "duoc_dien": row.get("Dược điển", ""),
                        "tcnl": row.get("Tiêu chuẩn nguyên liệu", ""),
                        "coa": row.get("COA", ""),
                        "moa": row.get("MOA", ""),
                        "gioi_han_chot": row.get("Giới hạn chốt", "")
                    })
                
                # --- Map tên chỉ tiêu → Mã ID từ criteria_master.json ---
                master_data = _load_master()
                ai_extraction_prompts = {k: v["lenh_ai_trich_xuat"] for k, v in master_data.items()}
                dictionary_rules = "\n".join([f"    - {v['tu_dien_dich']}" for k, v in master_data.items() if v.get("tu_dien_dich", "").strip()])

                # Tất cả chỉ tiêu có trong master_data đều đưa vào mapped_criteria để giữ nguyên tag cũ
                mapped_criteria = {}   # {ma_id: lenh_ai_trich_xuat} — chỉ tiêu có trong master
                hsnl_criteria = {}     
                unmapped = []          # [{ten, ...}] — chỉ tiêu không khớp master (sẽ dùng tag hsnl)
                used_master_ids = set()
                key_to_row_id = {}     # {ma_id_or_hk: row_id}

                for item_idx, item in enumerate(selected):
                    row_id = item.get("_row_id", "")
                    ma_id, _ = _match_name_to_master_id(item["ten"], master_data)
                    if ma_id and ma_id in TEMPLATE_SUPPORTED_CRITERIA and ma_id not in used_master_ids:
                        used_master_ids.add(ma_id)
                        mapped_criteria[ma_id] = ai_extraction_prompts.get(ma_id, "")
                        if row_id:
                            key_to_row_id[ma_id] = row_id
                        item["_hsnl_key"] = ma_id
                        
                        # Nếu khớp với định tính chung, tự động kích hoạt các chỉ tiêu định tính con A-F
                        if ma_id == "dinh_tinh":
                            for sub_k in ["dinh_tinh_a", "dinh_tinh_b", "dinh_tinh_c", "dinh_tinh_d", "dinh_tinh_e", "dinh_tinh_f"]:
                                if sub_k not in used_master_ids:
                                    used_master_ids.add(sub_k)
                                    mapped_criteria[sub_k] = ai_extraction_prompts.get(sub_k, "")
                                    if row_id:
                                        key_to_row_id[sub_k] = row_id
                    else:
                        unmapped.append(item)

                # Gán unmapped vào hsnl (khóa theo _row_id để giữ nguyên thứ tự drag-drop)
                hsnl_unmapped = {}  # {"__unmapped_<row_id>": {...}}
                other_slot = 1
                for item in unmapped:
                    row_id = item.get("_row_id", "")
                    ukey = f"__unmapped_{row_id}" if row_id else f"__unmapped_{other_slot}"
                    while ukey in hsnl_unmapped:
                        other_slot += 1
                        ukey = f"__unmapped_{row_id}_{other_slot}"
                    item["_hsnl_key"] = ukey
                    if row_id:
                        key_to_row_id[ukey] = row_id
                    limit_val = item.get("gioi_han_chot", "")
                    hsnl_unmapped[ukey] = {
                        "prompt": f"Tìm và bóc tách chỉ tiêu '{item['ten']}' (Giới hạn: {limit_val})",
                        "ten_nguyen_ban": item["ten"],
                        "_row_id": row_id,
                    }
                    other_slot += 1

                # Cập nhật _hsnl_key đồng nhất trên sorted_df
                sorted_df = sorted_df.copy()
                sorted_df["_hsnl_key"] = [it["_hsnl_key"] for it in selected]
                st.session_state.ho_so_sorted_df = sorted_df
                st.session_state.ho_so_key_to_row_id = key_to_row_id

                # Gộp hết vào một dict để gửi AI bóc tách (mapped_criteria + hsnl_criteria)
                all_criteria_for_ai = {**mapped_criteria, **hsnl_criteria}
                # Với unmapped, thêm vào all_criteria_for_ai dưới dạng key thế
                for ukey, uval in hsnl_unmapped.items():
                    all_criteria_for_ai[ukey] = uval["prompt"]

                st.session_state.ho_so_selected_criteria = selected
                st.session_state.ho_so_mapped_criteria = mapped_criteria
                st.session_state.ho_so_hsnl_criteria = hsnl_criteria
                st.session_state.ho_so_hsnl_unmapped = hsnl_unmapped
                st.session_state.ho_so_dictionary_rules = dictionary_rules
                st.session_state.ho_so_master_data = master_data

                # --- Bắt đầu bóc tách ---
                ph_node = st.empty()
                draw_node(ph_node, "running", "Node 2: Bóc tách chuyên sâu (Deep RAG)", f"AI đang bóc tách {len(all_criteria_for_ai)} chỉ tiêu...")        

                try:
                    c_size = st.session_state.get("ho_so_chunk_size", 5)
                    m_workers = st.session_state.get("ho_so_max_workers", 3)

                    uploaded_files = st.session_state.ho_so_uploaded_files
                    extra_docs = st.session_state.ho_so_extra_docs
                    p3 = st.session_state.ho_so_p3
                    m3 = st.session_state.ho_so_m3

                    # Sử dụng kiến trúc v2 (song song theo nguồn) nếu có files đã encode sẵn
                    files_by_source = st.session_state.get("ho_so_files_by_source", {})
                    extra_files_data = st.session_state.get("ho_so_extra_files_data", [])

                    from core.key_manager import get_active_keys
                    active_keys_3 = get_active_keys(p3, m3)
                    g_keys_3 = active_keys_3 if p3 == "Google API" else None
                    o_keys_3 = active_keys_3 if p3 == "OpenAI" else None

                    if files_by_source:
                        # Kiến trúc v2: Song song theo nguồn tài liệu (~3-5x nhanh hơn)
                        draw_node(ph_node, "running", "Node 2: Bóc tách chuyên sâu (Song song theo nguồn)",
                                  f"AI đang bóc tách {len(all_criteria_for_ai)} chỉ tiêu từ {len(files_by_source)} nguồn song song...")
                        raw_deep = node_phase_2_deep_extract_v2(
                            files_by_source,
                            extra_files_data,
                            all_criteria_for_ai,
                            dictionary_rules,
                            p3, m3, g_keys_3, o_keys_3,
                            bilingual=st.session_state.get("ho_so_bilingual", True),
                            chunk_size=c_size,
                            max_workers=m_workers
                        )
                    else:
                        # Fallback kiến trúc cũ nếu không có files đã encode sẵn
                        raw_deep = node_phase_2_deep_extract(
                            uploaded_files,
                            extra_docs if extra_docs else [],
                            all_criteria_for_ai,
                            dictionary_rules,
                            p3, m3, g_keys_3, o_keys_3,
                            chunk_size=c_size,
                            max_workers=m_workers,
                            bilingual=st.session_state.get("ho_so_bilingual", True)
                        )

                    # Phân tách kết quả: chỉ tiêu có bảng (mapped_criteria) vào json_data
                    ho_so_sources = {}
                    json_data = {}
                    hsnl_raw_data = {}  # {ma_id_or_ukey: {ten, yeu_cau, gioi_han, chot, sources...}}

                    from core.doc_processor import extract_sop_text_from_value

                    for k, v in raw_deep.items():
                        if isinstance(v, str):
                            v_stripped = v.strip()
                            if v_stripped.startswith("{") and v_stripped.endswith("}"):
                                try:
                                    import json
                                    v = json.loads(v_stripped)
                                except Exception:
                                    try:
                                        import ast
                                        v = ast.literal_eval(v_stripped)
                                    except Exception:
                                        pass
                        
                        v_dict = v if isinstance(v, dict) else {}
                        
                        # Clean each field
                        ten = v_dict.get("ten", "")
                        if isinstance(ten, dict):
                            ten = extract_sop_text_from_value(ten)
                        ten = str(ten).strip()
                        
                        yeu_cau = v_dict.get("yeu_cau", "")
                        if isinstance(yeu_cau, dict):
                            yeu_cau = extract_sop_text_from_value(yeu_cau)
                        yeu_cau = str(yeu_cau).strip()
                        
                        gioi_han = v_dict.get("gioi_han", "")
                        if isinstance(gioi_han, dict):
                            gioi_han = extract_sop_text_from_value(gioi_han)
                        gioi_han = str(gioi_han).strip()
                        
                        duoc_dien = extract_sop_text_from_value(v_dict.get("duoc_dien", ""))
                        tieu_chuan = extract_sop_text_from_value(v_dict.get("tieu_chuan", ""))
                        coa = extract_sop_text_from_value(v_dict.get("coa", ""))
                        moa = extract_sop_text_from_value(v_dict.get("moa", ""))
                        phu_luc = extract_sop_text_from_value(v_dict.get("phu_luc", ""))
                        
                        chot = v_dict.get("chot", "")
                        if isinstance(chot, (dict, list)) or (isinstance(chot, str) and (chot.strip().startswith("{") or chot.strip().startswith("["))):
                            chot = extract_sop_text_from_value(chot)
                        
                        if not chot:
                            chot = extract_sop_text_from_value(v)
                            
                        # If still empty, use priority order
                        if not chot or chot in ["XOA_HANG", "XOA_DONG"]:
                            for val in [phu_luc, tieu_chuan, duoc_dien, coa, moa]:
                                if val and val.strip():
                                    chot = val.strip()
                                    break
                                    
                        # Default fallback
                        if not chot:
                            chot = "XOA_HANG"

                        if k in mapped_criteria:
                            ho_so_sources[k] = {
                                "duoc_dien": duoc_dien,
                                "tieu_chuan": tieu_chuan,
                                "coa": coa,
                                "moa": moa,
                                "phu_luc": phu_luc
                            }
                            json_data[k] = chot
                        else:
                            hsnl_raw_data[k] = {
                                "_row_id": key_to_row_id.get(k, hsnl_unmapped.get(k, {}).get("_row_id", "")),
                                "ten": master_data[k].get("ten_hien_thi", ten or k) if k in master_data else ten,
                                "yeu_cau": yeu_cau,
                                "gioi_han": gioi_han,
                                "chot": chot,
                                "duoc_dien": duoc_dien,
                                "tieu_chuan": tieu_chuan,
                                "coa": coa,
                                "moa": moa,
                                "phu_luc": phu_luc
                            }
                            if k in hsnl_unmapped:
                                if not ten:
                                    hsnl_raw_data[k]["ten"] = hsnl_unmapped[k]["ten_nguyen_ban"]

                    # Xử lý giá trị rỗng → XOA_HANG cho chỉ tiêu có bảng
                    for k in mapped_criteria.keys():
                        val = str(json_data.get(k, "")).strip().upper()
                        if not val or val in ["NONE", "NULL", "KHÔNG", "KHÔNG CÓ", "{}"]:
                            if k == "dinh_tinh":
                                # Nếu có định tính con hoạt động, đặt thành rỗng để giữ dòng Định tính trong Word
                                sub_keys = ["dinh_tinh_a", "dinh_tinh_b", "dinh_tinh_c", "dinh_tinh_d", "dinh_tinh_e", "dinh_tinh_f"]
                                is_sub_active = any(sk in mapped_criteria for sk in sub_keys)
                                json_data[k] = "" if is_sub_active else "XOA_DONG"
                            else:
                                json_data[k] = "XOA_HANG"

                    # Gán XOA_HANG cho tất cả master ID không được chọn
                    for ma_id in master_data.keys():
                        if ma_id not in mapped_criteria and ma_id not in hsnl_criteria:
                            json_data.setdefault(ma_id, "XOA_HANG")

                    # Xóa các slot chi_tieu_khac_ cũ
                    for i in range(1, 16):
                        tkey = f"ten_chi_tieu_khac_{i}"
                        ckey = f"chi_tieu_khac_{i}"
                        json_data.setdefault(tkey, "XOA_HANG")
                        json_data.setdefault(ckey, "XOA_HANG")

                    # Xóa các slot hsnl chưa dùng (N+1 → MAX_HSNL_SLOTS)
                    used_hsnl_count = len(hsnl_raw_data)
                    for i in range(used_hsnl_count + 1, MAX_HSNL_SLOTS + 1):
                        json_data.setdefault(f"hsnl_ct_{i}", "XOA_HANG")
                        json_data.setdefault(f"hsnl_yc_{i}", "XOA_HANG")
                        json_data.setdefault(f"hsnl_pp_{i}", "XOA_HANG")
                        json_data.setdefault(f"hsnl_gh_{i}", "XOA_HANG")

                    draw_node(ph_node, "success", "Node 2: Bóc tách hoàn tất", f"Đã xử lý {len(all_criteria_for_ai)} chỉ tiêu.")

                    # Đồng bộ hóa ho_so_hsnl_order dựa trên thứ tự người dùng đã kéo thả sắp xếp
                    ordered_hsnl_keys = []
                    for _, row in sorted_df.iterrows():
                        hk = row.get("_hsnl_key", "")
                        if hk and hk not in mapped_criteria and hk in hsnl_raw_data and hk not in ordered_hsnl_keys:
                            ordered_hsnl_keys.append(hk)
                    for hk in hsnl_raw_data.keys():
                        if hk not in ordered_hsnl_keys:
                            ordered_hsnl_keys.append(hk)
                    st.session_state.ho_so_hsnl_order = ordered_hsnl_keys

                    st.session_state.ho_so_sources = ho_so_sources
                    st.session_state.ho_so_extracted_json = json_data
                    st.session_state.ho_so_run_ai_criteria = mapped_criteria
                    st.session_state.ho_so_hsnl_raw_data = hsnl_raw_data
                    st.session_state.ho_so_phase = 2
                    st.session_state["_ho_so_flash_notice"] = "✅ Bước 2 hoàn tất: Đã bóc tách chi tiết hồ sơ kiểm nghiệm!"
                    st.toast("✅ Đã bóc tách xong chỉ tiêu!")
                    st.rerun()

                except Exception as e:
                    draw_node(ph_node, "error", "Node 2: Lỗi bóc tách", str(e))
                    st.error(f"❌ Lỗi bóc tách: {traceback.format_exc()}")
                    st.stop()


# =====================================================================
# PHASE 2: BẢN NHÁP + CHỈNH SỬA
# =====================================================================
def render_ho_so_phase_2():
    _ensure_ho_so_state()
    sop_library = load_sop_lib()
    master_data = st.session_state.ho_so_master_data
    st.divider()
    st.markdown("<h3 style='color: #0071e3;'>📝 Bước 3: Bản Nháp Hồ Sơ Kiểm Nghiệm</h3>", unsafe_allow_html=True)
    st.info("Kiểm tra và chỉnh sửa nội dung bên dưới. Chọn nguồn cách làm bằng cách bấm nút tương ứng để sao chép vào ô chốt, sau đó chỉnh sửa trực tiếp.")

    with st.expander("⚙️ Đổi mô hình AI xử lý / dịch cho Bước 3 (Tùy chọn)", expanded=False):
        _mc_p2 = load_model_config()
        _provs_p2 = list(_mc_p2.keys())
        if _provs_p2:
            def _on_draft_model_override():
                _np = st.session_state.get("ho_so_draft_p3")
                _nm = st.session_state.get("ho_so_draft_m3")
                _opts = _mc_p2.get(_np, [])
                if _opts and _nm not in _opts:
                    _, _dm = get_default_model_for_task("fast", provider_preference=_np)
                    _nm = _dm if _dm in _opts else _opts[0]
                    st.session_state["ho_so_draft_m3"] = _nm
                st.session_state["ho_so_p3"] = _np
                st.session_state["ho_so_m3"] = _nm
                st.session_state["ho_so_sel_p3"] = _np
                st.session_state["ho_so_sel_m3"] = _nm
                st.session_state["_ho_so_manual_p3_override"] = True

            _cur_p3 = st.session_state.get("ho_so_p3") or st.session_state.get("ho_so_sel_p3")
            if _cur_p3 not in _provs_p2:
                _cur_p3 = _provs_p2[0]
            if not st.session_state.get("_ho_so_manual_p3_override", False) or st.session_state.get("ho_so_draft_p3") not in _provs_p2:
                st.session_state["ho_so_draft_p3"] = _cur_p3
            _d_c1, _d_c2 = st.columns(2)
            _sel_dp = _d_c1.selectbox(
                "Provider Bước 3",
                _provs_p2,
                key="ho_so_draft_p3",
                on_change=_on_draft_model_override,
            )
            _d_opts = _mc_p2.get(_sel_dp, ["(Chưa có mô hình)"])
            _cur_m3 = st.session_state.get("ho_so_m3") or st.session_state.get("ho_so_sel_m3")
            if _d_opts and (
                not st.session_state.get("_ho_so_manual_p3_override", False)
                or st.session_state.get("ho_so_draft_m3") not in _d_opts
            ):
                st.session_state["ho_so_draft_m3"] = _cur_m3 if _cur_m3 in _d_opts else _d_opts[0]
            _d_c2.selectbox(
                "Model Bước 3",
                _d_opts,
                key="ho_so_draft_m3",
                on_change=_on_draft_model_override,
            )

    # Thông tin hành chính tóm tắt (lấy động trực tiếp từ widgets của Bước 1)
    with st.container(border=True):
        st.markdown("##### ℹ️ Thông tin hành chính:")
        c1, c2, c3, c4 = st.columns(4)
        c1.markdown(f"**Đơn vị:** {st.session_state.get('ho_so_don_vi', '')}")
        c2.markdown(f"**Tên nguyên liệu:** {st.session_state.get('ho_so_ten_nl', '')}")
        c3.markdown(f"**Mã hàng (BFO):** {st.session_state.get('ho_so_bfo_input', '')}")
        c4.markdown(f"**Lô sản xuất:** {st.session_state.get('ho_so_lo_sx', '')}")

    extracted_json = st.session_state.ho_so_extracted_json
    run_ai_criteria = st.session_state.ho_so_run_ai_criteria
    
    # Tự động khôi phục và giữ lại định tính lớn nếu có định tính con hoạt động (sửa lỗi cũ)
    sub_dinh_tinh_keys = ["dinh_tinh_a", "dinh_tinh_b", "dinh_tinh_c", "dinh_tinh_d", "dinh_tinh_e", "dinh_tinh_f"]
    is_any_sub_active = any(
        sub_k in extracted_json and extracted_json[sub_k] not in ["XOA_HANG", "XOA_DONG"]
        for sub_k in sub_dinh_tinh_keys
    )
    if is_any_sub_active:
        if "dinh_tinh" not in run_ai_criteria:
            new_run_ai = {}
            inserted = False
            for rk, rv in run_ai_criteria.items():
                if rk in sub_dinh_tinh_keys and not inserted:
                    new_run_ai["dinh_tinh"] = ""
                    inserted = True
                new_run_ai[rk] = rv
            if not inserted:
                new_run_ai["dinh_tinh"] = ""
            st.session_state.ho_so_run_ai_criteria = new_run_ai
            run_ai_criteria = new_run_ai
        
        extracted_json["dinh_tinh"] = ""

    # (Debug log đã được xóa để không phụ thuộc vào đường dẫn cứng)

    sources = st.session_state.get("ho_so_sources", {})
    hsnl_raw_data = st.session_state.get("ho_so_hsnl_raw_data", {})
    hsnl_criteria = st.session_state.get("ho_so_hsnl_criteria", {})
    hsnl_unmapped = st.session_state.get("ho_so_hsnl_unmapped", {})
    
    # Lấy thứ tự chỉ tiêu hsnl đã lưu hoặc khởi tạo từ keys
    all_hsnl_keys = st.session_state.get("ho_so_hsnl_order")
    if not all_hsnl_keys:
        all_hsnl_keys = list(hsnl_raw_data.keys())
        st.session_state.ho_so_hsnl_order = all_hsnl_keys


    # Hiển thị tiêu đề và nút dịch song ngữ toàn bộ
    _bilingual_mode = st.session_state.get("ho_so_bilingual", True)
    _btn_label = "🤖 Dịch song ngữ toàn bộ" if _bilingual_mode else "🤖 Dịch sang Tiếng Việt"
    _btn_help = (
        "Dịch tự động tất cả các tên chỉ tiêu và nội dung phương pháp chưa có song ngữ sang Việt - Anh"
        if _bilingual_mode else
        "Dịch tự động tất cả nội dung sang Tiếng Việt thuần túy (không song ngữ)"
    )

    c_hdr_col, c_trans_col = st.columns([2, 1])
    with c_hdr_col:
        st.markdown("#### 📋 Các chỉ tiêu đã bóc tách:")
    with c_trans_col:
        if st.button(_btn_label, type="secondary", width="stretch", help=_btn_help):
            _def_p3, _def_m3 = get_default_model_for_task("fast", provider_preference=st.session_state.get("ho_so_p3"))
            p3 = st.session_state.get("ho_so_p3") or _def_p3
            m3 = st.session_state.get("ho_so_m3") or _def_m3
            _do_bilingual = st.session_state.get("ho_so_bilingual", True)

            # Chọn hàm dịch phù hợp
            def _translate(txt, ctx_type):
                if _do_bilingual:
                    return translate_text_to_bilingual(txt, p3, m3, ctx_type)
                else:
                    return translate_text_to_vietnamese_only(txt, p3, m3, ctx_type)

            progress_bar = st.progress(0.0)
            status_text = st.empty()
            translated_count = 0

            def needs_translation(txt):
                if not txt or not txt.strip():
                    return False
                # Nếu bilingual mode: kiểm tra đã có " / " chưa
                # Nếu Vietnamese mode: luôn cần dịch nếu có ký tự Latin nhiều
                if _do_bilingual:
                    temp_txt = txt
                    for unit in ["cfu/g", "mg/kg", "ug/g", "ug/mL", "dm2/g", "ml/g", "m3/g"]:
                        temp_txt = temp_txt.replace(unit, "")
                    return " / " not in temp_txt
                else:
                    # Cần dịch nếu text chứa nhiều từ tiếng Anh (có chứa " / " hoặc nhiều ký tự ASCII)
                    import re as _re
                    latin_words = _re.findall(r'\b[A-Za-z]{3,}\b', txt)
                    return len(latin_words) > 2

            valid_keys = [key_item for key_item in list(run_ai_criteria.keys()) if key_item in extracted_json and extracted_json[key_item] not in ["XOA_HANG", "XOA_DONG"]]
            # Thêm các chỉ tiêu hsnl vào danh sách dịch
            valid_hsnl_keys = [k for k in all_hsnl_keys if hsnl_raw_data.get(k, {}).get("chot", "") not in ["", "XOA_HANG"]]
            total_items = len(valid_keys) + len(valid_hsnl_keys)
            
            for idx, k_item in enumerate(valid_keys):
                label_name = master_data.get(k_item, {}).get("ten_hien_thi", k_item)
                if k_item.startswith("chi_tieu_khac_"):
                    name_key = k_item.replace("chi_tieu_khac_", "ten_chi_tieu_khac_")
                    alt_name = extracted_json.get(name_key, "")
                    if alt_name and alt_name not in ["XOA_HANG", ""]:
                        label_name = alt_name
                
                status_text.markdown(f"⏳ **Đang dịch chỉ tiêu {idx+1}/{total_items}:** `{label_name}`...")
                
                # 1. Dịch tên chỉ tiêu nếu là chi_tieu_khac_N
                if k_item.startswith("chi_tieu_khac_"):
                    name_key = k_item.replace("chi_tieu_khac_", "ten_chi_tieu_khac_")
                    current_name = st.session_state.get(f"edit_crit_name_{k_item}", extracted_json.get(name_key, "")).strip()
                    if needs_translation(current_name):
                        new_name = _translate(current_name, "criteria")
                        st.session_state[f"edit_crit_name_{k_item}"] = new_name
                        extracted_json[name_key] = new_name
                        translated_count += 1

                # 2. Dịch phương pháp (SOP)
                current_pp = st.session_state.get(f"edit_crit_{k_item}", "").strip()
                if needs_translation(current_pp):
                    new_pp = _translate(current_pp, "sop")
                    st.session_state[f"edit_crit_{k_item}"] = new_pp
                    translated_count += 1

                progress_bar.progress((idx + 1) / total_items)

            # Dịch các chỉ tiêu hsnl
            for h_idx, hk in enumerate(valid_hsnl_keys):
                ten_hsnl = st.session_state.get(f"edit_hsnl_ct_{hk}", hsnl_raw_data.get(hk, {}).get("ten", "")).strip()
                status_text.markdown(f"⏳ **Đang dịch chỉ tiêu hsnl {h_idx+1}/{len(valid_hsnl_keys)}:** `{ten_hsnl}`...")

                # Dịch tên chỉ tiêu hsnl
                if needs_translation(ten_hsnl):
                    new_ten = _translate(ten_hsnl, "criteria")
                    st.session_state[f"edit_hsnl_ct_{hk}"] = new_ten
                    translated_count += 1

                # Dịch yêu cầu
                yc_hsnl = st.session_state.get(f"edit_hsnl_yc_{hk}", hsnl_raw_data.get(hk, {}).get("yeu_cau", "")).strip()
                if needs_translation(yc_hsnl):
                    new_yc = _translate(yc_hsnl, "criteria")
                    st.session_state[f"edit_hsnl_yc_{hk}"] = new_yc
                    translated_count += 1

                # Dịch phương pháp hsnl
                pp_hsnl = st.session_state.get(f"edit_hsnl_pp_{hk}", hsnl_raw_data.get(hk, {}).get("chot", "")).strip()
                if needs_translation(pp_hsnl):
                    new_pp = _translate(pp_hsnl, "sop")
                    st.session_state[f"edit_hsnl_pp_{hk}"] = new_pp
                    translated_count += 1

                progress_bar.progress((len(valid_keys) + h_idx + 1) / total_items)

            _success_msg = (
                f"✅ Đã dịch song ngữ thành công! Đã dịch {translated_count} phần."
                if _do_bilingual else
                f"✅ Đã dịch sang Tiếng Việt thành công! Đã dịch {translated_count} phần."
            )
            status_text.success(_success_msg)
            progress_bar.empty()
            st.session_state["_ho_so_flash_notice"] = _success_msg
            st.toast(_success_msg)
            st.rerun()

    display_order = list(run_ai_criteria.keys())
    display_idx = 0

    for k in display_order:
        if k in extracted_json and extracted_json[k] not in ["XOA_HANG", "XOA_DONG"]:
            label = master_data.get(k, {}).get("ten_hien_thi", k)
            if k == "dinh_tinh":
                label = "Định tính"

            # Với chi_tieu_khac_N, lấy tên thực tế AI đã phát hiện
            if k.startswith("chi_tieu_khac_"):
                name_key = k.replace("chi_tieu_khac_", "ten_chi_tieu_khac_")
                alt_name = extracted_json.get(name_key, "")
                if alt_name and alt_name not in ["XOA_HANG", ""]:
                    label = alt_name

            val_sources = sources.get(k, {"duoc_dien": "", "tieu_chuan": "", "coa": "", "moa": "", "phu_luc": ""})
            duoc_dien_val = val_sources.get("duoc_dien", "").strip()
            tieu_chuan_val = val_sources.get("tieu_chuan", "").strip()
            coa_val = val_sources.get("coa", "").strip()
            moa_val = val_sources.get("moa", "").strip()
            ph_luc_val = val_sources.get("phu_luc", "").strip()

            # Các chỉ tiêu được lấy từ phụ lục chỉ tiêu chuyển sang màu đỏ và có ghi chú
            is_from_phu_luc = bool(ph_luc_val)
            header_color = "#ff3b30" if is_from_phu_luc else "#0071e3"
            note_suffix = " <span style='font-size: 13px; font-weight: normal; color: #ff3b30;'>(Có tài liệu trong Phụ lục chỉ tiêu)</span>" if is_from_phu_luc else ""

            is_sub_dinh_tinh = k in ["dinh_tinh_a", "dinh_tinh_b", "dinh_tinh_c", "dinh_tinh_d", "dinh_tinh_e", "dinh_tinh_f"]
            
            if is_sub_dinh_tinh:
                item_container = st.container(border=True)
            else:
                item_container = st.container()

            with item_container:
                esc_label = html.escape(str(label), quote=True)
                if not is_sub_dinh_tinh:
                    display_idx += 1
                    st.markdown(f"<div style='margin-top: 25px; margin-bottom: 10px; font-weight: 600; font-size: 16px; color: {header_color};'>🔹 {display_idx}. {esc_label}{note_suffix}</div>", unsafe_allow_html=True)
                else:
                    st.markdown(f"<div style='margin-top: 5px; margin-bottom: 10px; font-weight: 600; font-size: 15px; color: #2c3e50;'>🔸 {esc_label}{note_suffix}</div>", unsafe_allow_html=True)

                if k == "dinh_tinh":
                    # Đặt thành rỗng để giữ dòng Định tính trong Word
                    st.session_state[f"edit_crit_dinh_tinh"] = ""

                if k != "dinh_tinh":
                    # Hiển thị tên cho chỉ tiêu khác
                    if k.startswith("chi_tieu_khac_"):
                        name_key = k.replace("chi_tieu_khac_", "ten_chi_tieu_khac_")
                        st.text_input(
                            label=f"📝 Tên chỉ tiêu ({k})",
                            value=extracted_json.get(name_key, ""),
                            key=f"edit_crit_name_{k}"
                        )

                    # Khởi tạo giá trị trong session state cho trường chốt nếu chưa có
                    if f"edit_crit_{k}" not in st.session_state:
                        criteria_name = master_data.get(k, {}).get("ten_hien_thi", k)
                        if k.startswith("chi_tieu_khac_"):
                            name_key = k.replace("chi_tieu_khac_", "ten_chi_tieu_khac_")
                            alt_name = extracted_json.get(name_key, "")
                            if alt_name and alt_name not in ["XOA_HANG", ""]:
                                criteria_name = alt_name
                        
                        # Sử dụng SOP đã chọn trước ở Bước 2ab nếu có (ưu tiên tra theo _row_id)
                        selected_sops = st.session_state.get("ho_so_selected_sops", {})
                        mapped_row_id = st.session_state.get("ho_so_key_to_row_id", {}).get(k, "")
                        if mapped_row_id and mapped_row_id in selected_sops:
                            sop_choice = selected_sops[mapped_row_id]
                        else:
                            sop_choice = selected_sops.get(criteria_name, "(AI tự bóc tách phương pháp)")
                        if sop_choice != "(AI tự bóc tách phương pháp)" and sop_choice in sop_library:
                            lib_sop = sop_library[sop_choice].get("noi_dung_sop", "")
                            if not st.session_state.get("ho_so_bilingual", True):
                                lib_sop = clean_bilingual_slashes_to_vietnamese(lib_sop)
                            st.session_state[f"edit_crit_{k}"] = lib_sop
                        else:
                            st.session_state[f"edit_crit_{k}"] = extracted_json[k]

                    # Hiển thị các nguồn bóc tách có dữ liệu kèm nút chọn
                    source_cols = st.columns(2)
                    col_idx = 0

                    # helper to render source block
                    def render_source_block(title, val, btn_label, col, key_prefix):
                        if val:
                            with col:
                                c_hdr, c_btn = st.columns([2.5, 1.5])
                                c_hdr.markdown(f"**{title}**")
                                if c_btn.button(btn_label, key=f"{key_prefix}_{k}_{display_idx}", width="stretch"):
                                    st.session_state[f"edit_crit_{k}"] = val
                                    st.rerun()
                                st.text_area(
                                    label=title,
                                    value=val,
                                    height=120,
                                    disabled=True,
                                    label_visibility="collapsed",
                                    key=f"show_area_{key_prefix}_{k}"
                                )

                    # Dược điển
                    if duoc_dien_val:
                        render_source_block("📖 Cách làm ở Dược điển", duoc_dien_val, "📋 Sử dụng", source_cols[col_idx % 2], "dd")
                        col_idx += 1

                    # Tiêu chuẩn nguyên liệu
                    if tieu_chuan_val:
                        render_source_block("📄 Cách làm ở Tiêu chuẩn nguyên liệu", tieu_chuan_val, "📋 Sử dụng", source_cols[col_idx % 2], "tc")
                        col_idx += 1

                    # COA
                    if coa_val:
                        render_source_block("📙 Cách làm ở COA", coa_val, "📋 Sử dụng", source_cols[col_idx % 2], "coa")
                        col_idx += 1

                    # MOA
                    if moa_val:
                        render_source_block("📗 Cách làm ở MOA", moa_val, "📋 Sử dụng", source_cols[col_idx % 2], "moa")
                        col_idx += 1

                    # Phụ lục chỉ tiêu
                    if ph_luc_val:
                        render_source_block("📙 Cách làm ở Phụ lục chỉ tiêu", ph_luc_val, "📋 Sử dụng", source_cols[col_idx % 2], "pl")
                        col_idx += 1

                    # Ô nhập liệu Chốt cuối cùng
                    st.text_area(
                        label="✍️ Cách làm chốt cuối cùng (Có thể chỉnh sửa)",
                        key=f"edit_crit_{k}",
                        height=150
                    )

                    # Chọn phương pháp mẫu thay thế (SOP Library)
                    if sop_library:
                        sop_options = ["-- Chọn phương pháp mẫu thay thế (SOP Library) --"] + list(sop_library.keys())
                        def format_sop_option(op):
                            if op == "-- Chọn phương pháp mẫu thay thế (SOP Library) --":
                                return op
                            return f"{sop_library[op].get('ten_hien_thi', op)} ({op})"
                        
                        selected_sop_id = st.selectbox(
                            label="💡 Thay thế nhanh bằng phương pháp mẫu từ thư viện SOP",
                            options=sop_options,
                            index=0,
                            format_func=format_sop_option,
                            key=f"change_sop_select_{k}_{display_idx}",
                            on_change=on_sop_change_mapped,
                            args=(k, display_idx)
                        )

    if display_idx == 0:
        st.warning("Không có chỉ tiêu nào được bóc tách. Vui lòng quay lại và thử lại.")

    # ========== HIỂN THỊ CHỆ TIÊU HSNL (KHÔNG CÓ BẢNG) ==========
    if all_hsnl_keys:
        st.divider()
        st.markdown("<h4 style='color: #6c3483;'>📄 Các chỉ tiêu không có bảng (sử dụng tag hsnl)</h4>", unsafe_allow_html=True)
        st.info("Đây là các chỉ tiêu không có bảng thiết kế sẵn. Hệ thống sẽ tự động đánh số và điền vào tag hsnl_ct_N, hsnl_yc_N, hsnl_pp_N, hsnl_gh_N theo thứ tự dưới đây.")
        
        for h_idx, hk in enumerate(all_hsnl_keys):
            h_data = hsnl_raw_data.get(hk, {})
            h_chot = h_data.get("chot", "")
            
            if h_chot in ["XOA_HANG", ""]:
                continue
            
            h_slot = h_idx + 1  # số thứ tự N cho tag hsnl
            h_ten = h_data.get("ten", hk)
            h_yeu_cau = h_data.get("yeu_cau", "")
            h_gioi_han = h_data.get("gioi_han", "")
            
            # Label hiển thị
            if hk in hsnl_criteria:
                h_label = master_data.get(hk, {}).get("ten_hien_thi", h_ten or hk)
            else:
                h_label = h_ten or hk
            
            # Nguồn bóc tách
            h_duoc_dien = h_data.get("duoc_dien", "")
            h_tieu_chuan = h_data.get("tieu_chuan", "")
            h_coa = h_data.get("coa", "")
            h_moa = h_data.get("moa", "")
            h_ph_luc = h_data.get("phu_luc", "")
            is_from_phu_luc_h = bool(h_ph_luc)
            h_header_color = "#ff3b30" if is_from_phu_luc_h else "#6c3483"
            
            esc_h_label = html.escape(str(h_label), quote=True)
            st.markdown(f"<div style='margin-top: 25px; margin-bottom: 10px; font-weight: 600; font-size: 16px; color: {h_header_color};'>➡️ hsnl_{h_slot}: {esc_h_label}</div>", unsafe_allow_html=True)
            
            # 4 trường nhập liệu
            col_hsnl_1, col_hsnl_2 = st.columns(2)
            with col_hsnl_1:
                if f"edit_hsnl_ct_{hk}" not in st.session_state:
                    st.session_state[f"edit_hsnl_ct_{hk}"] = h_ten
                st.text_input(
                    label=f"🏷️ Tên chỉ tiêu (hsnl_ct_{h_slot})",
                    key=f"edit_hsnl_ct_{hk}"
                )
                
                if f"edit_hsnl_yc_{hk}" not in st.session_state:
                    st.session_state[f"edit_hsnl_yc_{hk}"] = h_yeu_cau
                st.text_area(
                    label=f"📝 Yêu cầu/Giới hạn (hsnl_yc_{h_slot})",
                    key=f"edit_hsnl_yc_{hk}",
                    height=80
                )
                
                if f"edit_hsnl_gh_{hk}" not in st.session_state:
                    st.session_state[f"edit_hsnl_gh_{hk}"] = h_gioi_han
                st.text_input(
                    label=f"🔢 Giới hạn số (hsnl_gh_{h_slot})",
                    key=f"edit_hsnl_gh_{hk}"
                )
            
            with col_hsnl_2:
                # Hiển thị nguồn bóc tách
                h_source_cols = st.columns(2)
                h_col_idx = 0

                def render_hsnl_source(title, val, col, key_prefix_h):
                    if val:
                        with col:
                            c_hdr_h, c_btn_h = st.columns([2, 1.5])
                            c_hdr_h.markdown(f"**{title}**")
                            if c_btn_h.button("📋 Sử dụng", key=f"{key_prefix_h}_{hk}", width="stretch"):
                                st.session_state[f"edit_hsnl_pp_{hk}"] = val
                                st.rerun()
                            st.text_area(
                                label=title,
                                value=val,
                                height=80,
                                disabled=True,
                                label_visibility="collapsed",
                                key=f"show_h_{key_prefix_h}_{hk}"
                            )

                if h_duoc_dien: render_hsnl_source("📖 Dược điển", h_duoc_dien, h_source_cols[h_col_idx % 2], "hdd"); h_col_idx += 1
                if h_tieu_chuan: render_hsnl_source("📄 Tiêu chuẩn", h_tieu_chuan, h_source_cols[h_col_idx % 2], "htc"); h_col_idx += 1
                if h_coa: render_hsnl_source("📙 COA", h_coa, h_source_cols[h_col_idx % 2], "hcoa"); h_col_idx += 1
                if h_moa: render_hsnl_source("📗 MOA", h_moa, h_source_cols[h_col_idx % 2], "hmoa"); h_col_idx += 1
                if h_ph_luc: render_hsnl_source("📙 Phụ lục", h_ph_luc, h_source_cols[h_col_idx % 2], "hpl"); h_col_idx += 1
            
            # Ô phương pháp chốt
            if f"edit_hsnl_pp_{hk}" not in st.session_state:
                # Sử dụng SOP đã chọn trước ở Bước 2ab nếu có (ưu tiên tra theo _row_id)
                selected_sops = st.session_state.get("ho_so_selected_sops", {})
                h_row_id = h_data.get("_row_id") or st.session_state.get("ho_so_key_to_row_id", {}).get(hk, "")
                if h_row_id and h_row_id in selected_sops:
                    sop_choice = selected_sops[h_row_id]
                else:
                    sop_choice = selected_sops.get(h_label, "(AI tự bóc tách phương pháp)")
                if sop_choice != "(AI tự bóc tách phương pháp)" and sop_choice in sop_library:
                    lib_sop = sop_library[sop_choice].get("noi_dung_sop", h_chot)
                    if not st.session_state.get("ho_so_bilingual", True):
                        lib_sop = clean_bilingual_slashes_to_vietnamese(lib_sop)
                    st.session_state[f"edit_hsnl_pp_{hk}"] = lib_sop
                else:
                    st.session_state[f"edit_hsnl_pp_{hk}"] = h_chot
            st.text_area(
                label=f"✍️ Phương pháp/Cách làm chốt (hsnl_pp_{h_slot})",
                key=f"edit_hsnl_pp_{hk}",
                height=150
            )
            
            # Chọn phương pháp mẫu (SOP Library)
            if sop_library:
                h_sop_opts = ["-- Chọn phương pháp mẫu (SOP Library) --"] + list(sop_library.keys())
                def format_h_sop(op):
                    if op == "-- Chọn phương pháp mẫu (SOP Library) --": return op
                    return f"{sop_library[op].get('ten_hien_thi', op)} ({op})"
                sel_h_sop = st.selectbox(
                    label=f"💡 Thay thế nhanh bằng phương pháp mẫu (hsnl_{h_slot})",
                    options=h_sop_opts, index=0,
                    format_func=format_h_sop,
                    key=f"hsnl_sop_select_{hk}",
                    on_change=on_sop_change_hsnl,
                    args=(hk,)
                )

    st.divider()
    c_p2_back, c_p2_next = st.columns([1, 2.2])
    with c_p2_back:
        if st.button("⬅️ Quay lại Bước 2b (Sắp xếp chỉ tiêu)", key="btn_ho_so_back_to_step2b", width="stretch", help="Quay lại sắp xếp / chọn SOP mà không xóa bản nháp"):
            st.session_state.ho_so_phase = 1
            st.session_state.ho_so_chot_done = True
            st.session_state.ho_so_sop_done = True
            st.rerun()
    with c_p2_next:
        btn_export_word = st.button("🚀 Bước 3: Xác Nhận & Xuất File Word", type="primary", width="stretch")
    if btn_export_word:
        ph_node = st.empty()
        draw_node(ph_node, "running", "Node 3: Kết xuất Word", "Đang nạp dữ liệu vào template...")

        try:
            # Thu thập thông tin hành chính động từ các widgets của Phase 0
            admin_data = {
                "don_vi": st.session_state.get("ho_so_don_vi", ""),
                "ten_thuong_mai": st.session_state.get("ho_so_ten_nl", ""),
                "lo_sx": st.session_state.get("ho_so_lo_sx", ""),
                "tieu_chuan": st.session_state.get("ho_so_tieu_chuan", ""),
                "ma_hang": st.session_state.get("ho_so_bfo_input", ""),
                "nha_san_xuat": st.session_state.get("ho_so_nha_sx", ""),
                "ngay_sx": st.session_state.get("ho_so_ngay_sx", ""),
                "han_dung": st.session_state.get("ho_so_han_dung", ""),
                "noi_lay_mau": st.session_state.get("ho_so_noi_lay_mau", ""),
                "ngay_lay_mau": st.session_state.get("ho_so_ngay_lay_mau", ""),
                "so_bm": st.session_state.get("ho_so_so_bm", ""),
                "ngay_bh": st.session_state.get("ho_so_ngay_bh", ""),
                "ngay_kt": ""
            }
            st.session_state.ho_so_admin_data = admin_data

            # Thu thập dữ liệu đã chỉnh sửa - chỉ tiêu CÓ bảng
            final_json = extracted_json.copy()
            for k in run_ai_criteria.keys():
                if k in final_json and final_json[k] not in ["XOA_HANG", "XOA_DONG"]:
                    final_json[k] = st.session_state.get(f"edit_crit_{k}", final_json[k])
                    if k.startswith("chi_tieu_khac_"):
                        name_key = k.replace("chi_tieu_khac_", "ten_chi_tieu_khac_")
                        final_json[name_key] = st.session_state.get(f"edit_crit_name_{k}", final_json.get(name_key, ""))

            # Thu thập dữ liệu hsnl (chỉ tiêu KHÔNG có bảng)
            hsnl_slot = 0
            used_hsnl_slot_max = 0
            for hk in all_hsnl_keys:
                h_data = hsnl_raw_data.get(hk, {})
                h_chot = h_data.get("chot", "")
                if h_chot in ["XOA_HANG", ""]:
                    continue
                hsnl_slot += 1
                used_hsnl_slot_max = hsnl_slot
                ten_raw = st.session_state.get(f"edit_hsnl_ct_{hk}", h_data.get("ten", ""))
                yc_raw = st.session_state.get(f"edit_hsnl_yc_{hk}", h_data.get("yeu_cau", ""))
                gh_raw = st.session_state.get(f"edit_hsnl_gh_{hk}", h_data.get("gioi_han", ""))
                pp_raw = st.session_state.get(f"edit_hsnl_pp_{hk}", h_chot)
                
                # Format cột 1: In đậm STT + Tên chỉ tiêu, xuống dòng là Giới hạn
                final_json[f"hsnl_ct_{hsnl_slot}"] = f"<b>{hsnl_slot}. {ten_raw}</b>"
                final_json[f"hsnl_gh_{hsnl_slot}"] = gh_raw
                final_json[f"hsnl_yc_{hsnl_slot}"] = yc_raw
                
                # Format cột 2: Phương pháp thử + chốt dòng Kết quả:
                if pp_raw and not pp_raw.strip().endswith("Kết quả:") and not pp_raw.strip().endswith("Kết quả"):
                    final_json[f"hsnl_pp_{hsnl_slot}"] = f"{pp_raw}\n<b>Kết quả:</b>"
                else:
                    final_json[f"hsnl_pp_{hsnl_slot}"] = pp_raw
            
            # Gán XOA_HANG cho các slot hsnl chưa dùng
            for i in range(used_hsnl_slot_max + 1, MAX_HSNL_SLOTS + 1):
                final_json[f"hsnl_ct_{i}"] = "XOA_HANG"
                final_json[f"hsnl_yc_{i}"] = "XOA_HANG"
                final_json[f"hsnl_pp_{i}"] = "XOA_HANG"
                final_json[f"hsnl_gh_{i}"] = "XOA_HANG"

            # --- ÁNH XẠ CÁC KEY SANG PLACEHOLDER THỰC TẾ TRONG WORD TEMPLATE ---
            KEY_MAPPINGS = {
                "cam_quan": "tinh_chat",               # Cảm quan → placeholder tinh_chat
                "cam_quan_dung_dich": "do_trong_mau_sac",  # Cảm quan dung dịch → do_trong_mau_sac
            }
            for src_key, dest_key in KEY_MAPPINGS.items():
                if src_key in final_json:
                    val = final_json[src_key]
                    if val not in ["XOA_HANG", "XOA_DONG", ""]:
                        final_json[dest_key] = val
                    elif dest_key not in final_json:
                        final_json[dest_key] = val

            # --- TỰ ĐỘNG PHÂN BIỆT ĐỊNH LƯỢNG HPLC VS ĐỊNH LƯỢNG CHUẨN ĐỘ ---
            def is_hplc_text(text):
                if not text or str(text).strip() in ["XOA_HANG", "XOA_DONG", ""]:
                    return False
                t_clean = str(text).lower()
                hplc_indicators = [
                    "hplc", "sắc ký", "sắc ký lỏng", "chromatograph", "cột sắc ký",
                    "cột silica", "pha động", "detector", "đầu dò", "thời gian lưu",
                    "diện tích pic", "tốc độ dòng", "thể tích tiêm", "tiêm dung dịch",
                    "buồng tiêm", "bơm mẫu", "gradient", "nhiệt độ cột", "quang phổ hấp thụ uv ở bước sóng"
                ]
                return any(kw in t_clean for kw in hplc_indicators)

            dl_raw_val = ""
            if "dinh_luong_hplc" in final_json and final_json["dinh_luong_hplc"] not in ["XOA_HANG", "XOA_DONG", ""]:
                dl_raw_val = final_json["dinh_luong_hplc"]
            elif "dinh_luong" in final_json and final_json["dinh_luong"] not in ["XOA_HANG", "XOA_DONG", ""]:
                dl_raw_val = final_json["dinh_luong"]

            if dl_raw_val:
                if is_hplc_text(dl_raw_val):
                    final_json["dinh_luong_hplc"] = dl_raw_val
                    final_json["dinh_luong"] = "XOA_HANG"
                    final_json["bang_dinh_luong"] = "XOA_HANG"
                else:
                    final_json["dinh_luong"] = dl_raw_val
                    final_json["dinh_luong_hplc"] = "XOA_HANG"
                    final_json["bang_dinh_luong_hplc"] = "XOA_HANG"
                    final_json["gioi_han"] = "XOA_HANG"

            # --- XỬ LÝ BẢNG LỒNG ĐỊNH TÍNH (nested table trong row 3) ---
            _DT_SUBS = ["dinh_tinh_a", "dinh_tinh_b", "dinh_tinh_c",
                        "dinh_tinh_d", "dinh_tinh_e", "dinh_tinh_f"]
            _dt_main_val = str(final_json.get("dinh_tinh", "XOA_HANG")).strip().upper()
            _dt_main_active = _dt_main_val not in ["XOA_HANG", "XOA_DONG"]

            final_json["bang_dinh_tinh"] = ""

            _DT_LABELS = ["A", "B", "C", "D", "E", "F"]
            for _idx, _sub_k in enumerate(_DT_SUBS):
                _sub_raw = final_json.get(_sub_k, "")
                _sub_str = str(_sub_raw).strip()
                _sub_upper = _sub_str.upper()
                if _sub_upper in ["", "XOA_HANG", "XOA_DONG"] or not _sub_str:
                    final_json[_sub_k] = "DT_XOA"
                else:
                    _lbl = _DT_LABELS[_idx]
                    _prefixes_to_check = [
                        f"{_lbl}.", f"{_lbl} .", f"{_lbl}:",
                        f"Định tính {_lbl}", f"dinh tinh {_lbl.lower()}",
                    ]
                    _already_labeled = any(
                        _sub_str.startswith(p) or _sub_str.startswith(p.lower())
                        for p in _prefixes_to_check
                    )
                    if not _already_labeled:
                        _formatted_dt = f"<b>{_lbl}.</b> {_sub_str}"
                    else:
                        _formatted_dt = _sub_str
                    
                    final_json[_sub_k] = _formatted_dt

            # --- XỬ LÝ CÁC THAM SỐ ĐIỀU KIỆN SẮC KÝ HPLC (CÔ LẬP NAMESPACE dl_ / tc1_ / tc2_ / tc3_) ---
            _HPLC_PARAM_NAMES = (
                "cot", "detector", "toc_do_dong",
                "nhiet_do_cot", "nhiet_do_buong_tiem", "the_tich_tiem",
                "thoi_gian_chay",
            )
            HPLC_CONDITION_PARAMS = [
                "gioi_han", *_HPLC_PARAM_NAMES, "chuan_doi_chieu",
                "thich_hop_he_thong_1", "thich_hop_he_thong_2",
                "thich_hop_he_thong_3", "thich_hop_he_thong_4",
                "cot_2", "detector_2", "toc_do_dong_2", "nhiet_do_cot_2", "nhiet_do_buong_tiem_2", "the_tich_tiem_2", "thoi_gian_chay_2",
                "cot_3", "detector_3", "toc_do_dong_3", "nhiet_do_cot_3", "nhiet_do_buong_tiem_3", "the_tich_tiem_3", "thoi_gian_chay_3",
            ]
            hplc_val = str(final_json.get("dinh_luong_hplc", "XOA_HANG")).strip().upper()
            is_hplc_val_active = bool(hplc_val and hplc_val not in ["XOA_HANG", "XOA_DONG"])

            # Thu thập danh sách các phép thử tạp chất HPLC riêng biệt
            tc_list = []
            if "tap_chat_lien_quan" in final_json and str(final_json["tap_chat_lien_quan"]).strip() not in ["XOA_HANG", "XOA_DONG", ""]:
                tc_list.append(final_json["tap_chat_lien_quan"])
            if "tap_chat_hplc" in final_json and str(final_json["tap_chat_hplc"]).strip() not in ["XOA_HANG", "XOA_DONG", ""]:
                if final_json["tap_chat_hplc"] not in tc_list:
                    tc_list.append(final_json["tap_chat_hplc"])

            is_tc_active = len(tc_list) > 0
            is_hplc_active = is_hplc_val_active or is_tc_active

            # Tự động bóc tách tham số HPLC từ nội dung đã chốt
            def extract_hplc_param_from_text(text):
                params = {}
                if not text:
                    return params
                lines = str(text).replace("\\n", "\n").split("\n")
                for line in lines:
                    line_str = line.strip()
                    line_clean = re.sub(r'^[✓\-\*\s]+', '', line_str).strip()
                    if not line_clean:
                        continue
                    if ":" in line_clean:
                        parts = line_clean.split(":", 1)
                        key_part = parts[0].strip().lower()
                        val_part = parts[1].strip()

                        if any(k in key_part for k in ["cột sắc ký", "cột", "column"]):
                            params["cot"] = val_part
                        elif any(k in key_part for k in ["detector", "đầu dò", "spectrophotometer"]):
                            params["detector"] = val_part
                        elif any(k in key_part for k in ["tốc độ dòng", "flow rate"]):
                            params["toc_do_dong"] = val_part
                        elif any(k in key_part for k in ["nhiệt độ buồng tiêm mẫu", "nhiệt độ buồng tiêm", "nhiệt độ buồng bơm mẫu", "nhiệt độ buồng bơm", "nhiệt độ khay tiêm", "sampler temperature"]):
                            params["nhiet_do_buong_tiem"] = val_part
                        elif any(k in key_part for k in ["nhiệt độ cột sắc ký", "nhiệt độ cột", "nhiệt độ", "column temperature", "column temp"]):
                            if "nhiet_do_cot" not in params:
                                params["nhiet_do_cot"] = val_part
                        elif any(k in key_part for k in ["thể tích tiêm", "thể tích bơm", "injection volume"]):
                            params["the_tich_tiem"] = val_part
                        elif any(k in key_part for k in ["thời gian chạy sắc ký", "thời gian chạy", "run time"]):
                            params["thoi_gian_chay"] = val_part
                return params

            # Tự động lược bỏ phần "A. Điều kiện sắc ký" và bảng chương trình chạy Gradient để không lặp lại trong nội dung kết xuất
            def strip_hplc_conditions_section(text):
                if not text or str(text).strip() in ["XOA_HANG", "XOA_DONG", ""]:
                    return text

                def line_clean_for_regex(s):
                    return s.replace("**", "").replace("*", "").replace("__", "").replace("_", "").strip()

                normalized_text = str(text).replace("\\n", "\n")
                lines = normalized_text.split("\n")
                new_lines = []
                in_section_a = False

                a_pattern = re.compile(r'^\s*(đại|điều kiện sắc ký|chromatographic conditions)', re.IGNORECASE)
                b_pattern = re.compile(r'^\s*(nội dung|cách tiến hành|chuẩn bị mẫu|procedure|thích hợp hệ thống|system suitability)', re.IGNORECASE)

                for line in lines:
                    line_strip = line.strip()
                    cleaned_line = line_clean_for_regex(line_strip)

                    if line_strip.count("|") >= 2:
                        continue

                    cleaned_without_prefix = re.sub(r'^[a-zA-Z]\.\s*', '', cleaned_line).strip()

                    if a_pattern.match(cleaned_without_prefix):
                        in_section_a = True
                        continue

                    if b_pattern.match(cleaned_without_prefix):
                        in_section_a = False

                    if in_section_a:
                        continue

                    new_lines.append(line)

                result_text = "\n".join(new_lines)
                result_text = re.sub(r'\n{3,}', '\n\n', result_text)
                return result_text.strip()

            def extract_gradient_table_from_text(text):
                rows = []
                if not text or str(text).strip() in ["XOA_HANG", "XOA_DONG", ""]:
                    return rows

                lines = str(text).replace("\\n", "\n").split("\n")
                for line in lines:
                    line_str = line.strip()
                    if not line_str:
                        continue

                    if "|" in line_str:
                        parts = [p.strip() for p in line_str.split("|")]
                        if line_str.startswith("|"):
                            parts = parts[1:]
                        if line_str.endswith("|"):
                            parts = parts[:-1]

                        if any(p and all(c in "-: " for c in p) for p in parts):
                            continue

                        parts_joined = " ".join(parts).lower()
                        if any(w in parts_joined for w in ["thời gian", "time", "pha động", "dung dịch", "a (%)", "b (%)"]):
                            continue

                        if len(parts) >= 2:
                            tg = parts[0]
                            pha_a = parts[1]
                            pha_b = parts[2] if len(parts) > 2 else ""
                            rows.append({
                                "thoi_gian": tg,
                                "pha_a": pha_a,
                                "pha_b": pha_b
                            })
                return rows

            def split_tap_chat_at_gradient(text, has_gradient):
                if not has_gradient or not text:
                    return text, ""

                lines = text.split("\n")
                gradient_heading_idx = None
                for idx, line in enumerate(lines):
                    line_clean = line.strip().replace("**", "").lower()
                    if any(kw in line_clean for kw in [
                        "chương trình chạy máy",
                        "chương trình gradient",
                        "gradient program",
                    ]):
                        gradient_heading_idx = idx
                        break

                if gradient_heading_idx is None:
                    return text, ""

                part_a_lines = lines[:gradient_heading_idx + 1]
                remaining = lines[gradient_heading_idx + 1:]
                part_b_lines = []
                for ln in remaining:
                    ln_strip = ln.strip()
                    if ln_strip.startswith("|") or (ln_strip and all(c in "-| " for c in ln_strip)):
                        continue
                    part_b_lines.append(ln)

                part_a = "\n".join(part_a_lines).rstrip("\n")
                part_b = "\n".join(part_b_lines).lstrip("\n")
                return part_a, part_b

            def _populate_gradient_namespace(target_dict, ns_prefix, grad_rows):
                has_grad = len(grad_rows) > 0
                target_dict[f"{ns_prefix}bang_gradient"] = "" if has_grad else "GR_XOA"
                for i in range(1, 16):
                    if has_grad and (i - 1) < len(grad_rows):
                        row_data = grad_rows[i - 1]
                        target_dict[f"{ns_prefix}gr_tg_{i}"] = row_data["thoi_gian"]
                        target_dict[f"{ns_prefix}gr_a_{i}"] = row_data["pha_a"]
                        target_dict[f"{ns_prefix}gr_b_{i}"] = row_data["pha_b"]
                    else:
                        target_dict[f"{ns_prefix}gr_tg_{i}"] = "GR_XOA"
                        target_dict[f"{ns_prefix}gr_a_{i}"] = "GR_XOA"
                        target_dict[f"{ns_prefix}gr_b_{i}"] = "GR_XOA"
                return has_grad

            # ── 1. ĐỊNH LƯỢNG HPLC (dl_*) ────────────────────────────────────
            dl_raw_hplc = final_json.get("dinh_luong_hplc", "") if is_hplc_val_active else ""
            dl_extracted = extract_hplc_param_from_text(dl_raw_hplc) if is_hplc_val_active else {}
            for p_name in _HPLC_PARAM_NAMES:
                if is_hplc_val_active:
                    final_json[f"dl_{p_name}"] = dl_extracted.get(p_name) or str(final_json.get(f"dl_{p_name}", "") or "").strip()
                else:
                    final_json[f"dl_{p_name}"] = "XOA_HANG"

            dl_gradient_rows = extract_gradient_table_from_text(dl_raw_hplc) if is_hplc_val_active else []
            dl_has_gradient = _populate_gradient_namespace(final_json, "dl_", dl_gradient_rows)

            if is_hplc_val_active:
                stripped_hplc = strip_hplc_conditions_section(dl_raw_hplc)
                dl_part_a, dl_part_b = split_tap_chat_at_gradient(stripped_hplc, dl_has_gradient)
                final_json["dl_hplc_a"] = dl_part_a
                final_json["dl_hplc_b"] = dl_part_b
                final_json["dinh_luong_hplc_a"] = dl_part_a
                final_json["dinh_luong_hplc_b"] = dl_part_b
                final_json["dinh_luong_hplc"] = stripped_hplc
                final_json["bang_dinh_luong_hplc"] = ""
            else:
                final_json["dl_hplc_a"] = "XOA_HANG"
                final_json["dl_hplc_b"] = "XOA_HANG"
                final_json["dinh_luong_hplc_a"] = "XOA_HANG"
                final_json["dinh_luong_hplc_b"] = "XOA_HANG"
                final_json["dinh_luong_hplc"] = "XOA_HANG"
                final_json["bang_dinh_luong_hplc"] = "XOA_HANG"

            # ── 2. TẠP CHẤT HPLC 1, 2, 3 (tc1_*, tc2_*, tc3_*) ───────────────
            tc1_gradient_rows = []
            for tc_idx, tc_prefix in ((0, "tc1"), (1, "tc2"), (2, "tc3")):
                slot_num = tc_idx + 1
                if len(tc_list) > tc_idx:
                    tc_raw = tc_list[tc_idx]
                    tc_params = extract_hplc_param_from_text(tc_raw)
                    for p_name in _HPLC_PARAM_NAMES:
                        final_json[f"{tc_prefix}_{p_name}"] = tc_params.get(p_name, "") or ""
                    tc_grad_rows = extract_gradient_table_from_text(tc_raw)
                    if tc_idx == 0:
                        tc1_gradient_rows = tc_grad_rows
                    tc_has_grad = _populate_gradient_namespace(final_json, f"{tc_prefix}_", tc_grad_rows)
                    stripped_tc = strip_hplc_conditions_section(tc_raw)
                    tc_a, tc_b = split_tap_chat_at_gradient(stripped_tc, tc_has_grad)
                    final_json[f"{tc_prefix}_a"] = tc_a
                    final_json[f"{tc_prefix}_b"] = tc_b
                    final_json[f"tap_chat_{slot_num}_gh"] = ""
                    final_json[f"tap_chat_{slot_num}_a"] = tc_a
                    final_json[f"tap_chat_{slot_num}_b"] = tc_b
                    if tc_idx == 0:
                        final_json["tap_chat_hplc_a"] = tc_a
                        final_json["tap_chat_hplc_b"] = tc_b
                        final_json["tap_chat_hplc"] = stripped_tc
                else:
                    for p_name in _HPLC_PARAM_NAMES:
                        final_json[f"{tc_prefix}_{p_name}"] = "XOA_HANG"
                    _populate_gradient_namespace(final_json, f"{tc_prefix}_", [])
                    final_json[f"{tc_prefix}_a"] = "XOA_HANG"
                    final_json[f"{tc_prefix}_b"] = "XOA_HANG"
                    final_json[f"tap_chat_{slot_num}_gh"] = "XOA_HANG"
                    final_json[f"tap_chat_{slot_num}_a"] = "XOA_HANG"
                    final_json[f"tap_chat_{slot_num}_b"] = "XOA_HANG"
                    if tc_idx == 0:
                        final_json["tap_chat_hplc_a"] = "XOA_HANG"
                        final_json["tap_chat_hplc_b"] = "XOA_HANG"
                        final_json["tap_chat_hplc"] = "XOA_HANG"

            # ── 3. TƯƠNG THÍCH NGƯỢC CÁC KEY CŨ (Legacy shared keys) ──────────
            legacy_params = dict(dl_extracted)
            if is_tc_active:
                tc1_extracted = extract_hplc_param_from_text(tc_list[0])
                for pk, pv in tc1_extracted.items():
                    if not legacy_params.get(pk) and pv:
                        legacy_params[pk] = pv

            for param in HPLC_CONDITION_PARAMS:
                if param == "gioi_han":
                    final_json[param] = "" if is_hplc_val_active else "XOA_HANG"
                elif param.endswith("_2") or param.endswith("_3"):
                    final_json[param] = "XOA_HANG"
                else:
                    if param in legacy_params and legacy_params[param]:
                        final_json[param] = legacy_params[param]
                    elif param not in final_json or not str(final_json.get(param, "")).strip():
                        final_json[param] = "" if is_hplc_active else "XOA_HANG"

            legacy_gradient_rows = dl_gradient_rows if dl_gradient_rows else tc1_gradient_rows
            _populate_gradient_namespace(final_json, "", legacy_gradient_rows)

            # Xử lý bảng đi kèm (hỗ trợ các bảng dùng chung bởi nhiều chỉ tiêu)
            # Gom nhóm các chỉ tiêu (parent) theo từng bảng đi kèm (table_key)
            table_to_parents = {}
            for parent_key, config in master_data.items():
                table_keys = config.get("bang_di_kem", "")
                if not table_keys:
                    continue
                if isinstance(table_keys, list):
                    pass
                else:
                    table_keys = [table_keys]
                for t_key in table_keys:
                    if t_key not in table_to_parents:
                        table_to_parents[t_key] = []
                    table_to_parents[t_key].append(parent_key)

            # Một bảng sẽ bị xóa (nhận giá trị "XOA_HANG") chỉ khi TẤT CẢ các chỉ tiêu dùng chung bảng đó bị xóa hoặc trống
            for t_key, parents in table_to_parents.items():
                all_deleted = True
                for p_key in parents:
                    p_val = str(final_json.get(p_key, "XOA_HANG")).strip().upper()
                    if p_val and p_val not in ["XOA_HANG", "XOA_DONG"]:
                        all_deleted = False
                        break
                
                final_json[t_key] = "XOA_HANG" if all_deleted else ""

            # Lưu JSON debug
            st.session_state.ho_so_json_data = final_json.copy()
            st.session_state.ho_so_json_data.update(admin_data)

            # Tạo file Word
            template_file = st.session_state.ho_so_template_file
            final_io = node_4_generate_word(final_json, template_file, admin_data)

            st.session_state.ho_so_final_io = final_io
            bfo = admin_data.get("ma_hang", "KQ")
            st.session_state.ho_so_file_name = f"HSKNNL_{bfo}.docx"

            draw_node(ph_node, "success", "Node 3: Kết xuất Word", "Hồ sơ đã sẵn sàng tải xuống!")
            st.session_state.ho_so_phase = 3
            st.rerun()

        except Exception as e:
            draw_node(ph_node, "error", "Node 3: Lỗi kết xuất", str(e))
            st.error(f"❌ Lỗi kết xuất Word: {traceback.format_exc()}")
            st.stop()


# =====================================================================
# PHASE 3: TẢI XUỐNG
# =====================================================================
def render_ho_so_phase_3():
    _ensure_ho_so_state()
    st.divider()
    st.success("🎉 Bước 4: Hồ sơ kiểm nghiệm đã được tạo thành công!")

    tab_dl, tab_json = st.tabs(["📥 TẢI XUỐNG & LÀM MỚI", "👁️ XEM JSON DEBUG"])

    with tab_dl:
        col_dl, col_back3, col_rs = st.columns([1.4, 1, 1.2])
        with col_dl:
            raw_final_io = st.session_state.get("ho_so_final_io")
            dl_file_name = st.session_state.get("ho_so_file_name") or "KQ.docx"
            if raw_final_io is None:
                st.info("ℹ️ Chưa có file Hồ sơ nào được tạo. Hãy hoàn tất Bước 3 để xuất file Word.")
                st.download_button(
                    label="📥 Tải Hồ Sơ (.docx)",
                    data=b"",
                    file_name=dl_file_name,
                    mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    type="primary",
                    width="stretch",
                    disabled=True,
                    key="btn_ho_so_dl_empty",
                )
            else:
                final_bytes = (
                    raw_final_io.getvalue()
                    if hasattr(raw_final_io, "getvalue")
                    else raw_final_io
                )
                st.download_button(
                    label="📥 Tải Hồ Sơ (.docx)",
                    data=final_bytes,
                    file_name=dl_file_name,
                    mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    type="primary",
                    width="stretch",
                    key="btn_ho_so_dl_ready",
                )
        with col_back3:
            if st.button("⬅️ Quay lại Bước 3 (Chỉnh sửa)", key="btn_ho_so_back_to_step3", width="stretch", help="Quay lại bản nháp để chỉnh sửa mà không mất file đã xuất"):
                st.session_state.ho_so_phase = 2
                st.rerun()
        with col_rs:
            if st.button("🔄 Làm mới để tạo hồ sơ khác", key="btn_ho_so_request_reset", width="stretch"):
                st.session_state.ho_so_confirm_reset = True
                st.rerun()

        if st.session_state.get("ho_so_confirm_reset", False):
            st.warning("⚠️ Bạn có chắc chắn muốn xóa toàn bộ dữ liệu phiên hiện tại để tạo hồ sơ mới không?")
            c_cf_yes, c_cf_no = st.columns(2)
            with c_cf_yes:
                if st.button("✅ Xác nhận làm mới", key="btn_ho_so_confirm_reset_yes", type="primary", width="stretch"):
                    for key in list(st.session_state.keys()):
                        if key.startswith("ho_so_") or key.startswith("chk_ho_so_card_") or key.startswith("txt_ho_so_final_") or key == "_ho_so_manual_p3_override":
                            del st.session_state[key]
                    st.toast("🔄 Đã làm mới phiên làm việc!")
                    st.rerun()
            with c_cf_no:
                if st.button("❌ Hủy bỏ", key="btn_ho_so_confirm_reset_no", width="stretch"):
                    st.session_state.ho_so_confirm_reset = False
                    st.rerun()
        
        # ── Nút Lưu làm Hồ Sơ Mẫu ─────────────────────────────────────────────
        st.markdown("---")
        st.markdown("#### 💾 Lưu Hồ Sơ Này Làm Mẫu Để AI Học Phong Cách")
        st.caption("Lưu kết quả vừa tạo vào Thư Viện Hồ Sơ Mẫu. AI sẽ học phong cách trình bày từ hồ sơ này.")
        
        with st.expander("📥 Lưu làm Hồ Sơ Mẫu (click để mở)", expanded=False):
            json_data_debug = st.session_state.get("ho_so_json_data", {})
            ten_nl_default = (
                json_data_debug.get("ten_thuong_mai")
                or json_data_debug.get("ten_hang")
                or json_data_debug.get("ten_nguyen_lieu", "")
            )
            
            col_s1, col_s2 = st.columns([2, 1])
            with col_s1:
                ten_nl_save = st.text_input(
                    "Tên nguyên liệu/chế phẩm",
                    value=ten_nl_default,
                    key="save_mau_ten_nl"
                )
                mo_ta_save = st.text_input(
                    "Ghi chú về hồ sơ này",
                    placeholder="VD: Hồ sơ hoàn chỉnh, đã kiểm tra",
                    key="save_mau_mo_ta"
                )
            with col_s2:
                la_mau_vang_save = st.checkbox(
                    "⭐ Đánh dấu là Mẫu Vàng",
                    value=True,
                    key="save_mau_vang_check",
                    help="Mẫu Vàng được AI ưu tiên học nhất"
                )
                loai_tl_save = st.selectbox(
                    "Loại Dược điển",
                    ["Dược điển USP", "Dược điển BP", "Dược điển EP", "Dược điển DĐVN", "Tiêu chuẩn nội bộ", "Khác"],
                    key="save_mau_loai_tl"
                )
            
            if st.button("💾 Lưu vào Thư Viện Hồ Sơ Mẫu", type="primary", key="btn_luu_ho_so_mau"):
                try:
                    import time as _time
                    from datetime import datetime
                    
                    lib_path = resolve_repo_path("style_examples_library.json")
                    
                    # Load thư viện an toàn (không ghi đè nếu file gốc bị hỏng)
                    lib_data, lib_meta = safe_read_json(
                        lib_path,
                        default_factory=lambda: {"_meta": {}},
                        expected_type=dict,
                        allow_overwrite_on_corrupt=False,
                    )
                    if not lib_meta["ok"]:
                        st.error(
                            f"❌ Không thể đọc {os.path.basename(lib_path)}: {lib_meta['error']}. "
                            "Dữ liệu gốc được giữ nguyên (không ghi đè)."
                        )
                        raise ValueError(lib_meta["error"] or "style_examples_library.json corrupt")
                    
                    # Bóc tách ví dụ chi tiết từ ho_so_json_data (mapped) và ho_so_hsnl_raw_data (hsnl)
                    json_data_src = st.session_state.get("ho_so_json_data") or st.session_state.get("ho_so_extracted_json", {})
                    run_ai_keys = list(st.session_state.get("ho_so_run_ai_criteria", {}).keys())
                    master_data = st.session_state.get("ho_so_master_data", {})
                    if not run_ai_keys and isinstance(json_data_src, dict):
                        run_ai_keys = [k for k in master_data.keys() if k in json_data_src]
                    for extra_dl in ("dinh_luong", "dinh_luong_hplc"):
                        if extra_dl in json_data_src and extra_dl not in run_ai_keys:
                            run_ai_keys.append(extra_dl)

                    vi_du_list = []
                    seen_example_keys = set()
                    for ct_id in run_ai_keys:
                        if ct_id in seen_example_keys or ct_id == "dinh_tinh":
                            continue
                        seen_example_keys.add(ct_id)
                        ct_val = json_data_src.get(ct_id, "")
                        if isinstance(ct_val, dict):
                            ten_ct = ct_val.get("ten", ct_id) or ct_id
                            chot = str(ct_val.get("chot", "") or "").strip()
                        else:
                            if ct_id.startswith("chi_tieu_khac_"):
                                name_k = ct_id.replace("chi_tieu_khac_", "ten_chi_tieu_khac_")
                                ten_ct = str(json_data_src.get(name_k, "") or "").strip() or master_data.get(ct_id, {}).get("ten_hien_thi", ct_id)
                            else:
                                ten_ct = master_data.get(ct_id, {}).get("ten_hien_thi", ct_id) or ct_id
                            chot = str(ct_val or "").strip()
                        if chot and chot not in ["XOA_HANG", "XOA_DONG", "DT_XOA", ""] and len(chot) > 20:
                            vi_du_list.append({
                                "ten_chi_tieu": ten_ct,
                                "noi_dung_mau": chot[:1200]
                            })

                    hsnl_raw = st.session_state.get("ho_so_hsnl_raw_data", {})
                    hsnl_order = st.session_state.get("ho_so_hsnl_order") or list(hsnl_raw.keys())
                    for hk in hsnl_order:
                        h_item = hsnl_raw.get(hk, {})
                        if not isinstance(h_item, dict):
                            continue
                        raw_chot = str(h_item.get("chot", "") or "").strip()
                        if raw_chot in ["XOA_HANG", "XOA_DONG", ""]:
                            continue
                        chot = str(st.session_state.get(f"edit_hsnl_pp_{hk}", raw_chot) or "").strip()
                        if chot and chot not in ["XOA_HANG", "XOA_DONG", ""] and len(chot) > 20:
                            ten_ct = str(st.session_state.get(f"edit_hsnl_ct_{hk}", h_item.get("ten", hk)) or hk).strip()
                            vi_du_list.append({
                                "ten_chi_tieu": ten_ct,
                                "noi_dung_mau": chot[:1200]
                            })
                    
                    # Tạo entry mới
                    name = ten_nl_save.lower().strip()
                    name = unicodedata.normalize('NFD', name)
                    name = ''.join(c for c in name if unicodedata.category(c) != 'Mn')
                    name = re.sub(r'[^a-z0-9 ]', '', name)
                    name = re.sub(r'\s+', '_', name)[:30]
                    ts = str(int(_time.time()))[-6:]
                    entry_id = f"{name}_{ts}"
                    
                    lib_data[entry_id] = {
                        "ten_nguyen_lieu": ten_nl_save.strip() or "Không rõ",
                        "loai_tai_lieu": loai_tl_save,
                        "mo_ta": mo_ta_save.strip(),
                        "la_mau_vang": la_mau_vang_save,
                        "ngay_tao": datetime.now().strftime("%d/%m/%Y %H:%M"),
                        "noi_dung_tom_tat": f"Hồ sơ {ten_nl_save} - {loai_tl_save}. {mo_ta_save}",
                        "vi_du_chi_tiet": vi_du_list[:8]  # Tối đa 8 chỉ tiêu
                    }
                    
                    atomic_write_json(lib_path, lib_data, indent=4)
                    invalidate_instruction_cache()
                    
                    st.success(f"✅ Đã lưu hồ sơ **'{ten_nl_save}'** vào Thư Viện Mẫu! ({len(vi_du_list)} chỉ tiêu mẫu)")
                    st.info("💡 Vào tab **🎨 Training AI** → **Thư Viện Hồ Sơ Mẫu** → **Phân Tích Phong Cách** để cập nhật AI.")
                except Exception as e:
                    st.error(f"❌ Lỗi lưu hồ sơ mẫu: {str(e)}")
        # ────────────────────────────────────────────────────────────────────────



    with tab_json:
        st.write(st.session_state.get("ho_so_json_data", {}))


# =====================================================================
# RENDER CHÍNH
# =====================================================================
def render_ho_so():
    _ensure_ho_so_state()
    st.markdown("<h2 style='text-align: center; color: #1d1d1f !important; font-weight: 600; letter-spacing: -0.02em; margin-bottom: 0;'>Lập Hồ Sơ Kiểm Nghiệm Nguyên Liệu</h2>", unsafe_allow_html=True)
    st.markdown("<p style='text-align: center; margin-bottom: 10px;'>Hệ thống AI tự động quét, bóc tách SOP và xuất hồ sơ kiểm nghiệm hoàn chỉnh.</p>", unsafe_allow_html=True)
    try:
        _hs_preset = load_routing_config().get("preset", "balanced")
    except Exception:
        _hs_preset = "balanced"
    _hs_badge = render_routing_session_badge(_hs_preset, get_session_token_total())
    st.markdown(f"<div style='text-align: center; margin-bottom: 16px;'>{_hs_badge}</div>", unsafe_allow_html=True)

    _flash = st.session_state.pop("_ho_so_flash_notice", None)
    if _flash:
        st.success(_flash)
        st.toast(_flash)

    # ─── STEPPER 4 BƯỚC (CÓ THỂ THU GỌN) ─────────────────────────────
    _hs_phase = int(st.session_state.get("ho_so_phase", 0) or 0)
    _hs_steps = [
        ("Bước 1", "Nhập & Quét"),
        ("Bước 2", "Đối chiếu & Chốt"),
        ("Bước 3", "Bản nháp"),
        ("Bước 4", "Tải xuống"),
    ]
    with st.expander("🧭 Tiến trình 4 bước lập Hồ Sơ Kiểm Nghiệm", expanded=True):
        st.markdown(render_stepper_html(_hs_steps, min(max(_hs_phase, 0), 3)), unsafe_allow_html=True)

    # ─── CẤU HÌNH AI ─────────────────────────────────────────────────
    model_config = load_model_config()
    providers = list(model_config.keys())

    def _ensure_ho_so_sel_defaults(prov_key: str, model_key: str, tier: str):
        if not providers:
            return
        def_p, _ = get_default_model_for_task(tier)
        if st.session_state.get(prov_key) not in providers:
            st.session_state[prov_key] = def_p if def_p in providers else providers[0]
        cur_p = st.session_state[prov_key]
        opts = model_config.get(cur_p, [])
        if opts and st.session_state.get(model_key) not in opts:
            _, def_m_for_p = get_default_model_for_task(tier, provider_preference=cur_p)
            st.session_state[model_key] = def_m_for_p if def_m_for_p in opts else opts[0]

    _ensure_ho_so_sel_defaults("ho_so_sel_p2", "ho_so_sel_m2", "extraction")
    if not st.session_state.get("_ho_so_manual_p3_override", False):
        if st.session_state.get("ho_so_sel_p2") in providers:
            st.session_state["ho_so_sel_p3"] = st.session_state["ho_so_sel_p2"]
            _p3_opts = model_config.get(st.session_state["ho_so_sel_p3"], [])
            if st.session_state.get("ho_so_sel_m2") in _p3_opts:
                st.session_state["ho_so_sel_m3"] = st.session_state["ho_so_sel_m2"]
    _ensure_ho_so_sel_defaults("ho_so_sel_p3", "ho_so_sel_m3", "extraction")

    if not st.session_state.get("_ho_so_manual_p3_override", False):
        st.session_state["ho_so_p3"] = st.session_state.get("ho_so_sel_p3")
        st.session_state["ho_so_m3"] = st.session_state.get("ho_so_sel_m3")
        st.session_state["ho_so_draft_p3"] = st.session_state.get("ho_so_p3")
        st.session_state["ho_so_draft_m3"] = st.session_state.get("ho_so_m3")

    def _on_ho_so_p2_change():
        if st.session_state.get("_ho_so_manual_p3_override", False):
            return
        new_p2 = st.session_state.get("ho_so_sel_p2")
        new_m2 = st.session_state.get("ho_so_sel_m2")
        if new_p2 in providers:
            st.session_state["ho_so_sel_p3"] = new_p2
            opts3 = model_config.get(new_p2, [])
            if opts3:
                if new_m2 in opts3:
                    st.session_state["ho_so_sel_m3"] = new_m2
                else:
                    _, dm3 = get_default_model_for_task("extraction", provider_preference=new_p2)
                    st.session_state["ho_so_sel_m3"] = dm3 if dm3 in opts3 else opts3[0]
            st.session_state["ho_so_p3"] = st.session_state.get("ho_so_sel_p3")
            st.session_state["ho_so_m3"] = st.session_state.get("ho_so_sel_m3")
            st.session_state["ho_so_draft_p3"] = st.session_state.get("ho_so_p3")
            st.session_state["ho_so_draft_m3"] = st.session_state.get("ho_so_m3")

    def _on_ho_so_p3_override_change():
        st.session_state["_ho_so_manual_p3_override"] = True
        new_p3 = st.session_state.get("ho_so_sel_p3")
        opts3 = model_config.get(new_p3, [])
        if opts3 and st.session_state.get("ho_so_sel_m3") not in opts3:
            _, dm3 = get_default_model_for_task("extraction", provider_preference=new_p3)
            st.session_state["ho_so_sel_m3"] = dm3 if dm3 in opts3 else opts3[0]
        st.session_state["ho_so_p3"] = new_p3
        st.session_state["ho_so_m3"] = st.session_state.get("ho_so_sel_m3")

    # Bước 1 luôn luôn hiển thị đầy đủ thông tin để người dùng xem/chỉnh sửa
    st.markdown("<h3 style='color: #0071e3;'>📋 Bước 1: Thông Tin & Tài Liệu Đầu Vào</h3>", unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown("<h4 style='margin-top: 10px; color: #1d1d1f !important; font-weight: 600;'>Cấu hình AI</h4>", unsafe_allow_html=True)
        c1_2, c2_2, c3_2 = st.columns([1.5, 1, 1])
        c1_2.markdown("🌐 **AI Scanner:** Quét chỉ tiêu (Bước 1)")
        p2 = c2_2.selectbox("Provider Scan", providers, key="ho_so_sel_p2", label_visibility="collapsed", on_change=_on_ho_so_p2_change)
        m2_options = model_config.get(p2, ["(Chưa có mô hình)"])
        if m2_options and st.session_state.get("ho_so_sel_m2") not in m2_options:
            _, _def_m2 = get_default_model_for_task("extraction", provider_preference=p2)
            st.session_state["ho_so_sel_m2"] = _def_m2 if _def_m2 in m2_options else m2_options[0]
            if not st.session_state.get("_ho_so_manual_p3_override", False):
                st.session_state["ho_so_sel_m3"] = st.session_state["ho_so_sel_m2"]
                st.session_state["ho_so_m3"] = st.session_state["ho_so_sel_m2"]
        m2 = c3_2.selectbox("Model Scan", m2_options, key="ho_so_sel_m2", label_visibility="collapsed", on_change=_on_ho_so_p2_change)

        c1_3, c2_3, c3_3 = st.columns([1.5, 1, 1])
        c1_3.markdown("🧩 **AI Extractor:** Bóc tách SOP (Bước 2)")
        p3 = c2_3.selectbox("Provider Extract", providers, key="ho_so_sel_p3", label_visibility="collapsed", on_change=_on_ho_so_p3_override_change)
        m3_options = model_config.get(p3, ["(Chưa có mô hình)"])
        if m3_options and st.session_state.get("ho_so_sel_m3") not in m3_options:
            _, _def_m3 = get_default_model_for_task("extraction", provider_preference=p3)
            st.session_state["ho_so_sel_m3"] = _def_m3 if _def_m3 in m3_options else m3_options[0]
        m3 = c3_3.selectbox("Model Extract", m3_options, key="ho_so_sel_m3", label_visibility="collapsed", on_change=_on_ho_so_p3_override_change)

        c1_4, c2_4, c3_4 = st.columns([1.5, 1, 1])
        c1_4.markdown("⚡ **Tốc độ:** Cấu hình song song")
        chunk_size = c2_4.number_input("Chỉ tiêu/lô", min_value=1, value=5, step=1, key="ho_so_chunk_size_input")
        max_workers = c3_4.number_input("Lô song song", min_value=1, value=3, step=1, key="ho_so_max_workers_input")

        c1_5, c2_5 = st.columns([1.5, 2])
        c1_5.markdown("🌐 **Dịch song ngữ:**")
        bilingual = c2_5.checkbox("Dịch song ngữ Việt - Anh", value=True, key="ho_so_bilingual_toggle_checkbox")

        # ─── THÔNG TIN HÀNH CHÍNH ────────────────────────────────────────────────
        st.markdown("<h4 style='margin-top: 25px; color: #1d1d1f !important; font-weight: 600;'>Hành chính & Lô sản xuất</h4>", unsafe_allow_html=True)
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            ten_nl = st.text_input("Tên nguyên liệu", key="ho_so_ten_nl")
            nha_sx = st.text_input("Nhà sản xuất / cung cấp", key="ho_so_nha_sx")
            noi_lay_mau = st.text_input("Nơi gửi/lấy mẫu", key="ho_so_noi_lay_mau")
        with col2:
            bfo = st.text_input("Mã hàng (BFO)", key="ho_so_bfo_input")
            lo_sx = st.text_input("Lô sản xuất", key="ho_so_lo_sx")
            ngay_lay_mau = st.text_input("Ngày lấy mẫu", key="ho_so_ngay_lay_mau")
        with col3:
            ngay_sx = st.text_input("Ngày sản xuất", key="ho_so_ngay_sx")
            tieu_chuan = st.text_input("Yêu cầu kiểm nghiệm", key="ho_so_tieu_chuan")
            ngay_bh = st.text_input("Ngày ban hành BM", key="ho_so_ngay_bh")
        with col4:
            han_dung = st.text_input("Hạn dùng", key="ho_so_han_dung")
            so_bm = st.text_input("Số BM", value="KN/HS/", key="ho_so_so_bm")
            don_vi = st.text_input("Đơn vị", value="CPC1 HÀ NỘI", key="ho_so_don_vi")

        # ─── TÀI LIỆU ĐẦU VÀO ────────────────────────────────────────────────
        st.markdown("<h4 style='margin-top: 25px; color: #1d1d1f !important; font-weight: 600;'>Tài liệu đầu vào (Tách biệt nguồn)</h4>", unsafe_allow_html=True)
        
        # Hàng 1: 4 nguồn chính
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.markdown("<div style='background: #e8f1fd; padding: 8px; border-radius: 8px; font-size: 13px; text-align: center; font-weight: 500; margin-bottom: 5px;'>📘 Dược điển</div>", unsafe_allow_html=True)
            dd_files = st.file_uploader("DD", type=["pdf", "docx", "png", "jpg"], accept_multiple_files=True, key="ho_so_dd", label_visibility="collapsed")
        with c2:
            st.markdown("<div style='background: #e8f1fd; padding: 8px; border-radius: 8px; font-size: 13px; text-align: center; font-weight: 500; margin-bottom: 5px;'>📄 Tiêu chuẩn nguyên liệu</div>", unsafe_allow_html=True)
            tcnl_files = st.file_uploader("TCNL", type=["pdf", "docx", "png", "jpg"], accept_multiple_files=True, key="ho_so_tcnl", label_visibility="collapsed")
        with c3:
            st.markdown("<div style='background: #fff3cd; padding: 8px; border-radius: 8px; font-size: 13px; text-align: center; font-weight: 500; margin-bottom: 5px;'>📙 COA</div>", unsafe_allow_html=True)
            coa_files = st.file_uploader("COA", type=["pdf", "docx", "png", "jpg"], accept_multiple_files=True, key="ho_so_coa", label_visibility="collapsed")
        with c4:
            st.markdown("<div style='background: #d1e7dd; padding: 8px; border-radius: 8px; font-size: 13px; text-align: center; font-weight: 500; margin-bottom: 5px;'>📗 MOA</div>", unsafe_allow_html=True)
            moa_files = st.file_uploader("MOA", type=["pdf", "docx", "png", "jpg"], accept_multiple_files=True, key="ho_so_moa", label_visibility="collapsed")

        # Hàng 2: Phụ lục & Template
        c5, c6 = st.columns(2)
        with c5:
            st.markdown("<div style='background: #f8d7da; padding: 8px; border-radius: 8px; font-size: 13px; text-align: center; font-weight: 500; margin-bottom: 5px;'>📙 Phụ lục chỉ tiêu (Nếu có)</div>", unsafe_allow_html=True)
            extra_docs = st.file_uploader("Phụ lục", type=["pdf", "docx", "png", "jpg"], accept_multiple_files=True, key="ho_so_pl", label_visibility="collapsed")
        with c6:
            st.markdown("<div style='background: #d1e7dd; padding: 8px; border-radius: 8px; font-size: 13px; text-align: center; font-weight: 500; margin-bottom: 5px;'>📝 Template Word (Mặc định: KNNL)</div>", unsafe_allow_html=True)
            template_file = st.file_uploader("Template", type=["docx"], key="ho_so_template", label_visibility="collapsed")
            st.caption("Mặc định: Template_Form_KNNL.docx (nếu để trống)")

        st.markdown("<div style='margin-top: 20px;'></div>", unsafe_allow_html=True)

        if st.button("🚀 Bước 1: Quét Chỉ Tiêu Từ Tài Liệu", type="primary", width="stretch"):
            has_any = dd_files or tcnl_files or coa_files or moa_files
            if not has_any:
                st.error("Vui lòng tải lên ít nhất 1 tài liệu đầu vào (Dược điển, Tiêu chuẩn nguyên liệu, COA, hoặc MOA)!")
                st.stop()
            # Nếu không tải lên template mới, sử dụng template mặc định KNNL
            if not template_file:
                import io
                default_template_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "Template_Form_KNNL.docx")
                if not os.path.exists(default_template_path):
                    default_template_path = "Template_Form_KNNL.docx"
                
                if os.path.exists(default_template_path):
                    with open(default_template_path, "rb") as f:
                        template_file = io.BytesIO(f.read())
                else:
                    st.error("Không tìm thấy file Template mặc định 'Template_Form_KNNL.docx'! Vui lòng tải lên file Template Word.")
                    st.stop()

            ph_progress = st.empty()
            ph_node = st.empty()
            draw_progress(ph_progress, 5, "Kiểm tra API key...")

            # Kiểm tra API key trước khi bắt đầu scan
            from core.key_manager import get_active_keys
            test_keys = get_active_keys(p2, m2)
            if not test_keys:
                st.error(
                    f"❌ Không có API Key nào đang kích hoạt cho model **{m2}** (Provider: **{p2}**).\n\n"
                    f"Vui lòng vào **🔑 Quản Lý API Keys & Cấu hình** bên thanh trái để thêm và kích hoạt API key."
                )
                st.stop()

            draw_progress(ph_progress, 10, "Bắt đầu quét từng nguồn tài liệu...")            

            try:
                # Quét song song từng rổ
                source_buckets = {}
                if dd_files: source_buckets["Dược điển"] = dd_files
                if tcnl_files: source_buckets["Tiêu chuẩn nguyên liệu"] = tcnl_files
                if coa_files: source_buckets["COA"] = coa_files
                if moa_files: source_buckets["MOA"] = moa_files

                # Trích xuất văn bản thô & ảnh trang gốc theo nguồn để phục vụ Dual Document Inspector
                raw_docs_text = extract_raw_docs_pages(source_buckets)
                raw_docs_images = _extract_raw_docs_images(source_buckets)

                draw_node(ph_node, "running", "Node 1: AI đang quét từng rổ tài liệu...", f"Đang xử lý {len(source_buckets)} nguồn song song.")

                source_results = {}
                with concurrent.futures.ThreadPoolExecutor(max_workers=len(source_buckets)) as executor:
                    future_map = {}
                    for label, files in source_buckets.items():
                        g_keys = test_keys if p2 == "Google API" else None
                        o_keys = test_keys if p2 == "OpenAI" else None
                        future = executor.submit(
                            tcnl_scan_criteria_and_limits,
                            files, label, p2, m2, g_keys, o_keys, bilingual
                        )
                        future_map[future] = label
                    
                    for future in concurrent.futures.as_completed(future_map):
                        label = future_map[future]
                        try:
                            source_results[label] = future.result()
                        except Exception as e:
                            source_results[label] = []
                            st.warning(f"⚠️ Lỗi quét nguồn '{label}': {str(e)}")

                draw_progress(ph_progress, 70, "Đang đối chiếu ngữ nghĩa & đánh giá ma trận quyết định...")

                # Áp dụng đối chiếu ngữ nghĩa nâng cao (Semantic Reconciliation)
                g_keys = test_keys if p2 == "Google API" else None
                o_keys = test_keys if p2 == "OpenAI" else None
                try:
                    ai_reconciled = tcnl_ai_semantic_reconciliation(source_results, p2, m2, g_keys, o_keys, bilingual)
                except Exception as e:
                    ai_reconciled = []
                
                source_labels = list(source_buckets.keys())
                if ai_reconciled and isinstance(ai_reconciled, list) and len(ai_reconciled) > 0:
                    rows = []
                    for idx, item in enumerate(ai_reconciled, 1):
                        name = item.get("ten_chi_tieu", f"Chỉ tiêu {idx}")
                        src_vals = item.get("gia_tri_theo_nguon", {})
                        row = {"_row_id": str(uuid.uuid4()), "STT": idx, "Tên Chỉ Tiêu": name}
                        for src in source_labels:
                            row[src] = src_vals.get(src, "")
                        
                        badge = item.get("danh_gia", "")
                        rec = item.get("khuyen_nghi", "")
                        chosen_val = item.get("gioi_han_chot", "")
                        st_code = item.get("status_code", "none")
                        
                        row["Đánh giá & Khuyến nghị"] = badge
                        row["_recommendation"] = rec
                        row["_tightest_limit"] = chosen_val
                        row["_status_code"] = st_code
                        row["✅ Chọn"] = True
                        row["Giới hạn chốt"] = chosen_val
                        rows.append(row)
                    scan_df = pd.DataFrame(rows)
                else:
                    # Fallback gộp hợp nhất
                    unified_names, source_map = _merge_criteria_union(source_results)
                    rows = []
                    for idx, name in enumerate(unified_names, 1):
                        limit_val = (source_map.get(name, {}).get("Tiêu chuẩn nguyên liệu", "") or
                                     source_map.get(name, {}).get("Dược điển", "") or
                                     source_map.get(name, {}).get("COA", "") or
                                     source_map.get(name, {}).get("MOA", ""))
                        row = {
                            "_row_id": str(uuid.uuid4()),
                            "STT": idx,
                            "Tên Chỉ Tiêu": name,
                            "✅ Chọn": True,
                            "Giới hạn chốt": limit_val,
                            "Đánh giá & Khuyến nghị": "🟢 Tương đương",
                            "_recommendation": "",
                            "_tightest_limit": limit_val,
                            "_status_code": "equivalent"
                        }
                        for src in source_labels:
                            row[src] = source_map.get(name, {}).get(src, "")
                        rows.append(row)
                    scan_df = pd.DataFrame(rows)

                # Nếu chỉ chọn Tiếng Việt -> dọn sạch dấu gạch chéo song ngữ còn sót
                if not bilingual and not scan_df.empty:
                    cols_to_clean = ["Tên Chỉ Tiêu", "Giới hạn chốt"] + [c for c in scan_df.columns if c in source_labels]
                    for col in cols_to_clean:
                        if col in scan_df.columns:
                            scan_df[col] = scan_df[col].apply(clean_bilingual_slashes_to_vietnamese)

                draw_node(ph_node, "success", "Node 1: Quét hoàn tất", f"Đã phát hiện và đối chiếu {len(scan_df)} chỉ tiêu từ các nguồn.")
                draw_progress(ph_progress, 100, "Hoàn tất! Đang chuyển sang bảng tích chọn...")

                # Lưu vào session
                for k in list(st.session_state.keys()):
                    if k.startswith("chk_ho_so_card_") or k.startswith("txt_ho_so_final_"):
                        st.session_state.pop(k, None)
                st.session_state["_ho_so_editor_ver"] = st.session_state.get("_ho_so_editor_ver", 0) + 1
                st.session_state.ho_so_scan_df = _ensure_row_ids(scan_df)
                st.session_state.ho_so_source_labels = list(source_buckets.keys())
                st.session_state.ho_so_raw_docs_text = raw_docs_text
                st.session_state.ho_so_raw_docs_images = raw_docs_images
                st.session_state.ho_so_reviewed_row_ids = []
                st.session_state.ho_so_exception_cursor = 0
                st.session_state.ho_so_exception_filter = "Tất cả"
                st.session_state.ho_so_p2 = p2
                st.session_state.ho_so_m2 = m2
                st.session_state.ho_so_p3 = p3
                st.session_state.ho_so_m3 = m3
                st.session_state.ho_so_chunk_size = chunk_size
                st.session_state.ho_so_max_workers = max_workers
                st.session_state.ho_so_template_file = template_file
                st.session_state.ho_so_bilingual = bilingual
                
                # Encode file theo từng nguồn và lưu vào session (dùng cho Bước 2 v2, tránh encode lại)
                draw_progress(ph_progress, 85, "Đang chuẩn bị tài liệu cho bóc tách...")
                files_by_source = {}
                with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, len(source_buckets))) as enc_exec:
                    enc_futures = {
                        enc_exec.submit(prepare_file_for_ai, files): label
                        for label, files in source_buckets.items()
                    }
                    for enc_future in concurrent.futures.as_completed(enc_futures):
                        enc_label = enc_futures[enc_future]
                        try:
                            files_by_source[enc_label] = enc_future.result()
                        except Exception:
                            files_by_source[enc_label] = []

                extra_files_data_enc = prepare_file_for_ai(extra_docs) if extra_docs else []
                st.session_state.ho_so_files_by_source = files_by_source
                st.session_state.ho_so_extra_files_data = extra_files_data_enc

                # Gom tất cả file để dùng cho bóc tách (fallback)
                all_uploaded_files = []
                for files in source_buckets.values():
                    all_uploaded_files.extend(files)
                st.session_state.ho_so_uploaded_files = all_uploaded_files
                st.session_state.ho_so_extra_docs = extra_docs
                
                # Lưu thông tin admin
                st.session_state.ho_so_admin_data = {
                    "don_vi": don_vi, "ten_thuong_mai": ten_nl, "lo_sx": lo_sx,
                    "tieu_chuan": tieu_chuan, "ma_hang": bfo, "nha_san_xuat": nha_sx,
                    "ngay_sx": ngay_sx, "han_dung": han_dung, "noi_lay_mau": noi_lay_mau,
                    "ngay_lay_mau": ngay_lay_mau, "so_bm": so_bm, "ngay_bh": ngay_bh, "ngay_kt": ""
                }

                st.session_state.ho_so_chot_done = False
                st.session_state.ho_so_sop_done = False
                if "ho_so_selected_sops" in st.session_state:
                    del st.session_state.ho_so_selected_sops
                if "ho_so_hsnl_order" in st.session_state:
                    del st.session_state.ho_so_hsnl_order
                if "ho_so_key_to_row_id" in st.session_state:
                    del st.session_state.ho_so_key_to_row_id

                st.session_state.ho_so_phase = 1
                st.session_state["_ho_so_flash_notice"] = f"✅ Bước 1 hoàn tất: Đã quét {len(scan_df)} chỉ tiêu từ {len(source_buckets)} nguồn!"
                st.toast(f"✅ Đã quét xong {len(scan_df)} chỉ tiêu!")
                st.rerun()

            except Exception as e:
                draw_node(ph_node, "error", "Node 1: Lỗi quét", str(e))
                st.error(f"❌ Lỗi Bước 1: {traceback.format_exc()}")
                st.stop()

    if st.session_state.ho_so_phase == 0 and isinstance(st.session_state.get("ho_so_scan_df"), pd.DataFrame) and not st.session_state.ho_so_scan_df.empty:
        if st.button("➡️ Tiếp tục tới Bước 2 (Dữ liệu đã quét sẵn)", key="btn_ho_so_resume_step2", width="stretch"):
            st.session_state.ho_so_phase = 1
            st.rerun()

    # RENDER CÁC BƯỚC TIẾP THEO (Nếu đã đạt phase tương ứng, không ẩn bước trước)
    if st.session_state.ho_so_phase >= 1:
        if "ho_so_scan_df" not in st.session_state or st.session_state.ho_so_scan_df is None:
            st.error("❌ Lỗi nội bộ: Không tìm thấy dữ liệu quét. Vui lòng chạy lại Bước 1.")
            st.session_state.ho_so_phase = 0
            st.rerun()
        elif st.session_state.ho_so_scan_df.empty:
            st.warning("⚠️ AI không quét được chỉ tiêu nào từ tài liệu. Hãy kiểm tra lại:\n- API Key đã được kích hoạt chưa?\n- File tài liệu có chứa dữ liệu không?\n- Thử lại Bước 1 với tài liệu khác.")
            if st.button("🔄 Quay lại Bước 1", key="ho_so_back_to_step1_empty"):
                st.session_state.ho_so_phase = 0
                st.rerun()
        else:
            render_ho_so_phase_1()

    if st.session_state.ho_so_phase >= 2:
        render_ho_so_phase_2()

    if st.session_state.ho_so_phase >= 3:
        render_ho_so_phase_3()