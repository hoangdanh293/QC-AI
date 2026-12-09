# -*- coding: utf-8 -*-
"""
Benchmark tốc độ & độ ổn định API Key với bộ mô hình Phase 3 được phê duyệt.
Chạy từ thư mục gốc: python Test/benchmark_api_speed.py
"""

import io
import json
import os
import statistics
import sys
import time

BASE_TEST_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_TEST_DIR)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

APPROVED_MODELS = [
    "gemini-4-neon",
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
]
DEFAULT_MODEL = "gemini-3.8-flash"


def _configure_utf8_stdio() -> None:
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf_8"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


def run_benchmark():
    _configure_utf8_stdio()
    from google import genai
    from google.genai import types
    from core.key_manager import load_api_keys, resolve_model_alias

    print("=" * 75)
    print("🎯 BẮT ĐẦU CHƯƠNG TRÌNH KIỂM TRA VÀ CHẤM ĐIỂM TỐC ĐỘ HỆ THỐNG VỚI API KEY")
    print("=" * 75)

    key_data = load_api_keys()
    keys = key_data.get("keys", [])
    if not keys:
        print("❌ Không tìm thấy API Key nào trong hệ thống!")
        return

    active_keys = [k for k in keys if k.get("is_active")]
    all_google_keys = [k for k in keys if k.get("provider") == "Google API" and k.get("key_string")]

    print(f"Tổng số API Key tìm thấy: {len(keys)}")
    print(f"Số API Key đang Active: {len(active_keys)}")
    print(f"Số API Key Google khả dụng: {len(all_google_keys)}")
    print("-" * 75)

    test_scenarios = [
        {
            "name": "Test 1: Ping / Latency cơ bản (Short Prompt)",
            "system": "Bạn là trợ lý ảo.",
            "user": "Trả lời đúng 1 từ duy nhất: 'OK'",
            "is_json": False,
            "weight_latency": 0.4,
        },
        {
            "name": "Test 2: Xử lý nghiệp vụ QC Dược (Standard QC Prompt)",
            "system": "Bạn là chuyên viên kiểm nghiệm dược phẩm. Phân tích chỉ tiêu kiểm nghiệm và đưa ra kết luận.",
            "user": "Mẫu Potassium Sorbate kiểm tra mất khối lượng do làm khô ở 105°C trong 3 giờ được 0.35%. Tiêu chuẩn quy định: NMT 1.0%. Đưa ra nhận xét ngắn gọn dưới 50 từ xem đạt hay không đạt và giải thích.",
            "is_json": False,
            "weight_latency": 0.3,
        },
        {
            "name": "Test 3: Trích xuất JSON có cấu trúc (Structured QC Output)",
            "system": "Bạn là hệ thống trích xuất dữ liệu tiêu chuẩn QC. Hãy trả về kết quả dưới dạng JSON hợp lệ duy nhất.",
            "user": 'Trích xuất thông tin sau sang JSON: "Định lượng Potassium Sorbate: 100.1% (Yêu cầu: 98.0% - 102.0% tính theo chất khan). Phương pháp: HPLC. Đánh giá: Đạt."\nCấu trúc JSON: {"chi_tieu": str, "ket_qua": float, "gioi_han": str, "phuong_phap": str, "danh_gia": str}',
            "is_json": True,
            "weight_latency": 0.3,
        },
    ]

    test_targets = []
    seen_targets = set()

    for k in active_keys:
        if k.get("provider") != "Google API":
            continue
        m = resolve_model_alias(k.get("model") or DEFAULT_MODEL)
        test_targets.append(
            {
                "label": f"Active Key [{m}]",
                "key": k.get("key_string"),
                "model": m,
                "provider": k.get("provider"),
            }
        )
        seen_targets.add(m)

    if not test_targets and all_google_keys:
        for i, k in enumerate(all_google_keys[:3], 1):
            m = resolve_model_alias(k.get("model") or DEFAULT_MODEL)
            test_targets.append(
                {
                    "label": f"Google Key #{i} [{m}]",
                    "key": k.get("key_string"),
                    "model": m,
                    "provider": k.get("provider"),
                }
            )
            seen_targets.add(m)

    google_active = [k for k in active_keys if k.get("provider") == "Google API"] or all_google_keys
    if google_active:
        main_key = google_active[0].get("key_string")
        for m in APPROVED_MODELS:
            if m not in seen_targets:
                test_targets.append(
                    {
                        "label": f"Active Key với model [{m}]",
                        "key": main_key,
                        "model": m,
                        "provider": "Google API",
                    }
                )
                seen_targets.add(m)

    overall_results = []

    for target in test_targets:
        target_label = target["label"]
        api_key = target["key"]
        model_name = target["model"]

        print(f"\n🔍 [ĐANG TEST]: {target_label} | Model: {model_name}")
        print("-" * 75)

        safety_settings = [
            types.SafetySetting(category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH, threshold=types.HarmBlockThreshold.BLOCK_NONE),
            types.SafetySetting(category=types.HarmCategory.HARM_CATEGORY_HARASSMENT, threshold=types.HarmBlockThreshold.BLOCK_NONE),
            types.SafetySetting(category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT, threshold=types.HarmBlockThreshold.BLOCK_NONE),
            types.SafetySetting(category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT, threshold=types.HarmBlockThreshold.BLOCK_NONE),
        ]

        target_scenario_results = []

        for scenario in test_scenarios:
            s_name = scenario["name"]
            print(f"  ▶ Chạy {s_name}...", end="", flush=True)

            latencies = []
            char_counts = []
            speed_cps = []
            success_count = 0
            errors = []
            json_valid = True

            runs = 2
            for _run_idx in range(runs):
                t_start = time.perf_counter()
                try:
                    retry_options = types.HttpRetryOptions(
                        initial_delay=1.0,
                        attempts=2,
                        http_status_codes=[429, 500, 502, 503, 504],
                    )
                    client = genai.Client(
                        api_key=api_key.strip(),
                        http_options=types.HttpOptions(
                            timeout=60_000,
                            retry_options=retry_options,
                        ),
                    )

                    config_args = {
                        "temperature": 0.0,
                        "safety_settings": safety_settings,
                    }
                    if scenario["is_json"]:
                        config_args["response_mime_type"] = "application/json"

                    is_gemma = "gemma" in model_name.lower()
                    if is_gemma:
                        prompt_content = f"{scenario['system']}\n\n{scenario['user']}"
                        response = client.models.generate_content(
                            model=model_name,
                            contents=prompt_content,
                            config=types.GenerateContentConfig(**config_args),
                        )
                    else:
                        config_args["system_instruction"] = scenario["system"]
                        response = client.models.generate_content(
                            model=model_name,
                            contents=scenario["user"],
                            config=types.GenerateContentConfig(**config_args),
                        )

                    t_end = time.perf_counter()
                    duration = t_end - t_start
                    resp_text = response.text or ""

                    if scenario["is_json"]:
                        try:
                            clean_text = resp_text.strip()
                            if clean_text.startswith("```json"):
                                clean_text = clean_text[7:]
                            if clean_text.startswith("```"):
                                clean_text = clean_text[3:]
                            if clean_text.endswith("```"):
                                clean_text = clean_text[:-3]
                            json.loads(clean_text.strip())
                        except Exception:
                            json_valid = False

                    latencies.append(duration)
                    char_counts.append(len(resp_text))
                    cps = len(resp_text) / duration if duration > 0 else 0
                    speed_cps.append(cps)
                    success_count += 1

                except Exception as e:
                    t_end = time.perf_counter()
                    duration = t_end - t_start
                    latencies.append(duration)
                    errors.append(str(e))

            if success_count > 0:
                avg_lat = statistics.mean(latencies)
                avg_cps = statistics.mean(speed_cps) if speed_cps else 0
                avg_chars = statistics.mean(char_counts) if char_counts else 0
                print(f" -> Xong! [Latency: {avg_lat:.2f}s | Tốc độ: {avg_cps:.1f} ký tự/s | Độ dài: {avg_chars:.0f} ký tự]")
            else:
                avg_lat = 999.0
                avg_cps = 0
                avg_chars = 0
                err_msg = errors[0] if errors else "Unknown error"
                print(f" -> THẤT BẠI! Lỗi: {err_msg[:60]}...")

            target_scenario_results.append(
                {
                    "scenario": s_name,
                    "latencies": latencies,
                    "avg_latency": avg_lat,
                    "avg_cps": avg_cps,
                    "avg_chars": avg_chars,
                    "success_rate": success_count / runs,
                    "json_valid": json_valid,
                    "errors": errors,
                }
            )

        total_weight = sum(s["weight_latency"] for s in test_scenarios)
        weighted_latency = sum(
            res["avg_latency"] * scen["weight_latency"]
            for res, scen in zip(target_scenario_results, test_scenarios)
        ) / total_weight

        if weighted_latency <= 0.8:
            score_latency = 35.0
        elif weighted_latency <= 1.5:
            score_latency = 30.0 + (1.5 - weighted_latency) / 0.7 * 5.0
        elif weighted_latency <= 3.0:
            score_latency = 22.0 + (3.0 - weighted_latency) / 1.5 * 8.0
        elif weighted_latency <= 6.0:
            score_latency = 12.0 + (6.0 - weighted_latency) / 3.0 * 10.0
        elif weighted_latency <= 12.0:
            score_latency = 5.0 + (12.0 - weighted_latency) / 6.0 * 7.0
        else:
            score_latency = max(0.0, 5.0 - (weighted_latency - 12.0))

        avg_overall_cps = (
            statistics.mean([r["avg_cps"] for r in target_scenario_results if r["avg_cps"] > 0])
            if any(r["avg_cps"] > 0 for r in target_scenario_results)
            else 0
        )
        if avg_overall_cps >= 150:
            score_throughput = 30.0
        elif avg_overall_cps >= 100:
            score_throughput = 26.0 + (avg_overall_cps - 100) / 50.0 * 4.0
        elif avg_overall_cps >= 50:
            score_throughput = 20.0 + (avg_overall_cps - 50) / 50.0 * 6.0
        elif avg_overall_cps >= 20:
            score_throughput = 10.0 + (avg_overall_cps - 20) / 30.0 * 10.0
        else:
            score_throughput = max(0.0, avg_overall_cps / 20.0 * 10.0)

        avg_success_rate = statistics.mean([r["success_rate"] for r in target_scenario_results])
        score_reliability = avg_success_rate * 20.0

        json_test_res = target_scenario_results[2]
        if json_test_res["success_rate"] > 0 and json_test_res["json_valid"]:
            score_qc = 15.0
        elif json_test_res["success_rate"] > 0:
            score_qc = 8.0
        else:
            score_qc = 0.0

        total_score = score_latency + score_throughput + score_reliability + score_qc

        if total_score >= 90:
            grade = "Xuất sắc (A+)"
        elif total_score >= 80:
            grade = "Rất tốt (A)"
        elif total_score >= 70:
            grade = "Tốt (B)"
        elif total_score >= 55:
            grade = "Trung bình (C)"
        else:
            grade = "Kém / Không khả dụng (D)"

        result_entry = {
            "label": target_label,
            "model": model_name,
            "weighted_latency": weighted_latency,
            "avg_cps": avg_overall_cps,
            "success_rate": avg_success_rate * 100,
            "scores": {
                "latency": round(score_latency, 1),
                "throughput": round(score_throughput, 1),
                "reliability": round(score_reliability, 1),
                "qc_precision": round(score_qc, 1),
                "total": round(total_score, 1),
            },
            "grade": grade,
            "scenarios": target_scenario_results,
        }
        overall_results.append(result_entry)

    print("\n" + "=" * 80)
    print("📊 BẢNG TỔNG HỢP KẾT QUẢ ĐO LƯỜNG VÀ CHẤM ĐIỂM TỐC ĐỘ HỆ THỐNG")
    print("=" * 80)
    print(f"{'Mục đánh giá / Model':<32} | {'Độ trễ (s)':<10} | {'Tốc độ (c/s)':<12} | {'Độ tin cậy':<10} | {'Điểm/100':<9} | {'Xếp loại'}")
    print("-" * 80)
    for r in overall_results:
        s = r["scores"]
        print(f"{r['label']:<32} | {r['weighted_latency']:<10.2f} | {r['avg_cps']:<12.1f} | {r['success_rate']:<9.0f}% | {s['total']:<9.1f} | {r['grade']}")

    print("=" * 80)
    print("\nChi tiết điểm thành phần (Thang 100):")
    for r in overall_results:
        s = r["scores"]
        print(f"👉 {r['label']}:")
        print(f"   • Điểm Độ trễ (Max 35đ)      : {s['latency']}/35")
        print(f"   • Điểm Tốc độ sinh (Max 30đ) : {s['throughput']}/30")
        print(f"   • Điểm Ổn định (Max 20đ)     : {s['reliability']}/20")
        print(f"   • Điểm Chuẩn QC/JSON (Max 15đ): {s['qc_precision']}/15")
        print(f"   => TỔNG ĐIỂM: {s['total']}/100 [{r['grade']}]\n")

    out_path = os.path.join(BASE_TEST_DIR, "benchmark_speed_result.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(overall_results, f, ensure_ascii=False, indent=2)
    print(f"💾 Đã lưu chi tiết kết quả benchmark vào: {out_path}")


if __name__ == "__main__":
    run_benchmark()
