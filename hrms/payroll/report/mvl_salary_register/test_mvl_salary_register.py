# Copyright (c) 2026, Miyano Việt Nam.
"""Test báo cáo MVL Salary Register (nhãn: Bảng lương MVL) — gom Salary Slip đã submit thành bảng lương đủ cột + dòng tổng."""

import frappe
from frappe.tests.utils import FrappeTestCase, change_settings

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.payroll.report.mvl_salary_register.mvl_salary_register import execute, get_columns, pay_mode
from hrms.tests.isolation import PerTestRollback
from hrms.tests.vn_test_utils import default_company
from hrms.vn_payroll.setup_mvl import ensure_mvl_defaults
from hrms.vn_payroll.tests.test_salary_slip_mvl import (
	ensure_fiscal_year_2099,
	make_additional_salary,
	make_slip,
	make_ssa,
	mark_full_month,
)


class TestBangLuongMVL(PerTestRollback, FrappeTestCase):
	def setUp(self):
		super().setUp()
		# Kỳ 2099 dựng riêng cho test không có Bảng Công Tháng nào, nên cổng "phải chốt công trước
		# khi tính lương" (`vn_payroll.sheet_gate`) chặn mọi phiếu ở đây — nhưng CHỈ trên site đã
		# bật cờ `hrms_enforce_sheet_gate` (miyano), không phải trên CI. Không tắt thì bộ test đỏ
		# hay xanh tuỳ site đang chạy. Cửa thoát `skip_sheet_gate` dựng sẵn cho đúng tình huống
		# này; bản thân cổng vẫn được kiểm đầy đủ ở `tests/test_sheet_gate.py`.
		frappe.flags.skip_sheet_gate = True
		self.addCleanup(lambda: frappe.flags.pop("skip_sheet_gate", None))

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_report_rows_and_total(self):
		ensure_fiscal_year_2099()
		ensure_mvl_defaults()
		emp = make_employee("blmvl@codes.com", company=default_company())
		make_ssa(
			emp,
			base=25_000_000,
			custom_salary_type="Chính thức",
			custom_bhxh_salary=25_000_000,
			custom_dependents=1,
			custom_register_personal_deduction=1,
		)
		mark_full_month(emp)
		ss = make_slip(emp)
		ss.submit()

		columns, data = execute(frappe._dict({"company": default_company(), "month": 6, "year": 2099}))
		labels = [c["label"] for c in columns]
		# KHÔNG còn cột thừa của ERP
		for gone in ("Công chuẩn", "Chi phí công ty"):
			self.assertNotIn(gone, labels)

		row = next(r for r in data if r.get("employee") == emp)
		self.assertEqual(row["work_type"], "Toàn thời gian")
		self.assertEqual(row["pay_mode"], "NET")
		self.assertEqual(row["work_i"], 25_000_000)  # I đi làm đủ
		self.assertEqual(row["tax_q"], 173_684)  # Q
		self.assertEqual(row["ins_company_r"], 5_375_000)  # R
		self.assertEqual(row["union_fee"], 500_000)  # KPCĐ = 25tr x 2%
		self.assertEqual(row["net_t"], ss.net_pay)  # T
		# không phải cột: dòng "Số công làm việc chuẩn" của file Excel đọc từ đây
		self.assertEqual(row["standard_days"], ss.total_working_days)
		# không phải cột: sheet "Ăn trưa" của file Excel đọc số buổi từ đây
		self.assertEqual(row["lunch_days"], ss.custom_lunch_days)

		total = data[-1]
		self.assertEqual(total["employee_name"], "TỔNG CỘNG")
		self.assertGreaterEqual(total["net_t"], row["net_t"])
		self.assertGreaterEqual(total["union_fee"], 500_000)

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_holiday_bonus_column_is_shown_and_totalled(self):
		# trước đây báo cáo không có cột thưởng → I + J ≠ K trên giấy khi có thưởng
		ensure_fiscal_year_2099()
		ensure_mvl_defaults()
		emp = make_employee("blmvl_bonus@codes.com", company=default_company())
		make_ssa(emp, base=5_000_000, custom_salary_type="Bán thời gian")
		mark_full_month(emp)
		make_additional_salary(emp, "Tiền thưởng", 500_000)
		make_slip(emp, salary_type="Bán thời gian").submit()

		_columns, data = execute(frappe._dict({"company": default_company(), "month": 6, "year": 2099}))
		row = next(r for r in data if r.get("employee") == emp)
		self.assertEqual(row["holiday_bonus"], 500_000)
		self.assertEqual(row["work_i"] + row["lunch_j"] + row["holiday_bonus"], row["gross_k"])
		self.assertGreaterEqual(data[-1]["holiday_bonus"], 500_000)

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_download_follows_the_on_screen_view(self):
		"""Thêm cột Mã nhân viên trên màn hình + xếp theo nó → file tải về đúng cột đó, đúng thứ tự đó."""
		import csv
		import io

		from hrms.vn_payroll.salary_xlsx import download

		ensure_fiscal_year_2099()
		ensure_mvl_defaults()
		slips = {}
		for email, number in (("blmvl_view_a@codes.com", "B-002"), ("blmvl_view_b@codes.com", "A-001")):
			emp = make_employee(email, company=default_company())
			frappe.db.set_value("Employee", emp, "employee_number", number)
			make_ssa(emp, base=5_000_000, custom_salary_type="Bán thời gian")
			mark_full_month(emp)
			ss = make_slip(emp, salary_type="Bán thời gian")
			ss.submit()
			slips[number] = ss

		filters = {"company": default_company(), "month": 6, "year": 2099}
		_columns, data = execute(frappe._dict(filters))
		# mỗi dòng mang khoá phiếu lương — màn hình dùng nó để nói thứ tự dòng đang xem
		keys = {r.get("salary_slip") for r in data if r.get("employee")}
		self.assertLessEqual({s.name for s in slips.values()}, keys)

		view = [
			{
				"fieldname": "employee_number",
				"label": "Mã nhân viên",
				"fieldtype": "Data",
				"doctype": "Employee",
				"link_field": {"fieldname": "employee"},
			},
			{"fieldname": "employee_name"},
			{"fieldname": "net_t"},
		]
		order = [slips["A-001"].name, slips["B-002"].name]  # đã xếp theo Mã nhân viên trên màn hình
		download(
			filters=frappe.as_json(filters),
			file_format="CSV",
			view_columns=frappe.as_json(view),
			row_keys=frappe.as_json(order),
		)
		rows = list(csv.reader(io.StringIO(frappe.response["filecontent"].decode("utf-8"))))
		label = frappe._(frappe.get_meta("Employee").get_label("employee_number"))  # nhãn của server
		self.assertEqual(rows[0], [label, "Họ tên", "Thực lĩnh sau khi trừ TNCN, BHXH"])
		self.assertEqual([r[0] for r in rows[1:]], ["A-001", "B-002", ""])
		self.assertEqual(rows[-1][1], "TỔNG CỘNG")

	def test_probation_pay_mode_is_gross(self):
		# `docs/Bang luong 11.xlsx`: thử việc = mã chính sách GROSS (NLĐ tự chịu thuế khấu trừ 10%);
		# mọi loại còn lại công ty nộp thay → NET
		self.assertEqual(pay_mode("Thử việc"), "GROSS")
		for salary_type in ("Chính thức", "Bán thời gian", "Khoán", "Chuyên gia"):
			self.assertEqual(pay_mode(salary_type), "NET", salary_type)

	def test_columns_follow_template_09_2026(self):
		# nhãn cột = nguyên văn hàng 8 của docs/Salary_template_clean.xlsx (cột A STT ↔ Mã NV trên màn hình)
		expected = [
			"Mã NV",
			"Họ tên",
			"Loại Hợp đồng",
			"Loại Hợp đồng (Status)",
			"Hệ số lương",
			"Lương tháng",
			"Lương đóng BHXH",
			"Số công làm việc",
			"Lương thực tế",
			"Phụ cấp ăn trưa",
			"Hỗ trợ điện thoại",
			"Hỗ trợ xăng xe, đi lại",
			"Thưởng KPI",
			"Thưởng (Lễ/Tết)",
			"Lương thực lĩnh chưa trừ thuế TNCN, BHXH",
			"Giảm trừ bản thân",
			"Số người phụ thuộc",
			"Tổng các khoản giảm trừ",
			"Thu nhập làm căn cứ quy đổi",
			"Thu nhập tính thuế",
			"Thuế TNCN/PIT",
			"Bảo hiểm công ty trả",
			"Bảo hiểm NLĐ trả",
			"KPCĐ",
			"Thực lĩnh sau khi trừ TNCN, BHXH",
			"Thu nhập chịu thuế",
		]
		self.assertEqual([c["label"] for c in get_columns()], expected)

	def test_empty_when_no_period(self):
		self.assertEqual(execute(frappe._dict({"company": default_company()}))[1], [])
