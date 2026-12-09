# -*- coding: utf-8 -*-
"""
Centralized Streamlit custom component declarations (registered once per process).
"""

import os
import streamlit.components.v1 as components

_CORE_DIR = os.path.dirname(os.path.abspath(__file__))
_DRAG_DROP_DIR = os.path.join(_CORE_DIR, "drag_drop_component")
_PASTE_IMAGE_DIR = os.path.join(_CORE_DIR, "paste_image_component")

drag_drop_reorder = components.declare_component("drag_drop_reorder", path=_DRAG_DROP_DIR)
paste_image_v4 = components.declare_component("paste_image_v4", path=_PASTE_IMAGE_DIR)

# Backward-compatible aliases
_drag_drop_reorder = drag_drop_reorder
paste_image = paste_image_v4

__all__ = ["drag_drop_reorder", "_drag_drop_reorder", "paste_image_v4", "paste_image"]
