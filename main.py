import html
import importlib
import os
import sys
import streamlit as st


def _reload_stale_app_modules() -> None:
    """Reload already-imported core/ui modules when Streamlit hot-reloads main.py after disk updates."""
    ordered = (
        "core.version",
        "core.storage",
        "core.crypto_utils",
        "core.key_manager",
        "core.model_routing",
        "core.token_tracker",
        "core.ai_runtime_status",
        "core.ai_handler",
        "core.updater",
        "core.ui_theme",
    )
    for mod_name in ordered:
        mod = sys.modules.get(mod_name)
        if mod is not None:
            importlib.reload(mod)
    for mod_name in list(sys.modules):
        if mod_name.startswith("ui_modules.") and sys.modules.get(mod_name) is not None:
            importlib.reload(sys.modules[mod_name])


# NHẬP KHẨU GIAO DIỆN & THEME (tự nạp lại module cũ nếu Streamlit hot-reload sau cập nhật)
try:
    from core.ai_runtime_status import get_runtime_snapshot
    from core.ui_theme import (
        inject_theme,
        render_realtime_ai_monitor_html,
        render_update_reload_html,
    )
    from core import updater
    from core.version import APP_VERSION
    from ui_modules import (
        ui_ho_so,
        ui_thu_vien,
        ui_chi_tieu,
        ui_api_key,
        ui_tcnl,
        ui_sop_library,
        ui_tro_ly,
        ui_phong_cach,
        ui_reagent,
        ui_quan_ly_ho_so,
    )
except ImportError:
    _reload_stale_app_modules()
    from core.ai_runtime_status import get_runtime_snapshot
    from core.ui_theme import (
        inject_theme,
        render_realtime_ai_monitor_html,
        render_update_reload_html,
    )
    from core import updater
    from core.version import APP_VERSION
    from ui_modules import (
        ui_ho_so,
        ui_thu_vien,
        ui_chi_tieu,
        ui_api_key,
        ui_tcnl,
        ui_sop_library,
        ui_tro_ly,
        ui_phong_cach,
        ui_reagent,
        ui_quan_ly_ho_so,
    )

# Cấu hình chung cho toàn bộ app
st.set_page_config(page_title="QC AI CPC1HN", layout="wide", page_icon="logo.ico")

# Áp dụng Design System & Motion Tokens dùng chung
inject_theme()


def _reconcile_sidebar_update_info(sb_upd: dict | None, nb_upd: dict | None) -> dict | None:
    """Keep sidebar_upd_info synchronized with non-blocking update status without duplicate cards."""
    if not isinstance(nb_upd, dict):
        return sb_upd
    if sb_upd is None:
        if nb_upd.get("ok") and nb_upd.get("has_update"):
            st.session_state["sidebar_upd_info"] = nb_upd
            return nb_upd
        return None
    if sb_upd.get("ok") and nb_upd.get("ok"):
        nb_sha = str(nb_upd.get("remote_sha") or "").strip()
        sb_sha = str(sb_upd.get("remote_sha") or "").strip()
        if (nb_upd.get("has_update") and nb_sha and nb_sha != sb_sha) or (
            sb_upd.get("has_update") and not nb_upd.get("has_update")
        ):
            st.session_state["sidebar_upd_info"] = nb_upd
            return nb_upd
    return sb_upd


@st.fragment(run_every="2s")
def _render_sidebar_ai_monitor() -> None:
    """Compact realtime AI execution monitor in the sidebar."""
    snap = get_runtime_snapshot()
    st.markdown(render_realtime_ai_monitor_html(snap, compact=True), unsafe_allow_html=True)
    recent_calls = snap.get("recent_session_calls") or []
    with st.expander(f"📋 Nhật ký AI phiên ({min(len(recent_calls), 10)}/10)", expanded=False):
        if not recent_calls:
            st.caption("Chưa có lượt gọi AI nào hoàn tất trong phiên này.")
        else:
            rows_html: list[str] = []
            for rec in recent_calls[:10]:
                status = str(rec.get("status") or "success").lower()
                icon = "✅" if status == "success" else ("❌" if status == "error" else "⏹️")
                prov = html.escape(str(rec.get("provider") or ""), quote=True)
                model = html.escape(str(rec.get("actual_model") or rec.get("requested_model") or ""), quote=True)
                task_lbl = html.escape(str(rec.get("task_label") or rec.get("task_tier") or "AI"), quote=True)
                tok = int(rec.get("total_tokens") or 0)
                lat_s = max(0.0, float(rec.get("latency_ms") or 0) / 1000.0)
                fb_badge = " · ⚠️ Fallback" if rec.get("is_fallback") else ""
                rows_html.append(
                    "<div style='padding:4px 0;border-bottom:1px solid rgba(15,23,42,0.08);font-size:11.5px;'>"
                    f"<div><b>{icon} {task_lbl}</b></div>"
                    f"<div style='color:#374151;'>{prov} / {model}{html.escape(fb_badge, quote=True)}</div>"
                    f"<div style='color:#525866;'>{tok:,} tok · {lat_s:.1f}s</div>"
                    "</div>"
                )
            st.markdown("".join(rows_html), unsafe_allow_html=True)


def _dismiss_global_update(remote_sha: str) -> None:
    st.session_state["dismissed_update_sha"] = remote_sha


@st.fragment(run_every="30m")
def _render_global_update_banner() -> None:
    """Proactive non-blocking GitHub update banner at the top of the main workspace."""
    prev_err = st.session_state.pop("_global_upd_error", None)
    if prev_err:
        st.error(f"❌ Cập nhật không thành công: {prev_err}")

    upd = updater.get_update_status_nonblocking(check_interval_seconds=1800)
    if not (upd.get("ok") and upd.get("has_update")):
        return

    remote_sha = str(upd.get("remote_sha") or "").strip()
    if not remote_sha or remote_sha == st.session_state.get("dismissed_update_sha"):
        return

    short_sha = str(upd.get("remote_short_sha") or remote_sha[:7]).strip()
    if st.session_state.get("_toasted_update_sha") != remote_sha:
        st.toast(f"🆕 Đã có phiên bản mới ({short_sha}) từ GitHub!")
        st.session_state["_toasted_update_sha"] = remote_sha

    commit_msg = str(upd.get("commit_message") or "Bản cập nhật mới").strip()
    author = str(upd.get("author") or "—").strip()
    commit_date = str(upd.get("commit_date") or "—").strip()

    with st.container(border=True):
        c_info, c_apply, c_later = st.columns([3.2, 1.5, 0.8])
        with c_info:
            st.markdown(
                "<div class='qc-update-banner-head'>"
                f"🆕 Đã có phiên bản mới từ GitHub: "
                f"<span class='qc-badge qc-badge-blue'>{html.escape(short_sha, quote=True)}</span>"
                "</div>"
                "<div class='qc-update-banner-meta'>"
                f"<b>Nội dung:</b> {html.escape(commit_msg, quote=True)}<br>"
                f"<b>Tác giả:</b> {html.escape(author, quote=True)} · "
                f"<b>Thời gian:</b> {html.escape(commit_date, quote=True)}"
                "</div>",
                unsafe_allow_html=True,
            )
        with c_apply:
            if st.button(
                "⬇️ Cập nhật & Tự khởi động lại ngay",
                type="primary",
                width="stretch",
                key="global_apply_upd_btn",
            ):
                with st.spinner("Đang tải và triển khai phiên bản mới..."):
                    res = updater.apply_update(remote_info=upd)
                if res.get("ok"):
                    st.session_state.pop("sidebar_upd_info", None)
                    st.session_state.pop("dismissed_update_sha", None)
                    target_sha = str(res.get("remote_sha") or remote_sha).strip()
                    if res.get("deps_warning"):
                        st.warning(res["deps_warning"])
                    updater.trigger_restart(
                        target_sha=target_sha,
                        auto_respawn_if_unsupervised=True,
                    )
                    st.html(
                        render_update_reload_html(
                            "Đã cập nhật xong! Hệ thống đang tự khởi động lại và nạp lại trang...",
                            target_sha=target_sha,
                        ),
                        unsafe_allow_javascript=True,
                    )
                    st.stop()
                else:
                    st.session_state["_global_upd_error"] = res.get("message") or "Không thể áp dụng cập nhật."
                    st.rerun()
        with c_later:
            st.button(
                "Để sau",
                type="secondary",
                width="stretch",
                key="global_dismiss_upd_btn",
                on_click=_dismiss_global_update,
                args=(remote_sha,),
            )


# Thanh Điều Hướng Bên Trái
with st.sidebar:
    st.markdown("<h3 style='text-align: center; color: #111827;'>⚙️ TRUNG TÂM ĐIỀU KHIỂN</h3>", unsafe_allow_html=True)
    st.divider()

    app_mode = st.radio(
        "Chọn chức năng làm việc:",
        [
            "📄 Lập Hồ Sơ Kiểm Nghiệm",
            "📚 Tạo Tiêu Chuẩn Nguyên Liệu",
            "📂 Quản Lý & In Hồ Sơ",
            "📝 Quản Lý Chỉ Tiêu Và Thuật Ngữ",
            "🗂️ Quản Lý Thư Viện Phương Pháp",
            "📖 Thư Viện Mẫu",
            "🧪 Thư Viện Dung Dịch & Thuốc Thử",
            "🎨 Training AI",
            "🔑 Quản Lý API Keys & Cấu hình",
        ],
        index=0,
    )

    st.divider()
    st.markdown(
        "<h4 style='color: #111827; font-size: 13px; font-weight: 600; margin-bottom: 6px;'>⚡ GIÁM SÁT AI REALTIME</h4>",
        unsafe_allow_html=True,
    )
    _render_sidebar_ai_monitor()

    st.divider()
    st.markdown(
        "<h4 style='color: #111827; font-size: 13px; font-weight: 600; margin-bottom: 8px;'>HỆ THỐNG & CẬP NHẬT</h4>",
        unsafe_allow_html=True,
    )

    if st.button("🔍 Kiểm tra cập nhật GitHub", type="primary", width="stretch", key="sb_check_upd"):
        with st.spinner("Đang kiểm tra..."):
            st.session_state["sidebar_upd_info"] = updater.check_for_updates()

    _nb_upd = updater.get_update_status_nonblocking(check_interval_seconds=1800)
    sb_upd = _reconcile_sidebar_update_info(st.session_state.get("sidebar_upd_info"), _nb_upd)

    if sb_upd:
        if not sb_upd.get("ok"):
            if sb_upd.get("rate_limited"):
                st.warning(sb_upd.get("error"))
            else:
                st.error(sb_upd.get("error"))
        elif not sb_upd.get("has_update"):
            src_note = " (qua kênh dự phòng)" if sb_upd.get("source") in ("github_atom", "git_ls_remote") else ""
            st.success(f"Đã là bản mới nhất ({sb_upd.get('remote_short_sha')}){src_note}")
        else:
            sb_short = html.escape(str(sb_upd.get("remote_short_sha") or ""), quote=True)
            sb_msg = str(sb_upd.get("commit_message") or "").strip()
            msg_html = f"<div style='font-size:11.5px;color:#374151;margin-top:4px;'>{html.escape(sb_msg, quote=True)}</div>" if sb_msg else ""
            st.markdown(
                "<div style='background:#e8f1fd;border:1px solid rgba(0,113,227,0.28);border-radius:10px;padding:8px 10px;margin-bottom:6px;'>"
                f"<div style='font-size:12.5px;font-weight:700;color:#0071e3;'>🆕 Bản mới: {sb_short}</div>"
                f"{msg_html}"
                "</div>",
                unsafe_allow_html=True,
            )
            if st.button("⬇️ Cập nhật ngay", type="primary", width="stretch", key="sb_apply_upd"):
                with st.spinner("Đang tải và cập nhật..."):
                    res = updater.apply_update(remote_info=sb_upd)
                if res.get("ok"):
                    target_sha = str(res.get("remote_sha") or sb_upd.get("remote_sha") or "").strip()
                    st.session_state.pop("sidebar_upd_info", None)
                    st.session_state.pop("dismissed_update_sha", None)
                    if res.get("deps_warning"):
                        st.warning(res["deps_warning"])
                    st.success("Cập nhật xong! Đang tự khởi động lại...")
                    updater.trigger_restart(
                        target_sha=target_sha,
                        auto_respawn_if_unsupervised=True,
                    )
                    st.html(
                        render_update_reload_html(
                            "Đã cập nhật xong! Hệ thống đang tự khởi động lại và nạp lại trang...",
                            target_sha=target_sha,
                        ),
                        unsafe_allow_javascript=True,
                    )
                    st.stop()
                else:
                    st.error(res.get("message"))

    col_restart, col_shutdown = st.columns(2)
    with col_restart:
        if st.button("🔄 Nạp lại", type="secondary", help="Khởi động lại dịch vụ Streamlit", width="stretch"):
            updater.trigger_restart(auto_respawn_if_unsupervised=True)
            st.html(
                render_update_reload_html("Hệ thống đang khởi động lại và sẽ tự nạp lại trang..."),
                unsafe_allow_javascript=True,
            )
            st.stop()

    with col_shutdown:
        if st.button("🔴 Tắt", type="secondary", help="Đóng hoàn toàn dịch vụ chạy ngầm", width="stretch"):
            shutdown_file = os.path.join(os.path.dirname(__file__), "shutdown.txt")
            with open(shutdown_file, "w", encoding="utf-8") as f:
                f.write("shutdown")
            st.session_state["_qc_ai_shutting_down"] = True
            st.warning("Hệ thống đã tắt.")
            st.stop()

    st.divider()
    _local_ver = updater.get_local_version()
    _short_sha = (_local_ver.get("commit_sha") or "")[:7]
    _ver_suffix = f" • {_short_sha}" if _short_sha else ""
    _ver_label = APP_VERSION if str(APP_VERSION).startswith("v") else f"v{APP_VERSION}"
    st.markdown(
        f"<div style='text-align:center;'><span class='qc-version-pill'>QC CPC1HN {_ver_label}{_ver_suffix}</span></div>",
        unsafe_allow_html=True,
    )

# Banner thông báo cập nhật toàn cục (tự động kiểm tra ngầm mỗi 30 phút)
_render_global_update_banner()

# Điều hướng (Routing)
if app_mode == "📄 Lập Hồ Sơ Kiểm Nghiệm":
    ui_ho_so.render_ho_so()
elif app_mode == "📚 Tạo Tiêu Chuẩn Nguyên Liệu":
    ui_tcnl.render_tcnl()
elif app_mode == "📂 Quản Lý & In Hồ Sơ":
    ui_quan_ly_ho_so.render_quan_ly_ho_so()
elif app_mode == "📝 Quản Lý Chỉ Tiêu Và Thuật Ngữ":
    ui_chi_tieu.render_chi_tieu()
elif app_mode == "🗂️ Quản Lý Thư Viện Phương Pháp":
    ui_thu_vien.render_thu_vien()
elif app_mode == "📖 Thư Viện Mẫu":
    ui_sop_library.render_sop_library()
elif app_mode == "🧪 Thư Viện Dung Dịch & Thuốc Thử":
    ui_reagent.render_reagent_library()
elif app_mode == "🎨 Training AI":
    ui_phong_cach.render_phong_cach()
elif app_mode == "🔑 Quản Lý API Keys & Cấu hình":
    ui_api_key.render_api_key_manager()

# Gọi Bong bóng nổi Trợ lý AI (ẩn ở màn hình cấu hình API Keys hoặc khi tắt hệ thống)
_is_shutting_down = (
    os.path.exists(os.path.join(os.path.dirname(__file__), "shutdown.txt"))
    or bool(st.session_state.get("_qc_ai_shutting_down"))
)
ui_tro_ly.render_floating_assistant(
    visible=(app_mode != "🔑 Quản Lý API Keys & Cấu hình" and not _is_shutting_down)
)
