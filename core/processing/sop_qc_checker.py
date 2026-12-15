# -*- coding: utf-8 -*-
"""
Zero-Token Deterministic SOP QC Self-Checker (< 50 ms).
Validates Limit-SOP parity, HPLC/GC parameter completeness, calculation formula
consistency, Delete-block leakage prevention, and bilingual/HTML tag cleanliness.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from core.processing.limit_comparator import compare_limits, parse_limit

_REQ_LABEL_PART = (
    r"(?:yêu\s*cầu(?:\s*kỹ\s*thuật)?|tiêu\s*chuẩn\s*chấp\s*nhận|giới\s*hạn|"
    r"requirement|acceptance\s*criteria|specification|limit)"
)
_REQ_LINE_RE = re.compile(
    rf"(?im)^[ \t]*(?:[-•✓*+]\s*)?(?:<[^>]+>\s*)*"
    rf"{_REQ_LABEL_PART}(?:\s*/\s*{_REQ_LABEL_PART})*"
    rf"(?:\s*</?[^>]+>)*\s*:\s*(?:</?[^>]+>\s*)*(.+)$"
)

_BOILERPLATE_MARKERS = (
    "theo tiêu chuẩn của nhà sản xuất",
    "according to the manufacturer",
    "theo chuyên luận của dược điển hiện hành",
    "theo yêu cầu của chuyên luận",
)

_MATH_IGNORE_TOKENS = frozenset({
    "frac", "text", "mathrm", "mathbf", "left", "right", "times", "cdot",
    "div", "pm", "leq", "geq", "approx", "exp", "log", "ln", "sqrt",
    "sin", "cos", "tan", "abs", "min", "max", "mg", "ml", "g", "kg",
    "ppm", "ppb", "ug", "ul", "nm", "cm", "mm", "nt", "cfk", "x",
})

_ENGLISH_PROSE_LEAK_RE = re.compile(
    r"(?i)\b(?:procedure|requirement|acceptance\s+criteria|dissolve\s+\d|transfer\s+\d|"
    r"dilute\s+(?:with|to)\b|proceed\s+as\s+directed|chromatograph\s+is\s+equipped|"
    r"not\s+more\s+than\s+\d|not\s+less\s+than\s+\d|measure\s+the\s+absorbance|"
    r"sample\s+solution\s*:|standard\s+solution\s*:|mobile\s+phase\s*:)\b"
)


def _strip_tags(text: str) -> str:
    return re.sub(r"</?(?:b|i|u|red|strong|em|br\s*/?)>", " ", text or "", flags=re.IGNORECASE)


def _norm_var(v: str) -> str:
    s = unicodedata.normalize("NFC", v.lower().strip())
    return re.sub(r"[_^{}\s]", "", s)


def _check_limit_parity(criterion_name: str, gioi_han_chot: str, sop_text: str) -> dict[str, Any]:
    gh = str(gioi_han_chot or "").strip()
    clean_sop = _strip_tags(sop_text)
    if not gh:
        return {"ok": True, "detail": "Không có giới hạn chốt để đối chiếu."}

    req_matches = [m.group(1).strip() for m in _REQ_LINE_RE.finditer(clean_sop) if m.group(1).strip()]
    if not req_matches:
        return {"ok": True, "detail": "Chưa tách được dòng Yêu cầu riêng trong SOP."}

    # Compare against combined requirement lines (preferring lines that carry numeric limits)
    p_gh = parse_limit(gh, criterion_name=criterion_name)
    numeric_reqs = [
        r for r in req_matches
        if parse_limit(r, criterion_name=criterion_name).kind in ("interval", "upper", "lower", "exact")
    ]
    target_req = " | ".join(numeric_reqs) if numeric_reqs else req_matches[0]
    if len(numeric_reqs) == 1:
        target_req = numeric_reqs[0]
    elif len(numeric_reqs) > 1:
        # Pick best matching requirement line if multiple sub-lines exist
        best_req = numeric_reqs[0]
        for cand in numeric_reqs:
            if compare_limits(gh, cand, criterion_name=criterion_name).status_code == "equivalent":
                best_req = cand
                break
        target_req = best_req

    p_req = parse_limit(target_req, criterion_name=criterion_name)
    if p_gh.kind in ("interval", "upper", "lower", "exact") and p_req.kind in ("interval", "upper", "lower", "exact"):
        cmp_res = compare_limits(gh, target_req, criterion_name=criterion_name)
        if cmp_res.status_code == "equivalent":
            return {"ok": True, "detail": "Giới hạn trong SOP khớp hoàn toàn với Giới hạn chốt."}
        return {
            "ok": False,
            "detail": f"Lệch giới hạn giữa Giới hạn chốt ('{gh}') và SOP ('{target_req}'): {cmp_res.danh_gia}",
        }

    if p_gh.basis != "unspecified" and p_req.basis != "unspecified" and p_gh.basis != p_req.basis:
        return {
            "ok": False,
            "detail": f"Lệch nền tính giữa Giới hạn chốt ({p_gh.basis}) và SOP ({p_req.basis}).",
        }

    return {"ok": True, "detail": "Yêu cầu định tính phù hợp với giới hạn chốt."}


def _check_hplc_params(criterion_name: str, sop_text: str) -> dict[str, Any]:
    clean = _strip_tags(sop_text)
    low = clean.lower()
    crit_low = (criterion_name or "").lower()

    is_tlc = any(t in low for t in ("bản mỏng", "thin-layer", "tlc", "silica gel g", "silica gel f254"))
    is_gc = (
        not is_tlc
        and any(t in low or t in crit_low for t in (
            "sắc ký khí", "sac ky khi", "gas chromatograph", "khí mang", "carrier gas",
            "headspace", "flame ionization", "tách khí", "gc-fid", "gc-ms",
        ))
        and not any(t in low or t in crit_low for t in ("hplc", "uplc", "sắc ký lỏng", "liquid chromatograph", "pha động", "mobile phase"))
    )
    if is_gc:
        gc_groups: list[tuple[str, tuple[str, ...]]] = [
            ("Cột / Column", ("cột", "column", "pha tĩnh", "stationary phase")),
            ("Detector", ("detector", "fid", "ms", "ecd", "tcd", "nhiệt độ detector")),
            ("Khí mang / Carrier gas", ("khí mang", "carrier gas", "helium", "nitơ", "nitrogen", "hydrogen")),
            ("Thể tích tiêm / Injection", ("thể tích tiêm", "injection", "lượng tiêm", "µl", "ul", "ml")),
        ]
        missing_gc = [label for label, kws in gc_groups if not any(kw in low for kw in kws)]
        if missing_gc:
            return {"ok": False, "detail": f"Thiếu tham số GC: {', '.join(missing_gc)}."}
        return {"ok": True, "detail": "Đầy đủ tham số sắc ký khí (GC)."}

    is_hplc = (
        not is_tlc
        and (
            any(t in low for t in ("hplc", "uplc", "sắc ký lỏng", "liquid chromatograph", "pha động", "mobile phase", "c18", "octadecylsilyl"))
            or ("hplc" in crit_low)
        )
    )
    if not is_hplc:
        return {"ok": True, "detail": "Không phải phép thử sắc ký lỏng/khí."}

    # Cross-referenced Assay/Related substances SOP ("Proceed as directed in the Assay")
    if re.search(r"(?i)(?:như\s+mô\s+tả\s+trong\s+phần\s+định\s+lượng|proceed\s+as\s+directed\s+in\s+(?:the\s+)?assay|theo\s+điều\s+kiện\s+sắc\s+ký\s+(?:của|trong)\s+phần\s+định\s+lượng)", clean):
        return {"ok": True, "detail": "SOP tham chiếu điều kiện sắc ký từ phần Định lượng."}

    required_groups: list[tuple[str, tuple[str, ...]]] = [
        ("Cột / Column", ("cột", "column", "pha tĩnh", "stationary phase")),
        ("Detector / Bước sóng", ("detector", "bước sóng", "detection", "nm", "uv", "rid", "pda", "dad", "khúc xạ")),
        ("Tốc độ dòng / Flow rate", ("tốc độ dòng", "flow rate", "ml/phút", "ml/min")),
        ("Thể tích tiêm / Injection", ("thể tích tiêm", "injection", "lượng tiêm", "µl", "ul")),
        ("Pha động / Mobile phase", ("pha động", "mobile phase", "gradient", "đẳng dòng", "isocratic")),
        ("RSD / Tính thích hợp hệ thống", ("rsd", "tính thích hợp", "tính phù hợp", "system suitability", "độ lệch chuẩn tương đối")),
    ]
    missing = [label for label, kws in required_groups if not any(kw in low for kw in kws)]
    if missing:
        return {
            "ok": False,
            "detail": f"Thiếu tham số HPLC: {', '.join(missing)}.",
        }
    return {"ok": True, "detail": "Đầy đủ 6 nhóm tham số sắc ký HPLC."}


def _check_formula_consistency(sop_text: str) -> dict[str, Any]:
    clean = _strip_tags(sop_text)
    lines = [ln.strip() for ln in clean.splitlines() if ln.strip()]

    # Find formula expressions like "Hàm lượng (%) = (r_U / r_S) * (C_S / C_U) * 100"
    formula_rhs_list: list[str] = []
    for ln in lines:
        low = ln.lower()
        if any(k in low for k in ("yêu cầu:", "requirement:", "tốc độ dòng", "flow rate", "cột:", "column:", "detector:", "pH =")):
            continue
        m = re.match(r"^(?:[%\w\s\(\)\[\]α-ỹ\$\.\\]+?)\s*=\s*(.+)$", ln)
        if m:
            rhs = m.group(1).strip()
            # Must look like an algebraic expression (contains * / + - \frac or >=2 symbol tokens)
            if any(op in rhs for op in ("*", "/", "×", "÷", r"\frac")) and re.search(r"[A-Za-z]", rhs):
                formula_rhs_list.append(rhs)

    if not formula_rhs_list:
        return {"ok": True, "detail": "Không có công thức tính toán cần kiểm tra."}

    # Extract variables from RHS expressions
    rhs_vars: set[str] = set()
    for rhs in formula_rhs_list:
        # Remove $ and \text{...} wrappers
        rhs_clean = re.sub(r"\\(?:text|mathrm)\{[^{}]*\}", " ", rhs)
        for tok in re.findall(r"\b[A-Za-z][A-Za-z0-9_À-ỹ]*\b", rhs_clean):
            norm_tok = _norm_var(tok)
            if norm_tok in _MATH_IGNORE_TOKENS or len(norm_tok) > 12:
                continue
            rhs_vars.add(tok)

    if len(rhs_vars) < 2:
        return {"ok": True, "detail": "Công thức đơn giản hợp lệ."}

    # Locate Trong đó: / Where: explanation block
    where_idx = None
    for idx, ln in enumerate(lines):
        if re.search(r"(?i)(?:trong\s+đó|where)\s*:", ln):
            where_idx = idx
            break

    if where_idx is None:
        return {
            "ok": False,
            "detail": f"Có công thức tính ({', '.join(sorted(rhs_vars)[:5])}) nhưng thiếu mục giải thích biến 'Trong đó: / Where:'.",
        }

    where_block = "\n".join(lines[where_idx:])
    where_tokens = {_norm_var(t) for t in re.findall(r"\b[A-Za-z][A-Za-z0-9_À-ỹ]*\b", where_block)}
    # Explicit variable definitions (e.g. "V: ...", "W = ...", "- N là ...")
    defined_vars: set[str] = set()
    for wln in lines[where_idx:]:
        m_def = re.match(r"^(?:[-•✓*+]\s*)?([A-Za-z][A-Za-z0-9_À-ỹ]*)\s*(?::|=|là\b|is\b)", wln.strip(), flags=re.IGNORECASE)
        if m_def:
            defined_vars.add(_norm_var(m_def.group(1)))
        for m_inline in re.finditer(r"\b([A-Za-z][A-Za-z0-9_À-ỹ]*)\s*(?::|=)", wln):
            defined_vars.add(_norm_var(m_inline.group(1)))

    missing_vars: list[str] = []
    for var in sorted(rhs_vars):
        nv = _norm_var(var)
        if len(nv) == 1:
            if nv in defined_vars:
                continue
        else:
            if nv in defined_vars or nv in where_tokens:
                continue
        missing_vars.append(var)

    if missing_vars:
        return {
            "ok": False,
            "detail": f"Biến trong công thức chưa được giải thích ở 'Trong đó:': {', '.join(missing_vars)}.",
        }
    return {"ok": True, "detail": "Các biến công thức đều được định nghĩa nhất quán."}


def _check_deleted_leakage(sop_text: str, deleted_keywords: list[str] | None) -> dict[str, Any]:
    if not deleted_keywords:
        return {"ok": True, "detail": "Không ghi nhận từ khóa thuộc khối đã xóa."}
    clean_low = _strip_tags(sop_text).lower()
    leaked: list[str] = []
    for kw in deleted_keywords:
        kw_str = str(kw or "").strip().lower()
        if len(kw_str) < 3:
            continue
        if re.search(r"(?<!\w)" + re.escape(kw_str) + r"(?!\w)", clean_low):
            leaked.append(str(kw).strip())
    if leaked:
        return {
            "ok": False,
            "detail": f"Phát hiện rò rỉ nội dung từ khối 'Delete the following:': {', '.join(leaked)}.",
        }
    return {"ok": True, "detail": "Không rò rỉ nội dung từ khối đã xóa."}


def _check_bilingual_and_tags(sop_text: str, bilingual: bool) -> dict[str, Any]:
    raw = str(sop_text or "")
    issues: list[str] = []

    # 1. Balanced HTML formatting tags
    for tag in ("b", "red", "i", "u"):
        opens = len(re.findall(rf"<{tag}>", raw, flags=re.IGNORECASE))
        closes = len(re.findall(rf"</{tag}>", raw, flags=re.IGNORECASE))
        if opens != closes:
            issues.append(f"Thẻ <{tag}> không cân bằng ({opens} mở / {closes} đóng)")

    # 2. Prompt artifact prefixes like "Dịch:" / "Translation:"
    if re.search(r"(?im)^[ \t]*(?:dịch|bản\s*dịch|translation)\s*:", _strip_tags(raw)):
        issues.append("Còn sót tiền tố 'Dịch:' / 'Translation:'")

    clean = _strip_tags(raw).strip()
    is_short_boilerplate = any(m in clean.lower() for m in _BOILERPLATE_MARKERS) and len(clean) < 180

    if bilingual and len(clean) > 40 and not is_short_boilerplate:
        has_slash_pair = " / " in clean
        has_en_marker = bool(
            re.search(
                r"(?i)\b(?:procedure|requirement|method|dissolve|transfer|dilute|measure|"
                r"standard|sample|column|mobile\s+phase|complies|white|clear|not\s+more\s+than)\b",
                clean,
            )
        )
        if not (has_slash_pair or has_en_marker):
            issues.append("Chế độ song ngữ nhưng thiếu vế tiếng Anh")
    elif not bilingual and clean:
        for line in clean.splitlines():
            ln = line.strip()
            if len(ln) >= 20 and _ENGLISH_PROSE_LEAK_RE.search(ln):
                issues.append("Chế độ đơn ngữ tiếng Việt nhưng còn lọt câu tiếng Anh")
                break

    if issues:
        return {"ok": False, "detail": "; ".join(issues) + "."}
    return {"ok": True, "detail": "Định dạng thẻ và ngôn ngữ hợp lệ."}


def check_sop_qc(
    criterion_name: str,
    gioi_han_chot: str,
    sop_text: str,
    *,
    bilingual: bool = True,
    deleted_keywords: list[str] | None = None,
) -> dict[str, Any]:
    """
    Deterministic 5-axis QC self-check on a generated SOP before Word export.
    """
    text = str(sop_text or "").strip()
    if not text:
        return {
            "status": "fail",
            "badge": "🔴 Lệch giới hạn",
            "checks": {
                "limit_parity": {"ok": False, "detail": "Nội dung SOP trống."},
                "hplc_params": {"ok": True, "detail": "Chưa kiểm tra."},
                "formula_consistency": {"ok": True, "detail": "Chưa kiểm tra."},
                "deleted_leakage": {"ok": True, "detail": "Chưa kiểm tra."},
                "bilingual_and_tags": {"ok": False, "detail": "Nội dung SOP trống."},
            },
            "issues": ["Nội dung SOP trống."],
        }

    c_limit = _check_limit_parity(criterion_name, gioi_han_chot, text)
    c_hplc = _check_hplc_params(criterion_name, text)
    c_formula = _check_formula_consistency(text)
    c_leak = _check_deleted_leakage(text, deleted_keywords)
    c_lang = _check_bilingual_and_tags(text, bilingual=bilingual)

    checks = {
        "limit_parity": c_limit,
        "hplc_params": c_hplc,
        "formula_consistency": c_formula,
        "deleted_leakage": c_leak,
        "bilingual_and_tags": c_lang,
    }
    issues = [chk["detail"] for chk in checks.values() if not chk["ok"]]

    if not c_limit["ok"] or not c_leak["ok"]:
        status = "fail"
        badge = "🔴 Lệch giới hạn"
    elif any(not chk["ok"] for chk in checks.values()):
        status = "warn"
        badge = "🟡 Cần xem"
    else:
        status = "pass"
        badge = "🟢 Đạt"

    return {
        "status": status,
        "badge": badge,
        "checks": checks,
        "issues": issues,
    }
