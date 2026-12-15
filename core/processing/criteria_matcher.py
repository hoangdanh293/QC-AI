# -*- coding: utf-8 -*-
"""
Unified CriteriaMatcher consolidating all 4 criteria-to-master matchers across
document processing and UI modules.
Filters criteria_master by cap_do_phan_muc in (1, 2) and preserves canonical
aliases (e.g., "ph" -> "do_pH") and ion separation (e.g., "Hàm lượng Kali").
"""

import re
import unicodedata
from difflib import SequenceMatcher

ALIASES_EXACT: dict[str, str] = {
    "định tính": "dinh_tinh",
    "identification": "dinh_tinh",
    "qualitative tests": "dinh_tinh",
    "định tính a": "dinh_tinh_a",
    "định tính b": "dinh_tinh_b",
    "định tính c": "dinh_tinh_c",
    "định tính d": "dinh_tinh_d",
    "định tính e": "dinh_tinh_e",
    "định tính f": "dinh_tinh_f",
    "identification a": "dinh_tinh_a",
    "identification b": "dinh_tinh_b",
    "identification c": "dinh_tinh_c",
    "identification d": "dinh_tinh_d",
    "identification e": "dinh_tinh_e",
    "identification f": "dinh_tinh_f",
    "identification test a": "dinh_tinh_a",
    "identification test b": "dinh_tinh_b",
    "identification test c": "dinh_tinh_c",
    "identification test d": "dinh_tinh_d",
    "identification test e": "dinh_tinh_e",
    "identification test f": "dinh_tinh_f",
    "cảm quan": "cam_quan",
    "appearance": "cam_quan",
    "description": "cam_quan",
    "tính chất": "cac_tinh_chat",
    "characters": "cac_tinh_chat",
    "mùi": "mui",
    "odor": "mui",
    "độ tan": "do_tan",
    "solubility": "do_tan",
    "độ trong và màu sắc dung dịch": "cam_quan_dung_dich",
    "độ trong và màu sắc của dung dịch": "cam_quan_dung_dich",
    "cảm quan dung dịch": "cam_quan_dung_dich",
    "appearance of solution": "cam_quan_dung_dich",
    "độ trong và mức độ nhuộm màu": "cam_quan_dung_dich",
    "độ trong": "cam_quan_dung_dich",
    "clarity of solution": "cam_quan_dung_dich",
    "ph": "do_pH",
    "độ ph": "do_pH",
    "do ph": "do_pH",
    "ph dung dịch": "do_pH",
    "ph dung dich": "do_pH",
    "giới hạn acid - kiềm": "acid_kiem",
    "giới hạn acid-kiềm": "acid_kiem",
    "acid hoặc kiềm": "acid_kiem",
    "acid-kiềm": "acid_kiem",
    "độ kiềm": "acid_kiem",
    "tính kiềm": "acid_kiem",
    "độ acid": "acid_kiem",
    "tính acid": "acid_kiem",
    "tính acid và base": "acid_kiem",
    "alkalinity": "acid_kiem",
    "acidity": "acid_kiem",
    "acidity or alkalinity": "acid_kiem",
    "acidity/alkalinity": "acid_kiem",
    "kim loại nặng": "kim_loai_nang",
    "heavy metals": "kim_loai_nang",
    "sắt": "gioi_han_sat",
    "giới hạn sắt": "gioi_han_sat",
    "iron": "gioi_han_sat",
    "limit of iron": "gioi_han_sat",
    "amoni": "gioi_han_amoni",
    "giới hạn amoni": "gioi_han_amoni",
    "ammonium": "gioi_han_amoni",
    "nhôm": "gioi_han_nhom",
    "giới hạn nhôm": "gioi_han_nhom",
    "aluminium": "gioi_han_nhom",
    "arsenic": "gioi_han_arsenic",
    "giới hạn arsenic": "gioi_han_arsenic",
    "natri": "gioi_han_natri",
    "giới hạn natri": "gioi_han_natri",
    "sodium": "gioi_han_natri",
    "barium": "gioi_han_barium",
    "giới hạn barium": "gioi_han_barium",
    "kali": "gioi_han_Potassium",
    "potassium": "gioi_han_Potassium",
    "giới hạn kali": "gioi_han_Potassium",
    "giới hạn potassium": "gioi_han_Potassium",
    "magnesi và các kim loại kiềm thổ": "gioi_han_magnesium_va_kim_loai_kiem_tho",
    "magnesi và kim loại kiềm thổ": "gioi_han_magnesium_va_kim_loai_kiem_tho",
    "magnesium and alkaline-earth metals": "gioi_han_magnesium_va_kim_loai_kiem_tho",
    "clorid": "gioi_han_clorid",
    "clorua": "gioi_han_clorid",
    "chloride": "gioi_han_clorid",
    "chlorides": "gioi_han_clorid",
    "giới hạn clorid": "gioi_han_clorid",
    "giới hạn chloride": "gioi_han_clorid",
    "sulfat": "gioi_han_sulfat",
    "sulfate": "gioi_han_sulfat",
    "sulfates": "gioi_han_sulfat",
    "giới hạn sulfat": "gioi_han_sulfat",
    "giới hạn sulfate": "gioi_han_sulfat",
    "iodid": "gioi_han_iodide",
    "iodide": "gioi_han_iodide",
    "iodides": "gioi_han_iodide",
    "giới hạn iodid": "gioi_han_iodide",
    "giới hạn iodide": "gioi_han_iodide",
    "bromid": "bromide",
    "bromide": "bromide",
    "bromides": "bromide",
    "giới hạn bromid": "bromide",
    "giới hạn bromide": "bromide",
    "phosphate": "gioi_han_phosphate",
    "phosphates": "gioi_han_phosphate",
    "giới hạn phosphate": "gioi_han_phosphate",
    "nitrite": "gioi_han_nitrite",
    "nitrites": "gioi_han_nitrite",
    "giới hạn nitrite": "gioi_han_nitrite",
    "ferrocyanide": "ferrocyanide",
    "ferrocyanides": "ferrocyanide",
    "mất khối lượng do sấy": "mat_khoi_luong_do_say",
    "mất khối lượng do làm khô": "mat_khoi_luong_do_say",
    "loss on drying": "mat_khoi_luong_do_say",
    "lod": "mat_khoi_luong_do_say",
    "mất khối lượng do nung": "mat_khoi_luong_do_nung",
    "loss on ignition": "mat_khoi_luong_do_nung",
    "tro sulfat": "tro_sulfat",
    "tro sulfate": "tro_sulfat",
    "sulfated ash": "tro_sulfat",
    "sulphated ash": "tro_sulfat",
    "cắn sau nung": "can_sau_nung",
    "residue on ignition": "can_sau_nung",
    "nước": "ham_luong_nuoc",
    "hàm lượng nước": "ham_luong_nuoc",
    "water": "ham_luong_nuoc",
    "water content": "ham_luong_nuoc",
    "tạp chất liên quan": "tap_chat_lien_quan",
    "related substances": "tap_chat_lien_quan",
    "tạp chất": "tap_chat_lien_quan",
    "impurities": "tap_chat_lien_quan",
    "định lượng": "dinh_luong",
    "assay": "dinh_luong",
    "định lượng hplc": "dinh_luong_hplc",
    "định lượng bằng hplc": "dinh_luong_hplc",
    "assay by hplc": "dinh_luong_hplc",
    "góc quay cực riêng": "goc_quay_cuc_rieng",
    "specific optical rotation": "goc_quay_cuc_rieng",
    "specific rotation": "goc_quay_cuc_rieng",
    "góc quay cực": "goc_quay_cuc",
    "optical rotation": "goc_quay_cuc",
    "tỷ trọng": "ty_trong",
    "specific gravity": "ty_trong",
    "density": "ty_trong",
    "relative density": "ty_trong",
    "chỉ số acid": "chi_so_acid",
    "acid value": "chi_so_acid",
    "chỉ số iodine": "chi_so_iodine",
    "iodine value": "chi_so_iodine",
    "chỉ số peroxide": "chi_so_peroxide",
    "peroxide value": "chi_so_peroxide",
    "chỉ số hydroxyl": "chi_so_hydroxyl",
    "hydroxyl value": "chi_so_hydroxyl",
    "chỉ số xà phòng hóa": "chi_so_xa_phong_hoa",
    "saponification value": "chi_so_xa_phong_hoa",
    "chất không xà phòng hóa": "chat_khong_xa_phong_hoa",
    "unsaponifiable matter": "chat_khong_xa_phong_hoa",
    "chất không tan trong nước": "chat_khong_tan_trong_nuoc",
    "water insoluble matter": "chat_khong_tan_trong_nuoc",
    "water-insoluble matter": "chat_khong_tan_trong_nuoc",
    "insoluble matter": "chat_khong_tan_trong_nuoc",
    "chất có thể chiết bằng ether": "chat_co_the_chiet_bang_ether",
    "ether extractable matter": "chat_co_the_chiet_bang_ether",
    "so sánh màu": "so_sanh_mau",
    "comparison of samples": "so_sanh_mau",
    "so màu": "so_mau",
    "dung dịch s": "dung_dich_S",
    "solution s": "dung_dich_S",
    "giới hạn nhiễm khuẩn": "gioi_han_nhiem_khuan",
    "nhiễm khuẩn": "gioi_han_nhiem_khuan",
    "microbial limit": "gioi_han_nhiem_khuan",
    "microbiological examination": "gioi_han_nhiem_khuan",
    "giới hạn chì": "kim_loai_chi",
    "chì": "kim_loai_chi",
    "lead": "kim_loai_chi",
    "elemental lead": "kim_loai_chi",
    "giới hạn cadmi": "kim_loai_cadmi",
    "cadmium": "kim_loai_cadmi",
    "giới hạn thủy ngân": "kim_loai_thuy_ngan",
    "mercury": "kim_loai_thuy_ngan",
    "giới hạn cobalt": "kim_loai_cobalt",
    "cobalt": "kim_loai_cobalt",
    "giới hạn nickel": "kim_loai_nickel",
    "nickel": "kim_loai_nickel",
    "giới hạn vanadi": "kim_loai_vanadi",
    "vanadium": "kim_loai_vanadi",
    "giới hạn đồng": "kim_loai_dong",
    "copper": "kim_loai_dong",
    "dung môi tồn dư": "dung_moi_ton_du",
    "tồn dư dung môi": "dung_moi_ton_du",
    "residual solvents": "dung_moi_ton_du",
    "organic volatile impurities": "dung_moi_ton_du",
    "nội độc tố vi khuẩn": "noi_doc_to_vi_khuan",
    "bacterial endotoxins": "noi_doc_to_vi_khuan",
    "endotoxins": "noi_doc_to_vi_khuan",
    "độ vô khuẩn": "do_vo_khuan",
    "sterility": "do_vo_khuan",
    "độ dẫn điện": "do_dan_dien",
    "conductivity": "do_dan_dien",
    "nhiệt độ nóng chảy": "nhiet_do_nong_chay",
    "melting point": "nhiet_do_nong_chay",
    "melting range": "nhiet_do_nong_chay",
    "chỉ số khúc xạ": "chi_so_khuc_xa",
    "refractive index": "chi_so_khuc_xa",
    "độ tinh khiết quang học": "do_tinh_khiet_quang_hoc",
    "enantiomeric purity": "do_tinh_khiet_quang_hoc",
    "tạp chất nitrosamine": "tap_chat_nitrosamine",
    "nitrosamines": "tap_chat_nitrosamine",
    "kích thước tiểu phân": "kich_thuoc_tieu_phan",
    "particle size": "kich_thuoc_tieu_phan",
}

_SEARCH_SYNONYMS: dict[str, str] = {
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
    "do kiem": "gioi han acid kiem",
    "tinh kiem": "gioi han acid kiem",
    "alkalinity": "gioi han acid kiem",
    "tinh acid va base": "gioi han acid kiem",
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

_ION_KEYWORDS = (
    "kali", "potassium", "natri", "sodium", "calci", "calcium",
    "sat", "iron", "nhom", "aluminium", "zinc", "kem", "magnesi", "magnesium",
)

_SUBSTANCE_TOKENS = {
    "sat", "nhom", "barium", "calci", "magnesium", "kem", "chi", "asen",
    "bromide", "iodide", "chloride", "sulfate", "ammonium", "ferrocyanide",
    "phosphate", "nitrite", "bari", "clorid", "sulfat", "amoni", "phat", "zinc",
    "magnesi", "ferocyanid", "bromides", "iodides", "iron", "aluminium",
    "kali", "potassium", "natri", "sodium",
}

_ASH_WORDS = {"tro", "ash", "ignition", "nung", "can"}


def _normalize_name(name):
    """NFC lowercase whitespace-normalized string (preserves Vietnamese diacritics)."""
    if not name:
        return ""
    name = str(name).lower().strip()
    name = unicodedata.normalize("NFC", name)
    name = re.sub(r"\s+", " ", name)
    return name


def normalize_search_name(s) -> str:
    """Chuẩn hóa tên chỉ tiêu để so khớp mờ: lowercase, bỏ dấu, bỏ ký tự đặc biệt, ánh xạ đồng nghĩa."""
    if not s:
        return ""
    s = str(s).replace("đ", "d").replace("Đ", "d")
    nfkd = unicodedata.normalize("NFKD", s.lower().strip())
    s_clean = "".join(c for c in nfkd if not unicodedata.combining(c))
    s_clean = re.sub(r"[^a-z0-9 ]", "", s_clean)
    s_clean = re.sub(r"\s+", " ", s_clean).strip()

    s_clean = _SYNONYM_RE.sub(lambda m: _SEARCH_SYNONYMS[m.group(0)], s_clean)

    return s_clean.strip()


def split_combined_criteria(name: str) -> list[str]:
    """Tách chỉ tiêu gộp thành danh sách các chỉ tiêu đơn lẻ để đối chiếu."""
    if not name:
        return [name]
    s = name.lower()
    parts = re.split(r"\bva\b|\band\b|\bhoac\b|\bor\b|/|\+", s)
    return [p.strip() for p in parts if p.strip()]


def _contains_whole_phrase(haystack: str, needle: str) -> bool:
    if not haystack or not needle:
        return False
    return bool(re.search(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", haystack))


def fuzzy_match_single(name1: str, name2: str) -> bool:
    norm1 = normalize_search_name(name1)
    norm2 = normalize_search_name(name2)

    if not norm1 or not norm2:
        return False
    if norm1 == norm2:
        return True

    is_sol_1 = "solution" in norm1 or "dung dich" in norm1 or "do trong" in norm1 or "clarity" in norm1
    is_sol_2 = "solution" in norm2 or "dung dich" in norm2 or "do trong" in norm2 or "clarity" in norm2
    if is_sol_1 != is_sol_2:
        return False

    is_id_1 = "dinh tinh" in norm1 or "identification" in norm1
    is_id_2 = "dinh tinh" in norm2 or "identification" in norm2
    if is_id_1 != is_id_2:
        return False

    is_assay_1 = ("dinh luong" in norm1 or "assay" in norm1) and not any(ion in norm1 for ion in _ION_KEYWORDS)
    is_assay_2 = ("dinh luong" in norm2 or "assay" in norm2) and not any(ion in norm2 for ion in _ION_KEYWORDS)
    if is_assay_1 != is_assay_2:
        return False

    if (norm1 == "dinh luong" and "hplc" in norm2) or (norm2 == "dinh luong" and "hplc" in norm1):
        return False

    words1 = set(norm1.split())
    words2 = set(norm2.split())

    sub_tests = {"a", "b", "c", "d", "e", "f", "g", "1", "2", "3", "4", "5", "i", "ii", "iii", "iv", "v"}
    if (words1 & sub_tests) != (words2 & sub_tests):
        return False

    subs_1 = words1 & _SUBSTANCE_TOKENS
    subs_2 = words2 & _SUBSTANCE_TOKENS
    if subs_1 and subs_2 and subs_1 != subs_2:
        return False
    if (subs_1 and not subs_2) or (subs_2 and not subs_1):
        return False

    has_ash_1 = any(w in norm1 for w in _ASH_WORDS)
    has_ash_2 = any(w in norm2 for w in _ASH_WORDS)
    if has_ash_1 != has_ash_2:
        return False

    noise = {"gioi", "han", "chi", "tieu", "phep", "thu", "do", "ve", "cua"}
    core1 = {w for w in words1 if w not in noise}
    core2 = {w for w in words2 if w not in noise}

    if not core1 or not core2:
        return False
    if core1 == core2:
        return True
    if core1.issubset(core2) or core2.issubset(core1):
        return True

    overlap = len(core1 & core2)
    max_len = max(len(core1), len(core2))
    return (overlap / max_len) >= 0.75


def fuzzy_match(name1: str, name2: str) -> bool:
    """So sánh chính xác 2 tên chỉ tiêu (hỗ trợ cả chỉ tiêu gộp)."""
    parts1 = split_combined_criteria(name1)
    parts2 = split_combined_criteria(name2)

    if len(parts1) > 1 or len(parts2) > 1:
        if len(parts1) > 1:
            for p1 in parts1:
                if fuzzy_match_single(p1, name2):
                    return True
        if len(parts2) > 1:
            for p2 in parts2:
                if fuzzy_match_single(name1, p2):
                    return True
        return False

    return fuzzy_match_single(name1, name2)


_SALT_ESTER_ACID_RE = re.compile(
    r"\b(?:[a-z]{4,}(?:ate|oate|ide|ite)|hydrochloride|hcl|clorid|sulfat|bromid|iodid|"
    r"phosphat|nitrat|carbonat|hydroxyd|sorbat|benzoat|citrat|lactat|acetat|stearat|"
    r"aspartat|acid|ester|muoi|salt|hoat\s+chat)\b"
)

_SYNONYM_RE = re.compile(
    r"(?<!\w)(?:"
    + "|".join(re.escape(k) for k in sorted(_SEARCH_SYNONYMS.keys(), key=len, reverse=True))
    + r")(?!\w)"
)


class CriteriaMatcher:
    """
    Unified matcher consolidating all 4 criteria matchers:
      - match_id(name): matches to criteria_master key (str | None)
      - match_to_master_id(name): returns (ma_id, ten_hien_thi) for ui_ho_so
      - match_to_master_tcnl(name): returns canonical display name for ui_tcnl (preserving ion tests)
    Only considers criteria_master entries with cap_do_phan_muc in (1, 2).
    """

    def __init__(self, criteria_master: dict | None = None):
        self._default_master = criteria_master or {}

    @staticmethod
    def filter_eligible_master(criteria_master: dict | None) -> dict:
        if not isinstance(criteria_master, dict):
            return {}
        eligible = {}
        for k, v in criteria_master.items():
            if not isinstance(v, dict):
                continue
            lvl = v.get("cap_do_phan_muc", 2)
            try:
                lvl_int = int(lvl)
            except (TypeError, ValueError):
                lvl_int = 2
            if lvl_int in (1, 2):
                eligible[k] = v
        return eligible

    @staticmethod
    def _is_ion_content_name(norm_search: str) -> bool:
        has_assay_kw = any(
            _contains_whole_phrase(norm_search, k)
            for k in ("ham luong", "dinh luong", "content of", "assay", "content")
        )
        has_ion = any(_contains_whole_phrase(norm_search, ion) for ion in _ION_KEYWORDS)
        has_salt_or_compound = bool(_SALT_ESTER_ACID_RE.search(norm_search)) or ("hoat chat" in norm_search)
        return has_assay_kw and has_ion and not has_salt_or_compound

    @staticmethod
    def _is_salt_main_assay(norm_search: str, is_ion_content: bool) -> bool:
        if is_ion_content:
            return False
        _PURE_ANION_WORDS = {
            "clorid", "clorua", "chloride", "chlorides", "sulfat", "sulfate", "sulfates",
            "bromid", "bromide", "bromides", "iodid", "iodide", "iodides",
            "phosphat", "phosphate", "phosphates", "nitrit", "nitrite", "nitrites",
            "amoni", "ammonium", "ferrocyanide", "ferrocyanides",
        }
        norm_words = set(norm_search.split())
        has_cation = bool(norm_words & {"potassium", "kali", "sodium", "natri", "calcium", "calci", "magnesium", "magnesi", "zinc", "kem"})
        has_compound_salt = (
            (has_cation and bool(_SALT_ESTER_ACID_RE.search(norm_search)))
            or bool(norm_words & {"sorbate", "sorbat", "benzoate", "benzoat", "hydrochloride", "hcl", "aspartate", "aspartat"})
            or ("hoat chat" in norm_search)
        )
        return (
            has_compound_salt
            and any(_contains_whole_phrase(norm_search, k) for k in ("ham luong", "dinh luong", "content of", "assay"))
            and not any(w in norm_search for w in ("tap chat", "impurity", "impurities", "related"))
            and not (not has_cation and bool(norm_words & _PURE_ANION_WORDS))
        )

    def match_id(self, name: str, criteria_master: dict | None = None) -> str | None:
        """Consolidates match_criteria_id_by_name & _match_name_to_master -> ma_id | None."""
        if not name:
            return None
        master = self.filter_eligible_master(
            criteria_master if criteria_master is not None else self._default_master
        )
        name_clean = str(name).lower().strip()
        norm_nfc = _normalize_name(name)
        norm_search = normalize_search_name(name)

        # 0. Preserve ion content separation vs main-substance salt/ester assay
        is_ion_content = self._is_ion_content_name(norm_search)
        if self._is_salt_main_assay(norm_search, is_ion_content):
            return "dinh_luong_hplc" if ("hplc" in norm_search and "dinh_luong_hplc" in master) else "dinh_luong"

        # 0b. Identification A..F before generic identification
        m_dt_sub = re.search(r"(?:^|\b)(?:dinh tinh|identification(?:\s+test)?)\s+([a-f])\b", norm_search)
        if m_dt_sub:
            dt_key = f"dinh_tinh_{m_dt_sub.group(1)}"
            if dt_key in master:
                return dt_key
            return dt_key

        # 1. Exact match against eligible master keys or ten_hien_thi (including '/' split)
        for k, v in master.items():
            ten_hien_thi = v.get("ten_hien_thi", "")
            ten_clean = ten_hien_thi.lower().strip()
            if name_clean == ten_clean or name_clean == k.lower():
                return k
            if _normalize_name(ten_hien_thi) == norm_nfc or norm_nfc == _normalize_name(k):
                return k
            if "/" in ten_hien_thi:
                for part in (p.strip() for p in ten_hien_thi.split("/")):
                    if _normalize_name(part) == norm_nfc:
                        return k

        # 2. Canonical aliases exact match ("ph" -> "do_pH", etc.)
        if norm_search in ("ph", "do ph", "ph dung dich", "ph solution", "acidity ph"):
            return "do_pH"
        if name_clean in ALIASES_EXACT:
            return ALIASES_EXACT[name_clean]

        # 3. Whole-phrase matching (longest alias first; >= 4 chars covers "lead", "iron", "zinc", "odor")
        has_ash_scanned = any(w in norm_nfc.split() or w in norm_search.split() for w in _ASH_WORDS)
        is_insoluble_scanned = any(tok in norm_search for tok in ("insoluble", "khong tan"))
        if len(name_clean) >= 4:
            for alias_name, target_id in sorted(ALIASES_EXACT.items(), key=lambda x: len(x[0]), reverse=True):
                if is_ion_content and target_id in ("dinh_luong", "dinh_luong_hplc"):
                    continue
                if is_insoluble_scanned and target_id == "ham_luong_nuoc":
                    continue
                if len(alias_name) >= 4 and (
                    _contains_whole_phrase(name_clean, alias_name)
                    or _contains_whole_phrase(alias_name, name_clean)
                ):
                    has_ash_alias = any(w in alias_name.split() for w in _ASH_WORDS)
                    if has_ash_scanned != has_ash_alias:
                        continue
                    return target_id

            for short_tok, short_id in (("chì", "kim_loai_chi"), ("sắt", "gioi_han_sat")):
                if _contains_whole_phrase(norm_nfc, short_tok) and short_id in master:
                    return short_id

            for k, v in master.items():
                if is_ion_content and k in ("dinh_luong", "dinh_luong_hplc"):
                    continue
                if is_insoluble_scanned and k == "ham_luong_nuoc":
                    continue
                ten_hien_thi = v.get("ten_hien_thi", "")
                ten_clean = ten_hien_thi.lower().strip()
                norm_master = _normalize_name(ten_hien_thi)
                if len(ten_clean) >= 4 and (
                    _contains_whole_phrase(name_clean, ten_clean)
                    or _contains_whole_phrase(ten_clean, name_clean)
                ):
                    has_ash_master = any(w in norm_master.split() for w in _ASH_WORDS)
                    if has_ash_scanned != has_ash_master:
                        continue
                    return k

        # 4. Fuzzy matching (len > 6)
        if len(name_clean) > 6:
            best_match_id = None
            best_score = 0.78
            for alias_name, target_id in ALIASES_EXACT.items():
                if is_ion_content and target_id in ("dinh_luong", "dinh_luong_hplc"):
                    continue
                if is_insoluble_scanned and target_id == "ham_luong_nuoc":
                    continue
                if len(alias_name) > 6:
                    has_ash_alias = any(w in alias_name.split() for w in _ASH_WORDS)
                    if has_ash_scanned != has_ash_alias:
                        continue
                    score = SequenceMatcher(None, name_clean, alias_name).ratio()
                    if score > best_score:
                        best_score = score
                        best_match_id = target_id
            for k, v in master.items():
                if is_ion_content and k in ("dinh_luong", "dinh_luong_hplc"):
                    continue
                if is_insoluble_scanned and k == "ham_luong_nuoc":
                    continue
                ten_clean = v.get("ten_hien_thi", "").lower().strip()
                if len(ten_clean) > 6:
                    has_ash_master = any(w in ten_clean.split() for w in _ASH_WORDS)
                    if has_ash_scanned != has_ash_master:
                        continue
                    score = SequenceMatcher(None, name_clean, ten_clean).ratio()
                    if score > best_score:
                        best_score = score
                        best_match_id = k
            if best_match_id:
                return best_match_id

        return None

    def match_to_master_id(
        self, name: str, criteria_master: dict | None = None
    ) -> tuple[str | None, str | None]:
        """Consolidates ui_ho_so._match_name_to_master_id -> (ma_id, ten_hien_thi) | (None, None)."""
        if not name:
            return None, None
        master = self.filter_eligible_master(
            criteria_master if criteria_master is not None else self._default_master
        )
        norm_name = normalize_search_name(name)

        # Ion-content & salt-compound main-assay guards
        is_ion_content = self._is_ion_content_name(norm_name)
        if self._is_salt_main_assay(norm_name, is_ion_content):
            dl_key = "dinh_luong_hplc" if ("hplc" in norm_name and "dinh_luong_hplc" in master) else "dinh_luong"
            if dl_key in master:
                return dl_key, master[dl_key].get("ten_hien_thi", "Định lượng")
            return dl_key, "Định lượng"

        # 1. Exact normalized match with ten_hien_thi or key
        for ma_id, config in master.items():
            ten_hien_thi = config.get("ten_hien_thi", "")
            if normalize_search_name(ten_hien_thi) == norm_name or norm_name == normalize_search_name(ma_id):
                return ma_id, ten_hien_thi

        # 2. Canonical pH mapping & Identification
        if norm_name in ("ph", "do ph", "ph dung dich", "ph solution", "acidity ph"):
            if "do_pH" in master:
                return "do_pH", master["do_pH"].get("ten_hien_thi", "Độ pH")
            return "do_pH", "Độ pH"

        m_dt_sub = re.search(r"(?:^|\b)(?:dinh tinh|identification(?:\s+test)?)\s+([a-f])\b", norm_name)
        if m_dt_sub:
            dt_key = f"dinh_tinh_{m_dt_sub.group(1)}"
            if dt_key in master:
                return dt_key, master[dt_key].get("ten_hien_thi", f"Định tính {m_dt_sub.group(1).upper()}")
            return dt_key, f"Định tính {m_dt_sub.group(1).upper()}"

        if _contains_whole_phrase(norm_name, "dinh tinh") or _contains_whole_phrase(norm_name, "identification"):
            return "dinh_tinh", master.get("dinh_tinh", {}).get("ten_hien_thi", "Định tính (Nhóm I, II / Chung)")

        is_insoluble_scanned = any(tok in norm_name for tok in ("insoluble", "khong tan"))

        # 3. Whole-word / whole-phrase match
        name_words = set(norm_name.split())
        has_ash_scanned = bool(name_words & _ASH_WORDS)
        for ma_id, config in master.items():
            if is_ion_content and ma_id in ("dinh_luong", "dinh_luong_hplc"):
                continue
            if is_insoluble_scanned and ma_id == "ham_luong_nuoc":
                continue
            ten_hien_thi = config.get("ten_hien_thi", "")
            norm_master = normalize_search_name(ten_hien_thi)
            if not norm_master:
                continue
            if _contains_whole_phrase(norm_name, norm_master) or _contains_whole_phrase(norm_master, norm_name):
                master_words = set(norm_master.split())
                has_ash_master = bool(master_words & _ASH_WORDS)
                if has_ash_scanned != has_ash_master:
                    continue
                return ma_id, ten_hien_thi

        # 4. Alias / match_id fallback (covers English aliases like "Water insoluble matter", "Nitrosamines", etc.)
        alias_hit = self.match_id(name, criteria_master=master)
        if alias_hit and alias_hit in master:
            if not (is_ion_content and alias_hit in ("dinh_luong", "dinh_luong_hplc")):
                if not (is_insoluble_scanned and alias_hit == "ham_luong_nuoc"):
                    return alias_hit, master[alias_hit].get("ten_hien_thi", alias_hit)

        # 5. Fuzzy match
        if len(norm_name) > 2:
            for ma_id, config in master.items():
                if is_ion_content and ma_id in ("dinh_luong", "dinh_luong_hplc"):
                    continue
                if is_insoluble_scanned and ma_id == "ham_luong_nuoc":
                    continue
                ten_hien_thi = config.get("ten_hien_thi", "")
                if fuzzy_match(name, ten_hien_thi):
                    return ma_id, ten_hien_thi

        return None, None

    def match_to_master_tcnl(
        self, name: str, criteria_master: dict | None = None
    ) -> str | None:
        """Consolidates ui_tcnl._match_name_to_master_tcnl -> canonical display name | None."""
        if not name:
            return None
        master = self.filter_eligible_master(
            criteria_master if criteria_master is not None else self._default_master
        )
        norm_name = normalize_search_name(name)

        # 1. Pharma QC Synonym Thesaurus
        if norm_name in ("ph", "do ph", "acidity ph", "ph 2 2 3", "tinh acid ph", "do acid ph", "tinh acid va kiem ph"):
            return "Độ pH / pH"
        if norm_name in ("gioi han acid kiem", "acid hoac kiem", "do kiem", "tinh kiem", "alkalinity", "acidity", "do acid", "tinh acid", "tinh acid va base"):
            return "Giới hạn acid - kiềm / Acidity or alkalinity"
        if norm_name in ("mp", "melting point", "melting range", "nhiet do nong chay", "diem chay", "diem nong chay", "khoang nong chay"):
            return "Nhiệt độ nóng chảy / Melting point"
        if norm_name in ("appearance", "description", "mo ta", "cam quan", "tinh chat", "ngoai quan"):
            return "Cảm quan / Appearance"
        if norm_name in ("solubility", "do tan", "kha nang hoa tan"):
            return "Độ tan / Solubility"
        if norm_name in ("loss on drying", "mat khoi luong do lam kho", "mat khoi luong do say", "do giam khoi luong do say"):
            return "Mất khối lượng do làm khô / Loss on drying"
        if norm_name in ("sulfated ash", "sulphated ash", "tro sulfat", "tro sunfat"):
            return "Tro sulfat / Sulfated ash"
        if norm_name in ("residue on ignition", "can sau nung", "can nung"):
            return "Cắn sau nung / Residue on ignition"
        if norm_name in ("related substances", "impurities", "tap chat lien quan", "tap chat", "tap chat huu co"):
            return "Tạp chất liên quan / Related substances"
        if norm_name in ("residual solvents", "organic volatile impurities", "dung moi ton du", "ton du dung moi", "dung moi"):
            return "Dung môi tồn dư / Residual solvents"
        if norm_name in ("microbial limits", "microbiological purity", "gioi han nhiem khuan", "gioi han vi sinh", "do nhiem khuan", "gioi han nhiem khuan vi sinh"):
            return "Giới hạn nhiễm khuẩn / Microbial limits"

        # 2. Ion / trace element content stays independent
        if self._is_ion_content_name(norm_name):
            return name

        # 3. Main Assay (general salt/ester/acid compound assay guard, excluding impurity/ion assays)
        is_impurity_assay = any(w in norm_name for w in ("tap chat", "impurity", "impurities", "related"))
        if not is_impurity_assay and (
            norm_name in ("dinh luong", "assay")
            or (
                any(_contains_whole_phrase(norm_name, a) for a in ("dinh luong", "assay", "content of"))
                and (_SALT_ESTER_ACID_RE.search(norm_name) or "hoat chat" in norm_name)
            )
        ):
            if "hplc" not in norm_name and "quang pho" not in norm_name:
                if "dinh_luong" in master:
                    return master["dinh_luong"].get("ten_hien_thi", "Định lượng / Assay")
                return "Định lượng / Assay"

        # 4. Exact / normalized match
        for ma_id, config in master.items():
            ten_hien_thi = config.get("ten_hien_thi", "")
            if normalize_search_name(ten_hien_thi) == norm_name or norm_name == normalize_search_name(ma_id):
                return ten_hien_thi
            if "/" in ten_hien_thi:
                for p in (part.strip() for part in ten_hien_thi.split("/")):
                    if normalize_search_name(p) == norm_name:
                        return ten_hien_thi

        # 5. Whole-word subset matching
        has_ash_scanned = any(w in norm_name.split() for w in _ASH_WORDS)
        words_scanned = set(norm_name.split())
        subs_scanned = words_scanned & _SUBSTANCE_TOKENS
        is_insoluble_scanned = any(tok in norm_name for tok in ("insoluble", "khong tan"))

        if len(words_scanned) >= 2:
            for ma_id, config in master.items():
                if is_insoluble_scanned and ma_id == "ham_luong_nuoc":
                    continue
                ten_hien_thi = config.get("ten_hien_thi", "")
                norm_master = normalize_search_name(ten_hien_thi)
                words_master = set(norm_master.split())

                is_id_scanned = "dinh tinh" in norm_name or "identification" in norm_name
                is_id_master = "dinh tinh" in norm_master or "identification" in norm_master
                if is_id_scanned != is_id_master:
                    continue

                if norm_name == "dinh luong" and "hplc" in norm_master:
                    continue

                if subs_scanned != (words_master & _SUBSTANCE_TOKENS):
                    continue

                has_ash_master = any(w in words_master for w in _ASH_WORDS)
                if has_ash_scanned != has_ash_master:
                    continue

                if words_scanned == words_master or (len(words_scanned) >= 2 and words_scanned.issubset(words_master)):
                    return ten_hien_thi

        # 6. Fuzzy matching
        if len(words_scanned) >= 2:
            for ma_id, config in master.items():
                if is_insoluble_scanned and ma_id == "ham_luong_nuoc":
                    continue
                ten_hien_thi = config.get("ten_hien_thi", "")
                if fuzzy_match(name, ten_hien_thi):
                    return ten_hien_thi

        return None


def match_criteria_id_by_name(name, criteria_master):
    return CriteriaMatcher(criteria_master).match_id(name)


def _match_name_to_master(name, criteria_master):
    return CriteriaMatcher(criteria_master).match_id(name)


def match_name_to_master_id(name, criteria_master):
    return CriteriaMatcher(criteria_master).match_to_master_id(name)


def match_name_to_master_tcnl(name, criteria_master):
    return CriteriaMatcher(criteria_master).match_to_master_tcnl(name)
