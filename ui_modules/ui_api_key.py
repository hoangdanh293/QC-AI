"""
UI: API Key, AI Model, Priority Routing, Token Telemetry & GitHub Auto-Update.
Direct access (no 2FA/password lock); API keys remain AES-256 encrypted on disk.
"""
import copy
import html
import os
from pathlib import Path
import uuid
import pandas as pd
import streamlit as st

from core import key_manager, model_routing, token_tracker, updater
from core.crypto_utils import is_encrypted
from core.key_manager import (
    load_api_keys,
    save_api_keys,
    load_model_config,
    save_model_config,
    resolve_model_alias,
)
from core.model_routing import (
    PRESET_NAMES,
    PRESETS,
    SUPPORTED_THINKING_LEVELS,
    TIER_LABELS,
    TIER_ORDER,
    apply_preset,
    load_routing_config,
    reset_routing_config,
    save_routing_config,
)
from core.storage import BASE_DIR, resolve_repo_path
from core.token_tracker import (
    evaluate_monthly_token_alerts,
    export_usage_csv,
    get_usage_summary,
    reset_usage_stats,
)
from core.ui_theme import render_kpi_card


_SOURCE_LABELS = {
    "github_api": "GitHub API",
    "github_api_304": "GitHub API (304 — không tốn hạn mức)",
    "github_atom": "GitHub Atom Feed (dự phòng khi API giới hạn)",
    "git_ls_remote": "Git ls-remote (dự phòng khi API giới hạn)",
    "cache": "Bộ nhớ đệm cục bộ",
}

_PERIOD_OPTIONS: list[tuple[str, str]] = [
    ("Hôm nay", "today"),
    ("7 ngày", "7d"),
    ("30 ngày", "30d"),
    ("Tháng này", "month"),
    ("Toàn thời gian", "all"),
]


def _resolve_ui_routing_path() -> str | None:
    """Keep tests patching key_manager.API_KEY_FILE isolated from workstation routing config."""
    default_api = os.path.normcase(resolve_repo_path("api_key.json", BASE_DIR))
    cur_api = os.path.normcase(os.path.abspath(os.fspath(key_manager.API_KEY_FILE)))
    default_rt = os.path.normcase(resolve_repo_path("model_routing_config.json", BASE_DIR))
    cur_rt = os.path.normcase(os.path.abspath(os.fspath(model_routing.ROUTING_CONFIG_FILE)))
    if cur_api != default_api and cur_rt == default_rt:
        return str(Path(os.path.abspath(os.fspath(key_manager.API_KEY_FILE))).with_name("model_routing_config.json"))
    return None


def _resolve_ui_usage_path() -> str | None:
    """Keep tests patching key_manager.API_KEY_FILE isolated from workstation token usage."""
    if os.environ.get("QC_AI_TOKEN_USAGE_FILE", "").strip():
        return None
    default_api = os.path.normcase(resolve_repo_path("api_key.json", BASE_DIR))
    cur_api = os.path.normcase(os.path.abspath(os.fspath(key_manager.API_KEY_FILE)))
    default_tok = os.path.normcase(resolve_repo_path("token_usage.json", BASE_DIR))
    cur_tok = os.path.normcase(os.path.abspath(os.fspath(token_tracker.TOKEN_USAGE_FILE)))
    if cur_api != default_api and cur_tok == default_tok:
        return str(Path(os.path.abspath(os.fspath(key_manager.API_KEY_FILE))).with_name("token_usage.json"))
    return None


def _build_active_key_set(key_data: dict) -> set[tuple[str, str]]:
    active: set[tuple[str, str]] = set()
    for item in (key_data or {}).get("keys", []):
        if not isinstance(item, dict) or item.get("is_active") is not True:
            continue
        ks = item.get("key_string", "")
        if not ks or ks == "[GIẢI MÃ THẤT BẠI]" or is_encrypted(ks):
            continue
        prov = str(item.get("provider") or "").strip()
        raw_m = str(item.get("model") or "").strip()
        canon_m = resolve_model_alias(raw_m) if prov == "Google API" else raw_m
        if prov and canon_m:
            active.add((prov, canon_m))
    return active


def _render_update_tab() -> None:
    """Render GitHub auto-update & optional PAT configuration."""
    st.markdown("#### 🚀 Cập Nhật Phiên Bản Từ GitHub")
    local_ver = updater.get_local_version()
    local_sha = local_ver.get("commit_sha", "")
    short_sha = local_sha[:7] if local_sha else "Chưa đồng bộ"
    updated_at = local_ver.get("updated_at") or "—"
    commit_msg = local_ver.get("commit_message") or "—"

    c_info1, c_info2 = st.columns([2, 1])
    with c_info1:
        st.markdown(
            f"<div class='qc-kpi-card'>"
            f"<div class='qc-kpi-label'>PHIÊN BẢN HIỆN TẠI TRÊN MÁY</div>"
            f"<div style='display:flex;align-items:center;gap:10px;margin-top:4px;'>"
            f"<span class='qc-badge qc-badge-blue'>Commit: {html.escape(short_sha, quote=True)}</span>"
            f"<span class='qc-badge qc-badge-neutral'>Nhánh: {html.escape(str(updater.BRANCH), quote=True)}</span>"
            f"</div>"
            f"<div class='qc-kpi-sub' style='margin-top:8px;'>"
            f"<b>Ghi chú:</b> {html.escape(commit_msg, quote=True)}<br>"
            f"<b>Cập nhật lúc:</b> {html.escape(updated_at, quote=True)}"
            f"</div></div>",
            unsafe_allow_html=True,
        )
    with c_info2:
        st.info(
            "**Quy tắc an toàn khi cập nhật:**\n"
            "- Tự động giữ nguyên `api_key.json`, `drive_token.json`, `drive/`, `model_routing_config.json`, `token_usage.json`.\n"
            "- Thêm dữ liệu mới vào thư viện JSON, giữ nguyên mục cũ."
        )

    st.markdown("")
    col_chk, col_rst = st.columns([2, 1])
    with col_chk:
        if st.button("🔍 Kiểm tra phiên bản mới trên GitHub", type="primary", width="stretch", key="btn_check_upd_tab"):
            with st.spinner("Đang kết nối GitHub..."):
                st.session_state["upd_check_result"] = updater.check_for_updates()
    with col_rst:
        if st.button("🔁 Nạp lại ứng dụng", type="secondary", width="stretch", key="btn_restart_only_tab"):
            updater.trigger_restart()
            st.info("Đang khởi động lại hệ thống...")
            st.stop()

    chk = st.session_state.get("upd_check_result")
    if chk:
        source_code = chk.get("source") or ""
        source_label = _SOURCE_LABELS.get(source_code, source_code)
        if not chk.get("ok"):
            if chk.get("rate_limited"):
                st.warning(f"⏳ {chk.get('error')}")
            else:
                st.error(f"❌ {chk.get('error')}")
        else:
            if source_label:
                badge_cls = "qc-badge-amber" if source_code in ("github_atom", "git_ls_remote") else "qc-badge-neutral"
                st.markdown(
                    f"<span class='qc-badge {badge_cls}'>Nguồn kiểm tra: {html.escape(source_label, quote=True)}</span>",
                    unsafe_allow_html=True,
                )
            msg_display = chk.get("commit_message") or "—"
            if not chk.get("has_update"):
                st.success(
                    f"✅ Hệ thống đang ở phiên bản mới nhất (`{chk.get('remote_short_sha')}` — {msg_display})."
                )
            else:
                st.warning(
                    f"🆕 **Có phiên bản mới trên GitHub!**\n\n"
                    f"- **Commit mới:** `{chk.get('remote_short_sha')}` — {msg_display}\n"
                    f"- **Tác giả:** {chk.get('author') or '—'} | **Thời gian:** {chk.get('commit_date') or '—'}"
                )
                if st.button("⬇️ Tải & Cập nhật ngay", type="primary", width="stretch", key="btn_apply_upd_tab"):
                    status_box = st.empty()
                    res = updater.apply_update(
                        remote_info=chk,
                        progress_cb=lambda msg: status_box.info(f"⏳ {msg}"),
                    )
                    if res.get("ok"):
                        st.session_state.pop("upd_check_result", None)
                        deps_note = " | Đã cài đặt thư viện mới" if res.get("deps_installed") else ""
                        st.success(
                            f"✅ {res['message']} "
                            f"(Cập nhật {res['updated_files']} file mã nguồn, "
                            f"hợp nhất {res['merged_new_keys']} mục thư viện mới, "
                            f"giữ nguyên {res['skipped_protected']} file cấu hình máy{deps_note}). "
                            f"Đang khởi động lại..."
                        )
                        if res.get("deps_warning"):
                            st.warning(f"⚠️ {res['deps_warning']}")
                        updater.trigger_restart()
                        st.stop()
                    else:
                        st.error(f"❌ {res.get('message')}")

    st.divider()
    with st.expander("🔑 Cấu hình GitHub Token (Tùy chọn — Private Repo & Tăng hạn mức 5.000 lượt/giờ)", expanded=False):
        has_token = bool(updater.load_github_token())
        badge = (
            "<span class='qc-badge qc-badge-green'>🟢 Đã cấu hình Token cục bộ</span>"
            if has_token
            else "<span class='qc-badge qc-badge-neutral'>⚪ Chưa cấu hình (Dùng chế độ Public)</span>"
        )
        st.markdown(badge, unsafe_allow_html=True)
        st.caption(
            "Token giúp truy cập repository **Private** hoặc nâng hạn mức gọi GitHub API từ "
            "**60 lên 5.000 lượt/giờ** khi dùng chung IP văn phòng (tránh lỗi `HTTP 429`). "
            "Mỗi máy chỉ cần nhập 1 lần GitHub Personal Access Token (quyền `Contents: Read-only`). "
            "Token được lưu cục bộ tại `github_token.json` trên máy này."
        )
        with st.form("github_token_form"):
            tok_input = st.text_input(
                "GitHub Personal Access Token",
                type="password",
                placeholder="github_pat_... hoặc ghp_...",
            )
            c_save, c_del = st.columns([2, 1])
            with c_save:
                if st.form_submit_button("💾 Lưu Token", type="primary", width="stretch"):
                    if not tok_input.strip():
                        st.warning("Vui lòng nhập chuỗi Token trước khi lưu.")
                    else:
                        updater.save_github_token(tok_input.strip())
                        st.session_state.pop("upd_check_result", None)
                        st.success("✅ Đã lưu GitHub Token cục bộ!")
                        st.rerun()
            with c_del:
                if st.form_submit_button("🗑️ Xóa Token", type="secondary", width="stretch"):
                    updater.clear_github_token()
                    st.session_state.pop("upd_check_result", None)
                    st.info("Đã xóa GitHub Token.")
                    st.rerun()


def _clear_routing_draft_state() -> None:
    st.session_state.pop("_routing_draft", None)
    prefixes = ("rt_prim_p_", "rt_prim_m_", "rt_tl_", "rt_temp_", "rt_maxtok_", "rt_fb_add_p_", "rt_fb_add_m_")
    for k in list(st.session_state.keys()):
        if k.startswith(prefixes) or k in ("rt_enable_auto_fallback", "rt_allow_cross_provider", "rt_global_fb_order"):
            st.session_state.pop(k, None)


def _render_routing_tab(model_config: dict, key_data: dict) -> None:
    """Tab 3: Model Priority & Fallback Routing Configuration."""
    routing_path = _resolve_ui_routing_path()
    routing_cfg = load_routing_config(config_path=routing_path)
    providers_list = list(model_config.keys()) or ["Google API", "DeepSeek", "OpenAI"]
    active_key_set = _build_active_key_set(key_data)

    flash = st.session_state.pop("_routing_flash_notice", None)
    if flash:
        st.success(flash)
        st.toast(flash)

    st.markdown("#### 🧭 Cấu Hình Ưu Tiên & Dự Phòng Mô Hình AI (Thiết bị cục bộ)")
    st.caption(
        "Cấu hình được lưu riêng trên từng máy (`model_routing_config.json`), không đồng bộ lên Git. "
        "Khi mô hình chính gặp lỗi 429 / quá tải, hệ thống tự động chuyển sang chuỗi dự phòng theo thứ tự."
    )

    # ── 1. Preset 1-click buttons ──
    cur_preset = routing_cfg.get("preset", "balanced")
    p_cols = st.columns(len(PRESET_NAMES))
    for i, p_name in enumerate(PRESET_NAMES):
        p_meta = PRESETS.get(p_name, {})
        p_label = p_meta.get("label", p_name)
        is_active = (cur_preset == p_name)
        btn_txt = f"{'✅ ' if is_active else ''}{p_label}"
        with p_cols[i]:
            if st.button(
                btn_txt,
                key=f"btn_preset_{p_name}",
                type="primary" if is_active else "secondary",
                width="stretch",
                help=p_meta.get("description", ""),
            ):
                apply_preset(p_name, preserve_limits_and_flags=True, config_path=routing_path)
                _clear_routing_draft_state()
                st.session_state["_routing_flash_notice"] = f"✅ Đã áp dụng cấu hình ưu tiên: {p_label}"
                st.rerun()

    st.caption(f"Chế độ hiện tại: **{PRESETS.get(cur_preset, {}).get('label', cur_preset)}** — {PRESETS.get(cur_preset, {}).get('description', '')}")

    # Working draft in session_state
    if "_routing_draft" not in st.session_state or not isinstance(st.session_state["_routing_draft"], dict):
        st.session_state["_routing_draft"] = copy.deepcopy(routing_cfg)
    draft = st.session_state["_routing_draft"]

    # ── 2. Global Toggles & Cross-Provider Order ──
    with st.container(border=True):
        c_g1, c_g2 = st.columns(2)
        with c_g1:
            auto_fb = st.checkbox(
                "🔄 Tự động chuyển mô hình dự phòng khi gặp lỗi / 429",
                value=bool(draft.get("enable_auto_fallback", True)),
                key="rt_enable_auto_fallback",
            )
            draft["enable_auto_fallback"] = auto_fb
        with c_g2:
            cross_fb = st.checkbox(
                "🌐 Cho phép dự phòng chéo nhà cung cấp (Google / DeepSeek / OpenAI)",
                value=bool(draft.get("allow_cross_provider_fallback", False)),
                key="rt_allow_cross_provider",
                help="Khi bật, nếu toàn bộ mô hình của nhà cung cấp chính lỗi, hệ thống sẽ thử tiếp nhà cung cấp có API Key đang bật.",
            )
            draft["allow_cross_provider_fallback"] = cross_fb

        cur_order = [p for p in (draft.get("global_fallback_order") or providers_list) if p in providers_list]
        for p in providers_list:
            if p not in cur_order:
                cur_order.append(p)
        new_order = st.multiselect(
            "Thứ tự ưu tiên nhà cung cấp khi dự phòng chéo:",
            options=providers_list,
            default=cur_order,
            key="rt_global_fb_order",
        )
        for p in providers_list:
            if p not in new_order:
                new_order.append(p)
        draft["global_fallback_order"] = new_order

    st.markdown("")

    # ── 3. 4 Tier Configuration Cards ──
    tiers_dict = draft.setdefault("tiers", {})
    for tier_key in TIER_ORDER:
        t_meta = TIER_LABELS.get(tier_key, {})
        t_cfg = tiers_dict.setdefault(tier_key, copy.deepcopy(PRESETS["balanced"]["tiers"][tier_key]))
        prim = t_cfg.setdefault("primary", {"provider": providers_list[0], "model": ""})
        fallbacks = t_cfg.setdefault("fallbacks", [])

        with st.container(border=True):
            st.markdown(f"**{t_meta.get('label', tier_key)}**")
            st.caption(t_meta.get("description", ""))

            # Primary selector + live key badge
            c_p1, c_p2, c_p3 = st.columns([1.4, 2.0, 1.0])
            with c_p1:
                cur_prim_p = prim.get("provider") if prim.get("provider") in providers_list else providers_list[0]
                sel_prim_p = st.selectbox(
                    "Nhà cung cấp chính",
                    options=providers_list,
                    index=providers_list.index(cur_prim_p),
                    key=f"rt_prim_p_{tier_key}",
                )
            with c_p2:
                avail_m = model_config.get(sel_prim_p, []) or ["(Chưa có mô hình)"]
                cur_prim_m = prim.get("model", "")
                if cur_prim_m not in avail_m:
                    cur_prim_m = avail_m[0]
                if f"rt_prim_m_{tier_key}" in st.session_state and st.session_state[f"rt_prim_m_{tier_key}"] not in avail_m:
                    st.session_state[f"rt_prim_m_{tier_key}"] = cur_prim_m
                sel_prim_m = st.selectbox(
                    "Mô hình chính",
                    options=avail_m,
                    index=avail_m.index(cur_prim_m),
                    key=f"rt_prim_m_{tier_key}",
                )
            prim["provider"] = sel_prim_p
            prim["model"] = sel_prim_m

            canon_prim_m = resolve_model_alias(sel_prim_m) if sel_prim_p == "Google API" else sel_prim_m
            has_prim_key = (sel_prim_p, canon_prim_m) in active_key_set
            with c_p3:
                st.markdown("")
                badge_html = (
                    "<span class='qc-badge qc-badge-green'>🟢 Có key</span>"
                    if has_prim_key
                    else "<span class='qc-badge qc-badge-amber'>⚠️ Thiếu key</span>"
                )
                st.markdown(badge_html, unsafe_allow_html=True)

            # Ordered Fallback List
            st.markdown("**Chuỗi dự phòng (theo thứ tự ưu tiên):**")
            if not fallbacks:
                st.caption("Chưa có mô hình dự phòng trong tầng này.")
            else:
                for fb_idx, fb_item in enumerate(fallbacks):
                    fb_p = fb_item.get("provider", "")
                    fb_m = fb_item.get("model", "")
                    canon_fb_m = resolve_model_alias(fb_m) if fb_p == "Google API" else fb_m
                    fb_has_key = (fb_p, canon_fb_m) in active_key_set
                    fb_badge = (
                        "<span class='qc-badge qc-badge-green'>🟢 Có key</span>"
                        if fb_has_key
                        else "<span class='qc-badge qc-badge-amber'>⚠️ Thiếu key</span>"
                    )
                    fc1, fc2, fc3, fc4, fc5 = st.columns([2.6, 1.0, 0.5, 0.5, 0.5])
                    with fc1:
                        esc_p = html.escape(str(fb_p), quote=True)
                        esc_m = html.escape(str(fb_m), quote=True)
                        st.markdown(
                            f"<div style='padding:6px 0;font-size:13.5px;'>"
                            f"<b>#{fb_idx + 1}</b> · {esc_p} — <code>{esc_m}</code></div>",
                            unsafe_allow_html=True,
                        )
                    with fc2:
                        st.markdown(fb_badge, unsafe_allow_html=True)
                    with fc3:
                        if st.button("⬆️", key=f"rt_up_{tier_key}_{fb_idx}", disabled=(fb_idx == 0), help="Đẩy lên"):
                            fallbacks[fb_idx - 1], fallbacks[fb_idx] = fallbacks[fb_idx], fallbacks[fb_idx - 1]
                            st.rerun()
                    with fc4:
                        if st.button("⬇️", key=f"rt_dn_{tier_key}_{fb_idx}", disabled=(fb_idx >= len(fallbacks) - 1), help="Đẩy xuống"):
                            fallbacks[fb_idx + 1], fallbacks[fb_idx] = fallbacks[fb_idx], fallbacks[fb_idx + 1]
                            st.rerun()
                    with fc5:
                        if st.button("🗑️", key=f"rt_rm_{tier_key}_{fb_idx}", help="Xóa khỏi chuỗi dự phòng"):
                            fallbacks.pop(fb_idx)
                            st.rerun()

            # Add fallback control
            fa1, fa2, fa3 = st.columns([1.3, 2.0, 1.0])
            with fa1:
                add_fb_p = st.selectbox(
                    "Thêm nhà cung cấp dự phòng",
                    options=providers_list,
                    key=f"rt_fb_add_p_{tier_key}",
                    label_visibility="collapsed",
                )
            existing_pairs = {(sel_prim_p, sel_prim_m)} | {(x.get("provider"), x.get("model")) for x in fallbacks}
            cand_models = [m for m in model_config.get(add_fb_p, []) if (add_fb_p, m) not in existing_pairs]
            _add_fb_opts = cand_models if cand_models else ["(Đã chọn hết)"]
            if f"rt_fb_add_m_{tier_key}" in st.session_state and st.session_state[f"rt_fb_add_m_{tier_key}"] not in _add_fb_opts:
                st.session_state[f"rt_fb_add_m_{tier_key}"] = _add_fb_opts[0]
            with fa2:
                add_fb_m = st.selectbox(
                    "Thêm mô hình dự phòng",
                    options=_add_fb_opts,
                    key=f"rt_fb_add_m_{tier_key}",
                    label_visibility="collapsed",
                )
            with fa3:
                if st.button(
                    "➕ Thêm",
                    key=f"rt_fb_add_btn_{tier_key}",
                    width="stretch",
                    disabled=(not cand_models),
                ):
                    fallbacks.append({"provider": add_fb_p, "model": add_fb_m})
                    st.rerun()

            # Advanced parameters expander
            with st.expander("⚙️ Tham số nâng cao (Thinking / Temperature / Max Tokens)", expanded=False):
                ap1, ap2, ap3 = st.columns(3)
                tl_options = ["(Tắt / Mặc định)"] + list(SUPPORTED_THINKING_LEVELS)
                cur_tl = t_cfg.get("thinking_level")
                tl_val = cur_tl if cur_tl in SUPPORTED_THINKING_LEVELS else "(Tắt / Mặc định)"
                with ap1:
                    sel_tl = st.selectbox(
                        "Mức suy luận (Thinking Level)",
                        options=tl_options,
                        index=tl_options.index(tl_val),
                        key=f"rt_tl_{tier_key}",
                    )
                    t_cfg["thinking_level"] = None if sel_tl == "(Tắt / Mặc định)" else sel_tl
                with ap2:
                    t_cfg["temperature"] = st.number_input(
                        "Temperature",
                        min_value=0.0,
                        max_value=2.0,
                        value=float(t_cfg.get("temperature", 0.0)),
                        step=0.1,
                        key=f"rt_temp_{tier_key}",
                    )
                with ap3:
                    t_cfg["max_output_tokens"] = int(
                        st.number_input(
                            "Max Output Tokens",
                            min_value=256,
                            max_value=65536,
                            value=int(t_cfg.get("max_output_tokens", 8192)),
                            step=512,
                            key=f"rt_maxtok_{tier_key}",
                        )
                    )

    # ── 4. Save & Reset Buttons ──
    c_save, c_rst = st.columns([2, 1])
    with c_save:
        if st.button("💾 Lưu cấu hình ưu tiên", type="primary", width="stretch", key="btn_save_routing_cfg"):
            latest_persisted = load_routing_config(config_path=routing_path)
            draft_to_save = copy.deepcopy(draft)
            draft_to_save["monthly_token_limits"] = dict(
                latest_persisted.get("monthly_token_limits") or {}
            )
            saved_cfg = save_routing_config(draft_to_save, config_path=routing_path)
            _clear_routing_draft_state()
            saved_lbl = PRESETS.get(saved_cfg.get("preset", ""), {}).get("label", saved_cfg.get("preset", ""))
            st.session_state["_routing_flash_notice"] = f"✅ Đã lưu cấu hình ưu tiên & dự phòng ({saved_lbl})!"
            st.rerun()
    with c_rst:
        if st.button("↩️ Khôi phục mặc định", type="secondary", width="stretch", key="btn_reset_routing_cfg"):
            reset_routing_config(config_path=routing_path)
            _clear_routing_draft_state()
            st.session_state["_routing_flash_notice"] = "↩️ Đã khôi phục cấu hình mặc định (Cân bằng)!"
            st.rerun()


def _render_token_tab(model_config: dict) -> None:
    """Tab 4: Per-Model Token & Cost Telemetry Dashboard + Visual Monthly Alerts."""
    usage_path = _resolve_ui_usage_path()
    routing_path = _resolve_ui_routing_path()

    flash = st.session_state.pop("_token_flash_notice", None)
    if flash:
        st.success(flash)
        st.toast(flash)

    st.markdown("#### 📊 Thống Kê Token & Chi Phí Sử Dụng AI")

    # ── 1. Period Filter ──
    period_labels = [lbl for lbl, _ in _PERIOD_OPTIONS]
    label_to_code = dict(_PERIOD_OPTIONS)
    selected_period_label = st.radio(
        "Khoảng thời gian thống kê:",
        options=period_labels,
        horizontal=True,
        index=len(period_labels) - 1,
        key="tok_period_filter",
    )
    period_code = label_to_code.get(selected_period_label, "all")

    summary = get_usage_summary(period=period_code, usage_file=usage_path)
    totals = summary.get("totals", {})
    by_model = summary.get("by_model", {})
    daily = summary.get("daily", {})
    by_tier = summary.get("by_tier", {})
    recent_events = summary.get("recent_events", [])

    # ── 2. 4 KPI Cards ──
    k1, k2, k3, k4 = st.columns(4)
    k1.markdown(
        render_kpi_card(
            "Tổng Token",
            f"{int(totals.get('total_tokens', 0)):,}",
            f"Input: {int(totals.get('input_tokens', 0)):,} · Output: {int(totals.get('output_tokens', 0)):,}",
        ),
        unsafe_allow_html=True,
    )
    k2.markdown(
        render_kpi_card(
            "Token Đã Cache & % Tiết kiệm",
            f"{int(totals.get('cached_input_tokens', 0)):,}",
            f"Tỷ lệ cache hit: {float(totals.get('cache_hit_pct', 0.0)):.1f}%",
        ),
        unsafe_allow_html=True,
    )
    k3.markdown(
        render_kpi_card(
            "Số Lượt Gọi & Fallback",
            f"{int(totals.get('requests', 0)):,}",
            f"Lượt chuyển dự phòng: {int(totals.get('fallback_hits', 0)):,}",
        ),
        unsafe_allow_html=True,
    )
    k4.markdown(
        render_kpi_card(
            "Chi phí Ước tính ~USD",
            f"${float(totals.get('estimated_cost_usd', 0.0)):.4f}",
            "Tham khảo theo bảng giá hiện hành",
        ),
        unsafe_allow_html=True,
    )

    st.markdown("")

    # ── 3. Monthly Token Alert Thresholds (Visual-Only) ──
    routing_cfg = load_routing_config(config_path=routing_path)
    monthly_limits = dict(routing_cfg.get("monthly_token_limits") or {})
    alerts = evaluate_monthly_token_alerts(monthly_limits, usage_file=usage_path)

    with st.container(border=True):
        st.markdown("**🎯 Ngưỡng Cảnh Báo Token Tháng (Chỉ hiển thị trực quan)**")
        st.caption(
            "ℹ️ Các ngưỡng cảnh báo tháng (`<80%` OK, `80–99%` Cảnh báo, `≥100%` Vượt ngưỡng) "
            "chỉ dùng để theo dõi trực quan và **không bao giờ chặn hoặc gián đoạn** bất kỳ lệnh gọi AI nào."
        )
        if alerts:
            for m_name, a_info in alerts.items():
                used_tok = int(a_info.get("used_tokens", 0))
                lim_tok = int(a_info.get("limit_tokens", 1))
                pct = float(a_info.get("usage_pct", 0.0))
                status = a_info.get("status", "ok")
                if status == "exceeded":
                    badge_cls = "qc-budget-exceeded"
                    badge_txt = f"🔴 Vượt ngưỡng ({pct:.1f}%)"
                elif status == "warning":
                    badge_cls = "qc-budget-warning"
                    badge_txt = f"🟡 Cảnh báo ({pct:.1f}%)"
                else:
                    badge_cls = "qc-budget-ok"
                    badge_txt = f"🟢 OK ({pct:.1f}%)"

                ac1, ac2 = st.columns([3, 1.2])
                with ac1:
                    st.caption(f"**{m_name}**: {used_tok:,} / {lim_tok:,} token tháng này")
                    st.progress(min(1.0, max(0.0, pct / 100.0)))
                with ac2:
                    st.markdown(
                        f"<div style='padding-top:14px;text-align:right;'>"
                        f"<span class='qc-badge {badge_cls}'>{html.escape(badge_txt, quote=True)}</span>"
                        f"</div>",
                        unsafe_allow_html=True,
                    )
        else:
            st.caption("Chưa thiết lập hạn mức cảnh báo tháng cho mô hình nào.")

        with st.expander("✏️ Thiết lập hạn mức cảnh báo tháng theo mô hình", expanded=False):
            all_known_models: list[str] = []
            for m_list in model_config.values():
                if isinstance(m_list, list):
                    for m in m_list:
                        if m not in all_known_models:
                            all_known_models.append(m)
            for m in list(by_model.keys()) + list(monthly_limits.keys()):
                if m not in all_known_models:
                    all_known_models.append(m)

            if all_known_models:
                lc1, lc2, lc3 = st.columns([2, 1.5, 1])
                with lc1:
                    lim_model = st.selectbox(
                        "Chọn mô hình",
                        options=all_known_models,
                        key="tok_limit_model_sel",
                    )
                if st.session_state.get("_tok_prev_lim_model") != lim_model:
                    st.session_state["_tok_prev_lim_model"] = lim_model
                    st.session_state["tok_limit_val_inp"] = int(monthly_limits.get(lim_model, 0) or 0)
                elif "tok_limit_val_inp" not in st.session_state:
                    st.session_state["tok_limit_val_inp"] = int(monthly_limits.get(lim_model, 0) or 0)
                with lc2:
                    lim_val = int(
                        st.number_input(
                            "Hạn mức token / tháng (0 = bỏ giới hạn)",
                            min_value=0,
                            max_value=1_000_000_000,
                            step=100_000,
                            key="tok_limit_val_inp",
                        )
                    )
                with lc3:
                    st.markdown("")
                    if st.button("💾 Lưu hạn mức", key="btn_save_tok_limit", type="primary", width="stretch"):
                        updated_cfg = copy.deepcopy(routing_cfg)
                        new_limits = dict(updated_cfg.get("monthly_token_limits") or {})
                        if lim_val <= 0:
                            new_limits.pop(lim_model, None)
                        else:
                            new_limits[lim_model] = lim_val
                        updated_cfg["monthly_token_limits"] = new_limits
                        save_routing_config(updated_cfg, config_path=routing_path)
                        if isinstance(st.session_state.get("_routing_draft"), dict):
                            st.session_state["_routing_draft"]["monthly_token_limits"] = dict(new_limits)
                        st.session_state["_token_flash_notice"] = f"✅ Đã cập nhật hạn mức cảnh báo cho `{lim_model}`."
                        st.rerun()

    st.markdown("")

    # ── 4. Per-Model Table ──
    st.markdown("##### 🤖 Chi Tiết Theo Mô Hình")
    if by_model:
        model_rows = []
        for m_name, stats in sorted(
            by_model.items(),
            key=lambda it: (-int(it[1].get("total_tokens", 0)), it[0]),
        ):
            model_rows.append({
                "Mô hình": m_name,
                "Nhà cung cấp": stats.get("provider", ""),
                "Lượt gọi": int(stats.get("requests", 0)),
                "Fallback": int(stats.get("fallback_hits", 0)),
                "Input": int(stats.get("input_tokens", 0)),
                "Cached": int(stats.get("cached_input_tokens", 0)),
                "Output": int(stats.get("output_tokens", 0)),
                "Thinking": int(stats.get("thinking_tokens", 0)),
                "Tổng Token": int(stats.get("total_tokens", 0)),
                "Chi phí (~USD)": round(float(stats.get("estimated_cost_usd", 0.0)), 5),
            })
        df_models = pd.DataFrame(model_rows)
        st.dataframe(df_models, width="stretch", hide_index=True)

        # ── 5. Bar Charts (Guarded for empty DataFrames) ──
        ch1, ch2 = st.columns(2)
        with ch1:
            st.markdown("**📊 Tổng Token Theo Mô Hình**")
            chart_model_df = df_models[["Mô hình", "Tổng Token"]].set_index("Mô hình")
            if not chart_model_df.empty:
                st.bar_chart(chart_model_df, width="stretch")
        with ch2:
            st.markdown("**📅 Tổng Token Theo Ngày**")
            daily_rows = []
            for d_str in sorted(daily.keys()):
                day_total = sum(int(v.get("total_tokens", 0)) for v in (daily[d_str] or {}).values() if isinstance(v, dict))
                daily_rows.append({"Ngày": d_str, "Tổng Token": day_total})
            chart_daily_df = pd.DataFrame(daily_rows)
            if not chart_daily_df.empty:
                st.bar_chart(chart_daily_df.set_index("Ngày"), width="stretch")
            else:
                st.caption("Chưa có dữ liệu theo ngày trong khoảng thời gian đã chọn.")
    else:
        st.info("📭 Chưa có dữ liệu sử dụng token trong khoảng thời gian này.")

    # ── 6. Tier QC Breakdown & Recent Events ──
    with st.expander("🧩 Phân Bổ Theo Tầng Tác Vụ QC (By Tier)", expanded=False):
        tier_rows = []
        for t_name, t_models in by_tier.items():
            if not isinstance(t_models, dict):
                continue
            for m_name, stats in t_models.items():
                if not isinstance(stats, dict):
                    continue
                tier_rows.append({
                    "Tầng tác vụ": TIER_LABELS.get(t_name, {}).get("short_label", t_name),
                    "Mô hình": m_name,
                    "Lượt gọi": int(stats.get("requests", 0)),
                    "Fallback": int(stats.get("fallback_hits", 0)),
                    "Tổng Token": int(stats.get("total_tokens", 0)),
                    "Chi phí (~USD)": round(float(stats.get("estimated_cost_usd", 0.0)), 5),
                })
        if tier_rows:
            st.dataframe(pd.DataFrame(tier_rows), width="stretch", hide_index=True)
        else:
            st.caption("Chưa có dữ liệu phân bổ theo tầng tác vụ.")

    with st.expander("📜 Nhật Ký Gọi AI Gần Đây (100 lượt gần nhất)", expanded=False):
        if recent_events:
            ev_rows = []
            for ev in reversed(recent_events):
                ev_rows.append({
                    "Thời gian": ev.get("timestamp", ""),
                    "Nhà cung cấp": ev.get("provider", ""),
                    "Yêu cầu": ev.get("requested_model", ""),
                    "Thực tế": ev.get("actual_model", ""),
                    "Fallback": "Có" if ev.get("is_fallback") else "Không",
                    "Tầng": ev.get("task_tier", ""),
                    "Tổng Token": int(ev.get("total_tokens", 0)),
                    "Chi phí (~USD)": round(float(ev.get("estimated_cost_usd", 0.0)), 5),
                    "Độ trễ (ms)": int(ev.get("latency_ms", 0)),
                })
            st.dataframe(pd.DataFrame(ev_rows), width="stretch", hide_index=True)
        else:
            st.caption("Chưa có nhật ký lượt gọi nào.")

    # ── 7. CSV Export & 2-Step Reset ──
    st.divider()
    c_csv, c_rst = st.columns(2)
    with c_csv:
        csv_text = export_usage_csv(period=period_code, usage_file=usage_path)
        st.download_button(
            label="⬇️ Tải CSV",
            data=csv_text.encode("utf-8"),
            file_name=f"token_usage_{period_code}.csv",
            mime="text/csv",
            width="stretch",
            key="btn_dl_token_csv",
        )
    with c_rst:
        if st.button("🗑️ Đặt lại thống kê", key="btn_req_reset_tokens", width="stretch"):
            st.session_state["token_confirm_reset"] = True
            st.rerun()

    if st.session_state.get("token_confirm_reset", False):
        st.warning("⚠️ Bạn có chắc chắn muốn xóa toàn bộ lịch sử thống kê token trên thiết bị này?")
        c_yes, c_no = st.columns(2)
        with c_yes:
            if st.button("✅ Xác nhận đặt lại", key="btn_confirm_reset_tokens_yes", type="primary", width="stretch"):
                reset_usage_stats(usage_file=usage_path)
                st.session_state["token_confirm_reset"] = False
                st.session_state["_token_flash_notice"] = "🗑️ Đã đặt lại toàn bộ thống kê token!"
                st.rerun()
        with c_no:
            if st.button("❌ Hủy", key="btn_confirm_reset_tokens_no", width="stretch"):
                st.session_state["token_confirm_reset"] = False
                st.rerun()


def _render_manager() -> None:
    f = key_manager._get_fernet()
    model_config = load_model_config()
    key_data = load_api_keys()
    keys_list = key_data.get("keys", [])
    active_count = sum(1 for k in keys_list if k.get("is_active"))
    total_models = sum(len(v) for v in model_config.values() if isinstance(v, list))
    local_ver = updater.get_local_version()
    short_sha = (local_ver.get("commit_sha") or "")[:7] or "Local"
    providers_list = list(model_config.keys()) or ["Google API", "DeepSeek", "OpenAI"]

    # ── Header ──
    st.markdown(
        "<h2 style='color:#0071e3;margin-bottom:4px;'>🔑 Quản Lý API Keys & Cấu Hình</h2>",
        unsafe_allow_html=True,
    )
    st.markdown(
        "<span class='qc-badge qc-badge-green'>🔒 Mã hóa AES-256 trên đĩa</span>&nbsp;"
        "<span class='qc-badge qc-badge-blue'>⚡ Truy cập trực tiếp</span>",
        unsafe_allow_html=True,
    )
    st.markdown("")

    # ── KPI Summary Strip ──
    k1, k2, k3, k4 = st.columns(4)
    k1.markdown(render_kpi_card("Tổng API Keys", str(len(keys_list)), "Đã lưu trên máy"), unsafe_allow_html=True)
    k2.markdown(render_kpi_card("Keys Đang Bật", str(active_count), "Sẵn sàng gọi AI"), unsafe_allow_html=True)
    k3.markdown(render_kpi_card("Mô Hình AI", str(total_models), f"{len(model_config)} nhà cung cấp"), unsafe_allow_html=True)
    k4.markdown(render_kpi_card("Phiên Bản GitHub", short_sha, f"Nhánh {updater.BRANCH}"), unsafe_allow_html=True)

    st.markdown("")
    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        "⚙️ Quản lý API Keys",
        "🤖 Danh sách Mô hình",
        "🧭 Ưu tiên & Dự phòng",
        "📊 Thống kê Token",
        "🔄 Cập nhật & Hệ thống",
    ])

    # ══════════════════════════════════════════
    # TAB 1 — API KEYS
    # ══════════════════════════════════════════
    with tab1:
        with st.expander("➕ Thêm API Key mới", expanded=not bool(keys_list)):
            provider = st.selectbox(
                "Nhà cung cấp (Provider)*",
                providers_list,
                key="add_key_provider",
            )
            if provider == "DeepSeek":
                st.info(
                    "💡 **Hướng dẫn DeepSeek API:** Tạo khóa API tại `platform.deepseek.com` "
                    "(tương thích OpenAI SDK tại `https://api.deepseek.com`). "
                    "Chọn đúng mô hình hỗ trợ Vision khi xử lý ảnh/PDF scan."
                )
            with st.form("add_key_form"):
                col1, col2 = st.columns(2)
                with col1:
                    owner = st.text_input("Người sở hữu / Định danh*", placeholder="Ví dụ: QC_NhanVien_A")
                    key_string = st.text_input("Chuỗi API Key*", type="password", placeholder="Nhập chuỗi key...")
                with col2:
                    avail_mdl = model_config.get(provider, [])
                    model = st.selectbox("Mô hình*", avail_mdl if avail_mdl else ["(Chưa có mô hình)"], key="add_key_model")
                    is_active = st.checkbox("Kích hoạt ngay", value=True)

                if st.form_submit_button("💾 Lưu API Key", type="primary"):
                    if not owner.strip() or not key_string.strip() or not model or model == "(Chưa có mô hình)":
                        st.error("❌ Vui lòng điền đầy đủ các trường bắt buộc!")
                    else:
                        new_key = {
                            "id": str(uuid.uuid4()),
                            "provider": provider,
                            "model": model,
                            "owner": owner.strip(),
                            "key_string": key_string.strip(),
                            "is_active": is_active,
                        }
                        key_data.setdefault("keys", []).append(new_key)
                        save_api_keys(key_data, fernet=f)
                        st.success("✅ Đã thêm và mã hóa API Key thành công!")
                        st.rerun()

        st.markdown("#### Danh sách API Key hiện tại")
        if not keys_list:
            st.markdown(
                "<div class='qc-empty-state'>"
                "<b>Chưa có API Key nào được cấu hình</b><br>"
                "<span style='font-size:13px;'>Hãy mở mục '➕ Thêm API Key mới' ở trên để thêm khóa Google, DeepSeek hoặc OpenAI.</span>"
                "</div>",
                unsafe_allow_html=True,
            )
        else:
            for idx, item in enumerate(keys_list):
                status_icon = "🟢" if item.get("is_active") else "🔴"
                status_text = "Đang bật" if item.get("is_active") else "Đang tắt"
                label = f"{status_icon} {item.get('provider', '')} — {item.get('model', '')} | {item.get('owner', '')} ({status_text})"
                with st.expander(label):
                    with st.form(f"edit_key_{item['id']}"):
                        c1, c2 = st.columns(2)
                        with c1:
                            edit_owner = st.text_input("Sở hữu", value=item.get("owner", ""), key=f"eo_{item['id']}")
                            edit_key = st.text_input(
                                "Chuỗi Key (để trống = giữ nguyên)",
                                type="password",
                                key=f"ek_{item['id']}",
                            )
                        with c2:
                            edit_active = st.checkbox("Kích hoạt", value=bool(item.get("is_active")), key=f"ea_{item['id']}")
                            prov_name = item.get("provider", "")
                            prov_cls = (
                                "qc-badge-blue" if prov_name == "Google API"
                                else ("qc-badge-neutral" if prov_name == "DeepSeek" else "qc-badge-amber")
                            )
                            st.markdown(
                                f"<span class='qc-badge {prov_cls}'>{html.escape(prov_name, quote=True)}</span>&nbsp;"
                                f"<span class='qc-badge qc-badge-green'>🔒 AES-256</span>",
                                unsafe_allow_html=True,
                            )

                        b1, b2 = st.columns([1, 1])
                        with b1:
                            if st.form_submit_button("💾 Cập nhật", type="primary"):
                                item["owner"] = edit_owner.strip()
                                item["is_active"] = edit_active
                                if edit_key.strip():
                                    item["key_string"] = edit_key.strip()
                                save_api_keys(key_data, fernet=f)
                                st.success("✅ Đã cập nhật!")
                                st.rerun()
                        with b2:
                            if st.form_submit_button("🗑️ Xóa Key này", type="secondary"):
                                keys_list.pop(idx)
                                save_api_keys(key_data, fernet=f)
                                st.warning("Đã xóa!")
                                st.rerun()

    # ══════════════════════════════════════════
    # TAB 2 — MODELS
    # ══════════════════════════════════════════
    with tab2:
        st.markdown("#### Cấu hình danh sách Mô hình (Model)")
        c_prov, c_mod = st.columns(2)
        with c_prov:
            prov_sel = st.selectbox("Chọn Provider:", providers_list, key="prov_sel")
        with c_mod:
            new_model = st.text_input(
                f"Tên mô hình mới cho {prov_sel}:",
                placeholder="Nhập mã mô hình từ nhà cung cấp...",
                key="add_new_model_name",
            )
            if st.button("➕ Thêm Mô Hình", type="primary", key="btn_add_model"):
                if new_model.strip():
                    if new_model.strip() not in model_config.get(prov_sel, []):
                        model_config.setdefault(prov_sel, []).append(new_model.strip())
                        save_model_config(model_config)
                        st.success(f"Đã thêm {new_model} vào {prov_sel}!")
                        st.rerun()
                    else:
                        st.warning("Mô hình này đã tồn tại!")

        st.markdown(f"**Các mô hình hiện tại của {prov_sel}:**")
        for m in model_config.get(prov_sel, []):
            col_t, col_b = st.columns([4, 1])
            col_t.code(m)
            if col_b.button("🗑️ Xóa", key=f"del_model_{prov_sel}_{m}", type="secondary"):
                model_config[prov_sel].remove(m)
                save_model_config(model_config)
                st.rerun()

    # ══════════════════════════════════════════
    # TAB 3 — PRIORITY & FALLBACK ROUTING
    # ══════════════════════════════════════════
    with tab3:
        _render_routing_tab(model_config, key_data)

    # ══════════════════════════════════════════
    # TAB 4 — TOKEN TELEMETRY & BUDGET ALERTS
    # ══════════════════════════════════════════
    with tab4:
        _render_token_tab(model_config)

    # ══════════════════════════════════════════
    # TAB 5 — GITHUB UPDATE & SYSTEM
    # ══════════════════════════════════════════
    with tab5:
        _render_update_tab()


# ══════════════════════════════════════════════════════════════════════
#  MAIN ENTRY POINT
# ══════════════════════════════════════════════════════════════════════

def render_api_key_manager() -> None:
    _render_manager()
