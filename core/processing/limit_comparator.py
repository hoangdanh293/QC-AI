# -*- coding: utf-8 -*-
"""
Neuro-Symbolic Deterministic Limit Parser, Unit/Basis Normalizer, and Interval Algebra.
Zero AI tokens — handles bilingual limits, noise-number stripping, signed intervals,
mass-fraction unit conversion, basis compatibility guards, and multi-source reconciliation.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace

_TOL = 1e-9

# Unit ratios that must NEVER be split by bilingual '/' splitting
_UNIT_SLASH_RE = re.compile(
    r"(?i)\b(?:mg|g|kg|ug|µg|mcg|ng|iu|ui|u|mu|cfu|mpn|meq|mmol|mol|l|ml|ul|µl|us|µs|w|v|m|kl|tt)"
    r"\s*/\s*"
    r"(?:kg|g|100g|100ml|ml|l|mg|cm|min|phut|phút|w|v|m|kl|tt)\b"
)

# Parenthetical unit equivalence e.g. "0,03% (300 ppm)" or "10 ppm (0.001%)"
_PAREN_BLOCK_RE = re.compile(r"\(([^()]{1,120})\)")

_BASIS_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "dried_and_solvent_free",
        re.compile(
            r"(?i)(?:khô\s+và\s+không\s+(?:có\s+)?dung\s*môi|dried\s+and\s+solvent[- ]?free|"
            r"anhydrous\s+and\s+solvent[- ]?free|khan\s+và\s+không\s+(?:có\s+)?dung\s*môi)"
        ),
    ),
    (
        "dried",
        re.compile(
            r"(?i)(?:chế\s+phẩm\s+đã\s+làm\s+khô|đã\s+làm\s+khô|tính\s+(?:trên|theo)\s+(?:chế\s+phẩm\s+)?khô|"
            r"on\s+the\s+dried\s+basis|dried\s+basis|dried\s+substance|\bdried\b)"
        ),
    ),
    (
        "anhydrous",
        re.compile(
            r"(?i)(?:chế\s+phẩm\s+khan|tính\s+(?:trên|theo)\s+(?:chế\s+phẩm\s+)?khan|"
            r"on\s+the\s+anhydrous\s+basis|anhydrous\s+basis|anhydrous\s+substance|\banhydrous\b)"
        ),
    ),
    (
        "ignited",
        re.compile(
            r"(?i)(?:chế\s+phẩm\s+đã\s+nung|đã\s+nung|tính\s+(?:trên|theo)\s+(?:chế\s+phẩm\s+)?nung|"
            r"on\s+the\s+ignited\s+basis|ignited\s+basis|\bignited\b)"
        ),
    ),
    (
        "as_is",
        re.compile(
            r"(?i)(?:nguyên\s+trạng|nguyên\s+mẫu|tính\s+theo\s+nguyên\s+trạng|"
            r"\bas[- ]is\b|\bas\s+received\b)"
        ),
    ),
]

_BASIS_LABELS_VI = {
    "dried": "chế phẩm đã làm khô (dried)",
    "anhydrous": "chế phẩm khan (anhydrous)",
    "dried_and_solvent_free": "chế phẩm khô và không có dung môi",
    "ignited": "chế phẩm đã nung (ignited)",
    "as_is": "nguyên trạng (as-is)",
    "unspecified": "không ghi rõ nền tính",
}

# Unit table: (regex, canonical_unit, dimension, canonical_factor)
# Order matters: longer/more specific units first.
_UNIT_SPECS: list[tuple[re.Pattern[str], str, str, float]] = [
    (re.compile(r"(?i)\bmg\s*koh\s*/\s*g\b"), "mg KOH/g", "chem_index", 1.0),
    (re.compile(r"(?i)\bmg\s*/\s*100\s*g\b"), "mg/100g", "mass_fraction", 10.0),
    (re.compile(r"(?i)\bg\s*/\s*100\s*(?:g|ml)\b"), "%", "mass_fraction", 10000.0),
    (re.compile(r"(?i)\b(?:mg\s*/\s*kg|[µμu]g\s*/\s*g|mcg\s*/\s*g)\b"), "ppm", "mass_fraction", 1.0),
    (re.compile(r"(?i)\b(?:[µμu]g\s*/\s*kg|mcg\s*/\s*kg|ng\s*/\s*g)\b"), "ppb", "mass_fraction", 0.001),
    (re.compile(r"(?i)\b(?:mg\s*/\s*g|g\s*/\s*kg)\b"), "mg/g", "mass_fraction", 1000.0),
    (re.compile(r"(?i)\bppm\b|phần\s*triệu"), "ppm", "mass_fraction", 1.0),
    (re.compile(r"(?i)\bppb\b|phần\s*tỷ"), "ppb", "mass_fraction", 0.001),
    (re.compile(r"(?:%|(?i:\bper\s*cent\b|\bpercent\b))(?:\s*(?:w/w|m/m|kl/kl|w/v|v/v))?"), "%", "mass_fraction", 10000.0),
    (re.compile(r"(?i)\b(?:mu\s*/\s*g)\b"), "MU/g", "potency", 1000.0),
    (re.compile(r"(?i)\b(?:iu|ui)\s*/\s*mg\b|\bu\s*/\s*mg\b"), "IU/mg", "potency", 1.0),
    (re.compile(r"(?i)\b(?:iu|ui|u)\s*/\s*g\b"), "U/g", "potency", 0.001),
    (re.compile(r"(?i)\b(?:iu|ui|u)\s*/\s*ml\b"), "IU/mL", "potency_vol", 1.0),
    (re.compile(r"(?i)\b(?:cfu|mpn)\s*/\s*g\b"), "CFU/g", "microbial_mass", 1.0),
    (re.compile(r"(?i)\b(?:cfu|mpn)\s*/\s*ml\b"), "CFU/mL", "microbial_vol", 1.0),
    (re.compile(r"(?i)\b(?:mpa\s*[·.\*]?\s*s|cp)\b"), "mPa·s", "viscosity", 1.0),
    (re.compile(r"(?i)\bms\s*/\s*cm\b"), "µS/cm", "conductivity", 1000.0),
    (re.compile(r"(?i)(?:[µμu]s\s*/\s*cm)\b"), "µS/cm", "conductivity", 1.0),
    (re.compile(r"(?i)\bmeq\s*/\s*kg\b"), "mEq/kg", "peroxide_meq", 1.0),
    (re.compile(r"(?i)\bmeq\s*/\s*g\b"), "mEq/g", "equiv_mass", 1.0),
    (re.compile(r"(?i)\bmmol\s*/\s*g\b"), "mmol/g", "molar_mass", 1.0),
    (re.compile(r"(?i)\bmg\s*/\s*ml\b"), "mg/mL", "concentration", 1.0),
    (re.compile(r"(?i)\bg\s*/\s*(?:ml|cm3|cm³)\b"), "g/mL", "density", 1.0),
    (re.compile(r"(?i)\b(?:[µμu]m|micron)\b"), "µm", "length", 1.0),
    (re.compile(r"(?i)\bnm\b"), "µm", "length", 0.001),
    (re.compile(r"(?i)\bmm\b"), "µm", "length", 1000.0),
    (re.compile(r"(?i)\bph\b"), "pH", "ph", 1.0),
    (re.compile(r"[°º]\s*C\b", re.IGNORECASE), "°C", "temperature", 1.0),
    (re.compile(r"[°º]\s*F\b", re.IGNORECASE), "°F", "temperature_f", 1.0),
    (re.compile(r"[°º]|\bdeg(?:rees?)?\b", re.IGNORECASE), "°", "rotation", 1.0),
]

_NON_TEMP_UNIT_HINT_RE = re.compile(
    r"(?i)(?:%|\bppm\b|\bppb\b|\bmg/kg\b|\b[µμu]g/g\b|\bmg/g\b|\bmg/100g\b|"
    r"\biu/mg\b|\bui/mg\b|\bu/g\b|\bmu/g\b|\biu/ml\b|\bcfu/g\b|\bcfu/ml\b|"
    r"\bmpa[·.]?s\b|\b[µμu]s/cm\b|\bmg\s*koh/g\b|\bg/ml\b|\bph\b|°(?![cfCF])|\bdeg\b)"
)

_SCI_POW10_RE = re.compile(r"\b10\s*\^\s*([0-9]+)\b")
_SUPERSCRIPT_DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")


@dataclass
class ParsedLimit:
    raw: str
    kind: str  # "interval" | "upper" | "lower" | "exact" | "qualitative" | "empty"
    low: float | None
    high: float | None
    low_inclusive: bool = True
    high_inclusive: bool = True
    unit: str = ""
    dimension: str = ""
    basis: str = "unspecified"
    canonical_low: float | None = None
    canonical_high: float | None = None
    warnings: list[str] = field(default_factory=list)
    sub_clauses: list["ParsedLimit"] = field(default_factory=list)


@dataclass
class LimitComparison:
    status_code: str  # "equivalent" | "coa_stricter" | "coa_looser" | "dd_only" | "coa_only" | "diff_text" | "none"
    danh_gia: str
    khuyen_nghi: str
    gioi_han_chot: str
    confidence: float
    parsed_dd: ParsedLimit | None = None
    parsed_coa: ParsedLimit | None = None


def _extract_basis(text: str) -> str:
    if not text:
        return "unspecified"
    for basis_name, pat in _BASIS_PATTERNS:
        if pat.search(text):
            return basis_name
    return "unspecified"


def _infer_dimension_from_criterion(criterion_name: str) -> tuple[str, str]:
    """Returns (unit, dimension) hint from criterion_name when limit text omits explicit unit."""
    c = (criterion_name or "").lower()
    if re.search(r"\bph\b", c):
        return "pH", "ph"
    if any(k in c for k in ("nóng chảy", "nong chay", "melting", "đông đặc", "freezing", "congealing", "boiling", "điểm sôi")):
        return "°C", "temperature"
    if any(k in c for k in ("góc quay cực", "goc quay cuc", "optical rotation", "specific rotation")):
        return "°", "rotation"
    if any(k in c for k in ("tỷ trọng", "ty trong", "specific gravity", "relative density", "density")):
        return "", "dimensionless"
    if any(k in c for k in ("chỉ số khúc xạ", "chi so khuc xa", "refractive index")):
        return "", "dimensionless"
    if any(k in c for k in ("độ dẫn điện", "do dan dien", "conductivity")):
        return "µS/cm", "conductivity"
    if any(k in c for k in ("độ nhớt", "do nhot", "viscosity")):
        return "mPa·s", "viscosity"
    return "", ""


def _safe_bilingual_split(text: str) -> list[str]:
    """
    Split 'VI / EN' safely without breaking unit ratios (mg/kg, mg/mL, µg/g, IU/mg, w/w, mL/phút).
    """
    if not text or "/" not in text:
        return [text] if text else []

    placeholders: list[str] = []

    def _mask_unit(match: re.Match[str]) -> str:
        placeholders.append(match.group(0))
        return f"__UNIT_SLASH_{len(placeholders) - 1}__"

    masked = _UNIT_SLASH_RE.sub(_mask_unit, text)
    # Also mask common fraction/dilution slashes like 1/20, 1/100, v/v, w/v
    masked = re.sub(r"(?i)\b(\d+)\s*/\s*(\d+)\b", r"\1__NUM_SLASH__\2", masked)

    parts = [p.strip() for p in re.split(r"\s+/\s+", masked) if p.strip()]
    if len(parts) <= 1:
        # Check tight '/' between long non-unit phrases (e.g. "Không màu/Colorless")
        alt_parts = [
            p.strip()
            for p in re.split(r"(?<=[a-zA-ZÀ-ỹ0-9%°\)])/(?=[A-ZÀ-Ỹa-z])", masked)
            if p.strip()
        ]
        if len(alt_parts) > 1 and all(len(p) >= 3 for p in alt_parts):
            parts = alt_parts

    restored: list[str] = []
    for part in parts:
        p = part.replace("__NUM_SLASH__", "/")
        for idx, orig in enumerate(placeholders):
            p = p.replace(f"__UNIT_SLASH_{idx}__", orig)
        restored.append(p)
    return restored or [text]


def _normalize_numbers_and_signs(text: str) -> str:
    """
    Normalize Unicode minus, scientific 10^N, decimal commas vs thousand separators.
    - '10,000 ppm' -> '10000 ppm'
    - '1,000 mg/100g' -> '1000 mg/100g'
    - '98,0%' -> '98.0%'
    - '0,001%' -> '0.001%'
    """
    s = text.replace("\u2212", "-").replace("º", "°")
    # Convert superscript powers on 10 (e.g. 10³ -> 10^3) BEFORE multiplier expansion
    s = re.sub(
        r"\b10([⁰¹²³⁴⁵⁶⁷⁸⁹]+)\b",
        lambda m: f"10^{m.group(1).translate(_SUPERSCRIPT_DIGITS)}",
        s,
    )
    # Expand scientific multipliers e.g. "1.0 x 10^3", "2,5 × 10^4", "1.5 * 10^-2"
    s = re.sub(
        r"(\d+(?:[.,]\d+)?)\s*[x×\*]\s*10\s*\^\s*([+-]?\d+)",
        lambda m: f"{float(m.group(1).replace(',', '.')) * (10 ** int(m.group(2))):g}",
        s,
        flags=re.IGNORECASE,
    )
    s = _SCI_POW10_RE.sub(lambda m: f"{10 ** int(m.group(1)):g}", s)

    # Multi-group thousand separators: 10,000,000 -> 10000000
    s = re.sub(r"\b\d{1,3}(?:,\d{3}){2,}\b", lambda m: m.group(0).replace(",", ""), s)

    # Single comma followed by 3 digits: thousand separator vs 3-decimal fraction
    def _single_comma_3(m: re.Match[str]) -> str:
        lead, tail = m.group(1), m.group(2)
        after = s[m.end():m.end() + 18].lower()
        if lead == "0":
            return f"{lead}.{tail}"
        if tail == "000" or re.match(r"^\s*(?:ppm|ppb|mg/kg|[µμu]g/g|cfu|mpn|mg/100g|iu|ui|u/g)\b", after):
            return f"{lead}{tail}"
        return f"{lead}.{tail}"

    s = re.sub(r"\b(\d{1,3}),(\d{3})(?!\d)", _single_comma_3, s)
    # Remaining decimal commas (1-2 digits or >=4 digits after comma)
    s = re.sub(r"(\d),(\d+)", r"\1.\2", s)
    return s


def _strip_noise_numbers(text: str, criterion_name: str = "") -> str:
    """Strip chapter references, solution prep concentrations, dilutions, durations, and context temperatures."""
    s = text
    # 1. Chapter numbers: USP <791>, 〈731〉, EP 2.2.3, BP 2.4.8, 2.5.12
    s = re.sub(
        r"(?i)\b(?:USP|NF|EP|BP|JP|DĐVN|DDVN|Ph\.?\s*Eur\.?)\s*(?:[<〈]\s*\d+[A-Za-z]?\s*[>〉]|\d+(?:\.\d+)+)\b",
        " ",
        s,
    )
    s = re.sub(r"[<〈]\s*\d+[A-Za-z]?\s*[>〉]", " ", s)
    s = re.sub(r"\b\d+\.\d+\.\d+(?:\.\d+)?\b", " ", s)

    # 2. Parenthetical auxiliary caveats (moisture, temp, solution prep)
    def _filter_paren(m: re.Match[str]) -> str:
        inner = m.group(1)
        if re.search(
            r"(?i)(?:\bẩm\b|\bmoisture\b|\bwater\b|\bdung\s*dịch\b|\bsolution\b|"
            r"\bở\b|\bat\b|\bin\b|\btrong\b|\b1\s*(?:in|trong|:)\s*\d+|°\s*[CF]|\bphút\b|\bmin\b|\bhour|\bgiờ\b|"
            r"\bw/v\b|\bw/w\b|\bv/v\b|\bmethod\b|\bphương\s*pháp\b)",
            inner,
        ):
            return " "
        return m.group(0)

    s = _PAREN_BLOCK_RE.sub(_filter_paren, s)

    # 3. Solution concentrations / dilutions / durations outside parentheses
    s = re.sub(r"(?i)\b(?:dung\s*dịch|solution|dd)\s+\d+(?:[.,]\d+)?\s*%?(?:\s*\([^)]*\))?", " ", s)
    s = re.sub(r"(?i)\b\d+(?:[.,]\d+)?\s*%\s*(?:solution|dung\s*dịch|w/v|v/v)\b", " ", s)
    s = re.sub(r"(?i)\b1\s*(?:in|trong|:)\s*\d+\b", " ", s)
    s = re.sub(r"(?i)\b\d+(?:[.,]\d+)?\s*(?:phút|mins?|minutes?|giờ|hrs?|hours?|giây|secs?|seconds?)\b", " ", s)

    # 4. Context temperatures ("at 25°C", "ở 105°C", "dried at 105°", or any °C when another limit unit exists)
    s = re.sub(
        r"(?i)(?:at|ở|tại|nhiệt\s*độ|dried\s+at|sấy\s+ở|sấy\s+tại)\s*[+-]?\d+(?:[.,]\d+)?\s*[°º]\s*[CF]?",
        " ",
        s,
    )
    _, crit_dim = _infer_dimension_from_criterion(criterion_name)
    has_non_temp_unit = bool(_NON_TEMP_UNIT_HINT_RE.search(s)) or crit_dim in ("ph", "rotation", "viscosity", "conductivity")
    if has_non_temp_unit and crit_dim != "temperature":
        s = re.sub(r"[+-]?\d+(?:[.,]\d+)?\s*[°º]\s*[CF]\b", " ", s, flags=re.IGNORECASE)

    # 5. Strip basis phrases so e.g. no stray tokens remain
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _detect_unit(text: str) -> tuple[str, str, float]:
    """Return (canonical_unit, dimension, factor_to_canonical)."""
    for pat, unit, dim, factor in _UNIT_SPECS:
        if pat.search(text):
            return unit, dim, factor
    return "", "", 1.0


def _strip_redundant_paren_equiv(text: str, primary_unit: str, primary_dim: str, primary_factor: float) -> str:
    """
    If text looks like 'Không quá 0,03% (300 ppm)', drop the parenthetical '(300 ppm)'
    when it is a unit-equivalent restatement of the primary number.
    """
    if not text or "(" not in text:
        return text

    def _check_paren(m: re.Match[str]) -> str:
        inner = m.group(1).strip()
        p_unit, p_dim, _ = _detect_unit(inner)
        if p_unit and primary_unit and p_dim == primary_dim and p_unit != primary_unit:
            return " "
        return m.group(0)

    return _PAREN_BLOCK_RE.sub(_check_paren, text)


def _extract_bounds_single(segment: str, criterion_name: str = "") -> ParsedLimit:
    raw = segment.strip()
    if not raw:
        return ParsedLimit(raw=raw, kind="empty", low=None, high=None)

    basis = _extract_basis(raw)
    cleaned = _strip_noise_numbers(raw, criterion_name=criterion_name)
    cleaned = _normalize_numbers_and_signs(cleaned)

    # Detect outer unit OUTSIDE parentheticals first (so "0.03% (300 ppm)" picks "%" not "ppm")
    outer_cleaned = _PAREN_BLOCK_RE.sub(" ", cleaned)
    unit, dimension, factor = _detect_unit(outer_cleaned)
    if not unit and not dimension:
        unit, dimension, factor = _detect_unit(cleaned)
    if not unit and not dimension:
        inferred_unit, inferred_dim = _infer_dimension_from_criterion(criterion_name)
        if inferred_unit or inferred_dim:
            unit, dimension = inferred_unit, inferred_dim
            factor = 1.0

    cleaned = _strip_redundant_paren_equiv(cleaned, unit, dimension, factor)
    # Re-detect unit on primary part if paren was stripped
    u2, d2, f2 = _detect_unit(cleaned)
    if u2 and (not unit or _PAREN_BLOCK_RE.sub(" ", cleaned).strip()):
        outer_u2, outer_d2, outer_f2 = _detect_unit(_PAREN_BLOCK_RE.sub(" ", cleaned))
        if outer_u2:
            unit, dimension, factor = outer_u2, outer_d2, outer_f2
        elif not unit:
            unit, dimension, factor = u2, d2, f2

    # 1. Check "center ± tol"
    pm_match = re.search(
        r"([+-]?\d+(?:\.\d+)?)\s*(?:%|°C|°|ppm|mg/kg|pH)?\s*(?:\±|\+/-)\s*(\d+(?:\.\d+)?)",
        cleaned,
    )
    if pm_match:
        c = float(pm_match.group(1))
        tol = abs(float(pm_match.group(2)))
        lo, hi = c - tol, c + tol
        return ParsedLimit(
            raw=raw,
            kind="interval",
            low=lo,
            high=hi,
            unit=unit,
            dimension=dimension,
            basis=basis,
            canonical_low=lo * factor,
            canonical_high=hi * factor,
        )

    # 1b. Check compound "NLT X and NMT Y" / "Not less than X and not more than Y" / "Không ít hơn X và không quá Y"
    upper_re = re.compile(
        r"(?i)(?:không\s+(?:được\s+)?(?:quá|vượt\s+quá|lớn\s+hơn|nhiều\s+hơn)|tối\s+đa|"
        r"not\s+more\s+than|\bnmt\b|\bmax(?:imum)?\b|nhỏ\s+hơn\s+hoặc\s+bằng|<=|≤|<)\s*"
        r"([+-]?\d+(?:\.\d+)?)"
    )
    lower_re = re.compile(
        r"(?i)(?:không\s+(?:được\s+)?(?:ít\s+hơn|nhỏ\s+hơn|thấp\s+hơn|dưới)|tối\s+thiểu|"
        r"not\s+less\s+than|\bnlt\b|\bmin(?:imum)?\b|lớn\s+hơn\s+hoặc\s+bằng|>=|≥|>)\s*"
        r"([+-]?\d+(?:\.\d+)?)"
    )
    lm_both = lower_re.search(cleaned)
    um_both = upper_re.search(cleaned)
    if lm_both and um_both:
        lo_val = float(lm_both.group(1))
        hi_val = float(um_both.group(1))
        if lo_val <= hi_val:
            op_lo = cleaned[lm_both.start():lm_both.start(1)].strip()
            op_hi = cleaned[um_both.start():um_both.start(1)].strip()
            strict_gt = op_lo.endswith(">") and not op_lo.endswith(">=")
            strict_lt = op_hi.endswith("<") and not op_hi.endswith("<=")
            return ParsedLimit(
                raw=raw,
                kind="interval",
                low=lo_val,
                high=hi_val,
                low_inclusive=not strict_gt,
                high_inclusive=not strict_lt,
                unit=unit,
                dimension=dimension,
                basis=basis,
                canonical_low=lo_val * factor,
                canonical_high=hi_val * factor,
            )

    # 2. Check explicit interval: "[from/từ/between] A [unit] [-/–/—/to/đến/tới/and] B [unit]"
    unit_opt = r"(?:\s*(?:%|percent|per\s*cent|ppm|ppb|mg/kg|[µμu]g/g|mg/g|mg/100g|iu/mg|ui/mg|u/g|mu/g|iu/ml|cfu/g|cfu/ml|mpa[·.]?s|[µμu]s/cm|mg\s*koh/g|g/ml|ph|°[cf]?|deg))?"
    range_re = re.compile(
        rf"(?<![\w.])([+-]?\d+(?:\.\d+)?){unit_opt}\s*(?:–|—|\bto\b|\bđến\b|\btới\b|\band\b|-)\s*([+-]?\d+(?:\.\d+)?)",
        re.IGNORECASE,
    )
    rm = range_re.search(cleaned)
    if rm:
        v1 = float(rm.group(1))
        v2 = float(rm.group(2))
        lo, hi = min(v1, v2), max(v1, v2)
        return ParsedLimit(
            raw=raw,
            kind="interval",
            low=lo,
            high=hi,
            unit=unit,
            dimension=dimension,
            basis=basis,
            canonical_low=lo * factor,
            canonical_high=hi * factor,
        )

    # 3. Check upper-bound
    um = um_both
    if um:
        op_txt = cleaned[um.start():um.start(1)].strip()
        hi = float(um.group(1))
        strict_lt = op_txt.endswith("<") and not op_txt.endswith("<=")
        return ParsedLimit(
            raw=raw,
            kind="upper",
            low=None,
            high=hi,
            low_inclusive=True,
            high_inclusive=not strict_lt,
            unit=unit,
            dimension=dimension,
            basis=basis,
            canonical_low=None,
            canonical_high=hi * factor,
        )

    # 4. Check lower-bound
    lm = lm_both
    if lm:
        op_txt = cleaned[lm.start():lm.start(1)].strip()
        lo = float(lm.group(1))
        strict_gt = op_txt.endswith(">") and not op_txt.endswith(">=")
        return ParsedLimit(
            raw=raw,
            kind="lower",
            low=lo,
            high=None,
            low_inclusive=not strict_gt,
            high_inclusive=True,
            unit=unit,
            dimension=dimension,
            basis=basis,
            canonical_low=lo * factor,
            canonical_high=None,
        )

    # 5. Single numeric value -> exact
    # Avoid extracting isolated numbers from non-numeric test names like "Phép thử 1" unless unit or pure number
    nums = re.findall(r"(?<![A-Za-z])([+-]?\d+(?:\.\d+)?)(?![A-Za-z])", cleaned)
    if len(nums) == 1 and (unit or re.fullmatch(r"[+-]?\d+(?:\.\d+)?", cleaned)):
        val = float(nums[0])
        return ParsedLimit(
            raw=raw,
            kind="exact",
            low=val,
            high=val,
            unit=unit,
            dimension=dimension,
            basis=basis,
            canonical_low=val * factor,
            canonical_high=val * factor,
        )
    if len(nums) >= 2 and (unit or dimension):
        v1, v2 = float(nums[0]), float(nums[1])
        lo, hi = min(v1, v2), max(v1, v2)
        return ParsedLimit(
            raw=raw,
            kind="interval",
            low=lo,
            high=hi,
            unit=unit,
            dimension=dimension,
            basis=basis,
            canonical_low=lo * factor,
            canonical_high=hi * factor,
        )

    return ParsedLimit(
        raw=raw,
        kind="qualitative",
        low=None,
        high=None,
        unit=unit,
        dimension=dimension,
        basis=basis,
    )


def _split_multi_clauses(segment: str) -> list[str]:
    """
    Split multi-clause specification strings such as:
    'NMT 0.1% any individual impurity; NMT 0.5% total impurities'
    without splitting a single 'NLT X and NMT Y' interval.
    """
    parts = [p.strip() for p in re.split(r"[;\n]+", segment) if p.strip()]
    if len(parts) <= 1:
        # Check comma-separated bound clauses (e.g. "NMT 0.1% ind., NMT 0.5% total")
        comma_parts = [
            p.strip()
            for p in re.split(
                r",\s*(?=(?:nmt|nlt|not\s+more\s+than|not\s+less\s+than|không\s+quá|không\s+ít\s+hơn|tối\s+đa|tối\s+thiểu|<=|>=|≤|≥|<|>)\b)",
                segment,
                flags=re.IGNORECASE,
            )
            if p.strip()
        ]
        if len(comma_parts) > 1:
            parts = comma_parts
    return parts


def _parse_segment_with_clauses(segment: str, criterion_name: str = "") -> ParsedLimit:
    clauses = _split_multi_clauses(segment)
    if len(clauses) <= 1:
        return _extract_bounds_single(segment, criterion_name=criterion_name)

    parsed_clauses = [_extract_bounds_single(cl, criterion_name=criterion_name) for cl in clauses]
    numeric_clauses = [c for c in parsed_clauses if c.kind in ("interval", "upper", "lower", "exact")]
    if len(numeric_clauses) >= 2:
        return replace(
            parsed_clauses[0],
            raw=segment.strip(),
            sub_clauses=parsed_clauses,
        )
    return _extract_bounds_single(segment, criterion_name=criterion_name)


def parse_limit(text: str, criterion_name: str = "") -> ParsedLimit:
    """
    Parse pharmacopoeial / COA / TCCS limit text into structured ParsedLimit.
    Handles bilingual 'VI / EN' splits safely outside unit ratios and multi-clause limits.
    """
    raw = str(text or "").strip()
    if not raw:
        return ParsedLimit(raw="", kind="empty", low=None, high=None)

    overall_basis = _extract_basis(raw)
    segments = _safe_bilingual_split(raw)
    if len(segments) == 1:
        parsed = _parse_segment_with_clauses(segments[0], criterion_name=criterion_name)
        if parsed.basis == "unspecified" and overall_basis != "unspecified":
            parsed.basis = overall_basis
        return parsed

    parsed_halves = [_parse_segment_with_clauses(seg, criterion_name=criterion_name) for seg in segments]
    numeric_halves = [p for p in parsed_halves if p.kind in ("interval", "upper", "lower", "exact")]
    if not numeric_halves:
        first = parsed_halves[0]
        first.raw = raw
        if first.basis == "unspecified":
            first.basis = overall_basis
        return first

    primary = numeric_halves[0]
    primary.raw = raw
    if primary.basis == "unspecified":
        for h in parsed_halves:
            if h.basis != "unspecified":
                primary.basis = h.basis
                break
        if primary.basis == "unspecified":
            primary.basis = overall_basis

    # Cross-check bilingual numeric agreement
    for other in numeric_halves[1:]:
        if primary.dimension == other.dimension and primary.kind == other.kind:
            if (
                primary.canonical_low is not None
                and other.canonical_low is not None
                and abs(primary.canonical_low - other.canonical_low) > 1e-4 * max(1.0, abs(primary.canonical_low))
            ) or (
                primary.canonical_high is not None
                and other.canonical_high is not None
                and abs(primary.canonical_high - other.canonical_high) > 1e-4 * max(1.0, abs(primary.canonical_high))
            ):
                primary.warnings.append("Hai vế song ngữ có giá trị số khác nhau")
    return primary


def _canonical_endpoints(p: ParsedLimit) -> tuple[float, bool, float, bool]:
    """Map ParsedLimit to (low, low_inc, high, high_inc) on extended real line."""
    if p.kind == "interval":
        lo = p.canonical_low if p.canonical_low is not None else -math.inf
        hi = p.canonical_high if p.canonical_high is not None else math.inf
        return lo, p.low_inclusive, hi, p.high_inclusive
    if p.kind == "upper":
        hi = p.canonical_high if p.canonical_high is not None else math.inf
        return -math.inf, True, hi, p.high_inclusive
    if p.kind == "lower":
        lo = p.canonical_low if p.canonical_low is not None else -math.inf
        return lo, p.low_inclusive, math.inf, True
    if p.kind == "exact":
        v = p.canonical_low if p.canonical_low is not None else 0.0
        return v, True, v, True
    return -math.inf, True, math.inf, True


def _nearly_equal(a: float, b: float) -> bool:
    if math.isinf(a) and math.isinf(b):
        return (a > 0) == (b > 0)
    if math.isinf(a) or math.isinf(b):
        return False
    scale = max(1.0, abs(a), abs(b))
    return abs(a - b) <= _TOL * scale


def _is_ge(a: float, a_inc: bool, b: float, b_inc: bool) -> bool:
    """Return True if lower bound (a, a_inc) is >= lower bound (b, b_inc) (i.e. a is at least as tight as b)."""
    if math.isinf(b) and b < 0:
        return True
    if math.isinf(a) and a < 0:
        return False
    if _nearly_equal(a, b):
        # [x, ...) is narrower than (x, ...)? Wait: [x is LESS tight than (x! (x excludes x so it's stricter.
        return True if (not a_inc or b_inc) else False
    return a > b


def _is_le(a: float, a_inc: bool, b: float, b_inc: bool) -> bool:
    """Return True if upper bound (a, a_inc) is <= upper bound (b, b_inc) (i.e. a is at least as tight as b)."""
    if math.isinf(b) and b > 0:
        return True
    if math.isinf(a) and a > 0:
        return False
    if _nearly_equal(a, b):
        return True if (not a_inc or b_inc) else False
    return a < b


def _format_interval_human(p: ParsedLimit) -> str:
    unit = f" {p.unit}".rstrip() if p.unit in ("%", "°", "°C") else (f" {p.unit}" if p.unit else "")
    if p.kind == "interval" and p.low is not None and p.high is not None:
        return f"{p.low:g}–{p.high:g}{unit}"
    if p.kind == "upper" and p.high is not None:
        op = "<" if not p.high_inclusive else "≤"
        return f"{op} {p.high:g}{unit}"
    if p.kind == "lower" and p.low is not None:
        op = ">" if not p.low_inclusive else "≥"
        return f"{op} {p.low:g}{unit}"
    if p.kind == "exact" and p.low is not None:
        return f"{p.low:g}{unit}"
    return p.raw


def compare_limits(dd_text: str, coa_text: str, criterion_name: str = "") -> LimitComparison:
    """
    Deterministic neuro-symbolic limit comparison between reference standard (Dược điển/TCCS)
    and supplier COA / secondary source.
    """
    dd_str = str(dd_text or "").strip()
    coa_str = str(coa_text or "").strip()

    if not dd_str and not coa_str:
        return LimitComparison(
            status_code="none",
            danh_gia="⚪ Không có dữ liệu",
            khuyen_nghi="Không có dữ liệu đối chiếu.",
            gioi_han_chot="",
            confidence=1.0,
        )

    if dd_str and not coa_str:
        return LimitComparison(
            status_code="dd_only",
            danh_gia="🔵 Chỉ có Dược điển",
            khuyen_nghi="Chỉ tiêu quy định trong Dược điển nhưng thiếu trên COA. Bắt buộc kiểm nghiệm thêm tại Lab.",
            gioi_han_chot=dd_str,
            confidence=1.0,
            parsed_dd=parse_limit(dd_str, criterion_name=criterion_name),
        )

    if coa_str and not dd_str:
        return LimitComparison(
            status_code="coa_only",
            danh_gia="🟣 Chỉ có COA",
            khuyen_nghi="Chỉ tiêu kiểm soát riêng của Nhà sản xuất (không có trong Dược điển). Cân nhắc đưa vào TCCS.",
            gioi_han_chot=coa_str,
            confidence=1.0,
            parsed_coa=parse_limit(coa_str, criterion_name=criterion_name),
        )

    p_dd = parse_limit(dd_str, criterion_name=criterion_name)
    p_coa = parse_limit(coa_str, criterion_name=criterion_name)

    # Exact string equality (when basis doesn't conflict — identical strings have identical basis)
    norm_dd = re.sub(r"\s+", " ", dd_str.lower()).strip()
    norm_coa = re.sub(r"\s+", " ", coa_str.lower()).strip()
    if norm_dd == norm_coa:
        return LimitComparison(
            status_code="equivalent",
            danh_gia="🟢 Tương đương",
            khuyen_nghi="Mức tiêu chuẩn giữa Dược điển và COA đồng nhất.",
            gioi_han_chot=dd_str,
            confidence=1.0,
            parsed_dd=p_dd,
            parsed_coa=p_coa,
        )

    # Basis Compatibility Guard (NEVER mark equivalent or coa_stricter across conflicting explicit bases)
    if (
        p_dd.basis != "unspecified"
        and p_coa.basis != "unspecified"
        and p_dd.basis != p_coa.basis
    ):
        b_dd_vi = _BASIS_LABELS_VI.get(p_dd.basis, p_dd.basis)
        b_coa_vi = _BASIS_LABELS_VI.get(p_coa.basis, p_coa.basis)
        return LimitComparison(
            status_code="diff_text",
            danh_gia="🔍 Khác biệt mô tả",
            khuyen_nghi=(
                f"⚠️ CẢNH BÁO NỀN TÍNH: Dược điển tính theo {b_dd_vi} nhưng COA tính theo {b_coa_vi}. "
                "Không tự kết luận tương đương — cần quy đổi nền tính theo hàm ẩm/dung môi hoặc ưu tiên Dược điển."
            ),
            gioi_han_chot=dd_str,
            confidence=1.0,
            parsed_dd=p_dd,
            parsed_coa=p_coa,
        )

    # Multi-clause guard (e.g., "NMT 0.1% individual; NMT 0.5% total")
    if len(p_dd.sub_clauses) >= 2 or len(p_coa.sub_clauses) >= 2:
        dd_cls = p_dd.sub_clauses or [p_dd]
        coa_cls = p_coa.sub_clauses or [p_coa]
        if len(dd_cls) != len(coa_cls):
            return LimitComparison(
                status_code="diff_text",
                danh_gia="🔍 Khác biệt mô tả",
                khuyen_nghi="Số lượng điều kiện/tiểu mục giới hạn giữa hai nguồn khác nhau. Cần đối chiếu từng ý.",
                gioi_han_chot=dd_str,
                confidence=0.45,
                parsed_dd=p_dd,
                parsed_coa=p_coa,
            )
        sub_statuses: list[str] = []
        for cl_dd, cl_coa in zip(dd_cls, coa_cls):
            if cl_dd.sub_clauses or cl_coa.sub_clauses or (cl_dd.raw.strip() == dd_str and cl_coa.raw.strip() == coa_str):
                return LimitComparison(
                    status_code="diff_text",
                    danh_gia="🔍 Khác biệt mô tả",
                    khuyen_nghi="Không thể đối chiếu tự động điều kiện giới hạn lồng nhau.",
                    gioi_han_chot=dd_str,
                    confidence=0.45,
                    parsed_dd=p_dd,
                    parsed_coa=p_coa,
                )
            sub_cmp = compare_limits(cl_dd.raw, cl_coa.raw, criterion_name=criterion_name)
            if sub_cmp.status_code == "diff_text" or sub_cmp.confidence < 0.7:
                return LimitComparison(
                    status_code="diff_text",
                    danh_gia="🔍 Khác biệt mô tả",
                    khuyen_nghi="Các điều kiện phụ trong giới hạn nhiều thành phần khác biệt giữa hai nguồn.",
                    gioi_han_chot=dd_str,
                    confidence=0.45,
                    parsed_dd=p_dd,
                    parsed_coa=p_coa,
                )
            sub_statuses.append(sub_cmp.status_code)
        if all(s == "equivalent" for s in sub_statuses):
            return LimitComparison(
                status_code="equivalent",
                danh_gia="🟢 Tương đương",
                khuyen_nghi="Tất cả các điều kiện giới hạn giữa hai nguồn đều tương đương.",
                gioi_han_chot=dd_str,
                confidence=1.0,
                parsed_dd=p_dd,
                parsed_coa=p_coa,
            )
        if "coa_looser" in sub_statuses:
            return LimitComparison(
                status_code="coa_looser",
                danh_gia="🔴 COA nới lỏng hơn",
                khuyen_nghi="⚠️ CẢNH BÁO: Có điều kiện phụ trên COA rộng/nới lỏng hơn Dược điển! Bắt buộc chọn mức Dược điển.",
                gioi_han_chot=dd_str,
                confidence=1.0,
                parsed_dd=p_dd,
                parsed_coa=p_coa,
            )
        if all(s in ("equivalent", "coa_stricter") for s in sub_statuses) and "coa_stricter" in sub_statuses:
            return LimitComparison(
                status_code="coa_stricter",
                danh_gia="🟡 COA nghiêm ngặt hơn",
                khuyen_nghi="COA nghiêm ngặt hơn Dược điển ở ít nhất một điều kiện phụ và không nới lỏng điều kiện nào.",
                gioi_han_chot=coa_str,
                confidence=1.0,
                parsed_dd=p_dd,
                parsed_coa=p_coa,
            )
        return LimitComparison(
            status_code="diff_text",
            danh_gia="🔍 Khác biệt mô tả",
            khuyen_nghi="Cần đối chiếu chi tiết từng điều kiện giới hạn.",
            gioi_han_chot=dd_str,
            confidence=0.45,
            parsed_dd=p_dd,
            parsed_coa=p_coa,
        )

    numeric_kinds = ("interval", "upper", "lower", "exact")
    if p_dd.kind in numeric_kinds and p_coa.kind in numeric_kinds:
        # Unit-Mismatch Guard
        dd_has_unit = bool(p_dd.unit or p_dd.dimension)
        coa_has_unit = bool(p_coa.unit or p_coa.dimension)
        if dd_has_unit != coa_has_unit:
            return LimitComparison(
                status_code="diff_text",
                danh_gia="🔍 Khác biệt mô tả",
                khuyen_nghi=(
                    f"⚠️ Thiếu/khác đơn vị đo giữa Dược điển ('{p_dd.unit or 'không rõ'}') và "
                    f"COA ('{p_coa.unit or 'không rõ'}'). Không so sánh thô — cần kiểm tra lại."
                ),
                gioi_han_chot=dd_str,
                confidence=0.6,
                parsed_dd=p_dd,
                parsed_coa=p_coa,
            )

        if p_dd.dimension and p_coa.dimension and p_dd.dimension != p_coa.dimension:
            return LimitComparison(
                status_code="diff_text",
                danh_gia="🔍 Khác biệt mô tả",
                khuyen_nghi=(
                    f"⚠️ Thiếu/khác đơn vị đo không tương thích ({p_dd.unit or p_dd.dimension} vs "
                    f"{p_coa.unit or p_coa.dimension}). Cần đối chiếu thủ công."
                ),
                gioi_han_chot=dd_str,
                confidence=0.6,
                parsed_dd=p_dd,
                parsed_coa=p_coa,
            )

        l_dd, li_dd, h_dd, hi_dd = _canonical_endpoints(p_dd)
        l_coa, li_coa, h_coa, hi_coa = _canonical_endpoints(p_coa)

        dd_desc = _format_interval_human(p_dd)
        coa_desc = _format_interval_human(p_coa)

        # Equal canonical intervals
        if (
            _nearly_equal(l_dd, l_coa)
            and _nearly_equal(h_dd, h_coa)
            and (math.isinf(l_dd) or li_dd == li_coa)
            and (math.isinf(h_dd) or hi_dd == hi_coa)
        ):
            return LimitComparison(
                status_code="equivalent",
                danh_gia="🟢 Tương đương",
                khuyen_nghi=f"Mức giới hạn hai bên tương đương ({dd_desc} ≈ {coa_desc}).",
                gioi_han_chot=dd_str,
                confidence=1.0,
                parsed_dd=p_dd,
                parsed_coa=p_coa,
            )

        # COA interval subset of DD interval -> strictly tighter
        if _is_ge(l_coa, li_coa, l_dd, li_dd) and _is_le(h_coa, hi_coa, h_dd, hi_dd):
            return LimitComparison(
                status_code="coa_stricter",
                danh_gia="🟡 COA nghiêm ngặt hơn",
                khuyen_nghi=(
                    f"COA ({coa_desc}) nghiêm ngặt hơn Dược điển ({dd_desc}). "
                    "Khuyến nghị chọn mức COA để nâng cao kiểm soát chất lượng."
                ),
                gioi_han_chot=coa_str,
                confidence=1.0,
                parsed_dd=p_dd,
                parsed_coa=p_coa,
            )

        # Otherwise COA is looser or partially outside DD
        return LimitComparison(
            status_code="coa_looser",
            danh_gia="🔴 COA nới lỏng hơn",
            khuyen_nghi=(
                f"⚠️ CẢNH BÁO: COA ({coa_desc}) rộng/nới lỏng hơn Dược điển ({dd_desc})! "
                "Bắt buộc chọn mức Dược điển."
            ),
            gioi_han_chot=dd_str,
            confidence=1.0,
            parsed_dd=p_dd,
            parsed_coa=p_coa,
        )

    # Qualitative fallback: exact normalized phrase check vs semantic LLM handoff
    q_dd = re.sub(r"[^\w\s]", "", norm_dd)
    q_coa = re.sub(r"[^\w\s]", "", norm_coa)
    if q_dd and q_dd == q_coa:
        return LimitComparison(
            status_code="equivalent",
            danh_gia="🟢 Tương đương",
            khuyen_nghi="Mô tả tiêu chuẩn giữa hai nguồn đồng nhất.",
            gioi_han_chot=dd_str,
            confidence=1.0,
            parsed_dd=p_dd,
            parsed_coa=p_coa,
        )

    return LimitComparison(
        status_code="diff_text",
        danh_gia="🔍 Khác biệt mô tả",
        khuyen_nghi="Có sự khác biệt trong cách diễn đạt hoặc điều kiện kèm theo. Cần đối chiếu ngữ nghĩa.",
        gioi_han_chot=dd_str,
        confidence=0.35,
        parsed_dd=p_dd,
        parsed_coa=p_coa,
    )


def reconcile_multi_source_limits(
    source_values: dict[str, str],
    criterion_name: str = "",
) -> LimitComparison:
    """
    Reconcile limits across multiple sources: Dược điển, Tiêu chuẩn nguyên liệu / TCCS, COA, MOA.
    Selects the tightest compliant specification when numeric intervals are compatible,
    while always guarding pharmacopoeial baseline against looser COA/MOA values.
    """
    cleaned_sources = {
        str(k): str(v or "").strip()
        for k, v in (source_values or {}).items()
        if str(v or "").strip()
    }
    if not cleaned_sources:
        return compare_limits("", "", criterion_name=criterion_name)

    def _source_priority(label: str) -> tuple[int, str]:
        low = label.lower()
        if "dược điển" in low or "duoc dien" in low or "pharmacopoeia" in low:
            return (0, low)
        if "tiêu chuẩn" in low or "tccs" in low:
            return (1, low)
        if "moa" in low:
            return (2, low)
        if "coa" in low:
            return (3, low)
        return (4, low)

    ordered_keys = sorted(cleaned_sources.keys(), key=_source_priority)
    if len(ordered_keys) == 1:
        k0 = ordered_keys[0]
        v0 = cleaned_sources[k0]
        if "coa" in k0.lower():
            return compare_limits("", v0, criterion_name=criterion_name)
        if "dược điển" in k0.lower() or "duoc dien" in k0.lower():
            return compare_limits(v0, "", criterion_name=criterion_name)
        return LimitComparison(
            status_code="dd_only",
            danh_gia="🔵 Chỉ có 1 nguồn",
            khuyen_nghi=f"Chỉ có dữ liệu từ nguồn {k0}.",
            gioi_han_chot=v0,
            confidence=0.9,
            parsed_dd=parse_limit(v0, criterion_name=criterion_name),
        )

    ref_key = ordered_keys[0]
    ref_val = cleaned_sources[ref_key]
    best_tightest_text = ref_val
    overall_status = "equivalent"
    notes: list[str] = []
    min_confidence = 1.0
    parsed_ref = parse_limit(ref_val, criterion_name=criterion_name)
    parsed_last_other: ParsedLimit | None = None

    for other_key in ordered_keys[1:]:
        other_val = cleaned_sources[other_key]
        cmp_res = compare_limits(best_tightest_text, other_val, criterion_name=criterion_name)
        parsed_last_other = cmp_res.parsed_coa
        min_confidence = min(min_confidence, cmp_res.confidence)

        if cmp_res.status_code == "coa_stricter":
            best_tightest_text = cmp_res.gioi_han_chot
            if overall_status != "coa_looser":
                overall_status = "coa_stricter"
            notes.append(f"{other_key} nghiêm ngặt hơn {ref_key}")
        elif cmp_res.status_code == "coa_looser":
            overall_status = "coa_looser"
            notes.append(f"{other_key} nới lỏng hơn {ref_key} (giữ mức chuẩn)")
        elif cmp_res.status_code == "diff_text":
            overall_status = "diff_text"
            notes.append(f"{other_key} khác mô tả/đơn vị/nền tính so với {ref_key}")

    danh_gia_map = {
        "equivalent": "🟢 Tương đương",
        "coa_stricter": "🟡 Có nguồn nghiêm ngặt hơn",
        "coa_looser": "🔴 Có nguồn nới lỏng hơn",
        "diff_text": "🔍 Khác biệt mô tả",
    }
    if overall_status == "coa_stricter" and len(ordered_keys) == 2 and "coa" in ordered_keys[1].lower():
        danh_gia = "🟡 COA nghiêm ngặt hơn"
    elif overall_status == "coa_looser" and len(ordered_keys) == 2 and "coa" in ordered_keys[1].lower():
        danh_gia = "🔴 COA nới lỏng hơn"
    else:
        danh_gia = danh_gia_map.get(overall_status, "🔍 Khác biệt mô tả")

    khuyen_nghi = "; ".join(notes) if notes else "Các nguồn tiêu chuẩn đồng nhất."
    return LimitComparison(
        status_code=overall_status,
        danh_gia=danh_gia,
        khuyen_nghi=khuyen_nghi,
        gioi_han_chot=best_tightest_text,
        confidence=min_confidence,
        parsed_dd=parsed_ref,
        parsed_coa=parsed_last_other,
    )
