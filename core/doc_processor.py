# -*- coding: utf-8 -*-
"""
Thin backward-compatibility shim (< 150 lines) re-exporting symbols from core.processing.
"""

from core.ai_handler import call_ai_engine, clean_translation_prefix
from core.processing import schemas, style_cache as _style_cache
from core.processing.criteria_matcher import (
    CriteriaMatcher,
    _match_name_to_master,
    _normalize_name,
    match_criteria_id_by_name,
)
from core.processing.extraction_cache import (
    clear_extraction_cache,
    get_extraction_cache_stats,
)
from core.processing.file_ingestion import (
    analyze_pdf_pages,
    extract_first_page_payload,
    extract_pdf_for_openai_parts,
    prepare_file_for_ai,
)
from core.processing.general_chapters_kb import (
    format_general_chapters_context,
    lookup_general_chapters,
)
from core.processing.hsnl_extractor import (
    clean_bilingual_slashes_to_vietnamese,
    extract_sop_text_from_value,
    node_phase_1_scan_metadata,
    node_phase_2_deep_extract,
    node_phase_2_deep_extract_v2,
    node_phase_2_extract_other_criteria,
    worker_task_deep_extract,
    worker_task_extract_from_source,
)
from core.processing.json_repair import (
    _JSON_ATOM_VALUE_RE,
    _find_balanced_span,
    _fix_invalid_json_escapes,
    _repair_json_tokens,
    _safe_python_literal_eval,
    _tokenize_json,
    safe_json_loads,
)
from core.processing.limit_comparator import (
    compare_limits,
    parse_limit,
    reconcile_multi_source_limits,
)
from core.processing.pharmacopoeia_parser import (
    extract_digital_coa_table,
    parse_pharmacopoeia_text,
    slice_monograph_for_batch,
)
from core.processing.prompt_builders import (
    _ANTI_BILINGUAL_HEADER,
    _USP_REVISION_RULES,
    DOCUMENT_COMPONENT_TRAINING,
    DOCUMENT_SCAN_TRAINING,
    SOP_FORMATTING_GUIDELINES,
)
from core.processing.reagent_linker import (
    clean_reagent_latex,
    extract_reagents_and_standards,
)
from core.processing.sop_qc_checker import check_sop_qc
from core.processing.style_cache import (
    _CACHE_LOCK,
    _STYLE_EXAMPLES_CACHE,
    _STYLE_EXAMPLES_MAXSIZE,
    _parse_ngay_tao,
    get_dynamic_method_instructions,
    get_personal_style_instructions,
    get_reconciler_style_hints,
    get_relevant_method_instructions,
    get_relevant_style_examples,
    invalidate_instruction_cache,
)
from core.processing.tcnl_reconciler import (
    _normalize_methods_response,
    tcnl_ai_semantic_reconciliation,
    tcnl_extract_monograph_name,
    tcnl_generate_methods,
)
from core.processing.tcnl_scanner import (
    _validate_scanned_criteria,
    tcnl_scan_criteria_and_limits,
)

_DYNAMIC_STYLE_ATTRS = frozenset(
    {"_CACHE_GEN", "_DYNAMIC_METHOD_CACHE", "_PERSONAL_STYLE_CACHE", "_RELEVANT_METHOD_CACHE"}
)


def __getattr__(name: str):
    if name in _DYNAMIC_STYLE_ATTRS:
        return getattr(_style_cache, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals().keys()) | _DYNAMIC_STYLE_ATTRS)
