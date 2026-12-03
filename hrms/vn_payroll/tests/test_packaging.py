# Copyright (c) 2026, Miyano Việt Nam.
"""Đóng gói: cấu hình MVL tự có khi cài/migrate app, và phiếu lương render được."""

import frappe
from frappe.tests.utils import FrappeTestCase, change_settings

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms import hooks
from hrms.tests.isolation import PerTestRollback
from hrms.tests.vn_test_utils import default_company
from hrms.vn_payroll.setup_mvl import REAL_EARNINGS, ensure_mvl_defaults
from hrms.vn_payroll.tests.test_salary_slip_mvl import (
	ensure_fiscal_year_2099,
	make_additional_salary,
	make_slip,
	make_ssa,
	mark_full_month,
)


class TestMVLPackaging(PerTestRollback, FrappeTestCase):
	def setUp(self):
		super().setUp()
		# Kỳ 2099 dựng riêng cho test không có Bảng Công Tháng nào, nên cổng "phải chốt công trước
		# khi tính lương" (`vn_payroll.sheet_gate`) chặn mọi phiếu ở đây — nhưng CHỈ trên site đã
		# bật cờ `hrms_enforce_sheet_gate` (miyano), không phải trên CI. Không tắt thì bộ test đỏ
		# hay xanh tuỳ site đang chạy. Cửa thoát `skip_sheet_gate` dựng sẵn cho đúng tình huống
		# này; bản thân cổng vẫn được kiểm đầy đủ ở `tests/test_sheet_gate.py`.
		frappe.flags.skip_sheet_gate = True
		self.addCleanup(lambda: frappe.flags.pop("skip_sheet_gate", None))

	def test_ensure_mvl_defaults_wired_to_after_migrate(self):
		self.assertIn("hrms.vn_payroll.setup_mvl.ensure_mvl_defaults", hooks.after_migrate)

	def test_ensure_mvl_defaults_wired_to_after_install(self):
		# cấu hình lương phải CÓ SẴN ngay khi cài app, không chờ migrate đầu
		self.assertIn("hrms.vn_payroll.setup_mvl.ensure_mvl_defaults", hooks.after_install)

	def test_structures_and_components_idempotent_no_duplicates(self):
		# chạy lại (mỗi migrate) KHÔNG nhân đôi row → cấu trúc/component vẫn sửa được, self-heal an toàn
		from hrms.vn_payroll.setup_mvl import STRUCTURES

		ensure_mvl_defaults()
		before = {
			name: (
				len(frappe.get_doc("Salary Structure", name).earnings),
				len(frappe.get_doc("Salary Structure", name).deductions),
			)
			for name in STRUCTURES
		}
		ensure_mvl_defaults()  # lần 2
		for name, (ne, nd) in before.items():
			doc = frappe.get_doc("Salary Structure", name)
			self.assertEqual((len(doc.earnings), len(doc.deductions)), (ne, nd), name)

	def test_accounting_config_packaged(self):
		# cài/migrate phải TỰ dựng cấu hình hạch toán → Payroll Entry ra bút toán ngay, không chạy execute tay
		ensure_mvl_defaults()
		from hrms.vn_payroll.setup_mvl import COMPONENT_ACCOUNT_NUMBERS, STRUCTURE_NAMES

		mirror = "Chi phí thuế & BHXH DN nộp thay"
		self.assertTrue(frappe.db.exists("Salary Component", mirror))  # component gương (= Q+S+R)
		for s in STRUCTURE_NAMES:  # gương có trong mọi cấu trúc → mọi loại lương hạch toán được
			self.assertTrue(
				frappe.db.exists(
					"Salary Detail",
					{"parent": s, "parenttype": "Salary Structure", "salary_component": mirror},
				),
				s,
			)
		# field cư trú (Bán thời gian 10%/20%) tự có khi cài
		self.assertTrue(frappe.db.exists("Custom Field", "Salary Structure Assignment-custom_is_resident"))
		# map Salary Component ↔ TK GL (chỉ kiểm khi CoA của company có TK — Miyano có; CI có thể không)
		company = frappe.defaults.get_defaults().get("company") or frappe.db.get_value("Company", {}, "name")
		for comp, num in COMPONENT_ACCOUNT_NUMBERS.items():
			if frappe.db.exists("Account", {"account_number": num, "company": company, "is_group": 0}):
				self.assertTrue(
					frappe.db.exists("Salary Component Account", {"parent": comp, "company": company}), comp
				)

	def test_payslip_print_format_installed(self):
		ensure_mvl_defaults()
		self.assertTrue(frappe.db.exists("Print Format", "Phiếu lương MVL"))
		self.assertEqual(frappe.db.get_value("Print Format", "Phiếu lương MVL", "doc_type"), "Salary Slip")

	def test_mvl_is_default_print_format(self):
		# nút In của Salary Slip phải mặc định ra phiếu MVL đầy đủ, không phải mẫu chuẩn Frappe
		ensure_mvl_defaults()
		self.assertEqual(
			frappe.db.get_value(
				"Property Setter", {"doc_type": "Salary Slip", "property": "default_print_format"}, "value"
			),
			"Phiếu lương MVL",
		)

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_payslip_renders_with_amounts(self):
		ensure_fiscal_year_2099()
		ensure_mvl_defaults()
		emp = make_employee("mvl_print@codes.com", company=default_company())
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

		html = frappe.get_print("Salary Slip", ss.name, print_format="Phiếu lương MVL")
		# phiếu phải in đủ mọi thành phần bảng lương F..U
		for label in (
			"PHIẾU LƯƠNG",
			"Lương ngày công (F)",
			"Tổng thu nhập (K)",
			"Tổng giảm trừ (N)",
			"Thu nhập tính thuế (P)",
			"THỰC LĨNH (T)",
			"kê khai (U)",
		):
			self.assertIn(label, html, label)


class TestPayslipPrintFormat0926(PerTestRollback, FrappeTestCase):
	"""Phiếu in theo mẫu 09/2026: đủ khoản HR nhập + KPCĐ, cộng dồn nhiều row cùng component."""

	def setUp(self):
		super().setUp()
		frappe.flags.skip_sheet_gate = True
		self.addCleanup(lambda: frappe.flags.pop("skip_sheet_gate", None))
		# print format chuẩn chỉ đồng bộ từ JSON khi migrate → nạp trong transaction của test
		frappe.reload_doc("hr", "print_format", "phieu_luong_mvl", force=True)

	def test_print_format_lists_every_paid_component(self):
		html = frappe.db.get_value("Print Format", "Phiếu lương MVL", "html")
		for comp in (*REAL_EARNINGS, "KPCĐ - Công ty"):
			self.assertIn(f'"{comp}"', html, comp)

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_probation_payslip_prints_gross_policy(self):
		# bảng lương 11/2026: thử việc = GROSS, thuế khấu trừ vào lương — phiếu không được nói
		# "công ty nộp thay, KHÔNG trừ vào thực lĩnh" trong khi thực lĩnh đã trừ thuế
		ensure_fiscal_year_2099()
		ensure_mvl_defaults()
		emp = make_employee("mvl_print_gross@codes.com", company=default_company())
		make_ssa(emp, base=25_000_000, custom_salary_type="Thử việc")
		mark_full_month(emp)
		ss = make_slip(emp, salary_type="Thử việc")
		ss.submit()
		html = frappe.get_print("Salary Slip", ss.name, print_format="Phiếu lương MVL")
		self.assertIn("GROSS", html)
		self.assertIn("Thuế TNCN (Q) — khấu trừ vào lương", html)
		self.assertNotIn("công ty nộp thay", html)

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_official_payslip_still_prints_net_policy(self):
		ensure_fiscal_year_2099()
		ensure_mvl_defaults()
		emp = make_employee("mvl_print_net@codes.com", company=default_company())
		make_ssa(emp, base=10_000_000, custom_salary_type="Chính thức", custom_bhxh_salary=10_000_000)
		mark_full_month(emp)
		ss = make_slip(emp)
		ss.submit()
		html = frappe.get_print("Salary Slip", ss.name, print_format="Phiếu lương MVL")
		self.assertIn("Thuế TNCN (Q) — công ty nộp thay", html)
		self.assertNotIn("GROSS", html)

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_payslip_prints_allowances_and_sums_rows(self):
		ensure_fiscal_year_2099()
		ensure_mvl_defaults()
		emp = make_employee("mvl_print_0926@codes.com", company=default_company())
		make_ssa(emp, base=10_000_000, custom_salary_type="Chính thức", custom_bhxh_salary=10_000_000)
		mark_full_month(emp)
		make_additional_salary(emp, "Hỗ trợ điện thoại", 500_000)
		ss = make_slip(emp)
		make_additional_salary(emp, "Tiền thưởng", 1_234_000)
		for row in ss.earnings:
			if row.salary_component == "Tiền thưởng" and not row.additional_salary:
				row.amount = 1_000_000
		ss.save()
		ss.submit()
		html = frappe.get_print("Salary Slip", ss.name, print_format="Phiếu lương MVL")
		self.assertIn("Hỗ trợ điện thoại", html)
		self.assertNotIn("Hỗ trợ xăng xe", html)  # = 0 → ẩn
		# 1tr gõ tay + 1.234tr AS = 2.234.000, định dạng y như macro `m(v)` của bản in: cách nhóm số tuỳ
		# site (miyano "2.234.000", site CI _Test Company INR "22,34,000.00")
		bonus = frappe.format_value(2_234_000, {"fieldtype": "Currency", "options": "currency"})
		self.assertIn(f'<td class="num">{bonus}</td>', html)
		self.assertIn("KPCĐ", html)
