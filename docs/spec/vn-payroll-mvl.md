# Spec: Tính lương MVL (Miyano Việt Nam) — NET gross-up theo chấm công

> Status: **APPROVED (SPECIFY)** — 2026-07-24. Nguồn công thức: `docs/Cong_thuc_tinh_luong_MVL.md`
> (trích nguyên trạng từ `3. MVL_Bang luong 06.2026_Lan final.xlsx`). Nối tiếp bộ chấm công VN đã ship.

## Objective

Sinh Salary Slip đúng công thức lương Miyano: trả **NET** (công ty gross-up nộp thay thuế TNCN + BH
phần NLĐ), số ngày công lấy từ hệ thống chấm công đã xây. Cấu hình chuẩn **đóng gói vào app** (tự có
khi cài), **sửa được trên giao diện**. Số liệu riêng từng nhân viên nhập trên UI.

**Kết nối chấm công (thành quả các phần trước):**
- `H7` (công chuẩn tháng) = `total_working_days` của Salary Slip (suy từ Holiday List: T6/2026 = 22, khớp `$H$7=22`).
- `H` (công thực tế) = `payment_days` (đã trừ Không lương, Vắng, ngày ngoài biên chế).

## Locked decisions (2026-07-24)

1. **Engine Python thuần** (`hrms/vn_payroll/mvl.py`) hiện thực Bước 1–9 + biểu thuế + gross-up +
   phân nhánh loại nhân sự. KHÔNG dùng formula component (native chỉ cho int/float/round/ceil/floor).
2. **Cấu hình mỗi NV = custom fields trên Salary Structure Assignment** (native, versioned theo
   `from_date`, Payroll Entry chạy được). Không tạo doctype hồ sơ lương riêng.
3. **Tham số chuẩn = tab "Lương Miyano (VN)" của `Payroll Settings`** (sửa trên UI): giảm trừ, ăn
   trưa, tỷ lệ BH/KPCĐ, biểu thuế, biểu gross-up. Đóng gói bằng `ensure_defaults` (self-heal mỗi
   migrate). Trước 2026-11-04 là Single riêng `MVL Payroll Settings`; patch
   `merge_mvl_payroll_settings` đã gộp vào để payroll chỉ còn MỘT trang cài đặt (HR Manager sửa được).
4. **Payslip NET:** `net_pay = thực lĩnh T = K = I + J`. Q/S/R là **statistical component** (chi phí
   công ty nộp thay, hiện trên slip để kê khai, KHÔNG trừ vào tiền NV nhận). Loại GROSS thì Q+S trừ thật.
5. **Đóng gói:** Salary Components + Salary Structure "MVL Việt Nam" + custom fields + settings mặc
   định qua fixtures/`ensure_defaults`. Sửa được trên UI, re-sync mỗi migrate (không ghi đè giá trị NV).

## Mẫu bảng lương 09/2026 (`docs/Salary_template_clean.xlsx`) — bổ sung 2026-10-30

Mỗi dòng của mẫu là một loại phiếu: dòng 1, 2, 3, 5 = Chính thức; dòng 4 = Thử việc; dòng 6 = Bán thời
gian. Kế hoạch triển khai: `docs/tasks/plan-miyano-payslip-types.md`. Quyết định:

- **D1 — Thuế part time theo cờ "Đăng ký giảm trừ" trên SSA.** Cư trú + có đăng ký (HĐLĐ từ 3 tháng) →
  giảm trừ gia cảnh + quy đổi bậc + lũy tiến như Chính thức (dòng 6). Cư trú không đăng ký → khấu trừ
  10% (O/0,9). Không cư trú → 20% (O/0,8), bỏ qua cờ. Khoán / Chuyên gia không bao giờ giảm trừ.
- **D2 — Hỗ trợ điện thoại, xăng xe:** chịu thuế, mức cố định tháng (không chia theo công), nhập bằng
  **Additional Salary định kỳ**.
- **D3 — KPCĐ** = ROUND(G × `union_fee_rate`, mặc định 2%), chỉ Chính thức, công ty chịu: không trừ net,
  không vào U; hạch toán Nợ 6421 (qua gương chi phí) / Có 3382.
- **D4 — Ăn trưa nằm trong thực lĩnh** (Y = O như mẫu); quỹ canteen ngoài hệ thống.
- **D5 — Thưởng KPI, Thưởng (Lễ/Tết)** nhập theo kỳ bằng Additional Salary hoặc gõ trên phiếu; engine cộng
  **mọi** row của các component HR nhập (`HR_ENTERED_COMPONENTS`) vào K, chịu thuế như nhau.
- **Bảo hiểm (R, S) và KPCĐ chỉ tính cho Chính thức**, kể cả khi SSA thử việc có nhập Lương đóng BHXH.

## Thử việc theo bảng lương 10/2026 (`docs/Bang luong 10 - Copy.xlsx` dòng 17–19) — HR chốt 2026-11-04

- **D6 — Thử việc khấu trừ phẳng, NLĐ tự chịu thuế.** Không quy đổi NET→gross: P = O; Q = ROUND(P × 10%)
  khi P > 5.000.000, ngược lại 0. Thực lĩnh T = K − Q (thuế là khoản trừ thật trên phiếu). Áp cho **mọi**
  thử việc. Tick "Đăng ký giảm trừ" (NLĐ ký cam kết thu nhập dưới mức chịu thuế) → O vẫn trừ giảm trừ
  bản thân + người phụ thuộc như thường, nên thường ra Q = 0.
- Ô T17 của file nhân 10% hai lần (ra 1%) — HR xác nhận nhầm; đúng là S17 = R17, T17 = S17 × 10%.
- ~~Kê khai U giữ công thức chung K + Q + S − J~~ — thay bởi D7 bên dưới (2026-12-02).
- **D7 — Thử việc là mã chính sách GROSS** (`docs/Bang luong 11.xlsx` dòng 19, HR 2026-12-02): cột
  "Loại Hợp đồng (Status)" của bảng lương ghi **GROSS** (mọi loại khác NET); kê khai **U = K − J** (ô Y19 =
  N − J) — thuế đã nằm trong thu nhập nên KHÔNG cộng Q; loại NET giữ U = K + Q + S − J. Thực lĩnh, thuế,
  hạch toán không đổi (D6). Phiếu in ghi "(GROSS)" cạnh loại lương, dòng thuế "khấu trừ vào lương" và ghi
  chú GROSS thay cho câu "công ty nộp thay". Ngưỡng 5tr của D6 giữ nguyên (ô T19 không có IF nhưng dòng
  đó trên ngưỡng nên không mâu thuẫn).
- Hạch toán: gương chi phí không gồm Q (công ty không chịu) → Nợ 6421 = K, Có 3335 = Q, Có 334 = K − Q.
- Ngưỡng/tỷ lệ là `MVLConfig.probation_tax_threshold` / `probation_tax_rate` (5tr / 10%), chưa đưa ra
  Payroll Settings. Tháng chuyển thử việc → chính thức giữa kỳ: từ 2026-12-01 lập 2 phiếu thật
  (hệ số blend đã gỡ) — xem `docs/spec/probation-split-payslips.md`.

Component mới: `Hỗ trợ điện thoại`, `Hỗ trợ xăng xe`, `Thưởng KPI` (Earning, chịu thuế, cộng net, Nợ
6421) và `KPCĐ - Công ty` (Deduction, không trừ net, Có 3382). `Tiền thưởng` giữ tên, hiển thị là
"Thưởng (Lễ/Tết)". Báo cáo `MVL Salary Register` và file Excel theo đúng cột A–Z + tiêu đề "BẢNG LƯƠNG"
+ dòng "Số công làm việc chuẩn" của mẫu.

Khác mẫu có chủ ý: mẫu ghi ăn trưa dòng 1 là 1.000.000 cố định; hệ thống chỉ tính số buổi × đơn giá.

## Data model

### `Payroll Settings` → tab "Lương Miyano (VN)" — tham số chuẩn, sửa trên UI
(gộp từ `MVL Payroll Settings` 2026-11-04, cùng fieldname; KPCĐ `union_fee_rate` = 0.02)
- `personal_deduction` = 15.500.000 (giảm trừ bản thân/tháng)
- `dependent_deduction` = 6.200.000 (mỗi người phụ thuộc/tháng)
- `lunch_rate_per_day` = 35.000
- `insurance_company_rate` = 0.215 · `insurance_employee_rate` = 0.105
- `probation_coefficient` = 0.85 (hệ số lương thử việc)
- `tax_brackets` (child table: threshold, rate, subtract) — 5 bậc lũy tiến
- `grossup_brackets` (child table: threshold, subtract, divisor) — 5 bậc quy đổi NET→gross

### Custom fields trên `Salary Structure Assignment`
- `custom_salary_type` (Select): `Chính thức` | `Thử việc` | `Parttime cư trú` | `Parttime nước ngoài`
  | `Parttime cam kết 08` | `Khoán` | `GROSS`
- `custom_bhxh_salary` (Currency) = G, lương đóng BHXH (trống → không đóng BH)
- `custom_dependents` (Int) = M, số người phụ thuộc
- `custom_register_personal_deduction` (Check) = có đăng ký giảm trừ bản thân (L)
- `custom_lunch_days_override` (Int) = số ngày ăn nếu khác payment_days (trống → = payment_days)
- (`base` của SSA = F, lương ngày công.)

### Salary Components (fixtures)
| Component | Type | Vai trò |
|---|---|---|
| Lương theo công | Earning | I |
| Phụ cấp ăn trưa | Earning | J (miễn thuế) |
| Thuế TNCN (nộp thay) | Deduction, statistical (NET) | Q |
| BHXH - NLĐ (nộp thay) | Deduction, statistical (NET) | S |
| BHXH - Công ty | statistical | R |

## Engine — `hrms/vn_payroll/mvl.py`

Hàm thuần, không đụng DB (nhận input là dict/dataclass), để test theo đúng ví dụ số trong doc:

```
compute_mvl(salary_type, F, E, G, dependents, register_personal_deduction,
            lunch_days, standard_days H7, worked_days H, settings) -> MVLResult
```

Trả `MVLResult(I, J, K, N, O, P, Q, R, S, T, U)`.

**Bước lõi (mục 2 của doc):**
- I = ROUND(F × E / H7 × H, 0) — với `Khoán`: I = F (không nhân công).
- J = lunch_days × 35.000 (loại parttime/khoán/GROSS: J = 0).
- K = I + J
- N = (register ? 15.500.000 : 0) + 6.200.000 × dependents
- O = MAX(K − N − J, 0)
- **P (quy đổi NET→gross)** theo loại:
  - NET fulltime: biểu 5 bậc grossup trên O (Bước 6).
  - Thử việc: P = O (không quy đổi — D6).
  - Parttime cư trú / Khoán: P = ROUND(O / 0.9, 0).
  - Parttime nước ngoài: P = ROUND(O / 0.8, 0).
  - Parttime cam kết 08: P = 0.
- **Q (thuế):**
  - NET fulltime: biểu lũy tiến 5 bậc trên P (Bước 7).
  - Thử việc: Q = ROUND(P × 10%, 0) nếu P > 5.000.000, ngược lại 0 (D6).
  - Parttime cư trú / Khoán: Q = ROUND(P × 10%, 0).
  - Parttime nước ngoài: Q = ROUND(P × 20%, 0).
  - Cam kết 08: Q = 0.
- R = ROUND(G × 21.5%, 0); S = ROUND(G × 10.5%, 0) (G trống → 0).
- T (thực lĩnh) = K (thử việc: K − Q); U (kê khai) = K + Q + S − J (thử việc GROSS: K − J — D7).
- **GROSS** (loại `GROSS`): bỏ gross-up, thuế tính thẳng trên (thu nhập − giảm trừ − BH NLĐ);
  T = GROSS − Q − S. (Ưu tiên thấp — Miyano hiện trả toàn NET.)

**Hệ số E** suy từ `custom_salary_type`: Thử việc → `probation_coefficient` (0.85), còn lại → 1.

## Integration — Salary Slip

`Salary Slip.validate` (doc_event hoặc override): nếu salary structure = "MVL Việt Nam":
1. Đọc SSA custom fields + `base` (F).
2. Lấy H7 = total_working_days, H = payment_days (Frappe đã tính từ Attendance).
3. Gọi `compute_mvl(...)`.
4. Gán amount cho từng component (I, J, Q, S, R).
   - **NET:** `gross_pay = net_pay = K` (= I + J). Q/S/R là statistical → hiện trên slip nhưng KHÔNG
     trừ vào net (đúng: NV nhận đủ K). Thu nhập kê khai U lưu ở custom field, không phải `gross_pay`.
   - **GROSS:** `gross_pay = tổng thu nhập`, Q+S là deduction thật, `net_pay = gross − Q − S = T`.
5. Lưu U (kê khai), R, chi tiết vào custom fields slip để in phiếu lương + kê khai.

Không đụng logic `get_working_days_details` (payment_days) đã có — chỉ tiêu thụ kết quả.

## Testing

- **Engine (bắt buộc, oracle = doc):**
  - Tạ Trường Xuân (chính thức): F=25tr, H=22/22, ăn 21 ngày, 1 phụ thuộc → I=25tr, K=25.735tr,
    O=3.3tr, Q=173.684, R=5.375tr, S=2.625tr, T=25.735tr.
  - Nguyễn Yến Chi (thử việc E=0.85): F=13.5tr, H=11.5/22 → I=5.998.295, T=6.313.295, thuế=0.
  - Parttime cư trú: O=10tr → P=11.111.111, Q=1.111.111.
  - Parttime nước ngoài: O=3tr → P=3.750.000, Q=750.000.
  - Cam kết 08: Q=0. Khoán 30tr NET → P=33.333.333, Q=3.333.333.
  - Biểu thuế/gross-up từng bậc: ca biên (O đúng ngưỡng 9.5tr/27.5tr…, P đúng 10tr/30tr…).
- **Integration:** slip cho 1 NV chính thức → component + net_pay khớp engine; đổi payment_days → I đổi đúng.
- **Fixtures/settings:** `ensure_defaults` tạo đủ component + settings, idempotent; sửa UI không bị migrate ghi đè.
- Chạy qua **harness rollback** (không `run-tests` trên miyano). Kiểm rò rỉ sau mỗi lượt.

## Packaging & deploy

- Custom fields + Salary Components + Salary Structure + tham số MVL mặc định (tab của Payroll Settings): export qua
  `fixtures` (đồng bộ filter trong `hooks.py`) + `ensure_defaults` self-heal (không ghi đè giá trị đã sửa).
- Deploy chuẩn = `bench migrate` (re-sync fixtures = cổng ask-first). Dev cài bằng `reload_doc` + seed.

## Out of scope (đợt này)

- Bảng kê thuế/BHXH nộp cơ quan, hạch toán GL chi tiết (SUMIF theo TK 6421/6411) — doc mục 4, để sau.
- Payroll Entry hàng loạt tự động — build slip đơn trước, hàng loạt sau khi engine chuẩn.
- Quyết toán thuế năm, giảm trừ luỹ kế nhiều kỳ.
- Nhập số liệu 6 NV thật = việc của HR trên UI (spec chỉ dựng hệ thống + test theo doc).
