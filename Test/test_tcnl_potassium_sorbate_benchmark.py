# -*- coding: utf-8 -*-
"""
=============================================================================
BENCHMARK: Độ Chính Xác & Khả Năng Bóc Tách Phân Tích — Tạo Tiêu Chuẩn Nguyên Liệu (TCNL)
Dược chất: Potassium Sorbate (Kali Sorbate)
Tài liệu test:
  1. Test/Potassium Sorbate.pdf      (Chuyên luận USP-NF)
  2. Test/COA Potassium Sorbate.pdf  (COA Nhà sản xuất)
=============================================================================
"""

import argparse
import concurrent.futures
import datetime
import io
import os
import re
import sys
import time

BASE_TEST_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_TEST_DIR)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

APPROVED_MODELS = (
    "gemini-4-neon",
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
)
DEFAULT_MODEL = "gemini-3.8-flash"

# Ground truth tiêu chuẩn Potassium Sorbate theo USP-NF & COA
GROUND_TRUTH_POTASSIUM_SORBATE = {
    "tinh_chat": {
        "ten": "Tính chất / Appearance / Description",
        "keywords_name": ["tinh chat", "cam quan", "appearance", "description", "ngoai quan"],
        "keywords_limit": ["white", "trang", "powder", "bot", "granular", "hat", "ket tinh", "crystalline"],
        "required": True,
    },
    "dinh_tinh": {
        "ten": "Định tính / Identification",
        "keywords_name": ["dinh tinh", "identification"],
        "keywords_limit": ["passes", "dat", "test", "reaction", "potassium", "kali", "sorbate", "uv", "ir", "absorption", "a", "b"],
        "required": True,
    },
    "do_kiem": {
        "ten": "Độ kiềm / Alkalinity (as K2CO3)",
        "keywords_name": ["kiem", "alkalinity", "k2co3", "acid kiem", "acidity"],
        "keywords_limit": ["1.0", "1,0", "1%", "khong qua", "not more than", "nmt"],
        "required": True,
    },
    "mat_khoi_luong_do_say": {
        "ten": "Mất khối lượng do làm khô / Loss on drying",
        "keywords_name": ["say", "drying", "loss on drying", "mat khoi luong"],
        "keywords_limit": ["1.0", "1,0", "1%", "105", "3h", "3 gio", "khong qua", "not more than", "nmt"],
        "required": True,
    },
    "dinh_luong": {
        "ten": "Định lượng / Assay / Content of Potassium Sorbate",
        "keywords_name": ["dinh luong", "assay", "content", "ham luong"],
        "keywords_limit": ["98.0", "101.0", "102.0", "98,0", "101,0", "102,0", "%", "dried", "khan", "say kho"],
        "required": True,
    },
    "aldehyd": {
        "ten": "Giới hạn Aldehyd / Limit of Aldehyde",
        "keywords_name": ["aldehyd", "aldehyde", "limit of aldehyde"],
        "keywords_limit": ["0.15", "0,15", "0.1", "0.15%", "ppm", "fuchsin", "not more than", "khong qua", "nmt"],
        "required": False,
    },
    "kim_loai_nang_chi": {
        "ten": "Kim loại nặng / Chì / Heavy Metals / Lead",
        "keywords_name": ["kim loai", "heavy metals", "lead", "chi", "pb"],
        "keywords_limit": ["10", "5", "2", "ppm", "ug/g", "khong qua", "not more than", "nmt"],
        "required": False,
    },
}


def _configure_utf8_stdio() -> None:
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf_8"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


class MockFile:
    def __init__(self, filepath):
        self.name = os.path.basename(filepath)
        self._path = filepath
        with open(self._path, "rb") as f:
            self._bytes = f.read()
        self._pos = 0

    def seek(self, pos):
        self._pos = pos

    def read(self, size=-1):
        if size == -1:
            data = self._bytes[self._pos :]
            self._pos = len(self._bytes)
            return data
        data = self._bytes[self._pos : self._pos + size]
        self._pos += len(data)
        return data

    def getvalue(self):
        return self._bytes

    def getbuffer(self):
        return self._bytes


def build_tcnl_word_payload(
    criteria_list_formatted: list[dict],
    sop_dict: dict,
    monograph_name: str,
    model_name: str,
) -> tuple[dict, dict]:
    """
    Build exact `Template_Form_TCNL.docx` payload (`tcnl_ct_1..50`, `tcnl_yc_1..50`,
    `tcnl_pp_1..50` + all 16 admin keys).
    """
    tcnl_payload: dict = {}
    for i in range(50):
        idx = i + 1
        if i < len(criteria_list_formatted):
            c = criteria_list_formatted[i]
            ten = c.get("ten", "")
            yc = c.get("gioi_han", "")
            pp = sop_dict.get(ten, "") if isinstance(sop_dict, dict) else ""
            tcnl_payload[f"tcnl_ct_{idx}"] = ten
            tcnl_payload[f"tcnl_yc_{idx}"] = yc
            tcnl_payload[f"tcnl_pp_{idx}"] = str(pp or "")
        else:
            tcnl_payload[f"tcnl_ct_{idx}"] = "XOA_HANG"
            tcnl_payload[f"tcnl_yc_{idx}"] = "XOA_HANG"
            tcnl_payload[f"tcnl_pp_{idx}"] = "XOA_HANG"

    today_str = datetime.date.today().strftime("%d/%m/%Y")
    admin_data = {
        "bao_quan": "Bảo quản trong bao bì kín, nơi khô mát, tránh ánh sáng.",
        "han_ra_soat": "",
        "kiem_tra": "",
        "lan_bh": "01",
        "ly_do_sua_doi": "",
        "ma_hang": f"TEST-{model_name}",
        "ngay_hieu_luc": "",
        "ngay_soan_thao": today_str,
        "ngay_sua": "",
        "nha_san_xuat": "Test Manufacturer",
        "noi_dung_sua_doi": "",
        "phe_duyet": "",
        "soan_thao": "QA Benchmark",
        "ten_nguyen_lieu": monograph_name or "Potassium Sorbate (Kali Sorbate)",
        "ten_thuong_mai": "Potassium Sorbate",
        "tieu_chuan": "USP-NF 2025 / Nhà sản xuất",
    }
    return tcnl_payload, admin_data


def verify_rendered_docx_no_leftover_tags(doc_bytes: io.BytesIO) -> list[str]:
    """Inspect generated .docx (body paragraphs, tables, headers/footers) and assert 0 leftover {{...}} tags."""
    import docx

    doc_bytes.seek(0)
    doc = docx.Document(doc_bytes)
    all_texts = [p.text for p in doc.paragraphs]
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                all_texts.append(cell.text)
    for sec in doc.sections:
        for hf in (sec.header, sec.footer, sec.first_page_header, sec.first_page_footer):
            if hf is not None:
                for p in hf.paragraphs:
                    all_texts.append(p.text)
                for tbl in hf.tables:
                    for row in tbl.rows:
                        for cell in row.cells:
                            all_texts.append(cell.text)
    joined = "\n".join(all_texts)
    leftover_tags = re.findall(r"\{\{.*?\}\}", joined)
    assert not leftover_tags, f"Found leftover Jinja2 tags in rendered TCNL Word output: {leftover_tags}"
    return leftover_tags


def run_tcnl_benchmark(model: str = DEFAULT_MODEL):
    from core.doc_processor import (
        prepare_file_for_ai,
        tcnl_extract_monograph_name,
        tcnl_generate_methods,
        tcnl_scan_criteria_and_limits,
    )
    from core.key_manager import get_active_keys, load_api_keys
    from core.word_exporter import node_4_generate_word
    from ui_modules.ui_tcnl import _normalize_name

    print("=" * 85)
    print("🎯 BẮT ĐẦU BENCHMARK: BÓC TÁCH & PHÂN TÍCH TẠO TIÊU CHUẨN NGUYÊN LIỆU (TCNL)")
    print("   Hoạt chất: Potassium Sorbate (Kali Sorbate)")
    print("   Tài liệu 1: Test/Potassium Sorbate.pdf (Chuyên luận USP-NF)")
    print("   Tài liệu 2: Test/COA Potassium Sorbate.pdf (COA Nhà sản xuất)")
    print("=" * 85)

    usp_path = os.path.join(BASE_TEST_DIR, "Potassium Sorbate.pdf")
    coa_path = os.path.join(BASE_TEST_DIR, "COA Potassium Sorbate.pdf")

    if not os.path.exists(usp_path) or not os.path.exists(coa_path):
        print("❌ Lỗi: Không tìm thấy file PDF trong thư mục Test!")
        return

    provider = "Google API"
    keys = get_active_keys(provider, model)
    if not keys:
        key_data = load_api_keys()
        keys = [
            k.get("key_string", "")
            for k in key_data.get("keys", [])
            if k.get("provider") == provider and k.get("is_active") and k.get("key_string")
        ]
    if not keys:
        print("❌ Không tìm thấy API Key đang hoạt động cho Google API!")
        return

    print(f"⚙️ Cấu hình AI: Provider = {provider} | Model = {model} | Active Keys = {len(keys)}")
    print("-" * 85)

    t0_enc = time.perf_counter()
    mock_usp = MockFile(usp_path)
    mock_coa = MockFile(coa_path)
    files_data_usp = prepare_file_for_ai([mock_usp])
    files_data_coa = prepare_file_for_ai([mock_coa])
    all_files_data = files_data_usp + files_data_coa
    t1_enc = time.perf_counter()
    print(f"📦 Chuẩn bị dữ liệu PDF: USP ({os.path.getsize(usp_path) / 1024:.1f} KB) + COA ({os.path.getsize(coa_path) / 1024:.1f} KB) -> Xong ({t1_enc - t0_enc:.2f}s)")

    print("\n🔍 [NODE 0]: Trích xuất tên hoạt chất / chuyên luận chuẩn...")
    t0_n0 = time.perf_counter()
    monograph_name = tcnl_extract_monograph_name(
        None, provider, model, keys, None, files_data=files_data_usp
    )
    dur_n0 = time.perf_counter() - t0_n0
    print(f"   => Tên chuyên luận AI nhận diện: '{monograph_name}' (Thời gian: {dur_n0:.2f}s)")
    is_name_correct = "potassium sorbate" in monograph_name.lower() or "kali sorbat" in monograph_name.lower()

    print("\n🔍 [NODE 1]: Quét bóc tách Chỉ tiêu & Giới hạn song ngữ song song từ Chuyên luận USP & COA...")
    t0_n1 = time.perf_counter()
    scan_results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        futures = {
            executor.submit(
                tcnl_scan_criteria_and_limits,
                None,
                "Dược điển USP",
                provider,
                model,
                keys,
                None,
                True,
                files_data_usp,
                monograph_name=monograph_name,
            ): "Dược điển USP",
            executor.submit(
                tcnl_scan_criteria_and_limits,
                None,
                "COA Nhà sản xuất",
                provider,
                model,
                keys,
                None,
                True,
                files_data_coa,
                monograph_name=monograph_name,
            ): "COA Nhà sản xuất",
        }
        for fut in concurrent.futures.as_completed(futures):
            lbl = futures[fut]
            try:
                scan_results[lbl] = fut.result()
            except Exception as e:
                print(f"   ❌ Lỗi quét {lbl}: {e}")
                scan_results[lbl] = []
    dur_n1 = time.perf_counter() - t0_n1

    usp_criteria = scan_results.get("Dược điển USP", [])
    coa_criteria = scan_results.get("COA Nhà sản xuất", [])

    print(f"   ⏱️ Thời gian quét song song: {dur_n1:.2f}s")
    print(f"   📑 Kết quả Dược điển USP: Bóc tách được {len(usp_criteria)} chỉ tiêu:")
    for c in usp_criteria:
        print(f"      • {c.get('ten_chi_tieu', '')} -> Giới hạn: {c.get('gioi_han', '')}")

    print(f"\n   📑 Kết quả COA Nhà sản xuất: Bóc tách được {len(coa_criteria)} chỉ tiêu:")
    for c in coa_criteria:
        print(f"      • {c.get('ten_chi_tieu', '')} -> Giới hạn: {c.get('gioi_han', '')}")

    print("\n" + "=" * 85)
    print("🎯 ĐÁNH GIÁ CHI TIẾT BÓC TÁCH CHỈ TIÊU SO VỚI GROUND TRUTH (USP & COA)")
    print("=" * 85)

    all_scanned_criteria = usp_criteria + coa_criteria
    found_gt = {}
    for gt_key, gt_val in GROUND_TRUTH_POTASSIUM_SORBATE.items():
        found = False
        matched_item = None
        for item in all_scanned_criteria:
            item_name = _normalize_name(item.get("ten_chi_tieu", ""))
            item_limit = item.get("gioi_han", "").lower()
            if any(kw in item_name for kw in gt_val["keywords_name"]):
                limit_match = any(kw in item_limit for kw in gt_val["keywords_limit"])
                found = True
                matched_item = {
                    "scanned_name": item.get("ten_chi_tieu", ""),
                    "scanned_limit": item.get("gioi_han", ""),
                    "limit_accurate": limit_match,
                }
                break
        found_gt[gt_key] = {"matched": found, "detail": matched_item, "required": gt_val["required"]}

    correct_items_count = 0
    accurate_limits_count = 0
    total_required = sum(1 for v in GROUND_TRUTH_POTASSIUM_SORBATE.values() if v["required"])

    print(f"{'Chỉ tiêu Ground Truth':<30} | {'Trạng thái bóc tách':<20} | {'Độ chính xác Giới hạn':<22} | {'Chi tiết bóc tách'}")
    print("-" * 85)
    for gt_key, res in found_gt.items():
        gt_info = GROUND_TRUTH_POTASSIUM_SORBATE[gt_key]
        display_name = gt_info["ten"]
        if res["matched"]:
            correct_items_count += 1
            det = res["detail"]
            if det["limit_accurate"]:
                accurate_limits_count += 1
                lim_stat = "✅ Chuẩn xác 100%"
            else:
                lim_stat = "⚠️ Đúng tên, lệch mô tả"
            stat = "✅ Đã bóc tách"
            detail_str = f"{det['scanned_name'][:25]}... : {det['scanned_limit'][:30]}..."
        else:
            stat = "❌ Thiếu" if gt_info["required"] else "⚪ Không bắt buộc"
            lim_stat = "N/A"
            detail_str = "Không tìm thấy trong bảng"
        print(f"{display_name[:30]:<30} | {stat:<20} | {lim_stat:<22} | {detail_str}")

    print("\n" + "=" * 85)
    print("🔍 [NODE 3]: Sinh Phương pháp Kiểm nghiệm (SOP/Cách làm) chi tiết cho các chỉ tiêu...")
    print("=" * 85)

    criteria_list_formatted = [
        {"ten": item.get("ten_chi_tieu", ""), "gioi_han": item.get("gioi_han", "")}
        for item in usp_criteria
    ]
    for item_coa in coa_criteria:
        name_coa_norm = _normalize_name(item_coa.get("ten_chi_tieu", ""))
        already_has = any(_normalize_name(x.get("ten", "")) == name_coa_norm for x in criteria_list_formatted)
        if not already_has:
            criteria_list_formatted.append(
                {"ten": item_coa.get("ten_chi_tieu", ""), "gioi_han": item_coa.get("gioi_han", "")}
            )

    t0_n3 = time.perf_counter()
    sop_dict = tcnl_generate_methods(
        None,
        criteria_list_formatted,
        provider,
        model,
        keys,
        None,
        bilingual=True,
        files_data=all_files_data,
    )
    dur_n3 = time.perf_counter() - t0_n3

    print(f"   ⏱️ Thời gian sinh Phương pháp (SOP): {dur_n3:.2f}s cho {len(sop_dict)} chỉ tiêu")
    sop_valid_count = 0
    print("\n   📋 Chi tiết SOP/Cách làm được tạo ra:")
    for idx, c in enumerate(criteria_list_formatted, 1):
        ten = c.get("ten", "")
        gh = c.get("gioi_han", "")
        sop_text = sop_dict.get(ten, "") if isinstance(sop_dict, dict) else ""
        if not sop_text and isinstance(sop_dict, list) and idx <= len(sop_dict):
            sop_text = sop_dict[idx - 1]

        sop_text = str(sop_text or "")
        has_content = len(sop_text.strip()) > 30
        has_steps = any(kw in sop_text.lower() for kw in ["dung dịch", "tiến hành", "chuẩn bị", "hòa tan", "hplc", "cân", "mẫu", "pha", "đo", "sắc ký"])
        if has_content and has_steps:
            sop_valid_count += 1

        print(f"\n   🔹 [{idx}] {ten}")
        print(f"      • Giới hạn: {gh}")
        print(f"      • SOP/Cách làm: {sop_text[:180]}..." if len(sop_text) > 180 else f"      • SOP/Cách làm: {sop_text}")

    print("\n" + "=" * 85)
    print("🔍 [NODE 4]: Kiểm tra tính toàn vẹn khi đóng gói biểu mẫu Word TCNL...")
    print("=" * 85)

    tcnl_payload, admin_data = build_tcnl_word_payload(
        criteria_list_formatted, sop_dict, monograph_name, model
    )

    t0_n4 = time.perf_counter()
    dur_n4 = 0.0
    docx_size_kb = 0.0
    word_success = False
    try:
        template_path = os.path.join(ROOT, "Template_Form_TCNL.docx")
        doc_bytes = node_4_generate_word(tcnl_payload, template_path, admin_data, bilingual=True)
        dur_n4 = time.perf_counter() - t0_n4
        docx_size_kb = len(doc_bytes.getvalue()) / 1024.0 if doc_bytes else 0.0
        leftover_tags = verify_rendered_docx_no_leftover_tags(doc_bytes)
        word_success = docx_size_kb > 10.0 and len(leftover_tags) == 0
        print(f"   ✅ Đóng gói file Word hoàn tất: {docx_size_kb:.1f} KB | Leftover tags: {len(leftover_tags)} (Thời gian: {dur_n4:.2f}s)")
    except Exception as e:
        dur_n4 = time.perf_counter() - t0_n4
        print(f"   ❌ Lỗi xuất Word: {e}")

    print("\n" + "=" * 85)
    print("🏆 BẢNG TỔNG KẾT & CHẤM ĐIỂM ĐỘ CHÍNH XÁC VÀ BÓC TÁCH PHÂN TÍCH (TCNL)")
    print("=" * 85)

    ratio_items = min(1.0, correct_items_count / total_required)
    ratio_limits = min(1.0, accurate_limits_count / total_required)
    score_extraction = (ratio_items * 0.5 + ratio_limits * 0.5) * 35.0

    ratio_sop_valid = sop_valid_count / len(criteria_list_formatted) if criteria_list_formatted else 0
    score_sop = ratio_sop_valid * 30.0

    score_monograph = 10.0 if is_name_correct else 0.0
    score_cross_source = 10.0 if (len(usp_criteria) >= 3 and len(coa_criteria) >= 3) else 5.0
    score_cross = score_monograph + score_cross_source

    total_pipeline_time = dur_n0 + dur_n1 + dur_n3 + dur_n4
    score_speed = 10.0 if total_pipeline_time <= 25.0 else (8.0 if total_pipeline_time <= 40.0 else 5.0)
    score_word = 5.0 if word_success else 0.0
    score_output = score_speed + score_word

    total_score = score_extraction + score_sop + score_cross + score_output

    if total_score >= 90:
        grade = "Xuất sắc (Grade A+)"
    elif total_score >= 80:
        grade = "Rất tốt (Grade A)"
    elif total_score >= 70:
        grade = "Tốt (Grade B)"
    elif total_score >= 55:
        grade = "Trung bình (Grade C)"
    else:
        grade = "Cần cải thiện (Grade D)"

    print(f"📊 1. Bóc tách Chỉ tiêu & Giới hạn (Max 35đ)    : {score_extraction:.1f} / 35.0 ({ratio_items * 100:.0f}% chỉ tiêu, {ratio_limits * 100:.0f}% giới hạn chuẩn)")
    print(f"📊 2. Chất lượng Phương pháp & SOP (Max 30đ)     : {score_sop:.1f} / 30.0 ({sop_valid_count}/{len(criteria_list_formatted)} SOP hợp lệ & đầy đủ bước)")
    print(f"📊 3. Nhận diện & Đối chiếu chéo (Max 20đ)       : {score_cross:.1f} / 20.0 (Nhận diện '{monograph_name}', quét đồng thời 2 nguồn)")
    print(f"📊 4. Tốc độ & Toàn vẹn xuất Word (Max 15đ)     : {score_output:.1f} / 15.0 (Tổng pipeline: {total_pipeline_time:.2f}s | Word: {docx_size_kb:.1f} KB)")
    print("-" * 85)
    print(f"🌟 TỔNG ĐIỂM ĐÁNH GIÁ TOÀN DIỆN                  : {total_score:.1f} / 100.0")
    print(f"🏅 XẾP LOẠI NĂNG LỰC HỆ THỐNG                   : {grade}")
    print("=" * 85)


def main():
    _configure_utf8_stdio()
    parser = argparse.ArgumentParser(description="Benchmark TCNL Potassium Sorbate extraction + Word integrity")
    parser.add_argument(
        "--model",
        choices=list(APPROVED_MODELS),
        default=DEFAULT_MODEL,
        help="Google API model ID to benchmark",
    )
    args = parser.parse_args()
    run_tcnl_benchmark(model=args.model)


if __name__ == "__main__":
    main()
