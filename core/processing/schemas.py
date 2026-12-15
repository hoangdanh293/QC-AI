# -*- coding: utf-8 -*-
"""
Pure-Python JSON Schema definitions (no Pydantic dependency) for Structured Outputs
across Gemini (`response_schema`), OpenAI (`response_format={"type": "json_schema"}`),
and DeepSeek (`json_object` + compact schema hint).

All schemas use a top-level `"type": "object"` wrapper so OpenAI Strict/JSON Schema,
Gemini `response_schema`, and DeepSeek `json_object` accept them uniformly.
"""
from __future__ import annotations

import copy
import json
from typing import Any


def _str_prop(description: str = "") -> dict[str, Any]:
    d: dict[str, Any] = {"type": "string"}
    if description:
        d["description"] = description
    return d


def _int_prop(description: str = "") -> dict[str, Any]:
    d: dict[str, Any] = {"type": "integer"}
    if description:
        d["description"] = description
    return d


def _provenance_properties() -> dict[str, Any]:
    return {
        "source_file": _str_prop("Source file name"),
        "source_page": _int_prop("1-based page number in source document"),
        "source_section": _str_prop("Source section heading (e.g., ASSAY, IDENTIFICATION, TESTS)"),
        "source_quote": _str_prop("Short verbatim anchor quote (<= 15 words) from source"),
    }


TCNL_SCAN_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "ten_chi_tieu": _str_prop("Test criterion name"),
        "gioi_han": _str_prop("Acceptance limit / specification"),
        **_provenance_properties(),
    },
    "required": ["ten_chi_tieu", "gioi_han"],
}

TCNL_SCAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": TCNL_SCAN_ITEM_SCHEMA,
        }
    },
    "required": ["items"],
}

TCNL_RECONCILIATION_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "ten_chi_tieu": _str_prop("Normalized criterion name"),
        "gia_tri_theo_nguon": {
            "type": "object",
            "description": "Mapping of source label to original limit text",
            "properties": {
                "Dược điển": _str_prop("Limit from Pharmacopoeia"),
                "Tiêu chuẩn nguyên liệu": _str_prop("Limit from Material Standard"),
                "TCCS": _str_prop("Limit from In-house Standard"),
                "COA": _str_prop("Limit from COA"),
                "MOA": _str_prop("Limit from MOA"),
                "Tiêu chuẩn khác": _str_prop("Limit from other source"),
            },
        },
        "danh_gia": _str_prop("Evaluation label with status emoji"),
        "khuyen_nghi": _str_prop("Concise QC recommendation"),
        "gioi_han_chot": _str_prop("Final selected limit"),
        "status_code": {
            "type": "string",
            "enum": ["equivalent", "coa_stricter", "coa_looser", "dd_only", "coa_only", "diff_text"],
        },
        **_provenance_properties(),
    },
    "required": ["ten_chi_tieu", "gioi_han_chot", "status_code"],
}

TCNL_RECONCILIATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": TCNL_RECONCILIATION_ITEM_SCHEMA,
        }
    },
    "required": ["items"],
}

TCNL_METHOD_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "ten": _str_prop("Exact criterion name from batch"),
        "sop": _str_prop("Detailed SOP procedure text"),
        **_provenance_properties(),
    },
    "required": ["ten", "sop"],
}

TCNL_METHODS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": TCNL_METHOD_ITEM_SCHEMA,
        }
    },
    "required": ["items"],
}


def build_tcnl_methods_schema(criteria_names: list[str] | None = None) -> dict[str, Any]:
    """Build object-wrapped TCNL methods schema compatible with OpenAI/Gemini/DeepSeek."""
    item_schema = copy.deepcopy(TCNL_METHOD_ITEM_SCHEMA)
    clean_names = [str(n).strip() for n in (criteria_names or []) if str(n).strip()]
    if clean_names:
        item_schema["properties"]["ten"] = {
            "type": "string",
            "enum": clean_names,
            "description": "Exact criterion name from batch",
        }
    return {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": item_schema,
            }
        },
        "required": ["items"],
    }


HSNL_SCAN_METADATA_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "Ten_chuyen_luan": _str_prop("Monograph / substance name"),
        "Nguon_tai_lieu": _str_prop("Document source classification"),
        "Phien_ban_nam": _str_prop("Pharmacopoeia year / version"),
        "Danh_sach_TEN_cac_chi_tieu": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": ["Ten_chuyen_luan", "Danh_sach_TEN_cac_chi_tieu"],
}


def build_hsnl_extract_from_source_schema(criteria_keys: list[str] | None = None) -> dict[str, Any]:
    """Build keyed-object schema for single-source HSNL extraction."""
    entry_schema: dict[str, Any] = {
        "type": "object",
        "properties": {
            "ten": _str_prop("Criterion display name"),
            "yeu_cau": _str_prop("Full limit/requirement text"),
            "gioi_han": _str_prop("Numeric limit value"),
            "sop_text": _str_prop("Detailed SOP procedure from this source"),
            **_provenance_properties(),
        },
        "required": ["ten", "yeu_cau", "gioi_han", "sop_text"],
    }
    clean_keys = [str(k).strip() for k in (criteria_keys or []) if str(k).strip()]
    if clean_keys:
        return {
            "type": "object",
            "properties": {k: copy.deepcopy(entry_schema) for k in clean_keys},
            "required": clean_keys,
        }
    return {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": _str_prop("Criterion ID"),
                        **entry_schema["properties"],
                    },
                    "required": ["id", "ten", "yeu_cau", "gioi_han", "sop_text"],
                },
            }
        },
        "required": ["items"],
    }


def build_hsnl_deep_extract_schema(criteria_keys: list[str] | None = None) -> dict[str, Any]:
    """Build keyed-object schema for multi-source HSNL deep extraction."""
    entry_schema: dict[str, Any] = {
        "type": "object",
        "properties": {
            "ten": _str_prop("Criterion display name"),
            "yeu_cau": _str_prop("Full limit/requirement text"),
            "gioi_han": _str_prop("Numeric limit value"),
            "duoc_dien": _str_prop("SOP text from Pharmacopoeia"),
            "tieu_chuan": _str_prop("SOP text from Material Standard / TCCS"),
            "coa": _str_prop("SOP text from COA"),
            "moa": _str_prop("SOP text from MOA"),
            "phu_luc": _str_prop("SOP text from Appendix"),
            "chot": _str_prop("Final merged SOP text or XOA_HANG/XOA_DONG"),
        },
        "required": ["ten", "yeu_cau", "gioi_han", "chot"],
    }
    clean_keys = [str(k).strip() for k in (criteria_keys or []) if str(k).strip()]
    if clean_keys:
        return {
            "type": "object",
            "properties": {k: copy.deepcopy(entry_schema) for k in clean_keys},
            "required": clean_keys,
        }
    return {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": _str_prop("Criterion ID"),
                        **entry_schema["properties"],
                    },
                    "required": ["id", "ten", "yeu_cau", "gioi_han", "chot"],
                },
            }
        },
        "required": ["items"],
    }


HSNL_OTHER_CRITERIA_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ten_chi_tieu": _str_prop("Additional criterion name"),
                    "noi_dung": _str_prop("Full SOP content"),
                    **_provenance_properties(),
                },
                "required": ["ten_chi_tieu", "noi_dung"],
            },
        }
    },
    "required": ["items"],
}

# =====================================================================
# UI Module Schemas
# =====================================================================

CRITERIA_RULES_SUGGEST_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "Training": _str_prop("AI extraction tag definition & training guidance"),
        "COA": _str_prop("Context rule for COA source"),
        "Duoc_dien": _str_prop("Context rule for Pharmacopoeia source"),
        "MOA": _str_prop("Context rule for MOA source"),
    },
    "required": ["Training", "COA", "Duoc_dien", "MOA"],
}

CRITERIA_EXAMPLES_SUGGEST_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "van_ban_goc": _str_prop("Original source text"),
                    "ket_qua_mong_muon": _str_prop("Expected bilingual output"),
                },
                "required": ["van_ban_goc", "ket_qua_mong_muon"],
            },
        }
    },
    "required": ["items"],
}

STYLE_ANALYSIS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "mo_ta_chung": _str_prop("General style summary"),
        "quy_tac_viet_lach": {"type": "array", "items": {"type": "string"}},
        "cum_tu_uu_dung": {
            "type": "object",
            "properties": {
                "bat_dau_chi_tieu": _str_prop(),
                "ket_luan_khong_qua": _str_prop(),
                "ket_luan_khoang": _str_prop(),
                "ten_cum_tu_khac": _str_prop(),
            },
        },
        "cau_truc_hplc": _str_prop(),
        "cau_truc_tlc": _str_prop(),
        "cau_truc_chuan_do": _str_prop(),
        "cau_truc_dinh_tinh": _str_prop(),
        "cach_viet_gioi_han": _str_prop(),
        "cach_bat_dau_sop": _str_prop(),
        "quy_tac_boc_tach": _str_prop(),
        "tu_dien_thuat_ngu": {
            "type": "object",
            "properties": {
                "Tiến hành": _str_prop(),
                "Yêu cầu": _str_prop(),
                "Dung dịch thử": _str_prop(),
                "Dung dịch chuẩn": _str_prop(),
            },
        },
        "mau_ket_luan_chi_tieu": _str_prop(),
        "ghi_chu_them": _str_prop(),
    },
    "required": ["mo_ta_chung", "quy_tac_viet_lach"],
}

STYLE_EXTRACT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ten_chi_tieu": _str_prop(),
                    "noi_dung_mau": _str_prop(),
                    "ma_chi_tieu": _str_prop(),
                },
                "required": ["ten_chi_tieu", "noi_dung_mau"],
            },
        }
    },
    "required": ["items"],
}

STYLE_QA_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "diem_tong_the": _int_prop("Overall score 1-10"),
        "nhan_xet_chung": _str_prop(),
        "chi_tieu_tot": {"type": "array", "items": {"type": "string"}},
        "chi_tieu_can_cai_thien": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ten": _str_prop(),
                    "ly_do": _str_prop(),
                    "goi_y": _str_prop(),
                },
                "required": ["ten", "ly_do", "goi_y"],
            },
        },
        "chi_tieu_co_the_thieu": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["diem_tong_the", "nhan_xet_chung"],
}

REAGENT_SCAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ten_goc": _str_prop(),
                    "ten_tieng_viet": _str_prop(),
                    "duoc_dien": _str_prop(),
                    "loai": _str_prop(),
                    "cach_pha": _str_prop(),
                    "nguon_goc": _str_prop(),
                },
                "required": ["ten_goc", "ten_tieng_viet", "loai", "cach_pha"],
            },
        }
    },
    "required": ["items"],
}

METHOD_TAGS_SUGGEST_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ma_thuoc_tinh": _str_prop(),
                    "mo_ta": _str_prop(),
                },
                "required": ["ma_thuoc_tinh", "mo_ta"],
            },
        }
    },
    "required": ["items"],
}


def to_gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """
    Return a deep-copied JSON schema stripped of keys unsupported by Gemini `response_schema`
    (such as `additionalProperties`, `$schema`, `$id`).
    """
    _UNSUPPORTED = {"$schema", "$id", "additionalProperties", "strict", "title", "default"}

    def _clean(node: Any) -> Any:
        if isinstance(node, dict):
            out: dict[str, Any] = {}
            for k, v in node.items():
                if k in _UNSUPPORTED:
                    continue
                out[k] = _clean(v)
            if out.get("type") == "object" and not out.get("properties"):
                # Gemini Schema proto rejects OBJECT nodes with empty/missing properties
                out["properties"] = {"_value": {"type": "string"}}
            return out
        if isinstance(node, list):
            return [_clean(item) for item in node]
        return node

    return _clean(copy.deepcopy(schema))


def to_openai_response_format(
    schema: dict[str, Any],
    name: str = "qc_response",
    *,
    strict: bool = False,
) -> dict[str, Any]:
    """Build OpenAI `response_format={"type": "json_schema", ...}` payload."""
    clean_name = "".join(c if (c.isalnum() or c in "_-") else "_" for c in str(name or "qc_response"))[:64]
    if not clean_name:
        clean_name = "qc_response"
    return {
        "type": "json_schema",
        "json_schema": {
            "name": clean_name,
            "strict": bool(strict),
            "schema": copy.deepcopy(schema),
        },
    }


def compact_schema_hint(schema: dict[str, Any], max_chars: int = 800) -> str:
    """Render a compact JSON-schema summary for DeepSeek `json_object` guidance."""
    try:
        raw = json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
    except Exception:
        return ""
    if len(raw) <= max_chars:
        return f"JSON Schema contract: {raw}"
    props = list((schema.get("properties") or {}).keys())
    return f"JSON Schema root object keys: {props}"
