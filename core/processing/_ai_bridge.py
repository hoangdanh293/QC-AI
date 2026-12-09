# -*- coding: utf-8 -*-
"""
Internal dispatch bridge checking sys.modules['core.doc_processor'] first so
monkeypatches on core.doc_processor.call_ai_engine / clean_translation_prefix
continue to intercept calls after splitting into core/processing/*.
"""

import sys
from core import ai_handler


def call_ai_engine_compat(*args, **kwargs):
    doc_proc = sys.modules.get("core.doc_processor")
    fn = getattr(doc_proc, "call_ai_engine", None) if doc_proc is not None else None
    if fn is None:
        fn = ai_handler.call_ai_engine
    return fn(*args, **kwargs)


def clean_translation_prefix_compat(*args, **kwargs):
    doc_proc = sys.modules.get("core.doc_processor")
    fn = getattr(doc_proc, "clean_translation_prefix", None) if doc_proc is not None else None
    if fn is None:
        fn = ai_handler.clean_translation_prefix
    return fn(*args, **kwargs)
