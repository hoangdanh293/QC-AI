# -*- coding: utf-8 -*-
"""
Modular document processing package replacing monolithic core/doc_processor.py.
"""

from core.processing import schemas
from core.processing.criteria_matcher import (
    CriteriaMatcher,
    _match_name_to_master,
    _normalize_name,
    match_criteria_id_by_name,
    match_name_to_master_id,
    match_name_to_master_tcnl,
)
from core.processing.extraction_cache import (
    clear_extraction_cache,
    get_cached_extraction,
    get_extraction_cache_stats,
    make_scan_cache_key,
    make_sop_cache_key,
    set_cached_extraction,
)
from core.processing.file_ingestion import (
    PageAnalysis,
    analyze_pdf_pages,
    extract_first_page_payload,
    extract_pdf_for_openai_parts,
    extract_pdf_pages_text,
    inspect_pdf_content,
    prepare_file_for_ai,
    render_pdf_pages_to_images,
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
    LimitComparison,
    ParsedLimit,
    compare_limits,
    parse_limit,
    reconcile_multi_source_limits,
)
from core.processing.pharmacopoeia_parser import (
    MonographSlice,
    RevisionAction,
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

__all__ = [
    "CriteriaMatcher",
    "DOCUMENT_COMPONENT_TRAINING",
    "DOCUMENT_SCAN_TRAINING",
    "LimitComparison",
    "MonographSlice",
    "PageAnalysis",
    "ParsedLimit",
    "RevisionAction",
    "SOP_FORMATTING_GUIDELINES",
    "_ANTI_BILINGUAL_HEADER",
    "_CACHE_LOCK",
    "_JSON_ATOM_VALUE_RE",
    "_STYLE_EXAMPLES_CACHE",
    "_STYLE_EXAMPLES_MAXSIZE",
    "_USP_REVISION_RULES",
    "_find_balanced_span",
    "_fix_invalid_json_escapes",
    "_match_name_to_master",
    "_normalize_methods_response",
    "_normalize_name",
    "_parse_ngay_tao",
    "_repair_json_tokens",
    "_safe_python_literal_eval",
    "_tokenize_json",
    "_validate_scanned_criteria",
    "analyze_pdf_pages",
    "check_sop_qc",
    "clean_bilingual_slashes_to_vietnamese",
    "clean_reagent_latex",
    "clear_extraction_cache",
    "compare_limits",
    "extract_digital_coa_table",
    "extract_first_page_payload",
    "extract_pdf_for_openai_parts",
    "extract_pdf_pages_text",
    "extract_reagents_and_standards",
    "extract_sop_text_from_value",
    "format_general_chapters_context",
    "get_cached_extraction",
    "get_dynamic_method_instructions",
    "get_extraction_cache_stats",
    "get_personal_style_instructions",
    "get_reconciler_style_hints",
    "get_relevant_method_instructions",
    "get_relevant_style_examples",
    "inspect_pdf_content",
    "invalidate_instruction_cache",
    "lookup_general_chapters",
    "make_scan_cache_key",
    "make_sop_cache_key",
    "match_criteria_id_by_name",
    "match_name_to_master_id",
    "match_name_to_master_tcnl",
    "node_phase_1_scan_metadata",
    "node_phase_2_deep_extract",
    "node_phase_2_deep_extract_v2",
    "node_phase_2_extract_other_criteria",
    "parse_limit",
    "parse_pharmacopoeia_text",
    "prepare_file_for_ai",
    "reconcile_multi_source_limits",
    "render_pdf_pages_to_images",
    "safe_json_loads",
    "schemas",
    "set_cached_extraction",
    "slice_monograph_for_batch",
    "tcnl_ai_semantic_reconciliation",
    "tcnl_extract_monograph_name",
    "tcnl_generate_methods",
    "tcnl_scan_criteria_and_limits",
    "worker_task_deep_extract",
    "worker_task_extract_from_source",
]
