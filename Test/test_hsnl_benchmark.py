# -*- coding: utf-8 -*-
"""
=============================================================================
BENCHMARK: Kiểm tra Tốc Độ & Độ Chính Xác — Chức năng Tạo Hồ Sơ Nguyên Liệu
=============================================================================
Models: gemini-4-neon, gemini-4-hydrogen, gemini-3.8-flash, gemini-3.5-flash-lite (Google API)
Tài liệu test: Test/Potassium Sorbate.pdf      (Chuyên luận USP-NF)
               Test/COA Potassium Sorbate.pdf  (COA Nhà sản xuất)
=============================================================================
Chạy từ thư mục gốc: python Test/test_hsnl_benchmark.py --model gemini-3.8-flash
"""

import argparse
import io
import json
import os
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

# ── Ground Truth: Các chỉ tiêu biết trước của Potassium Sorbate (USP-NF & COA) ──
GROUND_TRUTH = {
    "cam_quan": (
        "Tính chất / Cảm quan",
        "",
        ["white", "trắng", "powder", "bột", "granular", "hạt", "crystalline", "kết tinh"],
    ),
    "dinh_tinh": (
        "Định tính",
        "",
        ["identification", "định tính", "infrared", "hồng ngoại", "potassium", "kali", "191", "197"],
    ),
    "acid_kiem": (
        "Độ kiềm / Acidity or Alkalinity",
        "1.0",
        ["alkalinity", "acidity", "kiềm", "acid", "phenolphthalein", "1.1", "0.80", "1.0", "k2co3"],
    ),
    "mat_khoi_luong_do_say": (
        "Mất khối lượng do làm khô / Loss on drying",
        "1.0",
        ["loss on drying", "làm khô", "105", "3 h", "3 giờ", "1.0", "731"],
    ),
    "dinh_luong": (
        "Định lượng / Assay",
        "98.0",
        ["assay", "định lượng", "98.0", "102.0", "101.0", "hplc", "264", "trifluoroacetic", "dried"],
    ),
    "gioi_han_Potassium": (
        "Hàm lượng Kali / Content of Potassium",
        "24.5",
        ["potassium", "kali", "24.5", "27.6", "hydrochloric", "sodium chloride"],
    ),
    "kim_loai_nang": (
        "Kim loại nặng / Chì / Heavy metals / Lead",
        "10",
        ["heavy metals", "kim loại nặng", "lead", "chì", "pb", "10", "2.0", "mg/kg", "ppm"],
    ),
}

CRITERIA_FOR_TEST = {
    "cam_quan": "Bóc tách tính chất cảm quan, mô tả ngoại quan của nguyên liệu từ tài liệu đính kèm.",
    "dinh_tinh": "Bóc tách toàn bộ phản ứng định tính (A, B), bao gồm thuốc thử, cách làm và kết quả dự kiến.",
    "acid_kiem": "Bóc tách giới hạn và phương pháp thử Độ kiềm / Acid-kiềm (Acidity or Alkalinity / Alkalinity as K2CO3).",
    "mat_khoi_luong_do_say": "Bóc tách yêu cầu Mất khối lượng do làm khô (Loss on drying ở 105°C trong 3 giờ, giới hạn không quá 1,0%).",
    "dinh_luong": "Bóc tách phương pháp định lượng (Assay) bằng HPLC, gồm cách cân, pha dung dịch, điều kiện sắc ký và công thức tính toán.",
    "gioi_han_Potassium": "Bóc tách phương pháp và giới hạn Hàm lượng Kali (Content of Potassium, 24,5% - 27,6%).",
    "kim_loai_nang": "Bóc tách giới hạn và thông tin chỉ tiêu Kim loại nặng / Chì (Heavy metals / Lead).",
}


def _configure_utf8_stdio() -> None:
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf_8"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


class MockFile:
    """Giả lập Streamlit UploadedFile để dùng với prepare_file_for_ai()."""

    def __init__(self, path):
        self.path = path
        self.name = os.path.basename(path)
        with open(path, "rb") as f:
            self._data = f.read()
        self._pos = 0

    def seek(self, pos):
        self._pos = pos

    def read(self):
        return self._data

    def tell(self):
        return self._pos


def score_result(result: dict) -> dict:
    """
    Đánh giá độ chính xác kết quả so với ground truth.
    Thang điểm mỗi chỉ tiêu: 20 điểm tối đa:
      - 8 điểm: chỉ tiêu được tìm thấy (không phải XOA_HANG)
      - 6 điểm: trường yeu_cau/gioi_han không rỗng
      - 6 điểm: sop_text có nội dung chi tiết (>80 ký tự) và chứa ít nhất 1 từ khóa
    """
    scores = {}
    total = 0
    max_total = len(GROUND_TRUTH) * 20

    for crit_id, (display_name, _expected_limit, keywords) in GROUND_TRUTH.items():
        score = 0
        details = []

        entry = result.get(crit_id, {})
        if not entry or not isinstance(entry, dict):
            scores[crit_id] = {
                "name": display_name,
                "score": 0,
                "max": 20,
                "details": ["❌ Không tìm thấy chỉ tiêu trong kết quả"],
            }
            continue

        chot = entry.get("chot", "")
        yeu_cau = entry.get("yeu_cau", "")
        gioi_han = entry.get("gioi_han", "")
        duoc_dien = entry.get("duoc_dien", "") or entry.get("sop_text", "")
        tieu_chuan = entry.get("tieu_chuan", "")
        coa_text = entry.get("coa", "")

        all_sop = " ".join(filter(None, [chot, duoc_dien, tieu_chuan, coa_text, yeu_cau]))
        all_sop_lower = all_sop.lower()

        main_text = chot or duoc_dien or tieu_chuan or coa_text
        if main_text and "XOA_HANG" not in str(main_text).upper() and "XOA_DONG" not in str(main_text).upper():
            score += 8
            details.append("✅ Chỉ tiêu được tìm thấy (+8)")
        else:
            details.append(f"❌ Chỉ tiêu rỗng hoặc bị XOA (chot={chot[:50] if chot else 'N/A'})")

        has_limit = bool((yeu_cau and len(yeu_cau.strip()) > 3) or (gioi_han and len(gioi_han.strip()) > 0))
        if has_limit:
            score += 6
            details.append(f"✅ Có yêu cầu/giới hạn: yeu_cau={yeu_cau[:60]!r} (+6)")
        else:
            details.append("❌ Thiếu yêu cầu/giới hạn")

        has_detail = len(all_sop) > 80
        keyword_hits = [kw for kw in keywords if kw.lower() in all_sop_lower]
        if has_detail and keyword_hits:
            score += 6
            details.append(f"✅ SOP chi tiết ({len(all_sop)} ký tự), từ khóa: {keyword_hits[:3]} (+6)")
        elif has_detail:
            score += 3
            details.append(f"⚠️ SOP có nội dung ({len(all_sop)} ký tự) nhưng thiếu từ khóa (+3)")
        else:
            details.append(f"❌ SOP quá ngắn ({len(all_sop)} ký tự)")

        scores[crit_id] = {
            "name": display_name,
            "score": score,
            "max": 20,
            "details": details,
            "chot_preview": str(main_text)[:200] if main_text else "",
        }
        total += score

    return {
        "per_criteria": scores,
        "total_score": total,
        "max_score": max_total,
        "accuracy_pct": round(total / max_total * 100, 1) if max_total > 0 else 0,
    }


def print_separator(char="=", width=70):
    print(char * width)


def print_score_report(scoring: dict, label: str = ""):
    print_separator()
    print(f"📊 BÁO CÁO ĐỘ CHÍNH XÁC{' — ' + label if label else ''}")
    print_separator()

    per = scoring["per_criteria"]
    for _crit_id, info in per.items():
        pct = round(info["score"] / info["max"] * 100)
        bar = "█" * (pct // 10) + "░" * (10 - pct // 10)
        print(f"\n  [{bar}] {pct:3d}%  {info['name']}  ({info['score']}/{info['max']})")
        for d in info["details"]:
            print(f"         {d}")
        if info.get("chot_preview"):
            preview = info["chot_preview"].replace("\n", " ")[:120]
            print(f"         📄 Preview: {preview}...")

    print_separator("-")
    total = scoring["total_score"]
    mx = scoring["max_score"]
    acc = scoring["accuracy_pct"]
    emoji = "🏆" if acc >= 80 else "✅" if acc >= 60 else "⚠️" if acc >= 40 else "❌"
    print(f"\n  {emoji} TỔNG ĐIỂM: {total}/{mx} = {acc}%")
    print_separator()


def run_benchmark(label: str = "BASELINE", model: str = DEFAULT_MODEL):
    print_separator("═")
    print(f"🚀 BENCHMARK: {label}")
    print(f"   Model: {model} | Provider: Google API")
    print("   Test files: Test/Potassium Sorbate.pdf + Test/COA Potassium Sorbate.pdf")
    print_separator("═")

    PROVIDER = "Google API"
    MODEL = model

    from core.key_manager import get_active_keys, load_api_keys

    keys = get_active_keys(PROVIDER, MODEL)
    if not keys:
        key_data = load_api_keys()
        keys = [
            item["key_string"]
            for item in key_data.get("keys", [])
            if item.get("provider") == PROVIDER
            and item.get("is_active") is True
            and item.get("key_string", "")
            and item.get("key_string", "") != "[GIẢI MÃ THẤT BẠI]"
        ]
        if not keys:
            print("❌ KHÔNG CÓ API KEY NÀO! Vui lòng cấu hình API key trong ứng dụng trước.")
            return None

    print(f"   ✅ Tìm thấy {len(keys)} API key(s)\n")

    usp_path = os.path.join(BASE_TEST_DIR, "Potassium Sorbate.pdf")
    coa_path = os.path.join(BASE_TEST_DIR, "COA Potassium Sorbate.pdf")

    for p in (usp_path, coa_path):
        if not os.path.exists(p):
            print(f"❌ File không tồn tại: {p}")
            return None

    mock_usp = MockFile(usp_path)
    mock_coa = MockFile(coa_path)

    print(f"   📁 USP file: {os.path.getsize(usp_path) / 1024:.1f} KB")
    print(f"   📁 COA file: {os.path.getsize(coa_path) / 1024:.1f} KB\n")

    print_separator("─")
    print("📡 PHASE 1: node_phase_1_scan_metadata()")
    print_separator("─")

    from core.doc_processor import (
        get_dynamic_method_instructions,
        node_phase_1_scan_metadata,
        node_phase_2_deep_extract_v2,
        prepare_file_for_ai,
    )

    t0 = time.perf_counter()
    meta_result = node_phase_1_scan_metadata([mock_usp, mock_coa], PROVIDER, MODEL, keys, None)
    t1 = time.perf_counter()
    phase1_time = t1 - t0

    print(f"⏱️  Thời gian Phase 1: {phase1_time:.2f} giây")
    print("📋 Kết quả metadata:")
    print(f"   Tên chuyên luận: {meta_result.get('Ten_chuyen_luan', 'N/A')}")
    print(f"   Nguồn tài liệu:  {meta_result.get('Nguon_tai_lieu', 'N/A')}")
    found_criteria = meta_result.get("Danh_sach_TEN_cac_chi_tieu", [])
    print(f"   Số chỉ tiêu phát hiện: {len(found_criteria)}")
    for c in found_criteria[:15]:
        print(f"     • {c}")
    if len(found_criteria) > 15:
        print(f"     ... và {len(found_criteria) - 15} chỉ tiêu nữa")
    print()

    print_separator("─")
    print("🔬 PHASE 2: node_phase_2_deep_extract_v2() — Song song theo nguồn")
    print(f"   Số chỉ tiêu test: {len(CRITERIA_FOR_TEST)}")
    print_separator("─")

    mock_usp.seek(0)
    mock_coa.seek(0)

    files_data_usp = prepare_file_for_ai([mock_usp])
    files_data_coa = prepare_file_for_ai([mock_coa])

    files_by_source = {
        "Dược điển": files_data_usp,
        "COA": files_data_coa,
    }

    _, criteria_master, _ = get_dynamic_method_instructions()
    dictionary_rules = "\n".join(
        f"    - {v['tu_dien_dich']}"
        for _k, v in criteria_master.items()
        if v.get("tu_dien_dich", "").strip()
    )

    t2 = time.perf_counter()
    raw_result = node_phase_2_deep_extract_v2(
        source_files_dict=files_by_source,
        extra_files_data=[],
        criteria_config=CRITERIA_FOR_TEST,
        dictionary_rules=dictionary_rules,
        provider=PROVIDER,
        model=MODEL,
        google_keys=keys,
        openai_keys=None,
        bilingual=True,
        chunk_size=0,
        max_workers=None,
    )
    t3 = time.perf_counter()
    phase2_time = t3 - t2
    total_time = t3 - t0

    print(f"⏱️  Thời gian Phase 2: {phase2_time:.2f} giây")
    print(f"⏱️  Tổng thời gian:    {total_time:.2f} giây\n")

    scoring = score_result(raw_result)
    print_score_report(scoring, label)

    result_path = os.path.join(BASE_TEST_DIR, f"result_{label.lower().replace(' ', '_')}.json")
    try:
        with open(result_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "label": label,
                    "model": MODEL,
                    "phase1_time_sec": round(phase1_time, 2),
                    "phase2_time_sec": round(phase2_time, 2),
                    "total_time_sec": round(total_time, 2),
                    "accuracy_pct": scoring["accuracy_pct"],
                    "total_score": scoring["total_score"],
                    "max_score": scoring["max_score"],
                    "meta_result": meta_result,
                    "raw_result": raw_result,
                    "scoring": scoring,
                },
                f,
                ensure_ascii=False,
                indent=2,
            )
        print(f"💾 Đã lưu kết quả chi tiết: {result_path}")
    except Exception as e:
        print(f"⚠️ Không lưu được file kết quả: {e}")

    return {
        "label": label,
        "phase1_time": phase1_time,
        "phase2_time": phase2_time,
        "total_time": total_time,
        "accuracy_pct": scoring["accuracy_pct"],
        "total_score": scoring["total_score"],
        "max_score": scoring["max_score"],
        "scoring": scoring,
        "raw_result": raw_result,
    }


def compare_results(baseline: dict, improved: dict):
    print_separator("═")
    print("📊 SO SÁNH TRƯỚC/SAU CẢI THIỆN")
    print_separator("═")

    def delta_arrow(before, after, higher_is_better=True):
        diff = after - before
        if abs(diff) < 0.01:
            return "→ Không đổi"
        up = diff > 0
        emoji = ("⬆️" if up else "⬇️") if higher_is_better else ("⬇️" if up else "⬆️")
        return f"{emoji} {'+' if diff > 0 else ''}{diff:.2f}"

    print(f"\n  {'Tiêu chí':<35} {'Baseline':>12} {'Improved':>12} {'Thay đổi':>20}")
    print(f"  {'-' * 35} {'-' * 12} {'-' * 12} {'-' * 20}")

    b_t1 = baseline.get("phase1_time_sec", baseline.get("phase1_time", 0))
    i_t1 = improved.get("phase1_time_sec", improved.get("phase1_time", 0))
    print(f"  {'Phase 1 (giay)':<35} {b_t1:>12.2f} {i_t1:>12.2f} {delta_arrow(b_t1, i_t1, False):>20}")

    b_t2 = baseline.get("phase2_time_sec", baseline.get("phase2_time", 0))
    i_t2 = improved.get("phase2_time_sec", improved.get("phase2_time", 0))
    print(f"  {'Phase 2 (giay)':<35} {b_t2:>12.2f} {i_t2:>12.2f} {delta_arrow(b_t2, i_t2, False):>20}")

    b_tt = baseline.get("total_time_sec", baseline.get("total_time", 0))
    i_tt = improved.get("total_time_sec", improved.get("total_time", 0))
    pct_speedup = round((b_tt - i_tt) / b_tt * 100, 1) if b_tt > 0 else 0
    print(f"  {'Tong thoi gian (giay)':<35} {b_tt:>12.2f} {i_tt:>12.2f} {delta_arrow(b_tt, i_tt, False):>20}")

    b_acc = baseline.get("accuracy_pct", 0)
    i_acc = improved.get("accuracy_pct", 0)
    print(f"  {'🎯 Độ chính xác (%)':<35} {b_acc:>12.1f} {i_acc:>12.1f} {delta_arrow(b_acc, i_acc, True):>20}")

    b_sc = baseline.get("total_score", 0)
    i_sc = improved.get("total_score", 0)
    b_mx = baseline.get("max_score", 0)
    print(f"  {'🎯 Điểm tổng':<35} {b_sc}/{b_mx}{'':>4} {i_sc}/{b_mx}{'':>4} {delta_arrow(b_sc, i_sc, True):>20}")

    print(f"\n  🚀 Tăng tốc tổng: {pct_speedup:+.1f}%")
    acc_delta = i_acc - b_acc
    print(f"  🎯 Tăng chính xác: {acc_delta:+.1f} điểm %")
    print_separator("═")


def main():
    _configure_utf8_stdio()
    parser = argparse.ArgumentParser(description="Benchmark HSNL profile generation (Potassium Sorbate)")
    parser.add_argument(
        "--mode",
        choices=["baseline", "improved", "compare"],
        default="baseline",
        help="baseline=đo lần đầu, improved=đo sau cải thiện, compare=so sánh 2 file",
    )
    parser.add_argument(
        "--model",
        choices=list(APPROVED_MODELS),
        default=DEFAULT_MODEL,
        help="Google API model ID to benchmark",
    )
    args = parser.parse_args()

    if args.mode == "baseline":
        run_benchmark("BASELINE", model=args.model)
    elif args.mode == "improved":
        run_benchmark("IMPROVED", model=args.model)
    elif args.mode == "compare":
        b_path = os.path.join(BASE_TEST_DIR, "result_baseline.json")
        i_path = os.path.join(BASE_TEST_DIR, "result_improved.json")
        if not os.path.exists(b_path) or not os.path.exists(i_path):
            print("❌ Cần chạy --mode baseline và --mode improved trước!")
        else:
            with open(b_path, encoding="utf-8") as f:
                baseline = json.load(f)
            with open(i_path, encoding="utf-8") as f:
                improved = json.load(f)
            compare_results(baseline, improved)


if __name__ == "__main__":
    main()
