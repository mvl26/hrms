# Tách 2 phiếu lương thử việc → chính thức — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tháng có `Employee.final_confirmation_date` (D) giữa kỳ thì lập 2 Salary Slip thật: [đầu kỳ, D−1]
Thử việc và [D, cuối kỳ] Chính thức. Mỗi phiếu tính theo SSA của đoạn mình, công chuẩn của cả tháng.

**Architecture:** Một module thuần `hrms/vn_payroll/probation_split.py` trả lời "tháng này của NV có
tách không, các đoạn là gì, cấu hình có đúng không". Mọi điểm chạm đều gọi module này: Payroll Entry,
nút tạo phiếu của Bảng Công Tháng, hook `set_working_days` / `apply_mvl`, cổng `sheet_gate`, Additional
Salary, lỗi gốc ERPNext. Engine `mvl.py` chỉ bị **gỡ** phần blend, không thêm luật.

**Tech Stack:** Frappe/ERPNext v15, HRMS (tự duy trì), Python 3.10+, unittest qua harness rollback.

**Spec:** `docs/spec/probation-split-payslips.md`

## Global Constraints

- Không `bench run-tests` trên `miyano`. Test chạy qua harness rollback (savepoint mỗi test, commit no-op,
  rollback cuối), có kiểm tra rò rỉ.
- Không commit / branch / push. Thay đổi để uncommitted.
- ruff: tab, nháy kép, dòng 110.
- Tên hàm helper **không** bắt đầu bằng `_` khi là method của Document (gotcha `__getattr__`).
  Hàm module thì được.
- Loại lương suy từ cấu trúc: `salary_type_of(structure)`. "Thử việc" / "Chính thức" là tên loại.
- Mọi cơ cấu MVL là Monthly. Kỳ = `get_first_day(start_date)` … `get_last_day(start_date)`.
- Bất biến: NV không có D giữa kỳ → phiếu y hệt trước khi sửa.

## Review Focus

1. NV vào làm **từ D trở đi** (joining ≥ D) → không tách, không lỗi "joining after period". Test ở Task 1.
2. D = đúng ngày đầu kỳ → không tách (đã chính thức cả tháng). Test ở Task 1.
3. Additional Salary định kỳ **không** vào phiếu A, vẫn vào phiếu B. Không định kỳ thì theo
   `payroll_date`. Test ở Task 4.
4. Lưu phiếu A trước, phiếu B chưa có, cổng bảng công đang bật → lưu qua, submit thì chặn. Test ở Task 5.
5. Payroll Entry có cả NV thường lẫn NV tách → NV thường vẫn đúng 1 phiếu, ngày cả kỳ (args không bị
   mutate sai). Test ở Task 3.

---

### Task 1: Module chia đoạn + kiểm cấu hình

**Files:**
- Create: `hrms/vn_payroll/probation_split.py`
- Test: `hrms/vn_payroll/tests/test_probation_split.py`

**Interfaces:**
- Produces:
  - `period_bounds(day) -> tuple[date, date]` — tháng chứa `day`.
  - `assignment_on(employee: str, day) -> frappe._dict | None` — SSA đã submit, `from_date ≤ day` mới
    nhất. Fields: `name, salary_structure, from_date`.
  - `split_date(employee: str, period_start, period_end) -> date | None` — D nếu tách theo spec D1, và
    joining (nếu có) < D.
  - `segments(employee, period_start, period_end) -> list[tuple[date, date]] | None` — `[(ps, D−1), (D, pe)]`
    hoặc None.
  - `validate_split_setup(employee, period_start, period_end) -> None` — ném `frappe.ValidationError` với
    lỗi tiếng Việt theo D2 (3 ca: thiếu SSA chính thức từ D, SSA chính thức bắt đầu sau D, đoạn A không
    phải Thử việc).
  - `slip_segment(doc) -> int | None` — 0 = đoạn A, 1 = đoạn B, None = không phải phiếu đoạn.
  - `before_validate(doc, method=None)` — hook: phiếu phủ qua D → chặn (nêu 2 cặp ngày); phiếu đoạn →
    `validate_split_setup`.
  - `check_official_before_confirmation(doc, method=None)` — hook validate: phiếu loại "Chính thức" có
    `start_date < D` và `D > end_date` → chặn.
  - `missing_assignment_hint(employee, start, end) -> str` — chuỗi hướng dẫn khi có SSA bắt đầu trong
    (start, end]; "" nếu không.

- [x] **Step 1: Test** `test_probation_split.py` với `PerTestRollback, FrappeTestCase`, kỳ 2099-06 (22 ngày
  T2–T6), fixture: NV joining 2099-05-01, SSA Thử việc base 15tr từ 2099-05-01, SSA Chính thức base 20tr từ
  2099-06-16, D = 2099-06-16. Assertions:
  - `segments(emp, 2099-06-01, 2099-06-30) == [(2099-06-01, 2099-06-15), (2099-06-16, 2099-06-30)]`
  - D = 2099-06-01 → `None`; D trống → `None`; D = 2099-07-03 → `None`
  - joining 2099-06-16 (không có SSA Thử việc) → `None`
  - NV Bán thời gian có D giữa kỳ → `None`
  - `validate_split_setup` ném lỗi chứa "16-06-2099" khi chưa có SSA chính thức; chứa cả "16-06-2099" và
    "18-06-2099" khi SSA chính thức từ 18/06; chứa "Thử việc" khi SSA Chính thức từ 2099-06-01 (kiểu blend
    cũ).
  - `missing_assignment_hint(emp_không_D, 2099-06-01, 2099-06-30)` chứa "Confirmation Date" và "16-06-2099".
- [x] **Step 2: Chạy harness** → FAIL (module chưa có).
- [x] **Step 3: Viết `probation_split.py`.** Ngày hiển thị dùng `formatdate`. `split_date` xét:
  `ps < D ≤ pe`, joining trống hoặc < D, và (`type(assignment_on(D−1)) == "Thử việc"` hoặc
  `type(assignment_on(D)) == "Chính thức"`).
- [x] **Step 4: Chạy harness** → PASS.

### Task 2: Công chuẩn cả tháng + ăn trưa + gỡ blend

**Files:**
- Modify: `hrms/vn_payroll/salary_slip_hook.py` (`set_working_days`, `apply_mvl`, `_effective_coefficient`;
  xoá `probation_worked_days`, `paid_work_days_between`; giữ `unpaid_leave_types` / `_day_paid_fraction`
  nếu còn nơi dùng, không thì xoá)
- Modify: `hrms/vn_payroll/mvl.py` (bỏ `MVLInput.probation_worked_days` + blend Bước 1;
  `I = _round(base / standard_days * (e * worked_days))`, giữ đúng thứ tự phép tính để không lệch 1 đồng)
- Modify: `hrms/vn_payroll/tests/test_mvl.py` (xoá 3 test blend), `test_salary_slip_mvl.py` (xoá test blend)
- Modify: `hrms/hooks.py` (Salary Slip: `before_validate` → `probation_split.before_validate`; đầu list
  `validate` → `probation_split.check_official_before_confirmation`)
- Test: `hrms/vn_payroll/tests/test_probation_split.py`

**Interfaces:** Consumes `slip_segment`, `period_bounds` (Task 1).

- [x] **Step 1: Test tích hợp** (`make_slip` tay với ngày đoạn, chấm đủ 22 ngày có checkin):
  - Phiếu A (01–15/06, Thử việc 15tr): `total_working_days == 22`, `payment_days == 11`,
    `Lương theo công == round(15tr / 22 * (0.85 * 11)) == 6_375_000`,
    `custom_lunch_days == 11`, BHXH = 0.
  - Phiếu B (16–30/06, Chính thức 20tr, G 20tr): `total_working_days == 22`, `payment_days == 11`,
    `Lương theo công == 10_000_000`, `BHXH - NLĐ == 2_100_000`, `custom_coefficient == 1.0`.
  - SSA Chính thức có `custom_lunch_days_override = 20` → phiếu B vẫn `custom_lunch_days == 11`.
  - Phiếu tay 01–30/06 → lỗi chứa "01-06-2099" và "16-06-2099".
  - Phiếu Chính thức tháng 05/2099 khi D = 2099-06-16, SSA Chính thức từ 2099-05-01 → lỗi
    (`check_official_before_confirmation`).
- [x] **Step 2: Chạy** → FAIL.
- [x] **Step 3: Sửa code + hooks** theo Files.
- [x] **Step 4: Chạy** test mới + `test_mvl` + `test_salary_slip_mvl` → PASS.

### Task 3: Payroll Entry + nút Bảng Công Tháng tự lập 2 phiếu

**Files:**
- Modify: `hrms/payroll/doctype/payroll_entry/payroll_entry.py:1459` `create_salary_slips_for_employees`:
  mỗi NV `periods = segments(emp, args.start_date, args.end_date)`; có thì `validate_split_setup` rồi insert
  `frappe.get_doc({**args, "doctype": "Salary Slip", "employee": emp, "start_date": s, "end_date": e})`
  cho từng đoạn; không thì như cũ. Không mutate `args` ngày kỳ.
- Modify: `hrms/hr/doctype/monthly_attendance_sheet/monthly_attendance_sheet.py:109` `create_salary_slips`:
  lặp `segments(...) or [(from_date, to_date)]`, mỗi cặp chạy đúng logic tìm/tạo/làm mới hiện tại.
- Test: `hrms/vn_payroll/tests/test_probation_split.py`

- [x] **Step 1: Test** gọi thẳng `create_salary_slips_for_employees([emp_tách, emp_thường], args,
  publish_progress=False)` với Payroll Entry dựng tối thiểu (`payroll_payable_account`, `cost_center`
  như `pe_e2e`). Assert: `emp_tách` có 2 phiếu đúng 2 cặp ngày; `emp_thường` có 1 phiếu 01–30/06.
  Test nút Bảng Công Tháng: gọi `create_salary_slips` 2 lần → lần 1 `created` 2 phiếu của `emp_tách`,
  lần 2 `refreshed` đúng 2 phiếu đó.
- [x] **Step 2: Chạy** → FAIL. **Step 3: Sửa.** **Step 4: Chạy** → PASS.

### Task 4: Additional Salary định kỳ chỉ vào phiếu B

**Files:**
- Modify: `hrms/payroll/doctype/salary_slip/salary_slip.py` `add_additional_salary_components`: nếu
  `slip_segment(self) == 0` thì bỏ các dòng `is_recurring`.
- Test: `hrms/vn_payroll/tests/test_probation_split.py`

- [x] **Step 1: Test:** Additional Salary định kỳ "Hỗ trợ điện thoại" 500k (from 2099-05-01 to 2099-12-31)
  + không định kỳ "Thưởng KPI" 1tr `payroll_date` 2099-06-20 → phiếu A không có cả hai; phiếu B có cả hai.
  Thêm KPI `payroll_date` 2099-06-05 → vào phiếu A.
- [x] **Step 2–4:** FAIL → sửa → PASS.

### Task 5: Cổng bảng công cộng 2 phiếu + lỗi gốc ERPNext

**Files:**
- Modify: `hrms/vn_payroll/sheet_gate.py` `gate`: phiếu đoạn → `require_submitted_sheet`, rồi
  `reconcile_segments(doc)`: tổng `payment_days` của phiếu này + phiếu đoạn khác cùng kỳ (docstatus < 2);
  thiếu phiếu và `doc.docstatus == 1` → chặn "phải lập đủ 2 phiếu"; thiếu khi lưu → bỏ qua; đủ → so với
  "Tổng công" (tách phần so/ném lỗi của `reconcile_with_sheet` thành `assert_matches_sheet(sheet, row, from_slip)`).
- Modify: `hrms/payroll/doctype/salary_slip/salary_slip.py:803` lỗi "Please assign…": tên
  `self.employee_name or self.employee`, nối thêm `missing_assignment_hint(...)`.
- Modify: `hrms/payroll/report/mvl_salary_register/mvl_salary_register.py` `order_by="employee, start_date"`.
- Test: `hrms/vn_payroll/tests/test_probation_split.py`

- [x] **Step 1: Test** (gate bật qua `frappe.conf`, patch `submitted_sheet_for` / `sheet_row_for` trả bảng
  giả "Tổng công" 22): lưu A một mình qua; submit A khi chưa có B → lỗi chứa "2 phiếu"; có B, tổng 22 →
  submit qua; sửa bảng giả 21 → lỗi lệch. Lỗi gốc ERPNext: NV có SSA Chính thức từ 16/06, không D, phiếu
  01–30/06 → lỗi không chứa "None", chứa "Confirmation Date". Báo cáo: 2 dòng A rồi B.
- [x] **Step 2–4:** FAIL → sửa → PASS.

### Task 6: Kiểm chứng toàn cục

- [x] Chạy toàn bộ `hrms/vn_payroll/tests/*`, `hrms/payroll/report/mvl_salary_register/test_*`,
  `test_sheet_gate`, `test_payroll_gate`, `test_flex_shift_payroll_gate`, test Bảng Công Tháng qua harness →
  đỏ chỉ được là các đỏ nền đã biết (lunch 50k, `_Test Company`).
- [x] Bất biến: tính lại (không lưu) mọi Salary Slip trên site bằng code mới vs. số đang lưu → 0 phiếu
  đổi, trừ phiếu nháp của NV có D giữa kỳ (HR-EMP-00001 là Bán thời gian → phải 0).
- [x] ruff check + format trên các file đã sửa.
- [x] Cập nhật `docs/spec/vn-payroll-mvl.md` (dòng blend → trỏ sang spec mới).
