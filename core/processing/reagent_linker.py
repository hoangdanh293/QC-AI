# -*- coding: utf-8 -*-
"""
Zero-Token Reagent & Reference Standard Linker against reagent_library.json (568+ entries).
Strictly READ-ONLY against reagent_library.json on disk; cleans $...$ LaTeX only in-memory.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from core.storage import resolve_repo_path, safe_read_json

_SUBSCRIPT_MAP = str.maketrans("0123456789+-", "₀₁₂₃₄₅₆₇₈₉₊₋")
_SUPERSCRIPT_MAP = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")

_LATEX_SYMBOL_MAP: dict[str, str] = {
    r"\alpha": "α",
    r"\beta": "β",
    r"\gamma": "γ",
    r"\delta": "δ",
    r"\epsilon": "ε",
    r"\mu": "µ",
    r"\lambda": "λ",
    r"\sigma": "σ",
    r"\omega": "ω",
    r"\times": "×",
    r"\cdot": "·",
    r"\circ": "°",
    r"\pm": "±",
    r"\leq": "≤",
    r"\geq": "≥",
    r"\neq": "≠",
    r"\approx": "≈",
    r"\rightarrow": "→",
    r"\to": "→",
}

_STOP_REAGENT_NAMES = frozenset({
    "nước",
    "water",
    "mẫu thử",
    "sample solution",
    "test solution",
    "standard solution",
    "reference solution",
    "dung dịch thử",
    "dung dịch chuẩn",
    "dung dịch đối chiếu",
    "mẫu trắng",
    "blank",
    "dung môi",
    "solvent",
    "mobile phase",
    "pha động",
    "buffer",
    "đệm",
})


def _norm_text(s: str) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFC", str(s).lower().strip())
    s = re.sub(r"\s+", " ", s)
    return s


def _strip_reagent_suffixes(norm_name: str) -> str:
    s = re.sub(r"\s*\((?:tt\d*|cđ|cd|r\d*|ts|vs)\)\s*$", "", norm_name).strip()
    s = re.sub(r"\s+(?:r\d+|r|ts|vs)\s*$", "", s).strip()
    s = re.sub(r"^(?:dung dịch|thuốc thử|solution\s+of|reagent)\s+", "", s).strip()
    return s


def _convert_latex_expr(expr: str) -> str:
    s = expr.strip()
    # Unwrap \ce{...}, \text{...}, \mathrm{...}
    for _ in range(3):
        s = re.sub(r"\\(?:ce|text|mathrm|mathbf|mathit)\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\frac\{([^{}]*)\}\{([^{}]*)\}", r"\1/\2", s)
    for cmd, repl in _LATEX_SYMBOL_MAP.items():
        s = s.replace(cmd, repl)
    # Subscripts _{...} or _x
    s = re.sub(
        r"_\{([^{}]+)\}",
        lambda m: m.group(1).translate(_SUBSCRIPT_MAP)
        if re.fullmatch(r"[0-9+-]+", m.group(1))
        else f"_{m.group(1)}",
        s,
    )
    s = re.sub(r"_([0-9])", lambda m: m.group(1).translate(_SUBSCRIPT_MAP), s)
    # Superscripts ^{...}
    s = re.sub(
        r"\^\{([^{}]+)\}",
        lambda m: m.group(1).translate(_SUPERSCRIPT_MAP)
        if re.fullmatch(r"[0-9+-]+", m.group(1))
        else f"^{m.group(1)}",
        s,
    )
    s = re.sub(r"\^([0-9])", lambda m: m.group(1).translate(_SUPERSCRIPT_MAP), s)
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"[ \t]+", " ", s)
    return s


def clean_reagent_latex(text: str) -> str:
    """
    Clean $...$ / $$...$$ / \\ce{...} LaTeX formatting in-memory for readable display/Word export.
    Never modifies files on disk.
    """
    if not text:
        return ""
    s = str(text)
    s = re.sub(r"\$\$([^$]+)\$\$", lambda m: _convert_latex_expr(m.group(1)).strip(), s)
    s = re.sub(r"\$([^$\n]+)\$", lambda m: _convert_latex_expr(m.group(1)).strip(), s)
    # Also clean stray \ce{...} / \alpha / \times or unmatched $ delimiters
    if "\\" in s:
        s = _convert_latex_expr(s)
    if "$" in s:
        s = s.replace("$", "")
    return s


def _load_default_reagent_lib() -> dict:
    path = resolve_repo_path("reagent_library.json")
    data, meta = safe_read_json(
        path,
        default_factory=dict,
        expected_type=dict,
        allow_overwrite_on_corrupt=False,
    )
    return data if meta.get("ok") and isinstance(data, dict) else {}


def build_reagent_index(reagent_lib: dict | None = None) -> dict[str, Any]:
    """
    Build an in-memory normalized index from reagent_library.json (or provided dict),
    cleaning $...$ LaTeX strings in-memory.
    """
    raw_lib = reagent_lib if isinstance(reagent_lib, dict) else _load_default_reagent_lib()
    cleaned_entries: dict[str, dict[str, Any]] = {}
    exact_map: dict[str, str] = {}
    alias_map: dict[str, str] = {}
    term_to_keys: dict[str, list[str]] = {}

    for key, info in raw_lib.items():
        if not isinstance(info, dict):
            continue
        en_name = clean_reagent_latex(info.get("ten_tieng_anh", ""))
        vi_name = clean_reagent_latex(info.get("ten_tieng_viet", ""))
        cach_pha = clean_reagent_latex(info.get("cach_pha", ""))
        entry = {
            "key": key,
            "ten_tieng_anh": en_name,
            "ten_tieng_viet": vi_name,
            "duoc_dien": str(info.get("duoc_dien", "") or ""),
            "loai": str(info.get("loai", "") or ""),
            "cach_pha": cach_pha,
        }
        cleaned_entries[key] = entry

        candidates: list[str] = []
        for raw_c in (en_name, vi_name, key.replace("_", " ")):
            if not raw_c:
                continue
            for part in re.split(r"\s*/\s*", raw_c):
                n = _norm_text(part)
                if len(n) >= 4 and n not in _STOP_REAGENT_NAMES:
                    candidates.append(n)
                    exact_map.setdefault(n, key)
                    stripped = _strip_reagent_suffixes(n)
                    if len(stripped) >= 4 and stripped not in _STOP_REAGENT_NAMES:
                        alias_map.setdefault(stripped, key)
                        candidates.append(stripped)

        for cand in set(candidates):
            term_to_keys.setdefault(cand, []).append(key)

    # Sort longest terms first for greedy phrase matching
    sorted_terms = sorted(term_to_keys.keys(), key=len, reverse=True)
    return {
        "entries": cleaned_entries,
        "exact_map": exact_map,
        "alias_map": alias_map,
        "term_to_keys": term_to_keys,
        "sorted_terms": sorted_terms,
    }


def _compile_index_matcher(sorted_terms: list[str]) -> list[tuple[str, re.Pattern[str]]]:
    """Compile chunked alternation regexes over sorted terms for fast O(N) scanning."""
    if not sorted_terms:
        return []
    patterns: list[tuple[str, re.Pattern[str]]] = []
    chunk_size = 120
    for i in range(0, len(sorted_terms), chunk_size):
        chunk = sorted_terms[i : i + chunk_size]
        alt = "|".join(re.escape(t) for t in chunk)
        pat = re.compile(rf"(?<!\w)({alt})(?!\w)", re.IGNORECASE)
        patterns.append((f"chunk_{i}", pat))
    return patterns


_REF_STD_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"\bUSP\s+([A-ZÀ-Ỹ][A-Za-z0-9À-ỹ\s,\-\(\)/]{2,60}?)\s+(?:RS|Reference\s+Standard)\b"
        ),
        "USP",
    ),
    (
        re.compile(
            r"\b([A-Z][A-Za-z0-9\s,\-\(\)/]{2,60}?)\s+(?:USP\s+RS|CRS|EPCRS|BPCRS)\b"
        ),
        "",
    ),
    (
        re.compile(
            r"(?i)\b(?:chất\s+chuẩn|chuẩn\s+đối\s+chiếu)\s+([A-ZÀ-Ỹa-zà-ỹ0-9\s,\-\(\)/]{3,60}?)\s*(?:\(|RS|CRS|$|\.|,|;)"
        ),
        "Dược điển",
    ),
]

_REAGENT_WORD = r"(?!(?:và|and|hoặc|or|bằng|với|trong|đến|thành|dung\s+dịch|thuốc\s+thử)\b)[A-Za-zÀ-ỹ0-9\-\(\)%]+"
_EXPLICIT_REAGENT_CANDIDATE_RE = re.compile(
    rf"(?:"
    rf"(?i:(?:dung\s+dịch|thuốc\s+thử))\s+(?:{_REAGENT_WORD}(?:\s+{_REAGENT_WORD}){{0,6}})\s*\((?:TT\d*|CĐ|TS|VS|R\d*)\)"
    rf"|"
    rf"[A-Z][A-Za-z0-9\-\s,%]{{2,45}}?\s+(?:R[1-5]|TS|VS)\b"
    rf"|"
    rf"(?:[A-Za-zÀ-ỹ0-9\-]+\s+){{1,4}}(?:solution|acid|hydroxide|chloride|sulfate|nitrate|carbonate|phosphate|buffer|reagent|indicator)\s+R\b"
    rf")"
)


def _infer_std_pharmacopoeia(matched_str: str, default_ph: str) -> str:
    low = matched_str.lower()
    if "epcrs" in low:
        return "EP"
    if "bpcrs" in low:
        return "BP"
    if "crs" in low:
        return "EP/BP"
    if "usp" in low or low.endswith(" rs"):
        return "USP"
    return default_ph or "USP/EP/BP"


def extract_reagents_and_standards(
    sop_map: dict[str, str],
    reagent_lib: dict | None = None,
) -> dict[str, Any]:
    """
    Extract referenced reagents (matched against 568-entry reagent_library.json or flagged missing)
    and reference standards (RS / CRS / EPCRS) across all criteria SOP texts at 0 AI tokens.
    """
    index = build_reagent_index(reagent_lib)
    entries = index["entries"]
    exact_map = index["exact_map"]
    alias_map = index["alias_map"]
    term_to_keys = index["term_to_keys"]
    chunk_matchers = _compile_index_matcher(index["sorted_terms"])

    matched_reagents: dict[str, dict[str, Any]] = {}
    missing_reagent_map: dict[str, dict[str, Any]] = {}
    ref_standards_map: dict[str, dict[str, Any]] = {}

    for criterion_name, sop_text in (sop_map or {}).items():
        text = str(sop_text or "")
        if not text.strip():
            continue
        crit = str(criterion_name or "").strip()
        norm_sop = _norm_text(text)

        # 1. Extract Reference Standards (RS / CRS / EPCRS / BPCRS)
        for pat, def_ph in _REF_STD_PATTERNS:
            for m in pat.finditer(text):
                full_hit = re.sub(r"\s+", " ", m.group(0)).strip(" .,:;()")
                if len(full_hit) < 4:
                    continue
                canonical_hit = re.sub(r"(?i)^(?:chất\s+chuẩn|chuẩn\s+đối\s+chiếu)\s+", "", full_hit).strip()
                std_key = _norm_text(canonical_hit)
                ph = _infer_std_pharmacopoeia(canonical_hit, def_ph)
                if std_key not in ref_standards_map:
                    ref_standards_map[std_key] = {
                        "name": canonical_hit,
                        "pharmacopoeia": ph,
                        "criteria": [],
                    }
                if crit and crit not in ref_standards_map[std_key]["criteria"]:
                    ref_standards_map[std_key]["criteria"].append(crit)

        # 2. Match known reagents from 568-entry index
        found_keys_in_sop: set[str] = set()
        occupied_spans: list[tuple[int, int]] = []
        for _, pat in chunk_matchers:
            for m in pat.finditer(norm_sop):
                s0, e0 = m.start(), m.end()
                if any(os0 <= s0 and e0 <= oe0 for os0, oe0 in occupied_spans):
                    continue
                hit_term = _norm_text(m.group(1))
                # Guard 4-char Vietnamese "đồng" against prose compound words ("đồng thời", "đồng nhất", "đồng bộ", "tương đồng")
                if hit_term == "đồng":
                    after_ctx = norm_sop[e0:e0 + 20]
                    before_ctx = norm_sop[max(0, s0 - 20):s0]
                    if re.match(
                        r"^\s*(?:thời|nhất|bộ|đều|hóa|dạng|tâm|màu|loạt|tính|ý|trục)\b",
                        after_ctx,
                    ) or re.search(r"\b(?:tương|hợp|cùng|sự|hội)\s*$", before_ctx):
                        continue
                key = exact_map.get(hit_term) or alias_map.get(hit_term)
                if not key and hit_term in term_to_keys:
                    key = term_to_keys[hit_term][0]
                if not key or key not in entries:
                    continue
                occupied_spans.append((s0, e0))
                found_keys_in_sop.add(key)
                if key not in matched_reagents:
                    ent = entries[key]
                    matched_reagents[key] = {
                        "name": ent["ten_tieng_anh"] or ent["ten_tieng_viet"] or key,
                        "matched_key": key,
                        "ten_tieng_viet": ent["ten_tieng_viet"],
                        "loai": ent["loai"],
                        "duoc_dien": ent["duoc_dien"],
                        "cach_pha": ent["cach_pha"],
                        "in_library": True,
                        "criteria": [],
                    }
                if crit and crit not in matched_reagents[key]["criteria"]:
                    matched_reagents[key]["criteria"].append(crit)

        # 3. Detect explicit pharmacopoeial reagent mentions NOT found in reagent_library
        for m in _EXPLICIT_REAGENT_CANDIDATE_RE.finditer(text):
            cand_raw = re.sub(r"\s+", " ", m.group(0)).strip(" .,:;")
            cand_norm = _norm_text(cand_raw)
            cand_stripped = _strip_reagent_suffixes(cand_norm)
            if (
                len(cand_stripped) < 4
                or cand_norm in _STOP_REAGENT_NAMES
                or cand_stripped in _STOP_REAGENT_NAMES
            ):
                continue
            # Check if it corresponds to any matched library entry
            lib_key = exact_map.get(cand_norm) or exact_map.get(cand_stripped) or alias_map.get(cand_stripped)
            if not lib_key:
                # Check if any already-matched reagent's name overlaps strongly
                already_covered = any(
                    _norm_text(entries[k]["ten_tieng_anh"]) in cand_norm
                    or _norm_text(entries[k]["ten_tieng_viet"]) in cand_norm
                    or cand_stripped in _norm_text(entries[k]["ten_tieng_anh"])
                    or cand_stripped in _norm_text(entries[k]["ten_tieng_viet"])
                    for k in found_keys_in_sop
                    if len(cand_stripped) >= 5
                )
                if already_covered:
                    continue
                if cand_norm not in missing_reagent_map:
                    missing_reagent_map[cand_norm] = {
                        "name": cand_raw,
                        "matched_key": None,
                        "ten_tieng_viet": "",
                        "loai": "Chưa phân loại",
                        "duoc_dien": "",
                        "cach_pha": "",
                        "in_library": False,
                        "criteria": [],
                    }
                if crit and crit not in missing_reagent_map[cand_norm]["criteria"]:
                    missing_reagent_map[cand_norm]["criteria"].append(crit)

    reagents_list = sorted(
        matched_reagents.values(),
        key=lambda x: (x["name"].lower()),
    ) + sorted(
        missing_reagent_map.values(),
        key=lambda x: (x["name"].lower()),
    )
    missing_names = [item["name"] for item in sorted(missing_reagent_map.values(), key=lambda x: x["name"].lower())]
    warnings: list[str] = []
    if missing_names:
        preview = ", ".join(missing_names[:8])
        suffix = f" (+{len(missing_names) - 8} mục khác)" if len(missing_names) > 8 else ""
        warnings.append(
            f"⚠️ Thuốc thử chưa có trong thư viện / Cần kiểm tra tồn kho: {preview}{suffix}"
        )

    return {
        "reagents": reagents_list,
        "reference_standards": sorted(ref_standards_map.values(), key=lambda x: x["name"].lower()),
        "missing_reagents": missing_names,
        "warnings": warnings,
    }
