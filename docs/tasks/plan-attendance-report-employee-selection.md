# Chọn / bỏ / sắp xếp nhân viên trên bảng chấm công — kế hoạch

**Goal:** chọn/bỏ/sắp xếp nhân viên trên `Monthly Attendance Report`; Excel, Soát công, Chốt công tháng theo đúng danh sách đó.

**Spec:** `docs/spec/attendance-report-employee-selection.md`

**Architecture:** lọc + sắp xếp ở `get_employees` (nguồn duy nhất của `get_sheet_rows`); bảng chốt lưu tập chọn và khoá theo
thành viên khi có tập chọn; JS chuyển 3 bộ lọc qua report ↔ soát công ↔ bảng chốt.

## Global constraints

- Giá trị `sort_by`: `Họ và tên` (mặc định) · `Tên` · `Mã nhân viên` · `Phòng ban` · `Thứ tự đã chọn` — Python, JS và JSON doctype dùng đúng chuỗi này.
- Không `bench migrate` trên miyano (còn patch `merge_mvl_payroll_settings` chờ ký); test chạy bằng harness rollback.
- Payroll bất biến: không ghi Attendance.

## Review focus

1. Người bị bỏ không bị khoá kỳ bởi bảng có chọn nhân viên (nếu bị khoá thì không bao giờ chốt được họ).
2. Bảng không chọn ai vẫn khoá cả phạm vi (rất nhiều test cũ dựa vào đây).
3. Ẩn đúng người cuối danh sách → Excel không còn người đó.
4. Bộ lọc nhận cả list, chuỗi JSON, chuỗi xuống dòng (route_options, form_dict, trường Small Text).
5. Chọn người ngoài phạm vi công ty/phòng ban → không hiện (không nới phạm vi).

### Task 1: lọc + sắp xếp trong `get_employees`
**Files:** `hrms/hr/report/monthly_attendance_report/monthly_attendance_report.py`, test `test_monthly_attendance_report.py`
**Produces:** `SORT_*` constants, `SORT_OPTIONS`, `employee_list(value) -> list[str]`, `vn_sort_key(text) -> str`, `sort_employees(rows, sort_by, only) -> list`
- [x] Test: only / excluded / cả hai / ngoài phạm vi / 5 kiểu sắp xếp / parse list-JSON-newline
- [x] Code + chạy xanh

### Task 2: Excel theo thứ tự đang hiện + bỏ đoạn bù lỗi
**Files:** `hrms/hr/attendance_xlsx.py`, `monthly_attendance_report.js`, test `test_attendance_xlsx.py`
- [x] Test: `visible_idx` giữ thứ tự client gửi; `[]` = không dòng nào; lọc theo `excluded_employees`
- [x] Code + chạy xanh; JS gửi `rowViewOrder` ∩ dòng đang hiện, 3 bộ lọc mới, chuyển tiếp sang Soát công / Chốt công

### Task 3: bảng chốt lưu tập chọn, khoá theo thành viên
**Files:** `monthly_attendance_sheet.json/.py/.js`, `hrms/hr/period_lock.py`, tests `test_monthly_attendance_sheet.py`, `hrms/hr/tests/test_period_lock.py`
**Produces:** `MonthlyAttendanceSheet.has_employee_selection()`, `.selection_filters()`, `sheets_with_employee_selection(names) -> set`, `get_or_create_sheet(..., only_employees, excluded_employees, sort_by)`
- [x] Test: populate theo tập chọn; khoá chỉ thành viên; bảng không chọn vẫn khoá phạm vi; 2 bảng chọn cùng phạm vi không trùng người OK / trùng → lỗi; get_or_create mở đúng bảng / cập nhật nháp
- [x] Code + chạy xanh

### Task 4: trang Soát công
**Files:** `hrms/hr/page/attendance_review/attendance_review.js`, test `hrms/hr/tests/test_attendance_review.py`
- [x] Test: `build_review_grid` theo tập chọn
- [x] 3 ô lọc + route_options vào/ra

### Task 5: xác minh
- [x] Harness 28 module (555 test, gồm 7 test thêm sau review), NO_LEAK: 6 đỏ không liên quan — 4 `test_salary_slip_mvl` (tiền ăn 50k vs 35k, có sẵn), 2 `test_attendance_exempt` (mốc 01/11/2026 rơi Chủ nhật)
- [x] ruff + prettier (pre-commit xanh); `node --check` 3 file JS; chạy báo cáo đọc-thôi trên dữ liệu thật
- [ ] Kiểm trên trình duyệt (chưa làm — 7 Chrome đang kết nối, cần người dùng chọn)
