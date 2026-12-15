# NHẬT KÝ CẬP NHẬT & KẾ HOẠCH NÂNG CẤP THEO GIAI ĐOẠN — QC AI CPC1HN

> [!IMPORTANT]
> **Trạng thái hiện tại:** **Đã hoàn thành & nghiệm thu trọn gói Giai đoạn 0 (`0.1`–`0.13`), Giai đoạn 1 (`1.1`–`1.14`), Giai đoạn 2 (`2.1`–`2.11`), Giai đoạn 3 (`3.1`–`3.18`), Giai đoạn 3.5 (`3.19`) và Giai đoạn 4 (`4.1`–`4.9`) (`2026-12-09` → `2026-12-15`)** — **`75 / 75` mã lỗi kiểm toán đã đóng 100%** + 17 hạng mục tính năng/tối ưu/hotfix Phase 0–3.5 + **9 hạng mục nâng cấp cốt lõi Phase 4 (`4.1`–`4.9`)**, **`302 / 302` unit tests offline PASS** & **`76 / 76` file Python `py_compile` OK**. Chỉ còn Giai đoạn 5 (kiến trúc On-Premise FastAPI / ALCOA+) ở trạng thái mở rộng tùy chọn dài hạn.  
> **Ngày lập & đối chiếu tài liệu Google AI chính thức:** `2026-12-09`  
> **Môi trường nền tảng:** Python `3.14` · Streamlit `1.58.0` (port `2903`) · `google-genai==2.7.0` · `openai==2.40.0` · `docxtpl==0.20.2` · `python-docx==1.2.0` · `pymupdf==1.27.2.3` · `cryptography==48.0.0`.

> [!NOTE]
> **Các quyết định định hướng đã chốt cùng người dùng (`2026-12-09`):**
> 1. **Google OAuth theo từng thiết bị (không lưu trên Git):** Đã xóa bỏ toàn bộ tệp credential/token Google OAuth khỏi Git (`0.1`) và kích hoạt lại luồng **Per-Device Local Google OAuth** (`0.13`) lưu độc lập trên từng máy trạm (trong thư mục `drive/` bị `.gitignore` chặn tuyệt đối & được updater bảo vệ).
> 2. **API key trên Git:** Đã thu hồi/xóa từ gốc nhà cung cấp, đã gỡ bỏ hoàn toàn `api_key.json` khỏi Git index ở **Phase 0**.
> 3. **Không đưa lên Cloudflare:** Loại bỏ hoàn toàn phương án Cloudflare Pages / Workers / D1; tập trung tối ưu ứng dụng **Desktop nội bộ** (Phase 0–4) và kiến trúc **On-Premise / Máy chủ nội bộ CPC1HN** nếu mở rộng đa người dùng (Phase 5).
> 4. **Định tuyến Mô hình, DeepSeek dự phòng, Quản lý Key theo Provider & Đo Token (Giai đoạn 3):** Lưu `model_routing_config.json` & `token_usage.json` cục bộ từng máy; tích hợp sẵn **DeepSeek** (`deepseek-flash` có Vision + `deepseek-v4-pro` suy luận sâu); quản lý API key theo **Nhà cung cấp** không cần chọn mô hình trước; gỡ chọn mô hình ở Bước 1; tập trung đo lường chi tiết token tiêu thụ theo từng mô hình (bỏ UI đặt hạn mức) kèm **Giám sát Realtime mô hình đang chạy**; tự động khởi động lại/tải lại trình duyệt ngay sau cập nhật GitHub và thông báo bản mới chủ động tới từng máy.
> 5. **Thực thi cuốn chiếu từng giai đoạn:** Mỗi giai đoạn bên dưới được đóng gói trọn vẹn để duyệt và chạy **từng giai đoạn một**.

---

## Bảng Điều phối & Theo dõi Tiến độ Tổng thể

| Giai đoạn | Tên & Trọng tâm Chính | Số lỗi xử lý | Mức ưu tiên | Trạng thái | Ngày hoàn tất |
|---|---|---:|---|---|---|
| **Giai đoạn 0** | Dọn sạch Git (OAuth/API Key), Hotfix P0 Mất dữ liệu, Model Google AI, Sửa GitHub Updater `HTTP 429` & Per-Device Google OAuth | **20 mã kiểm toán** + `0.12`/`0.13` (`13 P0 · 4 P1 · 2 P2 · 1 P3`) | **Khẩn cấp** | `✅ Hoàn thành` | `2026-12-09` |
| **Giai đoạn 1** | Ổn định Logic Cốt lõi, Xuất Word OOXML, SDK `google-genai` & Bộ Test Offline | **24 mã kiểm toán** (`16 P1 · 8 P2` — tổng `44/75` đã đóng) | **Cao** | `✅ Hoàn thành` | `2026-12-09` |
| **Giai đoạn 2** | Tái cấu trúc Kiến trúc, Mã hóa DPAPI, Updater Rollback, Gỡ API Sắp hết hạn & Context Caching | **26 mã kiểm toán** (`1 P0 · 9 P1 · 11 P2 · 5 P3` — tổng `70/75` đã đóng) | **Cao (trước `2026-06-01`)** | `✅ Hoàn thành` | `2026-12-09` |
| **Giai đoạn 3** | Nâng cấp UX Kiểm nghiệm viên, Cài đặt Định tuyến + DeepSeek, Đo Token, Realtime AI Monitor, Key theo Provider, Auto-Restart, Thông báo bản mới & Tối ưu Chi phí Token (`3.14`–`3.18`) | **5 mã kiểm toán** + **14 tính năng & tối ưu mới** (`3.5`–`3.18` — tổng `75/75` đã đóng) | **Trung bình – Cao** | `✅ Hoàn thành` | `2026-12-09` |
| **Giai đoạn 3.5** | Bảo trì & Vá lỗi Vận hành (XML-escape Header/Footer Word, lọc ký tự điều khiển XML & sửa test ngày động `3.19`) | **1 hotfix vận hành** (`3.19`) | **Khẩn cấp** | `✅ Hoàn thành` | `2026-12-15` |
| **Giai đoạn 4** | **Nâng tầm Trí tuệ Phân tích Dược điển, Bóc tách Dữ liệu & Tối ưu Chi phí Sâu (`4.1`–`4.9`)** *(Hybrid Neuro-Symbolic, PDF Layout + OCR Gate, Lọc `Delete:` USP-NF, Kho Chương chung, Đại số Giới hạn/Nền tính, `response_schema`, Persistent Cache `0` token, Provenance Dual PDF & Vòng học Step 3)* | **9 hạng mục nâng cấp cốt lõi** (`4.1`–`4.9`) | **Cao** | `✅ Hoàn thành` | `2026-12-15` |
| **Giai đoạn 5** | Kiến trúc Nội bộ CPC1HN Thế hệ Mới (On-Premise FastAPI + ALCOA+ Audit Trail + Batch COA) | Định hướng mở rộng | **Dài hạn (tùy chọn)** | `⬜ Chưa thực hiện` | — |
| **TỔNG CỘNG** | **Toàn bộ hệ thống Desktop Hardened + Trí tuệ Neuro-Symbolic Thế hệ 4 (`302/302` tests)** | **75 / 75 lỗi kiểm toán (100%)** + 17 tính năng/vá lỗi + 9 hạng mục Phase 4 | — | `6 / 7 Giai đoạn` | `2026-12-15` |

```mermaid
flowchart LR
    P0["Giai doan 0: Git Hygiene, P0 Hotfix & Google AI Models"] --> P1["Giai doan 1: Core Logic, Word OOXML, SDK & Offline Tests"]
    P1 --> P2["Giai doan 2: Refactor, DPAPI, Updater, Caching & Deprecation"]
    P2 --> P3["Giai doan 3: Review-by-Exception, PDF Viewer, Model Routing & Token Tracker"]
    P3 --> P35["Giai doan 3.5: XML Header/Footer Hotfix (3.19)"]
    P35 --> P4["Giai doan 4: Tri tue Duoc dien, Neuro-Symbolic & Toi uu Chi phi Sau (4.1-4.9)"]
    P4 --> P5["Giai doan 5: On-Premise FastAPI, ALCOA+ & Batch COA"]
```

### Phạm vi Kiểm toán Gốc (4 Miền — 75 Mã lỗi Đã Khép 100%)
- **Miền A — Kiến trúc, Ops, Bảo mật & Drive (`OPS-001`..`OPS-023`):** Git hygiene, DPAPI, updater rollback, per-device OAuth, logging & đóng gói.
- **Miền B — Logic Cốt lõi, Xuất Word & Schema (`CORE-001`..`CORE-020`):** OOXML ECMA-376, `safe_json_loads`, atomic storage, tách `core/processing/*`, mẫu `Template_Form_KNNL.docx`.
- **Miền C — UI/UX, Streamlit State & Components (`UI-001`..`UI-017`):** Review-by-Exception, Dual PDF Inspector, Stepper 4 bước, chuẩn Streamlit `1.58.0`, WCAG AA.
- **Miền D — AI, Prompting, Benchmark & Google AI (`AI-001`..`AI-015`):** Cập nhật Gemini 4 / 3.8 / Gemma 4 + DeepSeek, `ThinkingConfig`, Context Caching, Model Routing, Token Tracker & Realtime AI Monitor.

---

## GIAI ĐOẠN 0 — Dọn sạch Git (OAuth/API Key), Hotfix P0 Mất dữ liệu, Model Google AI, GitHub Updater & Per-Device Google OAuth

- **Trạng thái:** `✅ Hoàn thành (2026-12-09)` — Commits `fb5b363`, `66137fe`, `885bbbd` đã push lên `origin/main`
- **Điều kiện tiên quyết:** Không (thực hiện đầu tiên).
- **Mục tiêu cốt lõi:**
  1. Xóa sạch Google OAuth, `api_key.json`, dữ liệu nội bộ `cache_print/` và rác vận hành khỏi Git index (kèm hướng dẫn xóa lịch sử commit cũ nếu cần).
  2. Chặn ngay các lỗ hổng bảo mật/vận hành cấp bách (`0.0.0.0:2903`, `files().delete()`, đường dẫn tương đối CWD).
  3. Vá triệt để toàn bộ lỗi **P0 gây mất dữ liệu QC** (`DT_XOA` xóa nhầm dòng Định tính, `safe_json_loads` làm hỏng JSON lồng nhau, xóa sạch 568 thuốc thử, Card View mất chỉnh sửa, `✅ Chọn` rơi chỉ tiêu quét bù, `<LOD` biến mất/XSS).
  4. Cập nhật danh mục **Mô hình Google AI mới nhất** (Gemini 4 / Gemini 3.8 Flash / Gemini 3.5 Flash-Lite / Gemma 4), sửa lỗi `break` vô hiệu hóa xoay vòng API key, sửa rơi batch TCNL và bổ sung luật tu chính USP-NF (`Delete the following` vs `Add the following`).

### Phân công Workers — Giai đoạn 0

| Worker | Hạng mục phụ trách | Ranh giới File Độc quyền | Thứ tự hợp nhất |
|---|---|---|---|
| **Worker 1 (Security & Ops)** | `0.1`, `0.2`, `0.3` | `.gitignore`, `run_app.py`, `core/drive_manager.py`, `core/key_manager.py` | Chạy song song ngay |
| **Worker 2 (Core & Word)** | `0.4`, `0.5` | `core/word_exporter.py`, `core/doc_processor.py` (khóa sở hữu bước 1) | Hoàn tất `0.5` trước khi Worker 4 sửa `doc_processor.py` |
| **Worker 4 (Google AI)** | `0.9`, `0.10`, `0.11` | `model_config.json`, `core/ai_handler.py`, sau đó patch `core/doc_processor.py` (`0.11`) | Bàn giao `get_default_model_for_task()` cho Worker 3 |
| **Worker 3 (UI/UX)** | `0.6`, `0.7`, `0.8`, `0.10b` | `ui_modules/ui_reagent.py`, `ui_modules/ui_tcnl.py`, `ui_modules/ui_ho_so.py`, `ui_modules/ui_quan_ly_ho_so.py`, `ui_modules/ui_tro_ly.py`, `ui_modules/ui_chi_tieu.py`, `ui_modules/ui_phong_cach.py`, `ui_modules/ui_thu_vien.py` | Chạy `0.6`–`0.8` song song; nối `0.10b` sau khi Worker 4 xong resolver |
| **Worker 5 (QA Gate)** | Kiểm thử nghiệm thu Giai đoạn 0 | `Test/` (chạy regression & viết test nhanh xác minh P0) | Chạy cuối cùng làm Gate chốt Phase 0 |

### Checklist Chi tiết Giai đoạn 0

#### Nhóm A — Bảo mật, Git Hygiene & Vận hành (Worker 1)
- [x] **0.1 `[OPS-001][P0]` + `[OPS-020][P3]` Dọn sạch Google OAuth, API Key, hồ sơ `cache_print/` & file rác khỏi Git**
  - **File:** [.gitignore](.gitignore), `client_secret_*.json`, `drive/client_secret_*.json`, `drive_token.json`, `drive_config.json`, `api_key.json`, `ui_cache.dat`, `render_state.dat`, `streamlit_run.log`, `cache_print/`, `core/__pycache__/auth_manager.cpython-314.pyc`, `~$mplate_Form_KNNL.docx`, `cache_print - Shortcut.lnk`, `scratch/`.
  - **Hành động cụ thể:**
    1. Bổ sung vào `.gitignore`: `**/client_secret_*.json`, `drive_token.json`, `drive_config.json`, `service_account*.json`, `api_key.json`, `*.dat`, `*.log`, `cache_print/`, `*.lnk`, `~$*.docx`, `scratch/`, `**/__pycache__/`, `*.pyc`.
    2. Chạy `git rm --cached` cho toàn bộ tệp Google OAuth, `api_key.json` (giữ file cấu hình local trên ổ đĩa để không mất thiết lập hiện tại), `*.dat`, `streamlit_run.log`, `cache_print/`, `**/__pycache__/`, `scratch/`.
    3. Xóa trực tiếp các file rác/OAuth đã bỏ trên đĩa: bản sao `drive/client_secret_*.json`, `client_secret_*.json` (đã bỏ Google OAuth), `drive_token.json`, `core/__pycache__/auth_manager.cpython-314.pyc`, `~$mplate_Form_KNNL.docx`, `cache_print - Shortcut.lnk`.
    4. *(Tùy chọn nếu repo đã push lên Git remote và muốn xóa hẳn khỏi lịch sử commit cũ):* Ghi lại lệnh `git filter-repo --invert-paths --path api_key.json --path drive_token.json --path-glob "*client_secret_*.json" --path cache_print` để người dùng quyết định chạy khi push sạch lịch sử.
  - **Kiểm chứng:** `git ls-files` trả về `0` file khớp `client_secret|drive_token|drive_config|api_key|\.dat$|\.log$|cache_print|auth_manager|\.pyc$`.

- [x] **0.2 `[OPS-003][P0]` Khóa Streamlit chỉ lắng nghe cục bộ `127.0.0.1:2903`**
  - **File:** [run_app.py](run_app.py#L45-L51)
  - **Vấn đề:** Thiếu `--server.address 127.0.0.1` khiến ứng dụng (không còn auth) mở ra toàn mạng LAN `0.0.0.0:2903`.
  - **Hành động cụ thể:** Thêm `"--server.address", "127.0.0.1"` vào danh sách tham số `subprocess.Popen` khởi động Streamlit (cho phép ghi đè qua biến môi trường `QC_AI_BIND_ADDRESS` nếu sau này cần cấu hình riêng).
  - **Kiểm chứng:** Kiểm tra tham số CLI khởi chạy và `netstat -ano | findstr 2903` chỉ lắng nghe `127.0.0.1:2903`.

- [x] **0.3 `[OPS-004][P1]` + `[OPS-009][P1]` Sửa xóa vĩnh viễn Google Drive & neo đường dẫn tuyệt đối `key_manager.py`**
  - **File:** [core/drive_manager.py](core/drive_manager.py#L539-L541), [core/key_manager.py](core/key_manager.py#L12-L13)
  - **Hành động cụ thể:**
    1. Trong `drive_manager.delete_file(service, file_id, permanent=False)`: đổi mặc định sang `service.files().update(fileId=file_id, body={"trashed": True}).execute()`, chỉ gọi `.delete()` khi `permanent=True`.
    2. Trong `core/key_manager.py`: định nghĩa `_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))` và neo `API_KEY_FILE = os.path.join(_BASE_DIR, "api_key.json")`, `MODEL_CONFIG_FILE = os.path.join(_BASE_DIR, "model_config.json")`.
  - **Kiểm chứng:** Unit test mock `delete_file` assert gọi `update(body={"trashed": True})`; import `core.key_manager` từ thư mục CWD khác (`C:\Temp`) vẫn trỏ đúng về thư mục gốc dự án.

#### Nhóm B — Logic Cốt lõi & Xuất Word (Worker 2)
- [x] **0.4 `[CORE-001][P0]` Vá lỗi `DT_XOA` xóa nhầm dòng Định tính kế tiếp (`dinh_tinh_b/d/f`)**
  - **File:** [core/word_exporter.py](core/word_exporter.py#L350-L404)
  - **Vấn đề:** Bảng checkbox nằm lồng trong `<w:tc>` của chính dòng `<w:tr>`, nhưng Step 0b lại xóa thêm dòng `_tbl_rows[_ri + 1]`, làm mất chỉ tiêu Định tính hợp lệ kế tiếp.
  - **Hành động cụ thể:** Khi phát hiện `DT_XOA` ở dòng `_ri`, chỉ xóa chính `_tr_el` đó; chỉ xóa dòng `_ri + 1` trong trường hợp dòng kế tiếp thuần túy là dòng checkbox rỗng không chứa văn bản tiêu đề/nội dung phép định tính nào khác.
  - **Kiểm chứng:** Render in-memory `Template_Form_KNNL.docx` với `dinh_tinh_a="DT_XOA"` và `dinh_tinh_b="Định tính B (IR)"` → xác nhận XML đầu ra còn nguyên nội dung và checkbox của `dinh_tinh_b`.

- [x] **0.5 `[CORE-002][P0]` Vá `safe_json_loads()` không sinh chuỗi rác `": {"` và không làm biến đổi `"true"/"false"/"null"` trong SOP**
  - **File:** [core/doc_processor.py](core/doc_processor.py#L725-L834)
  - **Vấn đề:** Regex fallback cắt sau key nhưng giữ lại `: {`; `ast.literal_eval` replace toàn cục `\btrue\b/\bnull\b` kể cả trong chuỗi SOP tiếng Anh; mảng JSON lỗi bị ép thành dict.
  - **Hành động cụ thể:** Thêm tham số `expected_type: str | None = None` (`"dict"` / `"list"`), viết lại bước sửa JSON bằng state-machine nhận biết chuỗi trong dấu ngoặc kép `"` (bỏ qua replace bên trong string literal, đóng ngoặc cân bằng đúng kiểu), và trả về `None` khi chuỗi bị cắt cụt hỏng nặng để caller kích hoạt retry thay vì nhét `": {"` vào file Word.
  - **Kiểm chứng:** Unit test với: (a) JSON lồng nhau bị cắt cụt giữa chừng, (b) mảng JSON thiếu dấu phẩy, (c) SOP chứa câu `"Verify that value is true and not null"`.

#### Nhóm C — Giao diện UI/UX Chống Mất Dữ liệu (Worker 3)
- [x] **0.6 `[CORE-003][P0]` Gỡ bỏ hành vi tự ghi đè xóa sạch 568 thuốc thử trong `ui_reagent.py`**
  - **File:** [ui_modules/ui_reagent.py](ui_modules/ui_reagent.py#L121-L144)
  - **Hành động cụ thể:** Neo đường dẫn tuyệt đối theo gốc repo; khi `load_reagent_lib()` gặp lỗi đọc/parse trên file đang tồn tại có kích thước `> 0`, **tuyệt đối không gọi `save_reagent_lib(DEFAULT_REAGENTS)`** — thay vào đó hiển thị cảnh báo `st.error()` và sao lưu tệp hỏng sang `.corrupt.<ts>.bak` (chỉ tạo mặc định khi file hoàn toàn chưa tồn tại). Tạm áp dụng ghi qua file tạm + `os.replace()` (sẽ gom về `core/storage.py` ở Phase 1).
  - **Kiểm chứng:** Unit test cho `reagent_library.json` bị lỗi đọc/JSON hỏng, xác nhận dữ liệu gốc không bị ghi đè về 4 mẫu.

- [x] **0.7 `[UI-001][P0]` + `[UI-002][P0]` Vá lỗi mất dữ liệu Card View & rơi chỉ tiêu `AI Quét bù` (`✅ Chọn` → `✅ Chốt`)**
  - **File:** [ui_modules/ui_tcnl.py](ui_modules/ui_tcnl.py#L1056-L1068), [ui_modules/ui_tcnl.py](ui_modules/ui_tcnl.py#L1162-L1244), [ui_modules/ui_tcnl.py](ui_modules/ui_tcnl.py#L1453-L1467), [ui_modules/ui_ho_so.py](ui_modules/ui_ho_so.py#L485-L573), [ui_modules/ui_ho_so.py](ui_modules/ui_ho_so.py#L749-L760)
  - **Hành động cụ thể:**
    1. Đổi `"✅ Chọn": True` thành `"✅ Chốt": True` tại `ui_tcnl.py:1059` (khớp cột lọc tại dòng 1467).
    2. Gán cột UUID bền vững `_row_id` cho từng chỉ tiêu khi khởi tạo DataFrame; dùng `_row_id` làm key widget thay cho `idx` vị trí.
    3. Với các nút áp dụng nhanh (`"⚡ Nghiêm ngặt nhất"`, `"📘 Áp dụng DĐ"`, `"📙 Áp dụng COA"`), dùng callback `on_click` cập nhật đồng thời cả `st.session_state[df_key]` lẫn `st.session_state[widget_key]`.
    4. Loại bỏ việc chụp bản sao `edited_df = df.copy()` ở đầu Card View rồi ghi đè ngược khi bấm Xác nhận (chỉ đọc trực tiếp nguồn chân lý duy nhất `st.session_state[df_key]`).
  - **Kiểm chứng:** Test bấm nút áp dụng nhanh, sửa card cuối, xóa dòng 0, chạy quét bù và bấm chuyển bước → 100% giá trị được bảo toàn.

- [x] **0.8 `[UI-003][P0]` Bọc `html.escape()` chống XSS và chống mất giới hạn `<LOD` / `<NMT` trên giao diện**
  - **File:** [ui_modules/ui_tcnl.py](ui_modules/ui_tcnl.py#L1180-L1417), [ui_modules/ui_ho_so.py](ui_modules/ui_ho_so.py#L506-L705), [ui_modules/ui_quan_ly_ho_so.py](ui_modules/ui_quan_ly_ho_so.py#L719-L968), [ui_modules/ui_reagent.py](ui_modules/ui_reagent.py#L458-L801), [ui_modules/ui_tro_ly.py](ui_modules/ui_tro_ly.py#L660-L664)
  - **Hành động cụ thể:** Bọc toàn bộ chuỗi động (tên chỉ tiêu, giới hạn chuẩn, tên file Drive, nội dung AI) bằng `html.escape(str(val), quote=True)` trước khi đưa vào `unsafe_allow_html=True`; kiểm tra tiền tố `https://` cho mọi thuộc tính `href`.
  - **Kiểm chứng:** Render chuỗi `"<LOD"`, `"<NMT 0.1%"` và `"<script>alert(1)</script>"` hiển thị nguyên văn không bị nuốt chữ và không thực thi script.

#### Nhóm D — Cập nhật Mô hình Google AI & Khắc phục Lỗi AI Nghiêm trọng (Worker 4 + Worker 3)
- [x] **0.9 `[AI-001][P0]` + `[AI-004][P0]` Cập nhật Roster Mô hình Google AI Mới nhất & Sửa lỗi `break` giết xoay vòng API Key**
  - **File:** [model_config.json](model_config.json), [core/key_manager.py](core/key_manager.py#L15-L31), [core/ai_handler.py](core/ai_handler.py#L8-L252), [core/ai_handler.py](core/ai_handler.py#L343-L412)
  - **Hành động cụ thể:**
    1. Cập nhật `model_config.json` & `DEFAULT_MODELS` theo danh sách Google AI mới nhất (`2026-12-09` — xem chi tiết **Phụ lục A**):
       - **Google API:** `gemini-4-neon`, `gemini-4-carbon`, `gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3.5-flash-lite`, `gemini-3.1-pro-preview`, `gemini-3.1-flash-lite`, `gemma-4-31b-it`, `gemma-4-26b-a4b-it`.
       - **Xóa bỏ model đã tắt/deprecated/ảo:** `gemini-1.5-pro`, `gemini-1.5-flash`, `gemini-2.0-flash`, `gemini-2.5-pro`, `gemini-2.5-flash`, `gemini-3.5-pro`, `gemini-3.5-flash`, `gemini-3.7-flash`, tên thiếu hậu tố `gemini-3.1-pro`, và OpenAI `gpt-4-turbo`, `gpt-3.5-turbo`.
       - Giữ map `GOOGLE_MODEL_ALIASES` an toàn cho dữ liệu cũ nếu còn sót (vd `gemini-3.7-flash` → `gemini-3.8-flash`, `gemini-3.1-pro` → `gemini-3.1-pro-preview`, `gemini-1.5-flash` → `gemini-3.5-flash-lite`, `gemini-2.5-pro` → `gemini-4-neon`).
    2. Cập nhật `GOOGLE_FALLBACK_MODELS` thành `["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemma-4-31b-it", "gemma-4-26b-a4b-it"]`.
    3. Vá vòng lặp `call_ai_engine()` (dòng 251) và `call_ai_engine_stream()` (dòng 411): **gỡ bỏ lệnh `break` vô điều kiện**; phân loại lỗi: `401/402/403/429-quota` → chuyển ngay sang **key tiếp theo** của cùng model trước khi hạ bậc model; `404/400-unsupported` → chuyển sang **model fallback**.
  - **Kiểm chứng:** Unit test mock key #1 trả `429`/`402` và key #2 trả kết quả hợp lệ → assert key #2 được gọi và trả về thành công; 100% model trong `model_config.json` & `DEFAULT_MODELS` thuộc danh sách hợp lệ.

- [x] **0.10 `[AI-002][P0]` Tập trung hóa chọn Model theo Tác vụ (`get_default_model_for_task`) & Gỡ bỏ 26+ chuỗi Model Hardcode trong UI**
  - **File:** [core/key_manager.py](core/key_manager.py) (Worker 4/1 tạo helper), sau đó Worker 3 thay thế tại `ui_modules/ui_ho_so.py`, `ui_tcnl.py`, `ui_chi_tieu.py`, `ui_phong_cach.py`, `ui_thu_vien.py`, `ui_tro_ly.py`, `ui_reagent.py`.
  - **Hành động cụ thể:** Tạo `get_default_model_for_task(task_tier: str) -> tuple[str, str]` hỗ trợ 3 tầng (`"reasoning"` → ưu tiên `gemini-4-neon` / `gemini-3.1-pro-preview`, `"extraction"` → `gemini-3.8-flash` / `gemini-4-hydrogen`, `"fast"` → `gemini-3.5-flash-lite`, tự động rơi về key active khả dụng nếu người dùng chỉ có key của model khác). Thay toàn bộ chuỗi `"gemini-1.5-flash"`, `"gemini-2.5-flash"`, `"gemma-4-31b-it"` và `_models[0]` hardcode trong `ui_modules/*`.
  - **Kiểm chứng:** Grep toàn bộ `ui_modules/*.py` cho `"gemini-"` và `"gemma-"` trả về `0` kết quả.

- [x] **0.11 `[AI-008][P0]` + `[AI-009][P0]` Sửa rơi batch TCNL với non-Gemma & Bổ sung luật tu chính USP-NF (`Delete` vs `Add`)**
  - **File:** [core/doc_processor.py](core/doc_processor.py#L839-L1228), [core/doc_processor.py](core/doc_processor.py#L2822-L2859), [core/doc_processor.py](core/doc_processor.py#L3243-L3457) *(Worker 4 thực hiện sau khi Worker 2 chốt `0.5`)*
  - **Hành động cụ thể:**
    1. Trong `tcnl_generate_methods()`: chuẩn hóa kết quả dạng `list` thành `dict` (không gán `raw_res = {}`), **gỡ điều kiện `if "gemma" in model.lower():`** tại dòng 3452 để **mọi model** đều chạy retry cho các chỉ tiêu bị thiếu trong batch, và trả cờ lỗi tường minh nếu vẫn thất bại.
    2. Bổ sung quy tắc bắt buộc vào khối prompt trích xuất & sinh SOP: *"Khi gặp chỉ thị tu chính Dược điển USP-NF (`Delete the following:` / `Change to read:` / `Add the following:`), BỎ QUA HOÀN TOÀN phần nằm trong `Delete the following:` và CHỈ trích xuất/dịch phần hiệu lực mới trong `Add the following:` hoặc `Change to read:`."*
  - **Kiểm chứng:** Unit test mock batch 1 của `gemini-3.8-flash` trả `[]` → assert retry khôi phục đủ chỉ tiêu; kiểm tra prompt chứa quy tắc `Delete the following` / `Add the following`.

#### Nhóm E — Bổ sung Giai đoạn 0: Khắc phục GitHub Updater (`HTTP 429`) & Kết nối lại Google OAuth Theo Từng Thiết Bị (Worker 1 + Worker 3 + Worker 5)
- [x] **0.12 `[HOTFIX-UPDATER][P0]` + `[OPS-017][P2]` + *(một phần `OPS-006`/`OPS-007`/`OPS-016`)* Khắc phục triệt để lỗi cập nhật GitHub `HTTP 429` & gia cố quy trình tải/cài đặt**
  - **File:** [core/updater.py](core/updater.py), [ui_modules/ui_api_key.py](ui_modules/ui_api_key.py), [main.py](main.py), [CapNhat_QC_AI.bat](CapNhat_QC_AI.bat), [Test/test_updater_and_no_2fa.py](Test/test_updater_and_no_2fa.py)
  - **Hành động đã thực hiện:**
    1. Bổ sung `updater_cache.json` (`TTL = 120s`), gửi header `If-None-Match` (`ETag`) xử lý `HTTP 304` (`source="github_api_304"`), đọc `Retry-After`/`X-RateLimit-Reset` và áp dụng cooldown `rate_limited_until`; tự xóa cache khi lưu/xóa PAT.
    2. Khi `api.github.com` trả về `429` hoặc `403` rate-limit, tự động fallback sang GitHub Atom feed (`https://github.com/hoangdanh293/QC-AI/commits/main.atom`, `source="github_atom"`) → `git ls-remote` (`CREATE_NO_WINDOW`, `GIT_TERMINAL_PROMPT=0`, `source="git_ls_remote"`), vẫn bảo toàn thông báo Private repo cho `401`/`404`/`403` phi rate-limit; hiển thị thông báo tiếng Việt rõ ràng kèm hướng dẫn nhập GitHub PAT (`60 → 5,000 req/h`) trong `ui_api_key.py`.
    3. `apply_update()` hỗ trợ tải trực tiếp từ `archive/refs/heads/main.zip` (kiểm tra `zipfile.is_zipfile()`); `apply_update_from_archive_bytes()` bổ sung kiểm tra chống zip-slip (`os.path.commonpath`), tuyệt đối bảo vệ & không ghi đè file bí mật/OAuth cục bộ từng thiết bị, ghi JSON atomic và kiểm tra mã thoát `pip install` (`deps_warning`).
    4. `get_local_version()` so sánh mtime giữa `.git/HEAD` (kèm ref/`packed-refs`) và `app_version.json` không gọi `subprocess`; `main.py` dùng `st.stop()` khi khởi động lại; `CapNhat_QC_AI.bat` kiểm tra `%errorlevel%`.
  - **Kiểm chứng:** `17/17` tests trong `test_updater_and_no_2fa.py` PASS + kiểm thử trực tiếp (live smoke test) trên máy hiện tại xác nhận khi `api.github.com` bị 429, hàm fallback mượt sang `github_atom` và trả `ok=True`, khớp `885bbbd`.

- [x] **0.13 `[OPS-005][P1]` + `[OPS-014][P2]` + `[UI-004][P1]` + *(một phần `OPS-013`/`OPS-015`)* Kết nối lại Google OAuth Theo Từng Thiết Bị (Per-Device Local OAuth) & Gỡ khóa Tab Cài đặt Drive**
  - **File:** [.gitignore](.gitignore), [core/drive_manager.py](core/drive_manager.py), [ui_modules/ui_quan_ly_ho_so.py](ui_modules/ui_quan_ly_ho_so.py), [ui_modules/ui_ho_so.py](ui_modules/ui_ho_so.py), [ui_modules/ui_tcnl.py](ui_modules/ui_tcnl.py), [ui_modules/ui_tro_ly.py](ui_modules/ui_tro_ly.py), [Test/test_drive_oauth.py](Test/test_drive_oauth.py), [Test/test_drive_retry.py](Test/test_drive_retry.py)
  - **Hành động đã thực hiện:**
    1. Gỡ bỏ hoàn toàn khóa chết `st.session_state["api_dek"]`, `ui_cache.dat`, `_verify_drive_password`, `drive_unlock_form`, `set_drive_password_form` mở khóa tab `⚙️ Cài Đặt Drive`, đồng bộ thông báo trỏ đúng tab `🔑 Quản Lý API Keys & Cấu hình`.
    2. Bổ sung `resolve_drive_path()` & `to_relative_drive_path()` neo theo `_BASE_DIR` (mặc định lưu token từng thiết bị tại `drive/drive_token.json`, tự phục hồi đường dẫn ổ đĩa lạ `D:\...`), ghi cấu hình atomic + sao lưu `.corrupt.<ts>.bak`.
    3. Thêm `validate_drive_credentials_bytes()` (kiểm tra khóa `"installed"`/`"web"` hoặc `"service_account"`) và `save_uploaded_credentials()` (`os.path.basename`, lưu vào `drive/`), tích hợp hash-guard `_drive_creds_upload_sha256` chống ghi đè mỗi lần rerun.
    4. Cập nhật `authenticate_drive(oauth_timeout=120, ...)` có `timeout_seconds` tránh treo vô hạn, tự dọn token hỏng khi `RefreshError` (giữ nguyên token khi lỗi mạng tạm thời); thêm `disconnect_drive(clear_token=True)`, `clear_folder_parents_cache()`, `get_connected_account_info()` (hiển thị tên thiết bị + tài khoản Google); vá `_is_descendant` chống vòng lặp vô hạn và sửa escape `\`/`'` + gộp `name_query`/`bfo_query`.
    5. Mở rộng `.gitignore` chặn tuyệt đối `updater_cache.json`, `drive/*.json`, `drive/*.bak`, `**/client_secret*.json`, `**/service_account*.json`, `**/credentials*.json`, `**/drive_token*.json`, `**/drive_config*.json`.
  - **Kiểm chứng:** `12/12` tests trong `test_drive_oauth.py` + `4/4` tests trong `test_drive_retry.py` PASS; `0` tham chiếu `api_dek`/`ui_cache.dat` trong `ui_modules/*.py`; `git check-ignore -v` chặn 8/8 mẫu bí mật cục bộ.

### Cổng Nghiệm thu Giai đoạn 0 (Phase 0 Gate)
```powershell
git ls-files | Select-String -Pattern "client_secret|drive_token|drive_config|api_key\.json|github_token|updater_cache|service_account|credentials.*\.json|\.dat$|\.log$|cache_print|auth_manager|\.pyc$"
python -B -m unittest discover -s Test -p "test_*.py" -v
```
- **Tiêu chí đạt:** Lệnh `git ls-files` đầu tiên ra **0 dòng**; `100%` unit test hiện có + unit test P0 mới pass; `0` hardcode `"gemini-"`/`"gemma-"` & `0` `api_dek` trong `ui_modules/`.
- **Nhật ký Hoàn thành Giai đoạn 0 (`2026-12-09`):**
  - **Commits đã push lên `origin/main` (`https://github.com/hoangdanh293/QC-AI.git`):**
    - `fb5b363`: `chore(security): untrack secrets, OAuth credentials, runtime caches, and junk from git index` (`77 files changed`).
    - `66137fe`: `fix(phase0): harden security bindings, fix P0 data-loss bugs, and update Google AI models` (`16 files changed`, +32 tests trong [test_phase0_hotfixes.py](Test/test_phase0_hotfixes.py)).
    - `885bbbd`: `fix(phase0): resilient GitHub updater (0.12) and per-device Google OAuth (0.13)` (`13 files changed`, +23 tests mới trong [test_updater_and_no_2fa.py](Test/test_updater_and_no_2fa.py), [test_drive_retry.py](Test/test_drive_retry.py), [test_drive_oauth.py](Test/test_drive_oauth.py)).
  - **Kết quả kiểm định độc lập (Post-Push):**
    - `git rev-list --left-right --count main...origin/main` → **`0 0`** (đồng bộ hoàn toàn).
    - `TrackedSensitiveCount` = **0**, `HardcodedModelCount` = **0**, `ApiDekCount` = **0**.
    - `py_compile` trên **37/37** file Python → **0 lỗi**; `reagent_library.json` → **568** mục nguyên vẹn; `api_key.json` cục bộ nguyên vẹn.
    - `python -B -m unittest discover -s Test -p "test_*.py" -v` → **65/65 tests OK** (`9.211s`).
    - Live smoke test `core.updater.check_for_updates(force=True)` → **`ok=True`, `error=None`, `source='github_atom'`, `local_sha == remote_sha == 885bbbd`**.

---

## GIAI ĐOẠN 1 — Ổn định Logic Cốt lõi, Xuất Word OOXML, SDK `google-genai` & Bộ Test Offline

- **Trạng thái:** `✅ Hoàn thành (2026-12-09)` — Commit `e1dfa0b` đã push lên `origin/main`
- **Điều kiện tiên quyết:** Đã nghiệm thu **Giai đoạn 0**.
- **Mục tiêu cốt lõi:**
  1. Chuẩn hóa lưu trữ nguyên tử (`core/storage.py` với `RLock` + `os.replace` + `.bak`) cho toàn bộ 6 thư viện JSON & file cấu hình; làm sạch hoàn toàn lỗi schema/khóa trùng lặp trong `criteria_master.json`, `method_library.json`, `personal_style.json`, `sop_reference_library.json`.
  2. Bảo đảm 100% file Word xuất ra hợp lệ chuẩn OOXML ECMA-376 (không còn `<w:tbl>` rỗng dòng khi đẳng dòng, không vỡ thẻ `<red>` + `<sub>`/`<sup>` song ngữ, không tách nhầm đơn vị `ml/ phút`).
  3. Sửa triệt để các lỗi logic/UI còn lại làm mất thông tin (`ui_ho_so` Lưu Mẫu 0 chỉ tiêu, mất chỉnh sửa `hsnl_yc_N`, ngược thứ tự kéo thả unmapped, `api_dek` khóa Drive, Grid Editor mất cột metadata `_*`, `paste_image_component` cướp focus).
  4. Nâng cấp contract `core/ai_handler.py` hỗ trợ `response_schema`, `ThinkingConfig` chuẩn Gemini 3/4, Gemma 4 native JSON, và fallback PyMuPDF cho nhánh OpenAI.
  5. Xây dựng **bộ kiểm thử tự động offline toàn diện (`Test/test_*.py`)** làm lưới an toàn trước khi tái cấu trúc lớn ở Giai đoạn 2.

> [!NOTE]
> **Cập nhật phạm vi Giai đoạn 1 sau đợt bổ sung `0.12`–`0.13`:** Các mã `OPS-005`, `OPS-014`, `UI-004` và phần OAuth timeout của `OPS-015` đã được kéo sớm và hoàn tất trong Giai đoạn 0 (`885bbbd`). Mục `1.2` ở Giai đoạn 1 chỉ còn hoàn thiện upload `resumable=True` cho file `>1 MB` và transport `httplib2` thread-safe; mục `1.8` chỉ còn kiểm thử/tinh gọn thêm phần `UI-005` nếu cần.

### Phân công Workers — Giai đoạn 1

| Worker | Hạng mục phụ trách | Ranh giới File Độc quyền | Thứ tự hợp nhất |
|---|---|---|---|
| **Worker 1 (Security & Ops)** | `1.1`, `1.2` | `core/storage.py` (mới), `core/key_manager.py`, `core/drive_manager.py`, `core/updater.py` | Bàn giao `core/storage.py` đầu tiên cho Worker 2 & 3 |
| **Worker 2 (Core & Word)** | `1.3`, `1.4`, `1.5`, `1.6`, `1.7` | `core/word_exporter.py`, `core/doc_processor.py`, `core/cache_utils.py` (mới), 6 file `*.json` kiến thức | Hoàn tất xóa hàm trùng `doc_processor.py` trước khi Worker 4 sửa `1.13` |
| **Worker 3 (UI/UX)** | `1.8`, `1.9`, `1.10`, `1.11` | Toàn bộ `ui_modules/*.py`, `core/paste_image_component/index.html` | Nhận `core/storage.py` (Worker 1) & `core/cache_utils.py` (Worker 2) |
| **Worker 4 (Google AI)** | `1.12`, `1.13` | `core/ai_handler.py`, patch `core/doc_processor.py` (sau Worker 2) | Bàn giao contract `response_schema` & `ThinkingConfig` |
| **Worker 5 (QA Gate)** | `1.14` (8 bộ test offline mới + mở rộng 2 bộ test cũ) | `Test/test_*.py` | Độc lập kiểm chứng toàn bộ Giai đoạn 1 |

### Checklist Chi tiết Giai đoạn 1

#### Nhóm A — Lưu trữ Nguyên tử & Cấu hình Drive (Worker 1)
- [x] **1.1 `[OPS-008][P1]` + `[CORE-003][P0-hoàn thiện]` Tạo `core/storage.py` áp dụng ghi JSON nguyên tử cho toàn hệ thống**
  - **File:** `core/storage.py` (mới), [core/key_manager.py](core/key_manager.py), [core/drive_manager.py](core/drive_manager.py), [core/updater.py](core/updater.py)
  - **Hành động cụ thể:** Xây dựng `atomic_write_json(path, data, backup=True)` (dùng `threading.RLock()` theo đường dẫn, ghi file tạm cùng thư mục + `flush()` + `os.fsync()` + `os.replace()` + giữ `.bak`) và `safe_read_json(path, default_factory, allow_overwrite_on_corrupt=False)` (tạo `.corrupt.<ts>.bak` nếu parse lỗi, không tự xóa dữ liệu cũ). Áp dụng thay mọi `open(..., "w")` trong `key_manager.py`, `drive_manager.py`, `updater.py`.
- [x] **1.2 `[OPS-015][P2]` *(phần còn lại — `OPS-005` & `OPS-014` đã xong ở `0.13`)* Nâng cấp upload `resumable=True` và transport thread-safe cho Google Drive**
  - **File:** [core/drive_manager.py](core/drive_manager.py)
  - **Hành động cụ thể:** Chuyển `upload_file()` cho tệp `>1 MB` sang `resumable=True` kèm retry `next_chunk()` và dùng transport thread-safe (per-thread `httplib2` hoặc `AuthorizedSession`) để giảm triệt để `WinError 10054`.

#### Nhóm B — Logic Cốt lõi, Xuất Word & Schema Dữ liệu (Worker 2)
- [x] **1.3 `[CORE-004][P1]` Xóa hàm trùng `tcnl_scan_criteria_and_limits()` (143 dòng chết) & thống nhất quy tắc Định tính**
  - **File:** [core/doc_processor.py](core/doc_processor.py#L2220-L2362), [core/doc_processor.py](core/doc_processor.py#L2735-L3025)
  - **Hành động cụ thể:** Xóa định nghĩa chết `2220–2362`; thống nhất quy tắc tách/gộp Định tính giữa dòng `2841–2843` và `2914` khớp với `tcnl_ai_semantic_reconciliation`; chuyển `_validate_scanned_criteria()` xuống **sau** bước AI Self-Audit để mục quét bù cũng được kiểm tra.
- [x] **1.4 `[CORE-005][P1]` + `[CORE-006][P1]` Sửa lỗi `<w:tbl>` rỗng dòng khi đẳng dòng & parser thẻ lồng `<red>`/`<sub>`/`<sup>` song ngữ**
  - **File:** [core/word_exporter.py](core/word_exporter.py#L7-L50), [core/word_exporter.py](core/word_exporter.py#L113-L257), [core/word_exporter.py](core/word_exporter.py#L304-L340)
  - **Hành động cụ thể:**
    1. Sau khi xóa các `<w:tr>` chứa `GR_XOA`/`DT_XOA`/`XOA_HANG`, nếu bảng `<w:tbl>` còn `0` dòng thì xóa luôn `<w:tbl>` khỏi `<w:tc>` (đảm bảo `<w:tc>` còn ít nhất 1 `<w:p>` theo ECMA-376).
    2. Viết lại `add_formatted_text()` bằng parser đệ quy/stack hỗ trợ thẻ lồng (`<red>` chứa `<sub>`/`<sup>`/`<b>`); thực hiện tách song ngữ **trước** khi bọc `<red>` (hoặc bọc riêng từng vế); siết regex tách `/` thành `r'\s+/\s+'` có loại trừ đơn vị (`ml/ phút`, `methanol/ nước`).
- [x] **1.5 `[CORE-008][P1]` + `[CORE-018][P2]` Làm sạch toàn vẹn 6 cơ sở dữ liệu JSON & sửa sắp xếp ngày mẫu phong cách**
  - **File:** [criteria_master.json](criteria_master.json), [method_library.json](method_library.json), [personal_style.json](personal_style.json), [sop_reference_library.json](sop_reference_library.json), [core/doc_processor.py](core/doc_processor.py#L428-L437)
  - **Hành động cụ thể:** Hợp nhất khóa trùng `"dinh_luong"`, chuẩn hóa 3 ID phương pháp (`hplc`, `dien_di_mao_quan`, `chuan_do`) & 16 `bang_di_kem` ảo, bổ sung `cap_do_phan_muc`; xóa ví dụ `"None": "None"` và sửa `nung_4` thành `str`; thay ký tự điều khiển `\r` trong `personal_style.json` thành `→`; chuẩn hóa key ASCII `gioi_han_kim_loai_nang_BP_A`; parse ngày `DD/MM/YYYY` bằng `datetime.strptime` và sort `reverse=True` để ưu tiên mẫu mới nhất.
- [x] **1.6 `[CORE-009][P1]` + `[CORE-010][P1]` + `[CORE-017][P2]` Bảo vệ cache đa luồng, sửa lỗi bỏ sót chỉ tiêu đối chiếu & false-positive pH/IU**
  - **File:** [core/doc_processor.py](core/doc_processor.py#L13-L174), [core/doc_processor.py](core/doc_processor.py#L2650-L2690), [core/doc_processor.py](core/doc_processor.py#L3149-L3199)
  - **Hành động cụ thể:** Bảo vệ 3 dict cache toàn cục bằng `threading.RLock()` + LRU `maxsize=64`, không cache kết quả lỗi I/O; thay phép khớp token 3 ký tự trong `tcnl_ai_semantic_reconciliation()` bằng so khớp cụm từ chuẩn hóa đầy đủ + alias `criteria_master` + `SequenceMatcher` ngưỡng cao; trong `_validate_scanned_criteria()` loại trừ số đi kèm `°C`/`C`/`%` khỏi kiểm tra pH > 14 và bỏ qua ngưỡng `< 50%` khi đơn vị là `IU/mg`/`UI`.
- [x] **1.7 `[CORE-012][P1]` + `[CORE-019][P2]` Nâng cấp đọc file `.docx` (bảng lồng, header/footer, ảnh) & Tạo `core/cache_utils.py` chống path traversal**
  - **File:** [core/doc_processor.py](core/doc_processor.py#L1247-L1518), `core/cache_utils.py` (mới)
  - **Hành động cụ thể:** Không gửi nhị phân ZIP dưới nhãn `text/plain` khi `.docx` hỏng (trả lỗi tường minh); duyệt đệ quy `cell.tables`, `header`/`footer` và ảnh nhúng; chuẩn hóa `.jpg` → `image/jpeg`. Tạo `core/cache_utils.py` chứa `get_safe_cache_path()` (lọc `os.path.basename` + whitelist ký tự Windows + kiểm tra `commonpath`) và `clean_print_cache()` giới hạn cả số file lẫn tổng dung lượng (`100 MB`).

#### Nhóm C — Sửa lỗi State & Giao diện UI (Worker 3)
- [x] **1.8 `[UI-005][P1]` *(đã xong `UI-004` ở `0.13`)* Kiểm thử toàn diện & khóa chặt đồng bộ Grid Editor bảo toàn cột metadata `_*`**
  - **File:** [ui_modules/ui_ho_so.py](ui_modules/ui_ho_so.py), [ui_modules/ui_tcnl.py](ui_modules/ui_tcnl.py)
  - **Hành động cụ thể:** Bổ sung kiểm thử `AppTest` đầy đủ cho luồng chỉnh sửa Grid Editor → chuyển bước → quay lại xác nhận cột `_recommendation`, `_tightest_limit`, `_status_code` luôn nguyên vẹn.
- [x] **1.9 `[UI-007][P1]` + `[UI-008][P1]` Vá lỗi "Lưu Hồ Sơ Mẫu" 0 chỉ tiêu, bảo toàn `hsnl_yc_N`, khớp SOP và thứ tự kéo thả unmapped**
  - **File:** [ui_modules/ui_ho_so.py](ui_modules/ui_ho_so.py#L778-L937), [ui_modules/ui_ho_so.py](ui_modules/ui_ho_so.py#L1118-L1625), [ui_modules/ui_ho_so.py](ui_modules/ui_ho_so.py#L2119-L2157)
  - **Hành động cụ thể:** Đọc dữ liệu lưu mẫu từ `ho_so_json_data` + `ho_so_hsnl_raw_data`, dùng `ten_thuong_mai` và gọi `invalidate_instruction_cache()` sau khi lưu; thu gom đầy đủ `edit_hsnl_yc` (bỏ dòng gán rỗng 1624) và `edit_crit_name_{k}`; gắn UUID bền vững ở Step 2a cho cả tra cứu `selected_sops` lẫn thứ tự kéo thả `__unmapped_*`.
- [x] **1.10 `[UI-009][P1]` + `[UI-010][P1]` Sửa vòng lặp reset/cướp focus ở `paste_image_component`, thu hẹp xóa `edit_*` & sửa dropdown chọn Provider**
  - **File:** [core/paste_image_component/index.html](core/paste_image_component/index.html#L119-L231), [ui_modules/ui_reagent.py](ui_modules/ui_reagent.py#L659-L858), [ui_modules/ui_chi_tieu.py](ui_modules/ui_chi_tieu.py#L175-L177), [ui_modules/ui_api_key.py](ui_modules/ui_api_key.py#L171-L178)
  - **Hành động cụ thể:** Không gọi `sendValue(null)` khi nhận reset từ parent, bỏ `pasteBox.focus()` tự động khi tải trang, chống spam `setFrameHeight` khi độ cao đổi `<2px`, dọn key động `reagent_uploader_*`; giới hạn tiền tố xóa tại `ui_chi_tieu.py` thành `edit_chi_tieu_`; đưa `selectbox` chọn Nhà cung cấp ra ngoài `st.form` trong `ui_api_key.py`.
- [x] **1.11 Nối `core/storage.py` vào 6 module CRUD JSON & nối `core/cache_utils.py` vào `ui_quan_ly_ho_so.py`**
  - **File:** `ui_modules/ui_reagent.py`, `ui_chi_tieu.py`, `ui_thu_vien.py`, `ui_sop_library.py`, `ui_phong_cach.py`, `ui_ho_so.py`, `ui_quan_ly_ho_so.py`.

#### Nhóm D — Nâng cấp Contract `google-genai` SDK & Nhánh Fallback (Worker 4)
- [x] **1.12 `[AI-003][P1]` + `[AI-005][P1]` + `[AI-006][P1]` + `[AI-007][P2]` + `[AI-012][P2]` Nâng cấp toàn diện `core/ai_handler.py`**
  - **File:** [core/ai_handler.py](core/ai_handler.py)
  - **Hành động cụ thể:**
    1. Bổ sung đầy đủ tham số `files`, `is_json`, `response_schema`, `thinking_level`, `max_output_tokens` cho cả `call_ai_engine`, `call_ai_engine_stream`, `call_ai_engine_parallel` (và lọc `[GIẢI MÃ THẤT BẠI]` ở nhánh stream).
    2. Cấu hình `ThinkingConfig` theo đúng thế hệ: Gemini 3/4 dùng `thinking_level`; chỉ dùng `thinking_budget` nếu còn gọi model 2.5 (tuyệt đối không trộn).
    3. Kiểm tra `finish_reason == MAX_TOKENS` để log cảnh báo/retry tăng token; giải bí danh `resolved_model` **trước** khi tra `get_active_keys()` và kiểm tra `"gemma"`; bật native `system_instruction` & JSON mode cho `gemma-4-*`, không ép dấu `'{'` lên prompt trả mảng.
    4. Nhánh OpenAI: cập nhật danh sách model khả dụng (`gpt-4o`, `gpt-4o-mini`), trích xuất text/ảnh trang PDF qua `pymupdf` thay vì bỏ qua âm thầm, và tắt `json_object` khi prompt cần mảng JSON.
- [x] **1.13 `[AI-010][P1]` Tối ưu lượt quét TCNL tránh chạy thừa AI Self-Audit 2 lượt PDF**
  - **File:** [core/doc_processor.py](core/doc_processor.py#L2967-L3017)
  - **Hành động cụ thể:** Gắn cờ `enable_second_pass_audit: bool = False` (mặc định chỉ tự chạy lượt 2 khi số chỉ tiêu quét được `< 3`, tránh nhân đôi thời gian & chi phí API trên mọi lần quét).

#### Nhóm E — Xây dựng Bộ Test Tự động Offline (Worker 5)
- [x] **1.14 `[OPS-019][P2]` Xây dựng 8 tệp kiểm thử offline mới & mở rộng 2 tệp hiện có**
  - **File mới trong `Test/`:** `test_json_schemas.py`, `test_safe_json_loads.py`, `test_word_exporter.py`, `test_criteria_and_reconciliation.py`, `test_file_ingestion_and_cache.py`, `test_ai_handler.py`, `test_key_manager.py`, `test_ui_state.py`; mở rộng `test_drive_retry.py` & `test_updater_and_no_2fa.py`.

### Cổng Nghiệm thu Giai đoạn 1 (Phase 1 Gate)
```powershell
python -B -m unittest discover -s Test -p "test_*.py" -v
```
- **Tiêu chí đạt:** 100% test offline mới & cũ pass (0 gọi mạng thật); 6 file JSON có `0` khóa trùng & `0` ký tự `\r`; xuất Word đẳng dòng có `0` `<w:tbl>` rỗng & `0` thẻ `&lt;red&gt;`/`&lt;sub&gt;`.
- **Nhật ký Hoàn thành Giai đoạn 1 (`2026-12-09`):**
  - **Commit đã push lên `origin/main` (`https://github.com/hoangdanh293/QC-AI.git`):**
    - `e1dfa0b`: `feat(phase1): atomic storage, OOXML hardening, Google GenAI SDK contracts, UI state fixes & 132 offline tests` (`34 files changed, 4259 insertions(+), 1103 deletions(-)` — gồm `core/storage.py`, `core/cache_utils.py` và 8 tệp unit test mới trong `Test/`).
  - **Giá trị cộng thêm từ Gate 2 Empirical Challenger:** Phát hiện và vá triệt để 3 ca biên OOXML tinh vi trong [core/word_exporter.py](core/word_exporter.py) (bảo toàn `>=1 <w:p>` trong `<w:tc>` khi xóa `XOA_DONG`, cô lập phạm vi bảng lồng trong `BƯỚC 1` tránh xóa nhầm hàng ngoài và giữ nguyên chuỗi `vMerge` hàng ngoài), kèm 3 regression tests trong [Test/test_word_exporter.py](Test/test_word_exporter.py).
  - **Kết quả kiểm định độc lập (Post-Push):**
    - `git rev-list --left-right --count main...origin/main` → **`0 0`** (đồng bộ hoàn toàn).
    - `TrackedSensitiveCount` = **0**, `UiHygieneIssueCount` (`gemini-|gemma-|api_dek|ui_cache.dat`) = **0**.
    - Toàn bộ 6 tệp JSON kiến thức + `model_config.json` → **0 khóa trùng lặp**, **0 ký tự điều khiển `\r`**, `reagent_library.json` nguyên vẹn **568** mục, `api_key.json` cục bộ nguyên vẹn.
    - `py_compile` trên **47/47** file Python → **0 lỗi**.
    - `python -B -m unittest discover -s Test -p "test_*.py" -v` → **132/132 tests OK** (`17.411s`, 100% offline).

---

## GIAI ĐOẠN 2 — Tái cấu trúc Kiến trúc, Mã hóa DPAPI, Updater Rollback, Gỡ API Sắp hết hạn & Context Caching

- **Trạng thái:** `✅ Hoàn thành (2026-12-09)` — Commit `a5738c6` đã push lên `origin/main`
- **Điều kiện tiên quyết:** Đã nghiệm thu **Giai đoạn 1** (bắt buộc có bộ test offline bảo vệ trước khi tách module!).
- **Mục tiêu cốt lõi:**
  1. Gỡ bỏ hoàn toàn các API Streamlit sắp hết hạn (`st.components.v1.html` trước hạn **`2026-06-01`**, 76 lời gọi `use_container_width`), diệt rò rỉ `MutationObserver` & 10,192 dòng cảnh báo trong `streamlit_run.log`.
  2. Tách các God module (`doc_processor.py` 3,595 dòng → `core/processing/*`; rút gọn `ui_ho_so.py`, `ui_tcnl.py`, `ui_phong_cach.py`) và cắt đứt 100% circular import `ui_ho_so ↔ ui_tcnl`.
  3. Thay cơ chế mã hóa passphrase tĩnh (`OPS-002`) bằng **Windows DPAPI (`CryptProtectData`) / OS Keyring**; nâng cấp `updater.py` có staging/rollback & kiểm tra `pip install`; sửa rò rỉ log handle & boot polling ở `run_app.py`; ghim phiên bản `requirements.txt`.
  4. Tách riêng 4 bộ biến HPLC & hỗ trợ vượt ngưỡng 29 dòng HSNL trong `Template_Form_KNNL.docx`; hoàn thiện `word_exporter.py` (không làm biến đổi `json_data`, xóa `*Theme`, giữ cỡ chữ header/footer).
  5. Bật **Gemini Files API + Context Caching** (explicit + Gemini 4 SSD implicit caching) giảm >70% token lặp lại trên bộ prompt `72,890` ký tự.

### Phân công Workers — Giai đoạn 2

| Worker | Hạng mục phụ trách | Ranh giới File Độc quyền | Thứ tự hợp nhất |
|---|---|---|---|
| **Worker 1 (Security & Ops)** | `2.1`, `2.2`, `2.3`, `2.4` | `core/key_manager.py`, `core/crypto_utils.py`, `core/updater.py`, `core/drive_manager.py`, `run_app.py`, `main.py`, `core/version.py` (mới), `requirements.txt`, `CaiDat_ThuVien.bat`, `HuongDan_VanHanh.md`, `Read me.txt` | Sửa `main.py` sau khi Worker 2 & 3 cắt circular import & tách state |
| **Worker 2 (Core & Word)** | `2.5`, `2.6`, `2.7` | `core/processing/*` (8 module con mới), `core/doc_processor.py` (shim <150 dòng), `core/word_exporter.py`, `core/decision_module.py` (xóa), `Template_Form_KNNL.docx` | Hoàn tất tách `core/processing/*` trước khi Worker 3 & 4 nối vào |
| **Worker 3 (UI/UX)** | `2.8`, `2.9`, `2.10` | `core/ui_theme.py`, `core/custom_components.py` (mới), `core/drag_drop_component/*`, toàn bộ `ui_modules/*.py` | Nối vào `core/processing/*` sau Worker 2 |
| **Worker 4 (Google AI)** | `2.11` | `core/ai_handler.py`, `core/processing/prompt_builders.py` (sau Worker 2) | Bật Files API + Context Caching trên kiến trúc đã tách |
| **Worker 5 (QA Gate)** | AST cycle check, test DPAPI/Updater/LogRotation/HPLC/UI | `Test/test_run_app.py` (mới) & mở rộng regression suite | Gate kiểm định cuối Phase 2 |

### Checklist Chi tiết Giai đoạn 2

#### Nhóm A — Bảo mật DPAPI, Updater An toàn & Chuẩn hóa Vận hành (Worker 1)
- [x] **2.1 `[OPS-002][P0]` + `[OPS-021][P3]` Nâng cấp mã hóa API Key sang Windows DPAPI / Keyring & dọn mã chết**
  - **File:** [core/key_manager.py](core/key_manager.py#L35-L58), [core/key_manager.py](core/key_manager.py#L166-L192), [core/crypto_utils.py](core/crypto_utils.py), `core/_cache_config.py`, `core/_fmt_helpers.py`, `core/_ui_defaults.py`
  - **Hành động cụ thể:** Dùng Windows DPAPI (`win32crypt` / `ctypes` `CryptProtectData` theo tài khoản Windows hoặc `keyring`) để bảo vệ DEK ngẫu nhiên sinh riêng cho từng máy; tự động di chuyển mượt các key đang lưu theo định dạng cũ trong lần mở đầu tiên; xóa chuỗi passphrase cứng, salt XOR hình thức và các hàm `_session_dek` không còn caller.
- [x] **2.2 `[OPS-006][P1]` + `[OPS-007][P1]` + `[OPS-017][P2]` Gia cố `core/updater.py` với staging, chống zip-slip, rollback & `pip install` an toàn**
  - **File:** [core/updater.py](core/updater.py#L52-L519)
  - **Hành động cụ thể:** Kiểm tra `os.path.commonpath` từ chối entry `../`; sao lưu các file sắp bị ghi đè sang thư mục staging và rollback nguyên trạng nếu lỗi `PermissionError`; kiểm tra `proc.returncode != 0` khi chạy `pip install` (hoặc tạo cờ `pending_pip_install.flag` để `run_app.py` cài đặt trước khi Streamlit khóa `.pyd`/`.dll`); ưu tiên `.git/HEAD` khi chạy trong repo Git sạch.
- [x] **2.3 `[OPS-010][P1]` + `[OPS-013][P2]` + `[OPS-016][P2]` + `[OPS-018][P2]` + `[OPS-023][P3]` Vá `run_app.py`, `main.py`, cache Drive & bỏ bare `except:`**
  - **File:** [run_app.py](run_app.py), [main.py](main.py), `core/version.py` (mới), [core/drive_manager.py](core/drive_manager.py#L365-L455)
  - **Hành động cụ thể:** Đóng `log_file` trong `finally` và xoay vòng `streamlit_run.log` khi vượt `2 MB` (giữ 3 bản); thay `time.sleep(2)` bằng polling cổng tối đa `20s`, đợi cổng đóng hẳn khi restart và hiện `MessageBoxW` nếu Streamlit thoát sớm; chuyển `APP_VERSION` sang `core/version.py`, đổi `main.py:91` sang `st.stop()`, đưa state `ui_ho_so` về đúng module; giới hạn TTL/size `_FOLDER_PARENTS_CACHE` + thêm `visited: set[str]` trong `_is_descendant()`; thay toàn bộ `except: pass` bằng ngoại lệ cụ thể + `logging`.
- [x] **2.4 `[OPS-012][P2]` + `[OPS-022][P3]` Ghim phiên bản `requirements.txt`, dọn `.bat` & hợp nhất tài liệu vận hành**
  - **File:** [requirements.txt](requirements.txt), [CaiDat_ThuVien.bat](CaiDat_ThuVien.bat), [HuongDan_VanHanh.md](HuongDan_VanHanh.md), [Read me.txt](Read%20me.txt)
  - **Hành động cụ thể:** Ghim phiên bản tương thích (`~=`) đã kiểm chứng trên Python `3.14`; xóa danh sách gói nhân đôi trong `CaiDat_ThuVien.bat` (chỉ gọi `pip install -r requirements.txt` kèm kiểm tra `%errorlevel%`); hợp nhất `HuongDan_VanHanh.md` (xóa bản `.txt` trùng lặp, cập nhật bỏ 2FA/OAuth, mô hình Gemini 4 và Python 3.14).

#### Nhóm B — Tách Module Lõi & Hoàn thiện Template Word (Worker 2)
- [x] **2.5 `[OPS-011][P1]` + `[CORE-015][P2]` + `[CORE-013][P2]` Tách `core/doc_processor.py` thành `core/processing/*` & hợp nhất 1 `CriteriaMatcher` duy nhất**
  - **File:** `core/processing/` (`prompt_builders.py`, `json_repair.py`, `file_ingestion.py`, `criteria_matcher.py`, `style_cache.py`, `hsnl_extractor.py`, `tcnl_scanner.py`, `tcnl_reconciler.py`), [core/doc_processor.py](core/doc_processor.py) (shim re-export <150 dòng), xóa [core/decision_module.py](core/decision_module.py).
  - **Hành động cụ thể:** Gom 4 hàm khớp chỉ tiêu về 1 `CriteriaMatcher` duy nhất lọc `cap_do_phan_muc in (1, 2)` và sửa map `"ph" -> "do_pH"`; tích hợp `pymupdf` (`fitz`) vào `file_ingestion.py` cho tách text & render trang PDF (xem xét tinh gọn `easyocr` khỏi cài đặt mặc định nếu không dùng OCR cục bộ).
- [x] **2.6 `[CORE-007][P1]` + `[CORE-011][P1]` + `[CORE-020][P3]` Nâng cấp `Template_Form_KNNL.docx` tách 4 bảng HPLC, hỗ trợ >29 dòng HSNL & sửa chính tả**
  - **File:** [Template_Form_KNNL.docx](Template_Form_KNNL.docx), [core/word_exporter.py](core/word_exporter.py)
  - **Hành động cụ thể:** Đặt biến riêng cho Định lượng HPLC (`dl_*`) và 3 bảng Tạp chất (`tc1_*`, `tc2_*`, `tc3_*`), gỡ `{{ tap_chat_hplc_b }}` thừa khỏi r132/r134; xóa `{{ hsnl_gh_N }}` trùng ở cột 1 và nhân bản dòng bảng động (bỏ trần cứng 29 dòng); sửa lỗi chính tả `"Mất khố lượng do làm khô"` → `"Mất khối lượng do làm khô"`; bỏ đường dẫn debug chết `d:\Phieu_KNNL_AI\ai_error_debug.txt`.
- [x] **2.7 `[CORE-014][P2]` + `[CORE-016][P2]` Hoàn thiện `word_exporter.py` không đột biến input, xóa `*Theme`, giữ cỡ chữ Header/Footer & vá regex đơn vị**
  - **File:** [core/word_exporter.py](core/word_exporter.py)
  - **Hành động cụ thể:** Dùng `copy.deepcopy(json_data)`; xóa các thuộc tính `w:*Theme` khi ép Times New Roman; không ép `size=26` / co `75%` lên Header/Footer; thay 7 khối `except Exception: pass` bằng `logging`; dùng lookbehind `(?<=\d|\s)` cho `60oC`, `10ul`, `1600cm-1`, lọc `**` đầu dòng và tách chuỗi sentinel `"LỖI_HỆ_THỐNG"` khỏi nội dung SOP.

#### Nhóm C — Hiện đại hóa Streamlit 1.58+, CSS & Components (Worker 3)
- [x] **2.8 `[UI-006][P1]` + `[UI-012][P2]` Di chuyển khỏi `st.components.v1.html` (trước `2026-06-01`), diệt rò rỉ `MutationObserver` & bỏ 76 `use_container_width`**
  - **File:** [ui_modules/ui_tro_ly.py](ui_modules/ui_tro_ly.py), `core/custom_components.py` (mới), toàn bộ `ui_modules/*.py`.
  - **Hành động cụ thể:** Chuyển JS/CSS trợ lý nổi sang `st.html(..., unsafe_allow_javascript=True)` hoặc `st.components.v2.component`; disconnect `MutationObserver` cũ và chỉ quan sát container trợ lý; cô lập CSS popover theo class riêng và bọc bằng `@st.fragment` (bỏ `st.rerun()` thừa sau `write_stream`); tập trung `declare_component` vào `core/custom_components.py`; thay 76 `use_container_width=True` thành `width="stretch"`.
- [x] **2.9 `[UI-011][P2]` + `[OPS-011][P1]` Cắt đứt vòng lặp import `ui_ho_so ↔ ui_tcnl` & rút gọn các module UI lớn**
  - **File:** `ui_modules/ui_ho_so.py`, `ui_modules/ui_tcnl.py`, `ui_modules/ui_phong_cach.py`, `ui_modules/ui_reagent.py`
  - **Hành động cụ thể:** Chuyển toàn bộ logic NLP/fuzzy matching (740+ dòng) và DOCX/OMML parser (420 dòng) sang `core/processing/*`; mọi file `ui_modules/*.py` chỉ import một chiều xuống `core/`.
- [x] **2.10 `[UI-013][P2]` + `[UI-014][P2]` + `[UI-017][P3]` Sửa CSS selector `stColumn`, chuẩn tương phản WCAG AA, vá `drag_drop_component` & dọn file thừa**
  - **File:** [core/ui_theme.py](core/ui_theme.py), [core/drag_drop_component/index.html](core/drag_drop_component/index.html)
  - **Hành động cụ thể:** Đổi selector `column` → `stColumn`, cô lập `.qc-card`, tăng độ đậm chữ tối thiểu `#525866` (≥4.5:1), bỏ `@import` Google Fonts gây chậm mạng nội bộ, escape `render_kpi_card`; trong `drag_drop_component` dùng `e.currentTarget.dataset`, giữ tập card đang mở rộng qua rerun, escape `'`, và xóa 4 file dev thừa (`inspect_template.py`, `inspection*.txt`, `test_scaled.docx`).

#### Nhóm D — Gemini Files API & Context Caching (Worker 4)
- [x] **2.11 `[AI-011][P1]` Triển khai Files API + Context Caching cho 72,890 ký tự hướng dẫn tĩnh & PDF đầu vào**
  - **File:** [core/ai_handler.py](core/ai_handler.py), `core/processing/prompt_builders.py`
  - **Hành động cụ thể:** Upload PDF một lần theo khóa `(sha256(file_bytes), api_key_hash)` qua `client.files.upload` (tự fallback `Part.from_bytes` khi xoay key); gom khối hướng dẫn tĩnh (`~20K` tokens) làm prefix bất biến ở đầu `system_instruction` để kích hoạt đồng thời `client.caches.create(ttl="600s")` và **Gemini 4 SSD Implicit Caching**; gỡ bỏ ví dụ riêng Folic Acid hardcoded tại `SOP_FORMATTING_GUIDELINES:1141-1142` và sửa đánh số mục 5 trùng.

### Cổng Nghiệm thu Giai đoạn 2 (Phase 2 Gate)
```powershell
python -B -m unittest discover -s Test -p "test_*.py" -v
```
- **Tiêu chí đạt:** AST import check xác nhận `0` circular import & `0` cross-import giữa `ui_modules/*.py`; `0` `st.components.v1.html` và `0` `use_container_width`; `streamlit_run.log` sạch cảnh báo deprecation; API key bọc bằng DPAPI; benchmark xác nhận giảm >70% input token lặp lại.
- **Nhật ký Hoàn thành Giai đoạn 2 (`2026-12-09`):**
  - **Commit đã push lên `origin/main` (`https://github.com/hoangdanh293/QC-AI.git`):**
    - `a5738c6`: `refactor(phase2): DPAPI encryption, updater rollback, core/processing split, HPLC/HSNL template, Streamlit 1.58 migration & Gemini caching` (`59 files changed, 10039 insertions(+), 7321 deletions(-)` — 15 file mới gồm `core/processing/*`, `core/version.py`, `core/custom_components.py`, `Test/test_run_app.py`; 35 file sửa; 9 file rác/chết đã xóa).
  - **Giá trị cộng thêm từ Gate 2 (3 Reviewers + 2 Empirical Challengers):** Phát hiện và vá thêm 4 ca biên thực nghiệm trước khi push (`get_active_keys()` & `ui_api_key.py` tự migrate mượt key `"enc:"` sang `"dpapi:"`, xử lý `api_key.json` hỏng trộn lẫn, phục hồi `404`/`403` Context Caching khi stream & bypass Gemma, và bảo toàn `w:sz` trên mọi `<w:r>` kể cả run docxtpl trong Header/Footer của cả `Template_Form_KNNL.docx` lẫn `Template_Form_TCNL.docx`).
  - **Kết quả kiểm định độc lập (Post-Push):**
    - `git rev-list --left-right --count main...origin/main` → **`0 0`** (đồng bộ hoàn toàn).
    - `TrackedSensitiveCount` = **0**; `core/drag_drop_component/` chỉ còn duy nhất `index.html`.
    - `py_compile` trên **57/57** file Python → **0 lỗi**; `core/doc_processor.py` rút gọn còn **73 dòng** (`<150`); `core/decision_module.py` đã xóa.
    - Kiểm tra AST: **`0` circular imports**, **`0` cross-UI imports**, **`0` bare `except:` / silent `except Exception: pass`**.
    - Kiểm tra Streamlit 1.58 & Hygiene: **`0` `st.components.v1.html`**, **`0` `use_container_width`**, **`0` `gemini-`/`gemma-`/`api_dek`**, **`0` rò rỉ Folic Acid** trong `prompt_builders.py`.
    - `python -B -m unittest discover -s Test -p "test_*.py" -v` → **172/172 tests OK** (`27.998s`, 100% offline).
    - `reagent_library.json` nguyên vẹn **568** mục; `api_key.json` cục bộ nguyên vẹn.

---

## GIAI ĐOẠN 3 — Nâng cấp UX Kiểm nghiệm viên, Cài đặt Định tuyến Mô hình (Ưu tiên/Dự phòng), Đo Token, Realtime Monitor, Auto-Restart, Benchmark Chuẩn & Tối ưu Chi phí Token

- **Trạng thái:** `✅ Hoàn thành (2026-12-09)` — Commits `24066c5`, `cacf396`, `3b9a735`, `5a85f43`, `e97bd6e`, `cce50e0` đã push lên `origin/main`
- **Điều kiện tiên quyết:** Đã nghiệm thu **Giai đoạn 2** (`a5738c6`).
- **Mục tiêu cốt lõi:**
  1. Đưa quy trình kiểm duyệt **Review-by-Exception 3 Màu** và **Visual Row-Matcher (xem ảnh trang PDF gốc song song)** vào ứng dụng Desktop Python hiện tại (kế thừa các điểm sáng UX mà không cần viết lại sang Cloudflare).
  2. Tối ưu trải nghiệm thao tác hằng ngày của kiểm nghiệm viên (Stepper 4 bước thu gọn có nút Quay lại, xác nhận trước khi Làm mới, tải file 1-click, bỏ `time.sleep()` làm đơ UI).
  3. **Biến Ma trận Định tuyến Mô hình Theo Tác vụ QC (Bảng A.2) thành cài đặt linh hoạt trên giao diện:** Cho phép chọn hồ sơ sử dụng (*Cân bằng / Tiết kiệm / Chính xác tối đa / Tùy chỉnh*), đặt **Mô hình ưu tiên (#1)** và **Chuỗi mô hình dự phòng (#2 → #3 → #4)** riêng cho từng Tầng tác vụ (`Tier 1–4`), bật/tắt tự động dự phòng & dự phòng chéo nhà cung cấp (`Google API ↔ DeepSeek / OpenAI` — hỗ trợ sẵn **DeepSeek** `deepseek-flash` & `deepseek-v4-pro`), chỉnh `thinking_level` / `max_output_tokens`.
  4. **Đo lường & thống kê chính xác lượng Token đã sử dụng theo từng mô hình:** Ghi nhận `input`, `cached_input` (đo trực tiếp hiệu quả Context Caching), `output`, `thinking` tokens và số lượt gọi / fallback từ `usage_metadata` (Google) & `usage` (DeepSeek/OpenAI) trên cả chế độ thường lẫn streaming; hiển thị Dashboard trực quan, **ngưỡng cảnh báo token/tháng trực quan (không chặn công việc)** + xuất CSV.
  5. Phục hồi & chuẩn hóa toàn bộ bộ đánh giá chất lượng AI (`Test/` benchmark + LLM-as-a-Judge không cắt chuỗi).

> [!IMPORTANT]
> **Nguyên tắc thiết kế & Tương thích ngược cho `3.5`–`3.7`:**
> - **Tách tệp cấu hình riêng (`model_routing_config.json`) & nhật ký cục bộ (`token_usage.json`):** Không thay đổi schema `{provider: [models]}` của `model_config.json` (bảo toàn 100% `172` tests hiện có và logic `smart_merge_model_config`). Cả hai tệp mới được ghi nguyên tử qua `core/storage.py`, chặn trong `.gitignore` và bảo vệ trong `core/updater.py` (`PROTECTED_FILES`) để không đẩy lên Git hay bị ghi đè khi cập nhật phiên bản.
> - **Không làm gián đoạn luồng AI:** Toàn bộ cơ chế ghi token (`core/token_tracker.py`) chạy thread-safe dưới `RLock`, bọc `try/except` ghi log nhẹ, không bao giờ làm lỗi lời gọi AI ngay cả khi phản hồi thiếu `usage_metadata`.

```mermaid
flowchart TD
    UI["Tab 3: Uu tien & Du phong Mo hinh (ui_api_key.py)"] -->|atomic_write_json| RC["model_routing_config.json (4 Presets + Tier 1-4)"]
    RC --> MR["core/model_routing.py (Resolver & Fallback Chain)"]
    MR --> KM["core/key_manager.py (get_default_model_for_task)"]
    MR --> AH["core/ai_handler.py (call_ai_engine / _stream / _parallel)"]
    AH -->|usage_metadata & OpenAI usage| TT["core/token_tracker.py (Thread-Safe Recorder)"]
    TT -->|atomic_write_json| TU["token_usage.json (Summary + 90-day Daily + Recent 100)"]
    TU --> DASH["Tab 4: Thong ke Token & Chi phi (KPI + Chart + CSV)"]
```

### Phân công Workers — Giai đoạn 3

| Worker | Hạng mục phụ trách | Ranh giới File Độc quyền | Thứ tự hợp nhất |
|---|---|---|---|
| **Worker 1 (Ops & Bảo vệ cấu hình)** | Bảo vệ `model_routing_config.json` & `token_usage.json` | `.gitignore`, `core/updater.py` (`PROTECTED_FILES` / `ARCHIVE_NEVER_SEED`) | Chạy song song ngay |
| **Worker 4 (Google AI, Routing & Telemetry)** | `3.5`, `3.6`, `3.3`, `3.4` | `core/model_routing.py` *(mới)*, `core/token_tracker.py` *(mới)*, `core/key_manager.py`, `core/ai_handler.py`, `core/processing/hsnl_extractor.py`, `core/processing/tcnl_scanner.py`, `core/processing/tcnl_reconciler.py`, `Test/test_*_benchmark.py`, `Test/benchmark_api_speed.py`, `Test/evaluate_translation_quality.py` | Bàn giao `core/model_routing.py` & `core/token_tracker.py` cho Worker 3 |
| **Worker 3 (UI/UX & Dashboard)** | `3.1`, `3.2`, `3.7` | `ui_modules/ui_api_key.py`, `ui_modules/ui_ho_so.py`, `ui_modules/ui_tcnl.py`, `ui_modules/ui_quan_ly_ho_so.py`, `ui_modules/ui_tro_ly.py`, `core/ui_theme.py`, các `ui_modules/*.py` (gỡ `time.sleep`) | Chạy `3.1`–`3.2` song song; nối `3.7` sau khi Worker 4 xong contract `3.5`–`3.6` |
| **Worker 5 (QA Gate)** | Viết `Test/test_model_routing_and_tokens.py` + test UI Phase 3 & Gate 1/2 | `Test/` | Chạy cuối cùng làm Gate chốt Phase 3 |

### Checklist Chi tiết Giai đoạn 3

#### Nhóm A — Nâng cấp UX Kiểm nghiệm viên (Worker 3)
- [x] **3.1 `[UI-015][P2]` Triển khai Review-by-Exception 3 Màu, Dual PDF Image Inspector & Stepper 4 Bước**
  - **File:** [ui_modules/ui_ho_so.py](ui_modules/ui_ho_so.py), [ui_modules/ui_tcnl.py](ui_modules/ui_tcnl.py), [core/ui_theme.py](core/ui_theme.py)
  - **Hành động cụ thể:**
    1. Gắn bộ lọc 3 màu rõ ràng cho bảng đối chiếu: `🔴 Ngoại lệ / COA nới lỏng / Thiếu chỉ tiêu`, `🟡 Cần rà soát / Khác biệt số liệu thực tế`, `🟢 Khớp chuẩn 100%` kèm nút **"Nhảy tới ngoại lệ chưa xử lý tiếp theo"**.
    2. Nâng cấp Dual Inspector dùng `pymupdf` (helper đã tích hợp trong `core/processing/file_ingestion.py`) render ảnh trang PDF gốc (và hiển thị trực tiếp ảnh COA/MOA scan) song song cho cả 4 nguồn (`Dược điển`, `TCNL`, `COA`, `MOA`).
    3. Bọc quy trình 4 bước trong Stepper có thể thu gọn + nút Quay lại không mất state + hộp thoại xác nhận trước khi bấm Làm mới; đồng bộ chọn model hiện hành giữa Bước 1 và Bước 2/3 (mặc định ăn theo cấu hình định tuyến ở `3.5` và cho phép ghi đè thủ công cho phiên đó).
- [x] **3.2 `[UI-016][P2]` Gỡ bỏ `split-<div>`, tải file 1-click, TTL cache Drive & bỏ `time.sleep()` chặn UI**
  - **File:** [ui_modules/ui_quan_ly_ho_so.py](ui_modules/ui_quan_ly_ho_so.py), các `ui_modules/*.py`
  - **Hành động cụ thể:** Thay mở/đóng `<div>` rời bằng `st.container(border=True)`; dùng `st.download_button` trực tiếp (1 click); thêm TTL `60s` cho cache danh sách thư mục Drive trên UI; thay toàn bộ `time.sleep(0.5–1.5)` bằng `st.toast()` / flash state.

#### Nhóm B — Định tuyến Ưu tiên/Dự phòng Mô hình & Đo lường Token Theo Mô hình (Worker 4 + Worker 1 + Worker 3)
- [x] **3.5 `[FEAT-ROUTING]` Hệ thống Cài đặt Mức độ Ưu tiên & Chuỗi Dự phòng Mô hình Theo Tác vụ QC (Tùy biến Bảng A.2)**
  - **File:** `core/model_routing.py` *(mới)*, [core/key_manager.py](core/key_manager.py), [core/ai_handler.py](core/ai_handler.py), `core/processing/hsnl_extractor.py`, `core/processing/tcnl_scanner.py`, `core/processing/tcnl_reconciler.py`, [.gitignore](.gitignore), [core/updater.py](core/updater.py)
  - **Thiết kế kỹ thuật chi tiết:**
    1. Tạo `core/model_routing.py` quản lý tệp cục bộ `model_routing_config.json` (ghi/đọc nguyên tử qua `core/storage.py`) với 4 **Preset 1-click**:
       - `balanced` *(Mặc định theo Bảng A.2)*: Tier 1 `gemini-4-neon` (`3.1-pro-preview` → `4-hydrogen` → `3.8-flash`), Tier 2 `gemini-3.8-flash` (`4-hydrogen` → `3.6-flash` → `gemma-4-31b-it`), Tier 3 `gemini-3.5-flash-lite` (`3.1-flash-lite` → `3.8-flash` → `gemma-4-26b-a4b-it`), Tier 4 `gemma-4-31b-it` (`gemma-4-26b-a4b-it`).
       - `economy` *(Tiết kiệm / Hạn mức thấp)*: ưu tiên `gemini-3.8-flash` / `gemini-3.5-flash-lite` / `gemma-4-*`, giảm `thinking_level` xuống `minimal`/`low`.
       - `max_accuracy` *(Chính xác tối đa cho chuyên luận khó)*: Tier 1 `gemini-4-carbon` → `gemini-4-neon`, Tier 2 `gemini-4-hydrogen` → `gemini-3.8-flash`, `thinking_level="high"/"medium"`.
       - `custom` *(Tùy chỉnh thủ công)*: tự chuyển khi người dùng chỉnh tay bất kỳ mô hình chính, chuỗi dự phòng hoặc tham số nào.
    2. Cho phép cấu hình 2 công tắc toàn cục: `enable_auto_fallback` (bật/tắt tự hạ bậc sang mô hình dự phòng khi hết quota/lỗi) và `allow_cross_provider_fallback` (mặc định **`False`**; bật khi người dùng có thêm key **DeepSeek** hoặc **OpenAI** và muốn dự phòng chéo nhà cung cấp).
    3. **Tích hợp sẵn nhà cung cấp dự phòng tiềm năng `DeepSeek` (tương thích 100% SDK `openai==2.40.0` sẵn có — `base_url="https://api.deepseek.com"`, 0 thư viện mới):**
       - Thêm `"DeepSeek": ["deepseek-flash", "deepseek-v4-pro"]` vào `DEFAULT_MODELS`, `model_config.json`, `ui_api_key.py` (dropdown Provider) và `core/ai_handler.py` (tái dùng nhánh OpenAI-compatible + PyMuPDF PDF extractor).
       - **Quy tắc an toàn đa phương thức cho DeepSeek:** `deepseek-flash` (`DeepSeek-V4.1-Flash`, 1M context, **hỗ trợ Vision**, giá rất rẻ ~\$0.003–\$0.006/1M cache hit, ~\$0.15–\$0.30/1M input) dùng được cho cả PDF scan/ảnh; `deepseek-v4-pro` (1M context, **thuần văn bản — không hỗ trợ Vision**) chỉ dùng cho suy luận văn bản/đối chiếu — nếu tác vụ có ảnh/PDF scan tự động chuyển an toàn sang `deepseek-flash` để tránh lỗi API.
    4. Cập nhật `get_default_model_for_task(task_tier, provider_preference=None)` đọc thứ tự ưu tiên `[primary] + fallbacks` từ `core/model_routing.py` (chọn ứng viên đầu tiên đang có API key active; tự rơi về cấu hình mặc định nếu chưa có file `model_routing_config.json`).
    5. Cập nhật `call_ai_engine()`, `call_ai_engine_stream()`, `call_ai_engine_parallel()` nhận thêm tham số tùy chọn `task_tier: str | None = None` và `fallback_models: list | None = None` (mặc định `None` giữ tương thích ngược 100%). Khi có `task_tier`, tự động lấy chuỗi dự phòng + `thinking_level`/`max_output_tokens` mặc định của Tier đó; đấu nối `task_tier` tương ứng tại `tcnl_reconciler.py` (`"reasoning"`), `hsnl_extractor.py` & `tcnl_scanner.py` (`"extraction"`), `translate_text_*` & `ui_tro_ly.py` (`"fast"`).
    6. Thêm `model_routing_config.json` vào `.gitignore` và `PROTECTED_FILES`/`ARCHIVE_NEVER_SEED` của `core/updater.py`.
  - **Kiểm chứng:** Unit test chuyển 4 Preset, lưu/tải atomic, xác minh `get_default_model_for_task` đổi ngay theo thứ tự ưu tiên người dùng cài đặt, `call_ai_engine(task_tier="reasoning")` dùng đúng chuỗi dự phòng Tier 1, tắt fallback khi `enable_auto_fallback=False`, và test nhánh `DeepSeek` (`base_url`, Vision guard `deepseek-v4-pro` → `deepseek-flash` khi có ảnh).

- [x] **3.6 `[FEAT-TOKENS]` Hệ thống Đo lường & Lưu trữ Lượng Token Đã Sử Dụng Theo Từng Mô Hình (`core/token_tracker.py`)**
  - **File:** `core/token_tracker.py` *(mới)*, [core/ai_handler.py](core/ai_handler.py), [.gitignore](.gitignore), [core/updater.py](core/updater.py)
  - **Thiết kế kỹ thuật chi tiết:**
    1. Trích xuất chính xác từ phản hồi SDK trong `core/ai_handler.py`:
       - **Google (`google-genai==2.7.0`):** Đọc `usage_metadata` từ `response` (non-stream) và chunk cuối (stream) gồm `prompt_token_count`, `candidates_token_count`, `cached_content_token_count`, `thoughts_token_count`, `total_token_count`.
       - **OpenAI & DeepSeek (`openai==2.40.0`):** Đọc `response.usage` (`prompt_tokens`, `completion_tokens`, `total_tokens`, `prompt_tokens_details.cached_tokens` / `prompt_cache_hit_tokens` của DeepSeek, `completion_tokens_details.reasoning_tokens`); với stream truyền `stream_options={"include_usage": True}` (tự bỏ qua an toàn nếu endpoint/mock không hỗ trợ).
    2. Ghi nhận đúng theo **`actual_model` đã thực thi thành công** (kèm `requested_model`, `is_fallback`, `task_tier`, `latency_ms`) để đo chính xác cả tải trên mô hình dự phòng.
    3. Lưu nguyên tử, thread-safe (`RLock` qua `core/storage.py`) vào `token_usage.json` theo cấu trúc 2 tầng gọn nhẹ:
       - `summary_by_model[model]`: tổng tích lũy (`requests`, `fallback_hits`, `input_tokens`, `cached_input_tokens`, `output_tokens`, `thinking_tokens`, `total_tokens`, `estimated_cost_usd`, `last_used_at`).
       - `daily[YYYY-MM-DD][model]`: tổng hợp theo ngày, tự cắt tỉa giữ `90` ngày gần nhất (file luôn `< 500 KB`).
       - `by_tier[task_tier][model]`: phân bổ theo Tier tác vụ QC (`reasoning` / `extraction` / `fast` / `manual`).
       - `recent_events`: bộ đệm vòng tối đa `100` lệnh gọi gần nhất.
    4. Cung cấp bảng giá tham chiếu `MODEL_PRICING_PER_1M_USD` (cập nhật `2026-12-09` cho Google Gemini 4/3.x, DeepSeek `deepseek-flash`/`deepseek-v4-pro`, OpenAI `gpt-4o`/`gpt-4o-mini`, tính riêng chiết khấu `cached_input_tokens`), **hàm kiểm tra ngưỡng cảnh báo ngân sách tháng `evaluate_monthly_token_alerts(monthly_limits)`** (`"ok"` `< 80%`, `"warning"` `80%–99%`, `"exceeded"` `≥ 100%` — **chỉ trả về trạng thái hiển thị trực quan, tuyệt đối không chặn hay ném lỗi gọi AI**), cùng `get_usage_summary(period)`, `export_usage_csv()`, `reset_usage_stats()`.
    5. Thêm `token_usage.json` vào `.gitignore` và `PROTECTED_FILES`/`ARCHIVE_NEVER_SEED` của `core/updater.py`.
  - **Kiểm chứng:** Unit test mock Google non-stream/stream & DeepSeek/OpenAI non-stream/stream (`include_usage=True`), kiểm tra ghi đúng `actual_model` khi fallback, test ngưỡng cảnh báo tháng (`<80%`, `80–99%`, `>=100%`) không bao giờ chặn lời gọi AI, test đa luồng 16 thread, cắt tỉa >90 ngày & không crash khi `usage_metadata=None`.

- [x] **3.7 `[FEAT-ROUTING-UI]` Giao diện Cài đặt Ưu tiên/Dự phòng Mô hình & Dashboard Thống kê Token (`ui_api_key.py`)**
  - **File:** [ui_modules/ui_api_key.py](ui_modules/ui_api_key.py), [ui_modules/ui_ho_so.py](ui_modules/ui_ho_so.py), [ui_modules/ui_tcnl.py](ui_modules/ui_tcnl.py), [ui_modules/ui_tro_ly.py](ui_modules/ui_tro_ly.py)
  - **Hành động cụ thể:**
    1. Mở rộng `🔑 Quản Lý API Keys & Cấu Hình` ([ui_modules/ui_api_key.py](ui_modules/ui_api_key.py)) thành 5 tab: `⚙️ Quản lý API Keys`, `🤖 Danh sách Mô hình`, **`🧭 Ưu tiên & Dự phòng`**, **`📊 Thống kê Token`**, `🔄 Cập nhật & Hệ thống`.
    2. **Tab `🧭 Ưu tiên & Dự phòng`:** Bộ chọn nhanh 4 Preset 1-click + công tắc `enable_auto_fallback` / `allow_cross_provider_fallback` (mặc định tắt, hỗ trợ `Google API`, `DeepSeek`, `OpenAI`) + 4 khối cấu hình Tier 1–4 (chọn Mô hình chính kèm badge `🟢 Có key` / `⚠️ Thiếu key`, chọn & sắp xếp thứ tự chuỗi dự phòng `⬆️/⬇️`, expander tham số `thinking_level`/`max_output_tokens`/`temperature`, nút Lưu & Khôi phục mặc định).
    3. **Tab `📊 Thống kê Token`:** Bộ lọc kỳ (`Hôm nay`, `7 ngày`, `30 ngày`, `Tháng này`, `Toàn thời gian`), 4 thẻ KPI (`Tổng Token`, `Token Đã Cache & % Tiết kiệm`, `Số Lượt Gọi & Fallback`, `Chi phí Ước tính ~USD`), **mục cài đặt Ngưỡng cảnh báo Token/tháng theo từng mô hình** kèm thanh tiến độ & nhãn cảnh báo trực quan (`🟡 ≥ 80%`, `🔴 ≥ 100%` — **không chặn công việc**), bảng chi tiết theo từng Mô hình (`width="stretch"`), biểu đồ cột phân bổ theo Mô hình & xu hướng theo Ngày (`st.bar_chart`), bảng phân bổ theo Tier QC, nhật ký `recent_events`, nút **Tải CSV** 1-click và **Đặt lại thống kê** có xác nhận 2 bước.
    4. Hiển thị badge gọn tổng token phiên hiện tại và trạng thái Preset định tuyến đang chạy trong `ui_ho_so.py`, `ui_tcnl.py`, `ui_tro_ly.py` (không dùng `use_container_width`, escape HTML 100%).

#### Nhóm C — Phục hồi & Chuẩn hóa Bộ Benchmark (Worker 4 + Worker 5)
- [x] **3.3 `[AI-013][P1]` + `[AI-015][P3]` Khôi phục bộ Benchmark & sửa payload xuất Word trong `test_tcnl_potassium_sorbate_benchmark.py`**
  - **File:** `Test/test_hsnl_benchmark.py`, `Test/test_tcnl_benchmark.py`, `Test/benchmark_api_speed.py`, `Test/test_tcnl_potassium_sorbate_benchmark.py`
  - **Hành động cụ thể:** Chuyển toàn bộ fixture sang `Test/Potassium Sorbate.pdf` + `Test/COA Potassium Sorbate.pdf`; cập nhật danh sách model sang `gemini-4-neon`, `gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.5-flash-lite`; sửa payload xuất Word đúng chuẩn `tcnl_ct_1..50`/`tcnl_yc_i`/`tcnl_pp_i` kèm assert `0` thẻ `{{...}}` sót trong `.docx`; chuẩn hóa đường dẫn thư mục `"Test"` và xóa lệnh in đoạn API key ra stdout.
- [x] **3.4 `[AI-014][P2]` Sửa cắt chuỗi trong `evaluate_translation_quality.py` & nâng Judge lên `gemini-4-neon`**
  - **File:** [Test/evaluate_translation_quality.py](Test/evaluate_translation_quality.py#L304-L325)
  - **Hành động cụ thể:** Gỡ bỏ cắt chuỗi `usp_text[:6500]`, `recon_result[:3000]`, `sample_methods[:1500]` (truyền 100% chuyên luận hoặc chấm theo từng chỉ tiêu) và nâng `JUDGE_MODEL` lên `gemini-4-neon`.

#### Nhóm D — Bổ sung Giai đoạn 3: Tinh gọn UX Thực tế, Realtime AI Monitor, Key Theo Provider & Cập nhật Tự động Toàn Hệ Thống (`3.8`–`3.13`)
- [x] **3.8 `[UX-TOKENS]` Gỡ bỏ UI Hạn mức Token Tháng, tập trung Đo lường Token Theo Từng Mô hình & Đổi nhãn Khóa GitHub**
  - **File:** [ui_modules/ui_api_key.py](ui_modules/ui_api_key.py), [core/updater.py](core/updater.py)
  - **Hành động đã thực hiện:** Xóa hoàn toàn khối `"Ngưỡng Cảnh Báo Token Tháng"` và form thiết lập hạn mức ở Tab `📊 Thống kê Token`, làm rõ bảng đo lường tiêu thụ token theo từng mô hình (`Input`, `Cached Input`, `% Cache Hit`, `Output`, `Thinking`, `Tổng Token`, `Số lượt gọi/Fallback`, `Chi phí ~USD`), biểu đồ, phân bổ theo Tier, 100 lệnh gần nhất & tải CSV 1-click; đổi nhãn Tab 5 thành `"🔑 Khóa truy cập GitHub (PAT — Tùy chọn cho kho riêng tư)"`.
- [x] **3.9 `[FEAT-REALTIME]` Giám sát Realtime Mô hình AI Đang Chạy Tại Thời Điểm Sử Dụng**
  - **File:** [core/ai_runtime_status.py](core/ai_runtime_status.py) *(mới)*, [core/ai_handler.py](core/ai_handler.py), [core/ui_theme.py](core/ui_theme.py), `core/processing/{hsnl_extractor.py,tcnl_scanner.py,tcnl_reconciler.py}`, [main.py](main.py), `ui_modules/{ui_ho_so.py,ui_tcnl.py,ui_tro_ly.py}`
  - **Hành động đã thực hiện:** Xây dựng bộ theo dõi in-memory thread-safe (`RLock`, 0 disk I/O) ghi nhận mọi lệnh gọi đang chạy (`active_calls`), chuyển dự phòng (`fallback`), lệnh vừa xong (`last_completed`) và 15 lệnh gần nhất; gắn widget Realtime (`@st.fragment(run_every="2s")`) trên Sidebar & màn hình nghiệp vụ hiển thị trực tiếp tác vụ, mô hình thực tế đang chạy, trạng thái fallback và số token tiêu thụ.
- [x] **3.10 `[UX-KEYS]` Quản lý API Key Theo Nhà Cung Cấp (Không Cần Chọn Mô Hình) & Bảo Đảm Chạy Đúng Mô Hình Đã Cấu Hình**
  - **File:** [core/key_manager.py](core/key_manager.py), [ui_modules/ui_api_key.py](ui_modules/ui_api_key.py)
  - **Hành động đã thực hiện:** Bỏ dropdown chọn mô hình khi thêm/sửa API Key (lưu `"model": "*"`), thêm `has_active_keys_for_provider()` & `get_active_providers()`, nâng cấp `get_active_keys()` dùng chung toàn bộ active keys của nhà cung cấp (tương thích ngược 100% với key cũ như `Chị Huệ | gemini-3.7-flash`), cập nhật `get_default_model_for_task()` trả về ĐÚNG `tier.primary` đã cấu hình khi Provider có key active, và ẩn tên model cũ gây hiểu nhầm trên UI.
- [x] **3.11 `[UX-STEP1]` Gỡ Bỏ Phần Chọn Mô Hình Ở Bước 1 & Ép Toàn Bộ Pipeline Chạy Theo Định Tuyến Trung Tâm**
  - **File:** [core/model_routing.py](core/model_routing.py), `ui_modules/{ui_ho_so.py,ui_tcnl.py,ui_reagent.py,ui_sop_library.py,ui_tro_ly.py,ui_chi_tieu.py,ui_thu_vien.py,ui_phong_cach.py}`, `core/processing/*`
  - **Hành động đã thực hiện:** Bổ sung `resolve_task_execution(task_tier, active_providers=...)` (0 circular imports); xóa hoàn toàn dropdown chọn `AI Scanner` / `AI Method` ở Bước 1 & các override thừa, thay bằng thẻ chỉ đọc `render_routing_overview_html` và resolve trực tiếp cấu hình Tier tại thời điểm chạy ở mọi bước.
- [x] **3.12 `[FEAT-AUTORESTART]` Tự Động Áp Dụng Phiên Bản Mới & Tự Tải Lại Trình Duyệt Ngay Sau Cập Nhật GitHub**
  - **File:** [run_app.py](run_app.py), [core/updater.py](core/updater.py), [core/ui_theme.py](core/ui_theme.py), [main.py](main.py), [ui_modules/ui_api_key.py](ui_modules/ui_api_key.py)
  - **Hành động đã thực hiện:** `run_app.py` gắn `QC_AI_SUPERVISED=1`, kiểm tra cờ restart mỗi `0.5s`, đợi cổng đóng hẳn rồi respawn sạch (chỉ mở trình duyệt 1 lần) và **tự re-exec chính `run_app.py`** khi file này thay đổi trên đĩa (kèm `QC_AI_NO_OPEN_BROWSER=1`); `updater.trigger_restart()` tự hỗ trợ cả chế độ supervised lẫn unsupervised (`DETACHED_PROCESS` respawn + thoát tiến trình cũ); `main.py` bổ sung `_reload_stale_app_modules()` tự `importlib.reload()` các module `core.*`/`ui_modules.*` cũ nếu gặp `ImportError` khi Streamlit hot-reload sau cập nhật; giao diện dùng `st.html(..., unsafe_allow_javascript=True)` tự poll `/_stcore/health` và tự `window.location.reload()` ngay khi bản mới sẵn sàng.
- [x] **3.13 `[FEAT-UPDATE-NOTIFY]` Thông Báo Chủ Động Bản Mới Đến Từng Máy Đang Dùng Ứng Dụng**
  - **File:** [core/updater.py](core/updater.py), [main.py](main.py), [Test/test_phase3_38_313.py](Test/test_phase3_38_313.py) *(mới)*
  - **Hành động đã thực hiện:** Bổ sung kiểm tra cập nhật nền không chặn UI (`get_update_status_nonblocking(1800)` + daemon thread dùng chung cache/ETag/Atom chống 429) và `@st.fragment(run_every="30m")` trên `main.py` hiển thị Banner toàn cục (nút 1-click **"⬇️ Cập nhật & Tự khởi động lại ngay"** + **"Để sau"** theo `dismissed_update_sha`), badge Sidebar `🆕 Bản mới` và `st.toast` 1 lần cho mỗi commit mới.

#### Nhóm E — Tối ưu Chi phí Token, Implicit Prefix Caching & Chuẩn hóa Thinking Level (3.14–3.18)
- [x] **3.14 `[OPT-THINKING-KEYS]` Chuẩn hóa `thinking_level`, Sticky Key Affinity & Cooldown Key hết Quota (`429`)**
  - **File:** [core/ai_handler.py](core/ai_handler.py)
  - **Hành động đã thực hiện:**
    1. Chuẩn hóa `_build_thinking_config()` theo ma trận hỗ trợ thực tế từng model: tự động nâng `"minimal"` → `"low"` trên model không hỗ trợ (`gemini-3.8-flash`, `gemini-4-hydrogen`, `gemini-4-neon`, `gemini-4-carbon`, `gemini-3.1-pro-preview`) và hạ `"xhigh"` → `"high"` trên các model không hỗ trợ (`_MODELS_SUPPORTING_MINIMAL_THINKING` / `_MODELS_SUPPORTING_XHIGH_THINKING`), chấm dứt lỗi `400 INVALID_ARGUMENT`.
    2. Bỏ `random.shuffle(keys_to_try)`, thay bằng **Sticky Key Affinity** (`_LAST_SUCCESS_KEY[(provider, model)]` giữ nguyên 1 API key khỏe xuyên suốt các lô cùng tài liệu để tối đa Cache Hit) kết hợp in-memory thread-safe **`_KEY_COOLDOWN_UNTIL`** (`_KEY_STATE_LOCK` `RLock`, dùng `_hash_api_key` không giữ plaintext key): lỗi `429`/quota cooldown `300s` (lỗi hạn mức ngày `PerDay` / `limit: 0` cooldown `1800s`), đẩy key cạn xuống cuối hàng đợi (vẫn thử lại nếu mọi key đang cooldown) và dọn sạch qua `clear_ai_caches()`.
- [x] **3.15 `[OPT-PREFIX-CACHE]` Golden Prefix Ordering, Implicit Cache Mặc định & Cache Warm-up Gate**
  - **File:** [core/ai_handler.py](core/ai_handler.py), [core/processing/tcnl_reconciler.py](core/processing/tcnl_reconciler.py), [core/processing/hsnl_extractor.py](core/processing/hsnl_extractor.py)
  - **Hành động đã thực hiện:**
    1. Chuyển **Implicit Prefix Caching** làm mặc định (`use_explicit_cache=False`, `$0` phí lưu trữ, chỉ dùng `caches.create` khi opt-in `use_explicit_cache=True`) và bỏ hoàn toàn `client.caches.create(...)` trên dòng **Gemini 4** (`gemini-4-*`).
    2. Áp dụng **Golden Prefix Ordering** cho cả Google API lẫn nhánh OpenAI/DeepSeek (sync & stream): `static_prefix` đặt trong `system_instruction`/`system`, toàn bộ `files` đặt trước, và `dynamic_tail + user_content` đặt sau `files` để prefix `[system + files]` khớp byte-for-byte giữa các lô.
    3. Triển khai **Cache Warm-up Gate** tại `tcnl_generate_methods`, `node_phase_2_deep_extract` và `node_phase_2_deep_extract_v2`: khi có `>= 2` lô trên cùng tài liệu, chạy **Lô 1** trước để làm ấm prefix cache rồi mới thả song song **Lô 2..N**.
- [x] **3.16 `[OPT-PROMPT-BATCH]` Thu gọn Prompt Theo Lô, Cắt Trang 1 PDF, Smart Retry Guard, COA Fast-Path & Mặc định `chunk_size=6`**
  - **File:** [core/processing/style_cache.py](core/processing/style_cache.py), [core/processing/prompt_builders.py](core/processing/prompt_builders.py), [core/processing/file_ingestion.py](core/processing/file_ingestion.py), [core/processing/tcnl_reconciler.py](core/processing/tcnl_reconciler.py), [core/processing/hsnl_extractor.py](core/processing/hsnl_extractor.py), [core/processing/__init__.py](core/processing/__init__.py), [core/doc_processor.py](core/doc_processor.py), [ui_modules/ui_tcnl.py](ui_modules/ui_tcnl.py), [ui_modules/ui_ho_so.py](ui_modules/ui_ho_so.py)
  - **Hành động đã thực hiện:**
    1. Xây dựng `get_relevant_method_instructions()` (giảm `>= 65%` dung lượng từ `36.233` ký tự xuống còn đúng chỉ tiêu/phương pháp của lô, giữ 100% khái niệm Mức 1/3 + fallback tóm tắt gọn cho `__unmapped_`), dùng `_RELEVANT_METHOD_CACHE` (`OrderedDict` LRU=128) bảo vệ bởi `_CACHE_LOCK` + bộ đếm thế hệ `_CACHE_GEN` chống TOCTOU khi `invalidate_instruction_cache()` chạy đồng thời.
    2. Tách `DOCUMENT_SCAN_TRAINING` gọn cho Bước 1 quét chỉ tiêu (giữ 100% Row-Anchoring, Spec vs Result, Assay vs Water, Heavy Metals, [C4] 5 cặp, tách CHARACTERS/IDENTIFICATION & luật tu chính USP-NF, bỏ ví dụ viết SOP HPLC/LOD chỉ dùng ở Bước 2).
    3. Thêm `extract_first_page_payload()` bằng `fitz` cho `tcnl_extract_monograph_name` (cắt trang 1 `text/plain` ≤ 2.500 ký tự hoặc PDF 1 trang nếu scan).
    4. Thêm Smart Retry Guard `_is_valid_short_sop()` (không retry thừa các SOP ngắn hợp lệ như `"Theo tiêu chuẩn của nhà sản xuất"` hoặc phép định tính/cảm quan đủ Phương pháp + Yêu cầu ≥ 45 ký tự; vẫn retry nếu rỗng/sentinel/cắt cụt); bật **COA fast-path** (`max_examples=0` khi `source_label == "COA"`) trong `hsnl_extractor.py` & bỏ lặp mô tả tag trong `criteria_desc`.
    5. Nâng mặc định `ui_tcnl.py` & `ui_ho_so.py` lên `chunk_size=6`, `max_workers=3` (và `node_phase_2_deep_extract_v2` `chunk_size=6`), sửa cảnh báo `tcnl_bilingual_toggle` (bỏ truyền trùng `value=` khi đã khởi tạo trong `st.session_state`), và re-export đầy đủ qua `core/processing/__init__.py` & `core/doc_processor.py` (`78` dòng).
- [x] **3.17 `[OPT-PRICING-PRESETS]` Bảng giá Live `2026-12-09`, Preset A2/B2 Bền vững 2027 & Ghi chú Định tuyến Tab 3**
  - **File:** [core/token_tracker.py](core/token_tracker.py), [core/model_routing.py](core/model_routing.py), [core/key_manager.py](core/key_manager.py), [ui_modules/ui_api_key.py](ui_modules/ui_api_key.py)
  - **Hành động đã thực hiện:**
    1. Cập nhật `MODEL_PRICING_PER_1M_USD` theo bảng giá live `2026-12-09` (phản ánh chiết khấu **95% Implicit Cache** cho dòng Gemini 4, giá promo `gemini-3.8-flash` trước `2027-01-01`, và giá off-peak DeepSeek `deepseek-flash`/`deepseek-v4-pro`).
    2. Cập nhật `PRESETS`: **`balanced`** sang **Phương án A2** (`gemini-4-neon` `low` + `gemini-4-hydrogen` `low` + `gemini-3.5-flash-lite` `minimal` — ~5.040 đ/bài, chuẩn GMP bền vững 2027), **`economy`** sang **Phương án B2** (`gemini-4-hydrogen` `low` + `gemini-3.5-flash-lite` `low` + `gemini-3.5-flash-lite` `minimal` — ~2.300 đ/bài), giữ nguyên **`max_accuracy`**.
    3. Bổ sung `get_routing_pricing_tip_markdown()` trong `core/model_routing.py` và hiển thị tại Tab 3 của `ui_api_key.py` (kèm cảnh báo mốc tăng giá `2027-01-01` của `gemini-3.8-flash` ngang giá `gemini-4-hydrogen` & hướng dẫn 1 dòng Hybrid DeepSeek — giữ `0` chuỗi tên model hardcode trong `ui_modules/*.py`).
- [x] **3.18 `[OPT-TESTS-DOCS]` Bộ Test Offline Tối ưu Chi phí (`+22` Tests), Đồng bộ Tài liệu & Push Git Sạch**
  - **File:** [Test/test_cost_optimization.py](Test/test_cost_optimization.py) *(mới)*, [Test/test_ai_handler.py](Test/test_ai_handler.py), [Test/test_key_manager.py](Test/test_key_manager.py), [Test/test_model_routing_and_tokens.py](Test/test_model_routing_and_tokens.py), [Test/test_phase0_hotfixes.py](Test/test_phase0_hotfixes.py), [Test/test_phase3_38_313.py](Test/test_phase3_38_313.py), [NHAT_KY_CAP_NHAT.md](NHAT_KY_CAP_NHAT.md)
  - **Hành động đã thực hiện:** Tạo mới `Test/test_cost_optimization.py` (`+22` unit tests 100% offline kiểm chứng toàn bộ `3.14`–`3.17` và chống TOCTOU cache); cập nhật assertion preset A2/B2 và Golden Prefix trên 5 tệp test liên quan; nghiệm thu Gate 1 (`233/233` PASS, `63/63` `py_compile`) + Gate 2 Reviewers/Challenger, đồng bộ nhật ký repo-portable và push sạch lên `origin/main`.

### Cổng Nghiệm thu Giai đoạn 3 (Phase 3 Gate)
```powershell
python -B -m unittest discover -s Test -p "test_*.py" -v
```
- **Tiêu chí đạt:**
  1. `100%` offline unit tests PASS (bao gồm toàn bộ test cũ + `Test/test_model_routing_and_tokens.py` + `Test/test_phase3_38_313.py` + `Test/test_cost_optimization.py`); `0` secret/`model_routing_config.json`/`token_usage.json` bị track trong Git; `0` `use_container_width` / `st.components.v1.html` / `time.sleep` / hardcode model mới phát sinh.
  2. Người dùng quản lý API key theo Provider (không cần chọn model), cấu hình Preset & chuỗi dự phòng tại Tab `🧭 Ưu tiên & Dự phòng`, kiểm soát trực tiếp mô hình đang chạy theo thời gian thực qua Realtime Monitor, và theo dõi lượng token tiêu thụ từng mô hình + xuất CSV tại Tab `📊 Thống kê Token`.
  3. Mọi máy đang mở ứng dụng tự nhận thông báo khi có bản mới và tự khởi động lại + tải lại trình duyệt áp dụng ngay phiên bản mới sau khi bấm Cập nhật.
- **Nhật ký Hoàn thành Giai đoạn 3 (`2026-12-09`):**
  - **Commits đã push lên `origin/main` (`https://github.com/hoangdanh293/QC-AI.git`):**
    - `24066c5`: `feat(phase3): Review-by-Exception 3-color UI, Dual PDF Viewer, configurable Model Routing + DeepSeek, Per-Model Token Tracker & normalized benchmarks` (`31 files changed`, `191/191` tests PASS).
    - `cacf396`: `feat(phase3): provider-level keys, realtime AI monitor, auto-restart updates, global update banner & simplified Step 1 (3.8-3.13)` (`24 files changed, 4107 insertions(+), 1105 deletions(-)` — gồm [core/ai_runtime_status.py](core/ai_runtime_status.py) & [Test/test_phase3_38_313.py](Test/test_phase3_38_313.py)).
    - `3b9a735` & `5a85f43`: Gia cố chống `ImportError` khi Streamlit hot-reload sau cập nhật — tự re-exec [run_app.py](run_app.py) (`QC_AI_NO_OPEN_BROWSER=1`), tự `_reload_stale_app_modules()` (`importlib.reload`) trong [main.py](main.py), và cô lập test banner trong [Test/test_phase3_38_313.py](Test/test_phase3_38_313.py) (`41/41` targeted tests PASS, live server `127.0.0.1:2903` `HEALTH: 200 ok`).
    - `e97bd6e`: Đồng bộ nhật ký `NHAT_KY_CAP_NHAT.md` qua đợt `3.1`–`3.13`.
    - `cce50e0`: `feat(phase3): optimize token cost, implicit cache prefixing, presets and tests (3.14-3.18)` (`21 files changed, +2080 / -281` — gồm [Test/test_cost_optimization.py](Test/test_cost_optimization.py) +22 tests, **233/233 tests PASS**).
  - **Kết quả kiểm định độc lập (Gate 1 + Gate 2 Reviewers/Challenger + Post-Push Audit):**
    - `git rev-list --left-right --count main...origin/main` → **`0 0`** (đồng bộ hoàn toàn).
    - `TrackedSensitiveCount` = **0**; `py_compile` trên **63/63** file Python → **0 lỗi**; `core/doc_processor.py` đạt **78 dòng** (`<150`, `0` định nghĩa `def` trùng lặp ở top-level).
    - Kiểm tra AST & Hygiene: **`0` circular imports**, **`0` cross-UI imports**, **`0` `use_container_width`**, **`0` `st.components.v1.html`**, **`0` `gemini-`/`gemma-`/`deepseek-`/`api_dek`/`ui_cache.dat`** và **`0` `time.sleep(...)`** trong `ui_modules/*.py`.
    - `python -B -m unittest discover -s Test -p "test_*.py" -v` → **233/233 tests OK** (`34.264s`, 100% offline).
    - `reagent_library.json` nguyên vẹn **568** mục; `api_key.json` cục bộ nguyên vẹn.

---

## GIAI ĐOẠN 3.5 — Bảo trì & Vá lỗi Vận hành (`2026-12-15`)

- **Trạng thái:** `✅ Hoàn thành (2026-12-15)`
- **Checklist Chi tiết:**
  - [x] **3.19 `[HOTFIX-WORD-XML]` Vá lỗi `Node 4: XMLSyntaxError: xmlParseEntityRef: no name` khi xuất Word có `&`, `<`, `>` ở Header/Footer & lọc ký tự điều khiển XML bất hợp lệ**
    - **File:** [core/word_exporter.py](core/word_exporter.py), [Test/test_word_exporter.py](Test/test_word_exporter.py), [Test/test_model_routing_and_tokens.py](Test/test_model_routing_and_tokens.py)
    - **Nguyên nhân gốc:** Nhánh `if k in hf_vars:` trong `node_4_generate_word()` gán chuỗi thuần `str` để giữ nguyên cỡ chữ/font Header/Footer, nhưng `DocxTemplate.render()` mặc định tắt `autoescape`. Khi các biến Header/Footer (như `ten_thuong_mai`, `nha_san_xuat`, `ma_hang`, `lan_bh`, `so_bm`, `ngay_*`) chứa `&`, `<`, `>`, Jinja2 chèn thô vào `word/header*.xml` / `word/footer*.xml` làm `lxml.etree.fromstring` ném `XMLSyntaxError: xmlParseEntityRef: no name`.
    - **Hành động đã thực hiện:**
      1. Bổ sung `_INVALID_XML_CHARS_RE` và `_strip_invalid_xml_chars()` lọc bỏ ký tự điều khiển XML 1.0 bất hợp lệ (`\x00–\x08`, `\x0b`, `\x0c`, `\x0e–\x1f`, `\ufffe`, `\uffff`) cho toàn bộ chuỗi đầu vào trước khi format/render.
      2. Áp dụng `xml.sax.saxutils.escape(normalized_text)` cho nhánh `hf_vars` chuỗi thuần để render chính xác `&`, `<`, `>` ở cả Header/Footer và Body mà không làm mất định dạng gốc hay bị double-escape (`&amp;amp;`).
      3. Bổ sung test hồi quy `test_header_footer_special_xml_chars_and_control_chars_do_not_crash` trên cả `Template_Form_TCNL.docx` và `Template_Form_KNNL.docx` (`bilingual=False` & `True`), đồng thời sửa `test_16_thread_concurrency_90d_pruning_ring_buffer_csv_and_reset` dùng `datetime.date.today()` thay vì ngày cố định `2026-12-09`.
    - **Kiểm chứng:** `python -B -m unittest discover -s Test -p "test_*.py" -v` → **234/234 tests OK**; `py_compile` **63/63** file Python **0 lỗi**.

---

## GIAI ĐOẠN 4 — Nâng tầm Trí tuệ Phân tích Dược điển, Bóc tách Dữ liệu & Tối ưu Chi phí Sâu (`4.1`–`4.9`)

- **Trạng thái:** `✅ Hoàn thành (2026-12-15)`
- **Mục tiêu cốt lõi (Hybrid Neuro-Symbolic Architecture):**
  1. **Bóc tách PDF/DOCX & Tiền xử lý Dược điển Xác định (`0` token cho phần cấu trúc):** Phân loại từng trang PDF (`digital` | `hybrid_visual` | `scanned_or_garbage_ocr`), chặn lớp OCR hỏng (ví dụ `COA Potassium Sorbate.pdf` với nhiễu `53.29%` trên nền ảnh `100%`), tái gắn chỉ số dưới/trên `Type3` (`C6H7KO2`, `r_U/r_S`, `V_S`, `V_B`), trích bảng chuẩn `lines_strict`, loại `100%` khối `Delete the following:` USP-NF trước khi gọi AI, cắt chuyên luận dài (`slice_monograph_for_batch`), tra cứu Kho Chương chung (`general_chapters_kb.py`), trích bảng COA số sạch (`0` token), và nâng cấp `docx_omml_parser.py` (duyệt XML `w:p`/`w:tbl`/`w:sdt`, loại `<w:del>`, mở rộng OMML `<m:bar>`/`<m:acc>`/`<m:func>`/`<m:m>`/`<m:eqArr>`/`<m:sPre>`).
  2. **Đối chiếu & Kiểm định Ngữ nghĩa – Số học Xác định (Neuro-Symbolic):** Xây dựng `limit_comparator.py` (đại số khoảng, quy đổi `%`/`ppm`/`mg/kg`/`µg/g`/`ppb`, bảo vệ khác đơn vị và khác nền tính `dried` vs `anhydrous`, xử lý đa điều kiện & đa nguồn), chạy **Deterministic Pre-Pass** & **Neuro-Symbolic Post-Override** trong `tcnl_reconciler.py`, vá bẫy `CriteriaMatcher` / `_validate_scanned_criteria` / `_entries_match`, mở rộng `criteria_master.json`, điền `29/29` `tu_khoa_khoi_tao` trong `sop_reference_library.json`, chuẩn hóa `style_examples_library.json`, liên kết `568` thuốc thử + chuẩn `RS`/`CRS` tại `reagent_linker.py` (read-only) và kiểm định SOP 5 trục tại `sop_qc_checker.py`.
  3. **Structured Outputs (`response_schema`), Persistent Cache & Tối ưu Chi phí Sâu:** Thêm `schemas.py` bọc `{"items": [...]}` kèm provenance cho Gemini/OpenAI/DeepSeek, `extraction_cache.py` (SQLite WAL `extraction_cache.db`, được `.gitignore` & `core/updater.py` bảo vệ), giữ nguyên LaTeX trong `json_repair.py`, xử lý `MaxTokensTruncatedError` tự chia đôi lô, tinh gọn prompt + sửa phình 7 khóa `dinh_tinh`/COA ở HSNL v2, tùy chọn VN-First Tier 3 song ngữ (`optimize_bilingual_via_tier3`), `Complexity Scorer` (`enable_auto_smart_routing`) trong `core/model_routing.py`, và bảng giá tự chuyển mốc `2027-01-01` + DeepSeek peak-hour trong `core/token_tracker.py`.
  4. **Giao diện Provenance Dual PDF, Bảng QC & Vòng học Step 3:** Chip nguồn nhảy thẳng trang + vẽ highlight `Bbox` trên Dual PDF Viewer (render lười không giới hạn 6 trang), toggle `pdf_mode` Bước 1, bảng `sop_qc_checker` & danh mục `reagent_linker` ở Bước 3, nút **"💾 Lưu cải tiến vào Thư viện"**, toggle Tab 3 trong `ui_api_key.py`, và vá `_search_sop()` + bơm `<ACTIVE_DOSSIER_CONTEXT>` trong `ui_tro_ly.py`.
- **Checklist Chi tiết đã hoàn thành:**
  - [x] **4.1 `[ING-LAYOUT]`** [core/processing/file_ingestion.py](core/processing/file_ingestion.py), [core/processing/docx_omml_parser.py](core/processing/docx_omml_parser.py), [core/ai_handler.py](core/ai_handler.py), [core/processing/tcnl_ui_logic.py](core/processing/tcnl_ui_logic.py)
  - [x] **4.2 `[PHARMA-PARSE]`** [core/processing/pharmacopoeia_parser.py](core/processing/pharmacopoeia_parser.py), [core/processing/general_chapters_kb.py](core/processing/general_chapters_kb.py), [core/processing/prompt_builders.py](core/processing/prompt_builders.py)
  - [x] **4.3 `[NEURO-RECON]`** [core/processing/limit_comparator.py](core/processing/limit_comparator.py), [core/processing/tcnl_reconciler.py](core/processing/tcnl_reconciler.py), [core/processing/tcnl_ui_logic.py](core/processing/tcnl_ui_logic.py)
  - [x] **4.4 `[MATCH-VALIDATE]`** [core/processing/criteria_matcher.py](core/processing/criteria_matcher.py), [core/processing/tcnl_scanner.py](core/processing/tcnl_scanner.py), [core/processing/tcnl_reconciler.py](core/processing/tcnl_reconciler.py), [criteria_master.json](criteria_master.json)
  - [x] **4.5 `[KB-SOP-REAGENT-QC]`** [sop_reference_library.json](sop_reference_library.json), [style_examples_library.json](style_examples_library.json), [core/processing/style_cache.py](core/processing/style_cache.py), [core/processing/tcnl_ui_logic.py](core/processing/tcnl_ui_logic.py), [core/processing/reagent_linker.py](core/processing/reagent_linker.py), [core/processing/sop_qc_checker.py](core/processing/sop_qc_checker.py)
  - [x] **4.6 `[AI-STRUCT-CACHE]`** [core/processing/schemas.py](core/processing/schemas.py), [core/processing/extraction_cache.py](core/processing/extraction_cache.py), [core/processing/json_repair.py](core/processing/json_repair.py), [core/ai_handler.py](core/ai_handler.py), [core/updater.py](core/updater.py), [.gitignore](.gitignore)
  - [x] **4.7 `[AI-PROMPT-ECON]`** [core/processing/prompt_builders.py](core/processing/prompt_builders.py), [core/processing/hsnl_extractor.py](core/processing/hsnl_extractor.py), [core/processing/tcnl_scanner.py](core/processing/tcnl_scanner.py), [core/processing/tcnl_reconciler.py](core/processing/tcnl_reconciler.py), [core/model_routing.py](core/model_routing.py), [core/token_tracker.py](core/token_tracker.py), [core/doc_processor.py](core/doc_processor.py)
  - [x] **4.8 `[UX-PROVENANCE-LOOP]`** [ui_modules/ui_tcnl.py](ui_modules/ui_tcnl.py), [ui_modules/ui_ho_so.py](ui_modules/ui_ho_so.py), [ui_modules/ui_tro_ly.py](ui_modules/ui_tro_ly.py), [ui_modules/ui_api_key.py](ui_modules/ui_api_key.py), [ui_modules/ui_chi_tieu.py](ui_modules/ui_chi_tieu.py), [ui_modules/ui_phong_cach.py](ui_modules/ui_phong_cach.py), [ui_modules/ui_reagent.py](ui_modules/ui_reagent.py), [ui_modules/ui_thu_vien.py](ui_modules/ui_thu_vien.py)
  - [x] **4.9 `[QA-PHASE4]`** [Test/test_pharmacopoeia_parser.py](Test/test_pharmacopoeia_parser.py), [Test/test_limit_comparator.py](Test/test_limit_comparator.py), [Test/test_schemas_and_cache.py](Test/test_schemas_and_cache.py), [Test/test_reagent_linker_and_qc.py](Test/test_reagent_linker_and_qc.py), [Test/test_phase4_challenger_regressions.py](Test/test_phase4_challenger_regressions.py), [Test/test_phase4_challenger_regressions2.py](Test/test_phase4_challenger_regressions2.py)
- **Kiểm chứng Giai đoạn 4:**
  - `python -B -m unittest discover -s Test -p "test_*.py" -v` → **302 / 302 tests OK** (`50.417s`, gồm `234` baseline + `68` tests mới Phase 4).
  - `py_compile` **76 / 76** file Python **0 lỗi**; `core/doc_processor.py` **104 dòng** (`< 150`, `0` `def` trùng lặp); `reagent_library.json` nguyên vẹn **568** mục; **0** circular/cross-UI imports, **0** vi phạm UI hygiene, `TrackedSensitiveCount == 0`.

---

## GIAI ĐOẠN 5 — Định hướng Phát triển Tiếp theo (Kiến trúc Nội bộ CPC1HN — Không dùng Cloudflare)

- **Trạng thái:** `⬜ Chưa thực hiện` *(Mở rộng tùy chọn sau khi Giai đoạn 0–4 vận hành ổn định)*
- **Điều kiện tiên quyết:** Lõi `core/processing/*` và `core/word_exporter.py` đã tách sạch khỏi Streamlit và đạt chuẩn Neuro-Symbolic + Structured Outputs (sau Giai đoạn 2–4).
- **Định hướng cốt lõi (100% On-Premise / Mạng nội bộ CPC1HN — Không phụ thuộc Cloudflare):**
  1. **Giữ trọn lõi Python tinh nhuệ:** Kế thừa nguyên vẹn `core/processing/*`, `core/word_exporter.py` (OOXML chuẩn GMP 237/166 biến) và `pymupdf` — không tốn công viết lại hay đánh mất định dạng sang JS `docxtemplater`.
  2. **Mở rộng đa người dùng nội bộ (tùy chọn khi cần chia sẻ cả phòng QC):**
     - **Backend:** **FastAPI (Python)** chạy trên máy chủ nội bộ CPC1HN (Windows Server / Docker nội bộ), tích hợp **RBAC** (`Kiểm nghiệm viên lập` → `Người kiểm tra` → `Trưởng phòng phê duyệt`).
     - **Frontend:** Web UI nội bộ gọn nhẹ (React / Vue / Next.js chạy trong LAN) — chỉ truy cập được trong mạng công ty/VPN.
  3. **Toàn vẹn Dữ liệu Dược phẩm (GxP ALCOA+):**
     - Nâng cấp 6 tệp JSON rời sang **SQLite (WAL mode)** hoặc **PostgreSQL nội bộ** có bảng **`audit_log` bất biến** (ghi nhận ai sửa, thời điểm, giá trị cũ → mới, lý do sửa).
     - Sao lưu tự động có mã hóa ra ổ mạng **NAS công ty** (hoặc Google Drive qua Service Account nếu cần) với chính sách lưu trữ dài hạn **5–10+ năm** (tuyệt đối không tự động xóa sau 1 năm).
  4. **Xử lý Hàng loạt Batch COA (20–50 file cùng lúc):**
     - Chuyển `ThreadPoolExecutor` sang `client.aio` dùng chung kết nối và tích hợp **Gemini Batch API (`client.batches.create`)** giảm **50% chi phí token**, xuất trọn bộ thành 1 tệp `.zip` hồ sơ Word chuẩn GMP.
- **Ghi chú dọn dẹp bản nháp Cloudflare cũ:** Khi bắt đầu Giai đoạn 5, có thể xóa/lưu trữ riêng tệp untracked `implementation_plan.md` hiện có trong workspace để tránh nhầm lẫn với định hướng nội bộ này.
- **Nhật ký Hoàn thành Giai đoạn 5:** *(Chưa thực hiện).*

---

## Phụ lục A — Bảng Cập nhật Mô hình Google AI Mới nhất (`2026-12-09`) & Khai thác SDK `google-genai==2.7.0`

> **Nguồn đối chiếu chính thức:** https://ai.google.dev/gemini-api/docs/models · https://ai.google.dev/gemini-api/docs/deprecations · https://ai.google.dev/gemini-api/docs/pricing · https://ai.google.dev/gemini-api/docs/caching · https://ai.google.dev/gemini-api/docs/thinking · https://platform.openai.com/docs/deprecations

### A.1 Kiểm toán Toàn bộ 20 Model ID Google AI

| Model ID | Trạng thái (`2026-12-09`) | Chi tiết Chính thức | Hành động ở Giai đoạn 0 |
|---|---|---|---|
| `gemini-1.5-pro` / `gemini-1.5-flash` | **Retired (404)** | Đã ngừng hoạt động hoàn toàn. | **Xóa** khỏi config/UI/test; giữ alias an toàn → `gemini-4-neon` / `gemini-3.5-flash-lite`. |
| `gemini-2.0-flash` | **Retired (404)** | Đóng cửa chính thức từ `2026-06-01`. | **Xóa** khỏi config & benchmark; alias → `gemini-3.8-flash`. |
| `gemini-2.5-pro` / `gemini-2.5-flash` | **Deprecated / Auto-Routed** | Gây 404 với dự án mới; từ `2026-12-01` tự định tuyến sang `3.8-flash` / `3.5-flash-lite`. | **Gỡ** khỏi config/UI/fallback; thay bằng `gemini-4-neon` & `gemini-3.8-flash`. |
| `gemini-2.5-flash-lite` | **GA (Legacy)** | Vẫn sống nhưng đã có bản 3.1 / 3.5 mới hơn. | Hạ ưu tiên, thay bằng `gemini-3.5-flash-lite`. |
| `gemini-3.5-pro` | **Không tồn tại** | Không có trên tài liệu chính thức `ai.google.dev`. | **Xóa** khỏi `model_config.json`; alias dự phòng → `gemini-4-neon`. |
| `gemini-3.5-flash` / `gemini-3.7-flash` | **Deprecated** | Deprecated từ `2026-10-08` (auto-route → `3.6-flash` / `3.8-flash`). | **Xóa** khỏi config & fallback; chuyển cấu hình sang `gemini-3.8-flash`. |
| `gemini-3.1-pro` | **Thiếu `-preview`** | ID thật là `gemini-3.1-pro-preview` (~\$2/\$12 per 1M). | **Chuẩn hóa** dùng `gemini-3.1-pro-preview` (hoặc nâng lên `gemini-4-neon`). |
| `gemini-3.1-flash-lite` / `gemini-3.6-flash` | **GA (Active)** | Đang hoạt động ổn định. | Giữ làm tùy chọn phụ trong `model_config.json`. |
| `gemini-3.5-flash-lite` | **GA (Active)** | 1M context in / 64K out, hỗ trợ `thinking_level`, độ trễ rất thấp. | **Chủ lực Tier 3 (Dịch nhanh, Trợ lý, Tác vụ UI nhẹ)**. |
| `gemini-3.8-flash` | **GA (Active)** | Flash chủ lực thế hệ 3 (đang bị thiếu trong `model_config.json`!). | **Bổ sung & dùng làm Chủ lực Tier 2 (Bóc tách PDF & Sinh SOP)**. |
| `gemini-4-hydrogen` | **GA (Active — Gemini 4)** | Đa dụng tốc độ cao thế hệ 4, 1M context giá phẳng, SSD implicit caching (~\$1.50/\$7.50 per 1M). | **Bổ sung mới** vào config, `DEFAULT_MODELS` & fallback đầu tiên. |
| `gemini-4-neon` | **Preview/Active — Gemini 4** | Suy luận cân bằng cao cấp thế hệ 4, 1M context (~\$3.00/\$15.00 per 1M). | **Bổ sung mới làm Chủ lực Tier 1 (Đối chiếu TCNL & Suy luận Dược điển)**. |
| `gemini-4-carbon` | **Preview/Frontier — Gemini 4** | Suy luận sâu nhất của Google, 1M context, 64K output (~\$4.00/\$20.00 per 1M). | **Bổ sung mới** cho chuyên luận siêu phức tạp / kiểm toán chuẩn. |
| `gemma-4-31b-it` / `gemma-4-26b-a4b-it` | **GA (Active Open-Weight)** | 256K context, đa phương thức, hỗ trợ native `system_instruction` & JSON. | **Giữ làm Tier 4 Fallback**, bỏ 17 chỗ hardcode trong `ui_modules/*`. |

*(Nhánh OpenAI dự phòng thứ cấp: xóa `gpt-4-turbo` và `gpt-3.5-turbo` đã tắt từ `2026-10-23`; giữ `gpt-4o` / `gpt-4o-mini` kèm vá đọc PDF qua `pymupdf` ở Giai đoạn 1.)*

### A.2 Ma trận Định tuyến Mô hình Theo Tác vụ QC

| Tầng Tác vụ | Hàm / Nghiệp vụ Chính | Model Chính | Chuỗi Fallback | Tham số SDK `google-genai==2.7.0` |
|---|---|---|---|---|
| **Tier 1 — Suy luận & Đối chiếu Pháp quy** | `tcnl_ai_semantic_reconciliation`, giải mã `Delete/Add` USP-NF, LLM Judge | **`gemini-4-neon`** *(tùy chọn `gemini-4-carbon`)* | `gemini-3.1-pro-preview` → `gemini-4-hydrogen` → `gemini-3.8-flash` | `thinking_level="medium"/"high"`, `temperature=0.0`, `max_output_tokens=16384`, `response_schema` |
| **Tier 2 — Bóc tách PDF & Sinh SOP** | `node_phase_1_scan_metadata`, `tcnl_scan_criteria_and_limits`, `node_phase_2_deep_extract_v2`, `tcnl_generate_methods`, nhập thuốc thử PDF | **`gemini-3.8-flash`** *(hoặc **`gemini-4-hydrogen`** cho PDF dài)* | `gemini-4-hydrogen` → `gemini-3.6-flash` → `gemma-4-31b-it` | `thinking_level="low"/"medium"`, `temperature=0.0`, `max_output_tokens=16384–32768`, Files API + Context Caching + `response_schema` |
| **Tier 3 — Dịch Nhanh & Trợ lý Nổi** | `translate_text_*`, `tcnl_extract_monograph_name`, `ui_tro_ly.py` streaming, gợi ý thư viện | **`gemini-3.5-flash-lite`** | `gemini-3.1-flash-lite` → `gemini-3.8-flash` → `gemma-4-26b-a4b-it` | `thinking_level="minimal"`, `temperature=0.0–0.1`, `max_output_tokens=4096` |
| **Tier 4 — Dự phòng Open-Weight** | Khi hết quota Gemini hoặc chủ động chọn Gemma 4 | **`gemma-4-31b-it`** / **`gemma-4-26b-a4b-it`** | Xoay vòng hết **tất cả active keys** trước khi hạ bậc model | Native `system_instruction` & `response_mime_type="application/json"` |

---

## Phụ lục B — Bảng Tra cứu Đủ 75 Mã Lỗi → Giai đoạn & Worker

| Miền | Giai đoạn 0 (16 lỗi) | Giai đoạn 1 (27 lỗi) | Giai đoạn 2 (27 lỗi) | Giai đoạn 3 (5 lỗi) |
|---|---|---|---|---|
| **Kiến trúc, Ops & Bảo mật (`OPS-001`..`023`)** | `OPS-001`, `OPS-003`, `OPS-004`, `OPS-009`, `OPS-020` *(W1)* | `OPS-005`, `OPS-008`, `OPS-014`, `OPS-015` *(W1)*; `OPS-019` *(W5)* | `OPS-002`, `OPS-006`, `OPS-007`, `OPS-010`, `OPS-012`, `OPS-013`, `OPS-016`, `OPS-017`, `OPS-018`, `OPS-021`, `OPS-022`, `OPS-023` *(W1)*; `OPS-011` *(W2+W3)* | — |
| **Logic, Word & Schema (`CORE-001`..`020`)** | `CORE-001`, `CORE-002` *(W2)*; `CORE-003` *(W3→W1)* | `CORE-004`, `CORE-005`, `CORE-006`, `CORE-008`, `CORE-009`, `CORE-010`, `CORE-012`, `CORE-017`, `CORE-018`, `CORE-019` *(W2+W3)* | `CORE-007`, `CORE-011`, `CORE-013`, `CORE-014`, `CORE-015`, `CORE-016`, `CORE-020` *(W2)* | — |
| **UI/UX & Streamlit (`UI-001`..`017`)** | `UI-001`, `UI-002`, `UI-003` *(W3)* | `UI-004`, `UI-005`, `UI-007`, `UI-008`, `UI-009`, `UI-010` *(W3)* | `UI-006`, `UI-011`, `UI-012`, `UI-013`, `UI-014`, `UI-017` *(W3)* | `UI-015`, `UI-016` *(W3)* |
| **AI & Google Models (`AI-001`..`015`)** | `AI-001`, `AI-004`, `AI-008`, `AI-009` *(W4)*; `AI-002` *(W4+W3)* | `AI-003`, `AI-005`, `AI-006`, `AI-007`, `AI-010`, `AI-012` *(W4)* | `AI-011` *(W4)* | `AI-013`, `AI-014`, `AI-015` *(W4)* |
