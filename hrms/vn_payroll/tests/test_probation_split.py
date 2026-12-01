# Copyright (c) 2026, Miyano Việt Nam.
"""Tách 2 phiếu lương khi chuyển thử việc → chính thức giữa tháng (spec probation-split-payslips).

Kỳ dựng riêng 06/2099: 22 ngày T2-T6, ngày chính thức D = 16/06 (thứ Ba) → 11 công trước D, 11 công
từ D. NV vào làm 01/05/2099 với SSA "Thử việc"; SSA chính thức mỗi test tự dựng theo ca cần kiểm.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase, change_settings
from frappe.utils import formatdate, getdate

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.report.monthly_attendance_report.monthly_attendance_report import TOTAL_PAID
from hrms.tests.isolation import PerTestRollback
from hrms.tests.vn_test_utils import default_company
from hrms.vn_payroll import probation_split
from hrms.vn_payroll.setup_mvl import ensure_mvl_defaults, structure_for_type
from hrms.vn_payroll.tests.test_salary_slip_mvl import (
	ensure_fiscal_year_2099,
	make_additional_salary,
	mark_full_month,
	slip_amounts,
)

PS, PE = getdate("2099-06-01"), getdate("2099-06-30")
D = getdate("2099-06-16")


def make_emp(email, joining="2099-05-01", confirmation=D):
	emp = make_employee(email, company=default_company(), date_of_joining=joining)
	if confirmation:
		frappe.db.set_value("Employee", emp, "final_confirmation_date", confirmation)
	return emp


def make_ssa(emp, salary_type, from_date, base=15_000_000, **kw):
	doc = frappe.get_doc(
		{
			"doctype": "Salary Structure Assignment",
			"employee": emp,
			"company": default_company(),
			"salary_structure": structure_for_type(salary_type),
			"from_date": from_date,
			"base": base,
			**kw,
		}
	)
	doc.submit()
	return doc


class ProbationSplitBase(PerTestRollback, FrappeTestCase):
	def setUp(self):
		super().setUp()
		ensure_mvl_defaults()


class TestSegments(ProbationSplitBase):
	def test_split_at_confirmation_date(self):
		emp = make_emp("split_seg@codes.com")
		make_ssa(emp, "Thử việc", "2099-05-01")
		make_ssa(emp, "Chính thức", "2099-06-16", base=20_000_000)
		self.assertEqual(
			probation_split.segments(emp, PS, PE),
			[(PS, getdate("2099-06-15")), (D, PE)],
		)

	def test_no_split_when_confirmation_on_period_start(self):
		emp = make_emp("split_start@codes.com", confirmation="2099-06-01")
		make_ssa(emp, "Thử việc", "2099-05-01")
		make_ssa(emp, "Chính thức", "2099-06-01")
		self.assertIsNone(probation_split.segments(emp, PS, PE))

	def test_no_split_without_confirmation_date(self):
		emp = make_emp("split_none@codes.com", confirmation=None)
		make_ssa(emp, "Thử việc", "2099-05-01")
		self.assertIsNone(probation_split.segments(emp, PS, PE))

	def test_no_split_when_confirmation_after_period(self):
		emp = make_emp("split_after@codes.com", confirmation="2099-07-03")
		make_ssa(emp, "Thử việc", "2099-05-01")
		self.assertIsNone(probation_split.segments(emp, PS, PE))

	def test_no_split_when_joining_on_confirmation_date(self):
		# vào làm thẳng chính thức giữa tháng → không có đoạn thử việc nào để tách
		emp = make_emp("split_join@codes.com", joining="2099-06-16")
		make_ssa(emp, "Chính thức", "2099-06-16")
		self.assertIsNone(probation_split.segments(emp, PS, PE))

	def test_no_split_when_employee_leaves_before_confirmation_date(self):
		# nghỉ việc ngay trong thử việc: không có ngày chính thức nào → 1 phiếu thử việc như thường,
		# không được bắt HR tạo bản phân bổ chính thức cho người đã nghỉ
		emp = make_emp("split_left@codes.com")
		make_ssa(emp, "Thử việc", "2099-05-01")
		frappe.db.set_value("Employee", emp, "relieving_date", "2099-06-10")
		self.assertIsNone(probation_split.segments(emp, PS, PE))

	def test_hint_gives_date_pairs_when_confirmation_date_already_set(self):
		# form Salary Slip gọi get_emp_and_working_day_details TRƯỚC before_validate: lỗi gốc ERPNext
		# phải chỉ 2 cặp ngày, không bảo "điền Confirmation Date" khi HR đã điền rồi
		emp = make_emp("hint_set@codes.com")
		make_ssa(emp, "Thử việc", "2099-05-01")
		make_ssa(emp, "Chính thức", "2099-06-16")
		hint = probation_split.missing_assignment_hint(emp, PS, PE)
		self.assertIn(formatdate("2099-06-15"), hint)
		self.assertNotIn("điền Confirmation Date", hint)

	def test_no_split_for_part_time(self):
		# Bán thời gian có ghi Confirmation Date (như HR-EMP-00001 trên site) → giữ nguyên 1 phiếu
		emp = make_emp("split_pt@codes.com")
		make_ssa(emp, "Bán thời gian", "2099-05-01")
		self.assertIsNone(probation_split.segments(emp, PS, PE))


class TestValidateSplitSetup(ProbationSplitBase):
	def test_ok_when_official_assignment_starts_on_confirmation_date(self):
		emp = make_emp("setup_ok@codes.com")
		make_ssa(emp, "Thử việc", "2099-05-01")
		make_ssa(emp, "Chính thức", "2099-06-16")
		probation_split.validate_split_setup(emp, PS, PE)  # không ném

	def test_missing_official_assignment(self):
		emp = make_emp("setup_missing@codes.com")
		make_ssa(emp, "Thử việc", "2099-05-01")
		with self.assertRaises(frappe.ValidationError) as ctx:
			probation_split.validate_split_setup(emp, PS, PE)
		self.assertIn(formatdate(D), str(ctx.exception))

	def test_official_assignment_starts_after_confirmation_date(self):
		emp = make_emp("setup_late@codes.com")
		make_ssa(emp, "Thử việc", "2099-05-01")
		make_ssa(emp, "Chính thức", "2099-06-18")
		with self.assertRaises(frappe.ValidationError) as ctx:
			probation_split.validate_split_setup(emp, PS, PE)
		self.assertIn(formatdate(D), str(ctx.exception))
		self.assertIn(formatdate("2099-06-18"), str(ctx.exception))

	def test_probation_part_not_on_probation_structure(self):
		# kiểu blend cũ: SSA "Chính thức" từ đầu kỳ thay vì từ ngày chính thức
		emp = make_emp("setup_blend@codes.com")
		make_ssa(emp, "Thử việc", "2099-05-01")
		make_ssa(emp, "Chính thức", "2099-06-01")
		with self.assertRaises(frappe.ValidationError) as ctx:
			probation_split.validate_split_setup(emp, PS, PE)
		self.assertIn("Thử việc", str(ctx.exception))
		self.assertIn(formatdate(D), str(ctx.exception))


class TestMissingAssignmentHint(ProbationSplitBase):
	def test_hint_names_mid_period_assignment_date(self):
		# đúng ca của HR tháng 11/2026: tạo SSA chính thức giữa kỳ nhưng chưa điền Confirmation Date
		emp = make_emp("hint_mid@codes.com", confirmation=None)
		make_ssa(emp, "Thử việc", "2099-05-01")
		make_ssa(emp, "Chính thức", "2099-06-16")
		hint = probation_split.missing_assignment_hint(emp, PS, PE)
		self.assertIn("Confirmation Date", hint)
		self.assertIn(formatdate(D), hint)

	def test_no_hint_without_mid_period_assignment(self):
		emp = make_emp("hint_none@codes.com", confirmation=None)
		make_ssa(emp, "Thử việc", "2099-05-01")
		self.assertEqual(probation_split.missing_assignment_hint(emp, PS, PE), "")


# ---- Task 2: phiếu đoạn — công chuẩn cả tháng, ăn trưa theo đoạn, chặn phiếu sai ----


def make_period_slip(emp, start, end):
	"""Phiếu tay đúng như HR / Payroll Entry lập: chỉ employee + ngày, cơ cấu do ERPNext tự chọn."""
	ss = frappe.new_doc("Salary Slip")
	ss.employee = emp
	ss.company = default_company()
	ss.start_date = start
	ss.end_date = end
	ss.insert()
	return ss


class SlipBase(ProbationSplitBase):
	def setUp(self):
		super().setUp()
		ensure_fiscal_year_2099()
		# bộ này kiểm CÔNG THỨC; cổng bảng công có test riêng (Task 5)
		frappe.flags.skip_sheet_gate = True
		self.addCleanup(lambda: frappe.flags.pop("skip_sheet_gate", None))

	def split_employee(self, email, **official_kw):
		emp = make_emp(email)
		make_ssa(emp, "Thử việc", "2099-05-01", base=15_000_000)
		make_ssa(
			emp,
			"Chính thức",
			"2099-06-16",
			base=20_000_000,
			custom_bhxh_salary=20_000_000,
			**official_kw,
		)
		mark_full_month(emp)  # 22 ngày T2-T6 có checkin phủ trưa: 11 trước D, 11 từ D
		return emp


class TestSegmentSlips(SlipBase):
	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_probation_segment_uses_full_month_standard_days(self):
		emp = self.split_employee("slip_a@codes.com")
		a = make_period_slip(emp, "2099-06-01", "2099-06-15")
		self.assertEqual(a.salary_structure, structure_for_type("Thử việc"))
		self.assertEqual(a.total_working_days, 22)  # công chuẩn CẢ tháng, không phải 11
		self.assertEqual(a.payment_days, 11)
		amounts = slip_amounts(a)
		self.assertEqual(amounts["Lương theo công"], 6_375_000)  # 15tr x 0,85 / 22 x 11
		self.assertEqual(a.custom_lunch_days, 11)
		self.assertEqual(amounts.get("BHXH - NLĐ (nộp thay)", 0), 0)

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_official_segment_is_a_normal_official_slip(self):
		emp = self.split_employee("slip_b@codes.com")
		make_period_slip(emp, "2099-06-01", "2099-06-15")
		b = make_period_slip(emp, "2099-06-16", "2099-06-30")  # cùng tháng, khác ngày → không trùng
		self.assertEqual(b.salary_structure, structure_for_type("Chính thức"))
		self.assertEqual(b.total_working_days, 22)
		self.assertEqual(b.payment_days, 11)
		amounts = slip_amounts(b)
		self.assertEqual(amounts["Lương theo công"], 10_000_000)  # 20tr / 22 x 11
		self.assertEqual(amounts["BHXH - NLĐ (nộp thay)"], 2_100_000)  # đủ tháng trên G
		self.assertEqual(b.custom_coefficient, 1.0)

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_segment_slip_ignores_monthly_lunch_override(self):
		emp = self.split_employee("slip_lunch@codes.com", custom_lunch_days_override=20)
		b = make_period_slip(emp, "2099-06-16", "2099-06-30")
		self.assertEqual(b.custom_lunch_days, 11)  # không phải 20 của cả tháng

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_full_period_slip_across_confirmation_is_blocked(self):
		emp = self.split_employee("slip_span@codes.com")
		with self.assertRaises(frappe.ValidationError) as ctx:
			make_period_slip(emp, "2099-06-01", "2099-06-30")
		msg = str(ctx.exception)
		self.assertIn(formatdate("2099-06-15"), msg)  # nêu đúng 2 cặp ngày phải lập
		self.assertIn(formatdate(D), msg)

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_slip_with_dates_off_the_segments_is_blocked(self):
		# gõ nhầm 14/06 thay vì 15/06: phiếu không khớp đoạn nào sẽ lấy công chuẩn = số ngày của nó
		# (10) → trả cả tháng thử việc cho nửa tháng. Tháng tách chỉ nhận đúng 2 cặp ngày.
		emp = self.split_employee("slip_typo@codes.com")
		with self.assertRaises(frappe.ValidationError) as ctx:
			make_period_slip(emp, "2099-06-01", "2099-06-14")
		self.assertIn(formatdate("2099-06-15"), str(ctx.exception))

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_official_slip_for_month_before_confirmation_is_blocked(self):
		# setup blend cũ: SSA Chính thức từ ngày vào làm, ngày chính thức ở tháng sau. Trước đây cả
		# tháng 5 trả hệ số 0,85; gỡ blend mà không chặn thì lặng lẽ thành 1,0.
		emp = make_emp("slip_before@codes.com")
		make_ssa(emp, "Chính thức", "2099-05-01", base=20_000_000)
		with self.assertRaises(frappe.ValidationError) as ctx:
			make_period_slip(emp, "2099-05-01", "2099-05-31")
		self.assertIn("Thử việc", str(ctx.exception))
		self.assertIn(formatdate(D), str(ctx.exception))


# ---- Task 3: Payroll Entry + nút "Tạo phiếu lương" của Bảng Công Tháng tự lập 2 phiếu ----


def slip_periods(emp) -> list:
	return [
		(getdate(s.start_date), getdate(s.end_date))
		for s in frappe.get_all(
			"Salary Slip",
			filters={"employee": emp, "docstatus": ["<", 2]},
			fields=["start_date", "end_date"],
			order_by="start_date",
		)
	]


def make_payroll_entry():
	company = default_company()
	pe = frappe.get_doc(
		{
			"doctype": "Payroll Entry",
			"company": company,
			"posting_date": "2099-06-30",
			"payroll_frequency": "Monthly",
			"start_date": "2099-06-01",
			"end_date": "2099-06-30",
			"currency": frappe.get_cached_value("Company", company, "default_currency"),
			"exchange_rate": 1,
			"payroll_payable_account": frappe.get_cached_value(
				"Company", company, "default_payroll_payable_account"
			),
			"cost_center": frappe.get_cached_value("Company", company, "cost_center"),
		}
	)
	pe.insert()
	return pe


class TestSplitSlipCreation(SlipBase):
	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_payroll_entry_creates_two_slips_only_for_the_split_employee(self):
		from hrms.payroll.doctype.payroll_entry.payroll_entry import create_salary_slips_for_employees

		split = self.split_employee("pe_split@codes.com")
		normal = make_emp("pe_normal@codes.com", confirmation=None)
		make_ssa(normal, "Chính thức", "2099-05-01", base=20_000_000)
		mark_full_month(normal)

		pe = make_payroll_entry()
		args = frappe._dict(
			salary_slip_based_on_timesheet=0,
			payroll_frequency="Monthly",
			start_date=pe.start_date,
			end_date=pe.end_date,
			company=pe.company,
			posting_date=pe.posting_date,
			payroll_entry=pe.name,
			exchange_rate=1,
			currency=pe.currency,
		)
		create_salary_slips_for_employees([split, normal], args, publish_progress=False)

		self.assertFalse(frappe.db.get_value("Payroll Entry", pe.name, "error_message"))
		self.assertEqual(slip_periods(split), [(PS, getdate("2099-06-15")), (D, PE)])
		self.assertEqual(slip_periods(normal), [(PS, PE)])  # NV thường: 1 phiếu cả kỳ như cũ

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_payroll_entry_guards_see_existing_split_slips(self):
		# Lập 2 phiếu qua nút Bảng Công Tháng rồi lại chạy Payroll Entry cùng kỳ: hai chốt chặn trùng
		# phiếu của ERPNext so ngày CẢ kỳ nên không thấy phiếu đoạn → lập thêm 2 phiếu = trả 2 lần.
		from hrms.payroll.doctype.payroll_entry.payroll_entry import remove_payrolled_employees

		split = self.split_employee("pe_guard@codes.com")
		a = make_period_slip(split, "2099-06-01", "2099-06-15")
		b = make_period_slip(split, "2099-06-16", "2099-06-30")
		pe = make_payroll_entry()
		pe.append("employees", {"employee": split})
		with self.assertRaises(frappe.ValidationError):
			pe.validate_existing_salary_slips()  # phiếu nháp đã có
		a.submit()
		b.submit()
		self.assertEqual(remove_payrolled_employees({split: {"employee": split}}, PS, PE), [])

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_sheet_button_creates_then_refreshes_both_split_slips(self):
		from hrms.hr.doctype.monthly_attendance_sheet.monthly_attendance_sheet import get_or_create_sheet

		split = self.split_employee("sheet_split@codes.com")
		sheet = frappe.get_doc("Monthly Attendance Sheet", get_or_create_sheet("6", 2099, default_company()))
		sheet.employees = [row for row in sheet.employees if row.employee == split]
		sheet.submit()

		first = sheet.create_salary_slips()
		self.assertEqual(first["failed"], [])
		self.assertEqual(len(first["created"]), 2)
		self.assertEqual(slip_periods(split), [(PS, getdate("2099-06-15")), (D, PE)])

		second = sheet.create_salary_slips()
		self.assertEqual(second["created"], [])
		self.assertEqual(sorted(second["refreshed"]), sorted(first["created"]))


# ---- Task 4: Additional Salary định kỳ chỉ vào phiếu chính thức ----


class TestAdditionalSalaryOnSplitSlips(SlipBase):
	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_recurring_allowance_paid_once_on_official_slip(self):
		emp = self.split_employee("addsal_rec@codes.com")
		recurring = {"is_recurring": 1, "from_date": "2099-05-01", "to_date": "2099-12-31"}
		make_additional_salary(emp, "Hỗ trợ điện thoại", 500_000, **recurring)
		a = make_period_slip(emp, "2099-06-01", "2099-06-15")
		b = make_period_slip(emp, "2099-06-16", "2099-06-30")
		self.assertEqual(slip_amounts(a).get("Hỗ trợ điện thoại", 0), 0)  # không trả 2 lần
		self.assertEqual(slip_amounts(b)["Hỗ trợ điện thoại"], 500_000)

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_one_off_amount_follows_its_payroll_date(self):
		emp = self.split_employee("addsal_once@codes.com")
		make_additional_salary(emp, "Thưởng KPI", 1_000_000, payroll_date="2099-06-05")
		make_additional_salary(emp, "Thưởng KPI", 2_000_000, payroll_date="2099-06-20")
		a = make_period_slip(emp, "2099-06-01", "2099-06-15")
		b = make_period_slip(emp, "2099-06-16", "2099-06-30")
		self.assertEqual(slip_amounts(a)["Thưởng KPI"], 1_000_000)
		self.assertEqual(slip_amounts(b)["Thưởng KPI"], 2_000_000)


# ---- Task 5: cổng bảng công cộng 2 phiếu, lỗi gốc ERPNext có hướng dẫn, thứ tự bảng lương ----


class TestSheetGateOnSplitSlips(ProbationSplitBase):
	"""Cổng BẬT; bảng công đã chốt được giả lập (Tổng công cả tháng của NV), vì dựng bảng thật cho kỳ
	2099 là việc của test_sheet_gate — ở đây chỉ kiểm phép cộng 2 phiếu."""

	def setUp(self):
		super().setUp()
		ensure_fiscal_year_2099()
		frappe.flags.pop("skip_sheet_gate", None)
		old = frappe.conf.get("hrms_enforce_sheet_gate")
		frappe.conf.hrms_enforce_sheet_gate = 1
		self.addCleanup(lambda: frappe.conf.update({"hrms_enforce_sheet_gate": old}))
		self.sheet_total = 22.0
		for target, fake in (
			("submitted_sheet_for", lambda *a: "MAS-FAKE"),
			("sheet_row_for", lambda emp, start: {"employee": emp, "totals": {TOTAL_PAID: self.sheet_total}}),
		):
			p = patch(f"hrms.vn_payroll.sheet_gate.{target}", side_effect=fake)
			p.start()
			self.addCleanup(p.stop)
		self.emp = make_emp("gate_split@codes.com")
		make_ssa(self.emp, "Thử việc", "2099-05-01")
		make_ssa(self.emp, "Chính thức", "2099-06-16", base=20_000_000)
		mark_full_month(self.emp)

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_saving_probation_slip_alone_passes(self):
		a = make_period_slip(self.emp, "2099-06-01", "2099-06-15")  # 11 ≠ 22 nhưng phiếu B chưa lập
		self.assertEqual(a.payment_days, 11)

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_submitting_before_both_slips_exist_is_blocked(self):
		a = make_period_slip(self.emp, "2099-06-01", "2099-06-15")
		with self.assertRaises(frappe.ValidationError) as ctx:
			a.submit()
		self.assertIn("2 phiếu", str(ctx.exception))

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_both_slips_summing_to_sheet_total_submit(self):
		a = make_period_slip(self.emp, "2099-06-01", "2099-06-15")
		b = make_period_slip(self.emp, "2099-06-16", "2099-06-30")
		a.submit()
		b.submit()
		self.assertEqual((a.docstatus, b.docstatus), (1, 1))

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_sum_not_matching_sheet_total_is_blocked_at_submit(self):
		self.sheet_total = 21.0
		a = make_period_slip(self.emp, "2099-06-01", "2099-06-15")
		make_period_slip(self.emp, "2099-06-16", "2099-06-30")  # lưu nháp: chưa so
		with self.assertRaises(frappe.ValidationError) as ctx:
			a.submit()  # 11 + 11 = 22 ≠ 21
		self.assertIn("21", str(ctx.exception))

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_refreshing_a_draft_against_a_stale_sibling_is_not_blocked(self):
		# Bảng chốt lại với số mới; nút "Tạo phiếu lương" lưu lại từng phiếu nháp. Phiếu kia còn số
		# cũ lúc này — so tổng khi LƯU thì kẹt cả hai phiếu nháp, HR không làm mới được phiếu nào.
		a = make_period_slip(self.emp, "2099-06-01", "2099-06-15")
		make_period_slip(self.emp, "2099-06-16", "2099-06-30")
		self.sheet_total = 21.0
		a.save()  # không ném


class TestMessagesAndRegister(SlipBase):
	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_erpnext_missing_assignment_error_explains_confirmation_date(self):
		# đúng ca HR tháng 11/2026: SSA chính thức giữa kỳ, CHƯA điền Confirmation Date
		emp = make_emp("msg_hint@codes.com", confirmation=None)
		make_ssa(emp, "Thử việc", "2099-05-01")
		make_ssa(emp, "Chính thức", "2099-06-16")
		with self.assertRaises(frappe.ValidationError) as ctx:
			make_period_slip(emp, "2099-06-01", "2099-06-30")
		msg = str(ctx.exception)
		self.assertIn("Confirmation Date", msg)
		self.assertNotIn("None", msg)

	@change_settings("Payroll Settings", {"payroll_based_on": "Attendance"})
	def test_register_lists_probation_row_before_official_row(self):
		from hrms.payroll.report.mvl_salary_register.mvl_salary_register import execute

		emp = self.split_employee("reg_split@codes.com")
		make_period_slip(emp, "2099-06-16", "2099-06-30")  # lập phiếu B TRƯỚC
		make_period_slip(emp, "2099-06-01", "2099-06-15")
		_cols, data = execute({"month": 6, "year": 2099, "company": default_company(), "include_drafts": 1})
		rows = [r for r in data if r.get("employee") == emp]
		self.assertEqual([r.coefficient for r in rows], [0.85, 1.0])  # thử việc trước, chính thức sau
