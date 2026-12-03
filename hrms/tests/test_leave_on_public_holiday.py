# Copyright (c) 2026, Miyano Việt Nam.
"""Bản ghi chấm công rơi vào NGÀY LỄ — bảng công và phiếu lương phải ra cùng một số công.

Ca thật (2026-12-03): nghỉ thai sản cả tháng, tháng có 1 ngày lễ, ngày lễ cũng mang mã TS. Bảng công
chốt Tổng công = 0 (ngày lễ có bản ghi thì theo mã của bản ghi — TS do BHXH trả), còn phiếu lương ra
payment_days = 1: ERPNext BỎ QUA bản ghi nghỉ rơi vào ngày lễ khi loại nghỉ không `include_holiday`
và Payroll Settings tắt `consider_marked_attendance_on_holidays`, nên ngày lễ bị coi là ngày có lương.

Bảng công là chuẩn (HR ký nó). Phiếu lương phải đọc ngày lễ theo đúng luật của bảng.

Chạy qua harness rollback — KHÔNG `bench --site miyano run-tests`.
"""

import frappe
from frappe.tests.utils import FrappeTestCase, change_settings
from frappe.utils import flt, getdate

from hrms.hr.report.monthly_attendance_report.monthly_attendance_report import (
	TOTAL_PAID,
	get_sheet_rows,
)
from hrms.tests.isolation import PerTestRollback
from hrms.tests.work_calendar_fixture import build_scenario, month_range

# Tháng 6/2027 có đúng MỘT ngày lễ (lễ riêng công ty, thứ Tư 16/6) và 22 ngày theo lịch tuần.
YEAR, MONTH = 2027, 6
HOLIDAY = "2027-06-16"

# (mã, status, loại nghỉ) — đúng bộ ba mà cầu nối mã công ghi lên Attendance
CODES = {
	"TS": ("On Leave", "Nghỉ thai sản"),
	"Ô": ("On Leave", "Nghỉ ốm"),
	"K": ("On Leave", "Nghỉ không lương"),
	"V": ("Absent", None),
	"P": ("On Leave", "Nghỉ phép năm"),
	"X": ("Present", None),
}


# Cấu hình lương của site thật (miyano). Phải khai báo: mặc định của doctype là "Leave" — phiếu chỉ đọc
# Đơn xin nghỉ, bỏ qua mã trên Attendance — và site CI dựng từ đầu giữ đúng mặc định đó (CI 12/2026:
# phiếu ra 22 công bất kể mã Ô/TS).
MIYANO_PAYROLL_SETTINGS = {
	"payroll_based_on": "Attendance",
	"consider_unmarked_attendance_as": "Present",
	"consider_marked_attendance_on_holidays": 0,
	"include_holidays_in_total_working_days": 0,
}


class TestLeaveOnPublicHoliday(PerTestRollback, FrappeTestCase):
	def setUp(self):
		self.enterContext(change_settings("Payroll Settings", MIYANO_PAYROLL_SETTINGS))
		self.scenario = build_scenario()
		self.employee = self.scenario.employees["A"]

	def mark(self, day, code):
		status, leave_type = CODES[code]
		att = frappe.get_doc(
			{
				"doctype": "Attendance",
				"employee": self.employee,
				"attendance_date": getdate(day),
				"company": self.scenario.company,
				"status": status,
				"leave_type": leave_type,
				"custom_attendance_code": code,
			}
		)
		att.flags.ignore_validate = True  # kỳ 2027 là ngày tương lai
		att.insert(ignore_permissions=True)
		att.submit()

	def mark_month(self, code, include_holiday=True):
		"""Ghi `code` lên mọi ngày theo lịch tuần của tháng (ngày lễ cũng nằm trong lịch tuần)."""
		from hrms.hr.work_schedule import scheduled_days_between

		start, end = month_range(f"{YEAR}-{MONTH:02d}-01")
		for d in sorted(scheduled_days_between(self.employee, start, end)):
			if include_holiday or d != getdate(HOLIDAY):
				self.mark(d, code)

	def sheet_total(self):
		rows = get_sheet_rows({"year": YEAR, "month": MONTH, "company": self.scenario.company})
		row = next(r for r in rows if r["employee"] == self.employee)
		return flt(row["totals"].get(TOTAL_PAID))

	def payment_days(self):
		"""`payment_days` đi qua ĐÚNG đường thật: controller tính rồi hook đặt lại."""
		from hrms.vn_payroll.salary_slip_hook import set_working_days

		start, end = month_range(f"{YEAR}-{MONTH:02d}-01")
		slip = frappe.new_doc("Salary Slip")
		slip.employee = self.employee
		slip.company = self.scenario.company
		slip.start_date, slip.end_date = getdate(start), getdate(end)
		slip.get_working_days_details()
		set_working_days(slip)
		return flt(slip.payment_days)

	# --- ca thật: thai sản cả tháng, ngày lễ cũng mang mã TS --------------------

	def test_maternity_whole_month_including_the_holiday_is_zero_on_both(self):
		self.mark_month("TS")
		self.assertEqual(self.sheet_total(), 0)
		self.assertEqual(self.payment_days(), 0, "ngày lễ mang mã TS không phải ngày công ty trả lương")

	# --- cùng một luật cho mọi mã không lương rơi vào ngày lễ ---------------------

	def test_unpaid_codes_on_the_holiday_dock_the_holiday_on_both(self):
		self.mark_month("X", include_holiday=False)  # bảng chỉ đếm bản ghi thật → chấm đủ ngày khác
		for code in ("Ô", "K", "V"):
			with self.subTest(code=code):
				frappe.db.savepoint("code_on_holiday")
				self.mark(HOLIDAY, code)
				self.assertEqual(self.sheet_total(), 21, code)
				self.assertEqual(self.payment_days(), self.sheet_total(), code)
				frappe.db.rollback(save_point="code_on_holiday")

	# --- những ca phải GIỮ NGUYÊN ---------------------------------------------------

	def test_unmarked_holiday_stays_paid_on_both(self):
		self.mark_month("X", include_holiday=False)
		self.assertEqual(self.sheet_total(), 22)
		self.assertEqual(self.payment_days(), 22)

	def test_paid_codes_on_the_holiday_stay_paid_on_both(self):
		self.mark_month("X", include_holiday=False)
		for code in ("X", "P"):
			with self.subTest(code=code):
				frappe.db.savepoint("paid_on_holiday")
				self.mark(HOLIDAY, code)
				self.assertEqual(self.sheet_total(), 22, code)
				self.assertEqual(self.payment_days(), 22, code)
				frappe.db.rollback(save_point="paid_on_holiday")

	def test_maternity_leaving_the_holiday_unmarked_agrees_on_both(self):
		"""Đường đơn nghỉ chuẩn: loại nghỉ không `include_holiday` nên ngày lễ không có bản ghi."""
		self.mark_month("TS", include_holiday=False)
		self.assertEqual(self.payment_days(), self.sheet_total())
