# Copyright (c) 2026, Miyano Việt Nam.
"""Bảng Công Tháng — submittable monthly timekeeping sheet, one per đơn vị / tháng.

A READ-ONLY snapshot: `populate_from_attendance` fills the child rows from the shared
timekeeping derivation (get_sheet_rows). This document NEVER writes to Attendance, so it is
provably payroll-neutral.
"""

from calendar import monthrange

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, getdate

from hrms.hr.report.monthly_attendance_report.monthly_attendance_report import (
	BUCKET_MARRIAGE,
	SORT_FULL_NAME,
	SORT_PICKED,
	TOTAL_PAID,
	employee_list,
)

# Nhóm của mã công → cột tổng trên bảng. Bảng chỉ mang MỘT con số công: "Tổng công" = số ngày công
# ty trả lương, lấy đúng cột của báo cáo → một kỳ không thể có hai con số công. Phần đi làm thực tế
# không có cột riêng ở đây; cần tách bạch thì xem mã công từng ngày, hoặc cột Công của báo cáo.
#
# Ở module level (không phải biến cục bộ trong `populate_from_attendance`) để
# `hrms/hr/tests/test_attendance_category.py` soi được: nhóm nào thiếu cột ở đây là số ngày của
# nhóm đó rơi khỏi bảng đã chốt, im lặng.
CATEGORY_FIELD = {
	TOTAL_PAID: "total_paid_days",
	"Phép": "annual_leave",
	# KH (nghỉ kết hôn) tách khỏi "Việc riêng" — HR chốt 2026-08-04. Phải có mặt ở ĐÂY nữa,
	# không thì ngày KH rơi khỏi bảng: bảng chỉ ghi những loại có trong bảng ánh xạ này.
	BUCKET_MARRIAGE: "marriage_leave",
	"Việc riêng": "personal_leave",
	"Ốm": "sick_leave",
	"Thai sản": "maternity_leave",
	"TNLĐ": "work_accident_leave",
	"Nghỉ bù": "comp_off",
	"Không lương": "unpaid_leave",
	"Vắng": "absent",
	"Nghỉ lễ": "public_holiday",
}


SHEET = "Monthly Attendance Sheet"
SHEET_ROW = "Monthly Attendance Sheet Detail"


def is_partial_sheet(only_employees, excluded_employees) -> bool:
	"""Bảng chốt MỘT PHẦN phạm vi — có chọn hoặc bỏ nhân viên. Bảng loại này chỉ khoá kỳ đúng những
	người có tên trong bảng (`period_lock.locking_sheet`); bảng không chọn ai khoá cả phòng ban/công ty."""
	return bool(employee_list(only_employees) or employee_list(excluded_employees))


def sheet_members(names: list[str]) -> dict[str, set[str]]:
	"""{bảng: {mã NV có tên trong bảng}} cho nhiều bảng, một truy vấn."""
	members = {n: set() for n in names}
	if names:
		for r in frappe.get_all(
			SHEET_ROW, filters={"parenttype": SHEET, "parent": ["in", names]}, fields=["parent", "employee"]
		):
			members[r.parent].add(r.employee)
	return members


def covers_by_scope(sheet_department: str | None, employee_department: str | None) -> bool:
	"""Bảng cả phạm vi (không chọn ai) có phủ người thuộc phòng này không — đúng luật của `period_lock`."""
	return not sheet_department or sheet_department == employee_department


class MonthlyAttendanceSheet(Document):
	def validate(self):
		self.set_period_dates()
		self.normalize_selection()
		self.check_duplicate()

	def normalize_selection(self):
		"""Tập chọn lưu một dạng duy nhất: mỗi dòng một mã NV, không trùng, giữ thứ tự chọn."""
		self.only_employees = "\n".join(employee_list(self.only_employees))
		self.excluded_employees = "\n".join(employee_list(self.excluded_employees))
		self.sort_by = self.sort_by or SORT_FULL_NAME

	def has_employee_selection(self) -> bool:
		return is_partial_sheet(self.only_employees, self.excluded_employees)

	def selection_filters(self) -> dict:
		"""Bộ lọc chọn/bỏ/xếp nhân viên của bảng, đúng dạng `get_sheet_rows` / `build_review_grid` nhận."""
		return {
			"only_employees": employee_list(self.only_employees),
			"excluded_employees": employee_list(self.excluded_employees),
			"sort_by": self.sort_by or SORT_FULL_NAME,
		}

	def period_filters(self) -> frappe._dict:
		"""Toàn bộ bộ lọc dựng bảng này: kỳ, phạm vi và danh sách chọn/bỏ/xếp nhân viên."""
		filters = self.scope_filters()
		filters.update(self.selection_filters())
		return filters

	def scope_filters(self) -> frappe._dict:
		"""Kỳ + phạm vi (công ty, phòng ban) của bảng, CHƯA áp danh sách chọn/bỏ — tức mọi người báo cáo
		Bảng chấm công tháng đưa ra khi không lọc ai."""
		filters = frappe._dict(
			month=self.month,
			year=self.year,
			company=self.company,
			include_company_descendants=self.include_company_descendants,
		)
		if self.department:
			filters.department = self.department
		return filters

	def selected_employees(self) -> set[str]:
		"""Mã NV bảng này SẼ gồm theo bộ lọc của nó — biết được trước khi lấy dữ liệu."""
		from hrms.hr.report.monthly_attendance_report.monthly_attendance_report import get_employees

		self.set_period_dates()
		return {e.name for e in get_employees(self.period_filters(), self.from_date, self.to_date)}

	def scope_employees(self) -> list:
		"""Mọi người trong phạm vi + kỳ của bảng, xếp theo họ tên — danh sách gốc để tick chọn."""
		from hrms.hr.report.monthly_attendance_report.monthly_attendance_report import get_employees

		self.set_period_dates()
		return get_employees(self.scope_filters(), self.from_date, self.to_date)

	@frappe.whitelist()
	def employee_choices(self) -> dict:
		"""Dữ liệu cho hộp "Lấy nhân viên": mọi người trong phạm vi, ai đang có tên trên bảng thì tick.

		Bảng chưa có danh sách riêng thì bỏ tick sẵn những người bảng ĐÃ CHỐT gần nhất của cùng phạm vi
		đã bỏ (`carried_from`) — tài khoản chỉ dùng hệ thống, không chấm công, tháng nào cũng phải bỏ.
		Chỉ là gợi ý trong hộp: chưa bấm Áp dụng thì bảng chưa đổi gì."""
		scope = self.scope_employees()
		carried_from = None
		if self.has_employee_selection():
			on_sheet = self.selected_employees()
		else:
			carried_from, dropped = self.last_closed_exclusions()
			on_sheet = {e.name for e in scope} - dropped
		return {
			"employees": [
				{
					"employee": e.name,
					"employee_name": e.employee_name,
					"department": e.department,
					"selected": e.name in on_sheet,
				}
				for e in scope
			],
			"carried_from": carried_from,
		}

	def last_closed_exclusions(self) -> tuple[str | None, set[str]]:
		"""Người bị bỏ ở KỲ ĐÃ CHỐT GẦN NHẤT trước kỳ này (cùng công ty + phòng ban): có trong "Bỏ nhân
		viên" của một bảng chốt kỳ đó mà không nằm trên bảng chốt nào của kỳ đó — bị bỏ ở bảng này rồi
		chốt riêng ở bảng khác thì không tính. Kỳ gần nhất chốt cả phòng → không bỏ ai.

		Trả (tên các bảng có bỏ người, {mã NV}); không có gì để mang sang → (None, ∅)."""
		self.set_period_dates()
		closed = frappe.get_all(
			SHEET,
			filters={
				"company": self.company,
				"department": self.department or ["is", "not set"],
				"docstatus": 1,
				"to_date": ["<", self.from_date],
			},
			fields=["name", "to_date", "excluded_employees"],
			order_by="to_date desc, creation asc",
		)
		latest = [s for s in closed if s.to_date == closed[0].to_date]
		dropping = [s for s in latest if employee_list(s.excluded_employees)]
		dropped = set().union(*(employee_list(s.excluded_employees) for s in dropping))
		dropped -= set().union(*sheet_members([s.name for s in latest]).values())
		if not dropped:
			return None, set()
		return ", ".join(s.name for s in dropping), dropped

	@frappe.whitelist()
	def apply_employee_choice(self, employees: str | list | None = None) -> int:
		"""Áp danh sách tick từ hộp "Lấy nhân viên" rồi lấy lại dữ liệu chấm công. Bảng nháp thôi.

		Lưu thành "Bỏ nhân viên" (người trong phạm vi mà KHÔNG tick), không phải "Chỉ gồm": người mới
		vào làm sau này vẫn tự có tên trên bảng, chẳng ai bị rơi khỏi bảng chỉ vì chưa ai nhớ tick.
		Tick đủ cả phạm vi → danh sách trống → lại là bảng cả phòng ban/công ty."""
		if self.docstatus != 0:
			frappe.throw(_("Chỉ đổi danh sách nhân viên được khi bảng còn ở trạng thái nháp."))
		keep = set(employee_list(employees))
		scope = [e.name for e in self.scope_employees()]
		if not keep.intersection(scope):
			frappe.throw(_("Chọn ít nhất một nhân viên cho bảng công."), title=_("Chưa chọn ai"))
		self.only_employees = ""
		self.excluded_employees = "\n".join(e for e in scope if e not in keep)
		if self.sort_by == SORT_PICKED:  # hết danh sách "Chỉ gồm" thì không còn thứ tự đã chọn
			self.sort_by = SORT_FULL_NAME
		return self.populate_from_attendance()

	def before_submit(self):
		self.refuse_empty_partial_sheet()
		self.warn_about_unreviewed_days()

	def refuse_empty_partial_sheet(self):
		"""Bảng chốt một phần chỉ khoá người CÓ TÊN trong bảng. Không có ai thì ký nó chẳng khoá được gì,
		mà vẫn chặn mọi bảng cả phạm vi (`check_duplicate`). Hay gặp khi chọn người rồi đổi phòng ban."""
		if self.has_employee_selection() and not self.employees:
			frappe.throw(
				_(
					"Bảng chưa có nhân viên nào trong danh sách đã chọn. Kiểm tra lại Phòng ban, rồi bấm "
					"Lấy nhân viên để chọn lại."
				),
				title=_("Bảng chốt trống"),
			)

	def warn_about_unreviewed_days(self):
		"""Chốt công là hành động KHOÁ kỳ — sau đó không sửa được nữa nếu không huỷ bảng. Nên trước
		khi khoá, nói thẳng còn bao nhiêu ô đang mang cờ bất thường (vắng, thiếu giờ, ngày trống,
		chỉ 1 lượt chấm, chấm vào ngày nghỉ). Chỉ CẢNH BÁO, không chặn: có những ngày vắng là đúng
		thật, và người chốt mới là người quyết."""
		from hrms.hr.attendance_review import build_review_grid, flag_labels

		grid = build_review_grid(self.period_filters())  # chỉ soi những người bảng này chốt
		counts = {}
		for day_flags in grid["flags"].values():
			for flags in day_flags.values():
				for f in flags:
					counts[f] = counts.get(f, 0) + 1
		if not counts:
			return

		labels = flag_labels()
		detail = ", ".join(f"{labels.get(f, f)}: {n}" for f, n in sorted(counts.items()))
		frappe.msgprint(
			_(
				"Bảng công còn {0} ô chưa xử lý ({1}). Chốt xong sẽ KHOÁ kỳ, muốn sửa phải huỷ bảng này."
			).format(sum(counts.values()), detail),
			title=_("Còn ô bất thường"),
			indicator="orange",
		)

	def set_period_dates(self):
		year, month = cint(self.year), cint(self.month)
		if not (year and month):
			frappe.throw(_("Vui lòng chọn tháng và năm."))
		days = monthrange(year, month)[1]
		self.from_date = getdate(f"{year}-{month:02d}-01")
		self.to_date = getdate(f"{year}-{month:02d}-{days:02d}")

	def check_duplicate(self):
		"""Mỗi người chỉ được nằm trên MỘT bảng chốt của kỳ. Hai luật:

		1. Trong một phạm vi (công ty, phòng ban, tháng): MỘT bảng cả phạm vi, HOẶC nhiều bảng chốt một
		   phần (có chọn / bỏ nhân viên).
		2. Có bảng chốt một phần dính vào thì xét cả các phạm vi khác cùng công ty: bảng cấp công ty chọn
		   một người đã nằm trên bảng của phòng họ là người đó nằm trên hai bảng. Hai bảng cả phạm vi ở
		   hai phạm vi khác nhau (công ty và một phòng) vẫn được như trước."""
		others = frappe.get_all(
			SHEET,
			filters={
				"company": self.company,
				"month": self.month,
				"year": self.year,
				"docstatus": ["<", 2],
				"name": ["!=", self.name or ""],
			},
			fields=["name", "department", "only_employees", "excluded_employees"],
		)
		if not others:
			return
		for o in others:
			o.partial = is_partial_sheet(o.only_employees, o.excluded_employees)

		same_scope = [o for o in others if (o.department or None) == (self.department or None)]
		whole = [o.name for o in same_scope if not o.partial]
		if whole:
			frappe.throw(_("Đã có Bảng công tháng {0} cho đơn vị/tháng này.").format(whole[0]))
		if same_scope and not self.has_employee_selection():
			frappe.throw(
				_(
					"Đã có Bảng công tháng {0} chốt một phần nhân viên của đơn vị/tháng này. Muốn chốt "
					"những người còn lại, chọn họ ở bộ lọc Nhân viên (hoặc dùng Bỏ nhân viên) trên báo "
					"cáo Bảng chấm công tháng rồi bấm Chốt công tháng."
				).format(", ".join(o.name for o in same_scope)),
				title=_("Kỳ đã có bảng chốt"),
			)
		self.check_nobody_on_two_sheets(others)

	def check_nobody_on_two_sheets(self, others: list):
		"""Luật 2 của `check_duplicate`. Bảng một phần phủ đúng người có tên; bảng cả phạm vi phủ mọi
		người thuộc phạm vi của nó (theo phòng ban hiện tại — y như `period_lock`)."""
		members = sheet_members([o.name for o in others if o.partial])
		mine_partial = self.has_employee_selection()
		mine = {r.employee for r in self.employees if r.employee}
		candidates = mine if mine_partial else set().union(set(), *members.values())
		if not candidates:
			return
		people = {
			e.name: e
			for e in frappe.get_all(
				"Employee",
				filters={"name": ["in", list(candidates)]},
				fields=["name", "employee_name", "department"],
			)
		}

		def dept(emp):
			return (people.get(emp) or frappe._dict()).department

		clash = {}
		for o in others:
			if mine_partial:
				hits = (
					mine & members[o.name]
					if o.partial
					else {e for e in mine if covers_by_scope(o.department, dept(e))}
				)
			elif o.partial:
				hits = {e for e in members[o.name] if covers_by_scope(self.department, dept(e))}
			else:
				continue  # hai bảng cả phạm vi, khác phạm vi: luật cũ cho phép
			for e in hits:
				clash.setdefault(e, set()).add(o.name)
		if clash:
			frappe.throw(
				_(
					"{0} đã nằm trên Bảng công tháng {1} của cùng kỳ. Mỗi người chỉ được nằm trên một bảng "
					"chốt — bỏ tick họ ở nút Lấy nhân viên, hoặc huỷ bảng kia (xoá nếu còn nháp) trước."
				).format(
					", ".join(sorted((people.get(e) or frappe._dict()).employee_name or e for e in clash)),
					", ".join(sorted(set().union(*clash.values()))),
				),
				title=_("Trùng nhân viên giữa hai bảng chốt"),
			)

	@frappe.whitelist()
	def create_salary_slips(self) -> dict:
		"""Chặng cuối của luồng: từ bảng đã chốt sang phiếu lương.

		Lấy đúng danh sách nhân viên trong bảng (không quét lại DB — bảng đã chốt mới là bản quyền
		lực), rồi với từng người:

		- chưa có phiếu → tạo mới (cổng `sheet_gate` sẽ đối soát ngay lúc validate);
		- có phiếu NHÁP → lưu lại để nó lấy lại số công mới nhất ("fetch data nếu có thay đổi");
		- có phiếu ĐÃ SUBMIT → không đụng, chỉ báo lại. Sửa số đã trả là việc phải làm có chủ đích,
		  không thể là tác dụng phụ của một nút bấm.
		"""
		if self.docstatus != 1:
			frappe.throw(_("Phải chốt công (submit) trước khi tính lương."))

		from hrms.vn_payroll.probation_split import segments

		result = {"created": [], "refreshed": [], "submitted": [], "failed": []}
		for row in self.employees:
			# Tháng chuyển thử việc → chính thức giữa kỳ: một phiếu cho mỗi đoạn (2 phiếu thật).
			periods = segments(row.employee, self.from_date, self.to_date) or [(self.from_date, self.to_date)]
			for start_date, end_date in periods:
				try:
					outcome, name = self.make_or_refresh_slip(row.employee, start_date, end_date)
					result[outcome].append(name)
				except Exception as e:
					result["failed"].append(f"{row.employee_name or row.employee}: {str(e)[:200]}")
		return result

	def make_or_refresh_slip(self, employee, start_date, end_date) -> tuple[str, str]:
		"""Một phiếu cho đúng [start_date, end_date]: tạo mới, lưu lại phiếu nháp, hoặc để yên phiếu đã
		submit. Trả ``(nhóm kết quả, tên phiếu)``."""
		existing = frappe.db.get_value(
			"Salary Slip",
			{
				"employee": employee,
				"start_date": start_date,
				"end_date": end_date,
				"docstatus": ["<", 2],
			},
			["name", "docstatus"],
			as_dict=True,
		)
		if existing and existing.docstatus == 1:
			return "submitted", existing.name
		if existing:
			doc = frappe.get_doc("Salary Slip", existing.name)
			doc.save()  # validate chạy lại → số công cập nhật theo bảng vừa chốt
			return "refreshed", doc.name
		doc = frappe.new_doc("Salary Slip")
		doc.employee = employee
		doc.company = self.company
		doc.start_date = start_date
		doc.end_date = end_date
		doc.insert()
		return "created", doc.name

	@frappe.whitelist()
	def populate_from_attendance(self):
		"""Fill the employee rows from the month's Attendance (read-only snapshot). Draft only."""
		from hrms.hr.report.monthly_attendance_report.monthly_attendance_report import get_sheet_rows

		if self.docstatus != 0:
			frappe.throw(_("Chỉ lấy dữ liệu được khi bảng còn ở trạng thái nháp."))
		self.set_period_dates()

		self.set("employees", [])
		for r in get_sheet_rows(self.period_filters()):  # đúng danh sách + thứ tự đã chọn trên báo cáo
			row = {
				"employee": r["employee"],
				"employee_name": r["employee_name"],
				"lunch_days": r.get("lunch_days", 0),  # số buổi ăn trưa (nguồn duy nhất: get_sheet_rows)
			}
			for day, sym in r["days"].items():
				row[f"d{int(day):02d}"] = sym
			for cat, val in r["totals"].items():
				if cat in CATEGORY_FIELD:
					row[CATEGORY_FIELD[cat]] = val
			self.append("employees", row)
		return len(self.employees)


@frappe.whitelist()
def get_or_create_sheet(
	month: int | str,
	year: int | str,
	company: str,
	department: str | None = None,
	only_employees: str | list | None = None,
	excluded_employees: str | list | None = None,
	sort_by: str | None = None,
) -> str:
	"""Mở bảng chốt công của kỳ này cho ĐÚNG danh sách nhân viên đang chọn trên báo cáo / Soát công —
	dùng cho nút "Chốt công tháng".

	1. Đã có bảng cùng phạm vi, cùng tập chọn/bỏ → mở nó (bảng đã chốt thì mở nguyên trạng).
	2. Bảng CẢ PHẠM VI đã chốt → mở nó: nó đã phủ mọi người trong phạm vi, như trước khi có bộ lọc.
	3. Có bảng NHÁP dùng lại được (`reusable_draft`) → ghi danh sách mới vào đó rồi lấy lại dữ liệu.
	4. Còn lại → tạo bảng mới. Trùng người với bảng khác thì `check_duplicate` báo kèm tên.

	Không tự submit: chốt công là hành động khoá kỳ, phải do người dùng bấm sau khi nhìn dữ liệu."""
	only, excluded = employee_list(only_employees), employee_list(excluded_employees)
	sort_by = sort_by or SORT_FULL_NAME
	sheets = frappe.get_all(
		SHEET,
		filters={
			"company": company,
			"month": str(month),
			"year": cint(year),
			"docstatus": ["<", 2],
			"department": department if department else ["is", "not set"],
		},
		fields=["name", "docstatus", "only_employees", "excluded_employees", "sort_by"],
		order_by="creation desc",
	)
	for s in sheets:
		s.partial = is_partial_sheet(s.only_employees, s.excluded_employees)

	wanted = (set(only), set(excluded))
	same = next(
		(
			s
			for s in sheets
			if (set(employee_list(s.only_employees)), set(employee_list(s.excluded_employees))) == wanted
		),
		None,
	)
	if same and (
		same.docstatus == 1
		or (employee_list(same.only_employees) == only and (same.sort_by or SORT_FULL_NAME) == sort_by)
	):
		return same.name
	if not same:
		signed_whole = next((s for s in sheets if s.docstatus == 1 and not s.partial), None)
		if signed_whole:
			return signed_whole.name
		if not (only or excluded) and sheets:
			return open_sheet_of_period(sheets)

	doc = frappe.get_doc(
		{
			"doctype": SHEET,
			"company": company,
			"month": str(month),
			"year": cint(year),
			"department": department or None,
		}
	)
	selection = {
		"only_employees": "\n".join(only),
		"excluded_employees": "\n".join(excluded),
		"sort_by": sort_by,
	}
	doc.update(selection)
	target = same or reusable_draft(sheets, doc)
	if target:
		doc = frappe.get_doc(SHEET, target.name)
		doc.update(selection)
	else:
		doc.insert()
	doc.populate_from_attendance()
	doc.save()
	return doc.name


def open_sheet_of_period(sheets: list) -> str:
	"""Báo cáo / Soát công KHÔNG chọn ai mà phạm vi đã có bảng một phần → mở bảng đó, giữ nguyên danh
	sách của nó (sửa bằng nút "Lấy nhân viên" trên bảng). Trống bộ lọc nghĩa là "chưa chọn gì", không
	phải "lấy lại tất cả": ghi đè sẽ âm thầm đưa tài khoản đã bỏ quay lại bảng, còn dựng bảng cả phòng
	thứ hai thì vướng `check_duplicate`. Ưu tiên bảng nháp (còn sửa được), rồi bảng chốt mới nhất."""
	return next((s for s in sheets if s.docstatus == 0), sheets[0]).name


def reusable_draft(sheets: list, wanted_sheet) -> dict | None:
	"""Bảng NHÁP cùng phạm vi được ghi danh sách mới lên thay vì dựng bảng thứ hai:

	- bảng nháp cả phạm vi — nó vốn phủ mọi người trong phạm vi, và bảng một phần cũng không thể đứng
	  cạnh nó (`check_duplicate`), nên đây là chỗ duy nhất để đặt danh sách mới;
	- bảng nháp một phần CÓ NGƯỜI TRÙNG với danh sách mới — để nguyên thì bảng mới cũng không lưu được.

	Bảng nháp của những người KHÁC (không trùng ai) thì để yên: ghi đè nó là âm thầm gạt họ khỏi bảng
	mà người lập bảng ấy sắp ký."""
	drafts = [s for s in sheets if s.docstatus == 0]
	whole = next((s for s in drafts if not s.partial), None)
	if whole or not drafts:
		return whole
	wanted = wanted_sheet.selected_employees()
	members = sheet_members([s.name for s in drafts])
	return next((s for s in drafts if members[s.name] & wanted), None)
