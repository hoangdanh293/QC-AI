import ctypes
import logging
import os
import socket
import subprocess
import sys
import time
import webbrowser

logger = logging.getLogger(__name__)

MAX_LOG_BYTES = 2 * 1024 * 1024  # 2 MB
LOG_BACKUP_COUNT = 3
PENDING_PIP_FLAG = "pending_pip_install.flag"


def is_port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def build_streamlit_cmd(script_path: str, port: int, address: str | None = None) -> list[str]:
    bind_addr = (
        address if address is not None else os.environ.get("QC_AI_BIND_ADDRESS", "127.0.0.1")
    ).strip() or "127.0.0.1"
    return [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        script_path,
        "--server.headless",
        "true",
        "--server.port",
        str(port),
        "--server.address",
        bind_addr,
    ]


def _no_window_flags() -> int:
    if os.name == "nt":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def _safe_remove_file(path: str) -> None:
    if not os.path.exists(path):
        return
    try:
        os.remove(path)
    except OSError as exc:
        logger.warning("Could not remove %s: %s", path, exc)


def rotate_log_if_needed(
    log_path: str,
    max_bytes: int = MAX_LOG_BYTES,
    backup_count: int = LOG_BACKUP_COUNT,
) -> bool:
    """Rotate `streamlit_run.log` -> `.log.1`..`.log.3` when size exceeds `max_bytes`."""
    try:
        if not os.path.isfile(log_path) or os.path.getsize(log_path) <= max_bytes:
            return False

        oldest = f"{log_path}.{backup_count}"
        if os.path.exists(oldest):
            os.remove(oldest)

        for idx in range(backup_count - 1, 0, -1):
            src = f"{log_path}.{idx}"
            dst = f"{log_path}.{idx + 1}"
            if os.path.exists(src):
                os.replace(src, dst)

        os.replace(log_path, f"{log_path}.1")
        return True
    except OSError as exc:
        logger.warning("Log rotation failed for %s: %s", log_path, exc)
        return False


def process_pending_pip_install(base_dir: str, log_path: str | None = None) -> bool:
    """
    If `pending_pip_install.flag` exists under `base_dir`, run
    `pip install -r requirements.txt` before launching Streamlit and remove the flag on rc == 0.
    """
    flag_path = os.path.join(base_dir, PENDING_PIP_FLAG)
    if not os.path.exists(flag_path):
        return True

    req_path = os.path.join(base_dir, "requirements.txt")
    if not os.path.exists(req_path):
        logger.warning("Pending pip flag found but requirements.txt is missing; clearing flag.")
        _safe_remove_file(flag_path)
        return True

    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", req_path],
            capture_output=True,
            text=True,
            check=False,
            creationflags=_no_window_flags(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.error("Failed executing deferred pip install: %s", exc)
        return False

    if log_path:
        try:
            with open(log_path, "a", encoding="utf-8") as lf:
                lf.write(f"\n[pending_pip_install] rc={proc.returncode}\n")
                if getattr(proc, "stdout", ""):
                    lf.write(proc.stdout + "\n")
                if getattr(proc, "stderr", ""):
                    lf.write(proc.stderr + "\n")
        except OSError as exc:
            logger.warning("Could not write pip output to %s: %s", log_path, exc)

    if proc.returncode == 0:
        _safe_remove_file(flag_path)
        return True

    logger.error("Deferred pip install failed with returncode %s", proc.returncode)
    return False


def wait_for_port_open(
    port: int,
    timeout: float = 20.0,
    poll_interval: float = 0.25,
    proc=None,
) -> bool:
    """Poll `is_port_in_use(port)` until open, timeout expires, or `proc` exits."""
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        if is_port_in_use(port):
            return True
        if proc is not None and proc.poll() is not None:
            return False
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(poll_interval, remaining))


def wait_for_port_close(
    port: int,
    timeout: float = 15.0,
    poll_interval: float = 0.25,
) -> bool:
    """Poll until `is_port_in_use(port)` becomes False or timeout expires."""
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        if not is_port_in_use(port):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(poll_interval, remaining))


def show_error_dialog(title: str, message: str, force_no_dialog: bool = False) -> None:
    """Display a Win32 error dialog unless suppressed by `QC_AI_NO_DIALOG=1` or parameter."""
    logger.error("%s: %s", title, message)
    if force_no_dialog or os.environ.get("QC_AI_NO_DIALOG", "").strip() == "1":
        return
    if os.name == "nt" and hasattr(ctypes, "windll"):
        try:
            ctypes.windll.user32.MessageBoxW(None, str(message), str(title), 0x10)
        except Exception as exc:
            logger.warning("Failed showing MessageBoxW dialog: %s", exc)


def _terminate_proc(proc) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired as exc:
            logger.warning("Process did not terminate after kill: %s", exc)


def main(no_dialog: bool = False) -> None:
    port = 2903
    base_dir = os.path.dirname(os.path.abspath(__file__))
    script_path = os.path.join(base_dir, "main.py")
    restart_file = os.path.join(base_dir, "restart.txt")
    restart_alt_file = os.path.join(base_dir, ".restart_flag")
    shutdown_file = os.path.join(base_dir, "shutdown.txt")
    log_path = os.path.join(base_dir, "streamlit_run.log")

    # Nếu hệ thống đã chạy sẵn, chỉ cần mở trình duyệt và thoát
    if is_port_in_use(port):
        webbrowser.open(f"http://localhost:{port}")
        sys.exit(0)

    # Xoá các file điều hướng cũ
    for nav_file in (restart_file, restart_alt_file, shutdown_file):
        _safe_remove_file(nav_file)

    browser_opened = os.environ.get("QC_AI_NO_OPEN_BROWSER", "").strip() == "1"
    self_path = os.path.abspath(__file__)
    try:
        self_mtime = os.path.getmtime(self_path)
    except OSError:
        self_mtime = 0.0

    while True:
        # Hoàn tất cài đặt thư viện còn tồn đọng trước khi Streamlit khóa .pyd/.dll
        process_pending_pip_install(base_dir, log_path=log_path)

        # Xoay vòng log nếu vượt quá 2 MB (giữ .log.1 - .log.3)
        rotate_log_if_needed(log_path, max_bytes=MAX_LOG_BYTES, backup_count=LOG_BACKUP_COUNT)

        creationflags = _no_window_flags()
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        env["QC_AI_SUPERVISED"] = "1"

        reexec_needed = False
        log_file = open(log_path, "a", encoding="utf-8")
        try:
            proc = subprocess.Popen(
                build_streamlit_cmd(script_path, port),
                stdout=log_file,
                stderr=log_file,
                creationflags=creationflags,
                env=env,
            )

            port_ready = wait_for_port_open(port, timeout=20.0, proc=proc)
            early_ret = proc.poll()
            if early_ret is not None:
                if early_ret != 0:
                    show_error_dialog(
                        "QC AI CPC1HN - Lỗi khởi động",
                        f"Dịch vụ Streamlit thoát sớm với mã lỗi {early_ret}.\n"
                        f"Vui lòng kiểm tra file nhật ký:\n{log_path}",
                        force_no_dialog=no_dialog,
                    )
                sys.exit(early_ret)

            if port_ready:
                if not browser_opened:
                    webbrowser.open(f"http://localhost:{port}")
                    browser_opened = True
            else:
                logger.warning("Port %s did not open within 20s; continuing process supervision.", port)

            while True:
                # Kiểm tra yêu cầu Tắt hệ thống
                if os.path.exists(shutdown_file):
                    _safe_remove_file(shutdown_file)
                    _terminate_proc(proc)
                    sys.exit(0)

                # Kiểm tra yêu cầu Cập nhật / Tải lại hệ thống
                if os.path.exists(restart_file) or os.path.exists(restart_alt_file):
                    _safe_remove_file(restart_file)
                    _safe_remove_file(restart_alt_file)
                    _terminate_proc(proc)
                    wait_for_port_close(port, timeout=15.0)
                    try:
                        current_mtime = os.path.getmtime(self_path)
                    except OSError:
                        current_mtime = self_mtime
                    if self_mtime and current_mtime != self_mtime:
                        reexec_needed = True
                    break  # Thoát ra ngoài vòng lặp để đóng log_file và khởi chạy lại Streamlit

                # Kiểm tra xem tiến trình có đột ngột chết
                ret = proc.poll()
                if ret is not None:
                    if ret != 0:
                        show_error_dialog(
                            "QC AI CPC1HN - Dừng đột ngột",
                            f"Dịch vụ Streamlit đã dừng với mã lỗi {ret}.\n"
                            f"Vui lòng kiểm tra file nhật ký:\n{log_path}",
                            force_no_dialog=no_dialog,
                        )
                    sys.exit(ret)

                time.sleep(0.5)
        finally:
            log_file.close()

        if reexec_needed:
            reexec_env = os.environ.copy()
            reexec_env["QC_AI_NO_OPEN_BROWSER"] = "1"
            try:
                subprocess.Popen(
                    [sys.executable, self_path],
                    cwd=base_dir,
                    env=reexec_env,
                    creationflags=_no_window_flags(),
                )
                sys.exit(0)
            except OSError as exc:
                logger.warning("Could not re-exec updated run_app.py: %s", exc)


if __name__ == "__main__":
    main()
