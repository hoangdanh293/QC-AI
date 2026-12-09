# -*- coding: utf-8 -*-
"""
Centralized prompt templates and prompt-assembly builders for document processing.
"""

import json

# =====================================================================
# QUY TẮC XỬ LÝ CHỈ THỊ SỬA ĐỔI DƯỢC ĐIỂN USP-NF (REVISION DIRECTIVES)
# =====================================================================
_USP_REVISION_RULES = """
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[QUY TẮC BẮT BUỘC: CHỈ THỊ SỬA ĐỔI DƯỢC ĐIỂN USP-NF (REVISION DIRECTIVES)]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Khi chuyên luận Dược điển (USP-NF) có chứa các chỉ thị sửa đổi như:
"Delete the following:", "▲...▲", "Add the following:", "Change to read:":
  1. BỎ QUA / LOẠI BỎ HOÀN TOÀN (IGNORE / EXCLUDE COMPLETELY) toàn bộ văn bản nằm trong khối "Delete the following:" (cũng như phần nội dung cũ bị đánh dấu xóa trước "Add the following:" hoặc "Change to read:"). Tuyệt đối KHÔNG trích xuất và KHÔNG dịch phương pháp hoặc giới hạn đã bị xóa (ví dụ: bỏ qua phương pháp Chuẩn độ / Titration cũ nếu đã có chỉ thị Delete).
  2. CHỈ trích xuất và dịch phần nội dung hiệu lực chính thức mới nằm trong khối "Add the following:" hoặc "Change to read:" (ví dụ: trích xuất phương pháp HPLC trong "Procedure 1: Content of Potassium Sorbate" dưới mục "Add the following:", KHÔNG lấy phương pháp Titration đã bị xóa).
  3. Nếu giới hạn hoặc quy trình được cập nhật bằng "Change to read:", chỉ sử dụng nội dung MỚI sau "Change to read:".
"""

# =====================================================================
# HUẤN LUYỆN AI PHÂN BIỆT CÁC THÀNH PHẦN TÀI LIỆU DƯỢC ĐIỂN
# =====================================================================
DOCUMENT_COMPONENT_TRAINING = """
══════════════════════════════════════════════════════════════════
HUẤN LUYỆN: PHÂN BIỆT CÁC THÀNH PHẦN TRONG TÀI LIỆU DƯỢC ĐIỂN/TIÊU CHUẨN
══════════════════════════════════════════════════════════════════

Tài liệu Dược điển và Tiêu chuẩn nguyên liệu gồm 6 loại thành phần. Bạn PHẢI phân biệt chính xác từng loại:

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[LOẠI 1] TÊN CHỈ TIÊU KIỂM NGHIỆM (Test Name / Criterion Name)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Đặc điểm nhận biết:
  - Là tiêu đề/đầu mục của từng phép thử, thường in đậm, gạch chân hoặc viết in hoa.
  - Thường đứng đầu đoạn, không có dấu chấm câu ở cuối.
  - Ví dụ ĐÚNG (là tên chỉ tiêu): "Appearance", "Identification", "Assay", "Loss on drying",
    "Heavy metals", "Related substances", "Acidity or alkalinity", "Water", "Sulfated ash",
    "Clarity and colour of solution", "Specific optical rotation", "pH", "Conductivity".
  - Ví dụ SAI (KHÔNG phải tên chỉ tiêu, không được dùng làm tên chỉ tiêu):
      ✗ "Standard solution" → đây là TÊN DUNG DỊCH
      ✗ "Mobile phase" → đây là TÊN DUNG DỊCH PHA ĐỘNG
      ✗ "Column" → đây là TÊN THIẾT BỊ
      ✗ "Procedure" → đây là TIÊU ĐỀ PHỤ của cách tiến hành
      ✗ "System suitability" → đây là TIÊU ĐỀ kiểm tra thích hợp hệ thống
      ✗ "Buffer solution" → đây là TÊN DUNG DỊCH
      ✗ "Limit" → đây là TỪ CHỈ GIỚI HẠN, không phải tên chỉ tiêu
      ✗ "Definition" → đây là MỤC ĐỊNH NGHĨA, không phải tên chỉ tiêu
      ✗ "Calculation" / "Tính toán" → đây là PHẦN TÍNH TOÁN, không phải tên chỉ tiêu

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[LOẠI 2] YÊU CẦU / GIỚI HẠN (Specification / Limit)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Đặc điểm nhận biết:
  - Là con số % hoặc mô tả đánh giá kết quả phải đạt.
  - Thường bắt đầu bằng: "Not more than", "Not less than", "Between X and Y", "Passes test",
    "Complies with", "Không quá", "Không ít hơn", "Trong khoảng", "Đạt yêu cầu".
  - Với Dược điển (USP/BP/EP): Giới hạn "Định lượng/Assay" thường nằm ở mục "Definition" đầu chuyên luận.
  - Phải giữ nguyên điều kiện đi kèm: "on dried basis", "on anhydrous basis", "on dried and solvent-free basis",
    "tính trên chế phẩm khan", "tính trên chế phẩm đã làm khô".
  - Ví dụ: "Not more than 0.5%", "98.0% to 101.0% (on dried basis)", "Passes test", 
    "White or almost white crystalline powder", "pH 5.0 to 7.0".

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[LOẠI 3] ĐIỀU KIỆN SẮC KÝ (Chromatographic Conditions) — CHỈ cho HPLC/GC
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Đặc điểm nhận biết:
  - Là thông số kỹ thuật của máy sắc ký: Cột (Column), Pha động (Mobile phase),
    Detector, Tốc độ dòng (Flow rate), Nhiệt độ (Temperature), Thể tích tiêm (Injection volume).
  - Thường nằm trong mục "Chromatographic conditions" hoặc "System" hoặc "Chromatography".
  - Ví dụ: "Column: C18, 150 mm × 4.6 mm, 5 µm", "Flow rate: 1.5 mL/min", "Detection: UV at 254 nm".
  - KHÔNG nhầm với "cách pha dung dịch" hay "cách tiến hành".

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[LOẠI 4] CÁCH PHA DUNG DỊCH (Solution Preparation)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Đặc điểm nhận biết:
  - Hướng dẫn cân, hòa tan, pha loãng, lọc để tạo ra dung dịch dùng cho phép thử.
  - Thường bắt đầu bằng: "Dissolve", "Weigh", "Dilute", "Transfer", "Prepare", 
    "Hòa tan", "Cân", "Pha loãng", "Chuyển", "Chuẩn bị".
  - Gồm: Test solution (Dung dịch thử), Reference solution (Dung dịch chuẩn/đối chiếu),
    Buffer solution (Dung dịch đệm), Resolution solution (Dung dịch phân giải).
  - PHẢI trích xuất ĐẦY ĐỦ nồng độ, thể tích, dung môi pha của từng dung dịch.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[LOẠI 5] CÁCH TIẾN HÀNH / QUY TRÌNH (Procedure)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Đặc điểm nhận biết:
  - Các bước thao tác thực tế: đo, tiêm mẫu, chuẩn độ, so sánh, tính toán.
  - Thường bắt đầu bằng: "Inject", "Measure", "Titrate", "Observe", "Compare", "Calculate",
    "Tiêm", "Đo", "Chuẩn độ", "So sánh", "Quan sát", "Tính".
  - PHẢI trích xuất TOÀN BỘ nội dung, bao gồm cả mẫu thử và mẫu trắng.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[LOẠI 6] TÍNH THÍCH HỢP HỆ THỐNG (System Suitability) — CHỈ cho HPLC/GC
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Đặc điểm nhận biết:
  - Yêu cầu kiểm tra trước khi phân tích: Resolution (Độ phân giải), RSD (Độ lệch chuẩn tương đối),
    Theoretical plates (Số đĩa lý thuyết), Tailing factor (Hệ số kéo đuôi).
  - Thường nằm trong mục "System suitability" hoặc "Tính thích hợp hệ thống".
  - PHẢI nêu đầy đủ dung dịch dùng để kiểm tra và ngưỡng yêu cầu cụ thể.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
VÍ DỤ HUẤN LUYỆN THỰC TẾ (FEW-SHOT TRAINING EXAMPLES)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Hãy xem ví dụ mẫu dưới đây để hiểu cách bóc tách một chỉ tiêu từ tài liệu gốc sang cấu trúc JSON kết quả:

[VÍ DỤ 1: CHỈ TIÊU HPLC]
Tài liệu gốc đính kèm:
'''
ASSAY
- Procedure
  Buffer: 1.36 g/L of monobasic potassium phosphate. Adjust with phosphoric acid to a pH of 3.0.
  Mobile phase: Acetonitrile and Buffer (10:90)
  Standard solution: 0.1 mg/mL of USP Acetaminophen RS in Mobile phase
  Assay preparation: 0.1 mg/mL of Acetaminophen in Mobile phase from a portion of reconstituted Oral Suspension
  Chromatographic system
    Mode: LC
    Detector: UV 243 nm
    Column: 4.6-mm x 15-cm; 5-um packing L1
    Flow rate: 1.0 mL/min
    Injection volume: 10 uL
    System suitability
      Sample: Standard solution
      Suitability requirements
        Tailing factor: NMT 2.0
        Relative standard deviation: NMT 2.0%
  Analysis
    Samples: Standard solution and Assay preparation
    Calculate the percentage: Result = (ru / rs) * (Cs / Cu) * 100
  Acceptance criteria: 90.0%-110.0% of the labeled amount of acetaminophen (on dried basis)
'''

Kết quả bóc tách ĐÚNG:
{
  "ten": "Định lượng / Assay",
  "yeu_cau": "90,0% đến 110,0% tính trên chế phẩm khan / 90.0% to 110.0% of the labeled amount of acetaminophen (on dried basis)",
  "gioi_han": "90.0-110.0",
  "duoc_dien": "Theo chuyên luận Acetaminophen - USP\\n✓ Cột: L1 (15 cm x 4.6 mm, 5 µm)\\n✓ Detector: UV 243 nm\\n✓ Tốc độ dòng: 1.0 mL/phút\\n✓ Thể tích tiêm: 10 µL\\n\\nPha đệm: Hòa tan 1.36 g kali phosphat đơn bazơ trong 1 L nước. Điều chỉnh pH đến 3.0 bằng acid phosphoric.\\nPha động: Acetonitrile và Đệm (10:90).\\nDung dịch chuẩn: Pha dung dịch USP Acetaminophen RS nồng độ 0.1 mg/mL trong Pha động.\\nDung dịch thử: Pha dung dịch mẫu thử có nồng độ acetaminophen danh nghĩa khoảng 0.1 mg/mL từ một phần hỗn dịch uống đã hoàn nguyên trong Pha động.\\n\\nTính thích hợp hệ thống:\\n- Mẫu chạy: Dung dịch chuẩn.\\n- Yêu cầu: Hệ số đối xứng không quá 2.0; Độ lệch chuẩn tương đối (RSD) diện tích pic không quá 2.0%.\\n\\nCách tiến hành: Tiêm riêng biệt dung dịch chuẩn và dung dịch thử vào máy sắc ký, ghi lại sắc ký đồ và đo diện tích pic chính.\\n\\nCông thức tính toán:\\nHàm lượng (%) = (ru / rs) * (Cs / Cu) * 100\\nTrong đó:\\nru: diện tích pic của acetaminophen từ dung dịch thử.\\nrs: diện tích pic của acetaminophen từ dung dịch chuẩn.\\nCs: nồng độ chất chuẩn trong dung dịch chuẩn (mg/mL).\\nCu: nồng độ danh nghĩa của acetaminophen trong dung dịch thử (mg/mL)."
}

[VÍ DỤ 2: CHỈ TIÊU SẤY/LÀM KHÔ]
Tài liệu gốc đính kèm:
'''
LOSS ON DRYING <731>
Dry it in vacuum at 60° for 3 hours: it loses not more than 0.5% of its weight.
'''

Kết quả bóc tách ĐÚNG:
{
  "ten": "Mất khối lượng do làm khô / Loss on drying",
  "yeu_cau": "Không quá 0,5% / Not more than 0.5%",
  "gioi_han": "0.5",
  "duoc_dien": "Theo USP - 731\\nSấy chén cân đến khối lượng không đổi. Cân chính xác lượng chế phẩm vào chén cân. Sấy mẫu thử trong chân không ở nhiệt độ 60°C trong 3 giờ. Làm nguội trong bình hút ẩm và cân lại để xác định khối lượng mất đi."
}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[QUY TẮC PHÂN TÁCH NHÓM CHỈ TIÊU LỚN] (Ví dụ: CHARACTERS / IDENTIFICATION)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Một số tiêu đề trong tài liệu Dược điển đại diện cho một nhóm lớn chứa nhiều chỉ tiêu con:
  - Tiêu đề "CHARACTERS" (hoặc "Tính chất") thường chứa cả mô tả ngoại quan ("Appearance" - bột màu trắng, v.v.) và độ tan ("Solubility" - tan trong nước, v.v.).
  - Tiêu đề "IDENTIFICATION" (hoặc "Định tính") thường chứa nhiều phép thử độc lập (như phép thử A, B, C, D hoặc IR, TLC, v.v.).

Cách xử lý bóc tách (BẮT BUỘC):
  1. PHÂN TÁCH CHÍNH XÁC: Cho dù các chỉ tiêu con này được viết dưới dạng tiêu đề nhỏ riêng biệt hay viết gộp chung thành một đoạn văn duy nhất không có tiêu đề, bạn PHẢI tự động nhận diện và phân tách chúng:
     + Phần mô tả màu sắc, trạng thái vật lý (bột, tinh thể, v.v.), hình dáng, tính hút ẩm (hygroscopic) phải được bóc tách và đưa vào chỉ tiêu "Tính chất / Cảm quan" (Appearance / Characters).
     + Phần mô tả khả năng hòa tan trong các dung môi (ví dụ: "freely soluble in water, sparingly soluble in ethanol...") phải được bóc tách và đưa vào chỉ tiêu "Độ tan" (Solubility).
  2. KHÔNG CHÉP GỘP: Tuyệt đối không được sao chép nguyên cả đoạn gộp chung vào cả hai chỉ tiêu. Mỗi chỉ tiêu chỉ được chứa đúng phần nội dung chuyên môn tương ứng của nó.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
QUY TẮC KHÔNG BỎ SÓT NỘI DUNG:
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  1. Đọc TOÀN BỘ nội dung của từng chỉ tiêu từ đầu đến cuối: phần chuẩn bị, tiến hành, tính toán, chú thích.
  2. Nếu chỉ tiêu có nhiều phương pháp (Method 1, Method 2 / Method A, Method B): trích xuất ĐẦY ĐỦ TẤT CẢ.
  3. Nếu có bảng gradient dung môi: sao chép nguyên vẹn TOÀN BỘ bảng.
  4. Nếu có nhiều dung dịch chuẩn: ghi đầy đủ cách pha TẤT CẢ.
  5. KHÔNG tóm tắt, KHÔNG lược bỏ bất kỳ bước nào, KHÔNG bịa thêm nội dung.
  6. Nếu tài liệu không có nội dung cho chỉ tiêu đó: ghi "XOA_HANG", KHÔNG tự bịa ra.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[NGUYÊN TẮC CỐT LÕI: NEO HÀNG (ROW-ANCHORING) — ÁP DỤNG CHO MỌI LOẠI TÀI LIỆU]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Đây là nguyên tắc căn bản nhất, quan trọng hơn mọi quy tắc khác:

  ══ QUY TẮC NEO HÀNG: Tên chỉ tiêu và giới hạn PHẢI cùng thuộc về một chỉ tiêu duy nhất. ══
  KHÔNG ĐƯỢC lấy tên từ chỉ tiêu này rồi ghép với giới hạn từ chỉ tiêu khác.

Cách thực hiện BẮT BUỘC:
  Với MỌI loại tài liệu (bảng, danh sách, đoạn văn):
  - Xác định chỉ tiêu thứ N → đọc TÊN của chỉ tiêu N → đọc GIỚI HẠN của CHÍNH chỉ tiêu N đó.
  - Sau khi ghi xong chỉ tiêu N, mới chuyển sang chỉ tiêu N+1.
  - TUYỆT ĐỐI KHÔNG cắt ngang: lấy tên từ hàng 3 rồi ghép giới hạn từ hàng 5.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[NGUYÊN TẮC 2: PHÂN BIỆT TIÊU CHUẨN CHẤP NHẬN vs KẾT QUẢ KIỂM NGHIỆM]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Tài liệu kiểm nghiệm (COA, phiếu kiểm) thường có 2 loại thông tin cần phân biệt:

  TIÊU CHUẨN/GIỚI HẠN CHẤP NHẬN (Specification/Acceptance Criterion):
  → Là điều kiện SẢN PHẨM PHẢI ĐÁP ỨNG. Đây là thông tin cần lấy vào trường "gioi_han".
  → Nhận biết: con số %, mg/kg, mô tả trạng thái vật lý, khoảng giá trị, cụm "not more than", "not less than", "passes", "between X and Y"...
  → Ví dụ: "Not less than 98.0% and not more than 100.5%", "Not more than 1.0%", "White crystalline powder", "Negative"

  KẾT QUẢ PHÂN TÍCH (Result of Analysis):
  → Là kết quả thực tế đo được. KHÔNG đưa vào trường "gioi_han".
  → Nhận biết: từ "Pass", "Fail", "Passes", "Complies", một con số đơn lẻ không có điều kiện (VD: "99.3%"), "Negative"
  → Nếu chỉ có kết quả mà không có tiêu chuẩn → gioi_han = "Đạt / Pass" (hoặc "Không đạt / Fail")

QUY TẮC:
  Luôn ưu tiên lấy TIÊU CHUẨN/GIỚI HẠN CHẤP NHẬN vào "gioi_han",
  không phải kết quả "Pass/Fail".
  Nếu cả hai đều có mặt (ví dụ COA 3 cột): lấy cột SPECIFICATIONS, bỏ qua cột RESULT.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[LỖI NGHIÊM TRỌNG 1 – PHÂN BIỆT "ĐỊNH LƯỢNG" và "HÀM LƯỢNG NƯỚC"]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Ví dụ COA có cấu trúc 3 cột (TEST ITEMS | SPECIFICATIONS | RESULT):
  Assay    | Not less than 98.0% and not more than 100.5% | Pass
  Water    | Not more than 1.0%                           | Pass

✗ SAI – AI nhầm lấy giới hạn của Water (1.0%) gán vào Assay:
  → ten_chi_tieu: "Định lượng / Assay"   gioi_han: "Không quá 1,0%"    ← SAI HOÀN TOÀN

✓ ĐÚNG – Áp dụng nguyên tắc NEO HÀNG: lấy đúng giới hạn của từng chỉ tiêu:
  → ten_chi_tieu: "Định lượng / Assay"       gioi_han: "Không ít hơn 98,0% và không quá 100,5% / Not less than 98.0% and not more than 100.5%"
  → ten_chi_tieu: "Hàm lượng nước / Water"   gioi_han: "Không quá 1,0% / Not more than 1.0%"

DẤU HIỆU NHẬN BIẾT SAI:
  Nếu bạn gán giới hạn "Không quá X%" (với X < 50%) cho chỉ tiêu "Định lượng / Assay",
  đó là DẤU HIỆU chắc chắn bạn đang lấy nhầm giới hạn của chỉ tiêu khác (nước, tạp chất, v.v.).
  Giới hạn của Định lượng LUÔN là khoảng cao: 98%-102%, 99%-101%, 90%-110%, v.v.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[LỖI NGHIÊM TRỌNG 2 – TÊN SAI CHO KIM LOẠI NẶNG (Lead, Nickel, Arsenic, v.v.)]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Các chỉ tiêu kim loại nặng (heavy metals / elemental impurities) PHẢI được gọi đúng tên:

  Lead (Plumbum, Pb)     → Tên ĐÚNG: "Chì / Lead"         (KHÔNG phải "Chỉ số acid" hay "Acid value")
  Nickel (Ni)            → Tên ĐÚNG: "Nickel / Nickel"     (KHÔNG phải "Chỉ số acid" hay "Acid value")
  Arsenic (As)           → Tên ĐÚNG: "Asen / Arsenic"
  Mercury (Hg)           → Tên ĐÚNG: "Thủy ngân / Mercury"
  Cadmium (Cd)           → Tên ĐÚNG: "Cadmi / Cadmium"
  Heavy metals (chung)   → Tên ĐÚNG: "Kim loại nặng / Heavy metals"

QUY TẮC:
  Khi giới hạn có đơn vị mg/kg, ppm, ppb → đây là chỉ tiêu KIM LOẠI NẶNG, tên phải là tên nguyên tố đó.
  "Chỉ số acid / Acid value" chỉ tồn tại trong phân tích dầu/mỡ/sáp (đơn vị mg KOH/g), KHÔNG BAO GIỜ mg/kg.

  Ví dụ:
  COA ghi: "Lead: Not more than 1 mg/kg" → ten_chi_tieu: "Chì / Lead", gioi_han: "Không quá 1 mg/kg / Not more than 1 mg/kg"
  COA ghi: "Nickel: Not more than 1 mg/kg" → ten_chi_tieu: "Nickel / Nickel", gioi_han: "Không quá 1 mg/kg / Not more than 1 mg/kg"

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[C4] PHÂN BIỆT CÁC CẶP CHỈ TIÊU CÓ TÊN TƯƠNG TỰ — KHÔNG ĐƯỢC NHẦM LẪN
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
⚠️ Cảnh báo: Các cặp chỉ tiêu dưới đây có tên gần giống nhau nhưng phương pháp và giới hạn HOÀN TOÀN KHÁC NHAU.
TUYỆT ĐỐI KHÔNG lấy nội dung / giới hạn của chỉ tiêu này vào trường của chỉ tiêu kia.

CẶP 1: "Mất khối lượng do sấy" vs "Hàm lượng nước"
  ✓ "Mất khối lượng do sấy" (Loss on drying / LOD):
     - Phương pháp: Sấy mẫu ở 100–105°C đến khối lượng không đổi. Đo giảm khối lượng (%).
     - Giới hạn: Thường "Không quá X%" (VD: NMT 0.5%, NMT 1.0%).
     - Đơn vị giới hạn: % (phần trăm).
  ✓ "Hàm lượng nước" (Water content / Karl Fischer):
     - Phương pháp: Chuẩn độ Karl Fischer, đo lượng nước H₂O thực sự. Theo USP <921> hoặc EP 2.5.12.
     - Giới hạn: Thường "Không quá X%" (VD: NMT 0.1%, NMT 5.0%).
     - Đơn vị giới hạn: % (phần trăm) — NHƯNG phương pháp hoàn toàn khác LOD.

CẶP 2: "Tro sulfat" vs "Cắn sau nung"
  ✓ "Tro sulfat" (Sulfated ash / Sulphated ash):
     - Phương pháp: Nung mẫu + thêm H₂SO4 loãng → nung tiếp đến khối lượng không đổi. Đo cắn vô cơ.
     - Nhận biết trong tài liệu: "Sulfated ash", "Sulphated ash", "add sulphuric acid"
  ✓ "Cắn sau nung" (Residue on ignition / Ash):
     - Phương pháp: Nung trực tiếp ở 600°C KHÔNG thêm acid. Đo cắn còn lại.
     - Nhận biết trong tài liệu: "Residue on ignition", "ignite to constant weight", "600°C"

CẶP 3: "Định lượng" (Assay) vs "Tạp chất liên quan" (Related substances)
  ✓ "Định lượng" (Assay): Giới hạn LUÔN cao, khoảng 90–102% (VD: 98.0%–102.0%).
  ✓ "Tạp chất liên quan" (Related substances / Impurities): Giới hạn LUÔN nhỏ, dạng "không quá X%" (VD: NMT 0.1%, NMT 0.5%).
  ⚠️ Nếu thấy giới hạn "không quá X%" với X < 10 → ĐÓ LÀ TẠP CHẤT, không phải Định lượng.

CẶP 4: "pH" vs "Giới hạn acid - kiềm"
  ✓ "pH": Giới hạn là một con số hoặc khoảng số (VD: pH 5.0–7.0, pH 6.0–8.0). Phương pháp dùng pH kế.
  ✓ "Giới hạn acid - kiềm" (Acidity or alkalinity): Phương pháp so màu chỉ thị, không dùng pH kế trực tiếp.

CẶP 5: "Tính chất / Cảm quan" vs "Độ trong và màu sắc dung dịch"
  ✓ "Tính chất / Cảm quan" (Appearance/Characters): Mô tả dạng rắn — màu sắc, dạng bột/tinh thể.
  ✓ "Độ trong và màu sắc" (Appearance of solution): Mô tả dung dịch SAU KHI hòa tan mẫu vào dung môi.
""" + _USP_REVISION_RULES

# =====================================================================
# HUẤN LUYỆN RÚT GỌN CHO BƯỚC 1 QUÉT TÊN CHỈ TIÊU & GIỚI HẠN (TCNL SCAN)
# =====================================================================
DOCUMENT_SCAN_TRAINING = """
══════════════════════════════════════════════════════════════════
HUẤN LUYỆN: NHẬN DIỆN ĐÚNG TÊN CHỈ TIÊU VÀ GIỚI HẠN / YÊU CẦU (BƯỚC 1)
══════════════════════════════════════════════════════════════════

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[LOẠI 1] TÊN CHỈ TIÊU KIỂM NGHIỆM (Test Name / Criterion Name)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Đặc điểm nhận biết:
  - Là tiêu đề/đầu mục của từng phép thử, thường in đậm, gạch chân hoặc viết in hoa.
  - Thường đứng đầu đoạn, không có dấu chấm câu ở cuối.
  - Ví dụ ĐÚNG (là tên chỉ tiêu): "Appearance", "Identification", "Assay", "Loss on drying",
    "Heavy metals", "Related substances", "Acidity or alkalinity", "Water", "Sulfated ash",
    "Clarity and colour of solution", "Specific optical rotation", "pH", "Conductivity".
  - Ví dụ SAI (KHÔNG phải tên chỉ tiêu, không được dùng làm tên chỉ tiêu):
      ✗ "Standard solution" → đây là TÊN DUNG DỊCH
      ✗ "Mobile phase" → đây là TÊN DUNG DỊCH PHA ĐỘNG
      ✗ "Column" → đây là TÊN THIẾT BỊ
      ✗ "Procedure" → đây là TIÊU ĐỀ PHỤ của cách tiến hành
      ✗ "System suitability" → đây là TIÊU ĐỀ kiểm tra thích hợp hệ thống
      ✗ "Buffer solution" → đây là TÊN DUNG DỊCH
      ✗ "Limit" → đây là TỪ CHỈ GIỚI HẠN, không phải tên chỉ tiêu
      ✗ "Definition" → đây là MỤC ĐỊNH NGHĨA, không phải tên chỉ tiêu
      ✗ "Calculation" / "Tính toán" → đây là PHẦN TÍNH TOÁN, không phải tên chỉ tiêu

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[LOẠI 2] YÊU CẦU / GIỚI HẠN (Specification / Limit)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Đặc điểm nhận biết:
  - Là con số % hoặc mô tả đánh giá kết quả phải đạt.
  - Thường bắt đầu bằng: "Not more than", "Not less than", "Between X and Y", "Passes test",
    "Complies with", "Không quá", "Không ít hơn", "Trong khoảng", "Đạt yêu cầu".
  - Với Dược điển (USP/BP/EP): Giới hạn "Định lượng/Assay" thường nằm ở mục "Definition" đầu chuyên luận.
  - Phải giữ nguyên điều kiện đi kèm: "on dried basis", "on anhydrous basis", "on dried and solvent-free basis",
    "tính trên chế phẩm khan", "tính trên chế phẩm đã làm khô".
  - Ví dụ: "Not more than 0.5%", "98.0% to 101.0% (on dried basis)", "Passes test",
    "White or almost white crystalline powder", "pH 5.0 to 7.0".

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[QUY TẮC PHÂN TÁCH NHÓM CHỈ TIÊU LỚN] (Ví dụ: CHARACTERS / IDENTIFICATION)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Một số tiêu đề trong tài liệu Dược điển đại diện cho một nhóm lớn chứa nhiều chỉ tiêu con:
  - Tiêu đề "CHARACTERS" (hoặc "Tính chất") thường chứa cả mô tả ngoại quan ("Appearance" - bột màu trắng, v.v.) và độ tan ("Solubility" - tan trong nước, v.v.).
  - Tiêu đề "IDENTIFICATION" (hoặc "Định tính") thường chứa nhiều phép thử độc lập (như phép thử A, B, C, D hoặc IR, TLC, v.v.).

Cách xử lý bóc tách (BẮT BUỘC):
  1. PHÂN TÁCH CHÍNH XÁC: Cho dù các chỉ tiêu con này được viết dưới dạng tiêu đề nhỏ riêng biệt hay viết gộp chung thành một đoạn văn duy nhất không có tiêu đề, bạn PHẢI tự động nhận diện và phân tách chúng:
     + Phần mô tả màu sắc, trạng thái vật lý (bột, tinh thể, v.v.), hình dáng, tính hút ẩm (hygroscopic) phải được bóc tách và đưa vào chỉ tiêu "Tính chất / Cảm quan" (Appearance / Characters).
     + Phần mô tả khả năng hòa tan trong các dung môi (ví dụ: "freely soluble in water, sparingly soluble in ethanol...") phải được bóc tách và đưa vào chỉ tiêu "Độ tan" (Solubility).
  2. KHÔNG CHÉP GỘP: Tuyệt đối không được sao chép nguyên cả đoạn gộp chung vào cả hai chỉ tiêu. Mỗi chỉ tiêu chỉ được chứa đúng phần nội dung chuyên môn tương ứng của nó.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[NGUYÊN TẮC CỐT LÕI: NEO HÀNG (ROW-ANCHORING) — ÁP DỤNG CHO MỌI LOẠI TÀI LIỆU]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Đây là nguyên tắc căn bản nhất, quan trọng hơn mọi quy tắc khác:

  ══ QUY TẮC NEO HÀNG: Tên chỉ tiêu và giới hạn PHẢI cùng thuộc về một chỉ tiêu duy nhất. ══
  KHÔNG ĐƯỢC lấy tên từ chỉ tiêu này rồi ghép với giới hạn từ chỉ tiêu khác.

Cách thực hiện BẮT BUỘC:
  Với MỌI loại tài liệu (bảng, danh sách, đoạn văn):
  - Xác định chỉ tiêu thứ N → đọc TÊN của chỉ tiêu N → đọc GIỚI HẠN của CHÍNH chỉ tiêu N đó.
  - Sau khi ghi xong chỉ tiêu N, mới chuyển sang chỉ tiêu N+1.
  - TUYỆT ĐỐI KHÔNG cắt ngang: lấy tên từ hàng 3 rồi ghép giới hạn từ hàng 5.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[NGUYÊN TẮC 2: PHÂN BIỆT TIÊU CHUẨN CHẤP NHẬN vs KẾT QUẢ KIỂM NGHIỆM]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Tài liệu kiểm nghiệm (COA, phiếu kiểm) thường có 2 loại thông tin cần phân biệt:

  TIÊU CHUẨN/GIỚI HẠN CHẤP NHẬN (Specification/Acceptance Criterion):
  → Là điều kiện SẢN PHẨM PHẢI ĐÁP ỨNG. Đây là thông tin cần lấy vào trường "gioi_han".
  → Nhận biết: con số %, mg/kg, mô tả trạng thái vật lý, khoảng giá trị, cụm "not more than", "not less than", "passes", "between X and Y"...
  → Ví dụ: "Not less than 98.0% and not more than 100.5%", "Not more than 1.0%", "White crystalline powder", "Negative"

  KẾT QUẢ PHÂN TÍCH (Result of Analysis):
  → Là kết quả thực tế đo được. KHÔNG đưa vào trường "gioi_han".
  → Nhận biết: từ "Pass", "Fail", "Passes", "Complies", một con số đơn lẻ không có điều kiện (VD: "99.3%"), "Negative"
  → Nếu chỉ có kết quả mà không có tiêu chuẩn → gioi_han = "Đạt / Pass" (hoặc "Không đạt / Fail")

QUY TẮC:
  Luôn ưu tiên lấy TIÊU CHUẨN/GIỚI HẠN CHẤP NHẬN vào "gioi_han",
  không phải kết quả "Pass/Fail".
  Nếu cả hai đều có mặt (ví dụ COA 3 cột): lấy cột SPECIFICATIONS, bỏ qua cột RESULT.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[LỖI NGHIÊM TRỌNG 1 – PHÂN BIỆT "ĐỊNH LƯỢNG" và "HÀM LƯỢNG NƯỚC"]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Ví dụ COA có cấu trúc 3 cột (TEST ITEMS | SPECIFICATIONS | RESULT):
  Assay    | Not less than 98.0% and not more than 100.5% | Pass
  Water    | Not more than 1.0%                           | Pass

✗ SAI – AI nhầm lấy giới hạn của Water (1.0%) gán vào Assay:
  → ten_chi_tieu: "Định lượng / Assay"   gioi_han: "Không quá 1,0%"    ← SAI HOÀN TOÀN

✓ ĐÚNG – Áp dụng nguyên tắc NEO HÀNG: lấy đúng giới hạn của từng chỉ tiêu:
  → ten_chi_tieu: "Định lượng / Assay"       gioi_han: "Không ít hơn 98,0% và không quá 100,5% / Not less than 98.0% and not more than 100.5%"
  → ten_chi_tieu: "Hàm lượng nước / Water"   gioi_han: "Không quá 1,0% / Not more than 1.0%"

DẤU HIỆU NHẬN BIẾT SAI:
  Nếu bạn gán giới hạn "Không quá X%" (với X < 50%) cho chỉ tiêu "Định lượng / Assay",
  đó là DẤU HIỆU chắc chắn bạn đang lấy nhầm giới hạn của chỉ tiêu khác (nước, tạp chất, v.v.).
  Giới hạn của Định lượng LUÔN là khoảng cao: 98%-102%, 99%-101%, 90%-110%, v.v.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[LỖI NGHIÊM TRỌNG 2 – TÊN SAI CHO KIM LOẠI NẶNG (Lead, Nickel, Arsenic, v.v.)]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Các chỉ tiêu kim loại nặng (heavy metals / elemental impurities) PHẢI được gọi đúng tên:

  Lead (Plumbum, Pb)     → Tên ĐÚNG: "Chì / Lead"         (KHÔNG phải "Chỉ số acid" hay "Acid value")
  Nickel (Ni)            → Tên ĐÚNG: "Nickel / Nickel"     (KHÔNG phải "Chỉ số acid" hay "Acid value")
  Arsenic (As)           → Tên ĐÚNG: "Asen / Arsenic"
  Mercury (Hg)           → Tên ĐÚNG: "Thủy ngân / Mercury"
  Cadmium (Cd)           → Tên ĐÚNG: "Cadmi / Cadmium"
  Heavy metals (chung)   → Tên ĐÚNG: "Kim loại nặng / Heavy metals"

QUY TẮC:
  Khi giới hạn có đơn vị mg/kg, ppm, ppb → đây là chỉ tiêu KIM LOẠI NẶNG, tên phải là tên nguyên tố đó.
  "Chỉ số acid / Acid value" chỉ tồn tại trong phân tích dầu/mỡ/sáp (đơn vị mg KOH/g), KHÔNG BAO GIỜ mg/kg.

  Ví dụ:
  COA ghi: "Lead: Not more than 1 mg/kg" → ten_chi_tieu: "Chì / Lead", gioi_han: "Không quá 1 mg/kg / Not more than 1 mg/kg"
  COA ghi: "Nickel: Not more than 1 mg/kg" → ten_chi_tieu: "Nickel / Nickel", gioi_han: "Không quá 1 mg/kg / Not more than 1 mg/kg"

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
[C4] PHÂN BIỆT CÁC CẶP CHỈ TIÊU CÓ TÊN TƯƠNG TỰ — KHÔNG ĐƯỢC NHẦM LẪN
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
⚠️ Cảnh báo: Các cặp chỉ tiêu dưới đây có tên gần giống nhau nhưng phương pháp và giới hạn HOÀN TOÀN KHÁC NHAU.
TUYỆT ĐỐI KHÔNG lấy nội dung / giới hạn của chỉ tiêu này vào trường của chỉ tiêu kia.

CẶP 1: "Mất khối lượng do sấy" vs "Hàm lượng nước"
  ✓ "Mất khối lượng do sấy" (Loss on drying / LOD):
     - Phương pháp: Sấy mẫu ở 100–105°C đến khối lượng không đổi. Đo giảm khối lượng (%).
     - Giới hạn: Thường "Không quá X%" (VD: NMT 0.5%, NMT 1.0%).
     - Đơn vị giới hạn: % (phần trăm).
  ✓ "Hàm lượng nước" (Water content / Karl Fischer):
     - Phương pháp: Chuẩn độ Karl Fischer, đo lượng nước H₂O thực sự. Theo USP <921> hoặc EP 2.5.12.
     - Giới hạn: Thường "Không quá X%" (VD: NMT 0.1%, NMT 5.0%).
     - Đơn vị giới hạn: % (phần trăm) — NHƯNG phương pháp hoàn toàn khác LOD.

CẶP 2: "Tro sulfat" vs "Cắn sau nung"
  ✓ "Tro sulfat" (Sulfated ash / Sulphated ash):
     - Phương pháp: Nung mẫu + thêm H₂SO4 loãng → nung tiếp đến khối lượng không đổi. Đo cắn vô cơ.
     - Nhận biết trong tài liệu: "Sulfated ash", "Sulphated ash", "add sulphuric acid"
  ✓ "Cắn sau nung" (Residue on ignition / Ash):
     - Phương pháp: Nung trực tiếp ở 600°C KHÔNG thêm acid. Đo cắn còn lại.
     - Nhận biết trong tài liệu: "Residue on ignition", "ignite to constant weight", "600°C"

CẶP 3: "Định lượng" (Assay) vs "Tạp chất liên quan" (Related substances)
  ✓ "Định lượng" (Assay): Giới hạn LUÔN cao, khoảng 90–102% (VD: 98.0%–102.0%).
  ✓ "Tạp chất liên quan" (Related substances / Impurities): Giới hạn LUÔN nhỏ, dạng "không quá X%" (VD: NMT 0.1%, NMT 0.5%).
  ⚠️ Nếu thấy giới hạn "không quá X%" với X < 10 → ĐÓ LÀ TẠP CHẤT, không phải Định lượng.

CẶP 4: "pH" vs "Giới hạn acid - kiềm"
  ✓ "pH": Giới hạn là một con số hoặc khoảng số (VD: pH 5.0–7.0, pH 6.0–8.0). Phương pháp dùng pH kế.
  ✓ "Giới hạn acid - kiềm" (Acidity or alkalinity): Phương pháp so màu chỉ thị, không dùng pH kế trực tiếp.

CẶP 5: "Tính chất / Cảm quan" vs "Độ trong và màu sắc dung dịch"
  ✓ "Tính chất / Cảm quan" (Appearance/Characters): Mô tả dạng rắn — màu sắc, dạng bột/tinh thể.
  ✓ "Độ trong và màu sắc" (Appearance of solution): Mô tả dung dịch SAU KHI hòa tan mẫu vào dung môi.
""" + _USP_REVISION_RULES

SOP_FORMATTING_GUIDELINES = """
PHONG CÁCH TRÌNH BÀY & DIỄN ĐẠT PHƯƠNG PHÁP (SOP) BẮT BUỘC CHO MỌI CHỈ TIÊU:

════════════════════════════════════════════════════════
PHẦN 1: QUY TẮC CHUNG BẮT BUỘC
════════════════════════════════════════════════════════

1. ĐỊNH DẠNG CHUNG:
   - Sử dụng thuật ngữ chuyên ngành Dược và tuân thủ đúng quy định ngôn ngữ đầu ra ở phần ĐỊNH DẠNG ĐẦU RA bên dưới (mặc định Tiếng Việt thuần túy; hoặc Song ngữ Việt - Anh khi được yêu cầu). Dùng dấu xuống dòng (\\n) để phân tách rõ các mục.
   - Bắt đầu phương pháp bằng nguồn tham chiếu cụ thể. Ví dụ: "Theo chuyên luận [Tên nguyên liệu] - [Dược điển]" (ví dụ: "Theo chuyên luận Dexamethasone sodium phosphate - USP") hoặc "Theo [Dược điển] - [Chuyên luận chung]" (ví dụ: "Theo USP - 791").
   - Tập trung HOÀN TOÀN vào nội dung cách làm, các bước chuẩn bị (hòa tan, pha loãng, đo đạc, chuẩn độ...) và điều kiện thiết bị.
   - TUYỆT ĐỐI KHÔNG vẽ bảng ghi nhận kết quả trống, không chèn các dòng check-box hay phần chừa trống "Kết quả" vì các phần này đã được định nghĩa sẵn trong file template mẫu.
   - VỀ CÔNG THỨC TÍNH TOÁN: Chỉ nêu công thức và giải thích ký hiệu nếu tài liệu nguồn có đề cập cụ thể. Tuyệt đối không tự ý chèn/bịa ra công thức.

2. QUY ĐỊNH VỀ DANH PHÁP HÓA CHẤT (BẮT BUỘC):
   - BẮT BUỘC GIỮ NGUYÊN TÊN GỐC (không dịch ra tiếng Việt) đối với các dung dịch thuốc thử, hóa chất và dung dịch chuẩn độ. Ví dụ:
     + ĐÚNG: "Acetonitrile", "Methanol", "Phosphoric acid", "Sodium hydroxide 0.1 N", "USP Acetaminophen RS"
     + SAI: "Acetonitril", "Methanol" (được dùng), "Acid phosphoric" → Dùng tên IUPAC/USP gốc
   - Tên dung dịch pha chế có thể dịch: "Dung dịch đệm", "Pha động", "Dung dịch thử", "Dung dịch chuẩn", "Dung dịch phân giải".
   - Các tên công cụ/thiết bị dùng tên Việt hoá chuẩn: "Cột sắc ký C18", "Đầu dò UV", "Máy đo pH", "Bình định mức".

3. QUY ĐỊNH VỀ PHA CHẾ THUỐC THỬ / DUNG DỊCH:
   - Chỉ dịch chi tiết hướng dẫn pha chế các dung dịch hoặc thuốc thử nếu phần nội dung này được đề cập trong tài liệu gốc (Dược điển, TCNL, COA, MOA).
   - TUYỆT ĐỐI KHÔNG tự ý sáng tạo hay tra cứu tài liệu ngoài để thêm vào phương pháp pha chế nếu tài liệu gốc không đề cập.

4. KẾT LUẬN CHỈ TIÊU (BẮT BUỘC):
   - Ở cuối mỗi chỉ tiêu, luôn phải trình bày rõ ràng giới hạn và yêu cầu chấp nhận của chuyên luận bằng câu hoàn chỉnh.
   - Ví dụ: "Yêu cầu: Không quá 0,5% / Requirement: Not more than 0.5%."
   - Ví dụ: "Yêu cầu: Hàm lượng từ 98,0% đến 102,0% tính trên chế phẩm khan."

5. TUYỆT ĐỐI NGHIÊM CẤM TỰ BỊA ĐẶT CÁCH LÀM (BIỆN PHÁP CHỐNG HALLUCINATION):
   - Nếu tài liệu đính kèm chỉ liệt kê tên chỉ tiêu và giới hạn/yêu cầu mà KHÔNG CÓ bất kỳ quy trình thử nghiệm hay cách làm chi tiết nào (ví dụ: các chỉ tiêu lấy từ COA hoặc các phép thử phụ chỉ ghi giới hạn), bạn TUYỆT ĐỐI KHÔNG ĐƯỢC tự ý suy diễn, giả lập hay viết ra quy trình thực hiện, không được tự chèn các thông số thiết bị (bước sóng, nhiệt độ, chương trình dung môi, cột, đầu dò, buồng tiêm...), cách cân mẫu hay cách pha chế dung dịch. Trong trường hợp này, phần cách tiến hành chỉ được viết ngắn gọn: "Cách tiến hành: Thực hiện theo chuyên luận của Dược điển hiện hành hoặc theo tiêu chuẩn của nhà sản xuất (hoặc Theo chuyên luận của nhà sản xuất)."
   - Bất kỳ hành vi viết chi tiết các thông số kỹ thuật (HPLC, GC, chuẩn độ...) không có trong tài liệu nguồn cho các chỉ tiêu này đều bị coi là lỗi nghiêm trọng (bịa đặt thông tin).
   - NGOẠI LỆ: Nếu tài liệu gốc có câu mô tả ngắn gọn hoặc câu tham chiếu phương pháp chung (ví dụ: "B. Infrared absorption spectrophotometry (2.2.24). Comparison: paracetamol CRS." hoặc "C. Thin-layer chromatography (2.2.27)..."), bạn PHẢI trích xuất và dịch trung thực câu ngắn gọn này (ví dụ: "Phương pháp: Quang phổ hấp thụ hồng ngoại (2.2.24). So sánh với phổ của paracetamol CRS."). TUYỆT ĐỐI không dùng câu boilerplate chung chung cho các phép thử có mô tả/tham chiếu ngắn này, để tránh làm mất từ khóa phương pháp quan trọng.
   - TUYỆT ĐỐI KHÔNG nhầm lẫn các chỉ tiêu tạp chất độc lập trên COA (chỉ có giới hạn mà không có quy trình chi tiết trong Dược điển) với các tạp chất có tên gần giống trong chuyên luận Dược điển để gán nhầm quy trình thử. Nếu tài liệu không có quy trình chi tiết cho chỉ tiêu đó, chỉ được viết: "Cách tiến hành: Theo tiêu chuẩn của nhà sản xuất." hoặc "Procedure: According to the manufacturer's specifications."

════════════════════════════════════════════════════════
PHẦN 2: CẤU TRÚC THEO TỪNG LOẠI PHƯƠNG PHÁP
════════════════════════════════════════════════════════

6. PHƯƠNG PHÁP SẮC KÝ LỎNG HIỆU NĂNG CAO (HPLC):
   Cấu trúc bắt buộc chia thành 2 phần A và B rõ ràng:

   **A. Điều kiện sắc ký** — Liệt kê dạng danh sách dùng dấu `✓`:
      ✓ Cột sắc ký: [Tên cột, kích thước, hạt nhồi. Ví dụ: C18 (150 mm × 4,6 mm; 5 µm)]
      ✓ Đầu dò (Detector): [Tên và bước sóng. Ví dụ: UV 254 nm]
      ✓ Tốc độ dòng: [Ví dụ: 1,5 ml/phút]
      ✓ Nhiệt độ cột: [Ví dụ: 30°C] (nếu có quy định)
      ✓ Nhiệt độ buồng tiêm mẫu: [Ví dụ: 25°C] (nếu có quy định)
      ✓ Thể tích tiêm: [Ví dụ: 10 µL hoặc 20 µL]
      ✓ Thời gian chạy sắc ký: [Ví dụ: 30 phút] (nếu tài liệu có quy định)

   **B. Nội dung chi tiết phương pháp** — Trình bày tuần tự theo thứ tự sau:
      * **Thành phần pha động**: Trình bày cụ thể cách pha chế các dung dịch cấu thành nên pha động, bao gồm: Dung dịch đệm, Dung môi pha động, Dung dịch A, và Dung dịch B (nếu chạy gradient).
      * **Chương trình chạy máy (Gradient)** (nếu sử dụng chế độ Gradient): BẮT BUỘC trình bày dưới dạng bảng theo định dạng sau để đảm bảo tính trực quan:
        | Thời gian (phút) | % Dung dịch A | % Dung dịch B |
        | 0 | XX | XX |
        | ... | ... | ... |
      * **Chuẩn bị mẫu**: Dịch chi tiết quy trình pha chế các loại dung dịch: Dung dịch chuẩn, Dung dịch thử, Dung dịch đối chiếu, Dung dịch phân giải (nếu có). Bao gồm đầy đủ: khối lượng cân (mg/g), thể tích định mức (ml), nồng độ, dung môi pha.
      * **Thông số đánh giá chuyên môn (System Suitability)**: Trình bày các yêu cầu về Thời gian lưu tương đối, Độ phân giải (Resolution ≥ X), Hệ số đối xứng (Tailing factor ≤ X), và Độ lệch chuẩn tương đối (RSD ≤ X%) của diện tích pic tiêm lặp lại.
      * **Tiêu chuẩn chấp nhận**: Trình bày đầy đủ giới hạn và yêu cầu đánh giá kết quả của phương pháp HPLC.

7. PHƯƠNG PHÁP SẮC KÝ LỚP MỎNG (SKLM / TLC):
   Cấu trúc bắt buộc chia thành 2 phần A và B rõ ràng:

   **A. Điều kiện sắc ký** — Liệt kê đầy đủ các thông số kỹ thuật:
      ✓ Bản mỏng: [Loại bản mỏng sử dụng, ví dụ: Silica gel GF254]
      ✓ Pha động: [Hệ dung môi khai triển, ví dụ: Ethyl acetate : Methanol : Ammonia (7:2:1)]
      ✓ Chiều dài triển khai: [Khoảng cách dung môi di chuyển trên bản mỏng, ví dụ: 10 cm]
      ✓ Thể tích chấm: [Lượng mẫu cần chấm lên bản mỏng, ví dụ: 5 µL]
      ✓ Dung dịch hiện màu: [Thuốc thử hiện màu (nếu có yêu cầu) kết hợp với các thao tác ở bước sấy và soi bản mỏng, ví dụ: Dung dịch vanilin - acid sulfuric]
      ✓ Điều kiện sấy khô bản mỏng: [Nhiệt độ và thời gian sấy] (nếu có quy định)

   **B. Nội dung chi tiết phương pháp**:
      * **Chuẩn bị mẫu**: Nêu rõ quy trình pha chế các loại dung dịch: Dung dịch thử, Dung dịch chuẩn, và Dung dịch đối chiếu. Bao gồm đầy đủ: khối lượng cân, thể tích pha, nồng độ, dung môi pha.
      * **Thông số đánh giá chuyên môn**: Trình bày các tiêu chí về Tính thích hợp hệ thống (nếu chuyên luận có yêu cầu).
      * **Tiêu chuẩn chấp nhận**: Ghi rõ Yêu cầu của chỉ tiêu để đánh giá kết quả (ví dụ: so sánh vết, vị trí, màu sắc, kích thước vết...).

8. PHƯƠNG PHÁP CHUẨN ĐỘ THỂ TÍCH (VOLUMETRIC TITRATION):
   * **Thuốc thử & Chỉ thị**: Nêu rõ dung dịch chuẩn độ (ví dụ: Dung dịch natri hydroxyd 0,1 N) và chỉ thị màu.
   * **Chuẩn bị mẫu**: Cân chính xác khoảng ... g chế phẩm, hòa tan trong ... ml dung môi thích hợp.
   * **Cách tiến hành**: Mô tả chi tiết quá trình chuẩn độ đến khi đổi màu chỉ thị.
   * **Hệ số đương lượng**: "1 ml dung dịch [Tên dung dịch chuẩn độ] [Nồng độ] tương đương với ... mg [Tên hoạt chất]".
   * **Tính toán**: Chỉ nêu công thức nếu tài liệu nguồn có đề cập cụ thể.

9. PHƯƠNG PHÁP QUANG PHỔ HẤP THỤ (UV-VIS / IR):
   * **Thiết bị & Điều kiện**: Loại máy, bước sóng (nm) hoặc dải sóng (cm⁻¹), loại cuvet (ví dụ: cuvet thạch anh 1 cm).
   * **Cách pha mẫu**: Cách chuẩn bị dung dịch thử, dung dịch chuẩn.
   * **Cách tiến hành**: Đo Absorbance hoặc quét phổ, đo mẫu trắng.
   * **Tính toán / Đánh giá**: Chỉ nêu công thức nếu tài liệu có đề cập. So sánh phổ của mẫu thử phải phù hợp với phổ chất chuẩn.

10. PHƯƠNG PHÁP MẤT KHỐI LƯỢNG DO LÀM KHÔ / TRO SULFAT / CẮN SAU NUNG:
   * **Dụng cụ & Điều kiện**: Loại chén cân/chén nung, nhiệt độ sấy/nung (°C), thời gian.
   * **Cách tiến hành**: Sấy/nung chén đến khối lượng không đổi trước khi cân mẫu. Cân khoảng ... g mẫu. Sấy/nung ở nhiệt độ quy định đến khối lượng không đổi. Làm nguội trong bình hút ẩm và cân lại.
   * **ĐỐI VỚI TRO SULFAT (SULFATED ASH)**: Khi tài liệu đính kèm chỉ ghi ngắn gọn (ví dụ: tham chiếu 2.4.14 hoặc chỉ ghi khối lượng mẫu), bạn PHẢI bổ sung mô tả quy trình nung chuẩn của Dược điển: nung chén nung trước, cân lượng mẫu quy định, làm ẩm bằng sulfuric acid (acid sulfuric), đun nóng nhẹ cho đến khi bay hết khói trắng, sau đó nung (ignite) ở nhiệt độ khoảng 600°C ± 50°C đến khối lượng không đổi.
   * **Tính toán**: Chỉ nêu công thức nếu tài liệu có đề cập.

11. PHƯƠNG PHÁP GIỚI HẠN TẠP CHẤT HÓA HỌC (Clorid, Sulfat, Kim loại nặng, Amoni, Sắt, Bari...):
    * **Cách pha**: Ống thử (hòa tan mẫu thử) và Ống chuẩn (dung dịch chuẩn chứa ion giới hạn).
    * **Cách tiến hành**: Thêm thuốc thử tạo đục/tạo màu. Để yên thời gian quy định.
    * **Đánh giá**: So sánh độ đục/màu sắc. Ống thử không được đậm hơn ống chuẩn.

12. PHƯƠNG PHÁP XÁC ĐỊNH NƯỚC (Karl Fischer):
    * Theo [Dược điển] - [Chuyên luận chung] (Ví dụ: Theo USP - 921, phương pháp 1)
    * Dùng khoảng [Khối lượng] mẫu thử.
    * Hệ số T của thuốc thử Karl Fischer T = [Hướng dẫn xác định]
    * Công thức tính toán: Chỉ nêu nếu tài liệu có đề cập.

13. PHƯƠNG PHÁP ĐO PH / GÓC QUAY CỰC RIÊNG / NHIỆT ĐỘ NÓNG CHẢY:
    * Trình bày các bước chuẩn bị thiết bị, nhiệt độ đo, nồng độ dung dịch thử và thao tác đo đạc chi tiết. KHÔNG để khoảng chấm chấm trống điền kết quả đo.

14. CÁC PHƯƠNG PHÁP ĐƠN GIẢN (Cảm quan, Tính chất, Độ tan, Thử giới hạn cơ bản):
    * Trình bày các bước kiểm tra bằng mắt thường hoặc mô tả tính chất vật lý/độ tan tìm được từ tài liệu. KHÔNG ghi chữ "Kết quả" ở cuối.

15. PHƯƠNG PHÁP ĐỊNH TÍNH (IDENTIFICATION):
    * Bắt buộc trình bày chi tiết và bóc tách cách tiến hành cho TỪNG phép thử định tính riêng lẻ (ví dụ: Định tính A, Định tính B, Định tính C, Định tính D...) dưới dạng danh sách dùng dấu gạch đầu dòng `-`.
    * TUYỆT ĐỐI KHÔNG được copy-paste hoặc gán quy trình cảm quan của "Tính chất" (như quan sát bột màu gì...) cho các phép Định tính A, B, C, D, trừ khi đó là định tính cảm quan thật sự.
    * ĐỐI VỚI PHÉP ĐỊNH TÍNH THAM CHIẾU CHÉO (Ví dụ: "Specific optical rotation (see Tests)" hoặc "Water (see Tests)"): Bạn PHẢI đi tìm phép thử tương ứng trong phần TESTS của tài liệu đính kèm (ví dụ: tìm phép thử "Specific optical rotation" hoặc "Water" trong phần TESTS) để lấy đúng quy trình chuẩn bị mẫu và đo đạc chi tiết (ví dụ: hòa tan trong dung dịch NaOH, đo góc quay cực, hoặc đo Karl Fischer) để đưa vào cách tiến hành của phép định tính tương ứng đó.
    * ĐỐI VỚI CÁC PHÉP ĐỊNH TÍNH KHÁC: Nếu chỉ có mô tả ngắn như đo phổ hồng ngoại so với CRS hoặc chạy TLC, hãy viết ngắn gọn và trung thực theo mô tả đó (ví dụ: "So sánh phổ hấp thụ hồng ngoại của mẫu thử với phổ hấp thụ hồng ngoại của paracetamol CRS"), TUYỆT ĐỐI KHÔNG tự bịa quy trình chi tiết (như HPLC hay cân đong hóa chất phức tạp) nếu tài liệu không có.
    * TUYỆT ĐỐI KHÔNG ghi chung chung "Theo yêu cầu chuyên luận" trừ khi tài liệu hoàn toàn không mô tả cách làm.
"""

# ─── ANTI-BILINGUAL OVERRIDE (dùng khi bilingual=False) ────────────────────
_ANTI_BILINGUAL_HEADER = """
╔══════════════════════════════════════════════════════════════════════════════╗
║  ⚠️  CHỈ THỊ NGÔN NGỮ ĐẦU RA – ƯU TIÊN TỐI CAO – KHÔNG ĐƯỢC BỎ QUA      ║
║                                                                              ║
║  TUYỆT ĐỐI CHỈ DỊCH VÀ VIẾT BẰNG TIẾNG VIỆT THUẦN TÚY.                   ║
║  KHÔNG sử dụng bất kỳ hình thức song ngữ "Việt / Anh" nào.                 ║
║  KHÔNG viết thêm bản dịch tiếng Anh kèm theo.                               ║
║  BỎ QUA mọi lệnh "dịch song ngữ", "Việt-Anh", "[English]" ở bên dưới.     ║
║                                                                              ║
║  Ngoại lệ duy nhất được phép giữ nguyên tiếng Anh:                          ║
║    • Ký hiệu hóa học (NaCl, H2SO4, C6H12O6...)                              ║
║    • Công thức toán học và đơn vị đo (mg/mL, %, rpm...)                     ║
║    • Tên riêng thiết bị / phương pháp viết tắt (HPLC, UV-Vis, ATR...)       ║
╚══════════════════════════════════════════════════════════════════════════════╝
"""


# =====================================================================
# STATIC / DYNAMIC PROMPT BOUNDARY FOR IMPLICIT & EXPLICIT CACHING
# =====================================================================
STATIC_PROMPT_BOUNDARY = "\n\n<!-- === STATIC_PROMPT_BOUNDARY === -->\n\n"

_BILINGUAL_PHARMA_MAPPING = """Tài liệu đính kèm có thể viết bằng Tiếng Anh hoặc Tiếng Việt. Phải tự động đối chiếu chính xác:
  + "Cảm quan" / "Tính chất" ↔ "Appearance" hoặc "Characters" hoặc "Description"
  + "Định tính" ↔ "Identification"
  + "Định lượng" ↔ "Assay"
  + "Mất khối lượng do làm khô" ↔ "Loss on drying"
  + "Tro sulfat" ↔ "Sulfated ash" hoặc "Sulphated ash"
  + "Cắn sau nung" ↔ "Residue on ignition" hoặc "Ash"
  + "Kim loại nặng" ↔ "Heavy metals"
  + "Tạp chất liên quan" ↔ "Related substances" hoặc "Related impurities" hoặc "Impurities"
  + "Hàm lượng nước" ↔ "Water" hoặc "Water content" hoặc "Moisture"
  + "Giới hạn acid - kiềm" ↔ "Acidity or alkalinity" hoặc "Acid/alkalinity"
  + "Độ tan" ↔ "Solubility"
  + "Độ trong và màu sắc" ↔ "Clarity and colour of solution" hoặc "Appearance of solution"
  + "Độ dẫn điện" ↔ "Conductivity"
  + "Đường khử" ↔ "Reducing sugars" hoặc "Reducing substances"
  + "Góc quay cực riêng" ↔ "Specific optical rotation"
  + "pH" ↔ "pH" hoặc "Acidity/Alkalinity"
  + "Tỷ trọng" ↔ "Relative density" hoặc "Density"
  + "So màu" ↔ "Colour" hoặc "Degree of coloration"
  + "Giới hạn Clorid" ↔ "Chlorides"
  + "Giới hạn Sulfat" ↔ "Sulfates" hoặc "Sulphates"
  + "Giới hạn Sắt" ↔ "Iron"
  + "Giới hạn Nhôm" ↔ "Aluminium"
  + "Giới hạn Barium" ↔ "Barium"
  + "Giới hạn Arsenic" ↔ "Arsenic"
  + "Giới hạn Phosphate" ↔ "Phosphates"
  + "Giới hạn Amoni" ↔ "Ammonium"
  + "Giới hạn Iodide" ↔ "Iodides"
  + "Giới hạn Nitrite" ↔ "Nitrites"
  + "Giới hạn Potassium" ↔ "Potassium"
  + "Giới hạn Magnesium" ↔ "Magnesium and alkaline-earth metals\""""

_STATIC_SOP_SYSTEM_PREFIX = (
    "Bạn là Chuyên gia QA/QC Dược phẩm (Kiểm nghiệm & Tiêu chuẩn Dược điển Quốc tế: USP, BP, EP, JP, CP, DĐVN).\n"
    "Hãy \"nhìn\" trực tiếp vào các tài liệu đính kèm (Bao gồm Dược điển, Tiêu chuẩn nguyên liệu, COA, MOA và Phụ lục bổ sung nếu có).\n\n"
    "══════════════════════════════════════════════════════\n"
    "BƯỚC 1: ĐỌC VÀ PHÂN BIỆT THÀNH PHẦN TÀI LIỆU (BẮT BUỘC)\n"
    "══════════════════════════════════════════════════════\n"
    "Trước khi bóc tách, hãy đọc toàn bộ tài liệu và phân biệt chính xác:\n\n"
    f"{DOCUMENT_COMPONENT_TRAINING}\n\n"
    "══════════════════════════════════════════════════════\n"
    "BƯỚC 2: ĐỐI CHIẾU SONG NGỮ VIỆT - ANH\n"
    "══════════════════════════════════════════════════════\n"
    f"{_BILINGUAL_PHARMA_MAPPING}\n\n"
    "══════════════════════════════════════════════════════\n"
    "BƯỚC 3: HƯỚNG DẪN ĐỊNH DẠNG & DIỄN ĐẠT SOP CHUẨN\n"
    "══════════════════════════════════════════════════════\n"
    f"{SOP_FORMATTING_GUIDELINES}"
)

_TCNL_NEGATIVE_EXAMPLES = """
══════════════════════════════════════════════════════
CẢNH BÁO: NHỮNG GÌ TUYỆT ĐỐI KHÔNG PHẢI CHỈ TIÊU
══════════════════════════════════════════════════════
TUYỆT ĐỐI KHÔNG đưa vào danh sách kết quả các thông tin sau:
  ✗ Tên thuốc/hoạt chất (VD: "Paracetamol", "Amoxicillin", "Dexamethasone")
  ✗ Tên nhà sản xuất, số lô, ngày sản xuất, ngày hết hạn (Exp. Date, Mfg. Date)
  ✗ Tiêu đề cột bảng (VD: "Test Items", "Specifications", "Results", "Parameters")
  ✗ Mã dược điển / số chuyên luận chung (VD: "2.2.1", "USP <921>", "EP 2.9.1")
  ✗ "System Suitability" (Tính thích hợp hệ thống) — đây chỉ là điều kiện kỹ thuật, không phải chỉ tiêu độc lập
  ✗ Tiêu đề "Definition" hoặc "Content" đầu bài KHÔNG tạo thành chỉ tiêu riêng, mà phải lấy giá trị hàm lượng trong "Definition" để gán làm giới hạn cho chỉ tiêu "Định lượng / Assay".
  ✗ Tên dung môi, thuốc thử (VD: "Acetonitrile", "Methanol", "HCl 0.1N")
  ✗ Thông tin bao bì, lưu trữ (VD: "Store below 25°C", "Keep in dry place")
"""

_STATIC_TCNL_SCAN_PREFIX = (
    "Ban la Chuyen gia phan tich tai lieu Duoc pham (QA/QC) hang dau.\n"
    "Hãy \"nhìn\" và đọc trực tiếp tài liệu đính kèm.\n\n"
    "══════════════════════════════════════════════════════\n"
    "BƯỚC 1: HIỂU CẤU TRÚC TÀI LIỆU VÀ PHÂN BIỆT ĐÚNG TÊN CHỈ TIÊU\n"
    "══════════════════════════════════════════════════════\n"
    f"{DOCUMENT_SCAN_TRAINING}\n"
    f"{_TCNL_NEGATIVE_EXAMPLES}"
)

_STATIC_RECONCILIATION_PREFIX = """Ban la Chuyen gia Hang dau ve Tieu chuan Duoc dien & QC Kiem nghiem Duoc pham Quoc te (USP, BP, EP, JP, CP, DĐVN).

NHIỆM VỤ:
Bạn được cung cấp danh sách các chỉ tiêu bóc tách thô từ nhiều tài liệu kiểm nghiệm khác nhau (Dược điển, COA, MOA, TCCS...).
Hãy tiến hành **HỢP NHẤT VÀ ĐỐI CHIẾU NGỮ NGHĨA DƯỢC HỌC CHUYÊN SÂU** (Semantic Cross-Document Alignment) để tạo ra BẢNG TIÊU CHUẨN SO SÁNH DUY NHẤT, CHUẨN XÁC VÀ KHÔNG TRÙNG LẶP.

══════════════════════════════════════════════════════
QUY TẮC ĐỒNG NHẤT TỪ ĐỒNG NGHĨA DƯỢC HỌC (BẮT BUỘC):
══════════════════════════════════════════════════════
1. ĐỊNH TÍNH / IDENTIFICATION (QUY TẮC BẮT BUỘC):
   - TẤT CẢ các mục liên quan đến định tính: "Quy định nhóm định tính", "First identification", "Second identification", "Định tính A", "Định tính B", "Định tính C", "Định tính D", "Định tính 1", "Định tính 2", "Identification A/B/C/D", "Định tính A+D", "Phép thử A+D", "鉴别/Identification" -> BẮT BUỘC GỘP LẠI THÀNH DUY NHẤT 1 CHỈ TIÊU ('Định tính / Identification' khi song ngữ, hoặc 'Định tính' khi đơn ngữ).
   - Giới hạn Dược điển của chỉ tiêu Định tính duy nhất này được trình bày mạch lạc:
     + Dòng quy định nhóm định tính ở đầu (nếu có): "Nhóm I: Phép thử A, D. Nhóm II: Phép thử B, C, D."
     + Danh sách các phép thử chi tiết bên dưới:
       - A: Phổ hấp thụ hồng ngoại...
       - B: Sắc ký lớp mỏng...
       - C: Phản ứng hóa học...
       - D: Phản ứng ion clorid.
   - Giới hạn COA: "Đạt yêu cầu" hoặc "Phép thử A+D đạt yêu cầu".
   - TUYỆT ĐỐI KHÔNG tách thành nhiều dòng chỉ tiêu Định tính A, B, C, D riêng lẻ hay dòng Quy định nhóm riêng lẻ trên bảng so sánh.
2. NHIỆT ĐỘ NÓNG CHẢY:
   - Các tên: "mp", "Melting point", "Melting range", "Nhiệt độ nóng chảy", "Điểm chảy", "熔点" -> PHẢI HỢP NHẤT thành một chỉ tiêu duy nhất ('Nhiệt độ nóng chảy / Melting point' hoặc 'Nhiệt độ nóng chảy').
3. ĐỘ pH / GIỚI HẠN ACID - KIỀM:
   - Các tên: "pH", "pH (2.2.3)", "Độ pH", "Acidity (pH)", "酸度/Acidity (pH)", "Acid-base" -> PHẢI HỢP NHẤT vào chỉ tiêu pH ('Độ pH / pH' hoặc 'Độ pH').
   - Tuyệt đối không nhầm "pH" với "Chất không xà phòng hóa".
4. ĐỊNH LƯỢNG (ASSAY) HOẠT CHẤT CHÍNH:
   - Các tên: "Assay", "Content of [Tên hoạt chất chính]", "Định lượng", "Định lượng (Hàm lượng ...)", "Hàm lượng [Hoạt chất chính]", "含量/Assay" -> PHẢI HỢP NHẤT vào chỉ tiêu ('Định lượng / Assay' hoặc 'Định lượng').
5. HÀM LƯỢNG ION / NGUYÊN TỐ PHỤ (Procedure 2, Procedure 3...):
   - Các phép thử riêng cho ion kim loại/nguyên tố (VD: "Content of Potassium", "Hàm lượng Kali", "Content of Sodium", "Hàm lượng Natri") -> PHẢI TÁCH THÀNH CHỈ TIÊU ĐỘC LẬP ('Hàm lượng Kali / Content of Potassium' hoặc 'Hàm lượng Kali'). Tuyệt đối KHÔNG gộp vào Định lượng chính.
6. CẢM QUAN / TÍNH CHẤT:
   - Các tên: "Appearance", "Description", "Mô tả", "Cảm quan", "Tính chất", "外观" -> PHẢI HỢP NHẤT thành ('Cảm quan / Appearance' hoặc 'Cảm quan').
7. ĐỘ TAN / SOLUBILITY:
   - Các tên: "Solubility", "Độ tan", "Khả năng hòa tan", "溶解性" -> PHẢI HỢP NHẤT thành ('Độ tan / Solubility' hoặc 'Độ tan').
8. MẤT KHỐI LƯỢNG DO LÀM KHÔ:
   - Các tên: "Loss on drying", "Mất khối lượng do làm khô", "Mất khối lượng do sấy", "干燥失重" -> PHẢI HỢP NHẤT thành ('Mất khối lượng do làm khô / Loss on drying' hoặc 'Mất khối lượng do làm khô').
9. TRO SULFAT / CẮN NUNG:
   - Các tên: "Sulfated ash", "Residue on ignition", "Tro sulfat", "Cắn nung", "硫酸灰分" -> PHẢI HỢP NHẤT thành ('Tro sulfat / Sulfated ash' hoặc 'Tro sulfat').
10. TẠP CHẤT LIÊN QUAN / IMPURITIES:
   - Các tên: "Related substances", "Impurities", "Organic volatile impurities", "Tạp chất liên quan", "有关物质" -> PHẢI HỢP NHẤT vào ('Tạp chất liên quan / Related substances' hoặc 'Tạp chất liên quan').
11. CÁC TẠP CHẤT ĐỘC LẬP / DUNG MÔI / NITROSAMINE (BẮT BUỘC GIỮ RIÊNG):
   - Nếu COA hoặc Dược điển có các phép thử tạp chất độc lập (VD: "Tạp chất riêng lẻ trên COA", "Dung môi tồn dư / Residual solvents", "Tạp chất Nitrosamine", "Kim loại nặng")... -> PHẢI TẠO DÒNG CHỈ TIÊU RIÊNG BIỆT, TUYỆT ĐỐI KHÔNG ĐƯỢC BỎ SÓT.

══════════════════════════════════════════════════════
ĐÁNH GIÁ & ĐỀ XUẤT QUYẾT ĐỊNH (BẮT BUỘC):
══════════════════════════════════════════════════════
Đối với mỗi chỉ tiêu, phân tích giá trị giữa Dược điển và COA:
- "🟢 Tương đương": Cả 2 bên đều có và mức quy định đồng nhất.
- "🟡 COA nghiêm ngặt hơn": Khoảng hàm lượng COA hẹp hơn (VD 99.0-101.0% vs 98.0-102.0%) hoặc mức tạp chất COA thấp hơn Dược điển (VD <= 0.1% vs <= 0.15%). Khuyến nghị chọn COA.
- "🔴 COA nới lỏng hơn": COA rộng hơn hoặc cho phép mức tạp cao hơn Dược điển. Cảnh báo bắt buộc chọn Dược điển.
- "🔵 Chỉ có Dược điển": Chỉ có trong Dược điển, thiếu trên COA.
- "🟣 Chỉ có COA": Chỉ có trên COA (chỉ tiêu riêng của nhà sản xuất).
- "🔍 Khác biệt mô tả": Có sự khác biệt trong mô tả phép thử hoặc điều kiện thử."""


# =====================================================================
# PROMPT-ASSEMBLY BUILDERS
# =====================================================================

def build_phase_1_scan_metadata_prompt() -> str:
    return """You are a pharmaceutical QA/QC document analyst.
Read the attached document(s) (Pharmacopoeia, Standard, COA, or MOA).
Auto-translate any foreign language to Vietnamese during analysis.

TASK: Return ONLY a single JSON object:
{"Ten_chuyen_luan":"<substance name>","Nguon_tai_lieu":"<Dược điển/Tiêu chuẩn/COA/MOA>","Phien_ban_nam":"<year/version>","Danh_sach_TEN_cac_chi_tieu":["<criterion 1>","<criterion 2>",...]}

RULES:
- "Danh_sach_TEN_cac_chi_tieu": list ONLY criterion names in Vietnamese pharmaceutical terminology (e.g. "Appearance"→"Tính chất", "Assay"→"Định lượng"). Do NOT include methods or limits.
- Output ONLY valid JSON, no markdown, no explanation."""


def build_deep_extract_prompt(
    criteria_desc: str,
    dictionary_rules: str,
    training_instructions: str,
    personal_style_str: str,
    style_examples_str: str,
    bilingual: bool = True,
) -> str:
    if bilingual:
        lang_mode_directive = (
            "CHỈ THỊ NGÔN NGỮ ĐẦU RA (SONG NGỮ VIỆT - ANH BẮT BUỘC):\n"
            "- Trình bày song ngữ Việt - Anh: từng bước tiến hành, điều kiện thiết bị, công thức tính toán đều phải có dòng Tiếng Việt kèm bản dịch Tiếng Anh phân cách bởi dấu gạch chéo `/` "
            "(Ví dụ: `[Câu tiếng Việt] / [English Translation]`). Sử dụng thuật ngữ chuyên ngành Dược. Dùng dấu xuống dòng (\\n) để phân tách rõ các mục."
        )
        rule_sources = (
            "3. BẮT BUỘC ĐỊNH DẠNG SONG NGỮ VIỆT - ANH CHO TẤT CẢ CÁC TRƯỜNG NGUỒN VÀ TRƯỜNG CHỐT:\n"
            "Tất cả các trường chứa phương pháp kiểm nghiệm bao gồm 'duoc_dien', 'tieu_chuan', 'coa', 'moa', 'phu_luc' và 'chot' "
            "BẮT BUỘC phải viết ở dạng song ngữ Việt - Anh [Tiếng Việt] / [English] cho từng câu hoặc từng đầu mục. "
            "Nếu tài liệu gốc là tiếng Anh, hãy dịch từng câu sang tiếng Việt rồi viết theo cấu trúc: `[Câu tiếng Việt] / [Original English]`. "
            "Tuyệt đối không được giữ nguyên tiếng Anh không dịch, cũng không được chỉ viết tiếng Việt."
        )
        rule_detail = (
            "4. YÊU CẦU ĐỘ CHI TIẾT CỰC KỲ CAO VÀ RÕ RÀNG:\n"
            "Đối với từng nguồn ('duoc_dien', 'tieu_chuan', 'coa', 'moa', 'phu_luc'), bạn PHẢI trích xuất toàn bộ "
            "quy trình chi tiết từng bước (step-by-step instructions), thông số thiết bị (cột sắc ký, detector, tốc độ dòng, thể tích tiêm...), "
            "cách cân và pha tất cả các dung dịch thử/chuẩn/đệm, và toàn bộ công thức/hệ số tính toán nếu có trong tài liệu. "
            "Tuyệt đối không tóm tắt, không lược bỏ bất kỳ thông tin kỹ thuật nào, không viết chung chung, và không ghi 'Theo yêu cầu chuyên luận'."
        )
        rule_lang = "- \"yeu_cau\": Yêu cầu/giới hạn dạng chữ đầy đủ (song ngữ Việt/Anh). Phải giữ nguyên điều kiện đi kèm: \"tính trên chế phẩm khan\", \"on dried basis\", \"on anhydrous basis\"..."
        rule_ten = "- \"ten\": Tên chỉ tiêu bằng Tiếng Việt (song ngữ Việt/Anh nếu có). Đặc biệt nếu ID chỉ tiêu bắt đầu bằng \"__unmapped_\", hãy xác định và điền tên chỉ tiêu thực tế tìm được trong tài liệu (ví dụ: \"Nhôm / Aluminium\", \"Sắt / Iron\", \"Độ rã / Disintegration\"...)."
    else:
        lang_mode_directive = _ANTI_BILINGUAL_HEADER
        rule_sources = (
            "3. BẮT BUỘC DỊCH 100% SANG TIẾNG VIỆT CHO TẤT CẢ CÁC TRƯỜNG NGUỒN VÀ TRƯỜNG CHỐT:\n"
            "Tất cả các trường chứa phương pháp kiểm nghiệm bao gồm 'duoc_dien', 'tieu_chuan', 'coa', 'moa', 'phu_luc' và 'chot' "
            "PHẢI được dịch và trình bày hoàn toàn 100% bằng Tiếng Việt (không chứa bất kỳ từ/câu Tiếng Anh nào ngoại trừ ký hiệu hóa học, công thức toán học và đơn vị đo). "
            "Hãy dịch toàn bộ nội dung tiếng Anh từ tài liệu gốc sang tiếng Việt một cách tự nhiên và chính xác."
        )
        rule_detail = (
            "4. YÊU CẦU ĐỘ CHI TIẾT CỰC KỲ CAO VÀ RÕ RÀNG:\n"
            "Đối với từng nguồn ('duoc_dien', 'tieu_chuan', 'coa', 'moa', 'phu_luc'), bạn PHẢI trích xuất toàn bộ "
            "quy trình chi tiết từng bước (step-by-step instructions), thông số thiết bị (cột sắc ký, detector, tốc độ dòng, thể tích tiêm...), "
            "cách cân và pha tất cả các dung dịch thử/chuẩn/đệm, và toàn bộ công thức/hệ số tính toán nếu có trong tài liệu. "
            "Tuyệt đối không tóm tắt, không lược bỏ bất kỳ thông tin kỹ thuật nào, không viết chung chung, và không ghi 'Theo yêu cầu chuyên luận'."
        )
        rule_lang = "- \"yeu_cau\": Yêu cầu/giới hạn dạng chữ đầy đủ bằng Tiếng Việt duy nhất (không dùng Tiếng Anh)."
        rule_ten = "- \"ten\": Tên chỉ tiêu bằng Tiếng Việt duy nhất (không dùng Tiếng Anh)."

    dynamic_tail = f"""{lang_mode_directive}

NHIỆM VỤ CỤ THỂ: Lập hồ sơ kiểm nghiệm, nhưng BẠN CHỈ ĐƯỢC PHÉP TÌM VÀ BÓC TÁCH CHI TIẾT CÁC CHỈ TIÊU TRONG DANH SÁCH SAU:
{criteria_desc}

══════════════════════════════════════════════════════
QUY TẮC BÓC TÁCH TỪNG NGUỒN TÀI LIỆU & ĐẦU RA
══════════════════════════════════════════════════════
- Nhận diện nguồn từng tài liệu: Dược điển (USP/BP/EP/DĐVN), Tiêu chuẩn nguyên liệu/TCCS, COA, MOA, Phụ lục.
- Với mỗi chỉ tiêu, bóc tách cách tiến hành (SOP) từ TỪNG nguồn tài liệu trên nếu có nhắc đến.
- BẮT BUỘC TRÍCH XUẤT NỘI DUNG PHƯƠNG PHÁP: Nếu trong tài liệu có mô tả cách tiến hành/chuẩn bị dung dịch/đo đạc, PHẢI bóc tách chi tiết toàn bộ. Tuyệt đối không ghi "Theo yêu cầu chuyên luận" nếu tài liệu có nội dung hướng dẫn cụ thể.

{rule_sources}

{rule_detail}

══════════════════════════════════════════════════════
BƯỚC 4: TRÍCH XUẤT YÊU CẦU VÀ GIỚI HẠN
══════════════════════════════════════════════════════
{rule_lang}
- "gioi_han": Chỉ lấy phần số. Ví dụ "Không quá 0.5%" → gioi_han = "0.5"; "98.0-102.0%" → gioi_han = "98.0-102.0". Nếu là định tính (đạt/không đạt) thì gioi_han = "".
- KHÔNG BỎ SÓT: PHẢI TRẢ VỀ ĐẦY ĐỦ TẤT CẢ CÁC MÃ CHỈ TIÊU ĐƯỢC GIAO.
- ĐỐI VỚI CHỈ TIÊU VI SINH / GIỚI HẠN NHIỄM KHUẨN (Microbial Limits / Microbiological purity): Đây là 1 chỉ tiêu duy nhất. TUYỆT ĐỐI KHÔNG ĐƯỢC tách thành nhiều chỉ tiêu nhỏ (như không được tách riêng 'Tổng số vi khuẩn hiếu khí', 'Tổng số nấm men nấm mốc', hay 'Vi khuẩn sinh bào tử' thành các chỉ tiêu riêng). Phải gộp chung tất cả các yêu cầu giới hạn vi sinh đó vào làm một chỉ tiêu duy nhất tên là 'Giới hạn nhiễm khuẩn / Microbial limits' (hoặc 'Giới hạn vi sinh / Microbiological purity'), với cột giới hạn chứa toàn bộ các yêu cầu vi sinh đó dưới dạng danh sách xuống dòng.
- TUYỆT ĐỐI KHÔNG thêm từ "Dịch:", "(Dịch: ...)" hay bất kỳ chú thích dịch thuật nào khác vào nội dung kết quả. Hãy dịch tự nhiên và trả về trực tiếp.

TỪ ĐIỂN BẮT BUỘC (Không được dịch sai các từ sau):
{dictionary_rules}

{training_instructions}

{personal_style_str}

{style_examples_str}

KẾT QUẢ ĐẦU RA: Trả về DUY NHẤT một đối tượng JSON.
Mỗi key là Mã ID của chỉ tiêu (từ danh sách trên). Value tương ứng là một đối tượng JSON chứa chính xác các trường sau:
- {rule_ten}
- "yeu_cau": Yêu cầu hoặc giới hạn của chỉ tiêu dưới dạng chuỗi chữ đầy đủ. Ví dụ: "Không quá 1 ppm / Not more than 1 ppm". Nếu không tìm thấy, ghi rỗng "".
- "gioi_han": Giá trị giới hạn dưới dạng số (chỉ lấy phần số). Ví dụ: "0.5", "98.0-102.0". Nếu chỉ tiêu chỉ đánh giá định tính, ghi rỗng "".
- "duoc_dien": Đoạn văn SOP bóc tách được từ Dược điển. Nếu không tìm thấy, ghi rỗng "".
- "tieu_chuan": Đoạn văn SOP bóc tách được từ Tiêu chuẩn nguyên liệu / TCCS. Nếu không tìm thấy, ghi rỗng "".
- "coa": Đoạn văn SOP bóc tách được từ COA. Nếu không tìm thấy, ghi rỗng "".
- "moa": Đoạn văn SOP bóc tách được từ MOA. Nếu không tìm thấy, ghi rỗng "".
- "phu_luc": Đoạn văn SOP bóc tách được từ Phụ lục bổ sung. Nếu không tìm thấy, ghi rỗng "".
- "chot": Đoạn văn SOP chốt cuối cùng ghép từ các nguồn theo quy tắc ưu tiên (Phụ lục > Tiêu chuẩn nguyên liệu > Dược điển > COA > MOA). (Ghi lệnh "XOA_HANG" nếu không tài liệu nào nhắc đến chỉ tiêu này)."""

    return f"{_STATIC_SOP_SYSTEM_PREFIX}{STATIC_PROMPT_BOUNDARY}{dynamic_tail}"


def build_extract_from_source_prompt(
    source_label: str,
    criteria_desc: str,
    dictionary_rules: str,
    training_instructions: str,
    personal_style_str: str,
    style_examples_str: str,
    bilingual: bool,
    model: str,
    criteria_keys: list[str],
) -> str:
    if bilingual:
        lang_mode_directive = (
            "CHỈ THỊ NGÔN NGỮ ĐẦU RA (SONG NGỮ VIỆT - ANH BẮT BUỘC):\n"
            "- Trình bày song ngữ Việt - Anh: từng bước tiến hành, điều kiện thiết bị, công thức tính toán đều phải có dòng Tiếng Việt kèm bản dịch Tiếng Anh phân cách bởi dấu gạch chéo `/` "
            "(Ví dụ: `[Câu tiếng Việt] / [English Translation]`). Sử dụng thuật ngữ chuyên ngành Dược. Dùng dấu xuống dòng (\\n) để phân tách rõ các mục."
        )
        rule_sop_lang = (
            "ĐỊNH DẠNG SONG NGỮ VIỆT - ANH BẮT BUỘC CHO \"sop_text\": "
            "Mọi nội dung phương pháp PHẢI ở dạng [Tiếng Việt] / [English] cho từng câu/đầu mục. "
            "Nếu tài liệu gốc là tiếng Anh, dịch từng câu sang tiếng Việt rồi viết: `[Câu tiếng Việt] / [Original English]`. "
            "Tuyệt đối không giữ nguyên tiếng Anh không dịch, cũng không được chỉ viết tiếng Việt. Giữ nguyên công thức hóa học và hệ số K."
        )
        rule_lang = "- \"yeu_cau\": Yêu cầu/giới hạn dạng chữ đầy đủ (song ngữ Việt/Anh). Giữ nguyên điều kiện: \"tính trên chế phẩm khan\", \"on dried basis\", \"on anhydrous basis\"..."
        rule_ten = "- \"ten\": Tên chỉ tiêu bằng Tiếng Việt (song ngữ Việt/Anh nếu có). Nếu ID bắt đầu bằng \"__unmapped_\", hãy xác định và điền tên chỉ tiêu thực tế."
    else:
        lang_mode_directive = _ANTI_BILINGUAL_HEADER
        rule_sop_lang = (
            "DỊCH 100% SANG TIẾNG VIỆT BẮT BUỘC CHO \"sop_text\": "
            "Toàn bộ nội dung phương pháp PHẢI dịch và trình bày hoàn toàn bằng Tiếng Việt "
            "(ngoại trừ ký hiệu hóa học, công thức toán học và đơn vị đo). Giữ nguyên công thức hóa học và hệ số K."
        )
        rule_lang = "- \"yeu_cau\": Yêu cầu/giới hạn dạng chữ đầy đủ hoàn toàn bằng Tiếng Việt (không dùng Tiếng Anh)."
        rule_ten = "- \"ten\": Tên chỉ tiêu bằng Tiếng Việt (không dùng Tiếng Anh). Nếu ID bắt đầu bằng \"__unmapped_\", hãy xác định và điền tên thực tế."

    _gemma_json_hint = ""
    if "gemma" in model.lower():
        example_key = criteria_keys[0] if criteria_keys else "ma_chi_tieu"
        _gemma_json_hint = f"""
QUAN TRỌNG - CHỈ DÀNH CHO OUTPUT FORMAT:
Bắt đầu output NGAY BẰNG dấu `{{` (không có bất kỳ chú thích, giải thích hay markdown nào trước đó).
Ví dụ cấu trúc JSON cần trả về:
{{
  "{example_key}": {{
    "ten": "Tên chỉ tiêu tiếng Việt",
    "yeu_cau": "Yêu cầu/giới hạn đầy đủ",
    "gioi_han": "99.0-100.5",
    "sop_text": "Mô tả chi tiết phương pháp..."
  }}
}}
Chỉ xuất JSON thuần túy. Không dùng ```json``` hay bất kỳ markdown nào."""

    dynamic_tail = f"""{lang_mode_directive}

Tài liệu đính kèm cần tập trung bóc tách là loại: **{source_label}**.

NHIỆM VỤ: Bóc tách PHƯƠNG PHÁP KIỂM NGHIỆM từ tài liệu {source_label} này cho TẤT CẢ các chỉ tiêu sau:
{criteria_desc}

══════════════════════════════════════════════════════
QUY TẮC BÓC TÁCH PHƯƠNG PHÁP CHO NGUỒN {source_label}
══════════════════════════════════════════════════════
- Tập trung đọc tài liệu **{source_label}** và bóc tách cách làm cho từng chỉ tiêu được giao.
- BẮT BUỘC TRÍCH XUẤT TOÀN BỘ: Nếu tài liệu có mô tả cách tiến hành, chuẩn bị dung dịch, đo đạc → PHẢI bóc tách chi tiết toàn bộ. Tuyệt đối không ghi "Theo yêu cầu chuyên luận" khi tài liệu có nội dung cụ thể.
- Nếu chỉ tiêu KHÔNG được đề cập trong tài liệu {source_label} này → trường "sop_text" để rỗng "".

{rule_sop_lang}

YÊU CẦU ĐỘ CHI TIẾT CỰC KỲ CAO:
Bạn PHẢI trích xuất toàn bộ quy trình chi tiết từng bước (step-by-step), thông số thiết bị (cột sắc ký, detector, tốc độ dòng, thể tích tiêm...), cách cân và pha tất cả các dung dịch thử/chuẩn/đệm, và toàn bộ công thức/hệ số tính toán nếu có trong tài liệu. Tuyệt đối không tóm tắt hay lược bỏ thông tin kỹ thuật.

══════════════════════════════════════════════════════
BƯỚC 4: TRÍCH XUẤT YÊU CẦU VÀ GIỚI HẠN
══════════════════════════════════════════════════════
{rule_lang}
- "gioi_han": Chỉ lấy phần số. "Không quá 0.5%" → "0.5"; "98.0-102.0%" → "98.0-102.0". Định tính thì để rỗng "".
- ĐỐI VỚI CHỈ TIÊU VI SINH / GIỚI HẠN NHIỄM KHUẨN: Đây là 1 chỉ tiêu duy nhất. Gộp tất cả yêu cầu vi sinh vào "sop_text" dưới dạng danh sách.
- TUYỆT ĐỐI KHÔNG thêm "Dịch:", "(Dịch: ...)" vào kết quả.

TỪ ĐIỂN BẮT BUỘC (Không được dịch sai):
{dictionary_rules}

{training_instructions}

{personal_style_str}

{style_examples_str}

KẾT QUẢ ĐẦU RA: Trả về DUY NHẤT một JSON object.
Mỗi key là Mã ID chỉ tiêu (từ danh sách trên). Value là object chứa CHÍNH XÁC:
- {rule_ten}
- "yeu_cau": Yêu cầu/giới hạn đầy đủ. Nếu không tìm thấy trong tài liệu này, ghi "".
- "gioi_han": Giá trị số giới hạn. Nếu định tính hoặc không có, ghi "".
- "sop_text": Đoạn văn SOP chi tiết từ tài liệu {source_label}. Nếu chỉ tiêu không có trong tài liệu này, ghi "".
{_gemma_json_hint}"""

    return f"{_STATIC_SOP_SYSTEM_PREFIX}{STATIC_PROMPT_BOUNDARY}{dynamic_tail}"


def build_extract_from_source_retry_prompt(source_label: str, retry_subset: dict) -> str:
    missing_keys = list(retry_subset.keys())
    retry_keys_desc = "\n".join([f'  - "{k}": {v}' for k, v in retry_subset.items()])
    retry_example_key = missing_keys[0] if missing_keys else "chi_tieu"
    return f"""CRITICAL INSTRUCTION: Your response MUST be ONLY a valid JSON object starting with '{{'.

You are a pharmaceutical QA/QC expert. Read the attached {source_label} document carefully.

Extract the following test criteria information:
{retry_keys_desc}

For each criterion ID, return a JSON object with:
- "ten": criterion name in Vietnamese
- "yeu_cau": requirement/limit as full text
- "gioi_han": numeric limit only (e.g., "0.5", "99.0-100.5", or "")
- "sop_text": detailed SOP method text extracted from {source_label}. If not found, return "".

OUTPUT: Start immediately with '{{', no markdown, no explanation.
Example:
{{
  "{retry_example_key}": {{
    "ten": "Tên chỉ tiêu",
    "yeu_cau": "Yêu cầu đầy đủ",
    "gioi_han": "",
    "sop_text": "Chi tiết phương pháp..."
  }}
}}"""


def build_extract_other_criteria_prompt(existing_names: list[str], training_instructions: str) -> str:
    dynamic_tail = f"""NHIỆM VỤ: Hãy "nhìn" vào các tài liệu đính kèm và trích xuất TẤT CẢ các chỉ tiêu kiểm nghiệm CÒN LẠI mà KHÔNG NẰM TRONG danh sách sau:
DANH SÁCH ĐÃ BÓC TÁCH (TUYỆT ĐỐI BỎ QUA MỤC NÀY): {', '.join(existing_names)}

QUY TẮC:
- Nếu tài liệu là tiếng nước ngoài, phải dịch chi tiết 100% sang tiếng Việt.
- Định dạng trường "noi_dung" BẮT BUỘC biên tập đầy đủ theo đúng hướng dẫn phong cách và định dạng SOP ở phần trên (dùng \\n để xuống dòng).

{training_instructions}

- Kết quả trả về là JSON Array chứa tối đa 15 object: [ {{"ten_chi_tieu": "...", "noi_dung": "..."}} ]
- Nếu không còn chỉ tiêu nào khác, trả về mảng rỗng: []"""

    return f"{_STATIC_SOP_SYSTEM_PREFIX}{STATIC_PROMPT_BOUNDARY}{dynamic_tail}"


def build_tcnl_scan_prompt(
    source_label: str,
    bilingual: bool,
    model: str,
    monograph_name: str | None = None,
) -> str:
    if bilingual:
        lang_mode_directive = ""
        rule_1 = """1. ĐỊNH DẠNG SONG NGỮ VIỆT - ANH BẮT BUỘC: 
       - TÊN CHỈ TIÊU (ten_chi_tieu): Phải trình bày dưới dạng song ngữ "Tiếng Việt / Tiếng Anh" (Ví dụ: "Định lượng / Assay", "Tính chất / Appearance", "Tro sulfat / Sulfated ash", "Kim loại nặng / Heavy metals", "Mất khối lượng do làm khô / Loss on drying", "Giới hạn acid - kiềm / Acidity or alkalinity").
       - GIỚI HẠN/YÊU CẦU (gioi_han): Phải trình bày dưới dạng song ngữ "Tiếng Việt / Tiếng Anh" (Ví dụ: "Không quá 0,1% / Not more than 0.1%", "Đạt yêu cầu / Passes test", "Bột kết tinh trắng hoặc tinh thể không màu / White crystalline powder or colorless crystals")."""
        json_example_bilingual = (
            '    [\n'
            '      {"ten_chi_tieu": "Tính chất / Appearance", "gioi_han": "Bột kết tinh trắng / White crystalline powder"},\n'
            '      {"ten_chi_tieu": "Định tính / Identification", "gioi_han": "Nhóm I: Phép thử A, D. Nhóm II: Phép thử B, C, D.\\n- A: Phổ hồng ngoại phù hợp chất chuẩn / Infrared absorption matches CRS\\n- B: Đáp ứng phép thử TLC / Complies with TLC test"},\n'
            '      {"ten_chi_tieu": "Định lượng / Assay", "gioi_han": "99,0% đến 100,5% (khan) / 99.0-100.5% (dried)"},\n'
            '      ...\n'
            '    ]'
        )
    else:
        lang_mode_directive = _ANTI_BILINGUAL_HEADER
        rule_1 = """1. DỊCH CHUẨN XÁC SANG TIẾNG VIỆT: 
       - Dịch 100% sang Tiếng Việt chuẩn dược lý (ví dụ: "Appearance" -> "Tính chất", "Assay" -> "Định lượng", "Loss on drying" -> "Mất khối lượng do làm khô", "Sulfated ash" -> "Tro sulfat", "Acidity or alkalinity" -> "Giới hạn acid - kiềm")."""
        json_example_bilingual = (
            '    [\n'
            '      {"ten_chi_tieu": "Tính chất", "gioi_han": "Bột kết tinh trắng hoặc tinh thể không màu"},\n'
            '      {"ten_chi_tieu": "Định tính", "gioi_han": "Nhóm I: Phép thử A, D. Nhóm II: Phép thử B, C, D.\\n- A: Phổ hấp thụ hồng ngoại phù hợp với chất chuẩn\\n- B: Đáp ứng phép thử sắc ký lớp mỏng (TLC)"},\n'
            '      {"ten_chi_tieu": "Định lượng", "gioi_han": "99,0% đến 100,5% (tính trên chế phẩm khan)"},\n'
            '      ...\n'
            '    ]'
        )

    is_coa = source_label.upper() in ("COA", "COA/MOA", "MOA")
    is_pharmacopoeia = any(kw in source_label for kw in ("Dược điển", "Pharmacopoeia", "BP", "EP", "USP", "JP", "CP", "DĐVN"))

    if is_coa:
        source_specific_rules = """
    ══════════════════════════════════════════════════════
    QUY TẮC ĐẶC THÙ CHO TÀI LIỆU COA / MOA
    ══════════════════════════════════════════════════════
    COA thường có 3 cột: TEST ITEMS | SPECIFICATIONS | RESULT OF ANALYSIS
    (Hoặc 2 cột: TEST ITEMS | SPECIFICATIONS nếu không có cột kết quả)

    BƯỚC BẮT BUỘC — NHẬN DIỆN CỘT TRƯỚC KHI ĐỌC:
    1. Xác định đâu là cột TÊN CHỈ TIÊU (Test items): liệt kê tên các phép thử.
    2. Xác định đâu là cột TIÊU CHUẨN CHẤP NHẬN (Specifications): chứa giới hạn số/mô tả.
    3. Xác định đâu là cột KẾT QUẢ (Result): chứa "Pass", "Fail", con số đo được.

    QUY TẮC LẤY DỮ LIỆU:
    - "ten_chi_tieu" → lấy từ cột TÊN CHỈ TIÊU, dịch sang tên dược lý chuẩn.
    - "gioi_han" → lấy từ cột TIÊU CHUẨN CHẤP NHẬN (SPECIFICATIONS), không phải cột RESULT.
    - Nếu cột SPECIFICATIONS có nội dung → đó là giới hạn cần lấy, dù cột RESULT chỉ ghi "Pass".
    - Nếu COA không có cột SPECIFICATIONS riêng và chỉ ghi kết quả → gioi_han = "Đạt / Pass".

    VÍ DỤ CHUẨN (COA 3 cột):
    TEST ITEMS | SPECIFICATIONS                               | RESULT
    Assay      | Not less than 98.0% and not more than 100.5% | Pass
    Water      | Not more than 1.0%                           | Pass
    Lead       | Not more than 1 mg/kg                        | Pass

    → {"ten_chi_tieu": "Định lượng / Assay",       "gioi_han": "Không ít hơn 98,0% và không quá 100,5% / Not less than 98.0% and not more than 100.5%"}
    → {"ten_chi_tieu": "Hàm lượng nước / Water",   "gioi_han": "Không quá 1,0% / Not more than 1.0%"}
    → {"ten_chi_tieu": "Chì / Lead",               "gioi_han": "Không quá 1 mg/kg / Not more than 1 mg/kg"}
    """
    elif is_pharmacopoeia:
        source_specific_rules = """
    ══════════════════════════════════════════════════════
    QUY TẮC ĐẶC THÙ CHO DƯỢC ĐIỂN (BP / EP / USP / DĐVN)
    ══════════════════════════════════════════════════════
    Dược điển có cấu trúc: [Tên chuyên luận] → [Content/Definition] → [Characters] → [Identification] → [Tests] → [Assay]

    ══════════════════════════════════════════════════════
    QUY TẮC BẮT BUỘC ĐỌC ĐỊNH LƯỢNG (ASSAY & PROCEDURES):
    ══════════════════════════════════════════════════════
    1. Giới hạn ĐỊNH LƯỢNG của HOẠT CHẤT CHÍNH (Assay / Content of [Active Substance]):
       - Trong USP/BP/EP, phần "DEFINITION" (hoặc "Content") ở đầu bài luôn nêu hàm lượng chuẩn (VD: "Potassium Sorbate contains NLT 98.0% and NMT 102.0% of potassium sorbate (C6H7KO2), calculated on the dried basis").
       - Trong mục "ASSAY", nếu có "Procedure 1: Content of [Tên chất]" (VD: "Procedure 1: Content of Potassium Sorbate" kèm Acceptance criteria: "98.0%–102.0% on the dried basis"), đây chính là phép thử ĐỊNH LƯỢNG HOẠT CHẤT CHÍNH.
       - PHẢI trích xuất thành chỉ tiêu "Định lượng / Assay" (hoặc "Định lượng") với giới hạn lấy từ DEFINITION hoặc Acceptance criteria của Procedure 1 (VD: "98,0% đến 102,0% (tính trên chế phẩm đã làm khô) / 98.0% to 102.0% on the dried basis").
    
    2. Các phép thử ĐỊNH LƯỢNG THÀNH PHẦN / ION PHỤ (Procedure 2, Procedure 3...):
       - Nếu có "Procedure 2: Content of Potassium" (hoặc Content of [Kim loại/Ion]), đây là phép thử định lượng ion/thành phần độc lập.
       - PHẢI trích xuất thành CHỈ TIÊU RIÊNG BIỆT: "Hàm lượng [Ion] / Content of [Ion]" (VD: "Hàm lượng Kali / Content of Potassium" với giới hạn "24,5% đến 27,6% (tính trên chế phẩm đã làm khô) / 24.5%–27.6% on the dried basis").

    QUY TẮC BẮT BUỘC CHO ĐỊNH TÍNH (IDENTIFICATION):
    - BẮT BUỘC GỘP TOÀN BỘ PHẦN ĐỊNH TÍNH (bao gồm Quy định nhóm định tính: First identification / Second identification và tất cả các phép thử con A, B, C, D...) THÀNH DUY NHẤT 1 CHỈ TIÊU: "Định tính / Identification" (hoặc "Định tính").
    - TUYỆT ĐỐI KHÔNG tách thành nhiều dòng chỉ tiêu Định tính A, B, C, D riêng lẻ hay dòng Quy định nhóm riêng lẻ.
    - Cấu trúc "gioi_han" của chỉ tiêu Định tính duy nhất này:
      + Đặt quy định nhóm thử ở đầu (nếu có, VD: "Nhóm I: Phép thử A, D. Nhóm II: Phép thử B, C, D.")
      + Liệt kê cụ thể từng phép thử A, B, C, D bên dưới:
        - A: Phổ hấp thụ hồng ngoại phù hợp với chất chuẩn CRS / Infrared absorption matches CRS
        - B: Đáp ứng phép thử định tính các phenothiazin bằng sắc ký lớp mỏng (TLC) / Complies with TLC test
        - C: Dung dịch tạo tủa rồi tan nhanh tạo dung dịch màu đỏ / Precipitate dissolves to give red solution
        - D: Cho phản ứng (a) của clorid / Gives reaction (a) of chlorides
      (Nếu có phép thử dạng tham chiếu "D. Water (see Tests)", ghi "- D: Đáp ứng phép thử Hàm lượng nước (xem mục nước)").

    CẤU TRÚC TRÍCH XUẤT TỪNG MỤC:
    - "CHARACTERS" hoặc "Appearance" → chỉ tiêu "Tính chất / Appearance"
    - "Solubility" → chỉ tiêu "Độ tan / Solubility"
    - "IDENTIFICATION" → DUY NHẤT 1 CHỈ TIÊU "Định tính / Identification" gộp toàn bộ nhóm thử và A, B, C, D
    - Mỗi tiểu mục trong "TESTS" → một chỉ tiêu riêng, lấy giới hạn ("Maximum X", "Not more than X"...)
    - Giới hạn nằm ngay đầu mục (dòng đầu tiên sau tên test), dạng: "Maximum 20 µS·cm⁻¹", "Not more than 0.2 per cent"
    """ + _USP_REVISION_RULES
    else:
        source_specific_rules = """
    ══════════════════════════════════════════════════════
    QUY TẮC CHUNG CHO TCCS VÀ TÀI LIỆU KHÁC
    ══════════════════════════════════════════════════════
    - Đọc từng dòng/hàng trong bảng chỉ tiêu theo nguyên tắc NEO HÀNG.
    - "ten_chi_tieu" và "gioi_han" phải cùng thuộc một chỉ tiêu, không được trộn lẫn giữa các hàng.
    - "gioi_han" là tiêu chuẩn chấp nhận (con số, mô tả), không phải kết quả "Pass/Fail".
    """

    _gemma_scan_hint = ""
    if "gemma" in model.lower():
        _gemma_scan_hint = """
QUAN TRONG - OUTPUT FORMAT CHO GEMMA:
Bat dau output NGAY BANG dau '[' (khong co giai thich hay markdown truoc do).
Chi xuat JSON Array thuan tuy. Khong dung ```json``` hay bat ky markdown nao.
Vi du output:
[
  {"ten_chi_tieu": "Tinh chat / Appearance", "gioi_han": "Bot trang / White powder"},
  {"ten_chi_tieu": "Dinh luong / Assay", "gioi_han": "99.0-101.0%"}
]"""

    monograph_filter = ""
    if monograph_name:
        monograph_filter = f"""
    ══════════════════════════════════════════════════════
    CHỈ QUÉT CHUYÊN LUẬN ĐÍCH: {monograph_name}
    ══════════════════════════════════════════════════════
    - Tài liệu có thể chứa nhiều chuyên luận liên tiếp hoặc ghép chung (ví dụ: chuyên luận "Potassium sorbate" và chuyên luận "Sodium benzoate" trong cùng một file).
    - Bạn TUYỆT ĐỐI CHỈ ĐƯỢC quét và trích xuất các chỉ tiêu thuộc về chuyên luận đích: **{monograph_name}** (hoặc chuyên luận có tên tương đương).
    - Hãy BỎ QUA HOÀN TOÀN tất cả các chỉ tiêu thuộc chuyên luận khác. Tuyệt đối không được gộp, trộn hay trích xuất bất kỳ chỉ tiêu nào của các chuyên luận không liên quan.
    """

    dynamic_tail = f"""{lang_mode_directive}
Đây là tài liệu thuộc loại: **{source_label}**.

NHIỆM VỤ: Liệt kê TẤT CẢ các chỉ tiêu kiểm nghiệm có trong tài liệu, kèm theo giới hạn/yêu cầu tương ứng.
{monograph_filter}
{source_specific_rules}
══════════════════════════════════════════════════════
BƯỚC 2: QUY TẮC TRÍCH XUẤT BẮT BUỘC
══════════════════════════════════════════════════════
{rule_1}
2. GHI ĐẦY ĐỦ YÊU CẦU/GIỚI HẠN: Mỗi chỉ tiêu phải ghi rõ giới hạn/yêu cầu cụ thể (con số, mô tả trạng thái, khoảng giới hạn). PHẢI giữ nguyên các điều kiện đi kèm cực kỳ quan trọng (ví dụ: "tính trên chế phẩm khan", "tính trên chế phẩm đã làm khô", "tính trên chế phẩm khan và không chứa dung môi", "theo chế phẩm đã làm khô"). TUYỆT ĐỐI không được lược bỏ những cụm từ điều kiện này.
3. KHÔNG bóc tách phương pháp/cách làm ở bước này — chỉ lấy TÊN CHỈ TIÊU + GIỚI HẠN/YÊU CẦU.
4. TUYỆT ĐỐI KHÔNG BỎ SÓT: Quét toàn bộ tài liệu từ đầu đến cuối để nhặt hết tất cả các chỉ tiêu kiểm nghiệm.
   - Đặc biệt lưu ý các chỉ tiêu dưới mục "Tests" (hoặc "Phép thử") như: Barium (Bari), Iron (Sắt), Aluminium (Nhôm), Zinc (Kẽm), Lead (Chì), Arsenic (Asen), Heavy metals (Kim loại nặng), Ammonium (Amoni), Chlorides (Clorid), Sulfates (Sulfat), Nitrites, Phosphates, Fluorides...
   - BẮT BUỘC GỘP TOÀN BỘ phần Định tính (bao gồm Quy định nhóm định tính I/II và tất cả các phép thử con A, B, C, D...) thành DUY NHẤT 1 chỉ tiêu ("Định tính / Identification" hoặc "Định tính"), liệt kê chi tiết A, B, C, D bên trong trường "gioi_han" — TUYỆT ĐỐI KHÔNG tách thành các dòng độc lập.
   - Tách riêng biệt từng ion nếu chúng là các phép thử khác nhau (ví dụ: tách riêng "Giới hạn Bromide" và "Giới hạn Iodide").
   - ĐỐI VỚI CHỈ TIÊU VI SINH / GIỚI HẠN NHIỄM KHUẨN (Microbial Limits / Microbiological purity): Đây là 1 chỉ tiêu duy nhất. TUYỆT ĐỐI KHÔNG ĐƯỢC tách thành nhiều chỉ tiêu nhỏ (như không được tách riêng 'Tổng số vi khuẩn hiếu khí', 'Tổng số nấm men nấm mốc', hay 'Vi khuẩn sinh bào tử' thành các chỉ tiêu riêng). Phải gộp chung tất cả các yêu cầu giới hạn vi sinh đó vào làm một chỉ tiêu duy nhất tên là 'Giới hạn nhiễm khuẩn / Microbial limits' (hoặc 'Giới hạn vi sinh / Microbiological purity'), với cột giới hạn chứa toàn bộ các yêu cầu vi sinh đó dưới dạng danh sách xuống dòng.
5. TUYỆT ĐỐI KHÔNG thêm từ "Dịch:", "(Dịch: ...)" hay bất kỳ chú thích dịch thuật nào khác vào nội dung kết quả. Hãy dịch tự nhiên và trả về trực tiếp.

KET QUA: Tra ve DUY NHAT mot JSON Array:
{json_example_bilingual}
Neu tai lieu khong co chi tieu nao, tra ve mang rong: []
{_gemma_scan_hint}"""

    return f"{_STATIC_TCNL_SCAN_PREFIX}{STATIC_PROMPT_BOUNDARY}{dynamic_tail}"


def build_tcnl_scan_audit_prompt(
    source_label: str,
    scanned_names_preview: list[str],
    bilingual: bool,
) -> str:
    return f"""Bạn là Chuyên gia Kiểm toán QC Dược phẩm (Senior QC/QA Auditor).
NHIỆM VỤ: So sánh kỹ lưỡng từng hàng/từng trang trong tài liệu {source_label} với danh sách {len(scanned_names_preview)} chỉ tiêu đã bóc tách được dưới đây để TÌM VÀ TRÍCH XUẤT CÁC CHỈ TIÊU BỊ BỎ SÓT.

DANH SÁCH CHỈ TIÊU ĐÃ BÓC TÁCH HIỆN TẠI:
{json.dumps(scanned_names_preview, ensure_ascii=False, indent=2)}

QUY TẮC KIỂM TOÁN:
1. Đọc lại toàn bộ bảng kiểm nghiệm trong tài liệu {source_label}.
2. Tìm kiếm các phép thử, chỉ tiêu riêng lẻ, dung môi tồn dư, tạp chất cụ thể, nitrosamine, cắn nung, kim loại... có trong tài liệu nhưng CHƯA CÓ trong danh sách trên.
3. Nếu phát hiện chỉ tiêu BỊ BỎ SÓT: trích xuất {{"ten_chi_tieu": "...", "gioi_han": "..."}} ({'Song ngữ Việt / Anh' if bilingual else 'Tiếng Việt chuẩn Dược điển'}).
4. Nếu KHÔNG bỏ sót chỉ tiêu nào, trả về danh sách rỗng: []

KẾT QUẢ: Trả về DUY NHẤT một JSON Array chứa các chỉ tiêu BỔ SUNG:
[
  {{"ten_chi_tieu": "Tên chỉ tiêu bị sót", "gioi_han": "Giới hạn tương ứng"}}
]
"""


def build_reconciliation_prompt(bilingual: bool) -> str:
    lang_inst = (
        "Trình bày tên chỉ tiêu và đánh giá dưới dạng Song ngữ Việt - Anh (VD: 'Nhiệt độ nóng chảy / Melting point', 'Định lượng / Assay', 'Định tính / Identification')."
        if bilingual
        else "Trình bày tên chỉ tiêu 100% bằng Tiếng Việt chuẩn Dược điển (VD: 'Nhiệt độ nóng chảy', 'Định lượng', 'Định tính')."
    )
    dynamic_tail = f"""CHỈ THỊ NGÔN NGỮ ĐẦU RA:
{lang_inst}

Định dạng xuất: JSON Array các Object:
[
  {{
    "ten_chi_tieu": "Tên chỉ tiêu chuẩn hóa ({lang_inst})",
    "gia_tri_theo_nguon": {{
      "Dược điển": "Giới hạn gốc từ Dược điển (nếu có, nếu không ghi rỗng '')",
      "COA": "Giới hạn gốc từ COA (nếu có, nếu không ghi rỗng '')"
    }},
    "danh_gia": "🟢 Tương đương / 🟡 COA nghiêm ngặt hơn / 🔴 COA nới lỏng hơn / 🔵 Chỉ có Dược điển / 🟣 Chỉ có COA / 🔍 Khác biệt mô tả",
    "khuyen_nghi": "Câu khuyến nghị chuyên môn ngắn gọn, súc tích cho Dược sĩ QC",
    "gioi_han_chot": "Mức giới hạn tối ưu được chọn (Ưu tiên mức nghiêm ngặt hơn hoặc mức Dược điển)",
    "status_code": "equivalent | coa_stricter | coa_looser | dd_only | coa_only | diff_text"
  }}
]"""

    return f"{_STATIC_RECONCILIATION_PREFIX}{STATIC_PROMPT_BOUNDARY}{dynamic_tail}"


def build_reconciliation_user_prompt(sources_json_str: str) -> str:
    return f"""Dưới đây là dữ liệu thô bóc tách từ các nguồn:
{sources_json_str}

Hãy hợp nhất và đối chiếu ma trận ngữ nghĩa thành JSON Array theo đúng quy tắc chuyên môn. TUYỆT ĐỐI KHÔNG BỎ SÓT BẤT KỲ CHỈ TIÊU NÀO TỪ CÁC NGUỒN."""


def build_tcnl_generate_methods_prompt(
    criteria_desc: str,
    training_instructions: str,
    bilingual: bool,
    model: str,
    batch_criteria: list[dict],
) -> str:
    if bilingual:
        lang_mode_directive = (
            "CHỈ THỊ NGÔN NGỮ ĐẦU RA (SONG NGỮ VIỆT - ANH BẮT BUỘC):\n"
            "- Trình bày song ngữ Việt - Anh: từng bước tiến hành, điều kiện thiết bị, công thức tính toán đều phải có dòng Tiếng Việt kèm bản dịch Tiếng Anh phân cách bởi dấu gạch chéo `/` "
            "(Ví dụ: `[Câu tiếng Việt] / [English Translation]`). Sử dụng thuật ngữ chuyên ngành Dược. Dùng dấu xuống dòng (\\n) để phân tách rõ các mục."
        )
        rule_sources = (
            "2. ĐỊNH DẠNG SONG NGỮ VIỆT - ANH BẮT BUỘC CHO PHƯƠNG PHÁP: Mọi mô tả, điều kiện thiết bị, cách làm, cách pha dung dịch, và công thức tính toán... "
            "PHẢI được trình bày dưới dạng song ngữ Việt - Anh theo định dạng `[Tiếng Việt] / [English]` "
            "(Ví dụ: `Cột: C18 / Column: C18...`, `Tốc độ dòng: 1,5 ml/phút / Flow rate: 1.5 mL/min`, `Hòa tan trong 50 ml methanol / Dissolve in 50 mL of methanol`). "
            "Nếu tài liệu gốc là tiếng Anh, hãy dịch từng câu sang tiếng Việt rồi viết theo cấu trúc `[Câu tiếng Việt] / [Original English]`. "
            "Tuyệt đối không được giữ nguyên tiếng Anh không dịch, cũng không được chỉ viết tiếng Việt. Giữ nguyên công thức hóa học và hệ số K."
        )
        rule_detail = (
            "3. YÊU CẦU ĐỘ CHI TIẾT CỰC KỲ CAO VÀ RÕ RÀNG:\n"
            "Bạn PHẢI trích xuất toàn bộ quy trình chi tiết từng bước (step-by-step instructions), thông số thiết bị (cột sắc ký, detector, tốc độ dòng, thể tích tiêm...), "
            "cách cân và pha tất cả các dung dịch thử/chuẩn/đệm, và toàn bộ công thức/hệ số tính toán nếu có trong tài liệu. "
            "Tuyệt đối không tóm tắt, không lược bỏ bất kỳ thông tin kỹ thuật nào, không viết chung chung, và không ghi 'Theo yêu cầu chuyên luận'."
        )
        rule_rule_header = """5. QUY TAC BAN DAU PHUONG PHAP (QUAN TRONG CHO DO CHINH XAC):
        Dong dau tien cua moi phuong phap PHAI neu ro TEN PHUONG PHAP / TEN CHI TIEU bang tieng Viet kem tieng Anh:
          - Chi tieu "Dinh luong / Assay": dong dau = "Phuong phap: Dinh luong bang sac ky long (HPLC) / Method: Assay by Liquid Chromatography (HPLC)" (hoac phuong phap tuong duong)
          - Chi tieu "Dinh tinh B" (pho IR): dong dau = "Phuong phap: Pho hap thu hong ngoai / Method: Infrared absorption spectrophotometry"
          - Chi tieu "Dinh tinh C" (TLC): dong dau = "Phuong phap: Sac ky lop mong / Method: Thin-layer chromatography (TLC)"
          - Chi tieu "Tap chat lien quan / Related substances": dong dau = "Phuong phap: Sac ky long (HPLC) / Method: Liquid chromatography (HPLC)"
          - Chi tieu "Ham luong nuoc / Water": dong dau = "Phuong phap: Chuan do Karl Fischer (2.5.12) / Method: Karl Fischer titration"
          - Chi tieu "Tro sulfat / Sulfated ash": dong dau = "Phuong phap: Tro sulfat (2.4.14) / Method: Sulfated ash (2.4.14)"
        Viec neu ten phuong phap NGAY TU DAU giup nguoi dung nhan biet ngay phuong phap ap dung."""
    else:
        lang_mode_directive = _ANTI_BILINGUAL_HEADER
        rule_sources = (
            "2. DỊCH VÀ TRÌNH BÀY 100% TIẾNG VIỆT BẮT BUỘC CHO PHƯƠNG PHÁP: Mọi mô tả, điều kiện thiết bị, cách làm, cách pha dung dịch, và công thức tính toán... "
            "PHẢI được dịch và trình bày hoàn toàn 100% bằng Tiếng Việt (không chứa bất kỳ từ/câu Tiếng Anh nào ngoại trừ ký hiệu hóa học, công thức toán học và đơn vị đo). "
            "Hãy dịch toàn bộ nội dung tiếng Anh từ tài liệu gốc sang tiếng Việt một cách tự nhiên và chính xác. Giữ nguyên công thức hóa học và hệ số K."
        )
        rule_detail = (
            "3. YÊU CẦU ĐỘ CHI TIẾT CỰC KỲ CAO VÀ RÕ RÀNG:\n"
            "Bạn PHẢI trích xuất toàn bộ quy trình chi tiết từng bước (step-by-step instructions), thông số thiết bị (cột sắc ký, detector, tốc độ dòng, thể tích tiêm...), "
            "cách cân và pha tất cả các dung dịch thử/chuẩn/đệm, và toàn bộ công thức/hệ số tính toán nếu có trong tài liệu. "
            "Tuyệt đối không tóm tắt, không lược bỏ bất kỳ thông tin kỹ thuật nào, không viết chung chung, và không ghi 'Theo yêu cầu chuyên luận'."
        )
        rule_rule_header = """5. QUY TAC BAN DAU PHUONG PHAP (TRINH BAY 100% TIENG VIET):
        Dong dau tien cua moi phuong phap PHAI neu ro TEN PHUONG PHAP HOAN TOAN BANG TIENG VIET (TUYET DOI KHONG KEM TIENG ANH, KHONG DUNG DAU '/ Method:' HAY '/ Requirement:'):
          - Chi tieu "Dinh luong": dong dau = "Phuong phap: Dinh luong bang sac ky long (HPLC)" (hoac phuong phap tuong duong)
          - Chi tieu "Dinh tinh": dong dau = "Phuong phap: Cac phep thu dinh tinh"
          - Chi tieu "Tap chat lien quan": dong dau = "Phuong phap: Sac ky long (HPLC)"
          - Chi tieu "Ham luong nuoc": dong dau = "Phuong phap: Chuan do Karl Fischer (2.5.12)"
          - Chi tieu "Tro sulfat": dong dau = "Phuong phap: Tro sulfat (2.4.14)"
          - Chi tieu "Cam quan": dong dau = "Phuong phap: Cam quan"
          - Chi tieu "Do tan": dong dau = "Phuong phap: Do tan"
        Tuyet doi khong viet song ngu, chi su dung duy nhat Tieng Viet."""

    _gemma_methods_hint = ""
    if "gemma" in model.lower():
        ex_key = batch_criteria[0]["ten"] if batch_criteria else "chi_tieu"
        _gemma_methods_hint = f"""
QUAN TRỌNG - OUTPUT FORMAT:
Bat dau NGAY BANG dau '{{' (khong markdown, khong giai thich).
Vi du:
{{
  "{ex_key}": "Yeu cau/Gioi han: ...\\nCach tien hanh: ..."
}}
Chi xuat JSON object thuan tuy."""

    dynamic_tail = f"""{lang_mode_directive}

NHIEM VU: Sinh PHUONG PHAP KIEM NGHIEM chi tiet cho DUNG cac chi tieu sau:
{criteria_desc}

QUY TAC:
1. Voi moi chi tieu, tim cach lam/phuong phap thu trong tai lieu dinh kem va bien tap thanh 1 doan van SOP (dung \\n de xuong dong) theo dung phong cach va dinh dang SOP o phan tren.

{rule_sources}

{rule_detail}

4. BAT BUỘC TRICH XUAT NOI DUNG PHUONG PHAP: Neu trong tai lieu co mo ta cach tien hanh/chuan bi dung dich/do dac cho chi tieu, ban PHAI boc tach chi tiet toan bo cach lam. Tuyet doi khong luoi bieng ghi "Theo yeu cau chuyen luan" neu thuc su tai lieu co noi dung huong dan cach lam. Chi ghi "Theo yeu cau chuyen luan" khi va chi khi tai lieu hoan toan khong co huong dan nao cho chi tieu do.

{rule_rule_header}

{training_instructions}

KET QUA: Tra ve DUY NHAT mot JSON object.
Moi key la TEN chi tieu (chinh xac nhu danh sach tren), value la doan van SOP.
{_gemma_methods_hint}"""

    return f"{_STATIC_SOP_SYSTEM_PREFIX}{STATIC_PROMPT_BOUNDARY}{dynamic_tail}"


def build_tcnl_generate_methods_retry_prompt(retry_batch: list[dict], bilingual: bool) -> str:
    retry_crit_desc = "\n".join(
        [f'  - "{c["ten"]}": limit={c["gioi_han"]}' for c in retry_batch]
    )
    ex_k = retry_batch[0]["ten"] if retry_batch else "chi_tieu"
    if bilingual:
        lang_instruction = (
            "BẮT BUỘC TRÌNH BÀY SONG NGỮ VIỆT - ANH: Mọi mô tả, câu viết, cách tiến hành, cách chuẩn bị dung dịch phải ở dạng "
            "`[Tiếng Việt] / [Tiếng Anh]` phân cách bởi dấu gạch chéo `/`. Ví dụ: `Cân 1,0 g mẫu / Weigh 1.0 g of sample.`"
        )
    else:
        lang_instruction = (
            "BẮT BUỘC DỊCH VÀ TRÌNH BÀY 100% TIẾNG VIỆT: Mọi mô tả, cách tiến hành, cách pha dung dịch phải dịch hoàn toàn "
            "sang Tiếng Việt thuần túy, không chứa câu tiếng Anh (trừ ký hiệu hóa học, công thức toán học và đơn vị đo)."
        )

    return f"""CRITICAL: Respond with ONLY a valid JSON object starting with '{{'.

Bạn là Chuyên gia QA/QC Dược phẩm. Hãy đọc kỹ tài liệu đính kèm để trích xuất quy trình kiểm nghiệm.

Sinh quy trình SOP chi tiết cho các chỉ tiêu sau:
{retry_crit_desc}

Với mỗi chỉ tiêu (dùng đúng tên làm key), cung cấp toàn bộ quy trình kiểm nghiệm chi tiết.
Yêu cầu bao gồm: cách chuẩn bị dung dịch thử/dung dịch chuẩn/đệm, thông số thiết bị, các bước tiến hành chi tiết từng bước, và công thức/hệ số tính toán nếu có.

{_USP_REVISION_RULES}

QUY TẮC NGÔN NGỮ QUAN TRỌNG:
{lang_instruction}

OUTPUT MUST start immediately with '{{', no markdown, no explanation:
{{
  "{ex_k}": "Quy trinh..."
}}"""


def build_extract_monograph_name_prompt() -> str:
    return """Read the attached pharmacopoeia document. What is the monograph title (the active ingredient/substance name at the top)?
    Reply with ONLY the monograph name, nothing else. Examples: "Maltitol", "Potassium sorbate", "Pyridoxine Hydrochloride".
    If not found, reply with empty string.
    """
