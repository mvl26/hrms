# Copyright (c) 2026, Miyano Việt Nam.
"""Tiện ích dùng chung cho test của lớp bản địa hoá VN (Miyano)."""

import frappe
from frappe.utils import flt, getdate


def working_days_details(employee, start, end):
	"""Ba con số lương mà lớp chấm công được phép ảnh hưởng: `payment_days` / `absent_days` / LWP.

	Đo THẲNG qua `SalarySlip.get_working_days_details` chứ không dựng cấu trúc lương:
	`make_employee_salary_slip` của upstream hardcode `company_list=["_Test Company"]` và dựng tài
	khoản theo tên tiếng Anh ("Indirect Expenses - <abbr>"), nên trên site thật của Miyano — chỉ có
	công ty `Miyano` với hệ thống tài khoản TIẾNG VIỆT — nó vỡ ở `"Indirect Expenses - " + None`.
	Cổng bất biến lương vì thế không chạy được ở đúng nơi cần nó nhất.

	`get_working_days_details` là chính hàm payroll dùng để ra ba con số đó, nên đo ở đây vừa đúng
	cái cần chứng minh vừa chạy được trên mọi site.
	"""
	slip = frappe.new_doc("Salary Slip")
	slip.employee = employee
	# công ty của CHÍNH nhân viên, không phải mặc định của site: trên `test_site` của CI có nhiều
	# công ty (`_Test Company`, `_Test Company 1`, …) nên lấy mặc định dễ lệch khỏi công ty đang
	# giữ ngày nghỉ / lịch làm việc của người này.
	slip.company = frappe.db.get_value("Employee", employee, "company") or default_company()
	slip.start_date = getdate(start)
	slip.end_date = getdate(end)
	slip.get_working_days_details()
	return frappe._dict(
		total=flt(slip.total_working_days),
		payment_days=flt(slip.payment_days),
		absent_days=flt(slip.absent_days),
		lwp=flt(slip.leave_without_pay),
	)


def default_company() -> str:
	"""Công ty để dựng dữ liệu test — KHÔNG hardcode tên.

	Hardcode ``company="Miyano"`` làm test chỉ chạy được trên site miyano; trên ``test_site``
	của CI (chỉ có ``_Test Company``) mọi lời gọi vỡ với
	``LinkValidationError: Could not find Company: Miyano``, kéo theo hàng loạt lỗi dây chuyền
	(``Salary Slip None not found``, ``'NoneType' object has no attribute ...``).

	Xác định công ty y hệt cách ``hrms.vn_payroll.setup_mvl`` làm, để cấu trúc lương MVL và dữ
	liệu test luôn thuộc cùng một công ty.
	"""
	company = frappe.defaults.get_defaults().get("company") or frappe.db.get_value("Company", {}, "name")
	if not company:
		raise AssertionError("site chưa có Company nào để dựng dữ liệu test")
	return company


def ensure_short_hours_code() -> str:
	"""Đảm bảo mã `1/2X` (làm nửa ngày do thiếu giờ) có mặt cho test cần nó.

	`1/2X` đi kèm `hrms/seed_data/attendance_code.json` nên site đã `bench migrate` thì hàm này là
	no-op. Site chưa gieo (hoặc `test_site` của CI dựng từ đầu) thì tạo tạm trong chính
	transaction của test — harness rollback dọn sạch sau đó. Đây là DML thuần, không phải DDL, nên
	không có nguy cơ rò rỉ như khi tạo Custom Field.
	"""
	code = "1/2X"
	if not frappe.db.exists("Attendance Code", code):
		frappe.get_doc(
			{
				"doctype": "Attendance Code",
				"__newname": code,
				"code": code,
				"code_name": "Làm nửa ngày (thiếu giờ)",
				"category": "Công",
				"work_fraction": 0.5,
				"is_paid": 1,
				"maps_to_status": "Half Day",
			}
		).insert()
	return code


def test_employee(email: str = "vn_fixture@codes.com") -> str:
	"""Nhân viên để dựng dữ liệu test — TỰ TẠO, không đi tìm người có sẵn trên site.

	``frappe.db.get_value("Employee", {"status": "Active"}, "name")`` chỉ chạy được trên site đã
	có dữ liệu. Trên ``test_site`` của CI, mỗi test class rollback phần của nó, nên tới lượt class
	sau có thể không còn nhân viên nào: get_value trả ``None`` và mọi thứ phía sau vỡ —
	``MandatoryError: [Attendance]: employee``, ``KeyError: 'employee'``.

	``make_employee`` trả lại đúng nhân viên cũ nếu user đã tồn tại, nên gọi nhiều lần là an toàn.
	"""
	from erpnext.setup.doctype.employee.test_employee import make_employee

	return make_employee(email, company=default_company())


def test_department(name: str, company: str | None = None) -> str:
	"""Phòng ban test (tạo nếu chưa có) — trả `name` đầy đủ, vd ``"ZZ Phòng A (test) - M"``."""
	company = company or default_company()
	existing = frappe.db.get_value("Department", {"department_name": name, "company": company})
	if existing:
		return existing
	return (
		frappe.get_doc({"doctype": "Department", "department_name": name, "company": company}).insert().name
	)


def selection_fixture(company: str | None = None) -> frappe._dict:
	"""Bốn nhân viên ở hai phòng ban, tên chọn sao cho MỖI kiểu sắp xếp ra một thứ tự khác nhau:

	=====  ================  ========  ==========================================
	khoá   họ tên            phòng     ghi chú
	=====  ================  ========  ==========================================
	an     Trần Thị An       A         tên "An" đứng đầu khi xếp theo tên
	binh   Nguyễn Văn Bình   B
	dung   Phạm Dũng         B         "Dũng" (D) phải đứng TRƯỚC "Đức" (Đ)
	duc    Lê Đức            A         đứng đầu khi xếp theo họ tên
	=====  ================  ========  ==========================================

	Họ tên:    duc, binh, dung, an  ·  Tên: an, binh, dung, duc  ·  Phòng ban: duc, an | binh, dung
	"""
	from erpnext.setup.doctype.employee.test_employee import make_employee

	company = company or default_company()
	dept_a = test_department("ZZ Chọn NV A (test)", company)
	dept_b = test_department("ZZ Chọn NV B (test)", company)
	people = {
		"an": ("Trần Thị An", dept_a),
		"binh": ("Nguyễn Văn Bình", dept_b),
		"dung": ("Phạm Dũng", dept_b),
		"duc": ("Lê Đức", dept_a),
	}
	fx = frappe._dict(company=company, dept_a=dept_a, dept_b=dept_b)
	for key, (full_name, dept) in people.items():
		fx[key] = make_employee(
			f"sel_{key}@selection.test", company=company, first_name=full_name, department=dept
		)
	return fx
