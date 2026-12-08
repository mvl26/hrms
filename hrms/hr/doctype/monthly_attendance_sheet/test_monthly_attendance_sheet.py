# Copyright (c) 2026, Miyano Việt Nam.
import frappe
from frappe.tests.utils import FrappeTestCase

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.tests.isolation import PerTestRollback
from hrms.tests.vn_test_utils import test_employee
from hrms.tests.work_calendar_fixture import work_every_day


class TestMonthlyAttendanceSheet(PerTestRollback, FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = frappe.db.get_value("Company", {}, "name")

	def _sheet(self, month="4", year=2097, department=None):
		return frappe.get_doc(
			{
				"doctype": "Monthly Attendance Sheet",
				"company": self.company,
				"department": department,
				"month": month,
				"year": year,
			}
		)

	def test_validate_derives_period_dates(self):
		d = self._sheet(month="4", year=2097)
		d.insert()
		self.assertEqual(str(d.from_date), "2097-04-01")
		self.assertEqual(str(d.to_date), "2097-04-30")  # April = 30 days

	def test_no_duplicate_sheet_per_unit_month(self):
		self._sheet(month="5", year=2097).insert()
		dup = self._sheet(month="5", year=2097)
		self.assertRaises(frappe.ValidationError, dup.insert)

	def test_different_month_is_allowed(self):
		self._sheet(month="6", year=2097).insert()
		self._sheet(month="7", year=2097).insert()  # different month -> no duplicate

	def _department(self, name):
		existing = frappe.db.get_value("Department", {"department_name": name, "company": self.company})
		if existing:
			return existing
		return (
			frappe.get_doc({"doctype": "Department", "department_name": name, "company": self.company})
			.insert()
			.name
		)

	def _employee_in(self, email, department):
		emp = make_employee(email, company=self.company)
		frappe.db.set_value("Employee", emp, "department", department)
		return emp

	def test_department_sheet_lists_only_that_department(self):
		"""Bảng công của phòng A chỉ được chứa người phòng A.

		Khoá kỳ (`period_lock.locking_sheet`) hiểu bảng có phòng ban là "chỉ khoá phòng đó". Bảng mà
		lại chụp cả công ty thì người phòng B nằm trên một bảng đã ký nhưng ngày công của họ vẫn
		sửa được — bảng và lương lệch nhau mà không ai được cảnh báo."""
		dept_a, dept_b = self._department("ZZ Phòng A (test)"), self._department("ZZ Phòng B (test)")
		emp_a = self._employee_in("mas_dept_a@sheet.test", dept_a)
		emp_b = self._employee_in("mas_dept_b@sheet.test", dept_b)

		sheet = self._sheet(month="9", year=2097, department=dept_a)
		sheet.insert()
		sheet.populate_from_attendance()

		listed = {row.employee for row in sheet.employees}
		self.assertIn(emp_a, listed)
		self.assertNotIn(emp_b, listed)

	def test_company_sheet_still_lists_every_department(self):
		dept_a, dept_b = self._department("ZZ Phòng A (test)"), self._department("ZZ Phòng B (test)")
		emp_a = self._employee_in("mas_dept_a@sheet.test", dept_a)
		emp_b = self._employee_in("mas_dept_b@sheet.test", dept_b)

		sheet = self._sheet(month="10", year=2097)
		sheet.insert()
		sheet.populate_from_attendance()

		listed = {row.employee for row in sheet.employees}
		self.assertTrue({emp_a, emp_b} <= listed)

	def _seed_attendance(self, emp, year, month, day, **codes):
		# Ca 7 ngày: lớp này đo MÃ CÔNG ra cột tổng nào, không đo lịch nghỉ. Không có nó thì ngày
		# test rơi trúng T7/CN bị loại khỏi cột tổng (đúng luật) và test đỏ vì lý do không liên quan.
		work_every_day(emp)
		att = frappe.get_doc(
			{
				"doctype": "Attendance",
				"employee": emp,
				"company": self.company,
				"attendance_date": f"{year}-{month:02d}-{day:02d}",
				**codes,
			}
		)
		att.insert()
		att.submit()  # snapshot counts only submitted Attendance (matches payroll's docstatus==1)

	def test_populate_snapshots_attendance(self):
		emp = frappe.db.get_value("Employee", {"company": self.company, "status": "Active"}, "name")
		if not emp:
			self.skipTest("no employee in company")
		Y, M = 2097, 8
		self._seed_attendance(emp, Y, M, 4, custom_attendance_code="X")
		self._seed_attendance(emp, Y, M, 5, custom_attendance_code="P")
		self._seed_attendance(emp, Y, M, 6, custom_attendance_code="1/2P")

		sheet = self._sheet(month=str(M), year=Y)
		sheet.insert()
		n = sheet.populate_from_attendance()
		self.assertGreaterEqual(n, 1)

		row = next((r for r in sheet.employees if r.employee == emp), None)
		self.assertIsNotNone(row, "seeded employee missing from the sheet")
		self.assertEqual(row.d04, "X")
		self.assertEqual(row.d05, "P")
		self.assertEqual(row.d06, "1/2P")
		# Tổng công = X 1.0 + P 1.0 + 1/2P 1.0 (nửa làm + nửa phép đều được trả) = 3.0
		# Phép = P 1.0 + 1/2P 0.5 = 1.5
		self.assertEqual(row.total_paid_days, 3.0)
		self.assertEqual(row.annual_leave, 1.5)

	def test_total_paid_days_counts_paid_leave_like_the_report(self):
		"""Cột "Tổng công" của bảng = SỐ NGÀY CÔNG TY TRẢ LƯƠNG, y hệt báo cáo chấm công tháng.

		Cột "Công đi làm" chỉ đếm phần ĐI LÀM nên nghỉ phép có lương không nằm trong đó — nhìn một
		mình nó thì tưởng công ty không trả ngày phép. Hai cột phải tách bạch và Tổng công = công đi
		làm + mọi nghỉ CÓ LƯƠNG do công ty trả."""
		emp = frappe.db.get_value("Employee", {"company": self.company, "status": "Active"}, "name")
		if not emp:
			self.skipTest("no employee in company")
		Y, M = 2096, 11
		for day, code in ((2, "X"), (3, "P"), (4, "KH"), (5, "NB"), (6, "T")):
			self._seed_attendance(emp, Y, M, day, custom_attendance_code=code)
		for day, code in ((9, "Ô"), (10, "TS"), (11, "K"), (12, "V")):  # BHXH trả / không ai trả
			self._seed_attendance(emp, Y, M, day, custom_attendance_code=code)

		sheet = self._sheet(month=str(M), year=Y)
		sheet.insert()
		sheet.populate_from_attendance()

		row = next((r for r in sheet.employees if r.employee == emp), None)
		self.assertIsNotNone(row, "seeded employee missing from the sheet")
		self.assertEqual(row.total_paid_days, 5.0, "X + P + KH + NB + T đều do công ty trả")
		# nhóm không tính vào Tổng công vẫn phải hiện rõ ở cột riêng của nó
		self.assertEqual(row.sick_leave, 1.0)
		self.assertEqual(row.maternity_leave, 1.0)
		self.assertEqual(row.unpaid_leave, 1.0)
		self.assertEqual(row.absent, 1.0)

	def test_total_paid_days_matches_the_report_column(self):
		"""Cùng một kỳ, Tổng công của bảng phải bằng đúng cột Tổng công của báo cáo — không được
		có hai con số công khác nhau cho cùng một nhân viên."""
		from hrms.hr.report.monthly_attendance_report.monthly_attendance_report import execute as bcct

		emp = frappe.db.get_value("Employee", {"company": self.company, "status": "Active"}, "name")
		if not emp:
			self.skipTest("no employee in company")
		Y, M = 2096, 12
		for day, code in ((2, "X"), (3, "1/2P"), (4, "P"), (5, "Ô")):
			self._seed_attendance(emp, Y, M, day, custom_attendance_code=code)

		sheet = self._sheet(month=str(M), year=Y)
		sheet.insert()
		sheet.populate_from_attendance()
		row = next(r for r in sheet.employees if r.employee == emp)

		_cols, data, *_ = bcct(
			frappe._dict(month=str(M), year=Y, company=self.company, include_company_descendants=1)
		)
		report_row = next(r for r in data if r.get("employee") == emp)
		self.assertEqual(row.total_paid_days, report_row["tong_cong"])

	def test_total_paid_days_excludes_every_day_the_company_does_not_pay(self):
		"""Tổng công chỉ gồm ngày CÔNG TY TRẢ: đi làm + phép + việc riêng + nghỉ bù + tai nạn LĐ.

		Ốm / thai sản (BHXH trả), không lương và vắng phải nằm NGOÀI, mỗi nhóm ở cột riêng của nó —
		không được lẫn vào Tổng công mà cũng không được biến mất khỏi bảng."""
		emp = frappe.db.get_value("Employee", {"company": self.company, "status": "Active"}, "name")
		if not emp:
			self.skipTest("no employee in company")
		Y, M = 2095, 3
		for day, code in (
			(1, "X"),
			(2, "P"),
			(3, "KH"),
			(4, "NB"),
			(5, "T"),
			(6, "Ô"),
			(7, "K"),
			(8, "1/2X"),
		):
			self._seed_attendance(emp, Y, M, day, custom_attendance_code=code)

		sheet = self._sheet(month=str(M), year=Y)
		sheet.insert()
		sheet.populate_from_attendance()
		row = next(r for r in sheet.employees if r.employee == emp)

		self.assertEqual(row.total_paid_days, 5.5)  # X 1 + P 1 + KH 1 + NB 1 + T 1 + nửa buổi 1/2X
		# ba nhóm KHÔNG được trả vẫn phải hiện đủ ở cột riêng, không lẫn vào Tổng công
		self.assertEqual(row.sick_leave, 1.0)
		self.assertEqual(row.unpaid_leave, 1.0)
		self.assertEqual(row.absent, 0.5)  # nửa còn lại của 1/2X

	def test_populate_personal_leave_total(self):
		# KH (nghỉ kết hôn) có cột RIÊNG từ 2026-08-04 — không còn gộp vào personal_leave
		emp = frappe.db.get_value("Employee", {"company": self.company, "status": "Active"}, "name")
		if not emp:
			self.skipTest("no employee in company")
		Y, M = 2097, 2
		self._seed_attendance(emp, Y, M, 7, custom_attendance_code="KH")

		sheet = self._sheet(month=str(M), year=Y)
		sheet.insert()
		sheet.populate_from_attendance()

		row = next((r for r in sheet.employees if r.employee == emp), None)
		self.assertIsNotNone(row, "seeded employee missing from the sheet")
		self.assertEqual(row.d07, "KH")
		self.assertEqual(row.marriage_leave, 1.0, "KH có cột riêng trên bảng, không rơi đi đâu mất")
		self.assertFalse(row.personal_leave, "KH không còn gộp vào cột Việc riêng")

	def test_populate_all_leave_category_columns(self):
		# every leave/absence category maps to its own totals column — backfills the 5 buckets
		# (sick/maternity/work-accident/comp-off/unpaid) + absent that no other test exercised.
		emp = frappe.db.get_value("Employee", {"company": self.company, "status": "Active"}, "name")
		if not emp:
			self.skipTest("no active employee in company")
		Y, M = 2096, 3
		for day, code in ((3, "Ô"), (4, "TS"), (5, "T"), (6, "NB"), (7, "K"), (8, "V")):
			self._seed_attendance(emp, Y, M, day, custom_attendance_code=code)

		sheet = self._sheet(month=str(M), year=Y)
		sheet.insert()
		sheet.populate_from_attendance()

		row = next((r for r in sheet.employees if r.employee == emp), None)
		self.assertIsNotNone(row, "seeded employee missing from the sheet")
		self.assertEqual(row.sick_leave, 1.0)  # Ô
		self.assertEqual(row.maternity_leave, 1.0)  # TS
		self.assertEqual(row.work_accident_leave, 1.0)  # T
		self.assertEqual(row.comp_off, 1.0)  # NB
		self.assertEqual(row.unpaid_leave, 1.0)  # K
		self.assertEqual(row.absent, 1.0)  # V

	def test_row_totals_foot_to_attended_days(self):
		# Tổng công + ba nhóm không được công ty trả = số ngày có bản ghi chấm công. Mỗi ngày đóng góp
		# đúng 1.0, không ngày nào bốc hơi hay bị đếm hai lần.
		emp = frappe.db.get_value("Employee", {"company": self.company, "status": "Active"}, "name")
		if not emp:
			self.skipTest("no active employee in company")
		Y, M = 2096, 5
		for day, code in ((1, "X"), (2, "P"), (3, "1/2X"), (4, "1/2P")):
			self._seed_attendance(emp, Y, M, day, custom_attendance_code=code)

		sheet = self._sheet(month=str(M), year=Y)
		sheet.insert()
		sheet.populate_from_attendance()

		row = next((r for r in sheet.employees if r.employee == emp), None)
		self.assertIsNotNone(row, "seeded employee missing from the sheet")
		fields = ("total_paid_days", "sick_leave", "maternity_leave", "unpaid_leave", "absent")
		self.assertEqual(sum((row.get(f) or 0) for f in fields), 4.0)  # 4 attended days

	def test_public_holiday_populates_nghi_le_column(self):
		# a paid public holiday must land in the Detail's public_holiday (Nghỉ lễ) column
		Y, M = 2096, 9
		hl = frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": "MAS NL Test 2096-09",
				"from_date": f"{Y}-{M:02d}-01",
				"to_date": f"{Y}-{M:02d}-30",
				"holidays": [{"holiday_date": f"{Y}-{M:02d}-05", "description": "Lễ", "weekly_off": 0}],
			}
		).insert()
		emp = make_employee("mas_nghi_le@codes.com", company=self.company)
		frappe.db.set_value("Employee", emp, {"holiday_list": hl.name, "relieving_date": None})

		sheet = self._sheet(month=str(M), year=Y)
		sheet.insert()
		sheet.populate_from_attendance()

		row = next((r for r in sheet.employees if r.employee == emp), None)
		self.assertIsNotNone(row, "seeded employee missing from the sheet")
		self.assertEqual(row.public_holiday, 1.0)

	def test_populate_blocked_after_submit(self):
		sheet = self._sheet(month="9", year=2097)
		sheet.insert()
		sheet.submit()
		self.assertRaises(frappe.ValidationError, sheet.populate_from_attendance)

	def test_sheet_is_payroll_neutral_never_writes_attendance(self):
		# creating + populating + submitting the sheet must not create or modify ANY Attendance
		emp = frappe.db.get_value("Employee", {"company": self.company, "status": "Active"}, "name")
		if not emp:
			self.skipTest("no employee in company")
		Y, M = 2097, 10
		self._seed_attendance(emp, Y, M, 3, custom_attendance_code="P")
		att = frappe.db.get_value(
			"Attendance",
			{"employee": emp, "attendance_date": f"{Y}-{M:02d}-03"},
			["name", "status", "leave_type", "half_day_status"],
			as_dict=True,
		)
		before_count = frappe.db.count("Attendance")

		sheet = self._sheet(month=str(M), year=Y)
		sheet.insert()
		sheet.populate_from_attendance()
		sheet.save()
		sheet.submit()

		self.assertEqual(frappe.db.count("Attendance"), before_count)  # no new Attendance rows
		after = frappe.db.get_value(
			"Attendance", att.name, ["status", "leave_type", "half_day_status"], as_dict=True
		)
		# payroll-relevant fields on the existing Attendance are byte-identical
		self.assertEqual(after.status, att.status)
		self.assertEqual(after.leave_type, att.leave_type)
		self.assertEqual(after.half_day_status, att.half_day_status)

	def test_submit_and_cancel_lifecycle(self):
		sheet = self._sheet(month="11", year=2097)
		sheet.insert()
		sheet.submit()
		self.assertEqual(sheet.docstatus, 1)
		sheet.cancel()
		self.assertEqual(sheet.docstatus, 2)

	def test_print_format_renders(self):
		emp = frappe.db.get_value("Employee", {"company": self.company, "status": "Active"}, "name")
		if not emp:
			self.skipTest("no employee in company")
		Y, M = 2097, 12
		self._seed_attendance(emp, Y, M, 2, custom_attendance_code="X")
		sheet = self._sheet(month=str(M), year=Y)
		sheet.insert()
		sheet.populate_from_attendance()
		sheet.save()

		html = frappe.get_print(
			"Monthly Attendance Sheet", sheet.name, print_format="Monthly Attendance Sheet"
		)
		self.assertIn("BẢNG CHẤM CÔNG THÁNG", html)
		self.assertIn("NGƯỜI CHẤM CÔNG", html)  # sign box 1
		self.assertIn("PHÒNG NHÂN SỰ", html)  # sign box 2
		self.assertIn("Chú thích", html)  # symbol legend
		self.assertIn("Tổng<br>công", html)  # cột công duy nhất: số ngày công ty trả lương
		self.assertNotIn("Công<br>đi làm", html)  # bảng chỉ mang MỘT con số công

	def test_print_format_has_a_marriage_leave_column(self):
		"""Bảng lưu `marriage_leave` (mã KH) thành cột riêng từ 2026-08-04, nhưng bản in thì không
		có cột đó: ngày nghỉ kết hôn nằm trong Tổng công mà không dòng nào trên bản ký giải thích."""
		import json

		emp = frappe.db.get_value("Employee", {"company": self.company, "status": "Active"}, "name")
		if not emp:
			self.skipTest("no employee in company")
		# Bản in đọc từ DB; nạp nội dung của FILE vào (rollback sau test) để đo đúng thứ sẽ lên site.
		path = frappe.get_app_path(
			"hrms", "hr", "print_format", "monthly_attendance_sheet", "monthly_attendance_sheet.json"
		)
		with open(path, encoding="utf-8") as f:
			frappe.db.set_value("Print Format", "Monthly Attendance Sheet", "html", json.load(f)["html"])

		Y, M = 2096, 12
		self._seed_attendance(emp, Y, M, 3, custom_attendance_code="KH")
		sheet = self._sheet(month=str(M), year=Y)
		sheet.insert()
		sheet.populate_from_attendance()
		sheet.save()
		row = next(r for r in sheet.employees if r.employee == emp)
		self.assertEqual(row.marriage_leave, 1.0, "tiền đề: bảng có ghi nhận ngày KH")

		html = frappe.get_print(
			"Monthly Attendance Sheet", sheet.name, print_format="Monthly Attendance Sheet"
		)
		self.assertIn("<th>KH</th>", html)
		self.assertIn('<td class="bct-kh">1.0</td>', html)


class TestSubmitWarnsAboutUnreviewedDays(PerTestRollback, FrappeTestCase):
	"""Chốt công khoá kỳ, nên trước khi khoá phải nói rõ còn bao nhiêu ô đáng ngờ."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.emp = test_employee()
		cls.company = frappe.db.get_value("Employee", cls.emp, "company")

	def sheet(self, month=8, year=2099):
		doc = frappe.get_doc(
			{
				"doctype": "Monthly Attendance Sheet",
				"company": self.company,
				"month": str(month),
				"year": year,
			}
		).insert()
		doc.populate_from_attendance()
		doc.save()
		return doc

	def test_it_warns_when_days_still_carry_flags(self):
		frappe.get_doc(
			{
				"doctype": "Attendance",
				"employee": self.emp,
				"attendance_date": "2099-08-03",
				"company": self.company,
				"status": "Absent",
			}
		).insert().submit()

		doc = self.sheet()
		frappe.local.message_log = []
		doc.submit()

		messages = " ".join(str(m) for m in frappe.message_log)
		self.assertIn("chưa xử lý", messages)


class TestFlowFromReportToPayroll(PerTestRollback, FrappeTestCase):
	"""Luồng nối: báo cáo -> soát -> CHỐT CÔNG -> LƯƠNG. Test phần server của hai chặng cuối."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.emp = test_employee()
		cls.company = frappe.db.get_value("Employee", cls.emp, "company")

	def test_get_or_create_sheet_opens_the_existing_one_instead_of_duplicating(self):
		from hrms.hr.doctype.monthly_attendance_sheet.monthly_attendance_sheet import get_or_create_sheet

		first = get_or_create_sheet("8", 2099, self.company)
		second = get_or_create_sheet("8", 2099, self.company)
		self.assertEqual(first, second, "bấm Chốt công hai lần không được đẻ ra hai bảng")

	def test_get_or_create_sheet_fills_the_rows_right_away(self):
		from hrms.hr.doctype.monthly_attendance_sheet.monthly_attendance_sheet import get_or_create_sheet

		name = get_or_create_sheet("8", 2099, self.company)
		doc = frappe.get_doc("Monthly Attendance Sheet", name)
		self.assertTrue(doc.employees, "bảng mở ra phải có sẵn dữ liệu, không bắt bấm Lấy dữ liệu")

	def test_payroll_is_refused_before_the_sheet_is_closed(self):
		from hrms.hr.doctype.monthly_attendance_sheet.monthly_attendance_sheet import get_or_create_sheet

		doc = frappe.get_doc("Monthly Attendance Sheet", get_or_create_sheet("8", 2099, self.company))
		with self.assertRaises(frappe.exceptions.ValidationError):
			doc.create_salary_slips()

	def test_closing_then_running_payroll_creates_slips_for_the_sheet_employees(self):
		from hrms.hr.doctype.monthly_attendance_sheet.monthly_attendance_sheet import get_or_create_sheet

		doc = frappe.get_doc("Monthly Attendance Sheet", get_or_create_sheet("8", 2099, self.company))
		doc.submit()

		result = doc.create_salary_slips()
		self.assertEqual(
			len(result["created"]) + len(result["failed"]),
			len(doc.employees),
			"mỗi nhân viên trong bảng phải được xử lý đúng một lần",
		)

	def test_running_payroll_twice_refreshes_drafts_instead_of_duplicating(self):
		from hrms.hr.doctype.monthly_attendance_sheet.monthly_attendance_sheet import get_or_create_sheet

		doc = frappe.get_doc("Monthly Attendance Sheet", get_or_create_sheet("8", 2099, self.company))
		doc.submit()
		first = doc.create_salary_slips()
		if not first["created"]:
			self.skipTest("site không lập được phiếu lương cho kỳ này (thiếu cấu trúc lương)")

		second = doc.create_salary_slips()
		self.assertEqual(second["created"], [], "lần hai không được tạo thêm phiếu")
		self.assertEqual(
			len(second["refreshed"]), len(first["created"]), "phiếu nháp phải được lấy lại số công"
		)


class TestSheetEmployeeSelection(PerTestRollback, FrappeTestCase):
	"""Chốt công theo danh sách chọn/bỏ trên báo cáo (quyết định 2026-12-01).

	Bảng CÓ chọn nhân viên chỉ khoá đúng người có tên trong bảng — người bị bỏ phải còn chốt được ở bảng
	khác. Bảng KHÔNG chọn ai giữ luật cũ: khoá cả phòng ban / công ty."""

	DAY = "2097-03-10"

	def setUp(self):
		from hrms.tests.vn_test_utils import selection_fixture

		self.fx = selection_fixture()

	def sheet(self, department=None, only=(), excluded=(), sort_by=None, populate=True):
		doc = frappe.get_doc(
			{
				"doctype": "Monthly Attendance Sheet",
				"company": self.fx.company,
				"department": department,
				"month": "3",
				"year": 2097,
				"only_employees": "\n".join(only),
				"excluded_employees": "\n".join(excluded),
				"sort_by": sort_by,
			}
		).insert()
		if populate:
			doc.populate_from_attendance()
			doc.save()
		return doc

	def listed(self, doc):
		return [r.employee for r in doc.employees]

	def get_or_create(self, **kw):
		import json

		from hrms.hr.doctype.monthly_attendance_sheet.monthly_attendance_sheet import get_or_create_sheet

		for key in ("only_employees", "excluded_employees"):
			if key in kw:
				kw[key] = json.dumps(kw[key])  # đúng dạng Desk gửi lên
		name = get_or_create_sheet("3", 2097, self.fx.company, **kw)
		return frappe.get_doc("Monthly Attendance Sheet", name)

	# ── lấy dữ liệu ──────────────────────────────────────────────────────────────────────────

	def test_populate_takes_only_the_picked_people_in_the_picked_order(self):
		doc = self.sheet(only=[self.fx.dung, self.fx.an], sort_by="Thứ tự đã chọn")
		self.assertEqual(self.listed(doc), [self.fx.dung, self.fx.an])

	def test_populate_leaves_excluded_people_off(self):
		doc = self.sheet(department=self.fx.dept_a, excluded=[self.fx.an])
		self.assertEqual(self.listed(doc), [self.fx.duc])

	def test_selection_is_stored_one_id_per_line(self):
		doc = self.sheet(only=[self.fx.an, f" {self.fx.duc} ", self.fx.an], populate=False)
		self.assertEqual(doc.only_employees, f"{self.fx.an}\n{self.fx.duc}")

	# ── khoá kỳ ──────────────────────────────────────────────────────────────────────────────

	def test_a_sheet_with_a_selection_locks_only_the_people_on_it(self):
		from hrms.hr.period_lock import locking_sheet

		doc = self.sheet(department=self.fx.dept_a, excluded=[self.fx.an])
		doc.submit()
		self.assertEqual(locking_sheet(self.fx.duc, self.DAY), doc.name)
		self.assertIsNone(locking_sheet(self.fx.an, self.DAY), "người bị bỏ không được bị khoá kỳ")

	def test_a_sheet_without_a_selection_still_locks_the_whole_department(self):
		from hrms.hr.period_lock import locking_sheet

		doc = self.sheet(department=self.fx.dept_a, populate=False)  # bảng rỗng, như luật cũ
		doc.submit()
		self.assertEqual(locking_sheet(self.fx.an, self.DAY), doc.name)
		self.assertIsNone(locking_sheet(self.fx.binh, self.DAY))

	def test_the_payroll_gate_finds_no_closed_sheet_for_someone_left_off(self):
		from hrms.vn_payroll.sheet_gate import submitted_sheet_for

		doc = self.sheet(department=self.fx.dept_a, excluded=[self.fx.an])
		doc.submit()
		self.assertEqual(submitted_sheet_for(self.fx.duc, "2097-03-01", "2097-03-31"), doc.name)
		self.assertIsNone(submitted_sheet_for(self.fx.an, "2097-03-01", "2097-03-31"))

	# ── nhiều bảng cùng phạm vi ──────────────────────────────────────────────────────────────

	def test_selection_sheets_share_a_scope_when_nobody_overlaps(self):
		from hrms.hr.period_lock import locking_sheet

		first = self.sheet(department=self.fx.dept_a, excluded=[self.fx.an])
		first.submit()
		second = self.sheet(department=self.fx.dept_a, only=[self.fx.an])
		second.submit()
		self.assertEqual(locking_sheet(self.fx.duc, self.DAY), first.name)
		self.assertEqual(locking_sheet(self.fx.an, self.DAY), second.name)

	def test_selection_sheets_may_not_share_a_person(self):
		self.sheet(department=self.fx.dept_a, only=[self.fx.an, self.fx.duc])
		with self.assertRaises(frappe.ValidationError) as caught:
			self.sheet(department=self.fx.dept_a, only=[self.fx.an])
		self.assertIn("Trần Thị An", str(caught.exception))

	def test_a_whole_scope_sheet_cannot_sit_beside_a_partial_one(self):
		self.sheet(department=self.fx.dept_a, only=[self.fx.an])
		with self.assertRaises(frappe.ValidationError):
			self.sheet(department=self.fx.dept_a, populate=False)

	def test_a_partial_sheet_cannot_sit_beside_a_whole_scope_one(self):
		self.sheet(department=self.fx.dept_a, populate=False)
		with self.assertRaises(frappe.ValidationError):
			self.sheet(department=self.fx.dept_a, only=[self.fx.an], populate=False)

	def test_a_company_sheet_cannot_take_someone_on_a_signed_department_sheet(self):
		"""Bảng cả phòng A đã ký khoá An. Bảng cấp công ty chọn An thì An nằm trên hai bảng đã ký."""
		self.sheet(department=self.fx.dept_a, populate=False).submit()
		with self.assertRaises(frappe.ValidationError) as caught:
			self.sheet(only=[self.fx.an, self.fx.binh])
		self.assertIn("Trần Thị An", str(caught.exception))

	def test_partial_sheets_in_different_scopes_may_not_share_a_person(self):
		self.sheet(department=self.fx.dept_a, only=[self.fx.an])
		with self.assertRaises(frappe.ValidationError):
			self.sheet(only=[self.fx.an, self.fx.binh])

	def test_a_whole_company_sheet_cannot_cover_someone_on_a_department_partial_sheet(self):
		self.sheet(department=self.fx.dept_a, only=[self.fx.an])
		with self.assertRaises(frappe.ValidationError):
			self.sheet(populate=False)

	def test_partial_sheets_in_different_scopes_coexist_without_overlap(self):
		self.sheet(department=self.fx.dept_a, only=[self.fx.an])
		self.sheet(only=[self.fx.binh])  # không trùng ai → được

	def test_an_empty_partial_sheet_cannot_be_signed(self):
		"""Chọn người rồi đổi phòng ban → bảng 0 dòng: ký nó thì không khoá ai mà lại chặn bảng cả phòng."""
		doc = self.sheet(department=self.fx.dept_a, only=[self.fx.binh])
		self.assertEqual(doc.employees, [])
		with self.assertRaises(frappe.ValidationError):
			doc.submit()

	# ── nút "Chốt công tháng" ────────────────────────────────────────────────────────────────

	def test_get_or_create_builds_a_sheet_for_the_picked_people(self):
		doc = self.get_or_create(
			department=self.fx.dept_a, only_employees=[self.fx.duc, self.fx.an], sort_by="Tên"
		)
		self.assertEqual(self.listed(doc), [self.fx.an, self.fx.duc])
		self.assertEqual(doc.only_employees, f"{self.fx.duc}\n{self.fx.an}")
		self.assertEqual(doc.sort_by, "Tên")

	def test_get_or_create_rewrites_the_open_draft_with_the_new_list(self):
		first = self.get_or_create(department=self.fx.dept_a)
		self.assertEqual(set(self.listed(first)), {self.fx.an, self.fx.duc})

		second = self.get_or_create(department=self.fx.dept_a, excluded_employees=[self.fx.an])
		self.assertEqual(second.name, first.name, "bảng nháp cùng phạm vi phải được dùng lại")
		self.assertEqual(self.listed(second), [self.fx.duc])
		self.assertEqual(second.excluded_employees, self.fx.an)

	def test_get_or_create_opens_the_closed_sheet_for_the_same_list(self):
		closed = self.get_or_create(department=self.fx.dept_a, excluded_employees=[self.fx.an])
		closed.submit()
		again = self.get_or_create(department=self.fx.dept_a, excluded_employees=[self.fx.an])
		self.assertEqual(again.name, closed.name)

	def test_get_or_create_closes_the_rest_on_a_second_sheet(self):
		first = self.get_or_create(department=self.fx.dept_a, excluded_employees=[self.fx.an])
		first.submit()
		rest = self.get_or_create(department=self.fx.dept_a, only_employees=[self.fx.an])
		self.assertNotEqual(rest.name, first.name)
		self.assertEqual(self.listed(rest), [self.fx.an])

	def test_get_or_create_leaves_a_draft_of_other_people_alone(self):
		"""Bảng nháp [An] của người khác không bị ghi đè khi bấm với [Đức] — hai người không trùng."""
		mine = self.get_or_create(department=self.fx.dept_a, only_employees=[self.fx.an])
		other = self.get_or_create(department=self.fx.dept_a, only_employees=[self.fx.duc])
		self.assertNotEqual(other.name, mine.name)
		self.assertEqual(self.listed(frappe.get_doc("Monthly Attendance Sheet", mine.name)), [self.fx.an])
		self.assertEqual(self.listed(other), [self.fx.duc])

	def test_get_or_create_opens_the_signed_whole_sheet_even_with_a_selection(self):
		"""Bảng cả phòng đã ký phủ mọi người trong phòng — chọn ai trong đó thì vẫn mở bảng ấy như trước."""
		whole = self.get_or_create(department=self.fx.dept_a)
		whole.submit()
		again = self.get_or_create(department=self.fx.dept_a, excluded_employees=[self.fx.an])
		self.assertEqual(again.name, whole.name)

	def test_get_or_create_without_a_selection_opens_the_closed_partial_sheet(self):
		"""Báo cáo không chọn ai = "mở bảng của kỳ". Bảng đã chốt bỏ tài khoản không chấm công thì mở
		nó, không dựng bảng cả phòng thứ hai (trước 2026-12-08: báo lỗi trùng)."""
		closed = self.get_or_create(department=self.fx.dept_a, excluded_employees=[self.fx.an])
		closed.submit()
		again = self.get_or_create(department=self.fx.dept_a)
		self.assertEqual(again.name, closed.name)

	def test_get_or_create_without_a_selection_keeps_the_draft_list(self):
		"""Danh sách sửa trên bảng (nút Lấy nhân viên) không bị báo cáo trống bộ lọc xoá mất."""
		draft = self.sheet(department=self.fx.dept_a, excluded=[self.fx.an])
		again = self.get_or_create(department=self.fx.dept_a)
		self.assertEqual(again.name, draft.name)
		self.assertEqual(again.excluded_employees, self.fx.an)
		self.assertEqual(self.listed(again), [self.fx.duc])


class TestSheetEmployeePicker(PerTestRollback, FrappeTestCase):
	"""Nút "Lấy nhân viên" trên Bảng Công Tháng (2026-12-08): tick thêm / bỏ nhân viên ngay trên bảng
	nháp — ví dụ bỏ tài khoản chỉ dùng hệ thống, không chấm công. Danh sách lưu thành "Bỏ nhân viên"
	nên người mới vào làm vẫn tự có tên trên bảng; số liệu luôn lấy lại từ chấm công."""

	def setUp(self):
		from hrms.tests.vn_test_utils import selection_fixture

		self.fx = selection_fixture()

	def sheet(self, month="3", excluded=(), only=(), sort_by=None):
		doc = frappe.get_doc(
			{
				"doctype": "Monthly Attendance Sheet",
				"company": self.fx.company,
				"department": self.fx.dept_a,
				"month": month,
				"year": 2097,
				"only_employees": "\n".join(only),
				"excluded_employees": "\n".join(excluded),
				"sort_by": sort_by,
			}
		).insert()
		doc.populate_from_attendance()
		doc.save()
		return doc

	def choices(self, doc):
		return doc.employee_choices()

	def ticked(self, doc):
		return {c["employee"]: c["selected"] for c in self.choices(doc)["employees"]}

	def apply(self, doc, employees):
		count = doc.apply_employee_choice(employees)
		doc.save()
		return count

	# ── danh sách trong hộp chọn ─────────────────────────────────────────────────────────────

	def test_choices_list_everyone_in_scope_ticked_by_default(self):
		data = self.choices(self.sheet())
		self.assertEqual([c["employee"] for c in data["employees"]], [self.fx.duc, self.fx.an])
		self.assertTrue(all(c["selected"] for c in data["employees"]))
		self.assertEqual(data["employees"][0]["employee_name"], "Lê Đức")
		self.assertIsNone(data["carried_from"])

	def test_choices_untick_the_people_the_sheet_leaves_off(self):
		doc = self.sheet(excluded=[self.fx.an])
		self.assertEqual(self.ticked(doc), {self.fx.duc: True, self.fx.an: False})

	def test_choices_carry_the_exclusions_of_the_last_closed_sheet(self):
		"""Tài khoản không chấm công tháng nào cũng phải bỏ — tháng sau mở hộp là đã bỏ sẵn."""
		february = self.sheet(month="2", excluded=[self.fx.an])
		february.submit()
		data = self.choices(self.sheet())
		self.assertEqual(data["carried_from"], february.name)
		self.assertEqual({c["employee"]: c["selected"] for c in data["employees"]}[self.fx.an], False)

	def test_choices_do_not_carry_over_a_list_the_sheet_already_has(self):
		self.sheet(month="2", excluded=[self.fx.an]).submit()
		doc = self.sheet(excluded=[self.fx.duc])
		data = self.choices(doc)
		self.assertIsNone(data["carried_from"])
		self.assertEqual(self.ticked(doc), {self.fx.duc: False, self.fx.an: True})

	def test_choices_do_not_carry_someone_closed_on_another_sheet(self):
		"""Tháng 2: An bị bỏ ở bảng chính nhưng chốt riêng ở bảng thứ hai → An không phải tài khoản bỏ."""
		self.sheet(month="2", excluded=[self.fx.an]).submit()
		self.sheet(month="2", only=[self.fx.an]).submit()
		data = self.choices(self.sheet())
		self.assertIsNone(data["carried_from"])
		self.assertTrue(all(c["selected"] for c in data["employees"]))

	def test_choices_follow_only_the_latest_closed_month(self):
		"""Tháng 1 bỏ An, tháng 2 chốt cả phòng (An quay lại) → tháng 3 không bỏ sẵn ai."""
		self.sheet(month="1", excluded=[self.fx.an]).submit()
		self.sheet(month="2").submit()
		self.assertIsNone(self.choices(self.sheet())["carried_from"])

	def test_choices_ignore_a_draft_of_an_earlier_month(self):
		self.sheet(month="2", excluded=[self.fx.an])  # nháp, chưa ai ký
		data = self.choices(self.sheet())
		self.assertIsNone(data["carried_from"])

	# ── áp danh sách ─────────────────────────────────────────────────────────────────────────

	def test_unticked_people_leave_the_sheet(self):
		doc = self.sheet()
		self.assertEqual(self.apply(doc, [self.fx.duc]), 1)
		self.assertEqual([r.employee for r in doc.employees], [self.fx.duc])
		self.assertEqual(doc.excluded_employees, self.fx.an)
		self.assertEqual(doc.only_employees, "")

	def test_ticking_someone_back_puts_them_on_the_sheet(self):
		doc = self.sheet(excluded=[self.fx.an])
		self.apply(doc, [self.fx.duc, self.fx.an])
		self.assertEqual({r.employee for r in doc.employees}, {self.fx.an, self.fx.duc})
		self.assertEqual(doc.excluded_employees, "")
		self.assertFalse(doc.has_employee_selection(), "tick đủ cả phòng = lại là bảng cả phòng")

	def test_a_picked_list_becomes_an_exclusion_list_so_new_hires_still_show(self):
		from erpnext.setup.doctype.employee.test_employee import make_employee

		doc = self.sheet(only=[self.fx.duc], sort_by="Thứ tự đã chọn")
		self.apply(doc, [self.fx.duc])
		self.assertEqual(doc.only_employees, "")
		self.assertEqual(doc.excluded_employees, self.fx.an)
		self.assertEqual(doc.sort_by, "Họ và tên", "không còn danh sách chọn thì không còn 'thứ tự đã chọn'")

		newcomer = make_employee(
			"sel_moi@selection.test", company=self.fx.company, first_name="Võ Mới", department=self.fx.dept_a
		)
		doc.populate_from_attendance()
		self.assertEqual({r.employee for r in doc.employees}, {self.fx.duc, newcomer})

	def test_the_sheet_locks_only_the_people_left_on_it(self):
		from hrms.hr.period_lock import locking_sheet

		doc = self.sheet()
		self.apply(doc, [self.fx.duc])
		doc.submit()
		self.assertEqual(locking_sheet(self.fx.duc, "2097-03-10"), doc.name)
		self.assertIsNone(locking_sheet(self.fx.an, "2097-03-10"))

	def test_ticking_nobody_is_refused(self):
		doc = self.sheet()
		with self.assertRaises(frappe.ValidationError):
			doc.apply_employee_choice([])

	def test_a_closed_sheet_refuses_a_new_list(self):
		doc = self.sheet()
		doc.submit()
		with self.assertRaises(frappe.ValidationError):
			doc.apply_employee_choice([self.fx.duc])
