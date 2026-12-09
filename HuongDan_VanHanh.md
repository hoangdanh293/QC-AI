# TÀI LIỆU HƯỚNG DẪN VẬN HÀNH & SỬ DỤNG HỆ THỐNG QC AI (CPC1HN)

Hệ thống **QC AI (CPC1HN)** là nền tảng phần mềm nội bộ chuyên biệt cho phòng Đảm bảo chất lượng (QA) và Kiểm tra chất lượng (QC) của nhà máy dược phẩm CPC1 Hà Nội. Hệ thống ứng dụng AI thế hệ mới (Gemini 4 / Gemini 3.8 Flash / Gemma 4 / OpenAI) cùng bộ xử lý tài liệu và xuất Word OOXML chuẩn GMP để tự động hóa quy trình phân tích Dược điển (USP, BP, EP, DĐVN), COA, MOA, lập Hồ sơ kiểm nghiệm nguyên liệu (HSKN) và thiết lập Tiêu chuẩn nguyên liệu (TCNL).

---

## MỤC LỤC
1. [Yêu Cầu Nền Tảng & Cài Đặt](#1-yêu-cầu-nền-tảng--cài-đặt)
2. [Kiến Trúc Hệ Thống & Cấu Trúc Thư Mục](#2-kiến-trúc-hệ-thống--cấu-trúc-thư-mục)
3. [Chi Tiết Chức Năng Các Module Giao Diện](#3-chi-tiết-chức-năng-các-module-giao-diện)
4. [Cơ Chế Vận Hành, Bảo Mật DPAPI & Auto-Updater](#4-cơ-chế-vận-hành-bảo-mật-dpapi--auto-updater)
5. [Hướng Dẫn Nghiệp Vụ & Kết Nối Google Drive Theo Thiết Bị](#5-hướng-dẫn-nghiệp-vụ--kết-nối-google-drive-theo-thiết-bị)
6. [Khắc Phục Sự Cố Thường Gặp](#6-khắc-phục-sự-cố-thường-gặp)

---

## 1. YÊU CẦU NỀN TẢNG & CÀI ĐẶT

- **Hệ điều hành:** Windows 10 / 11 (64-bit).
- **Python:** **Python 3.14 (64-bit)** (tích chọn *"Add python.exe to PATH"* khi cài đặt).
- **Cài đặt thư viện:** Chạy `CaiDat_ThuVien.bat`. Tập lệnh đọc các phiên bản đã ghim tương thích (`~=`) trong `requirements.txt` (`streamlit~=1.58.0`, `google-genai~=2.7.0`, `PyMuPDF~=1.27.2`, `docxtpl~=0.20.2`, `python-docx~=1.2.0`, `cryptography~=48.0.0`, ...).
- **Khởi động nhanh:** Nhấp đúp `KhoiDong_QC_AI.bat` để chạy ngầm và mở trình duyệt tại `http://localhost:2903`.
- **Cập nhật phiên bản:** Nhấp đúp `CapNhat_QC_AI.bat` hoặc cập nhật trực tiếp trong mục **🔑 Quản Lý API Keys & Cấu hình → 🔄 Cập nhật & Hệ thống**.

---

## 2. KIẾN TRÚC HỆ THỐNG & CẤU TRÚC THƯ MỤC

```
d:\QC_AI_Win/
├── KhoiDong_QC_AI.bat         # Khởi chạy hệ thống ở chế độ chạy ngầm (pythonw.exe)
├── CaiDat_ThuVien.bat         # Cài đặt thư viện từ requirements.txt (có kiểm tra lỗi)
├── CapNhat_QC_AI.bat          # Cập nhật mã nguồn từ GitHub qua CLI
├── requirements.txt           # Danh sách thư viện đã ghim phiên bản chuẩn Python 3.14
├── run_app.py                 # Bộ giám sát Streamlit (127.0.0.1:2903, xoay log >2MB, pip recovery)
├── main.py                    # Điểm khởi nhập ứng dụng, thanh điều hướng & routing
│
├── core/                      # LÕI XỬ LÝ BACKEND
│   ├── version.py             # Nguồn chân lý phiên bản ứng dụng (APP_VERSION)
│   ├── storage.py             # Ghi/đọc JSON nguyên tử (RLock + os.replace + .bak)
│   ├── crypto_utils.py        # Windows DPAPI (CryptProtectData/CryptUnprotectData) & Fernet
│   ├── key_manager.py         # Quản lý API keys (DEK bọc DPAPI) & chọn model theo tác vụ
│   ├── ai_handler.py          # Gọi Gemini 4 / Gemma 4 / OpenAI, Files API & Context Caching
│   ├── doc_processor.py       # Lớp tương thích ngược re-export từ core/processing/
│   ├── processing/            # Gói xử lý tài liệu tách module (ingestion, matcher, extractors)
│   ├── word_exporter.py       # Xuất Word OOXML, RichText song ngữ, nhân bản dòng HSNL động
│   ├── drive_manager.py       # Google Drive API v3 (Per-Device OAuth, resumable upload, cache TTL)
│   ├── updater.py             # GitHub Auto-Updater (staging/rollback, manifest, Atom fallback)
│   ├── cache_utils.py         # Dọn dẹp thư mục cache_print/ an toàn
│   ├── ui_theme.py            # Design tokens & CSS dùng chung
│   ├── custom_components.py   # Khai báo component kéo-thả & dán ảnh tập trung
│   ├── drag_drop_component/   # Component kéo thả sắp xếp chỉ tiêu
│   └── paste_image_component/ # Component dán ảnh từ clipboard
│
├── ui_modules/                # GIAO DIỆN NGƯỜI DÙNG (import 1 chiều xuống core/)
│   ├── ui_ho_so.py            # Lập Hồ Sơ Kiểm Nghiệm Nguyên Liệu (HSKN)
│   ├── ui_tcnl.py             # Tạo Tiêu Chuẩn Nguyên Liệu (TCNL)
│   ├── ui_quan_ly_ho_so.py    # Quản lý & in hồ sơ trên Google Drive + Cài đặt Drive
│   ├── ui_chi_tieu.py         # Quản lý từ điển chỉ tiêu & luật bóc tách AI
│   ├── ui_thu_vien.py         # Quản lý thư viện phương pháp phân tích
│   ├── ui_sop_library.py      # Quản lý quy trình SOP mẫu tham chiếu
│   ├── ui_reagent.py          # Thư viện dung dịch & thuốc thử + AI quét cách pha
│   ├── ui_phong_cach.py       # Training AI học phong cách từ hồ sơ mẫu
│   ├── ui_tro_ly.py           # Trợ lý AI nổi (streaming fragment)
│   └── ui_api_key.py          # Quản lý API Keys, mô hình AI & cập nhật GitHub
│
└── DỮ LIỆU CỤC BỘ & TEMPLATE WORD
    ├── criteria_master.json       # Từ điển chỉ tiêu kiểm nghiệm
    ├── method_library.json        # Cấu trúc phương pháp phân tích (HPLC, TLC, Chuẩn độ...)
    ├── reagent_library.json       # Thư viện công thức pha thuốc thử
    ├── sop_reference_library.json # Thư viện quy trình SOP mẫu chuẩn
    ├── personal_style.json        # Quy tắc văn phong đã học từ hồ sơ mẫu
    ├── model_config.json          # Danh sách mô hình AI khả dụng
    ├── api_key.json & api_key.dpapi # API Key mã hóa Fernet với DEK bảo vệ bởi Windows DPAPI
    ├── drive/ & drive_config.json # Cấu hình & token Google Drive riêng từng thiết bị
    ├── Template_Form_KNNL.docx    # Phôi Word Phiếu kiểm nghiệm nguyên liệu (4 bảng HPLC độc lập)
    └── Template_Form_TCNL.docx    # Phôi Word Tiêu chuẩn nguyên liệu
```

---

## 3. CHI TIẾT CHỨC NĂNG CÁC MODULE GIAO DIỆN

### 3.1. Lập Hồ Sơ Kiểm Nghiệm (`ui_ho_so.py`)
1. **Bước 1 — Thông tin & Tài liệu đầu vào:** Chọn model AI theo cấu hình, nhập thông tin hành chính và nạp tài liệu từ **Dược điển**, **TCNL**, **COA**, **MOA** (hỗ trợ PDF văn bản/scan, Word `.docx`, ảnh).
2. **Bước 2a/2ab/2b — Chốt chỉ tiêu, gán SOP & sắp xếp:** Quét chỉ tiêu, đối chiếu giới hạn, chọn SOP mẫu từ `sop_reference_library.json` và kéo thả sắp xếp thứ tự.
3. **Bước 3 & 4 — Bản nháp & Xuất Word:** Điền chi tiết 4 phần HPLC độc lập (Định lượng `dl_*`, Tạp chất 1–3 `tc1_*`/`tc2_*`/`tc3_*`), dịch song ngữ và xuất `.docx` dựa trên `Template_Form_KNNL.docx` (hỗ trợ mở rộng linh hoạt >29 dòng HSNL).

### 3.2. Tạo Tiêu Chuẩn Nguyên Liệu (`ui_tcnl.py`)
- Quét và đối chiếu đa nguồn (Dược điển, COA, MOA) để xây dựng bộ TCNL hoàn chỉnh và xuất ra `Template_Form_TCNL.docx`.

### 3.3. Quản Lý & In Hồ Sơ Google Drive (`ui_quan_ly_ho_so.py`)
- Duyệt thư mục, tìm kiếm theo tên/mã BFO, xem trước/tải xuống/tải lên hồ sơ, chuyển vào thùng rác an toàn (`trashed=True`) và cấu hình kết nối Drive theo từng máy.

### 3.4. Quản Lý Thư Viện & Training AI
- **`ui_chi_tieu.py`:** Chỉnh sửa từ điển chỉ tiêu, luật dịch thuật bắt buộc, few-shot examples và liên kết phương pháp.
- **`ui_thu_vien.py` / `ui_sop_library.py` / `ui_reagent.py`:** Quản lý phương pháp, SOP mẫu và 568+ công thức thuốc thử (hỗ trợ dán ảnh `Ctrl+V` để AI OCR & dịch công thức).
- **`ui_phong_cach.py`:** Phân tích hồ sơ `.docx` mẫu (bao gồm công thức OMML) để cập nhật `personal_style.json`.

### 3.5. Quản Lý API Keys & Cấu Hình (`ui_api_key.py`)
- **Truy cập trực tiếp (không còn mật khẩu chủ / PIN 2FA):** Người dùng nội bộ trên máy trạm vào thẳng màn hình quản lý key, cấu hình model và kiểm tra cập nhật GitHub.
- Hỗ trợ các mô hình Google AI mới nhất: **`gemini-4-neon`**, **`gemini-4-carbon`**, **`gemini-4-hydrogen`**, **`gemini-3.8-flash`**, **`gemini-3.6-flash`**, **`gemini-3.5-flash-lite`**, **`gemini-3.1-pro-preview`**, **`gemini-3.1-flash-lite`**, **`gemma-4-31b-it`**, **`gemma-4-26b-a4b-it`** và OpenAI **`gpt-4o`**, **`gpt-4o-mini`**.

### 3.6. Trợ Lý AI Nổi (`ui_tro_ly.py`)
- Bong bóng chat hỗ trợ tra cứu thuốc thử, SOP và giải đáp chuyên môn theo thời gian thực (tự ẩn ở màn hình cấu hình API key hoặc khi hệ thống tắt).

---

## 4. CƠ CHẾ VẬN HÀNH, BẢO MẬT DPAPI & AUTO-UPDATER

### 4.1. Bảo Mật API Key Bằng Windows DPAPI (`crypto_utils.py` & `key_manager.py`)
- Hệ thống tự sinh một **khóa DEK Fernet ngẫu nhiên 32-byte** cho từng máy và mã hóa khóa DEK đó bằng **Windows DPAPI** (`CryptProtectData` gắn với tài khoản Windows đang đăng nhập), lưu tại `api_key.dpapi`.
- Toàn bộ API key mới trong `api_key.json` được mã hóa dưới tiền tố `dpapi:`.
- Các key cũ định dạng `enc:` trong `api_key.json` sẽ được tự động giải mã và chuyển đổi một chiều sang `dpapi:` ngay trong lần tải đầu tiên mà không làm mất key.
- Cả `api_key.json` và `api_key.dpapi` đều được chặn trong `.gitignore` và bảo vệ tuyệt đối khi cập nhật.

### 4.2. Bộ Giám Sát `run_app.py`
- **Chỉ lắng nghe cục bộ:** Streamlit chạy tại `127.0.0.1:2903` (có thể ghi đè qua biến môi trường `QC_AI_BIND_ADDRESS` nếu cần).
- **Chờ cổng & cảnh báo lỗi:** Thay chờ cố định bằng kiểm tra cổng mở tối đa `20s` trước khi mở trình duyệt, đợi cổng đóng tối đa `15s` khi khởi động lại, và hiển thị hộp thoại lỗi Windows (`MessageBoxW`) nếu Streamlit thoát sớm khác `0`.
- **Quản lý log:** Luôn đóng file log trong `finally` và tự động xoay vòng `streamlit_run.log` khi dung lượng vượt `2 MB` (giữ tối đa `.log.1`–`.log.3`).
- **Tự cài đặt thư viện tồn đọng:** Nếu `pending_pip_install.flag` tồn tại, `run_app.py` chạy `pip install -r requirements.txt` **trước** khi khởi chạy Streamlit để tránh xung đột khóa tệp `.pyd`/`.dll` trên Windows.
- **Tệp điều hướng:** Tạo `restart.txt` để khởi động lại dịch vụ; tạo `shutdown.txt` để tắt hoàn toàn tiến trình chạy ngầm.

### 4.3. GitHub Auto-Updater An Toàn (`core/updater.py`)
- Kiểm tra phiên bản qua GitHub API (hỗ trợ ETag `304`, cooldown, fallback tự động sang GitHub Atom feed và `git ls-remote` khi gặp `HTTP 429`).
- **Staging & Rollback:** Trước khi ghi đè file mã nguồn, updater sao lưu toàn bộ file đích hiện có vào thư mục staging; nếu xảy ra `PermissionError` hoặc lỗi ghi đĩa giữa chừng, hệ thống tự động khôi phục nguyên trạng toàn bộ file cũ và xóa file mới tạo dở.
- **Bảo vệ file cục bộ & manifest:** Lưu danh sách `managed_files` trong `app_version.json`; tuyệt đối không ghi đè hoặc chép lọt `api_key.json`, `api_key.dpapi`, `drive/`, `drive_token.json`, `drive_config.json`, `github_token.json`, `pending_pip_install.flag`.
- **Smart Merge JSON:** Các thư viện từ điển (`criteria_master.json`, `reagent_library.json`, `sop_reference_library.json`, `method_library.json`, `style_examples_library.json`, `model_config.json`) được gộp an toàn, giữ nguyên mọi mục hiện có trên máy trạm.

---

## 5. HƯỚNG DẪN NGHIỆP VỤ & KẾT NỐI GOOGLE DRIVE THEO THIẾT BỊ

### 5.1. Quy Trình Lập Hồ Sơ Kiểm Nghiệm (HSKN)
1. Mở `KhoiDong_QC_AI.bat` → chọn **📄 Lập Hồ Sơ Kiểm Nghiệm**.
2. Nhập thông tin hành chính và tải lên Dược điển / TCNL / COA / MOA.
3. Bấm quét chỉ tiêu, rà soát bảng đối chiếu, gán SOP mẫu và sắp xếp thứ tự.
4. Kiểm tra bản nháp (dùng AI điền bảng HPLC/TLC nếu cần) và tải file Word `.docx`.

### 5.2. Kết Nối Google Drive Riêng Từng Thiết Bị (Per-Device OAuth)
1. Trong **Google Cloud Console**, tạo OAuth 2.0 Client ID (Desktop App), thêm email người dùng vào mục **Test users** (tránh `Error 403: access_denied`), và tải file credentials `.json`.
2. Trên QC AI, vào **📂 Quản Lý & In Hồ Sơ → ⚙️ Cài Đặt Drive** (không cần mật khẩu mở khóa).
3. Chọn **OAuth 2.0** (hoặc **Service Account**), tải file `.json` lên (được lưu an toàn trong thư mục `drive/` cục bộ, không đồng bộ lên Git), nhập **ID Folder gốc**, bấm **💾 Lưu Cấu Hình** rồi bấm **🔗 Kết Nối Drive**.
4. Hoàn tất đăng nhập trên trình duyệt (token được lưu cục bộ tại `drive/drive_token.json`). Khi bàn giao máy hoặc đổi nhân sự, nhấn **🔌 Ngắt Kết Nối** để xóa token cục bộ và thu hồi quyền tại `myaccount.google.com/connections`.

---

## 6. KHẮC PHỤC SỰ CỐ THƯỜNG GẶP

- **Lỗi hạn ngạch AI (`429 ResourceExhausted` / `402`):** Vào **🔑 Quản Lý API Keys & Cấu hình**, kiểm tra danh sách key đang bật hoặc thêm key dự phòng; hệ thống tự động xoay vòng hết các key active trước khi chuyển model dự phòng.
- **Lỗi cập nhật GitHub bị giới hạn (`HTTP 429`):** Hệ thống tự chuyển sang đọc Atom feed dự phòng; có thể nhập thêm GitHub Personal Access Token (`Contents: Read-only`) trong tab **🔄 Cập nhật & Hệ thống** để nâng hạn mức lên 5.000 lượt/giờ.
- **Cập nhật báo lỗi cài thư viện (`pending_pip_install.flag`):** Nhấn nút **🔄 Nạp lại** hoặc đóng hẳn app và mở lại `KhoiDong_QC_AI.bat` để `run_app.py` tự hoàn tất cài đặt trước khi Streamlit nạp module.
- **Ứng dụng không mở được hoặc thoát sớm:** Mở Task Manager kiểm tra tiến trình `python.exe` / `pythonw.exe`, xem chi tiết trong `streamlit_run.log` (hoặc `streamlit_run.log.1`) và khởi chạy lại `KhoiDong_QC_AI.bat`.
