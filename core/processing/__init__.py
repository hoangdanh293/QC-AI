# -*- coding: utf-8 -*-
"""
Modular document processing package replacing monolithic core/doc_processor.py.
"""

from core.processing.criteria_matcher import (
    CriteriaMatcher,
    _match_name_to_master,
    _normalize_name,
    match_criteria_id_by_name,
    match_name_to_master_id,
    match_name_to_master_tcnl,
)
from core.processing.file_ingestion import (
    extract_first_page_payload,
    extract_pdf_pages_text,
    inspect_pdf_content,
    prepare_file_for_ai,
    render_pdf_pages_to_images,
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
from core.processing.prompt_builders import (
    _ANTI_BILINGUAL_HEADER,
    _USP_REVISION_RULES,
    DOCUMENT_COMPONENT_TRAINING,
    DOCUMENT_SCAN_TRAINING,
    SOP_FORMATTING_GUIDELINES,
)
from core.processing.style_cache import (
    _CACHE_LOCK,
    _STYLE_EXAMPLES_CACHE,
    _STYLE_EXAMPLES_MAXSIZE,
    _parse_ngay_tao,
    get_dynamic_method_instructions,
    get_personal_style_instructions,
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
    "clean_bilingual_slashes_to_vietnamese",
    "extract_first_page_payload",
    "extract_pdf_pages_text",
    "extract_sop_text_from_value",
    "get_dynamic_method_instructions",
    "get_personal_style_instructions",
    "get_relevant_method_instructions",
    "get_relevant_style_examples",
    "inspect_pdf_content",
    "invalidate_instruction_cache",
    "match_criteria_id_by_name",
    "match_name_to_master_id",
    "match_name_to_master_tcnl",
    "node_phase_1_scan_metadata",
    "node_phase_2_deep_extract",
    "node_phase_2_deep_extract_v2",
    "node_phase_2_extract_other_criteria",
    "prepare_file_for_ai",
    "render_pdf_pages_to_images",
    "safe_json_loads",
    "tcnl_ai_semantic_reconciliation",
    "tcnl_extract_monograph_name",
    "tcnl_generate_methods",
    "tcnl_scan_criteria_and_limits",
    "worker_task_deep_extract",
    "worker_task_extract_from_source",
]
