# -*- coding: utf-8 -*-
"""
Offline bilingual (VI/EN) Knowledge Base for core USP, EP, and BP General Chapters.
Zero Streamlit or network dependency.
"""

from __future__ import annotations

import re

GENERAL_CHAPTERS_KB: dict[str, dict[str, str]] = {
    "<11>": {
        "code": "<11>",
        "title_vi": "Chất chuẩn đối chiếu USP (USP Reference Standards)",
        "title_en": "USP Reference Standards",
        "summary_vi": "Quy định bảo quản, làm khô/hiệu chỉnh hàm lượng trước khi sử dụng chất chuẩn đối chiếu USP RS theo nhãn hoặc giấy chứng nhận.",
        "summary_en": "Specifies storage, drying/correction on anhydrous or as-is basis prior to using USP Reference Standards per label/certificate.",
        "method_type": "reference_standard",
    },
    "<191>": {
        "code": "<191>",
        "title_vi": "Phép thử định tính hóa học chung (Identification Tests—General)",
        "title_en": "Identification Tests—General",
        "summary_vi": "Phản ứng hóa học đặc trưng cho ion/nhóm chức (Kali: tủa vàng với natri cobaltinitrit hoặc phản ứng màu ngọn lửa tím qua kính coban; Natri, Clorid, Sulfat, v.v.).",
        "summary_en": "Wet-chemical identity reactions for ions/functional groups (e.g., Potassium: sodium cobaltinitrite yellow precipitate or flame test; Sodium, Chloride, Sulfate).",
        "method_type": "chemical_identification",
    },
    "<197>": {
        "code": "<197>",
        "title_vi": "Định tính quang phổ (Spectroscopic Identification Tests)",
        "title_en": "Spectroscopic Identification Tests",
        "summary_vi": "So sánh phổ hấp thụ hồng ngoại (IR) hoặc tử ngoại (UV) của mẫu thử với chất chuẩn đối chiếu tương ứng ở cùng điều kiện.",
        "summary_en": "Compares IR or UV spectra of Sample against Reference Standard prepared and recorded under identical conditions.",
        "method_type": "spectroscopy_ir_uv",
    },
    "<197A>": {
        "code": "<197A>",
        "title_vi": "Quang phổ hồng ngoại — Phương pháp ATR (IR: Attenuated Total Reflectance)",
        "title_en": "Infrared Spectroscopy: ATR (197A)",
        "summary_vi": "Đo phổ hồng ngoại phản xạ toàn phần suy giảm (ATR) trực tiếp trên mẫu rắn/lỏng không nghiền ép KBr; các cực đại hấp thụ phải trùng khớp với chuẩn RS.",
        "summary_en": "Record IR spectrum by Attenuated Total Reflectance (ATR) directly on sample; absorption maxima must match Reference Standard.",
        "method_type": "ir_atr",
    },
    "<197K>": {
        "code": "<197K>",
        "title_vi": "Quang phổ hồng ngoại — Phương pháp viên nén KBr (IR: Potassium Bromide Pellet)",
        "title_en": "Infrared Spectroscopy: KBr Pellet (197K)",
        "summary_vi": "Nghiền trộn đồng nhất khoảng 1–2 mg mẫu với ~200–300 mg KBr khan, ép viên nén trong suốt và đo phổ IR từ 4000–400 cm⁻¹ so với chất chuẩn RS.",
        "summary_en": "Disperse sample in anhydrous KBr, press into a clear pellet, and record IR spectrum (4000–400 cm⁻¹) vs Reference Standard.",
        "method_type": "ir_kbr",
    },
    "<197M>": {
        "code": "<197M>",
        "title_vi": "Quang phổ hồng ngoại — Phương pháp nghiền dầu khoáng (IR: Mineral Oil Mull)",
        "title_en": "Infrared Spectroscopy: Mineral Oil Mull (197M)",
        "summary_vi": "Nghiền mẫu với một vài giọt dầu khoáng (paraffin lỏng), kẹp giữa hai bản muối NaCl/KBr và đo phổ IR đối chiếu với chất chuẩn RS.",
        "summary_en": "Prepare a mineral oil (Nujol) mull between salt plates and compare IR absorption maxima against Reference Standard.",
        "method_type": "ir_mull",
    },
    "<231>": {
        "code": "<231>",
        "title_vi": "Kim loại nặng (Heavy Metals)",
        "title_en": "Heavy Metals",
        "summary_vi": "Thử giới hạn tạp chất kim loại tạo tủa sulfur màu nâu/đen với thioacetamid ở pH 3,5 (PP I: dung dịch nước; PP II: tro hóa/nung ở 500–600°C), so sánh màu với dung dịch chuẩn chì (Pb).",
        "summary_en": "Limit test based on sulfide precipitation with thioacetamide at pH 3.5 (Method I aqueous; Method II ignition) compared visually against Lead standard.",
        "method_type": "limit_test_heavy_metals",
    },
    "<232>": {
        "code": "<232>",
        "title_vi": "Tạp chất nguyên tố — Giới hạn (Elemental Impurities—Limits)",
        "title_en": "Elemental Impurities—Limits",
        "summary_vi": "Quy định giới hạn phơi nhiễm hàng ngày cho phép (PDE) theo ICH Q3D đối với các nguyên tố Cd, Pb, As, Hg, Co, V, Ni, v.v. trong thuốc và tá dược.",
        "summary_en": "Sets ICH Q3D Permitted Daily Exposure (PDE) limits for elemental impurities (Cd, Pb, As, Hg, Co, V, Ni, etc.).",
        "method_type": "elemental_limits",
    },
    "<233>": {
        "code": "<233>",
        "title_vi": "Tạp chất nguyên tố — Quy trình phân tích (Elemental Impurities—Procedures)",
        "title_en": "Elemental Impurities—Procedures",
        "summary_vi": "Quy trình xác định tạp chất nguyên tố bằng ICP-OES (Thủ tục 1) hoặc ICP-MS (Thủ tục 2) sau vô cơ hóa kín/pha loãng chuẩn.",
        "summary_en": "Analytical procedures for elemental impurities using ICP-OES (Procedure 1) or ICP-MS (Procedure 2) with microwave digestion.",
        "method_type": "icp_oes_ms",
    },
    "<281>": {
        "code": "<281>",
        "title_vi": "Cắn sau khi nung / Tro sulfat (Residue on Ignition)",
        "title_en": "Residue on Ignition",
        "summary_vi": "Cân chính xác 1–2 g mẫu vào chén đã nung sẵn, thấm ướt với H2SO4 đặc, đốt nhẹ đến hết khói trắng rồi nung ở 600 ± 50°C đến khối lượng không đổi.",
        "summary_en": "Char 1–2 g sample with sulfuric acid until fumes cease, then ignite at 600 ± 50°C to constant weight.",
        "method_type": "gravimetric_ignition",
    },
    "<467>": {
        "code": "<467>",
        "title_vi": "Dung môi tồn dư (Residual Solvents)",
        "title_en": "Residual Solvents",
        "summary_vi": "Xác định và giới hạn dung môi tồn dư Nhóm 1, Nhóm 2, Nhóm 3 (ICH Q3C) bằng sắc ký khí không gian hơi (Headspace GC-FID).",
        "summary_en": "Identifies and limits Class 1, 2, and 3 residual solvents per ICH Q3C using Headspace Gas Chromatography (GC-FID).",
        "method_type": "gc_headspace",
    },
    "<541>": {
        "code": "<541>",
        "title_vi": "Chuẩn độ thể tích (Titrimetry)",
        "title_en": "Titrimetry",
        "summary_vi": "Nguyên tắc chuẩn độ trực tiếp, chuẩn độ thừa trừ (acid-base, môi trường khan, oxy hóa-khử, tạo phức) với chỉ thị màu hoặc điện thế.",
        "summary_en": "General principles for direct and residual volumetric titrations (aqueous/nonaqueous acid-base, redox, complexometric) with visual or potentiometric endpoint.",
        "method_type": "titration",
    },
    "<621>": {
        "code": "<621>",
        "title_vi": "Sắc ký (Chromatography)",
        "title_en": "Chromatography",
        "summary_vi": "Quy định yêu cầu chung về tính thích hợp hệ thống (RSD, độ phân giải R, hệ số đối xứng T, số đĩa lý thuyết N) và giới hạn điều chỉnh điều kiện sắc ký HPLC/GC/TLC.",
        "summary_en": "Defines system suitability parameters (RSD, resolution, tailing factor, plate count) and allowable chromatographic adjustments for HPLC/GC/TLC.",
        "method_type": "chromatography",
    },
    "<731>": {
        "code": "<731>",
        "title_vi": "Mất khối lượng do làm khô (Loss on Drying)",
        "title_en": "Loss on Drying",
        "summary_vi": "Cân chính xác 1–2 g mẫu vào cốc cân có nắp đã sấy sẵn đến khối lượng không đổi, sấy ở nhiệt độ và thời gian quy định (thường 105°C), làm nguội trong bình hút ẩm và cân lại.",
        "summary_en": "Dry 1–2 g sample in a tared weighing bottle at specified temperature/duration (e.g., 105°C), cool in a desiccator, and weigh to determine % weight loss.",
        "method_type": "gravimetric_lod",
    },
    "<791>": {
        "code": "<791>",
        "title_vi": "Độ pH (pH)",
        "title_en": "pH",
        "summary_vi": "Đo pH bằng máy đo pH điện cực thủy tinh ở 25 ± 2°C đã hiệu chuẩn tối thiểu 2 điểm với dung dịch đệm chuẩn pH bao phủ khoảng đo.",
        "summary_en": "Measure pH potentiometrically at 25 ± 2°C using a glass-electrode pH meter calibrated with at least two standard buffer solutions.",
        "method_type": "potentiometric_ph",
    },
    "<852>": {
        "code": "<852>",
        "title_vi": "Quang phổ hấp thụ nguyên tử (Atomic Absorption Spectroscopy)",
        "title_en": "Atomic Absorption Spectroscopy",
        "summary_vi": "Định lượng nguyên tố kim loại (như Kali, Natri, Canxi...) bằng đo độ hấp thụ/phát xạ nguyên tử ở bước sóng đặc trưng so với đường chuẩn.",
        "summary_en": "Determines elemental metals (e.g., K, Na, Ca) via atomic absorption/emission at element-specific wavelength against a standard calibration curve.",
        "method_type": "spectroscopy_aas",
    },
    "<921>": {
        "code": "<921>",
        "title_vi": "Xác định hàm lượng nước — Karl Fischer (Water Determination)",
        "title_en": "Water Determination",
        "summary_vi": "Xác định nước bằng chuẩn độ Karl Fischer thể tích (PP Ia/Ib), điện lượng (PP Ic), chưng cất đẳng phí (PP II) hoặc khối lượng (PP III).",
        "summary_en": "Determines water content via volumetric Karl Fischer (Method Ia/Ib), coulometric (Method Ic), azeotropic distillation (II), or gravimetric (III).",
        "method_type": "karl_fischer",
    },
    "2.2.3": {
        "code": "2.2.3",
        "title_vi": "EP/BP 2.2.3 — Đo pH bằng điện thế",
        "title_en": "EP/BP 2.2.3 — Potentiometric determination of pH",
        "summary_vi": "Hiệu chuẩn máy đo pH với 2 dung dịch đệm chuẩn (20–25°C) và đo pH dung dịch thử với sai số không quá 0,02 đơn vị pH.",
        "summary_en": "Calibrate pH meter with two buffer solutions at 20–25°C and measure sample solution pH within ±0.02 pH units.",
        "method_type": "potentiometric_ph",
    },
    "2.2.24": {
        "code": "2.2.24",
        "title_vi": "EP/BP 2.2.24 — Quang phổ hấp thụ hồng ngoại (IR)",
        "title_en": "EP/BP 2.2.24 — Absorption spectrophotometry, infrared",
        "summary_vi": "Đo phổ IR (4000–650 cm⁻¹ hoặc 400 cm⁻¹) bằng phương pháp đĩa ép KBr/KCl, ATR hoặc màng mỏng; vị trí và cường độ tương đối các pic phải phù hợp chất chuẩn CRS.",
        "summary_en": "Record IR spectrum (4000–650 cm⁻¹) by halide disc, ATR, or film; band positions and relative intensities must match Chemical Reference Substance (CRS).",
        "method_type": "spectroscopy_ir",
    },
    "2.2.32": {
        "code": "2.2.32",
        "title_vi": "EP/BP 2.2.32 — Mất khối lượng do làm khô (Loss on drying)",
        "title_en": "EP/BP 2.2.32 — Loss on drying",
        "summary_vi": "Cân 1,000 g mẫu vào chén cân đã sấy sẵn 30 phút, sấy theo điều kiện chuyên luận (a: bình hút ẩm P2O5; b: chân không; d: tủ sấy 100–105°C), để nguội và cân.",
        "summary_en": "Dry 1.000 g sample in a pre-dried weighing bottle under specified conditions (desiccator, vacuum, or oven at 100–105°C) and weigh after cooling.",
        "method_type": "gravimetric_lod",
    },
    "2.2.46": {
        "code": "2.2.46",
        "title_vi": "EP/BP 2.2.46 — Kỹ thuật tách sắc ký (Chromatographic separation techniques)",
        "title_en": "EP/BP 2.2.46 — Chromatographic separation techniques",
        "summary_vi": "Quy định tiêu chuẩn tính thích hợp hệ thống (tỷ số S/N >= 10 cho pic ngưỡng báo cáo, hệ số đối xứng 0,8–1,8, độ phân giải, RSD) và dung sai điều chỉnh thông số HPLC/GC.",
        "summary_en": "Harmonized EP/USP system suitability criteria (S/N >= 10, symmetry factor 0.8–1.8, resolution, repeatability RSD) and permitted chromatographic adjustments.",
        "method_type": "chromatography",
    },
    "2.4.8": {
        "code": "2.4.8",
        "title_vi": "EP/BP 2.4.8 — Kim loại nặng (Heavy metals)",
        "title_en": "EP/BP 2.4.8 — Heavy metals",
        "summary_vi": "Thử phản ứng tạo màu với thuốc thử thioacetamid tại pH 3,5 (PP A–H tùy dung môi/tro hóa), so sánh màu nâu với dung dịch chuẩn chì 1 ppm hoặc 2 ppm.",
        "summary_en": "Limit test using thioacetamide reagent at pH 3.5 (Methods A–H) comparing brown coloration against Lead standard solution (1 or 2 ppm Pb).",
        "method_type": "limit_test_heavy_metals",
    },
    "2.4.14": {
        "code": "2.4.14",
        "title_vi": "EP/BP 2.4.14 — Tro sulfat (Sulfated ash)",
        "title_en": "EP/BP 2.4.14 — Sulfated ash",
        "summary_vi": "Cân mẫu vào chén bạch kim/thạch anh đã nung sẵn, làm ẩm với H2SO4, đốt nhẹ rồi nung ở 600 ± 50°C đến khối lượng không đổi (lặp lại thấm H2SO4 và nung 15 phút nếu cần).",
        "summary_en": "Moisten sample with sulfuric acid in a tared crucible, char gently, and ignite at 600 ± 50°C to constant mass.",
        "method_type": "gravimetric_ignition",
    },
    "2.5.12": {
        "code": "2.5.12",
        "title_vi": "EP/BP 2.5.12 — Định lượng nước — Phương pháp bán vi lượng (Karl Fischer)",
        "title_en": "EP/BP 2.5.12 — Water: semi-micro determination",
        "summary_vi": "Chuẩn độ Karl Fischer bán vi lượng trong methanol khan với thuốc thử không chứa pyridin hoặc có pyridin, xác định điểm tương đương bằng ampe-kế.",
        "summary_en": "Semi-micro Karl Fischer titration in anhydrous methanol with electrometric (dead-stop) endpoint detection.",
        "method_type": "karl_fischer",
    },
}

_USP_REF_RE = re.compile(r"[〈<](\d{1,4}[A-Za-z]?)[〉>]")
_USP_SUB_REF_RE = re.compile(r"\b(197[AKM])\b")
_EP_REF_RE = re.compile(r"\b(2\.\d{1,2}\.\d{1,2})\b")
_SEE_TESTS_RE = re.compile(
    r"([A-Za-z0-9 ,\-/]+?)\s*\(\s*see\s+(?:Specific\s+)?Tests?\s*\)",
    re.IGNORECASE,
)


def _normalize_chapter_ref(raw_ref: str) -> str | None:
    s = (raw_ref or "").strip()
    if not s:
        return None
    s_clean = s.replace("〈", "<").replace("〉", ">").strip()
    m_usp = re.match(r"^<?(\d{1,4}[A-Za-z]?)>?$", s_clean)
    if m_usp:
        code = f"<{m_usp.group(1).upper()}>"
        return code if code in GENERAL_CHAPTERS_KB else None
    m_ep = re.match(r"^(?:EP|BP)?\s*(2\.\d{1,2}\.\d{1,2})$", s_clean, re.IGNORECASE)
    if m_ep:
        code = m_ep.group(1)
        return code if code in GENERAL_CHAPTERS_KB else None
    return None


def extract_chapter_refs(text: str) -> list[str]:
    """Extract normalized USP <NNN> / <197A/K/M> and EP/BP X.Y.Z chapter codes from text."""
    if not text:
        return []
    found: list[str] = []
    seen: set[str] = set()

    def _add(code: str | None) -> None:
        if code and code in GENERAL_CHAPTERS_KB and code not in seen:
            seen.add(code)
            found.append(code)

    for m in _USP_REF_RE.finditer(text):
        _add(f"<{m.group(1).upper()}>")
    for m in _USP_SUB_REF_RE.finditer(text):
        _add(f"<{m.group(1).upper()}>")
    for m in _EP_REF_RE.finditer(text):
        _add(m.group(1))
    return found


def lookup_general_chapters(text_or_refs: str | list[str]) -> list[dict]:
    """
    Lookup bilingual general chapter summaries from a raw monograph text or list of chapter refs.
    Returns list of dicts with keys: code, title_vi, title_en, summary_vi, summary_en, method_type.
    """
    if isinstance(text_or_refs, str):
        codes = extract_chapter_refs(text_or_refs)
    else:
        codes = []
        seen: set[str] = set()
        for item in (text_or_refs or []):
            norm = _normalize_chapter_ref(str(item))
            if norm and norm not in seen:
                seen.add(norm)
                codes.append(norm)
            elif isinstance(item, str):
                for c in extract_chapter_refs(item):
                    if c not in seen:
                        seen.add(c)
                        codes.append(c)

    return [dict(GENERAL_CHAPTERS_KB[c]) for c in codes if c in GENERAL_CHAPTERS_KB]


def _resolve_see_tests_cross_refs(
    refs_text: str,
    tests_section_text: str,
    max_snippet_chars: int = 350,
) -> list[str]:
    """Resolve '(see Tests)' cues by locating matching subsections in TESTS / SPECIFIC TESTS."""
    if not tests_section_text or not refs_text:
        return []
    snippets: list[str] = []
    seen_kw: set[str] = set()
    for m in _SEE_TESTS_RE.finditer(refs_text):
        phrase = re.sub(r"^[•\-\sA-Z0-9.]+:\s*", "", m.group(1)).strip(" .:-")
        if not phrase or len(phrase) < 3:
            continue
        kw = phrase.lower()
        if kw in seen_kw:
            continue
        seen_kw.add(kw)
        # Search for a heading or bullet line in tests_section_text matching phrase
        pattern = re.compile(
            r"(?:^|\n)\s*[•\-*]?\s*" + re.escape(phrase) + r"[^\n]*(?:\n(?![•\*]\s|[A-Z][A-Z\s]{3,}:?\n)[^\n]*){0,5}",
            re.IGNORECASE,
        )
        hit = pattern.search(tests_section_text)
        if hit:
            snippet = " ".join(hit.group(0).split())[:max_snippet_chars]
            snippets.append(f"- {phrase} (see Tests) -> {snippet}")
    return snippets


def format_general_chapters_context(
    refs: list[str] | str,
    tests_section_text: str = "",
    bilingual: bool = True,
) -> str:
    """
    Format a compact prompt block summarizing referenced General Chapters (0 extra tokens of guessing)
    and resolving '(see Tests)' cross-references when tests_section_text is provided.
    """
    entries = lookup_general_chapters(refs)
    lines: list[str] = []
    if entries:
        lines.append("[GENERAL CHAPTERS KB REFERENCE]")
        for entry in entries:
            if bilingual:
                lines.append(
                    f"- {entry['code']} ({entry['title_vi']} / {entry['title_en']}): "
                    f"{entry['summary_vi']} | {entry['summary_en']}"
                )
            else:
                lines.append(
                    f"- {entry['code']} ({entry['title_vi']}): {entry['summary_vi']}"
                )

    if tests_section_text:
        refs_str = refs if isinstance(refs, str) else " ".join(str(r) for r in (refs or []))
        cross_refs = _resolve_see_tests_cross_refs(refs_str, tests_section_text)
        if cross_refs:
            lines.append("[CROSS-REFERENCED TESTS SUBSECTIONS]")
            lines.extend(cross_refs)

    return "\n".join(lines)
