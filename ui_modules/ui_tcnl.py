import streamlit as st
import streamlit.components.v1 as components
import html
import json
import os
import time
import traceback
import uuid
import pandas as pd
import unicodedata
import concurrent.futures

from core.doc_processor import (
    tcnl_scan_criteria_and_limits,
    tcnl_generate_methods,
    tcnl_extract_monograph_name,
    safe_json_loads,
)
from core.word_exporter import node_4_generate_word
from core.key_manager import load_model_config, get_default_model_for_task
from core.ai_handler import (
    call_ai_engine,
    clean_translation_prefix,
    translate_text_to_bilingual,
    translate_text_to_vietnamese_only,
)

# Callbacks for bilingual translations to avoid StreamlitAPIException
def translate_new_crit_callback():
    name = st.session_state.get("tcnl_new_crit_name", "")
    limit = st.session_state.get("tcnl_new_crit_limit", "")
    if name:
        _def_p, _def_m = get_default_model_for_task("fast", provider_preference=st.session_state.get("tcnl_p3"))
        p3 = st.session_state.get("tcnl_p3") or _def_p
        m3 = st.session_state.get("tcnl_m3") or _def_m
        st.session_state["tcnl_new_crit_name"] = translate_text_to_bilingual(name, p3, m3, "criteria")
        st.session_state["tcnl_new_crit_limit"] = translate_text_to_bilingual(limit, p3, m3, "limit")

def translate_tcnl_crit_callback(idx):
    _def_p, _def_m = get_default_model_for_task("fast", provider_preference=st.session_state.get("tcnl_p3"))
    p3 = st.session_state.get("tcnl_p3") or _def_p
    m3 = st.session_state.get("tcnl_m3") or _def_m
    current_ten = st.session_state[f"tcnl_draft_ten_{idx}"]
    current_yc = st.session_state[f"tcnl_draft_yc_{idx}"]
    st.session_state[f"tcnl_draft_ten_{idx}"] = translate_text_to_bilingual(current_ten, p3, m3, "criteria")
    st.session_state[f"tcnl_draft_yc_{idx}"] = translate_text_to_bilingual(current_yc, p3, m3, "limit")

def translate_tcnl_pp_callback(idx):
    _def_p, _def_m = get_default_model_for_task("fast", provider_preference=st.session_state.get("tcnl_p3"))
    p3 = st.session_state.get("tcnl_p3") or _def_p
    m3 = st.session_state.get("tcnl_m3") or _def_m
    current_pp = st.session_state[f"tcnl_draft_pp_{idx}"]
    st.session_state[f"tcnl_draft_pp_{idx}"] = translate_text_to_bilingual(current_pp, p3, m3, "sop")

# Callbacks for SOP templates selection to avoid StreamlitAPIException
def on_sop_change_tcnl(idx):
    sel_key = f"tcnl_override_sop_{idx}"
    val = st.session_state.get(sel_key)
    if val and val != "-- Chọn phương pháp mẫu để ghi đè --":
        from ui_modules.ui_sop_library import load_sop_lib
        sop_library = load_sop_lib()
        if val in sop_library:
            st.session_state[f"tcnl_draft_pp_{idx}"] = sop_library[val].get("noi_dung_sop", "")
            # Reset selectbox to default
            st.session_state[sel_key] = "-- Chọn phương pháp mẫu để ghi đè --"

# Khai báo component kéo thả (Module level để tránh đăng ký lại nhiều lần gây lỗi load asset)
_parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_component_dir = os.path.join(_parent_dir, "core", "drag_drop_component")
_drag_drop_reorder = components.declare_component("drag_drop_reorder", path=_component_dir)

# =====================================================================
# TIỆN ÍCH: Chuẩn hóa tên chỉ tiêu để so sánh fuzzy
# =====================================================================
def _normalize_name(s):
    """Chuẩn hóa tên chỉ tiêu: lowercase, bỏ dấu, bỏ ký tự đặc biệt."""
    if not s: return ""
    import re
    import unicodedata
    
    # Thay thế chữ đ/Đ thành d/D để tránh bị xóa khi loại bỏ ký tự không thuộc a-z
    s = str(s).replace('đ', 'd').replace('Đ', 'd')
    
    nfkd = unicodedata.normalize('NFKD', s.lower().strip())
    s_clean = "".join([c for c in nfkd if not unicodedata.combining(c)])
    s_clean = re.sub(r'[^a-z0-9 ]', '', s_clean)
    s_clean = re.sub(r'\s+', ' ', s_clean).strip()
    
    # Từ điển đồng nghĩa rộng rãi cho Dược điển và COA/MOA
    synonyms = {
        "ham luong": "dinh luong",
        "assay": "dinh luong",
        "mat khoi luong do lam kho": "mat khoi luong do say",
        "mat khoi luong do say": "mat khoi luong do say",
        "loss on drying": "mat khoi luong do say",
        "drying": "mat khoi luong do say",
        "loss on ignition": "mat khoi luong do nung",
        "residue on ignition": "can sau nung",
        "sulfated ash": "tro sulfat",
        "heavy metals": "kim loai nang",
        "related substances": "tap chat lien quan",
        "related substance": "tap chat lien quan",
        "tap chat": "tap chat lien quan",
        "magnesi mg": "magnesium va kim loai kiem tho",
        "magnesi": "magnesium va kim loai kiem tho",
        "magnesium": "magnesium va kim loai kiem tho",
        "ferocyanid": "ferrocyanide",
        "ferocyanides": "ferrocyanide",
        "bromides": "bromide",
        "iodides": "iodide",
        "iode": "iodide",
        "iod": "iodide",
        "acidity or alkalinity": "gioi han acid kiem",
        "acid kiem": "gioi han acid kiem",
        "iron": "sat",
        "aluminium": "nhom",
        "appearance": "tinh chat",
        "characters": "tinh chat",
        "cam quan": "tinh chat",
        "ngoai quan": "tinh chat",
        "mo ta": "tinh chat",
        "description": "tinh chat",
        "do trong va mau sac": "do trong va mau sac",
        "do trong": "do trong va mau sac",
        "mau sac": "do trong va mau sac",
        "solubility": "do tan",
        "identification": "dinh tinh",
        "barium": "bari",
        "ammonium": "amoni",
        "sulfate": "sulfat",
        "sulfates": "sulfat",
        "sulphat": "sulfat",
        "sulphate": "sulfat",
        "sulphates": "sulfat",
        "chloride": "clorid",
        "arsenic": "asen",
        "lead": "chi",
        "zinc": "kem",
        "phosphate": "phosphat",
        "nitrite": "nitrit",
        # ---- Vi sinh / Nhiễm khuẩn --- tất cả variant map về cùng chuỗi chuẩn ----
        "microbial limits": "gioi han nhiem khuan vi sinh",
        "microbial limit": "gioi han nhiem khuan vi sinh",
        "microbiological purity": "gioi han nhiem khuan vi sinh",
        "microbiological examination": "gioi han nhiem khuan vi sinh",
        "microbial contamination": "gioi han nhiem khuan vi sinh",
        "gioi han nhiem khuan": "gioi han nhiem khuan vi sinh",
        "gioi han vi sinh": "gioi han nhiem khuan vi sinh",
        "kiem tra vi sinh": "gioi han nhiem khuan vi sinh",
        "nhiem khuan": "nhiem khuan vi sinh",
        "vi sinh vat": "nhiem khuan vi sinh",
    }
    
    for syn_key, syn_val in sorted(synonyms.items(), key=lambda x: len(x[0]), reverse=True):
        if syn_key in s_clean:
            s_clean = s_clean.replace(syn_key, syn_val)
            
    return s_clean.strip()

def _split_combined(name):
    """Tách chỉ tiêu gộp thành danh sách các chỉ tiêu đơn lẻ để đối chiếu."""
    if not name: return [name]
    import re
    # Chuyển về chữ thường để dễ bóc tách
    s = name.lower()
    # Tách theo các liên từ: " và ", " and ", " hoặc ", " or ", "/", "+", " va "
    parts = re.split(r'\bva\b|\band\b|\bhoac\b|\bor\b|/|\+', s)
    return [p.strip() for p in parts if p.strip()]

def _fuzzy_match_single(name1, name2):
    norm1 = _normalize_name(name1)
    norm2 = _normalize_name(name2)
    
    if not norm1 or not norm2:
        return False
        
    if norm1 == norm2:
        return True
        
    # Phân biệt rõ giữa chỉ tiêu chất rắn (tính chất/appearance) và chỉ tiêu dung dịch (appearance of solution / dung dịch)
    is_sol_1 = "solution" in norm1 or "dung dich" in norm1 or "do trong" in norm1 or "clarity" in norm1
    is_sol_2 = "solution" in norm2 or "dung dich" in norm2 or "do trong" in norm2 or "clarity" in norm2
    if is_sol_1 != is_sol_2:
        return False
        
    # Phân biệt rõ định tính và các chỉ tiêu giới hạn khác
    is_id_1 = "dinh tinh" in norm1 or "identification" in norm1
    is_id_2 = "dinh tinh" in norm2 or "identification" in norm2
    if is_id_1 != is_id_2:
        return False
        
    # Phân biệt rõ Định lượng chính (Assay) và Hàm lượng ion (Content of Ion)
    is_assay_1 = ("dinh luong" in norm1 or "assay" in norm1) and not any(ion in norm1 for ion in ["kali", "potassium", "natri", "sodium", "calci", "sat", "nhom", "zinc", "kem"])
    is_assay_2 = ("dinh luong" in norm2 or "assay" in norm2) and not any(ion in norm2 for ion in ["kali", "potassium", "natri", "sodium", "calci", "sat", "nhom", "zinc", "kem"])
    if is_assay_1 != is_assay_2:
        return False

    # Định lượng chung không được khớp fuzzy với Định lượng bằng HPLC
    if (norm1 == "dinh luong" and "hplc" in norm2) or (norm2 == "dinh luong" and "hplc" in norm1):
        return False
        
    words1 = set(norm1.split())
    words2 = set(norm2.split())
    
    # 1. Kiểm tra xung đột hậu tố chỉ định (a, b, c vs 1, 2, 3...)
    sub_tests = {"a", "b", "c", "d", "e", "f", "g", "1", "2", "3", "4", "5", "i", "ii", "iii", "iv", "v"}
    sub_tests_1 = words1 & sub_tests
    sub_tests_2 = words2 & sub_tests
    if sub_tests_1 != sub_tests_2:
        return False
        
    # 2. Kiểm tra xung đột chất/ion (ví dụ: sắt vs nhôm, bromide vs iodide)
    substances = {
        "sat", "nhom", "barium", "calci", "magnesium", "kem", "chi", "asen", 
        "bromide", "iodide", "chloride", "sulfate", "ammonium", "ferrocyanide",
        "phosphate", "nitrite", "bari", "clorid", "sulfat", "amoni", "phat", "zinc",
        "magnesi", "ferocyanid", "bromides", "iodides", "iron", "aluminium",
        "kali", "potassium", "natri", "sodium"
    }
    subs_1 = words1 & substances
    subs_2 = words2 & substances
    if subs_1 and subs_2 and subs_1 != subs_2:
        return False
    if (subs_1 and not subs_2) or (subs_2 and not subs_1):
        return False
        
    # 2.5. Kiểm tra xung đột giữa chỉ tiêu tro/nung và chỉ tiêu giới hạn thông thường
    ash_words = {"tro", "ash", "ignition", "nung", "can"}
    has_ash_1 = any(w in norm1 for w in ash_words)
    has_ash_2 = any(w in norm2 for w in ash_words)
    if has_ash_1 != has_ash_2:
        return False
        
    # 3. Loại bỏ từ nhiễu để so sánh cốt lõi
    def clean_noise(w_set):
        noise = {"gioi", "han", "chi", "tieu", "phep", "thu", "do", "ve", "cua"}
        return {w for w in w_set if w not in noise}
        
    core1 = clean_noise(words1)
    core2 = clean_noise(words2)
    
    if not core1 or not core2:
        return False
        
    if core1 == core2:
        return True
        
    if core1.issubset(core2) or core2.issubset(core1):
        return True
        
    overlap = len(core1 & core2)
    max_len = max(len(core1), len(core2))
    
    return (overlap / max_len) >= 0.75

def _fuzzy_match(name1, name2):
    """
    So sánh chính xác 2 tên chỉ tiêu để quyết định xem có gộp chúng làm một hay không.
    Hỗ trợ cả trường hợp một bên là chỉ tiêu gộp (ví dụ: "Bromides và Iodides").
    """
    parts1 = _split_combined(name1)
    parts2 = _split_combined(name2)
    
    if len(parts1) > 1 or len(parts2) > 1:
        if len(parts1) > 1:
            for p1 in parts1:
                if _fuzzy_match_single(p1, name2):
                    return True
        if len(parts2) > 1:
            for p2 in parts2:
                if _fuzzy_match_single(name1, p2):
                    return True
        return False
        
    return _fuzzy_match_single(name1, name2)

def _merge_related_substances_in_source(items):
    """
    Gộp các chỉ tiêu liên quan đến Tạp chất liên quan / Related substances 
    trong cùng một nguồn dữ liệu thành một chỉ tiêu duy nhất.
    """
    if not items:
        return []
    new_items = []
    related_items = []
    for item in items:
        ten = item.get("ten_chi_tieu", "").strip()
        norm = _normalize_name(ten)
        # Check if "tap chat lien quan" is in the normalized name
        if "tap chat lien quan" in norm:
            related_items.append(item)
        else:
            new_items.append(item)
            
    if related_items:
        # Find a suitable unified name
        unified_name = "Tạp chất liên quan"
        # If any of the items is exactly "Tạp chất liên quan" or "Related substances", use that exact casing
        for ri in related_items:
            t_orig = ri.get("ten_chi_tieu", "").strip()
            if t_orig.lower() in ["tạp chất liên quan", "related substances", "related substance", "tạp chất"]:
                unified_name = t_orig
                break
        
        if len(related_items) == 1:
            # If there's only 1 related substances item, rename its field to the unified name
            new_items.append({
                "ten_chi_tieu": unified_name,
                "gioi_han": related_items[0].get("gioi_han", "").strip()
            })
        else:
            limit_lines = []
            for ri in related_items:
                t_orig = ri.get("ten_chi_tieu", "").strip()
                lim_val = ri.get("gioi_han", "").strip()
                
                # Try to extract the sub-title (e.g. "Bất kỳ tạp chất đơn lẻ nào" from "Tạp chất liên quan - Bất kỳ tạp chất đơn lẻ nào")
                sub_title = ""
                for sep in [" - ", " -", "- ", "-", " : ", " :", ": ", ":"]:
                    if sep in t_orig:
                        parts = t_orig.split(sep, 1)
                        if "tap chat" in _normalize_name(parts[0]) or "related" in _normalize_name(parts[0]):
                            sub_title = parts[1].strip()
                            break
                if not sub_title:
                    sub_title = t_orig
                
                if sub_title:
                    sub_title = sub_title[0].upper() + sub_title[1:]
                
                limit_lines.append(f"- {sub_title}: {lim_val}")
            
            merged_limit = "\n".join(limit_lines)
            new_items.append({
                "ten_chi_tieu": unified_name,
                "gioi_han": merged_limit
            })
            
    return new_items

def _merge_identifications_in_source(items):
    """
    Gộp toàn bộ các chỉ tiêu liên quan đến Định tính / Identification
    (bao gồm Quy định nhóm thử Nhóm I/Nhóm II và các phép thử A, B, C, D...)
    trong cùng một nguồn dữ liệu thành DUY NHẤT một chỉ tiêu.
    """
    if not items:
        return []
    new_items = []
    id_items = []
    for item in items:
        ten = item.get("ten_chi_tieu", "").strip()
        norm = _normalize_name(ten)
        if "dinh tinh" in norm or "identification" in norm or "nhom dinh tinh" in norm or "quy dinh dinh tinh" in norm:
            id_items.append(item)
        else:
            new_items.append(item)
            
    if id_items:
        unified_name = "Định tính / Identification"
        
        if len(id_items) == 1:
            new_items.append({
                "ten_chi_tieu": unified_name,
                "gioi_han": id_items[0].get("gioi_han", "").strip()
            })
        else:
            import re
            group_lines = []
            test_items = []

            for item in id_items:
                t_orig = item.get("ten_chi_tieu", "").strip()
                lim_val = item.get("gioi_han", "").strip()
                norm_t = _normalize_name(t_orig)

                # Nhận diện nếu là dòng quy định phân nhóm (First/Second identification, Nhóm I/II...)
                if any(k in norm_t for k in ["quy dinh", "nhom", "first identification", "second identification", "group"]):
                    group_text = lim_val if lim_val else t_orig
                    if group_text and group_text not in group_lines:
                        group_lines.append(group_text)
                else:
                    test_items.append(item)

            def get_suffix(name):
                m = re.search(r'(?i)(?:định tính|identification)\s+([a-g1-9])', name)
                if m:
                    return m.group(1).upper()
                return name
            
            test_items_sorted = sorted(test_items, key=lambda x: get_suffix(x.get("ten_chi_tieu", "")))
            
            sub_lines = []
            for item in test_items_sorted:
                t_orig = item.get("ten_chi_tieu", "").strip()
                lim_val = item.get("gioi_han", "").strip()
                suffix = get_suffix(t_orig)
                if len(suffix) == 1:
                    sub_lines.append(f"- {suffix}: {lim_val}")
                else:
                    sub_lines.append(f"- {t_orig}: {lim_val}")
            
            full_parts = []
            if group_lines:
                full_parts.append("\n".join(group_lines))
            if sub_lines:
                full_parts.append("\n".join(sub_lines))
                
            merged_limit = "\n".join(full_parts)
            new_items.append({
                "ten_chi_tieu": unified_name,
                "gioi_han": merged_limit
            })
            
    return new_items


def _merge_microbial_limits_in_source(items):
    """
    Gộp các chỉ tiêu liên quan đến Giới hạn nhiễm khuẩn / Vi sinh / Microbial limits
    trong cùng một nguồn dữ liệu thành một chỉ tiêu duy nhất.
    """
    if not items:
        return []
    new_items = []
    microbial_items = []
    for item in items:
        ten = item.get("ten_chi_tieu", "").strip()
        norm = _normalize_name(ten)
        # Check if any microbial keywords are in the normalized name
        if "nhiem khuan" in norm or "vi sinh" in norm or "microbial" in norm or "microbiological" in norm:
            microbial_items.append(item)
        else:
            new_items.append(item)
            
    if microbial_items:
        # Luôn dùng tên chuẩn nhất quán để cross-source merge hoạt động
        # Kiểm tra ngôn ngữ: nếu có song ngữ thì giữ song ngữ, không thì dùng tiếng Việt
        has_bilingual = any("/" in mi.get("ten_chi_tieu", "") for mi in microbial_items)
        if has_bilingual:
            unified_name = "Giới hạn nhiễm khuẩn / Microbial limits"
        else:
            unified_name = "Giới hạn nhiễm khuẩn"
        
        if len(microbial_items) == 1:
            new_items.append({
                "ten_chi_tieu": unified_name,
                "gioi_han": microbial_items[0].get("gioi_han", "").strip()
            })
        else:
            limit_lines = []
            for mi in microbial_items:
                t_orig = mi.get("ten_chi_tieu", "").strip()
                lim_val = mi.get("gioi_han", "").strip()
                
                # Try to extract the sub-title (e.g. "Tổng số vi khuẩn hiếu khí" from "Giới hạn nhiễm khuẩn - Tổng số vi khuẩn hiếu khí")
                sub_title = ""
                for sep in [" - ", " -", "- ", "-", " : ", " :", ": ", ":"]:
                    if sep in t_orig:
                        parts = t_orig.split(sep, 1)
                        norm_part = _normalize_name(parts[0])
                        if any(k in norm_part for k in ["nhiem khuan", "vi sinh", "microbial", "microbiological"]):
                            sub_title = parts[1].strip()
                            break
                if not sub_title:
                    sub_title = t_orig
                
                if sub_title:
                    sub_title = sub_title[0].upper() + sub_title[1:]
                
                limit_lines.append(f"- {sub_title}: {lim_val}")
            
            merged_limit = "\n".join(limit_lines)
            new_items.append({
                "ten_chi_tieu": unified_name,
                "gioi_han": merged_limit
            })
            
    return new_items


def _match_name_to_master_tcnl(name, master_data):
    if not name: return None
    norm_name = _normalize_name(name)

    # 1. Từ điển Đồng nghĩa Dược học QC Chuẩn hóa (Pharma QC Synonym Thesaurus)
    # Khớp tức thì các chỉ tiêu cốt lõi bất kể ngôn ngữ (Anh/Việt/Hoa/Viết tắt)
    if norm_name in ["ph", "do ph", "acidity ph", "ph 2 2 3", "tinh acid ph", "do acid ph", "tinh acid va kiem ph"]:
        return "Độ pH / pH"
    if norm_name in ["mp", "melting point", "melting range", "nhiet do nong chay", "diem chay", "diem nong chay", "khoang nong chay"]:
        return "Nhiệt độ nóng chảy / Melting point"
    if norm_name in ["appearance", "description", "mo ta", "cam quan", "tinh chat", "ngoai quan"]:
        return "Cảm quan / Appearance"
    if norm_name in ["solubility", "do tan", "kha nang hoa tan"]:
        return "Độ tan / Solubility"
    if norm_name in ["loss on drying", "mat khoi luong do lam kho", "mat khoi luong do say", "do giam khoi luong do say"]:
        return "Mất khối lượng do làm khô / Loss on drying"
    if norm_name in ["sulfated ash", "residue on ignition", "tro sulfat", "can nung", "tro sunfat"]:
        return "Tro sulfat / Sulfated ash"
    if norm_name in ["related substances", "impurities", "organic volatile impurities", "tap chat lien quan", "tap chat", "tap chat huu co"]:
        return "Tạp chất liên quan / Related substances"
    if norm_name in ["residual solvents", "dung moi ton du", "dung moi"]:
        return "Dung môi tồn dư / Residual solvents"
    if norm_name in ["microbial limits", "microbiological purity", "gioi han nhiem khuan", "gioi han vi sinh", "do nhiem khuan"]:
        return "Giới hạn nhiễm khuẩn / Microbial limits"

    # 2. Phép thử hàm lượng ion/kim loại phụ (ví dụ: Hàm lượng Kali / Content of Potassium, Hàm lượng Natri)
    # Tuyệt đối giữ riêng, không được gộp vào Định lượng chính
    ion_keywords = ["kali", "potassium", "natri", "sodium", "calci", "calcium", "sat", "iron", "nhom", "aluminium", "zinc", "kem", "magnesi", "magnesium"]
    if any(k in norm_name for k in ["ham luong", "content of"]) and any(ion in norm_name for ion in ion_keywords) and not ("sorbate" in norm_name or "hoat chat" in norm_name):
        return name

    # 3. Phép thử Định lượng chính (Assay / Content of [Active substance])
    # Ví dụ: "Định lượng / Assay", "Định lượng (Hàm lượng Kali sorbat)", "Assay (Content of Potassium Sorbate)"
    if norm_name in ["dinh luong", "assay"] or (any(a in norm_name for a in ["dinh luong", "assay", "content of"]) and any(s in norm_name for s in ["sorbat", "sorbate", "hoat chat", "potassium sorbate"])):
        if "hplc" not in norm_name and "quang pho" not in norm_name:
            if "dinh_luong" in master_data:
                return master_data["dinh_luong"].get("ten_hien_thi", "Định lượng / Assay")
            return "Định lượng / Assay"

    # 4. Exact/Normalize match
    for ma_id, config in master_data.items():
        ten_hien_thi = config.get("ten_hien_thi", "")
        if _normalize_name(ten_hien_thi) == norm_name or norm_name == _normalize_name(ma_id):
            return config.get("ten_hien_thi", "")
        if "/" in ten_hien_thi:
            parts = [p.strip() for p in ten_hien_thi.split("/")]
            for p in parts:
                if _normalize_name(p) == norm_name:
                    return config.get("ten_hien_thi", "")

    # 5. Whole-Word matching (Tuyệt đối không so khớp substring chứa từ ngắn như 'ph' trong 'phòng')
    ash_words = {"tro", "ash", "ignition", "nung", "can"}
    has_ash_scanned = any(w in norm_name.split() for w in ash_words)
    
    substances = {
        "sat", "nhom", "barium", "calci", "magnesium", "kem", "chi", "asen", 
        "bromide", "iodide", "chloride", "sulfate", "ammonium", "ferrocyanide",
        "phosphate", "nitrite", "bari", "clorid", "sulfat", "amoni", "phat", "zinc",
        "magnesi", "ferocyanid", "bromides", "iodides", "iron", "aluminium",
        "kali", "potassium", "natri", "sodium"
    }
    words_scanned = set(norm_name.split())
    subs_scanned = words_scanned & substances

    # Bỏ qua so khớp nếu chuỗi quét quá ngắn (dưới 3 ký tự hoặc chỉ 1 từ đơn) để tránh nhầm lẫn
    if len(words_scanned) >= 2:
        for ma_id, config in master_data.items():
            ten_hien_thi = config.get("ten_hien_thi", "")
            norm_master = _normalize_name(ten_hien_thi)
            words_master = set(norm_master.split())
            
            is_id_scanned = "dinh tinh" in norm_name or "identification" in norm_name
            is_id_master = "dinh tinh" in norm_master or "identification" in norm_master
            if is_id_scanned != is_id_master:
                continue
                
            if norm_name == "dinh luong" and "hplc" in norm_master:
                continue

            subs_master = words_master & substances
            if subs_scanned != subs_master:
                continue
                
            has_ash_master = any(w in words_master for w in ash_words)
            if has_ash_scanned != has_ash_master:
                continue

            # Chỉ khớp nếu các từ cốt lõi bao hàm nhau hoàn toàn
            if words_scanned == words_master or (len(words_scanned) >= 2 and words_scanned.issubset(words_master)):
                return config.get("ten_hien_thi", "")
            
    # 6. Fuzzy matching using _fuzzy_match (Chỉ áp dụng cho tên từ 2 từ trở lên)
    if len(words_scanned) >= 2:
        for ma_id, config in master_data.items():
            ten_hien_thi = config.get("ten_hien_thi", "")
            if _fuzzy_match(name, ten_hien_thi):
                return config.get("ten_hien_thi", "")
    return None


def _merge_criteria_union(source_data_dict):
    """Gộp tất cả tên chỉ tiêu từ nhiều nguồn thành danh sách hợp nhất.
    source_data_dict: {"Dược điển": [...], "COA": [...], ...}
    
    Trả về:
    - unified_names: ["Tính chất", "Định tính", ...]
    - source_map: {"Tính chất": {"Dược điển": "Bột trắng...", "COA": "White powder..."}}
    """
    unified_names = []
    source_map = {}  # {unified_name: {source_label: gioi_han}}
    
    # Ưu tiên duyệt "Dược điển" trước để làm chuẩn
    def sort_key(k):
        kl = k.lower()
        if "dược điển" in kl: return 0
        if "tiêu chuẩn" in kl: return 1
        if "coa" in kl: return 2
        return 3
        
    sorted_sources = sorted(source_data_dict.keys(), key=sort_key)
    
    for source_label in sorted_sources:
        criteria_list = _merge_related_substances_in_source(source_data_dict[source_label])
        criteria_list = _merge_identifications_in_source(criteria_list)
        criteria_list = _merge_microbial_limits_in_source(criteria_list)
        for item in criteria_list:
            ten = item.get("ten_chi_tieu", "").strip()
            gioi_han = item.get("gioi_han", "").strip()
            if not ten: continue
            
            # Tìm xem tên này đã có trong danh sách hợp nhất chưa (fuzzy match)
            matched_names = []
            for existing_name in unified_names:
                if _fuzzy_match(ten, existing_name):
                    matched_names.append(existing_name)
            
            if matched_names:
                for matched_name in matched_names:
                    # Ghi chú nếu tài liệu phụ gộp chỉ tiêu (ví dụ: Bromides và Iodides)
                    is_gop = ("và" in ten.lower() or "and" in ten.lower() or "hoac" in ten.lower() or "or" in ten.lower() or "/" in ten or "+" in ten)
                    if is_gop and len(matched_names) >= 1 and ten.lower() != matched_name.lower() and "dược điển" not in source_label.lower():
                        source_map[matched_name][source_label] = f"{gioi_han} (Ghi chú {source_label} gộp: {ten})"
                    else:
                        source_map[matched_name][source_label] = gioi_han
            else:
                unified_names.append(ten)
                source_map[ten] = {source_label: gioi_han}
    
    return unified_names, source_map


def _evaluate_comparison_decision(dd_val, coa_val):
    """
    Đánh giá độ nghiêm ngặt và đề xuất quyết định giữa Dược điển vs COA.
    Trả về tuple: (badge_text, recommendation_text, tightest_val, status_code)
    """
    dd_str = str(dd_val or "").strip()
    coa_str = str(coa_val or "").strip()

    if not dd_str and not coa_str:
        return ("⚪ Không có dữ liệu", "Không có dữ liệu đối chiếu", "", "none")

    if dd_str and not coa_str:
        return (
            "🔵 Chỉ có Dược điển",
            "Chỉ tiêu quy định trong Dược điển nhưng thiếu trên COA. Bắt buộc kiểm nghiệm thêm tại Lab.",
            dd_str,
            "dd_only"
        )

    if coa_str and not dd_str:
        return (
            "🟣 Chỉ có COA",
            "Chỉ tiêu kiểm soát riêng của Nhà sản xuất (không có trong Dược điển). Cân nhắc đưa vào TCCS.",
            coa_str,
            "coa_only"
        )

    # Cả hai bên đều có dữ liệu
    norm_dd = _normalize_name(dd_str)
    norm_coa = _normalize_name(coa_str)

    if norm_dd == norm_coa or dd_str.lower() == coa_str.lower():
        return (
            "🟢 Tương đương",
            "Mức tiêu chuẩn giữa Dược điển và COA đồng nhất.",
            dd_str,
            "equivalent"
        )

    # 1. Trích xuất khoảng phần trăm (vd: 98.0 - 102.0% vs 98.0 - 101.0% hoặc 98.0% đến 102.0%)
    import re
    nums_dd = [float(x.replace(',', '.')) for x in re.findall(r'\b\d+(?:[.,]\d+)?\b', dd_str)]
    nums_coa = [float(x.replace(',', '.')) for x in re.findall(r'\b\d+(?:[.,]\d+)?\b', coa_str)]

    if len(nums_dd) >= 2 and len(nums_coa) >= 2:
        low_dd, high_dd = min(nums_dd[0], nums_dd[1]), max(nums_dd[0], nums_dd[1])
        low_coa, high_coa = min(nums_coa[0], nums_coa[1]), max(nums_coa[0], nums_coa[1])

        # Kiểm tra nếu là khoảng số định lượng/hàm lượng (ví dụ 90-110 hoặc 24-28)
        if (low_dd > 1.0 and low_coa > 1.0) and abs(low_dd - low_coa) < 20:
            if low_coa >= low_dd and high_coa <= high_dd and (low_coa > low_dd or high_coa < high_dd):
                return (
                    "🟡 COA nghiêm ngặt hơn",
                    f"COA ({low_coa}–{high_coa}%) có khoảng hẹp hơn Dược điển ({low_dd}–{high_dd}%). Khuyến nghị chọn COA để nâng cao chất lượng.",
                    coa_str,
                    "coa_stricter"
                )
            elif low_coa <= low_dd and high_coa >= high_dd and (low_coa < low_dd or high_coa > high_dd):
                return (
                    "🔴 COA nới lỏng hơn",
                    f"⚠️ CẢNH BÁO: COA ({low_coa}–{high_coa}%) rộng hơn Dược điển ({low_dd}–{high_dd}%)! Bắt buộc chọn mức Dược điển.",
                    dd_str,
                    "coa_looser"
                )
            elif low_coa == low_dd and high_coa == high_dd:
                return (
                    "🟢 Tương đương",
                    f"Khoảng hàm lượng hai bên đồng nhất ({low_dd}–{high_dd}%).",
                    dd_str,
                    "equivalent"
                )

    # 2. Trích xuất mức giới hạn tối đa / tối thiểu (vd: <= 0.1% vs <= 0.15% hoặc NMT 10 ppm vs NMT 2 ppm)
    max_pattern = r'(?:không quá|not more than|nmt|\u2264|<=|<)\s*(\d+(?:[.,]\d+)?)\s*(%|ppm|mg/kg|ug/g)?'
    m_max_dd = re.findall(max_pattern, dd_str.lower())
    m_max_coa = re.findall(max_pattern, coa_str.lower())

    if m_max_dd and m_max_coa:
        try:
            val_dd = float(m_max_dd[0][0].replace(',', '.'))
            val_coa = float(m_max_coa[0][0].replace(',', '.'))
            unit_dd = m_max_dd[0][1]
            unit_coa = m_max_coa[0][1]

            if unit_dd == unit_coa or not unit_dd or not unit_coa:
                if val_coa < val_dd:
                    return (
                        "🟡 COA nghiêm ngặt hơn",
                        f"COA (≤ {val_coa}{unit_coa}) thấp hơn Dược điển (≤ {val_dd}{unit_dd}). Khuyến nghị chọn mức COA.",
                        coa_str,
                        "coa_stricter"
                    )
                elif val_coa > val_dd:
                    return (
                        "🔴 COA nới lỏng hơn",
                        f"⚠️ CẢNH BÁO: COA cho phép mức tạp (≤ {val_coa}) cao hơn Dược điển (≤ {val_dd})! Bắt buộc chọn Dược điển.",
                        dd_str,
                        "coa_looser"
                    )
                elif val_coa == val_dd:
                    return (
                        "🟢 Tương đương",
                        f"Mức giới hạn hai bên bằng nhau (≤ {val_dd}{unit_dd}).",
                        dd_str,
                        "equivalent"
                    )
        except Exception:
            pass

    return (
        "🔍 Khác biệt mô tả",
        "Có sự khác biệt trong cách diễn đạt hoặc điều kiện kèm theo. Vui lòng đối chiếu văn bản gốc.",
        dd_str if dd_str else coa_str,
        "diff_text"
    )


def _highlight_keywords_in_text(text, keywords):
    """Làm nổi bật các từ khóa trong văn bản HTML."""
    raw = str(text or "")
    if not raw or not keywords:
        return html.escape(raw, quote=True)

    import re

    valid_kws = [str(kw).strip() for kw in keywords if kw and len(str(kw).strip()) >= 2]
    valid_kws = sorted(list(set(valid_kws)), key=lambda x: len(x), reverse=True)[:12]
    if not valid_kws:
        return html.escape(raw, quote=True)

    pattern = re.compile("|".join(re.escape(kw) for kw in valid_kws), re.IGNORECASE)
    parts = []
    last = 0
    for m in pattern.finditer(raw):
        if m.start() > last:
            parts.append(html.escape(raw[last:m.start()], quote=True))
        parts.append(
            "<mark style='background-color: #ffe066; color: #1d1d1f; font-weight: 600; padding: 1px 4px; border-radius: 3px;'>"
            + html.escape(m.group(0), quote=True)
            + "</mark>"
        )
        last = m.end()
    if last < len(raw):
        parts.append(html.escape(raw[last:], quote=True))
    return "".join(parts)


def _extract_relevant_snippets(text, keywords, max_snippets=2):
    """
    Trích xuất các đoạn văn bản trọng tâm liên quan đến keywords,
    loại bỏ các dòng rác header/footer của Dược điển và OCR.
    """
    if not text:
        return []
    lines = text.split("\n")
    cleaned_lines = []
    
    ignore_prefixes = (
        "status:", "docid:", "doi:", "doi ref:", "©", "do not distribute",
        "official date:", "document type:", "auxiliary information", "usp-nf",
        "pharmacopeial forum", "expert committee", "reference standard",
        "parsmatafs", "detcripriort", "fflbraflim"
    )
    
    for l in lines:
        l_str = l.strip()
        if not l_str:
            continue
        l_low = l_str.lower()
        if any(l_low.startswith(p) for p in ignore_prefixes):
            continue
        cleaned_lines.append(l_str)
        
    valid_kws = [kw.strip() for kw in keywords if kw and len(kw.strip()) >= 3]
    if not valid_kws:
        return ["\n".join(cleaned_lines[:5])] if cleaned_lines else []
        
    norm_kws = [_normalize_name(kw) for kw in valid_kws]
    
    matched_chunks = []
    i = 0
    while i < len(cleaned_lines):
        line = cleaned_lines[i]
        norm_l = _normalize_name(line)
        if any(kw in norm_l for kw in norm_kws):
            # Lấy context: 1 dòng trước và 3 dòng sau
            start_idx = max(0, i - 1)
            end_idx = min(len(cleaned_lines), i + 4)
            chunk = "\n".join(cleaned_lines[start_idx:end_idx])
            matched_chunks.append(chunk)
            i = end_idx  # Skip forward to avoid overlapping chunks
        else:
            i += 1
            
    if not matched_chunks:
        return ["\n".join(cleaned_lines[:4])] if cleaned_lines else []
    return matched_chunks[:max_snippets]


# =====================================================================
# UI HELPERS
# =====================================================================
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


def _on_tcnl_card_chk_change(row_id: str):
    df = st.session_state.get("tcnl_comparison_df")
    if df is None or df.empty or "_row_id" not in df.columns:
        return
    mask = df["_row_id"].astype(str) == str(row_id)
    if mask.any():
        df.loc[mask, "✅ Chốt"] = bool(st.session_state.get(f"chk_crit_card_{row_id}", True))


def _on_tcnl_card_txt_change(row_id: str):
    df = st.session_state.get("tcnl_comparison_df")
    if df is None or df.empty or "_row_id" not in df.columns:
        return
    mask = df["_row_id"].astype(str) == str(row_id)
    if mask.any():
        df.loc[mask, "Giới hạn chốt"] = st.session_state.get(f"txt_crit_final_{row_id}", "")


def _on_tcnl_apply_single_limit(row_id: str, new_val: str):
    df = st.session_state.get("tcnl_comparison_df")
    if df is None or df.empty or "_row_id" not in df.columns:
        return
    mask = df["_row_id"].astype(str) == str(row_id)
    if mask.any():
        df.loc[mask, "Giới hạn chốt"] = new_val
    st.session_state[f"txt_crit_final_{row_id}"] = str(new_val)
    st.session_state["_tcnl_editor_ver"] = st.session_state.get("_tcnl_editor_ver", 0) + 1


def _on_tcnl_delete_card(row_id: str):
    df = st.session_state.get("tcnl_comparison_df")
    if df is None or df.empty or "_row_id" not in df.columns:
        return
    df_new = df[df["_row_id"].astype(str) != str(row_id)].copy().reset_index(drop=True)
    for i in range(len(df_new)):
        df_new.at[i, "STT"] = i + 1
    st.session_state.tcnl_comparison_df = df_new
    st.session_state.pop(f"chk_crit_card_{row_id}", None)
    st.session_state.pop(f"txt_crit_final_{row_id}", None)
    st.session_state["_tcnl_editor_ver"] = st.session_state.get("_tcnl_editor_ver", 0) + 1


def _on_tcnl_apply_bulk_mode(mode: str):
    _sync_comparison_editor_data()
    df_curr = _ensure_row_ids(st.session_state.get("tcnl_comparison_df"))
    if df_curr is None or df_curr.empty:
        return
    df_curr = df_curr.copy()
    if mode == "tightest":
        for idx in range(len(df_curr)):
            tight = df_curr.at[idx, "_tightest_limit"] if "_tightest_limit" in df_curr.columns else ""
            if tight:
                df_curr.at[idx, "Giới hạn chốt"] = tight
                rid = str(df_curr.at[idx, "_row_id"])
                st.session_state[f"txt_crit_final_{rid}"] = str(tight)
        st.session_state["_tcnl_quick_notice"] = ("success", "✅ Đã áp dụng mức giới hạn nghiêm ngặt nhất cho toàn bộ chỉ tiêu!")
    elif mode == "dd" and "Dược điển" in df_curr.columns:
        for idx in range(len(df_curr)):
            dd_v = df_curr.at[idx, "Dược điển"]
            if pd.notna(dd_v) and str(dd_v).strip() and str(dd_v).strip() != "Nhập thủ công":
                df_curr.at[idx, "Giới hạn chốt"] = dd_v
                rid = str(df_curr.at[idx, "_row_id"])
                st.session_state[f"txt_crit_final_{rid}"] = str(dd_v)
        st.session_state["_tcnl_quick_notice"] = ("info", "📘 Đã đồng bộ tất cả theo mức quy định của Dược điển!")
    elif mode == "coa" and "COA" in df_curr.columns:
        for idx in range(len(df_curr)):
            coa_v = df_curr.at[idx, "COA"]
            if pd.notna(coa_v) and str(coa_v).strip() and str(coa_v).strip() != "Nhập thủ công":
                df_curr.at[idx, "Giới hạn chốt"] = coa_v
                rid = str(df_curr.at[idx, "_row_id"])
                st.session_state[f"txt_crit_final_{rid}"] = str(coa_v)
        st.session_state["_tcnl_quick_notice"] = ("warning", "📙 Đã đồng bộ tất cả theo mức phiếu kiểm nghiệm COA!")
    st.session_state.tcnl_comparison_df = df_curr
    st.session_state["_tcnl_editor_ver"] = st.session_state.get("_tcnl_editor_ver", 0) + 1

# =====================================================================
# PHASE 2: BẢNG SO SÁNH ĐA NGUỒN
# =====================================================================
def _find_matched_sop(criteria_name, sop_library):
    if not criteria_name or not sop_library:
        return None
    norm_name = _normalize_name(criteria_name)
    for sop_id, sop_data in sop_library.items():
        keywords = sop_data.get("tu_khoa_khoi_tao", [])
        for kw in keywords:
            norm_kw = _normalize_name(kw)
            if norm_kw and norm_kw in norm_name:
                return sop_id
    return None

def sync_comparison_editor_callback():
    ver = st.session_state.get("_tcnl_editor_ver", 0)
    editor_key = f"tcnl_comparison_editor_{ver}"
    editor_state = st.session_state.get(editor_key, None)
    if not editor_state:
        return

    edited_rows = editor_state.get("edited_rows", {})
    deleted_rows_raw = editor_state.get("deleted_rows", [])
    added_rows = editor_state.get("added_rows", [])
    if not edited_rows and not deleted_rows_raw and not added_rows:
        return

    df = _ensure_row_ids(st.session_state.tcnl_comparison_df).copy()
    source_labels = st.session_state.get("tcnl_source_labels", ["Dược điển", "COA"])

    # 1. Apply edits
    for idx_str, changes in edited_rows.items():
        idx = int(idx_str)
        if 0 <= idx < len(df):
            rid = str(df.at[idx, "_row_id"])
            for col, val in changes.items():
                df.at[idx, col] = val
                if col == "Giới hạn chốt":
                    st.session_state[f"txt_crit_final_{rid}"] = "" if val is None else str(val)
                elif col == "✅ Chốt":
                    st.session_state[f"chk_crit_card_{rid}"] = bool(val)

    # 2. Apply deletes
    deleted_rows = sorted(deleted_rows_raw, reverse=True)
    for idx in deleted_rows:
        if 0 <= idx < len(df):
            rid = str(df.at[idx, "_row_id"])
            st.session_state.pop(f"chk_crit_card_{rid}", None)
            st.session_state.pop(f"txt_crit_final_{rid}", None)
            df = df.drop(df.index[idx])
    df = df.reset_index(drop=True)

    # 3. Apply adds
    for row in added_rows:
        if not df.empty:
            next_stt = int(df["STT"].max()) + 1
        else:
            next_stt = 1

        new_row = {
            "_row_id": str(uuid.uuid4()),
            "STT": next_stt,
            "Tên Chỉ Tiêu": row.get("Tên Chỉ Tiêu") or "",
            "✅ Chốt": row.get("✅ Chốt") if row.get("✅ Chốt") is not None else True,
            "Giới hạn chốt": row.get("Giới hạn chốt") or "",
            "Đánh giá & Khuyến nghị": "Nhập thủ công",
            "_recommendation": "Chỉ tiêu do người dùng bổ sung thủ công.",
            "_tightest_limit": row.get("Giới hạn chốt") or "",
            "_status_code": "manual"
        }
        for src in source_labels:
            new_row[src] = row.get(src) or "Nhập thủ công"

        df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)

    # Recalculate STT column to keep sequence clean and contiguous
    for idx in range(len(df)):
        df.at[idx, "STT"] = idx + 1

    st.session_state.tcnl_comparison_df = df
    st.session_state["_tcnl_editor_ver"] = ver + 1
    st.session_state.pop(editor_key, None)

def _sync_comparison_editor_data():
    sync_comparison_editor_callback()

def render_tcnl_phase_comparison():
    """Hiển thị bảng so sánh đa nguồn cho user tích chọn."""
    st.divider()
    
    # Khởi tạo subphase
    if "tcnl_chot_done" not in st.session_state:
        st.session_state.tcnl_chot_done = False
    if "tcnl_sop_done" not in st.session_state:
        st.session_state.tcnl_sop_done = False

    st.session_state.tcnl_comparison_df = _ensure_row_ids(st.session_state.tcnl_comparison_df)
    comparison_df = st.session_state.tcnl_comparison_df
    source_labels = st.session_state.tcnl_source_labels

    # Load SOP Library
    from ui_modules.ui_sop_library import load_sop_lib
    sop_library = load_sop_lib()

    if not st.session_state.tcnl_chot_done:
        st.markdown("<h3 style='color: #0071e3;'>📊 Bước 2a: Đối Chiếu, Đánh Giá & Chốt Giới Hạn</h3>", unsafe_allow_html=True)
        st.info("Hệ thống đã tự động so sánh mức độ nghiêm ngặt giữa **Dược điển** và **COA**. Bạn có thể sử dụng thanh công cụ chọn nhanh bên dưới hoặc xem đối chiếu trực tiếp văn bản gốc để đưa ra quyết định.")
        
        # ── 1. THỐNG KÊ MA TRẬN ĐÁNH GIÁ (Decision Summary Cards) ──
        if "Đánh giá & Khuyến nghị" in comparison_df.columns:
            counts = comparison_df["Đánh giá & Khuyến nghị"].value_counts()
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
        quick_notice = st.session_state.pop("_tcnl_quick_notice", None)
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
                key="btn_tcnl_tightest",
                use_container_width=True,
                help="Tự động áp dụng giới hạn có khoảng hẹp hơn / mức tạp thấp hơn giữa Dược điển và COA",
                on_click=_on_tcnl_apply_bulk_mode,
                args=("tightest",),
            )
        with b_c2:
            st.button(
                "📘 Theo Dược điển",
                key="btn_tcnl_all_dd",
                use_container_width=True,
                help="Áp dụng toàn bộ giới hạn theo quy định Dược điển",
                on_click=_on_tcnl_apply_bulk_mode,
                args=("dd",),
            )
        with b_c3:
            st.button(
                "📙 Theo COA",
                key="btn_tcnl_all_coa",
                use_container_width=True,
                help="Áp dụng toàn bộ giới hạn theo phiếu kiểm nghiệm COA",
                on_click=_on_tcnl_apply_bulk_mode,
                args=("coa",),
            )
        with b_c4:
            if st.button("🔍 AI Quét bù chỉ tiêu sót", key="btn_tcnl_ai_audit", use_container_width=True, help="AI sẽ rà soát lại toàn bộ tài liệu gốc theo từng dòng để phát hiện và bổ sung bất kỳ chỉ tiêu nào bị bỏ sót"):
                _sync_comparison_editor_data()
                with st.spinner("🔍 AI đang kiểm toán lại toàn bộ tài liệu gốc để tìm các chỉ tiêu bị bỏ sót..."):
                    try:
                        _def_p2, _def_m2 = get_default_model_for_task("extraction", provider_preference=st.session_state.get("tcnl_p2"))
                        p2 = st.session_state.get("tcnl_p2") or _def_p2
                        m2 = st.session_state.get("tcnl_m2") or _def_m2
                        g_keys = st.session_state.get("google_api_keys", []) if p2 == "Google API" else None
                        o_keys = st.session_state.get("openai_api_keys", []) if p2 == "OpenAI" else None
                        bilingual = st.session_state.get("tcnl_bilingual", False)
                        files_by_source = st.session_state.get("tcnl_files_by_source", {})
                        
                        df_curr = _ensure_row_ids(st.session_state.tcnl_comparison_df).copy()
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
                                p2, m2, g_keys, o_keys, is_json=True, temperature=0.0, files=f_data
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

                                norm_t = _normalize_name(t_name)
                                if not any(_normalize_name(x) == norm_t for x in df_curr["Tên Chỉ Tiêu"]):
                                    new_row = {
                                        "_row_id": str(uuid.uuid4()),
                                        "STT": len(df_curr) + 1,
                                        "Tên Chỉ Tiêu": t_name,
                                        "✅ Chốt": True,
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
                                st.session_state.tcnl_comparison_df = df_curr
                                st.session_state["_tcnl_editor_ver"] = st.session_state.get("_tcnl_editor_ver", 0) + 1
                                st.success(f"🎉 AI đã rà soát và bổ sung thành công {len(added_names)} chỉ tiêu bị sót: {', '.join(added_names)}")
                                time.sleep(1.5)
                                st.rerun()
                            else:
                                st.info("✅ AI đã kiểm tra toàn bộ tài liệu: Tất cả chỉ tiêu đều đã được bóc tách đầy đủ!")
                        else:
                            st.info("✅ AI đã kiểm tra toàn bộ tài liệu: Không phát hiện chỉ tiêu nào bị bỏ sót!")
                    except Exception as e_aud_ui:
                        st.error(f"⚠️ Lỗi kiểm toán: {str(e_aud_ui)}")

        st.markdown("<div style='margin-top: 15px;'></div>", unsafe_allow_html=True)
        
        # ── 3. BẢNG SO SÁNH (HỖ TRỢ XUỐNG DÒNG ĐẦY ĐỦ & BẢNG LƯỚI) ──
        c_mode_hdr, c_mode_ctrl = st.columns([1.8, 2.2])
        with c_mode_hdr:
            st.markdown("<div style='font-size: 15px; font-weight: 700; color: var(--apple-text-main); padding-top: 6px;'>📑 Bảng Đối Chiếu & Chốt Tiêu Chuẩn</div>", unsafe_allow_html=True)
        with c_mode_ctrl:
            tbl_view_mode = st.radio(
                "Chế độ hiển thị bảng:",
                options=["📑 Xuống dòng đầy đủ (Xem chi tiết 100%)", "📊 Bảng lưới gọn (Grid Editor)"],
                horizontal=True,
                key="tcnl_table_display_mode",
                label_visibility="collapsed"
            )

        st.markdown("<div style='margin-top: 10px;'></div>", unsafe_allow_html=True)

        if tbl_view_mode == "📑 Xuống dòng đầy đủ (Xem chi tiết 100%)":
            # Đồng bộ dữ liệu từ Grid sang Card View trước khi render
            _sync_comparison_editor_data()
            
            # ── CHẾ ĐỘ XEM ĐẦY ĐỦ XUỐNG DÒNG (NATIVE SPACIOUS CARD VIEW) ──
            st.caption("💡 Chế độ xem chi tiết: Các ô nội dung tự động xuống dòng và mở rộng linh hoạt, giúp bạn đọc và chỉnh sửa dễ dàng toàn bộ phép thử (nhóm định tính, tạp chất, vi sinh...).")
            
            # Thanh công cụ & Nút Thêm Chỉ Tiêu Mới Nổi Bật
            c_tb_left, c_tb_right = st.columns([3, 1.5])
            with c_tb_left:
                st.markdown("<div style='font-size: 14px; font-weight: 700; color: #1e293b; padding-top: 6px;'>📋 Danh Sách Các Thẻ Chỉ Tiêu:</div>", unsafe_allow_html=True)
            with c_tb_right:
                show_add_card = st.toggle("➕ Thêm chỉ tiêu mới", value=False, key="tcnl_toggle_add_card")

            # Khung Thêm Chỉ Tiêu Mới Mở Rộng Rõ Ràng
            if show_add_card:
                with st.container(border=True):
                    st.markdown("<div style='font-size: 15px; font-weight: 700; color: #0284c7; margin-bottom: 8px;'>➕ NHẬP CHỈ TIÊU MỚI BỔ SUNG</div>", unsafe_allow_html=True)
                    st.caption("Nhập các chỉ tiêu kiểm nghiệm đặc thù (như Giới hạn nhiễm khuẩn, Độ mịn, Điểm chảy...). Chỉ tiêu sẽ lập tức được chèn vào danh sách.")
                    
                    c_add_name, c_add_chk = st.columns([3.5, 1.5])
                    with c_add_name:
                        new_add_name = st.text_input("Tên chỉ tiêu mới (* Bắt buộc):", key="tcnl_card_add_name_inp", placeholder="Ví dụ: Giới hạn nhiễm khuẩn, Độ mịn...")
                    with c_add_chk:
                        new_add_chk = st.checkbox("Đưa vào tiêu chuẩn", value=True, key="tcnl_card_add_chk_inp")
                        
                    c_add_dd, c_add_coa = st.columns(2)
                    with c_add_dd:
                        new_add_dd = st.text_area("Quy định Dược điển (nếu có):", key="tcnl_card_add_dd_inp", placeholder="Nội dung Dược điển...")
                    with c_add_coa:
                        new_add_coa = st.text_area("Quy định COA NSX (nếu có):", key="tcnl_card_add_coa_inp", placeholder="Nội dung COA...")
                        
                    new_add_final = st.text_area("Giới hạn chốt cho TCCS (* Bắt buộc):", key="tcnl_card_add_final_inp", placeholder="Nhập giới hạn chốt...")
                    
                    if st.button("💾 Lưu & Thêm Chỉ Tiêu Này Vào Danh Sách", type="primary", use_container_width=True, key="btn_card_save_new_crit"):
                        if not new_add_name.strip():
                            st.error("⚠️ Vui lòng nhập tên chỉ tiêu trước khi lưu!")
                        else:
                            df_curr = _ensure_row_ids(st.session_state.tcnl_comparison_df).copy()
                            next_stt = len(df_curr) + 1
                            new_row_dict = {
                                "_row_id": str(uuid.uuid4()),
                                "STT": next_stt,
                                "Tên Chỉ Tiêu": new_add_name.strip(),
                                "✅ Chốt": new_add_chk,
                                "Giới hạn chốt": new_add_final.strip() or new_add_name.strip(),
                                "Đánh giá & Khuyến nghị": "Nhập thủ công",
                                "Dược điển": new_add_dd.strip() or "Nhập thủ công",
                                "COA": new_add_coa.strip() or "Nhập thủ công",
                                "_recommendation": "Chỉ tiêu do người dùng bổ sung thủ công.",
                                "_tightest_limit": new_add_final.strip(),
                                "_status_code": "manual"
                            }
                            for src in source_labels:
                                if src not in new_row_dict:
                                    new_row_dict[src] = "Nhập thủ công"
                            
                            st.session_state.tcnl_comparison_df = pd.concat([df_curr, pd.DataFrame([new_row_dict])], ignore_index=True)
                            st.session_state["_tcnl_editor_ver"] = st.session_state.get("_tcnl_editor_ver", 0) + 1
                            st.success(f"✅ Đã thêm thành công chỉ tiêu #{next_stt}. {new_add_name.strip()}!")
                            st.rerun()

            st.markdown("<div style='margin-top: 10px;'></div>", unsafe_allow_html=True)

            df_curr = _ensure_row_ids(st.session_state.tcnl_comparison_df)
            st.session_state.tcnl_comparison_df = df_curr

            for idx in range(len(df_curr)):
                row = df_curr.iloc[idx]
                row_id = str(row["_row_id"])
                stt = row.get("STT", idx + 1)
                ten_ct = row.get("Tên Chỉ Tiêu", "")
                dd_val = str(row.get("Dược điển", "") or "").strip()
                coa_val = str(row.get("COA", "") or "").strip()
                eval_badge = row.get("Đánh giá & Khuyến nghị", "")
                is_checked = bool(row.get("✅ Chốt", True))
                final_val = str(row.get("Giới hạn chốt", "") or "").strip()

                esc_stt = html.escape(str(stt), quote=True)
                esc_ten_ct = html.escape(str(ten_ct), quote=True) if ten_ct else "— (Chưa đặt tên) —"
                esc_eval_badge = html.escape(str(eval_badge or ""), quote=True)
                esc_dd_val = html.escape(str(dd_val), quote=True)
                esc_coa_val = html.escape(str(coa_val), quote=True)

                # Card Container viền chuẩn Streamlit (Tuyệt đối không đè khung hay lộn xộn)
                with st.container(border=True):
                    # 1. HEADER CARD: TÊN CHỈ TIÊU & ĐÁNH GIÁ
                    c_hdr_title, c_hdr_badge = st.columns([3.2, 1.8])
                    with c_hdr_title:
                        st.markdown(f"<div style='font-size: 16px; font-weight: 700; color: #0f172a; padding: 2px 0;'>#{esc_stt}. {esc_ten_ct}</div>", unsafe_allow_html=True)
                    with c_hdr_badge:
                        st.markdown(f"<div style='text-align: right; font-size: 13px;'>{esc_eval_badge}</div>", unsafe_allow_html=True)
                    
                    st.markdown("<hr style='margin: 8px 0 14px 0; border: none; border-top: 1px solid #f1f5f9;'>", unsafe_allow_html=True)

                    # 2. TẦNG 1: SO SÁNH SONG SONG DƯỢC ĐIỂN ⟷ COA (50% / 50%)
                    c_dd, c_coa = st.columns(2)
                    with c_dd:
                        st.markdown("<div style='font-size: 13px; font-weight: 700; color: #0284c7; margin-bottom: 6px;'>📘 DƯỢC ĐIỂN</div>", unsafe_allow_html=True)
                        if dd_val and dd_val != "Nhập thủ công":
                            st.markdown(f"<div style='background: #f0f9ff; border: 1px solid #bae6fd; border-radius: 8px; padding: 12px 14px; font-size: 13.5px; color: #0369a1; white-space: pre-wrap; line-height: 1.6;'>{esc_dd_val}</div>", unsafe_allow_html=True)
                        else:
                            st.markdown("<div style='background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 8px; padding: 12px 14px; font-size: 13px; color: #94a3b8;'>— Không có quy định trong Dược điển —</div>", unsafe_allow_html=True)
                    
                    with c_coa:
                        st.markdown("<div style='font-size: 13px; font-weight: 700; color: #ea580c; margin-bottom: 6px;'>📙 COA NHÀ SẢN XUẤT</div>", unsafe_allow_html=True)
                        if coa_val and coa_val != "Nhập thủ công":
                            st.markdown(f"<div style='background: #fff7ed; border: 1px solid #fed7aa; border-radius: 8px; padding: 12px 14px; font-size: 13.5px; color: #c2410c; white-space: pre-wrap; line-height: 1.6;'>{esc_coa_val}</div>", unsafe_allow_html=True)
                        else:
                            st.markdown("<div style='background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 8px; padding: 12px 14px; font-size: 13px; color: #94a3b8;'>— Không có trên COA —</div>", unsafe_allow_html=True)

                    # 3. TẦNG 2: GIỚI HẠN CHỐT CHO TIÊU CHUẨN CƠ SỞ (TCCS)
                    st.markdown("<div style='margin-top: 14px;'></div>", unsafe_allow_html=True)
                    c_tccs_title, c_tccs_chk = st.columns([3.2, 1.8])
                    with c_tccs_title:
                        st.markdown("<div style='font-size: 13px; font-weight: 700; color: #16a34a; padding-top: 4px;'>🎯 GIỚI HẠN CHỐT (TIÊU CHUẨN CƠ SỞ - TCCS)</div>", unsafe_allow_html=True)
                    with c_tccs_chk:
                        chk_key = f"chk_crit_card_{row_id}"
                        st.session_state.setdefault(chk_key, is_checked)
                        st.checkbox(
                            "Đưa vào tiêu chuẩn",
                            key=chk_key,
                            on_change=_on_tcnl_card_chk_change,
                            args=(row_id,),
                        )

                    # Tính toán chiều cao ô nhập liệu
                    txt_key = f"txt_crit_final_{row_id}"
                    st.session_state.setdefault(txt_key, final_val)
                    current_txt_val = str(st.session_state.get(txt_key, final_val) or "")
                    num_lines = max(1, len(current_txt_val.split("\n")))
                    calc_height = min(220, max(75, num_lines * 24 + 20))

                    st.text_area(
                        f"Nội dung giới hạn chốt (#{stt}):",
                        height=calc_height,
                        key=txt_key,
                        on_change=_on_tcnl_card_txt_change,
                        args=(row_id,),
                        label_visibility="collapsed"
                    )
                    
                    # Nút bấm hành động nhanh đặt gọn gàng phía dưới ô nhập liệu
                    c_b1, c_b2, c_b_del, c_b_space = st.columns([1.5, 1.5, 1.2, 1.8])
                    with c_b1:
                        if dd_val and dd_val != "Nhập thủ công":
                            st.button(
                                "📘 Áp dụng DĐ",
                                key=f"btn_get_dd_{row_id}",
                                use_container_width=True,
                                help="Lấy nguyên văn mức quy định của Dược điển",
                                on_click=_on_tcnl_apply_single_limit,
                                args=(row_id, dd_val),
                            )
                    with c_b2:
                        if coa_val and coa_val != "Nhập thủ công":
                            st.button(
                                "📙 Áp dụng COA",
                                key=f"btn_get_coa_{row_id}",
                                use_container_width=True,
                                help="Lấy mức quy định của COA nhà sản xuất",
                                on_click=_on_tcnl_apply_single_limit,
                                args=(row_id, coa_val),
                            )
                    with c_b_del:
                        st.button(
                            "🗑️ Xóa",
                            key=f"btn_del_card_{row_id}",
                            use_container_width=True,
                            help="Xóa chỉ tiêu này khỏi bảng",
                            on_click=_on_tcnl_delete_card,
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
            if "Đánh giá & Khuyến nghị" in comparison_df.columns:
                col_config["Đánh giá & Khuyến nghị"] = st.column_config.TextColumn("Đánh giá & Khuyến nghị", width="medium", disabled=True)
            col_config["✅ Chốt"] = st.column_config.CheckboxColumn("✅ Chốt", default=True)
            col_config["Giới hạn chốt"] = st.column_config.TextColumn("Giới hạn chốt", width="large")
            
            # Ẩn các cột nội bộ
            display_cols = [c for c in comparison_df.columns if not c.startswith("_")]
            editor_ver = st.session_state.get("_tcnl_editor_ver", 0)

            st.data_editor(
                comparison_df[display_cols],
                column_config=col_config,
                disabled=source_labels + (["Đánh giá & Khuyến nghị"] if "Đánh giá & Khuyến nghị" in display_cols else []),
                num_rows="dynamic",
                hide_index=True,
                use_container_width=True,
                key=f"tcnl_comparison_editor_{editor_ver}"
            )
        
        # ── 4. BỘ XEM & SOI TÀI LIỆU SONG SONG (Side-by-Side Dual Document & Snippet Inspector) ──
        st.markdown("<div style='margin-top: 20px;'></div>", unsafe_allow_html=True)
        with st.expander("🔍 **Bộ Soi & Đối Chiếu Văn Bản Gốc Song Song (Dược Điển ⟷ COA)**", expanded=True):
            st.caption("Xem đối chiếu trực quan văn bản gốc từ Dược điển và COA. Hệ thống tự động lọc bỏ các thông tin rác và làm nổi bật đúng đoạn quy định chỉ tiêu.")
            
            raw_docs_text = st.session_state.get("tcnl_raw_docs_text", {})
            criteria_options = comparison_df["Tên Chỉ Tiêu"].tolist()
            
            if criteria_options:
                c_sel1, c_sel2 = st.columns([2.5, 1.5])
                with c_sel1:
                    selected_inspect_name = st.selectbox(
                        "📌 Chọn chỉ tiêu cần soi:",
                        options=criteria_options,
                        index=0,
                        key="tcnl_dual_inspector_selector"
                    )
                with c_sel2:
                    insp_view_mode = st.radio(
                        "Chế độ xem:",
                        options=["🎯 Đoạn trích trọng tâm", "📄 Toàn văn trang gốc"],
                        horizontal=True,
                        key="tcnl_insp_view_mode"
                    )
                
                # Tìm dòng dữ liệu tương ứng
                row_match = comparison_df[comparison_df["Tên Chỉ Tiêu"] == selected_inspect_name]
                if not row_match.empty:
                    crit_row = row_match.iloc[0]
                    insp_row_id = str(crit_row.get("_row_id", ""))
                    dd_limit = crit_row.get("Dược điển", "—")
                    coa_limit = crit_row.get("COA", "—")
                    eval_badge = crit_row.get("Đánh giá & Khuyến nghị", "")
                    eval_rec = crit_row.get("_recommendation", "")
                    tight_limit = crit_row.get("_tightest_limit", "")

                    esc_sel_name = html.escape(str(selected_inspect_name), quote=True)
                    esc_insp_badge = html.escape(str(eval_badge or ""), quote=True)
                    esc_insp_rec = html.escape(str(eval_rec or ""), quote=True)
                    esc_dd_limit = html.escape(str(dd_limit), quote=True) if dd_limit else "(Chưa có trong Dược điển)"
                    esc_coa_limit = html.escape(str(coa_limit), quote=True) if coa_limit else "(Chưa có trong COA)"

                    # Thẻ tóm tắt so sánh + Nút chọn nhanh cho chỉ tiêu này
                    st.markdown(f"""
                    <div style='background: #f8f9fa; border: 1px solid #e9ecef; border-left: 4px solid #0071e3; border-radius: 8px; padding: 12px 16px; margin-bottom: 12px;'>
                        <div style='display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;'>
                            <div style='font-size: 15px; font-weight: 700; color: #1d1d1f;'>
                                🔹 {esc_sel_name} <span style='font-size: 13px; font-weight: 600; margin-left: 8px;'>{esc_insp_badge}</span>
                            </div>
                        </div>
                        <div style='font-size: 13px; color: #3a3a3c; line-height: 1.5;'>
                            • <b>Khuyến nghị:</b> {esc_insp_rec}<br>
                            • <b>Mức Dược điển:</b> <span style='color: #0071e3; font-weight: 600;'>{esc_dd_limit}</span> | 
                            <b>Mức COA:</b> <span style='color: #e65100; font-weight: 600;'>{esc_coa_limit}</span>
                        </div>
                    </div>
                    """, unsafe_allow_html=True)
                    
                    # Nút chọn nhanh mức riêng cho chỉ tiêu đang soi
                    q_c1, q_c2, q_c3 = st.columns(3)
                    with q_c1:
                        if dd_limit and dd_limit != "—" and dd_limit != "Nhập thủ công":
                            st.button(
                                "📘 Chọn mức Dược điển",
                                key=f"tcnl_pick_dd_{insp_row_id}",
                                use_container_width=True,
                                on_click=_on_tcnl_apply_single_limit,
                                args=(insp_row_id, dd_limit),
                            )
                    with q_c2:
                        if coa_limit and coa_limit != "—" and coa_limit != "Nhập thủ công":
                            st.button(
                                "📙 Chọn mức COA",
                                key=f"tcnl_pick_coa_{insp_row_id}",
                                use_container_width=True,
                                on_click=_on_tcnl_apply_single_limit,
                                args=(insp_row_id, coa_limit),
                            )
                    with q_c3:
                        if tight_limit and tight_limit != "—":
                            st.button(
                                "⚡ Chọn mức Nghiêm ngặt nhất",
                                key=f"tcnl_pick_tight_{insp_row_id}",
                                use_container_width=True,
                                on_click=_on_tcnl_apply_single_limit,
                                args=(insp_row_id, tight_limit),
                            )

                    # Trích xuất từ khóa để highlight
                    keywords_to_highlight = []
                    name_parts = selected_inspect_name.replace("/", " ").replace("-", " ").replace("(", " ").replace(")", " ").split()
                    keywords_to_highlight.extend([p.strip() for p in name_parts if len(p.strip()) >= 3])
                    keywords_to_highlight.extend(["Assay", "Appearance", "Identification", "Alkalinity", "Acidity", "Loss on drying", "Aldehyde", "Lead", "Heavy metals", "Arsenic", "Mercury", "Solubility", "Water", "Chì", "Định lượng", "Tính chất", "Định tính", "Độ kiềm", "Mất khối lượng", "Sấy", "Aldehyd", "Kim loại nặng", "Procedure 1", "Procedure 2", "Definition"])
                    
                    # Hiển thị 2 cột song song
                    insp_col_left, insp_col_right = st.columns(2)
                    
                    # ── CỘT TRÁI: DƯỢC ĐIỂN ──
                    with insp_col_left:
                        st.markdown("<div style='background: #e8f1fd; padding: 8px 12px; border-radius: 6px; font-weight: 700; color: #0071e3; margin-bottom: 8px;'>📘 DƯỢC ĐIỂN (Văn bản gốc)</div>", unsafe_allow_html=True)
                        dd_pages = raw_docs_text.get("Dược điển", [])
                        if dd_pages:
                            found_any_dd = False
                            for p_info in dd_pages:
                                p_num = p_info.get("page", 1)
                                p_txt = p_info.get("text", "")
                                norm_ptxt = _normalize_name(p_txt)
                                norm_crit = _normalize_name(selected_inspect_name)
                                has_match = any(w in norm_ptxt for w in norm_crit.split() if len(w) >= 3)
                                
                                if has_match or len(dd_pages) <= 2:
                                    found_any_dd = True
                                    if "Đoạn trích" in insp_view_mode:
                                        # Chế độ trích đoạn trọng tâm: loại bỏ rác header/footer
                                        snippets = _extract_relevant_snippets(p_txt, keywords_to_highlight, max_snippets=2)
                                        for snip in snippets:
                                            highlighted_html = _highlight_keywords_in_text(snip, keywords_to_highlight)
                                            st.markdown(f"""
                                            <div style='background: #ffffff; border: 1px solid #d0e2ff; border-left: 3px solid #0071e3; border-radius: 6px; padding: 10px 12px; margin-bottom: 8px; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; font-size: 13px; line-height: 1.6;'>
                                                <div style='color: #0071e3; font-weight: 600; font-size: 11px; margin-bottom: 4px;'>📄 Trang {p_num} (Trích đoạn liên quan)</div>
                                                <div style='color: #1d1d1f; white-space: pre-wrap;'>{highlighted_html}</div>
                                            </div>
                                            """, unsafe_allow_html=True)
                                    else:
                                        # Chế độ xem toàn văn
                                        highlighted_html = _highlight_keywords_in_text(p_txt, keywords_to_highlight)
                                        st.markdown(f"""
                                        <div style='background: #ffffff; border: 1px solid #e0e0e0; border-radius: 6px; padding: 10px; margin-bottom: 8px; max-height: 320px; overflow-y: auto; font-family: monospace; font-size: 12px; line-height: 1.6; white-space: pre-wrap;'>
                                            <div style='color: #0071e3; font-weight: 600; font-size: 11px; margin-bottom: 4px; border-bottom: 1px dashed #e0e0e0; padding-bottom: 2px;'>📄 Toàn văn Trang {p_num}</div>
{highlighted_html}
                                        </div>
                                        """, unsafe_allow_html=True)
                            if not found_any_dd:
                                st.info("ℹ️ Không tìm thấy đoạn văn bản trực tiếp trong chuyên luận Dược điển.")
                        else:
                            st.caption("Chưa có nội dung văn bản Dược điển để hiển thị.")
                            
                    # ── CỘT PHẢI: COA NHÀ SẢN XUẤT ──
                    with insp_col_right:
                        st.markdown("<div style='background: #fff3e0; padding: 8px 12px; border-radius: 6px; font-weight: 700; color: #e65100; margin-bottom: 8px;'>📙 COA NHÀ SẢN XUẤT (Văn bản gốc)</div>", unsafe_allow_html=True)
                        
                        # Hiển thị thẻ thông tin chuẩn bóc tách bởi AI Vision
                        if coa_limit and coa_limit != "—" and coa_limit != "Nhập thủ công":
                            esc_coa_insp_name = html.escape(str(selected_inspect_name), quote=True)
                            esc_coa_insp_lim = html.escape(str(coa_limit), quote=True)
                            st.markdown(f"""
                            <div style='background: #ffffff; border: 1px solid #ffe0b2; border-left: 3px solid #e65100; border-radius: 6px; padding: 10px 12px; margin-bottom: 8px; font-size: 13px; line-height: 1.6;'>
                                <div style='color: #e65100; font-weight: 600; font-size: 11px; margin-bottom: 4px;'>📑 Dữ Liệu Bóc Tách Từ COA</div>
                                <div style='color: #1d1d1f;'>
                                    • <b>Chỉ tiêu:</b> {esc_coa_insp_name}<br>
                                    • <b>Tiêu chuẩn (Specification):</b> <span style='color: #e65100; font-weight: 600;'>{esc_coa_insp_lim}</span>
                                </div>
                            </div>
                            """, unsafe_allow_html=True)
                        
                        coa_pages = raw_docs_text.get("COA", [])
                        if coa_pages:
                            if "Toàn văn" in insp_view_mode:
                                for p_info in coa_pages:
                                    p_num = p_info.get("page", 1)
                                    p_txt = p_info.get("text", "")
                                    highlighted_html = _highlight_keywords_in_text(p_txt, keywords_to_highlight)
                                    st.markdown(f"""
                                    <div style='background: #ffffff; border: 1px solid #e0e0e0; border-radius: 6px; padding: 10px; margin-bottom: 8px; max-height: 250px; overflow-y: auto; font-family: monospace; font-size: 12px; line-height: 1.6; white-space: pre-wrap;'>
                                        <div style='color: #e65100; font-weight: 600; font-size: 11px; margin-bottom: 4px; border-bottom: 1px dashed #e0e0e0; padding-bottom: 2px;'>📄 Toàn văn Trang {p_num} (OCR thô)</div>
{highlighted_html}
                                    </div>
                                    """, unsafe_allow_html=True)
                            else:
                                for p_info in coa_pages:
                                    p_txt = p_info.get("text", "")
                                    snippets = _extract_relevant_snippets(p_txt, keywords_to_highlight, max_snippets=1)
                                    for snip in snippets:
                                        if snip.strip():
                                            highlighted_html = _highlight_keywords_in_text(snip, keywords_to_highlight)
                                            st.markdown(f"""
                                            <div style='background: #ffffff; border: 1px solid #ffe0b2; border-radius: 6px; padding: 8px 12px; margin-bottom: 6px; font-family: monospace; font-size: 12px; color: #666; line-height: 1.5;'>
                                                <div style='font-size: 10px; color: #999; margin-bottom: 2px;'>🔍 Trích đoạn dòng văn bản nhận diện:</div>
                                                <div style='white-space: pre-wrap;'>{highlighted_html}</div>
                                            </div>
                                            """, unsafe_allow_html=True)
                        else:
                            st.caption("Chưa có nội dung văn bản COA để hiển thị.")

        st.markdown("<div style='margin-top: 15px;'></div>", unsafe_allow_html=True)
        # Nút chuyển sang bước gán SOP mẫu
        if st.button("➡️ Xác Nhận Chốt & Chọn Phương Pháp Mẫu", type="primary", use_container_width=True):
            if tbl_view_mode != "📑 Xuống dòng đầy đủ (Xem chi tiết 100%)":
                _sync_comparison_editor_data()
            df_to_save = _ensure_row_ids(st.session_state.tcnl_comparison_df).copy().reset_index(drop=True)

            for idx in range(len(df_to_save)):
                df_to_save.at[idx, "STT"] = idx + 1
                for src in source_labels:
                    if pd.isna(df_to_save.at[idx, src]) or df_to_save.at[idx, src] is None or df_to_save.at[idx, src] == "":
                        df_to_save.at[idx, src] = "Nhập thủ công"
            
            st.session_state.tcnl_comparison_df = df_to_save
            
            # Lọc những chỉ tiêu được chốt để chuyển sang sắp xếp
            checked_df = df_to_save[df_to_save["✅ Chốt"] == True].copy().reset_index(drop=True)
            if checked_df.empty:
                st.error("⚠️ Vui lòng tích chọn ít nhất 1 chỉ tiêu!")
                st.stop()
                
            # Đánh lại STT từ 1
            for idx in range(len(checked_df)):
                checked_df.at[idx, "STT"] = idx + 1
                
            st.session_state.tcnl_sorted_df = checked_df
            st.session_state.tcnl_chot_done = True
            st.session_state.tcnl_sop_done = False
            st.rerun()
            
    elif not st.session_state.tcnl_sop_done:
        st.markdown("<h3 style='color: #0071e3;'>📋 Bước 2ab: Chọn Phương Pháp Mẫu Từ Thư Viện SOP</h3>", unsafe_allow_html=True)
        st.info("Hệ thống sẽ đối chiếu và gợi ý sẵn phương pháp mẫu từ thư viện SOP cho các chỉ tiêu phù hợp. Bạn có thể thay đổi hoặc chọn [Tự động/Sinh bởi AI].")
        
        sorted_df = st.session_state.tcnl_sorted_df
        
        if "tcnl_selected_sops" not in st.session_state:
            st.session_state.tcnl_selected_sops = {}
            
        sop_options = ["(AI tự sinh phương pháp)"] + list(sop_library.keys())
        def format_sop_option(op):
            if op == "(AI tự sinh phương pháp)":
                return op
            return f"{sop_library[op].get('ten_hien_thi', op)} ({op})"
            
        # Hiển thị từng chỉ tiêu kèm chọn lựa SOP mẫu
        with st.container(border=True):
            for idx, row in sorted_df.iterrows():
                ten_ct = row["Tên Chỉ Tiêu"]
                # Gợi ý tự động nếu chưa có cấu hình trong session
                if ten_ct not in st.session_state.tcnl_selected_sops:
                    auto_matched = _find_matched_sop(ten_ct, sop_library)
                    st.session_state.tcnl_selected_sops[ten_ct] = auto_matched if auto_matched else "(AI tự sinh phương pháp)"
                    
                current_sel = st.session_state.tcnl_selected_sops[ten_ct]
                if current_sel not in sop_options:
                    current_sel = "(AI tự sinh phương pháp)"
                    
                st.session_state.tcnl_selected_sops[ten_ct] = st.selectbox(
                    f"Chỉ tiêu {idx+1}: {ten_ct}",
                    options=sop_options,
                    index=sop_options.index(current_sel),
                    format_func=format_sop_option,
                    key=f"tcnl_sel_sop_{idx}"
                )
        
        c_back, c_next = st.columns(2)
        with c_back:
            if st.button("⬅️ Quay lại Bước 2a: Chốt lại chỉ tiêu", use_container_width=True):
                st.session_state.tcnl_chot_done = False
                st.rerun()
        with c_next:
            if st.button("➡️ Xác Nhận Phương Pháp & Tiếp Tục Sắp Xếp", type="primary", use_container_width=True):
                # Đồng bộ widgets giá trị về session state chính thức
                for idx, row in sorted_df.iterrows():
                    ten_ct = row["Tên Chỉ Tiêu"]
                    st.session_state.tcnl_selected_sops[ten_ct] = st.session_state[f"tcnl_sel_sop_{idx}"]
                st.session_state.tcnl_sop_done = True
                st.rerun()
                
    else:
        st.markdown("<h3 style='color: #0071e3;'>🔄 Bước 2b: Sắp Xếp Thứ Tự Chỉ Tiêu Đã Chọn</h3>", unsafe_allow_html=True)
        st.info("Kéo thả danh sách dưới đây để thay đổi thứ tự hiển thị của chỉ tiêu khi xuất file Word.")
        
        sorted_df = st.session_state.tcnl_sorted_df
        criteria_names = sorted_df["Tên Chỉ Tiêu"].tolist()
        
        # Gọi component kéo thả
        new_order = _drag_drop_reorder(items=criteria_names, key="tcnl_dnd_reorder", default=criteria_names)
        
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
            st.session_state.tcnl_sorted_df = sorted_df
            st.rerun()
            
        # Hiển thị bảng xem trước thứ tự (read-only)
        st.markdown("##### 👁️ Bảng xem trước thứ tự chỉ tiêu:")
        preview_df = sorted_df[["STT", "Tên Chỉ Tiêu", "Giới hạn chốt"]].copy()
        st.dataframe(preview_df, use_container_width=True, hide_index=True)
        
        c_back, c_next = st.columns(2)
        with c_back:
            if st.button("⬅️ Quay lại Bước 2ab: Chọn lại phương pháp mẫu", use_container_width=True):
                st.session_state.tcnl_sop_done = False
                st.rerun()
                
        with c_next:
            if st.button("🚀 Bước 3: Chốt & Sinh Phương Phương Pháp Kiểm Nghiệm", type="primary", use_container_width=True):
                # Thu thập chỉ tiêu đã sắp xếp
                selected_criteria = []
                for _, row in sorted_df.iterrows():
                    selected_criteria.append({
                        "ten": row["Tên Chỉ Tiêu"],
                        "gioi_han": row["Giới hạn chốt"]
                    })
                
                st.session_state.tcnl_selected_criteria = selected_criteria
                
                # Gọi AI sinh phương pháp hoặc lấy trực tiếp mẫu từ thư viện
                ph_node = st.empty()
                
                # Tách riêng các chỉ tiêu dùng SOP mẫu và các chỉ tiêu cần AI sinh
                ai_criteria = []
                methods_result = {}
                
                for crit in selected_criteria:
                    ten_ct = crit["ten"]
                    sop_choice = st.session_state.get("tcnl_selected_sops", {}).get(ten_ct, "(AI tự sinh phương pháp)")
                    if sop_choice != "(AI tự sinh phương pháp)" and sop_choice in sop_library:
                        # Gán luôn nội dung từ thư viện
                        lib_sop = sop_library[sop_choice].get("noi_dung_sop", "")
                        if not st.session_state.tcnl_bilingual_toggle:
                            from core.doc_processor import clean_bilingual_slashes_to_vietnamese
                            lib_sop = clean_bilingual_slashes_to_vietnamese(lib_sop)
                        methods_result[ten_ct] = lib_sop
                    else:
                        ai_criteria.append(crit)
                
                # Nếu có chỉ tiêu cần AI viết, tiến hành gọi AI sinh phương pháp
                if ai_criteria:
                    draw_node(ph_node, "running", "Node 3: Sinh Phương Pháp KN", f"AI đang viết SOP cho {len(ai_criteria)} chỉ tiêu...")
                    
                    try:
                        p3 = st.session_state.tcnl_p3
                        m3 = st.session_state.tcnl_m3
                        c_size = st.session_state.get("tcnl_chunk_size", 5)
                        m_workers = st.session_state.get("tcnl_max_workers", 3)
                        all_files = st.session_state.tcnl_all_files

                        from core.key_manager import get_active_keys
                        active_keys_3 = get_active_keys(p3, m3)
                        g_keys_3 = active_keys_3 if p3 == "Google API" else None
                        o_keys_3 = active_keys_3 if p3 == "OpenAI" else None

                        ai_methods = tcnl_generate_methods(
                            all_files, ai_criteria,
                            p3, m3, g_keys_3, o_keys_3,
                            chunk_size=c_size,
                            max_workers=m_workers,
                            bilingual=st.session_state.tcnl_bilingual_toggle,
                            files_data=st.session_state.get("tcnl_all_files_data")  # Tái dùng files đã encode
                        )
                        methods_result.update(ai_methods)
                        draw_node(ph_node, "success", "Node 3: Hoàn tất sinh phương pháp", f"Đã sinh xong phương pháp cho tất cả chỉ tiêu.")
                    except Exception as e:
                        draw_node(ph_node, "error", "Node 3: Lỗi", str(e))
                        st.error(f"❌ Lỗi sinh phương pháp: {traceback.format_exc()}")
                        st.stop()
                else:
                    draw_node(ph_node, "success", "Node 3: Hoàn tất", "Tất cả chỉ tiêu sử dụng SOP sẵn có từ thư viện.")
                
                st.session_state.tcnl_methods = methods_result
                st.session_state.tcnl_phase = 3
                time.sleep(1)
                st.rerun()

# =====================================================================
# PHASE 3: BẢN NHÁP + CHỈNH SỬA
# =====================================================================
def render_tcnl_phase_draft():
    """Hiển thị bản nháp để chỉnh sửa trước khi xuất Word."""
    st.divider()
    st.markdown("<h3 style='color: #0071e3;'>📝 Bản Nháp Tiêu Chuẩn Nguyên Liệu</h3>", unsafe_allow_html=True)
    st.info("Kiểm tra và chỉnh sửa nội dung bên dưới. Sau khi hoàn tất, nhấn nút cuối trang để xuất file Word.")
    
    # Thông tin hành chính tóm tắt (lấy động từ widgets)
    with st.container(border=True):
        st.markdown("##### ℹ️ Thông tin hành chính:")
        c1, c2, c3 = st.columns(3)
        c1.markdown(f"**Nguyên liệu:** {st.session_state.get('tcnl_ten_nl', '')}")
        c2.markdown(f"**NSX:** {st.session_state.get('tcnl_nha_sx', '')}")
        c3.markdown(f"**Tiêu chuẩn:** {st.session_state.get('tcnl_tieu_chuan', '')}")
    
    selected_criteria = st.session_state.tcnl_selected_criteria
    methods = st.session_state.tcnl_methods
    num_criteria = min(len(selected_criteria), 50)
    
    # Hiển thị tiêu đề và nút dịch song ngữ toàn bộ
    _bilingual_mode = st.session_state.get("tcnl_bilingual_toggle", True)
    _tcnl_btn_label = "🤖 Dịch song ngữ toàn bộ" if _bilingual_mode else "🤖 Dịch sang Tiếng Việt"
    _tcnl_btn_help = (
        "Dịch tự động tất cả các chỉ tiêu và SOP chưa có song ngữ sang tiếng Anh"
        if _bilingual_mode else
        "Dịch tự động tất cả nội dung sang Tiếng Việt thuần túy (không song ngữ)"
    )
    c_hdr_col, c_trans_col = st.columns([2, 1])
    with c_hdr_col:
        st.markdown("#### 📋 Danh sách chỉ tiêu (tối đa 50):")
    with c_trans_col:
        if st.button(_tcnl_btn_label, type="secondary", use_container_width=True, help=_tcnl_btn_help):
            _def_p3, _def_m3 = get_default_model_for_task("fast", provider_preference=st.session_state.get("tcnl_p3"))
            p3 = st.session_state.get("tcnl_p3") or _def_p3
            m3 = st.session_state.get("tcnl_m3") or _def_m3
            _do_bilingual = st.session_state.get("tcnl_bilingual_toggle", True)

            # Chọn hàm dịch phù hợp
            def _tcnl_translate(txt, ctx_type):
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
                if _do_bilingual:
                    temp_txt = txt
                    for unit in ["cfu/g", "mg/kg", "ug/g", "ug/mL", "dm2/g", "ml/g", "m3/g"]:
                        temp_txt = temp_txt.replace(unit, "")
                    return " / " not in temp_txt
                else:
                    import re as _re
                    latin_words = _re.findall(r'\b[A-Za-z]{3,}\b', txt)
                    return len(latin_words) > 2

            for idx in range(num_criteria):
                crit_item = selected_criteria[idx]
                crit_orig_name = crit_item["ten"]

                status_text.markdown(f"⏳ **Đang dịch chỉ tiêu {idx+1}/{num_criteria}:** `{crit_orig_name}`...")

                current_ten = st.session_state.get(f"tcnl_draft_ten_{idx}", "").strip()
                current_yc = st.session_state.get(f"tcnl_draft_yc_{idx}", "").strip()
                current_pp = st.session_state.get(f"tcnl_draft_pp_{idx}", "").strip()

                # 1. Dịch tên chỉ tiêu
                if needs_translation(current_ten):
                    new_ten = _tcnl_translate(current_ten, "criteria")
                    st.session_state[f"tcnl_draft_ten_{idx}"] = new_ten
                    crit_item["ten"] = new_ten
                    translated_count += 1

                # 2. Dịch yêu cầu / giới hạn
                if needs_translation(current_yc):
                    new_yc = _tcnl_translate(current_yc, "limit")
                    st.session_state[f"tcnl_draft_yc_{idx}"] = new_yc
                    crit_item["gioi_han"] = new_yc
                    translated_count += 1

                # 3. Dịch phương pháp kiểm nghiệm (SOP)
                if needs_translation(current_pp):
                    new_pp = _tcnl_translate(current_pp, "sop")
                    st.session_state[f"tcnl_draft_pp_{idx}"] = new_pp
                    methods[crit_orig_name] = new_pp
                    if current_ten != crit_orig_name:
                        methods[current_ten] = new_pp
                    translated_count += 1

                progress_bar.progress((idx + 1) / num_criteria)

            _success_msg = (
                f"✅ Đã dịch song ngữ thành công! Đã dịch {translated_count} phần."
                if _do_bilingual else
                f"✅ Đã dịch sang Tiếng Việt thành công! Đã dịch {translated_count} phần."
            )
            status_text.success(_success_msg)
            progress_bar.empty()
            time.sleep(1.5)
            st.rerun()
            
    for i in range(num_criteria):
        crit = selected_criteria[i]
        ten = crit["ten"]
        gioi_han = crit["gioi_han"]
        method_text = methods.get(ten, "Theo yêu cầu chuyên luận.")
        
        esc_ten = html.escape(str(ten), quote=True)
        st.markdown(f"<div style='margin-top: 20px; margin-bottom: 5px; font-weight: 600; color: #1d1d1f;'>🔹 Chỉ tiêu {i+1}: {esc_ten}</div>", unsafe_allow_html=True)
        
        col_a, col_b = st.columns([1, 2])
        with col_a:
            st.text_input(
                label=f"Tên chỉ tiêu {i+1}",
                value=ten,
                key=f"tcnl_draft_ten_{i}"
            )
            st.text_input(
                label=f"Yêu cầu / Giới hạn {i+1}",
                value=gioi_han,
                key=f"tcnl_draft_yc_{i}"
            )
        with col_b:
            st.text_area(
                label=f"Phương pháp kiểm nghiệm {i+1}",
                value=method_text,
                key=f"tcnl_draft_pp_{i}",
                height=150
            )
            # Thêm chọn lựa ghi đè nhanh bằng SOP mẫu ngay tại bản nháp
            from ui_modules.ui_sop_library import load_sop_lib
            sop_library = load_sop_lib()
            
            sop_options_edit = ["-- Chọn phương pháp mẫu để ghi đè --"] + list(sop_library.keys())
            def format_sop_option_edit(op):
                if op == "-- Chọn phương pháp mẫu để ghi đè --":
                    return op
                return f"{sop_library[op].get('ten_hien_thi', op)}"
                
            selected_override = st.selectbox(
                f"Ghi đè chỉ tiêu {i+1} bằng phương pháp mẫu",
                options=sop_options_edit,
                format_func=format_sop_option_edit,
                key=f"tcnl_override_sop_{i}",
                on_change=on_sop_change_tcnl,
                args=(i,)
            )
    
    st.divider()
    
    if st.button("🚀 Bước 4: Xác Nhận & Xuất File Word", type="primary", use_container_width=True):
        ph_node = st.empty()
        draw_node(ph_node, "running", "Node 4: Kết xuất Word", "Đang nạp dữ liệu vào template...")
        
        try:
            # Thu thập dữ liệu chỉnh sửa
            final_json = {}
            
            for i in range(50):
                idx = i + 1
                if i < num_criteria:
                    final_json[f"tcnl_ct_{idx}"] = st.session_state.get(f"tcnl_draft_ten_{i}", "")
                    final_json[f"tcnl_yc_{idx}"] = st.session_state.get(f"tcnl_draft_yc_{i}", "")
                    final_json[f"tcnl_pp_{idx}"] = st.session_state.get(f"tcnl_draft_pp_{i}", "")
                else:
                    final_json[f"tcnl_ct_{idx}"] = "XOA_HANG"
                    final_json[f"tcnl_yc_{idx}"] = "XOA_HANG"
                    final_json[f"tcnl_pp_{idx}"] = "XOA_HANG"
            
            # Thêm thông tin hành chính động từ widgets
            admin_data = {
                "ten_thuong_mai": st.session_state.get("tcnl_ten_nl", ""),
                "ten_nguyen_lieu": st.session_state.get("tcnl_monograph_name", st.session_state.get("tcnl_ten_nl", "")),
                "nha_san_xuat": st.session_state.get("tcnl_nha_sx", ""),
                "ma_hang": st.session_state.get("tcnl_ma_hang", ""),
                "tieu_chuan": st.session_state.get("tcnl_tieu_chuan", ""),
                "soan_thao": st.session_state.get("tcnl_soan_thao", ""),
                "kiem_tra": st.session_state.get("tcnl_kiem_tra", ""),
                "phe_duyet": st.session_state.get("tcnl_phe_duyet", ""),
                "ngay_soan_thao": st.session_state.get("tcnl_ngay_soan_thao", ""),
                "ngay_hieu_luc": st.session_state.get("tcnl_ngay_hieu_luc", ""),
                "han_ra_soat": st.session_state.get("tcnl_han_ra_soat", ""),
                "ngay_sua": st.session_state.get("tcnl_ngay_sua", ""),
                "noi_dung_sua_doi": st.session_state.get("tcnl_noi_dung_sua_doi", ""),
                "ly_do_sua_doi": st.session_state.get("tcnl_ly_do", ""),
                "lan_bh": st.session_state.get("tcnl_lan_bh", ""),
                "bao_quan": st.session_state.get("tcnl_bao_quan", ""),
            }
            st.session_state.tcnl_admin_data = admin_data
            final_json.update(admin_data)
            
            # Lưu JSON để debug
            st.session_state.tcnl_json_data = final_json.copy()
            
            # Tạo file Word
            template_file = st.session_state.tcnl_template_file
            final_io = node_4_generate_word(final_json, template_file, {}, bilingual=st.session_state.tcnl_bilingual_toggle)
            
            st.session_state.tcnl_final_io = final_io
            bfo = st.session_state.tcnl_admin_data.get("ma_hang", "TCNL")
            st.session_state.tcnl_file_name = f"TCNL_{bfo}.docx"
            
            draw_node(ph_node, "success", "Node 4: Hoàn tất kết xuất", "File TCNL đã sẵn sàng tải xuống!")
            st.session_state.tcnl_phase = 4
            st.rerun()
            
        except Exception as e:
            draw_node(ph_node, "error", "Node 4: Lỗi kết xuất", str(e))
            st.error(f"❌ Lỗi kết xuất Word: {traceback.format_exc()}")
            st.stop()

# =====================================================================
# PHASE 4: TẢI XUỐNG
# =====================================================================
def render_tcnl_phase_download():
    """Hiển thị nút tải xuống và khảo sát JSON."""
    st.divider()
    st.success("🎉 Tiêu Chuẩn Nguyên Liệu đã được tạo thành công!")
    
    tab_dl, tab_json = st.tabs(["📥 TẢI XUỐNG & LÀM MỚI", "👁️ XEM JSON DEBUG"])
    
    with tab_dl:
        col_dl, col_rs = st.columns(2)
        with col_dl:
            st.download_button(
                label="📥 Tải File TCNL (.docx)",
                data=st.session_state.tcnl_final_io,
                file_name=st.session_state.tcnl_file_name,
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                type="primary",
                use_container_width=True
            )
        with col_rs:
            if st.button("🔄 Làm mới để tạo TCNL khác", use_container_width=True):
                for key in list(st.session_state.keys()):
                    if key.startswith("tcnl_"):
                        del st.session_state[key]
                st.rerun()
    
    with tab_json:
        st.write(st.session_state.get("tcnl_json_data", {}))

# =====================================================================
# RENDER CHÍNH
# =====================================================================
def render_tcnl():
    st.markdown("<h2 style='text-align: center; color: #1d1d1f !important; font-weight: 600; letter-spacing: -0.02em; margin-bottom: 0;'>Tạo Tiêu Chuẩn Nguyên Liệu</h2>", unsafe_allow_html=True)
    st.markdown("<p style='text-align: center; margin-bottom: 30px;'>Hệ thống AI tự động quét, so sánh đa nguồn và sinh file TCNL hoàn chỉnh.</p>", unsafe_allow_html=True)

    # Khởi tạo session state
    if 'tcnl_phase' not in st.session_state:
        st.session_state.tcnl_phase = 0
    if 'tcnl_bilingual_toggle' not in st.session_state:
        st.session_state.tcnl_bilingual_toggle = True

    # ─── CẤU HÌNH AI ─────────────────────────────────────────────────
    model_config = load_model_config()
    providers = list(model_config.keys())

    def _ensure_tcnl_sel_defaults(prov_key: str, model_key: str, tier: str):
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

    _ensure_tcnl_sel_defaults("tcnl_sel_p2", "tcnl_sel_m2", "extraction")
    _ensure_tcnl_sel_defaults("tcnl_sel_p3", "tcnl_sel_m3", "extraction")

    # Bước 1 luôn hiển thị đầy đủ
    st.markdown("<h3 style='color: #0071e3;'>📋 Bước 1: Thông Tin & Tài Liệu Đầu Vào</h3>", unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown("<h4 style='margin-top: 10px; color: #1d1d1f !important; font-weight: 600;'>Cấu hình AI</h4>", unsafe_allow_html=True)
        c1_2, c2_2, c3_2 = st.columns([1.5, 1, 1])
        c1_2.markdown("🌐 **AI Scanner:** Quét chỉ tiêu + giới hạn")
        p2 = c2_2.selectbox("Provider Scan", providers, key="tcnl_sel_p2", label_visibility="collapsed")
        m2_options = model_config.get(p2, ["(Chưa có mô hình)"])
        if m2_options and st.session_state.get("tcnl_sel_m2") not in m2_options:
            _, _def_m2 = get_default_model_for_task("extraction", provider_preference=p2)
            st.session_state["tcnl_sel_m2"] = _def_m2 if _def_m2 in m2_options else m2_options[0]
        m2 = c3_2.selectbox("Model Scan", m2_options, key="tcnl_sel_m2", label_visibility="collapsed")

        c1_3, c2_3, c3_3 = st.columns([1.5, 1, 1])
        c1_3.markdown("🧩 **AI Method:** Sinh phương pháp KN")
        p3 = c2_3.selectbox("Provider Method", providers, key="tcnl_sel_p3", label_visibility="collapsed")
        m3_options = model_config.get(p3, ["(Chưa có mô hình)"])
        if m3_options and st.session_state.get("tcnl_sel_m3") not in m3_options:
            _, _def_m3 = get_default_model_for_task("extraction", provider_preference=p3)
            st.session_state["tcnl_sel_m3"] = _def_m3 if _def_m3 in m3_options else m3_options[0]
        m3 = c3_3.selectbox("Model Method", m3_options, key="tcnl_sel_m3", label_visibility="collapsed")

        c1_4, c2_4, c3_4 = st.columns([1.5, 1, 1])
        c1_4.markdown("⚡ **Tốc độ:** Cấu hình song song")
        chunk_size = c2_4.number_input("Chỉ tiêu/lô", min_value=1, value=2, step=1, key="tcnl_chunk_size_input")
        max_workers = c3_4.number_input("Lô song song", min_value=1, value=5, step=1, key="tcnl_max_workers_input")

        c1_5, c2_5, c3_5 = st.columns([1.5, 1, 1])
        c1_5.markdown("🌐 **Hệ song ngữ:** Việt - Anh")
        bilingual = c2_5.toggle("Bật song ngữ", value=st.session_state.tcnl_bilingual_toggle, key="tcnl_bilingual_toggle", help="Mặc định bật hệ song ngữ Việt - Anh. Tắt đi sẽ chỉ xuất tiếng Việt.")

        # ─── THÔNG TIN HÀNH CHÍNH ────────────────────────────────────────
        st.markdown("<h4 style='margin-top: 25px; color: #1d1d1f !important; font-weight: 600;'>Thông tin Hành chính TCNL</h4>", unsafe_allow_html=True)
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            ten_nl = st.text_input("Tên nguyên liệu", placeholder="VD: Pyridoxin hydrochlorid", key="tcnl_ten_nl")
            nha_sx = st.text_input("Nhà sản xuất", placeholder="VD: Fisher Scientific", key="tcnl_nha_sx")
            ma_hang = st.text_input("Mã hàng", placeholder="VD: S01131", key="tcnl_ma_hang")
        with col2:
            tieu_chuan = st.text_input("Tiêu chuẩn áp dụng", placeholder="VD: BP 2025", key="tcnl_tieu_chuan")
            soan_thao = st.text_input("Người soạn thảo", key="tcnl_soan_thao")
            kiem_tra = st.text_input("Người kiểm tra", key="tcnl_kiem_tra")
        with col3:
            phe_duyet = st.text_input("Người phê duyệt", key="tcnl_phe_duyet")
            ngay_soan_thao = st.text_input("Ngày soạn thảo", key="tcnl_ngay_soan_thao")
            ngay_hieu_luc = st.text_input("Ngày hiệu lực", key="tcnl_ngay_hieu_luc")
        with col4:
            han_ra_soat = st.text_input("Hạn rà soát", key="tcnl_han_ra_soat")
            ngay_sua = st.text_input("Ngày sửa đổi", key="tcnl_ngay_sua")
            noi_dung_sua_doi = st.text_input("Nội dung sửa đổi", placeholder="Ban hành lần đầu", key="tcnl_noi_dung_sua_doi")
        
        c_ld, c_bh, c_bq = st.columns([2, 1, 2])
        with c_ld:
            ly_do_sua_doi = st.text_input("Lý do sửa đổi", placeholder="Ban hành lần đầu", key="tcnl_ly_do")
        with c_bh:
            lan_bh = st.text_input("Lần ban hành", placeholder="VD: 01", key="tcnl_lan_bh")
        with c_bq:
            bao_quan = st.text_input("Điều kiện bảo quản", placeholder="VD: Bảo quản trong bao bì kín, tránh ánh sáng.", key="tcnl_bao_quan")

        # ─── TÀI LIỆU ĐẦU VÀO ──────────────────────────────────────────
        st.markdown("<h4 style='margin-top: 25px; color: #1d1d1f !important; font-weight: 600;'>Tài liệu đầu vào (Tách biệt nguồn)</h4>", unsafe_allow_html=True)
        f1, f2, f3, f4, f5 = st.columns(5)
        with f1:
            st.info("📘 Dược điển")
            dd_files = st.file_uploader("DD", type=["pdf", "docx", "png", "jpg"], accept_multiple_files=True, key="tcnl_dd", label_visibility="collapsed")
        with f2:
            st.warning("📙 COA")
            coa_files = st.file_uploader("COA", type=["pdf", "docx", "png", "jpg"], accept_multiple_files=True, key="tcnl_coa", label_visibility="collapsed")
        with f3:
            st.success("📗 MOA")
            moa_files = st.file_uploader("MOA", type=["pdf", "docx", "png", "jpg"], accept_multiple_files=True, key="tcnl_moa", label_visibility="collapsed")
        with f4:
            st.markdown("<div style='background: #e8f1fd; padding: 10px; border-radius: 8px; font-size: 14px; text-align: center; font-weight: 500;'>📄 TCCS</div>", unsafe_allow_html=True)
            tccs_files = st.file_uploader("TCCS", type=["pdf", "docx", "png", "jpg"], accept_multiple_files=True, key="tcnl_tccs", label_visibility="collapsed")
        with f5:
            st.markdown("<div style='background: #e5ffe8; padding: 10px; border-radius: 8px; font-size: 14px; text-align: center; font-weight: 500;'>📝 Template Word</div>", unsafe_allow_html=True)
            template_file = st.file_uploader("Template", type=["docx"], key="tcnl_template", label_visibility="collapsed")

        st.markdown("<div style='margin-top: 20px;'></div>", unsafe_allow_html=True)

        if st.button("🚀 Bước 1: Quét Chỉ Tiêu & Giới Hạn Từ Tất Cả Nguồn", type="primary", use_container_width=True):
            has_any = dd_files or coa_files or moa_files or tccs_files
            if not has_any:
                st.error("Vui lòng tải lên ít nhất 1 tài liệu!")
                st.stop()
            # Nếu không tải lên template mới, sử dụng template mặc định
            if not template_file:
                import io
                default_template_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "Template_Form_TCNL.docx")
                if not os.path.exists(default_template_path):
                    default_template_path = "Template_Form_TCNL.docx"
                
                if os.path.exists(default_template_path):
                    with open(default_template_path, "rb") as f:
                        template_file = io.BytesIO(f.read())
                else:
                    st.error("Không tìm thấy file Template mặc định 'Template_Form_TCNL.docx'! Vui lòng tải lên file Template Word.")
                    st.stop()
            
            ph_progress = st.empty()
            ph_node = st.empty()
            draw_progress(ph_progress, 5, "Kiểm tra API key...")

            # Kiểm tra API key trước khi bắt đầu scan
            from core.key_manager import get_active_keys
            test_keys = get_active_keys(p2, m2)
            if not test_keys:
                if st.session_state.get("api_dek") is None:
                    st.error(
                        "🔒 Hệ thống đang khóa API Key.\n\n"
                        "Vui lòng vào tab **🔐 Quản Lý API Keys & Cấu hình** bên thanh trái để đăng nhập và mở khóa trước khi sử dụng!"
                    )
                else:
                    st.error(
                        f"❌ Không có API Key nào đang kích hoạt cho model **{m2}** (Provider: **{p2}**).\n\n"
                        f"Vui lòng vào **🔐 Quản Lý API Keys & Cấu hình** để thêm và kích hoạt API key."
                    )
                st.stop()

            draw_progress(ph_progress, 10, "Đang chuẩn bị và mã hóa tài liệu...")
            

            try:
                # Quét song song từng rổ
                source_buckets = {}
                if dd_files: source_buckets["Dược điển"] = dd_files
                if coa_files: source_buckets["COA"] = coa_files
                if moa_files: source_buckets["MOA"] = moa_files
                if tccs_files: source_buckets["TCCS"] = tccs_files
                
                # ── ENCODE FILE MỘT LẦN DUY NHẤT ──────────────────────────────────
                from core.doc_processor import prepare_file_for_ai
                bucket_files_data = {}
                all_files_data = []
                for label, files in source_buckets.items():
                    fd = prepare_file_for_ai(files)
                    bucket_files_data[label] = fd
                    all_files_data.extend(fd)
                
                # Trích xuất tên chuyên luận từ Dược điển
                draw_progress(ph_progress, 10, "Đang trích xuất tên chuyên luận...")
                monograph_name = ""
                if dd_files and "Dược điển" in bucket_files_data:
                    draw_node(ph_node, "running", "Node 0: Trích xuất tên chuyên luận", "AI đang đọc tên nguyên liệu...")
                    try:
                        monograph_name = tcnl_extract_monograph_name(
                            None, p2, m2, None, None,
                            files_data=bucket_files_data["Dược điển"]
                        )
                    except Exception as e:
                        st.warning(f"⚠️ Lỗi trích xuất tên chuyên luận: {str(e)}")
                
                if not monograph_name:
                    monograph_name = ten_nl
                st.session_state.tcnl_monograph_name = monograph_name
                
                draw_progress(ph_progress, 20, "Đang quét chỉ tiêu từ các tài liệu...")
                draw_node(ph_node, "running", "Node 1: AI đang quét từng rổ tài liệu...", f"Đang xử lý {len(source_buckets)} nguồn song song.")
                
                source_results = {}
                with concurrent.futures.ThreadPoolExecutor(max_workers=len(source_buckets)) as executor:
                    future_map = {}
                    for label in source_buckets.keys():
                        g_keys = test_keys if p2 == "Google API" else None
                        o_keys = test_keys if p2 == "OpenAI" else None
                        future = executor.submit(
                            tcnl_scan_criteria_and_limits,
                            None, label, p2, m2, g_keys, o_keys,
                            st.session_state.tcnl_bilingual_toggle,
                            bucket_files_data[label],
                            monograph_name=st.session_state.get("tcnl_monograph_name", ten_nl)
                        )
                        future_map[future] = label
                    
                    for future in concurrent.futures.as_completed(future_map):
                        label = future_map[future]
                        try:
                            source_results[label] = future.result()
                        except Exception as e:
                            source_results[label] = []
                            st.warning(f"⚠️ Lỗi quét nguồn '{label}': {str(e)}")
                
                draw_progress(ph_progress, 70, "Đang đối chiếu & hợp nhất ngữ nghĩa bằng AI...")
                draw_node(ph_node, "running", "Node 2: Hợp nhất & Đối chiếu Ngữ nghĩa Bằng AI", f"Đã quét {sum(len(v) for v in source_results.values())} chỉ tiêu từ {len(source_results)} nguồn. AI đang phân tích ma trận...")
                
                # Trích xuất text thô theo trang để phục vụ Dual Document Inspector
                raw_docs_text = {}
                for label, files in source_buckets.items():
                    doc_pages = []
                    for f in files:
                        fname = getattr(f, "name", "file")
                        try:
                            f.seek(0)
                            content_bytes = f.read()
                            f.seek(0)
                            if fname.lower().endswith(".pdf"):
                                import pypdf, io
                                reader = pypdf.PdfReader(io.BytesIO(content_bytes))
                                for p_idx, page in enumerate(reader.pages, 1):
                                    p_txt = page.extract_text() or ""
                                    if p_txt.strip():
                                        doc_pages.append({"file": fname, "page": p_idx, "text": p_txt})
                            elif fname.lower().endswith(".docx"):
                                import docx, io
                                doc = docx.Document(io.BytesIO(content_bytes))
                                full_txt = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
                                if full_txt.strip():
                                    doc_pages.append({"file": fname, "page": 1, "text": full_txt})
                        except Exception:
                            pass
                    raw_docs_text[label] = doc_pages
                st.session_state.tcnl_raw_docs_text = raw_docs_text

                # ── GỌI MODULE HỢP NHẤT NGỮ NGHĨA BẰNG AI (AI SEMANTIC RECONCILIATION) ──
                from core.doc_processor import tcnl_ai_semantic_reconciliation
                g_keys = test_keys if p2 == "Google API" else None
                o_keys = test_keys if p2 == "OpenAI" else None
                source_labels = list(source_buckets.keys())

                ai_reconciled = []
                try:
                    ai_reconciled = tcnl_ai_semantic_reconciliation(
                        source_results, p2, m2, g_keys, o_keys,
                        bilingual=st.session_state.tcnl_bilingual_toggle
                    )
                except Exception as e:
                    st.warning(f"⚠️ Lỗi kết nối AI Semantic Reconciliation: {str(e)}")
                    ai_reconciled = []

                if ai_reconciled and len(ai_reconciled) > 0:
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
                        
                        dd_v = src_vals.get("Dược điển", "")
                        coa_v = src_vals.get("COA", "")
                        if not badge or not chosen_val:
                            b, r, t, sc = _evaluate_comparison_decision(dd_v, coa_v)
                            if not badge: badge = b
                            if not rec: rec = r
                            if not chosen_val: chosen_val = t if t else dd_v
                            if not st_code or st_code == "none": st_code = sc
                            
                        row["Đánh giá & Khuyến nghị"] = badge
                        row["_recommendation"] = rec
                        row["_tightest_limit"] = chosen_val
                        row["_status_code"] = st_code
                        row["✅ Chốt"] = True
                        row["Giới hạn chốt"] = chosen_val
                        rows.append(row)
                    comparison_df = pd.DataFrame(rows)
                else:
                    # Fallback cục bộ quy tắc chuỗi chuẩn hóa
                    from ui_modules.ui_ho_so import _load_master
                    master_data = _load_master()
                    
                    mapped_source_results = {}
                    for label, items in source_results.items():
                        mapped_items = []
                        for item in items:
                            ten_raw = item.get("ten_chi_tieu", "").strip()
                            if ten_raw:
                                mapped_name = _match_name_to_master_tcnl(ten_raw, master_data)
                                new_name = mapped_name if mapped_name else ten_raw
                                mapped_items.append({
                                    "ten_chi_tieu": new_name,
                                    "gioi_han": item.get("gioi_han", "").strip()
                                })
                        mapped_source_results[label] = mapped_items

                    unified_names, source_map = _merge_criteria_union(mapped_source_results)
                    rows = []
                    for idx, name in enumerate(unified_names, 1):
                        row = {"_row_id": str(uuid.uuid4()), "STT": idx, "Tên Chỉ Tiêu": name}
                        for src in source_labels:
                            row[src] = source_map.get(name, {}).get(src, "")
                        
                        dd_val = source_map.get(name, {}).get("Dược điển", "")
                        coa_val = source_map.get(name, {}).get("COA", "")
                        badge, rec, tightest, st_code = _evaluate_comparison_decision(dd_val, coa_val)
                        
                        row["Đánh giá & Khuyến nghị"] = badge
                        row["_recommendation"] = rec
                        row["_tightest_limit"] = tightest
                        row["_status_code"] = st_code
                        
                        chosen_val = dd_val if dd_val else tightest
                        if not chosen_val:
                            for src in source_labels:
                                v = source_map.get(name, {}).get(src, "")
                                if v:
                                    chosen_val = v
                                    break
                        row["✅ Chốt"] = True
                        row["Giới hạn chốt"] = chosen_val
                        rows.append(row)
                    comparison_df = pd.DataFrame(rows)
                
                # Lưu vào session
                for k in list(st.session_state.keys()):
                    if k.startswith("chk_crit_card_") or k.startswith("txt_crit_final_"):
                        st.session_state.pop(k, None)
                st.session_state["_tcnl_editor_ver"] = st.session_state.get("_tcnl_editor_ver", 0) + 1
                st.session_state.tcnl_comparison_df = _ensure_row_ids(comparison_df)
                st.session_state.tcnl_source_labels = source_labels
                st.session_state.tcnl_p3 = p3
                st.session_state.tcnl_m3 = m3
                st.session_state.tcnl_chunk_size = chunk_size
                st.session_state.tcnl_max_workers = max_workers
                st.session_state.tcnl_template_file = template_file
                
                # Lưu files_data đã encode để tái dùng ở Node 3 (tránh encode lại)
                st.session_state.tcnl_all_files_data = all_files_data
                
                # Gom tất cả file gốc (giữ lại cho tương thích ngược nếu cần)
                all_files = []
                for files in source_buckets.values():
                    all_files.extend(files)
                st.session_state.tcnl_all_files = all_files
                
                st.session_state.tcnl_admin_data = {
                    "ten_thuong_mai": ten_nl,
                    "ten_nguyen_lieu": st.session_state.get("tcnl_monograph_name", ten_nl),
                    "nha_san_xuat": nha_sx,
                    "ma_hang": ma_hang,
                    "tieu_chuan": tieu_chuan,
                    "soan_thao": soan_thao,
                    "kiem_tra": kiem_tra,
                    "phe_duyet": phe_duyet,
                    "ngay_soan_thao": ngay_soan_thao,
                    "ngay_hieu_luc": ngay_hieu_luc,
                    "han_ra_soat": han_ra_soat,
                    "ngay_sua": ngay_sua,
                    "noi_dung_sua_doi": noi_dung_sua_doi,
                    "ly_do_sua_doi": ly_do_sua_doi,
                    "lan_bh": lan_bh,
                    "bao_quan": st.session_state.get("tcnl_bao_quan", ""),
                }
                
                st.session_state.tcnl_phase = 2
                st.session_state.tcnl_chot_done = False
                draw_progress(ph_progress, 100, "Hoàn tất! Chuyển sang bảng so sánh...")
                time.sleep(1)
                st.rerun()
                
            except Exception as e:
                st.error(f"❌ Lỗi Bước 1: {str(e)}\n\n{traceback.format_exc()}")
                st.stop()

    # RENDER CÁC BƯỚC TIẾP THEO (Nếu đã đạt phase tương ứng, không ẩn bước trước)
    if st.session_state.tcnl_phase >= 2:
        if "tcnl_comparison_df" not in st.session_state or st.session_state.tcnl_comparison_df is None:
            st.error("❌ Lỗi nội bộ: Không tìm thấy dữ liệu quét. Vui lòng chạy lại Bước 1.")
            st.session_state.tcnl_phase = 1
            st.rerun()
        elif st.session_state.tcnl_comparison_df.empty:
            st.warning("⚠️ AI không quét được chỉ tiêu nào từ tài liệu. Hãy kiểm tra lại:\n- API Key đã được kích hoạt chưa?\n- File tài liệu có chứa dữ liệu không?\n- Thử lại Bước 1 với tài liệu khác.")
            if st.button("🔄 Quay lại Bước 1", key="tcnl_back_to_step1_empty"):
                st.session_state.tcnl_phase = 1
                st.rerun()
        else:
            render_tcnl_phase_comparison()

    if st.session_state.tcnl_phase >= 3:
        render_tcnl_phase_draft()

    if st.session_state.tcnl_phase >= 4:
        render_tcnl_phase_download()