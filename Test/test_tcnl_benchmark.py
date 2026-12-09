# -*- coding: utf-8 -*-
"""
=============================================================================
BENCHMARK: Toc Do & Do Chinh Xac --- Tao Tieu Chuan Nguyen Lieu (TCNL)
=============================================================================
Models: gemini-4-neon, gemini-4-hydrogen, gemini-3.8-flash, gemini-3.5-flash-lite
File test: Test/Potassium Sorbate.pdf      (Chuyen luan USP-NF)
           Test/COA Potassium Sorbate.pdf  (COA Nha san xuat)
=============================================================================
Chay tu thu muc goc: python Test/test_tcnl_benchmark.py --model gemini-3.8-flash
"""

import argparse
import concurrent.futures
import io
import json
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
PROVIDER = "Google API"
DEFAULT_MODEL = "gemini-3.8-flash"

# ── Ground truth: Potassium Sorbate (USP-NF & COA) ──────────────────────────
# Format: (ten_hien_thi, tu_khoa_gioi_han, tu_khoa_sop, tu_khoa_cam)
GROUND_TRUTH_CRITERIA = {
    "tinh_chat": (
        "Tinh chat / Description / Appearance",
        ["white", "trang", "powder", "bot", "granular", "hat", "crystalline", "ket tinh"],
        [],
        [],
    ),
    "dinh_tinh_A": (
        "Dinh tinh A / Identification A (Potassium)",
        ["potassium", "kali", "191", "meets", "dat"],
        ["10 ml", "water", "nuoc", "potassium", "kali"],
        [],
    ),
    "dinh_tinh_B": (
        "Dinh tinh B / Identification B (Infrared)",
        ["infrared", "hong ngoai", "ir", "197", "197a", "197k", "spectroscopic"],
        ["infrared", "hong ngoai", "197"],
        [],
    ),
    "do_kiem": (
        "Do kiem / Acidity or Alkalinity",
        ["1.0", "1,0", "1.1", "0.80", "k2co3", "alkalinity", "acidity"],
        ["phenolphthalein", "sodium hydroxide", "hydrochloric", "naoh", "hcl", "20 ml"],
        [],
    ),
    "mat_khoi_luong_do_say": (
        "Mat khoi luong do lam kho / Loss on drying",
        ["1.0", "1,0", "1%", "105", "3 h", "3 gio", "nmt", "khong qua"],
        ["105", "3 h", "3 gio", "drying", "say"],
        [],
    ),
    "dinh_luong_assay": (
        "Dinh luong / Assay (Content of Potassium Sorbate)",
        ["98.0", "98,0", "102.0", "102,0", "101.0", "dried", "khan"],
        ["hplc", "264", "trifluoroacetic", "methanol", "1.0 ml/min", "sac ky"],
        [],
    ),
    "ham_luong_kali": (
        "Ham luong Kali / Content of Potassium",
        ["24.5", "24,5", "27.6", "27,6"],
        ["hydrochloric", "sodium chloride", "potassium", "kali"],
        [],
    ),
    "gioi_han_aldehyd": (
        "Gioi han Aldehyd / Limit of Aldehyde",
        ["0.15", "0,15", "0.1", "nmt", "khong qua", "acetaldehyde"],
        ["fuchsin", "2-propanol", "acetaldehyde", "30 min", "30 phut"],
        [],
    ),
    "kim_loai_nang_chi": (
        "Kim loai nang / Chi / Heavy metals / Lead",
        ["10", "2.0", "mg/kg", "ppm", "lead", "pb"],
        ["theo", "nha san xuat", "coa", "manufacturer", "pb", "heavy"],
        [],
    ),
}


def _configure_utf8_stdio() -> None:
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf_8"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


class MockFile:
    def __init__(self, path):
        self.path = path
        self.name = os.path.basename(path)
        with open(path, "rb") as f:
            self._data = f.read()

    def seek(self, pos):
        pass

    def read(self):
        return self._data

    def tell(self):
        return 0


def sep(char="=", w=70):
    print(char * w)


def _norm_vn(s: str) -> str:
    if not s:
        return ""
    s = str(s).lower()
    char_map = {
        "à": "a", "á": "a", "ả": "a", "ã": "a", "ạ": "a",
        "ă": "a", "ằ": "a", "ắ": "a", "ẳ": "a", "ẵ": "a", "ặ": "a",
        "â": "a", "ầ": "a", "ấ": "a", "ẩ": "a", "ẫ": "a", "ậ": "a",
        "è": "e", "é": "e", "ẻ": "e", "ẽ": "e", "ẹ": "e",
        "ê": "e", "ề": "e", "ế": "e", "ể": "e", "ễ": "e", "ệ": "e",
        "ì": "i", "í": "i", "ỉ": "i", "ĩ": "i", "ị": "i",
        "ò": "o", "ó": "o", "ỏ": "o", "õ": "o", "ọ": "o",
        "ô": "o", "ồ": "o", "ố": "o", "ổ": "o", "ỗ": "o", "ộ": "o",
        "ơ": "o", "ờ": "o", "ớ": "o", "ở": "o", "ỡ": "o", "ợ": "o",
        "ù": "u", "ú": "u", "ủ": "u", "ũ": "u", "ụ": "u",
        "ư": "u", "ừ": "u", "ứ": "u", "ử": "u", "ữ": "u", "ự": "u",
        "ỳ": "y", "ý": "y", "ỷ": "y", "ỹ": "y", "ỵ": "y",
        "đ": "d",
    }
    s = "".join(char_map.get(c, c) for c in s)
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def score_scan(scanned_list: list) -> dict:
    scanned_norms = [(_norm_vn(x.get("ten_chi_tieu", "")), x.get("gioi_han", "")) for x in scanned_list]
    scores = {}
    total = 0
    max_total = len(GROUND_TRUTH_CRITERIA) * 20

    for crit_id, gt_tuple in GROUND_TRUTH_CRITERIA.items():
        display_name, limit_kws = gt_tuple[0], gt_tuple[1]
        score = 0
        details = []
        matched_gl = ""
        norm_display = _norm_vn(display_name)
        best_match_gl = ""
        best_match_score = 0

        for scanned_norm, scanned_gl in scanned_norms:
            is_id_scanned = "dinh tinh" in scanned_norm or "identification" in scanned_norm
            is_id_gt = "dinh tinh" in norm_display or "identification" in norm_display
            if is_id_scanned and is_id_gt:
                suffixes = {"a", "b", "c", "d", "nhom", "group"}
                if (set(scanned_norm.split()) & suffixes) != (set(norm_display.split()) & suffixes):
                    continue

            def _kw_match(kw, text):
                if len(kw) > 3:
                    return kw in text
                return bool(re.search(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])", text))

            kw_hits = sum(1 for kw in norm_display.split() if len(kw) >= 1 and _kw_match(kw, scanned_norm))
            if kw_hits > best_match_score:
                best_match_score = kw_hits
                best_match_gl = scanned_gl

        if best_match_score >= 1:
            score += 10
            details.append(f"[OK] Chi tieu duoc phat hien (match={best_match_score} tu khoa) (+10)")
            matched_gl = best_match_gl
        else:
            details.append("[FAIL] Chi tieu KHONG duoc phat hien trong ket qua scan")

        if matched_gl and len(matched_gl.strip()) > 3:
            score += 5
            details.append(f"[OK] Gioi han khong rong: {matched_gl[:80]!r} (+5)")
        else:
            details.append("[FAIL] Gioi han rong hoac qua ngan")

        gl_norm = _norm_vn(matched_gl)
        kw_hits = [kw for kw in limit_kws if _norm_vn(kw) in gl_norm]
        if kw_hits:
            score += 5
            details.append(f"[OK] Gioi han chua tu khoa: {kw_hits[:3]} (+5)")
        elif not limit_kws:
            score += 5
            details.append("[OK] Khong co tu khoa kiem tra (+5)")
        else:
            details.append(f"[FAIL] Thieu tu khoa trong gioi han: {limit_kws[:3]}")

        scores[crit_id] = {
            "name": display_name,
            "score": score,
            "max": 20,
            "details": details,
            "matched_gl": matched_gl[:200] if matched_gl else "",
        }
        total += score

    return {
        "per_criteria": scores,
        "total_score": total,
        "max_score": max_total,
        "accuracy_pct": round(total / max_total * 100, 1) if max_total else 0,
    }


def score_methods(methods_dict: dict, _scanned_list: list) -> dict:
    methods_lower = {_norm_vn(k): v for k, v in methods_dict.items()}
    scores = {}
    total = 0
    max_total = len(GROUND_TRUTH_CRITERIA) * 20

    for crit_id, gt_tuple in GROUND_TRUTH_CRITERIA.items():
        display_name = gt_tuple[0]
        sop_kws = gt_tuple[2]
        forbidden_kws = gt_tuple[3] if len(gt_tuple) >= 4 else []
        score = 0
        details = []
        norm_display = _norm_vn(display_name)
        best_val = ""
        best_score = 0

        for mk, mv in methods_lower.items():
            is_id_scanned = "dinh tinh" in mk or "identification" in mk
            is_id_gt = "dinh tinh" in norm_display or "identification" in norm_display
            if is_id_scanned and is_id_gt:
                suffixes = {"a", "b", "c", "d", "nhom", "group"}
                if (set(mk.split()) & suffixes) != (set(norm_display.split()) & suffixes):
                    continue

            def _kw_match_m(kw, text):
                if len(kw) > 3:
                    return kw in text
                return bool(re.search(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])", text))

            kw_hits = sum(1 for kw in norm_display.split() if len(kw) >= 1 and _kw_match_m(kw, mk))
            if kw_hits > best_score:
                best_score = kw_hits
                best_val = mv or ""

        if best_val and len(str(best_val).strip()) > 50:
            score += 8
            details.append(f"[OK] Co phuong phap ({len(best_val)} ky tu) (+8)")
        else:
            details.append(f"[FAIL] Khong co / qua ngan ({len(str(best_val))} ky tu)")

        val_norm = _norm_vn(best_val)
        forbidden_hits = [kw for kw in forbidden_kws if _norm_vn(kw) in val_norm]

        if sop_kws:
            sop_hits = [kw for kw in sop_kws if _norm_vn(kw) in val_norm]
            if sop_hits:
                score += 6
                details.append(f"[OK] Chua tu khoa SOP: {sop_hits[:3]} (+6)")
            else:
                details.append(f"[FAIL] Thieu tu khoa SOP: {sop_kws[:3]}")
        else:
            score += 6
            details.append("[OK] Khong co tu khoa SOP kiem tra (+6)")

        if best_score >= 1:
            score += 6
            details.append(f"[OK] Ten chi tieu nhan dien dung (match={best_score}) (+6)")
        else:
            details.append("[FAIL] Ten chi tieu KHONG khop trong methods dict")

        if forbidden_hits:
            score = max(0, score - 15)
            details.append(f"[FAIL] BIA DAT THONG TIN (Chua tu khoa cam: {forbidden_hits[:4]}) (-15)")

        scores[crit_id] = {
            "name": display_name,
            "score": score,
            "max": 20,
            "details": details,
            "method_preview": str(best_val)[:200] if best_val else "",
        }
        total += score

    return {
        "per_criteria": scores,
        "total_score": total,
        "max_score": max_total,
        "accuracy_pct": round(total / max_total * 100, 1) if max_total else 0,
    }


def print_score_report(scoring: dict, title: str):
    sep()
    print(f"[SCORING] {title}")
    sep()
    for _crit_id, info in scoring["per_criteria"].items():
        pct = round(info["score"] / info["max"] * 100)
        bar = "#" * (pct // 10) + "." * (10 - pct // 10)
        print(f"\n  [{bar}] {pct:3d}%  {info['name']}  ({info['score']}/{info['max']})")
        for d in info["details"]:
            print(f"         {d}")
        if info.get("matched_gl"):
            print(f"         Gioi han: {info['matched_gl'][:100]}...")
        if info.get("method_preview"):
            print(f"         SOP preview: {info['method_preview'][:120].replace(chr(10), ' ')}...")
    sep("-")
    acc = scoring["accuracy_pct"]
    emoji = "EXCELLENT" if acc >= 85 else ("GOOD" if acc >= 70 else ("FAIR" if acc >= 50 else "POOR"))
    print(f"\n  [{emoji}] TONG DIEM: {scoring['total_score']}/{scoring['max_score']} = {acc}%")
    sep()


def run_tcnl_benchmark(label: str = "BASELINE", model: str = DEFAULT_MODEL):
    sep("=")
    print(f"[BENCHMARK] {label}")
    print(f"   Model: {model} | Provider: {PROVIDER}")
    print("   Test: Potassium Sorbate (USP-NF + COA)")
    sep("=")

    from core.key_manager import get_active_keys, load_api_keys

    keys = get_active_keys(PROVIDER, model)
    if not keys:
        kd = load_api_keys()
        keys = [
            i["key_string"]
            for i in kd.get("keys", [])
            if i.get("provider") == PROVIDER
            and i.get("is_active")
            and i.get("key_string", "") not in ("", "[GIẢI MÃ THẤT BẠI]")
        ]
    if not keys:
        print("KHONG CO API KEY!")
        return None

    print(f"   Tim thay {len(keys)} API key(s)\n")

    usp_path = os.path.join(BASE_TEST_DIR, "Potassium Sorbate.pdf")
    coa_path = os.path.join(BASE_TEST_DIR, "COA Potassium Sorbate.pdf")
    for p in (usp_path, coa_path):
        if not os.path.exists(p):
            print(f"KHONG TIM THAY: {p}")
            return None

    mock_usp = MockFile(usp_path)
    mock_coa = MockFile(coa_path)
    print(f"   USP file: {os.path.getsize(usp_path) / 1024:.1f} KB")
    print(f"   COA file: {os.path.getsize(coa_path) / 1024:.1f} KB\n")

    from core.doc_processor import (
        prepare_file_for_ai,
        tcnl_extract_monograph_name,
        tcnl_generate_methods,
        tcnl_scan_criteria_and_limits,
    )

    t_enc0 = time.perf_counter()
    files_data_usp = prepare_file_for_ai([mock_usp])
    files_data_coa = prepare_file_for_ai([mock_coa])
    all_files_data = files_data_usp + files_data_coa
    t_enc1 = time.perf_counter()
    print(f"   [Encode] {t_enc1 - t_enc0:.2f}s\n")

    sep("-")
    print("[Node 0] tcnl_extract_monograph_name()")
    sep("-")
    t0 = time.perf_counter()
    monograph = tcnl_extract_monograph_name(None, PROVIDER, model, keys, None, files_data=files_data_usp)
    t1 = time.perf_counter()
    node0_time = t1 - t0
    print(f"   Ten chuyen luan: {monograph!r}")
    print(f"   Thoi gian: {node0_time:.2f}s\n")

    sep("-")
    print("[Node 1] tcnl_scan_criteria_and_limits() x 2 nguon (song song)")
    sep("-")
    t2 = time.perf_counter()
    scan_results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        fut_map = {
            ex.submit(
                tcnl_scan_criteria_and_limits,
                None,
                "Dược điển USP",
                PROVIDER,
                model,
                keys,
                None,
                True,
                files_data_usp,
                monograph_name=monograph,
            ): "Dược điển USP",
            ex.submit(
                tcnl_scan_criteria_and_limits,
                None,
                "COA",
                PROVIDER,
                model,
                keys,
                None,
                True,
                files_data_coa,
                monograph_name=monograph,
            ): "COA",
        }
        for fut in concurrent.futures.as_completed(fut_map):
            lbl = fut_map[fut]
            try:
                scan_results[lbl] = fut.result()
            except Exception as e:
                print(f"   LOI scan '{lbl}': {e}")
                scan_results[lbl] = []
    t3 = time.perf_counter()
    node1_time = t3 - t2

    usp_list = scan_results.get("Dược điển USP", [])
    coa_list = scan_results.get("COA", [])
    print(f"   USP scan: {len(usp_list)} chi tieu")
    for x in usp_list[:12]:
        print(f"     - {x.get('ten_chi_tieu', '')}: {x.get('gioi_han', '')[:60]}")
    if len(usp_list) > 12:
        print(f"     ... va {len(usp_list) - 12} chi tieu nua")
    print(f"\n   COA scan: {len(coa_list)} chi tieu")
    for x in coa_list[:6]:
        print(f"     - {x.get('ten_chi_tieu', '')}: {x.get('gioi_han', '')[:60]}")
    print(f"\n   Thoi gian Node 1: {node1_time:.2f}s\n")

    combined_list = usp_list + [
        x
        for x in coa_list
        if not any(
            y.get("ten_chi_tieu", "").lower()[:15] == x.get("ten_chi_tieu", "").lower()[:15]
            for y in usp_list
        )
    ]
    scan_scoring = score_scan(combined_list)
    print_score_report(scan_scoring, f"Do chinh xac Node 1 (Scan) -- {label}")

    sep("-")
    FIXED_CRITERIA_FOR_NODE2 = [
        {
            "ten": "Tính chất / Description / Appearance",
            "gioi_han": "Bột kết tinh hoặc dạng hạt màu trắng / White crystalline powder or granular",
        },
        {
            "ten": "Định tính A (Kali) / Identification A (Potassium)",
            "gioi_han": "Đáp ứng phép thử chung định tính Kali (<191>) / Meets the requirements (<191> Potassium)",
        },
        {
            "ten": "Định tính B (Phổ hấp thụ hồng ngoại) / Identification B (Infrared)",
            "gioi_han": "Phổ hấp thụ hồng ngoại (<197A> hoặc <197K>) phù hợp chuẩn / Infrared Spectroscopy: 197A or 197K",
        },
        {
            "ten": "Độ kiềm / Acidity or Alkalinity",
            "gioi_han": "NMT 1,1 mL NaOH 0,10 N hoặc NMT 0,80 mL HCl 0,10 N (hoặc ≤ 1,0% tính theo K2CO3)",
        },
        {
            "ten": "Mất khối lượng do làm khô / Loss on drying",
            "gioi_han": "Không quá 1,0% (sấy ở 105°C trong 3 giờ) / NMT 1.0% (105°, 3 h)",
        },
        {
            "ten": "Định lượng / Assay (Content of Potassium Sorbate)",
            "gioi_han": "98,0% đến 102,0% (tính trên chế phẩm đã sấy khô) / 98.0%–102.0% on the dried basis",
        },
        {
            "ten": "Hàm lượng Kali / Content of Potassium",
            "gioi_han": "24,5% đến 27,6% / 24.5%–27.6%",
        },
        {
            "ten": "Giới hạn Aldehyd / Limit of Aldehyde",
            "gioi_han": "Không quá 0,15% (tính theo acetaldehyde) / NMT 0.15%, as acetaldehyde",
        },
        {
            "ten": "Kim loại nặng / Chì / Heavy metals / Lead",
            "gioi_han": "Kim loại nặng ≤ 10 mg/kg; Chì (Pb) ≤ 2,0 mg/kg",
        },
    ]
    criteria_for_gen = FIXED_CRITERIA_FOR_NODE2
    print(f"[Node 2] tcnl_generate_methods() -- {len(criteria_for_gen)} chi tieu (FIXED list)")
    sep("-")
    t4 = time.perf_counter()
    methods = tcnl_generate_methods(
        None,
        criteria_for_gen,
        PROVIDER,
        model,
        keys,
        None,
        chunk_size=None,
        max_workers=None,
        bilingual=True,
        files_data=all_files_data,
    )
    t5 = time.perf_counter()
    node2_time = t5 - t4
    total_time = t5 - t_enc0

    print(f"   So phuong phap sinh duoc: {len(methods)}")
    for k, v in list(methods.items())[:5]:
        print(f"   [{k[:40]}]: {str(v)[:80].replace(chr(10), ' ')}...")
    print(f"\n   Thoi gian Node 2: {node2_time:.2f}s")
    print(f"   Tong thoi gian:   {total_time:.2f}s\n")

    methods_scoring = score_methods(methods, combined_list)
    print_score_report(methods_scoring, f"Do chinh xac Node 2 (Methods) -- {label}")

    combined_acc = round((scan_scoring["accuracy_pct"] + methods_scoring["accuracy_pct"]) / 2, 1)

    result = {
        "label": label,
        "model": model,
        "node0_time_sec": round(node0_time, 2),
        "node1_time_sec": round(node1_time, 2),
        "node2_time_sec": round(node2_time, 2),
        "total_time_sec": round(total_time, 2),
        "monograph_name": monograph,
        "usp_criteria_count": len(usp_list),
        "coa_criteria_count": len(coa_list),
        "methods_count": len(methods),
        "scan_accuracy_pct": scan_scoring["accuracy_pct"],
        "methods_accuracy_pct": methods_scoring["accuracy_pct"],
        "combined_accuracy_pct": combined_acc,
        "scan_scoring": scan_scoring,
        "methods_scoring": methods_scoring,
        "usp_list": usp_list,
        "methods": methods,
    }
    out = os.path.join(BASE_TEST_DIR, f"result_tcnl_{label.lower().replace(' ', '_')}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"[SAVED] {out}")
    return result


def compare_tcnl(b: dict, i: dict):
    sep("=")
    print("SO SANH TRUOC/SAU CAI THIEN (TCNL)")
    sep("=")

    def arrow(bv, iv, higher_good=True):
        d = iv - bv
        if abs(d) < 0.05:
            return "-> Khong doi"
        return ("UP " if d > 0 else "DN ") + f"{d:+.2f}" + (" (BETTER)" if (d > 0) == higher_good else " (WORSE)")

    b_count = b.get("usp_criteria_count", b.get("ep_criteria_count", 0))
    i_count = i.get("usp_criteria_count", i.get("ep_criteria_count", 0))
    rows = [
        ("Node 0 - Trich ten (s)", b["node0_time_sec"], i["node0_time_sec"], False),
        ("Node 1 - Scan (s)", b["node1_time_sec"], i["node1_time_sec"], False),
        ("Node 2 - Methods (s)", b["node2_time_sec"], i["node2_time_sec"], False),
        ("Tong thoi gian (s)", b["total_time_sec"], i["total_time_sec"], False),
        ("USP chi tieu tim thay", b_count, i_count, True),
        ("Scan accuracy (%)", b["scan_accuracy_pct"], i["scan_accuracy_pct"], True),
        ("Methods accuracy (%)", b["methods_accuracy_pct"], i["methods_accuracy_pct"], True),
        ("Combined accuracy (%)", b["combined_accuracy_pct"], i["combined_accuracy_pct"], True),
    ]
    print(f"  {'Tieu chi':<35} {'Baseline':>12} {'Improved':>12} {'Thay doi':>22}")
    print(f"  {'-' * 35} {'-' * 12} {'-' * 12} {'-' * 22}")
    for name, bv, iv, hg in rows:
        print(f"  {name:<35} {bv:>12.2f} {iv:>12.2f} {arrow(bv, iv, hg):>22}")
    speedup = round((b["total_time_sec"] - i["total_time_sec"]) / b["total_time_sec"] * 100, 1) if b["total_time_sec"] else 0
    acc_delta = i["combined_accuracy_pct"] - b["combined_accuracy_pct"]
    print(f"\n  Toc do tang: {speedup:+.1f}%")
    print(f"  Do chinh xac tang: {acc_delta:+.1f} diem %")
    sep("=")


def main():
    _configure_utf8_stdio()
    p = argparse.ArgumentParser(description="Benchmark TCNL extraction & method generation (Potassium Sorbate)")
    p.add_argument("--mode", choices=["baseline", "improved", "compare"], default="baseline")
    p.add_argument("--model", choices=list(APPROVED_MODELS), default=DEFAULT_MODEL)
    args = p.parse_args()

    if args.mode == "baseline":
        run_tcnl_benchmark("BASELINE", model=args.model)
    elif args.mode == "improved":
        run_tcnl_benchmark("IMPROVED", model=args.model)
    elif args.mode == "compare":
        bp = os.path.join(BASE_TEST_DIR, "result_tcnl_baseline.json")
        ip = os.path.join(BASE_TEST_DIR, "result_tcnl_improved.json")
        if not os.path.exists(bp) or not os.path.exists(ip):
            print("Chay --mode baseline va --mode improved truoc!")
        else:
            with open(bp, encoding="utf-8") as f:
                b = json.load(f)
            with open(ip, encoding="utf-8") as f:
                i = json.load(f)
            compare_tcnl(b, i)


if __name__ == "__main__":
    main()
