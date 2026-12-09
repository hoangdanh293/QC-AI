# -*- coding: utf-8 -*-
"""
Thread-safe module-level caches for personal style, style examples, and dynamic
method/criteria instructions.
"""

import json
import logging
import os
import sys
import threading
from collections import OrderedDict
from datetime import datetime

from core.processing.criteria_matcher import match_criteria_id_by_name

logger = logging.getLogger(__name__)

_CACHE_LOCK = threading.RLock()
_CACHE_GEN = 0
_STYLE_EXAMPLES_MAXSIZE = 64
_DYNAMIC_METHOD_CACHE = None
_PERSONAL_STYLE_CACHE = None
_STYLE_EXAMPLES_CACHE = OrderedDict()


def _get_base_dir() -> str:
    """Resolve repo root via core.doc_processor.__file__ when loaded (supports test patching)."""
    doc_proc = sys.modules.get("core.doc_processor")
    ref_file = getattr(doc_proc, "__file__", None) if doc_proc is not None else None
    if ref_file:
        return os.path.dirname(os.path.dirname(os.path.abspath(ref_file)))
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def invalidate_instruction_cache():
    """
    Xóa toàn bộ module-level cache khi người dùng lưu thay đổi vào:
      - criteria_master.json
      - personal_style.json
      - method_library.json
      - style_examples_library.json
    """
    global _DYNAMIC_METHOD_CACHE, _PERSONAL_STYLE_CACHE, _CACHE_GEN
    with _CACHE_LOCK:
        _CACHE_GEN += 1
        _DYNAMIC_METHOD_CACHE = None
        _PERSONAL_STYLE_CACHE = None
        _STYLE_EXAMPLES_CACHE.clear()
    logger.info("[CACHE] Instruction cache invalidated.")


def _parse_ngay_tao(val):
    if not val:
        return datetime.min
    s = str(val).strip()
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return datetime.min


def get_personal_style_instructions():
    """
    Đọc personal_style.json để lấy phong cách viết hồ sơ cá nhân.
    Trả về chuỗi instructions để chèn vào System Prompt.
    """
    global _PERSONAL_STYLE_CACHE
    with _CACHE_LOCK:
        if _PERSONAL_STYLE_CACHE is not None:
            return _PERSONAL_STYLE_CACHE
        gen = _CACHE_GEN

    base_dir = _get_base_dir()
    style_path = os.path.join(base_dir, "personal_style.json")

    try:
        if not os.path.exists(style_path):
            return ""
        with open(style_path, "r", encoding="utf-8") as f:
            style_data = json.load(f)
    except Exception:
        return ""

    phong_cach = style_data.get("phong_cach_rut_ra", {})
    mo_ta_chung = style_data.get("mo_ta_chung", "").strip()
    so_ho_so = style_data.get("so_ho_so_da_hoc", 0)

    has_content = (
        mo_ta_chung
        or phong_cach.get("quy_tac_viet_lach")
        or phong_cach.get("cum_tu_uu_dung")
        or phong_cach.get("cau_truc_hplc")
        or phong_cach.get("cach_viet_gioi_han")
        or phong_cach.get("cach_bat_dau_sop")
    )
    if not has_content:
        return ""

    lines = []
    lines.append("══════════════════════════════════════════════════════")
    lines.append("⭐ PHONG CÁCH CÁ NHÂN BẮT BUỘC TUÂN THEO (PERSONAL STYLE PROFILE)")
    lines.append("══════════════════════════════════════════════════════")
    ho_so_info = f"{so_ho_so} hồ sơ"
    lines.append(f"Đây là phong cách làm hồ sơ kiểm nghiệm được rút ra từ {ho_so_info} mẫu thực tế.")
    lines.append("BẮT BUỘC áp dụng toàn bộ phong cách này khi tạo nội dung hồ sơ mới.")
    lines.append("")

    if mo_ta_chung:
        lines.append(f"📌 Mô tả tổng quát phong cách: {mo_ta_chung}")
        lines.append("")

    quy_tac = phong_cach.get("quy_tac_viet_lach", [])
    if quy_tac:
        lines.append("📋 Quy tắc viết lách bắt buộc:")
        for i, rule in enumerate(quy_tac, 1):
            if rule and rule.strip():
                lines.append(f"  {i}. {rule.strip()}")
        lines.append("")

    cum_tu = phong_cach.get("cum_tu_uu_dung", {})
    if cum_tu:
        lines.append("💬 Cụm từ ưa dùng (BẮT BUỘC dùng y nguyên):")
        for key, val in cum_tu.items():
            if val and str(val).strip():
                lines.append(f"  • [{key}]: {str(val).strip()}")
        lines.append("")

    cau_truc_hplc = phong_cach.get("cau_truc_hplc", "").strip()
    if cau_truc_hplc:
        lines.append("🔬 Cấu trúc trình bày HPLC đặc trưng:")
        lines.append(cau_truc_hplc)
        lines.append("")

    cau_truc_tlc = phong_cach.get("cau_truc_tlc", "").strip()
    if cau_truc_tlc:
        lines.append("🔬 Cấu trúc trình bày TLC đặc trưng:")
        lines.append(cau_truc_tlc)
        lines.append("")

    cau_truc_chuan_do = phong_cach.get("cau_truc_chuan_do", "").strip()
    if cau_truc_chuan_do:
        lines.append("🔬 Cấu trúc trình bày Chuẩn độ đặc trưng:")
        lines.append(cau_truc_chuan_do)
        lines.append("")

    cau_truc_dinh_tinh = phong_cach.get("cau_truc_dinh_tinh", "").strip()
    if cau_truc_dinh_tinh:
        lines.append("🔬 Cấu trúc trình bày Định tính đặc trưng:")
        lines.append(cau_truc_dinh_tinh)
        lines.append("")

    cach_viet_gioi_han = phong_cach.get("cach_viet_gioi_han", "").strip()
    if cach_viet_gioi_han:
        lines.append("📏 Cách viết giới hạn/yêu cầu:")
        lines.append(cach_viet_gioi_han)
        lines.append("")

    cach_bat_dau_sop = phong_cach.get("cach_bat_dau_sop", "").strip()
    if cach_bat_dau_sop:
        lines.append("✍️ Cách bắt đầu nội dung SOP:")
        lines.append(cach_bat_dau_sop)
        lines.append("")

    quy_tac_boc_tach = phong_cach.get("quy_tac_boc_tach", "").strip()
    if quy_tac_boc_tach:
        lines.append("🔍 Quy tắc nhận diện và phân tách chỉ tiêu:")
        lines.append(quy_tac_boc_tach)
        lines.append("")

    tu_dien = phong_cach.get("tu_dien_thuat_ngu", {})
    if tu_dien:
        lines.append("📖 Từ điển thuật ngữ chuẩn (BẮT BUỘC dùng đúng thuật ngữ):")
        for term, definition in tu_dien.items():
            if term and definition and str(definition).strip():
                lines.append(f'  • "{term}": {str(definition).strip()}')
        lines.append("")

    mau_ket_luan = phong_cach.get("mau_ket_luan_chi_tieu", "").strip()
    if mau_ket_luan:
        lines.append("🎯 Mẫu kết luận chuẩn của chỉ tiêu (Yêu cầu):")
        lines.append(mau_ket_luan)
        lines.append("")

    ghi_chu = phong_cach.get("ghi_chu_them", "").strip()
    if ghi_chu:
        lines.append("📝 Ghi chú ưu tiên cao nhất (AI phải áp dụng trước):")
        lines.append(ghi_chu)
        lines.append("")

    result = "\n".join(lines)
    with _CACHE_LOCK:
        if _CACHE_GEN == gen:
            _PERSONAL_STYLE_CACHE = result
    return result


def get_relevant_style_examples(target_criteria_ids=None, max_examples=5):
    """
    Lấy các hồ sơ mẫu từ style_examples_library.json để AI học phong cách.
    Ưu tiên các hồ sơ được đánh dấu là 'mau_vang' (Gold Standard).
    """
    cache_key = (frozenset(target_criteria_ids) if target_criteria_ids else None, max_examples)
    with _CACHE_LOCK:
        if cache_key in _STYLE_EXAMPLES_CACHE:
            _STYLE_EXAMPLES_CACHE.move_to_end(cache_key)
            return _STYLE_EXAMPLES_CACHE[cache_key]
        gen = _CACHE_GEN

    base_dir = _get_base_dir()
    lib_path = os.path.join(base_dir, "style_examples_library.json")
    criteria_path = os.path.join(base_dir, "criteria_master.json")

    criteria_master = {}
    try:
        if os.path.exists(criteria_path):
            with open(criteria_path, "r", encoding="utf-8") as f:
                criteria_master = json.load(f)
    except Exception as exc:
        logger.debug("Could not read criteria_master.json for style examples: %s", exc)

    try:
        if not os.path.exists(lib_path):
            return ""
        with open(lib_path, "r", encoding="utf-8") as f:
            lib_data = json.load(f)
    except Exception:
        return ""

    entries = {k: v for k, v in lib_data.items() if k != "_meta" and isinstance(v, dict)}
    if not entries:
        return ""

    sorted_entries = sorted(
        entries.items(),
        key=lambda x: (
            1 if x[1].get("la_mau_vang", False) else 0,
            _parse_ngay_tao(x[1].get("ngay_tao", "")),
        ),
        reverse=True,
    )
    selected = sorted_entries[:max_examples]
    if not selected:
        return ""

    lines = []
    lines.append("══════════════════════════════════════════════════════")
    lines.append("📚 HỒ SƠ MẪU VÀNG — HỌC PHONG CÁCH TỪ HỒ SƠ THỰC TẾ")
    lines.append("══════════════════════════════════════════════════════")
    lines.append("Dưới đây là các ví dụ chỉ tiêu thực tế được phê duyệt.")
    lines.append("BẮT BUỘC học và áp dụng phong cách trình bày y hệt các mẫu này.")
    lines.append("")

    for entry_id, entry_data in selected:
        ten_nl = entry_data.get("ten_nguyen_lieu", entry_id)
        loai_tl = entry_data.get("loai_tai_lieu", "")
        mo_ta = entry_data.get("mo_ta", "")
        la_mau_vang = entry_data.get("la_mau_vang", False)
        vi_du_chi_tiet = entry_data.get("vi_du_chi_tiet", [])

        badge = "⭐ MẪU VÀNG" if la_mau_vang else "📄 Mẫu tham chiếu"
        lines.append(f"--- [{badge}] Hồ sơ: {ten_nl} ({loai_tl}) ---")
        if mo_ta:
            lines.append(f"Mô tả: {mo_ta}")

        matched_examples = []
        if vi_du_chi_tiet and isinstance(vi_du_chi_tiet, list):
            for vi_du in vi_du_chi_tiet:
                ten_ct = vi_du.get("ten_chi_tieu", "")
                noi_dung_mau = vi_du.get("noi_dung_mau", "")
                if not ten_ct or not noi_dung_mau:
                    continue

                ma_ct = vi_du.get("ma_chi_tieu")
                if not ma_ct:
                    ma_ct = match_criteria_id_by_name(ten_ct, criteria_master)

                if target_criteria_ids:
                    is_match = False
                    if ma_ct in target_criteria_ids:
                        is_match = True
                    elif ma_ct and ma_ct.startswith("dinh_tinh") and "dinh_tinh" in target_criteria_ids:
                        is_match = True
                    elif "dinh_tinh" in target_criteria_ids and any(
                        k in ten_ct.lower() for k in ("định tính", "identification")
                    ):
                        is_match = True

                    if is_match:
                        matched_examples.append(vi_du)
                else:
                    matched_examples.append(vi_du)

        if target_criteria_ids and not matched_examples:
            matched_examples = vi_du_chi_tiet[:3]

        if matched_examples:
            lines.append("Các ví dụ chỉ tiêu thực tế liên quan (HỌC PHONG CÁCH):")
            for vi_du in matched_examples:
                ten_ct = vi_du.get("ten_chi_tieu", "")
                noi_dung_mau = vi_du.get("noi_dung_mau", "")
                lines.append(f"  🔸 Chỉ tiêu [{ten_ct}]:")
                if len(noi_dung_mau) > 3000:
                    cut_pos = noi_dung_mau.rfind("\n", 0, 3000)
                    if cut_pos < 2000:
                        cut_pos = 3000
                    noi_dung_preview = noi_dung_mau[:cut_pos] + "\n    [...Đã cắt bớt...]"
                else:
                    noi_dung_preview = noi_dung_mau
                indented_content = "\n".join(f"    {line}" for line in noi_dung_preview.split("\n"))
                lines.append(indented_content)
                lines.append("")

        lines.append("")

    result_str = "\n".join(lines)
    with _CACHE_LOCK:
        if _CACHE_GEN == gen:
            _STYLE_EXAMPLES_CACHE[cache_key] = result_str
            _STYLE_EXAMPLES_CACHE.move_to_end(cache_key)
            while len(_STYLE_EXAMPLES_CACHE) > _STYLE_EXAMPLES_MAXSIZE:
                _STYLE_EXAMPLES_CACHE.popitem(last=False)
    return result_str


def get_dynamic_method_instructions():
    """
    Nạp dữ liệu từ criteria_master.json và method_library.json
    để huấn luyện AI về cấu trúc và thuộc tính cần bóc tách.
    """
    global _DYNAMIC_METHOD_CACHE
    with _CACHE_LOCK:
        if _DYNAMIC_METHOD_CACHE is not None:
            return _DYNAMIC_METHOD_CACHE
        gen = _CACHE_GEN

    base_dir = _get_base_dir()
    criteria_path = os.path.join(base_dir, "criteria_master.json")
    method_path = os.path.join(base_dir, "method_library.json")

    criteria_master = {}
    method_library = {}
    read_ok = True

    try:
        if os.path.exists(criteria_path):
            with open(criteria_path, "r", encoding="utf-8") as f:
                criteria_master = json.load(f)
        if os.path.exists(method_path):
            with open(method_path, "r", encoding="utf-8") as f:
                method_library = json.load(f)
    except Exception as e:
        read_ok = False
        logger.warning("Lỗi nạp criteria_master/method_library: %s", e)

    dynamic_methods_desc = []
    for m_id, m_info in method_library.items():
        m_name = m_info.get("ten_phuong_phap", m_id)
        nhan_dien = ", ".join(m_info.get("tu_khoa_nhan_dien", []))
        loai_tru = ", ".join(m_info.get("tu_khoa_loai_tru", []))
        cau_truc = m_info.get("cau_truc_dau_ra", {})
        vi_du_mau = m_info.get("vi_du_mau", [])

        m_desc = f"🔹 Phương pháp: {m_name} (Mã ID: {m_id})\n"
        if nhan_dien:
            m_desc += f"  - Từ khóa nhận diện: {nhan_dien}\n"
        if loai_tru:
            m_desc += f"  - Từ khóa loại trừ: {loai_tru}\n"
        if cau_truc:
            m_desc += "  - Cấu trúc/Thuộc tính (Tag) bắt buộc phải trích xuất:\n"
            for tag_k, tag_desc in cau_truc.items():
                m_desc += f"    * `{tag_k}`: {tag_desc}\n"
        if vi_du_mau and isinstance(vi_du_mau, list):
            m_desc += "  - Các ví dụ mẫu Few-Shot (Học tập):\n"
            for idx, ex in enumerate(vi_du_mau):
                van_ban_goc = ex.get("van_ban_goc", "").strip()
                ket_qua_mong_muon = ex.get("ket_qua_mong_muon", "").strip()
                if van_ban_goc and ket_qua_mong_muon:
                    m_desc += f"    * Ví dụ {idx+1}:\n"
                    m_desc += f'      + Văn bản gốc: "{van_ban_goc}"\n'
                    m_desc += f'      + Kết quả mong muốn: "{ket_qua_mong_muon}"\n'
        dynamic_methods_desc.append(m_desc)

    dynamic_methods_str = "\n".join(dynamic_methods_desc)

    dynamic_definitions_desc = []
    sorted_criteria = sorted(
        criteria_master.items(),
        key=lambda item: int(item[1].get("cap_do_phan_muc", 2)),
    )

    for c_id, c_info in sorted_criteria:
        loai = c_info.get("loai_khai_bao", "Chỉ tiêu")
        ten_hien_thi = c_info.get("ten_hien_thi", c_id)
        tu_dien = c_info.get("tu_dien_dich", "")
        quy_tac = c_info.get("quy_tac_ngu_canh", {})
        muc = c_info.get("cap_do_phan_muc", 2)
        vi_du_mau = c_info.get("vi_du_mau", [])

        c_desc = f"🔸 Khái niệm/Định nghĩa (Phân cấp Mức {muc} - {loai}): {ten_hien_thi} (Mã ID/Tag: {c_id})\n"
        if tu_dien:
            c_desc += f"  - Hướng dẫn dịch/từ điển: {tu_dien}\n"
        if quy_tac and isinstance(quy_tac, dict):
            c_desc += "  - Quy tắc phân biệt ngữ cảnh:\n"
            for src_type, rule_text in quy_tac.items():
                if rule_text.strip():
                    c_desc += f"    * Khi bóc tách từ nguồn {src_type}: {rule_text.strip()}\n"
        if vi_du_mau and isinstance(vi_du_mau, list):
            c_desc += "  - Các ví dụ mẫu Few-Shot (Học tập):\n"
            for idx, ex in enumerate(vi_du_mau):
                van_ban_goc = ex.get("van_ban_goc", "").strip()
                ket_qua_mong_muon = ex.get("ket_qua_mong_muon", "").strip()
                if van_ban_goc and ket_qua_mong_muon:
                    c_desc += f"    * Ví dụ {idx+1}:\n"
                    c_desc += f'      + Văn bản gốc: "{van_ban_goc}"\n'
                    c_desc += f'      + Kết quả mong muốn: "{ket_qua_mong_muon}"\n'
        dynamic_definitions_desc.append(c_desc)

    dynamic_definitions_str = "\n".join(dynamic_definitions_desc)

    training_instructions = f"""
══════════════════════════════════════════════════════
DỮ LIỆU HUẤN LUYỆN BỔ SUNG: THƯ VIỆN PHƯƠNG PHÁP KIỂM NGHIỆM ĐỘNG (METHOD LIBRARY)
══════════════════════════════════════════════════════
Dưới đây là các phương pháp kiểm nghiệm, thuộc tính (Tag) và ví dụ mẫu đi kèm đã được định cấu hình trong hệ thống.
Khi bóc tách một chỉ tiêu, hãy đối chiếu và BẮT BUỘC trích xuất đầy đủ thông tin của các thuộc tính (Tag) tương ứng để điền vào phần nội dung phương pháp (SOP/Cách làm).
Nếu chỉ tiêu hoặc phương pháp không nằm trong danh sách huấn luyện cụ thể, hãy tự động phân tích và dịch sát nghĩa chuyên ngành dược điển/kiểm nghiệm chất lượng (QA/QC):

{dynamic_methods_str}
"""

    if dynamic_definitions_str.strip():
        training_instructions += f"""
══════════════════════════════════════════════════════
DỮ LIỆU HUẤN LUYỆN BỔ SUNG: CÁC KHÁI NIỆM & ĐỊNH NGHĨA NGỮ CẢNH (CONCEPTUAL DICTIONARY)
══════════════════════════════════════════════════════
Hệ thống sử dụng cấu trúc phân tầng cấp độ (Mức 1 đến Mức 4) để định nghĩa và tổ chức các khái niệm:
- **Mức 1 (Nhóm lớn):** Các tiêu đề cha bao quát (Ví dụ: CHARACTERS, IDENTIFICATION). Nhóm lớn này bao gồm các chỉ tiêu con ở Mức 2.
- **Mức 2 (Chỉ tiêu con):** Các chỉ tiêu thực tế cần bóc tách (Ví dụ: tinh_chat, do_tan, dinh_tinh_a). Mức này nằm trong Mức 1.
- **Mức 3 (Khái niệm trong chỉ tiêu / Thuộc tính):** Các thông số, tag bóc tách của phương pháp (Ví dụ: cot_sac_ky_hplc, pha_dong, toc_do_dong_hplc). Mức này dùng để mô tả chi tiết cách tiến hành của Mức 2.
- **Mức 4 (Chi tiết cấu hình con nhỏ hơn):** Các tham số nhỏ/chi tiết cấu hình con của tag mức 3 (Ví dụ: chieu_dai_cot, kich_thuoc_hat). Mức này thuộc về cấu hình của Mức 3.

Hãy áp dụng nghiêm ngặt các khái niệm, từ khóa đồng nghĩa, cấu trúc phân cấp dưới đây khi phân tích và dịch thuật:

{dynamic_definitions_str}
"""
    if read_ok:
        with _CACHE_LOCK:
            if _CACHE_GEN == gen:
                _DYNAMIC_METHOD_CACHE = (training_instructions, criteria_master, method_library)
    return (training_instructions, criteria_master, method_library)
