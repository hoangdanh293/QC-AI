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

from core.processing.criteria_matcher import _match_name_to_master, match_criteria_id_by_name

logger = logging.getLogger(__name__)

_CACHE_LOCK = threading.RLock()
_CACHE_GEN = 0
_STYLE_EXAMPLES_MAXSIZE = 64
_RELEVANT_METHOD_MAXSIZE = 128
_DYNAMIC_METHOD_CACHE = None
_PERSONAL_STYLE_CACHE = None
_STYLE_EXAMPLES_CACHE = OrderedDict()
_RELEVANT_METHOD_CACHE: OrderedDict[tuple, tuple[str, dict, dict]] = OrderedDict()


_HPLC_LEVEL3_TAGS = frozenset({
    "cot_hplc",
    "toc_do_dong",
    "detector",
    "the_tich_tiem",
    "tinh_thich_hop_he_thong",
})

_HPLC_CRITERIA_IDS = frozenset({
    "dinh_luong",
    "dinh_luong_hplc",
    "tap_chat_lien_quan",
    "tap_chat_hplc",
    "dung_moi_ton_du",
    "tap_chat_nitrosamine",
    "do_tinh_khiet_quang_hoc",
})

_HPLC_NAME_HINTS = (
    "hplc",
    "sắc ký",
    "sac ky",
    "chromatograph",
    "định lượng",
    "dinh luong",
    "assay",
    "tạp chất",
    "tap chat",
    "related substance",
    "impurit",
    "định tính",
    "dinh tinh",
    "identification",
    "tlc",
    "gc",
    "residual solvent",
)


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
        _RELEVANT_METHOD_CACHE.clear()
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
    if max_examples is not None and max_examples <= 0:
        return ""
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

    target_set = set(target_criteria_ids) if target_criteria_ids else set()

    def _collect_matched_examples(entry_data: dict) -> list[dict]:
        vi_du_list = entry_data.get("vi_du_chi_tiet", [])
        if not vi_du_list or not isinstance(vi_du_list, list):
            return []
        matched: list[dict] = []
        for vi_du in vi_du_list:
            if not isinstance(vi_du, dict):
                continue
            ten_ct = vi_du.get("ten_chi_tieu", "")
            noi_dung_mau = vi_du.get("noi_dung_mau", "")
            if not ten_ct or not noi_dung_mau:
                continue
            if not target_set:
                matched.append(vi_du)
                continue
            ma_ct = vi_du.get("ma_chi_tieu")
            if not ma_ct:
                ma_ct = match_criteria_id_by_name(ten_ct, criteria_master)
            is_match = False
            if ma_ct in target_set:
                is_match = True
            elif ma_ct and str(ma_ct).startswith("dinh_tinh") and "dinh_tinh" in target_set:
                is_match = True
            elif "dinh_tinh" in target_set and any(
                k in ten_ct.lower() for k in ("định tính", "identification")
            ):
                is_match = True
            if is_match:
                matched.append(vi_du)
        return matched

    if target_set:
        matched_entries: list[tuple[str, dict, list[dict]]] = []
        for entry_id, entry_data in entries.items():
            m_list = _collect_matched_examples(entry_data)
            if m_list:
                matched_entries.append((entry_id, entry_data, m_list))

        if matched_entries:
            matched_entries.sort(
                key=lambda item: (
                    1 if item[1].get("la_mau_vang", False) else 0,
                    len(item[2]),
                    _parse_ngay_tao(item[1].get("ngay_tao", "")),
                ),
                reverse=True,
            )
            selected_with_examples = matched_entries[:max_examples]
        else:
            sorted_fallback = sorted(
                entries.items(),
                key=lambda x: (
                    1 if x[1].get("la_mau_vang", False) else 0,
                    _parse_ngay_tao(x[1].get("ngay_tao", "")),
                ),
                reverse=True,
            )[:max_examples]
            selected_with_examples = [
                (eid, edata, (edata.get("vi_du_chi_tiet", []) or [])[:3])
                for eid, edata in sorted_fallback
            ]
    else:
        sorted_entries = sorted(
            entries.items(),
            key=lambda x: (
                1 if x[1].get("la_mau_vang", False) else 0,
                _parse_ngay_tao(x[1].get("ngay_tao", "")),
            ),
            reverse=True,
        )[:max_examples]
        selected_with_examples = [
            (eid, edata, _collect_matched_examples(edata))
            for eid, edata in sorted_entries
        ]

    if not selected_with_examples:
        return ""

    lines = []
    lines.append("══════════════════════════════════════════════════════")
    lines.append("📚 HỒ SƠ MẪU VÀNG — HỌC PHONG CÁCH TỪ HỒ SƠ THỰC TẾ")
    lines.append("══════════════════════════════════════════════════════")
    lines.append("Dưới đây là các ví dụ chỉ tiêu thực tế được phê duyệt.")
    lines.append("BẮT BUỘC học và áp dụng phong cách trình bày y hệt các mẫu này.")
    lines.append("")

    for entry_id, entry_data, matched_examples in selected_with_examples:
        ten_nl = entry_data.get("ten_nguyen_lieu", entry_id)
        loai_tl = entry_data.get("loai_tai_lieu", "")
        mo_ta = entry_data.get("mo_ta", "")
        la_mau_vang = entry_data.get("la_mau_vang", False)

        badge = "⭐ MẪU VÀNG" if la_mau_vang else "📄 Mẫu tham chiếu"
        lines.append(f"--- [{badge}] Hồ sơ: {ten_nl} ({loai_tl}) ---")
        if mo_ta:
            lines.append(f"Mô tả: {mo_ta}")

        if matched_examples:
            lines.append("Các ví dụ chỉ tiêu thực tế liên quan (HỌC PHONG CÁCH):")
            for vi_du in matched_examples:
                ten_ct = vi_du.get("ten_chi_tieu", "")
                noi_dung_mau = vi_du.get("noi_dung_mau", "")
                if not ten_ct or not noi_dung_mau:
                    continue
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


def get_reconciler_style_hints(max_examples: int = 2) -> str:
    """
    Trả về gợi ý phong cách gọn (<= 1000 ký tự) cho bước đối chiếu (tcnl_reconciler)
    về cách viết giới hạn, kết luận, và thuật ngữ từ personal_style.json & style_examples_library.json.
    """
    if max_examples is not None and max_examples <= 0:
        return ""
    base_dir = _get_base_dir()
    parts: list[str] = []

    ps_path = os.path.join(base_dir, "personal_style.json")
    try:
        if os.path.exists(ps_path):
            with open(ps_path, "r", encoding="utf-8") as f:
                ps_data = json.load(f)
            pc = ps_data.get("phong_cach_rut_ra", {}) if isinstance(ps_data, dict) else {}
            cach_viet = str(pc.get("cach_viet_gioi_han", "") or "").strip()
            mau_kl = str(pc.get("mau_ket_luan_chi_tieu", "") or "").strip()
            if cach_viet:
                parts.append(f"- Cách viết giới hạn chuẩn: {cach_viet[:300]}")
            if mau_kl:
                parts.append(f"- Mẫu kết luận: {mau_kl[:250]}")
    except Exception as exc:
        logger.debug("Could not read personal_style.json for reconciler hints: %s", exc)

    lib_path = os.path.join(base_dir, "style_examples_library.json")
    try:
        if os.path.exists(lib_path):
            with open(lib_path, "r", encoding="utf-8") as f:
                lib_data = json.load(f)
            entries = [
                (k, v) for k, v in lib_data.items()
                if k != "_meta" and isinstance(v, dict)
            ]
            entries.sort(
                key=lambda x: (
                    1 if x[1].get("la_mau_vang", False) else 0,
                    _parse_ngay_tao(x[1].get("ngay_tao", "")),
                ),
                reverse=True,
            )
            for _, edata in entries[:max_examples]:
                ten_nl = edata.get("ten_nguyen_lieu", "")
                for vd in (edata.get("vi_du_chi_tiet") or [])[:2]:
                    ten_ct = vd.get("ten_chi_tieu", "")
                    nd = str(vd.get("noi_dung_mau", "") or "").strip()
                    for line in nd.split("\n"):
                        low = line.lower()
                        if "yêu cầu" in low or "requirement" in low:
                            parts.append(f"- Mẫu ({ten_nl} - {ten_ct}): {line.strip()[:180]}")
                            break
    except Exception as exc:
        logger.debug("Could not read style_examples_library.json for reconciler hints: %s", exc)

    if not parts:
        return ""
    header = "📌 GỢI Ý PHONG CÁCH VIẾT GIỚI HẠN CHUẨN (TỪ KHO MẪU):\n"
    return (header + "\n".join(parts))[:1200]


def _safe_cap_do_phan_muc(c_info) -> int:
    if not isinstance(c_info, dict):
        return 2
    try:
        return int(c_info.get("cap_do_phan_muc", 2))
    except (TypeError, ValueError):
        return 2


def _format_method_block(m_id: str, m_info: dict) -> str:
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
    return m_desc


def _format_definition_block(c_id: str, c_info: dict) -> str:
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
    return c_desc


def _assemble_training_instructions(dynamic_methods_str: str, dynamic_definitions_str: str) -> str:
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
    return training_instructions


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

    dynamic_methods_desc = [
        _format_method_block(m_id, m_info)
        for m_id, m_info in method_library.items()
    ]
    dynamic_methods_str = "\n".join(dynamic_methods_desc)

    sorted_criteria = sorted(
        criteria_master.items(),
        key=lambda item: _safe_cap_do_phan_muc(item[1]),
    )
    dynamic_definitions_desc = [
        _format_definition_block(c_id, c_info)
        for c_id, c_info in sorted_criteria
    ]
    dynamic_definitions_str = "\n".join(dynamic_definitions_desc)

    training_instructions = _assemble_training_instructions(
        dynamic_methods_str, dynamic_definitions_str
    )
    if read_ok:
        with _CACHE_LOCK:
            if _CACHE_GEN == gen:
                _DYNAMIC_METHOD_CACHE = (training_instructions, criteria_master, method_library)
    return (training_instructions, criteria_master, method_library)


def get_relevant_method_instructions(
    target_criteria_ids=None,
    target_criteria_names=None,
    include_hplc_globals: bool | None = None,
) -> tuple[str, dict, dict]:
    """
    Lọc thông minh criteria_master & method_library theo đúng danh sách chỉ tiêu của lô hiện tại.
    Giữ khái niệm toàn cục Mức 1 & Mức 3 (chỉ chèn 5 tag Level-3 HPLC khi lô có chỉ tiêu sắc ký/định lượng/tạp/định tính);
    chỉ giữ các mục Mức 2 & phương pháp liên quan.
    Khi có chỉ tiêu chưa map (__unmapped_ hoặc tên lạ), đính kèm tóm tắt ngắn các phương pháp còn lại.
    """
    if not target_criteria_ids and not target_criteria_names:
        return get_dynamic_method_instructions()

    cache_key = (
        tuple(sorted(str(x) for x in (target_criteria_ids or []))),
        tuple(sorted(str(x) for x in (target_criteria_names or []))),
        include_hplc_globals,
    )
    with _CACHE_LOCK:
        if cache_key in _RELEVANT_METHOD_CACHE:
            _RELEVANT_METHOD_CACHE.move_to_end(cache_key)
            return _RELEVANT_METHOD_CACHE[cache_key]
        gen = _CACHE_GEN

    full_instructions, criteria_master, method_library = get_dynamic_method_instructions()

    matched_ids: set[str] = set()
    has_unmapped = False

    for cid in (target_criteria_ids or []):
        cid_str = str(cid)
        if cid_str.startswith("__unmapped_") or cid_str not in criteria_master:
            has_unmapped = True
        else:
            matched_ids.add(cid_str)

    for cname in (target_criteria_names or []):
        cname_str = str(cname or "").strip()
        if not cname_str:
            continue
        mid = _match_name_to_master(cname_str, criteria_master)
        if mid and mid in criteria_master:
            matched_ids.add(mid)
        else:
            has_unmapped = True

    global_ids = {
        c_id
        for c_id, c_info in criteria_master.items()
        if _safe_cap_do_phan_muc(c_info) != 2
    }

    matched_method_ids: set[str] = set()
    for c_id in matched_ids:
        c_info = criteria_master.get(c_id, {})
        if not isinstance(c_info, dict):
            continue
        methods = c_info.get("phuong_phap_ap_dung")
        if isinstance(methods, (list, tuple, set)):
            for m_id in methods:
                if m_id in method_library:
                    matched_method_ids.add(m_id)

    if any(str(c_id).startswith("dinh_tinh") for c_id in matched_ids):
        matched_method_ids.update(
            {"dinh_tinh", "dinh_tinh_nhom_1", "dinh_tinh_nhom_2"} & set(method_library.keys())
        )

    if include_hplc_globals is not None:
        need_hplc = bool(include_hplc_globals)
    else:
        raw_inputs_lower = " ".join(
            [str(x or "").lower() for x in (target_criteria_ids or [])]
            + [str(x or "").lower() for x in (target_criteria_names or [])]
        )
        need_hplc = (
            bool(matched_method_ids & {"dinh_luong_hplc", "sac_ky_lop_mong", "dien_di_mao_quan"})
            or bool(matched_ids & _HPLC_CRITERIA_IDS)
            or any(str(c_id).startswith("dinh_tinh") for c_id in matched_ids)
            or any(tok in raw_inputs_lower for tok in _HPLC_NAME_HINTS)
        )

    if not need_hplc:
        global_ids = global_ids - _HPLC_LEVEL3_TAGS

    dynamic_methods_desc = [
        _format_method_block(m_id, m_info)
        for m_id, m_info in method_library.items()
        if m_id in matched_method_ids
    ]

    remaining_methods = [
        (m_id, m_info)
        for m_id, m_info in method_library.items()
        if m_id not in matched_method_ids
    ]
    if (has_unmapped or not matched_method_ids) and remaining_methods:
        summary_lines = ["📋 TÓM TẮT CÁC PHƯƠNG PHÁP KHÁC (CHO CHỈ TIÊU MỚI/CHƯA MAP):"]
        for m_id, m_info in remaining_methods:
            m_name = m_info.get("ten_phuong_phap", m_id)
            cau_truc = m_info.get("cau_truc_dau_ra", {})
            if isinstance(cau_truc, dict) and cau_truc:
                tags_csv = ", ".join(str(k) for k in cau_truc.keys())
                summary_lines.append(f"  - {m_name} (Mã ID: {m_id}) — Tag: {tags_csv}")
            else:
                summary_lines.append(f"  - {m_name} (Mã ID: {m_id})")
        dynamic_methods_desc.append("\n".join(summary_lines))

    dynamic_methods_str = "\n".join(dynamic_methods_desc)

    selected_cids = global_ids | matched_ids
    sorted_criteria = sorted(
        ((c_id, c_info) for c_id, c_info in criteria_master.items() if c_id in selected_cids),
        key=lambda item: _safe_cap_do_phan_muc(item[1]),
    )
    dynamic_definitions_desc = [
        _format_definition_block(c_id, c_info)
        for c_id, c_info in sorted_criteria
    ]
    dynamic_definitions_str = "\n".join(dynamic_definitions_desc)

    training_instructions = _assemble_training_instructions(
        dynamic_methods_str, dynamic_definitions_str
    )
    result = (training_instructions, criteria_master, method_library)

    if criteria_master or method_library:
        with _CACHE_LOCK:
            if _CACHE_GEN == gen:
                _RELEVANT_METHOD_CACHE[cache_key] = result
                _RELEVANT_METHOD_CACHE.move_to_end(cache_key)
                while len(_RELEVANT_METHOD_CACHE) > _RELEVANT_METHOD_MAXSIZE:
                    _RELEVANT_METHOD_CACHE.popitem(last=False)

    return result
