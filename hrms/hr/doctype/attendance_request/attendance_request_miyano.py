# Copyright (c) 2026, Miyano Việt Nam.
"""Miyano — Yêu cầu chấm công (Attendance Request) mở lại: có DUYỆT + ghi mã công riêng.

Kênh này khác **Đơn xin nghỉ**: dành cho ngày nhân viên VẪN làm việc / phải tính có mặt — làm tại
nhà (WFH), quên/thiếu chấm công, ra ngoài công việc (on-duty), đi muộn/về sớm. **Không trừ quỹ phép,
tính đủ công.**

- **Duyệt bởi quản lý trực tiếp** (`reports_to` → user). Nhân viên tạo bản nháp; chỉ người duyệt /
  Nhân sự mới được submit (``guard_submit``) → đóng lỗ hổng cũ "ghi thẳng ra Attendance không qua
  duyệt" khiến kênh này từng bị khoá.
- **Mã công** (``set_attendance_request_code``): sau khi submit sinh Attendance, ghi
  ``custom_attendance_code`` theo ``reason`` (WFH→W, On Duty→CT, còn lại→X) qua ``db_set`` —
  THUẦN HIỂN THỊ, không đụng status/leave_type/half_day_status → **lương bất biến**.
"""

import frappe
from frappe import _
from frappe.utils import cint, getdate

# reason (giá trị native + các giá trị Miyano thêm) → mã công hiển thị trên bảng chấm công.
#
# QUY ƯỚC NGÔN NGỮ (chốt 2026-08-05): **giá trị LƯU và định danh trong code luôn là tiếng Anh; người
# dùng chỉ thấy tiếng Việt**, dịch ở lớp hiển thị qua `translations/vi.csv`. Ba giá trị Miyano thêm
# từng lưu thẳng tiếng Việt ("Làm việc từ xa"…) — đã đổi sang tiếng Anh 2026-08-05, lúc đó chưa bản
# ghi nào dùng chúng nên không phải di trú dữ liệu. Thêm lựa chọn mới sau này phải theo quy ước này:
# giá trị tiếng Anh ở đây + fixtures, bản dịch tiếng Việt trong vi.csv.
# Kênh này chỉ sinh ra ĐÚNG BA mã (HR chốt 2026-08-05): W, CT, X — đều là ngày ĐI LÀM, đủ công.
# Nghỉ (phép/ốm/không lương) đi đường Đơn xin nghỉ, không phải đường này.
REASON_TO_CODE = {
	"Work From Home": "W",  # làm tại nhà
	"On Duty": "CT",  # đi công tác → tái dùng mã CT có sẵn
	# "Làm việc từ xa": vẫn làm đủ ngày nhưng không ngồi văn phòng cả ngày (ví dụ chiều đi gặp khách
	# hàng). Khác "làm tại nhà" ở chỗ không cố định một nơi, nên mang mã X (đi làm đủ công) chứ
	# không phải W — bảng chấm công đọc là một ngày công bình thường.
	"Remote Work": "X",
	"Missed Punch": "X",  # quên chấm công
	"Late Or Early Leave": "X",  # đi muộn / về sớm
}
DEFAULT_CODE = "X"  # reason lạ / trống → coi như đi làm đủ công
WORK_CODE = "X"  # buổi còn lại của ngày nửa buổi
APPROVER_BYPASS_ROLES = {"HR Manager", "HR User", "System Manager"}


# --- duyệt bởi quản lý trực tiếp ---------------------------------------------------------------
def set_default_approver(doc, method=None):
	"""``before_insert``/``validate``: điền người duyệt = quản lý trực tiếp (``reports_to`` → user)
	nếu để trống. Không ghi đè khi đã chọn tay."""
	if doc.get("custom_approver") or not doc.get("employee"):
		return
	reports_to = frappe.db.get_value("Employee", doc.employee, "reports_to")
	if reports_to:
		approver = frappe.db.get_value("Employee", reports_to, "user_id")
		if approver:
			doc.custom_approver = approver


def assign_to_approver(doc, method=None):
	"""``after_insert``: giao ToDo cho người duyệt (không tạo trùng ToDo Open) — như Công Tác."""
	approver = doc.get("custom_approver")
	if not approver:
		return
	if frappe.get_all(
		"ToDo",
		filters={
			"reference_type": "Attendance Request",
			"reference_name": doc.name,
			"allocated_to": approver,
			"status": "Open",
		},
		limit=1,
	):
		return
	from frappe.desk.form.assign_to import add as assign_add

	try:
		assign_add(
			{
				"assign_to": [approver],
				"doctype": "Attendance Request",
				"name": doc.name,
				"description": _("Duyệt yêu cầu chấm công {0} ({1})").format(
					doc.name, doc.get("reason") or ""
				),
			}
		)
	except frappe.exceptions.DuplicateEntryError:
		pass


def is_authorized_approver(doc) -> bool:
	"""Người dùng hiện tại có quyền duyệt phiếu này không (người duyệt được chỉ định, hoặc Nhân sự)."""
	user = frappe.session.user
	if user == "Administrator":
		return True
	if APPROVER_BYPASS_ROLES & set(frappe.get_roles(user)):
		return True
	return bool(doc.get("custom_approver")) and user == doc.get("custom_approver")


def guard_submit(doc, method=None):
	"""``before_submit``: chỉ người duyệt (quản lý trực tiếp) hoặc Nhân sự mới được duyệt.

	Tha khi ``frappe.flags.in_test`` — 10 test upstream của Attendance Request tạo+submit phiếu; chặn
	cứng sẽ phá chúng (CLAUDE.md: không fork hành vi upstream đã test). Logic quyền vẫn kiểm được qua
	``is_authorized_approver`` và test toggling flags."""
	if frappe.flags.in_test:
		return
	if not is_authorized_approver(doc):
		frappe.throw(
			_("Chỉ người duyệt ({0}) hoặc Nhân sự mới được duyệt yêu cầu chấm công này.").format(
				doc.get("custom_approver") or _("chưa chỉ định")
			),
			title=_("Không có quyền duyệt"),
		)


# --- ăn trưa theo câu trả lời của người nộp (HR chốt 2026-12-07) --------------------------------
# Quên chấm công / đi muộn-về sớm: dấu chấm thiếu hoặc lệch giờ trưa, nên luật tự động (dấu vào-ra
# phủ giờ nghỉ trưa) đoán sai — vào 13:00 thì ra "không ăn" dù thực tế có ăn. Người nộp BẮT BUỘC trả
# lời "Có ăn trưa?"; duyệt đơn thì câu trả lời ghi vào ô "Ăn trưa" (`custom_lunch_override`) của ngày
# công — ô chọn tay mà luật tự động không đè. Làm tại nhà / công tác / từ xa không ăn ở công ty nên
# không hỏi. Chỉ đổi số buổi ăn trưa, không đổi số công.
LUNCH_QUESTION_REASONS = ("Missed Punch", "Late Or Early Leave")
LUNCH_FIELD = "custom_had_lunch"


def lunch_field_ready() -> bool:
	"""Field đã lên site chưa. Code có thể chạy trước migrate (restart sớm) — lúc đó không ai điền
	được ô này, chặn thì mọi đơn quên chấm công / đi muộn đều kẹt."""
	return frappe.get_meta("Attendance Request").has_field(LUNCH_FIELD)


def lunch_answer(doc) -> str | None:
	"""Câu trả lời "Có"/"Không" sẽ ghi lên ngày công; None khi lý do không hỏi hoặc chưa trả lời."""
	from hrms.vn_payroll.lunch import LUNCH_OVERRIDE_NO, LUNCH_OVERRIDE_YES

	if doc.get("reason") not in LUNCH_QUESTION_REASONS:
		return None
	answer = doc.get(LUNCH_FIELD)
	return answer if answer in (LUNCH_OVERRIDE_YES, LUNCH_OVERRIDE_NO) else None


def require_lunch_answer(doc, method=None):
	"""``validate``: hai lý do kia phải trả lời ăn trưa; lý do khác thì bỏ câu trả lời còn sót (đổi lý
	do sau khi đã chọn) để nó không bao giờ được ghi lên ngày công."""
	if doc.get("reason") not in LUNCH_QUESTION_REASONS:
		if doc.get(LUNCH_FIELD):
			doc.set(LUNCH_FIELD, None)
		return
	if lunch_field_ready() and not lunch_answer(doc):
		frappe.throw(
			_('Hãy chọn buổi đó bạn có ăn trưa ở công ty không (ô "Có ăn trưa?").'),
			title=_("Thiếu thông tin ăn trưa"),
		)


def release_lunch_answer(doc, method=None):
	"""``before_cancel``: huỷ đơn thì trả ô "Ăn trưa" của các ngày công về "Tự động" — câu trả lời
	không còn đơn nào đứng sau nữa, và ngày công huỷ rồi sửa lại (amend) sẽ chép nguyên ô đó theo.
	Ngày HR đã chọn tay khác đi SAU khi duyệt thì giữ — đó là quyết định của HR, không phải của đơn."""
	from hrms.vn_payroll.lunch import LUNCH_OVERRIDE_AUTO, refresh_lunch_flag

	answer = lunch_answer(doc)
	if not answer:
		return
	for name in frappe.get_all(
		"Attendance",
		filters={"attendance_request": doc.name, "docstatus": 1, "custom_lunch_override": answer},
		pluck="name",
	):
		frappe.db.set_value(
			"Attendance", name, "custom_lunch_override", LUNCH_OVERRIDE_AUTO, update_modified=False
		)
		refresh_lunch_flag(name)


# --- mã công (thuần hiển thị, payroll-neutral) --------------------------------------------------
UNPAID_CODE = "K"  # nửa còn lại KHÔNG làm → nghỉ không lương (native half_day_status="Absent" trừ 0.5)

# Giá trị của `custom_half_day_session` (custom field, fixtures). Chỉ hai buổi; mặc định "Sáng".
MORNING, AFTERNOON = "Sáng", "Chiều"


def works_other_half_of_leave(doc, date) -> bool:
	"""Đơn nửa ngày này rơi vào buổi CÒN LẠI của đơn nghỉ nửa ngày đã duyệt (sáng nghỉ không lương,
	chiều làm remote). Upstream bỏ qua mọi ngày có đơn nghỉ — kể cả nửa ngày — nên đơn bị chặn và
	nửa đi làm không có giấy tờ nào. Trùng đúng buổi đã nghỉ, hoặc đơn nghỉ cả ngày → vẫn bỏ qua."""
	if not (cint(doc.get("half_day")) and getdate(doc.get("half_day_date")) == getdate(date)):
		return False
	leaves = frappe.get_all(
		"Leave Application",
		filters={
			"employee": doc.employee,
			"docstatus": 1,
			"status": "Approved",
			"from_date": ("<=", date),
			"to_date": (">=", date),
		},
		fields=["half_day", "half_day_date", "custom_half_day_period"],
	)
	session = doc.get("custom_half_day_session") or MORNING
	return bool(leaves) and all(
		cint(la.half_day)
		and getdate(la.half_day_date) == getdate(date)
		and la.custom_half_day_period
		and la.custom_half_day_period != session
		for la in leaves
	)


def release_leave_day(att) -> None:
	"""Huỷ Yêu cầu chấm công trên ngày ĐÃ có đơn nghỉ: ngày công là của đơn nghỉ, không huỷ theo —
	chỉ gỡ liên kết và trả "Giờ làm" về giờ có mặt thật (phần làm theo đơn không còn)."""
	from hrms.hr.working_hours import get_lunch_window_map, presence_hours

	lunch_start, lunch_end = get_lunch_window_map().get(att.shift or "", (None, None))
	frappe.db.set_value(
		"Attendance",
		att.name,
		{
			"attendance_request": None,
			"working_hours": presence_hours(
				att.in_time, att.out_time, att.attendance_date, lunch_start, lunch_end
			),
		},
	)


def other_half_status(att) -> str:
	"""`half_day_status` của nửa KHÔNG thuộc đơn nửa ngày, suy từ ngày công đang có.

	Có giờ vào/ra và ngày đó là ngày đi làm (Present / Half Day) → lượt chấm đã chứng minh nửa kia
	có làm → ``Present``. Còn lại (chưa có lượt chấm, hoặc lượt chấm bị chấm Vắng) → ``Absent``,
	đúng như upstream: chỉ làm nửa ngày theo đơn, nửa kia không lương."""
	worked = att.get("in_time") and att.get("out_time") and att.get("status") in ("Present", "Half Day")
	return "Present" if worked else "Absent"


def set_attendance_request_code(doc, method=None):
	"""``on_submit``: sau khi upstream ``create_attendance_records`` sinh/cập nhật Attendance, ghi mã
	công theo ``reason`` (WFH→W, On Duty→CT, còn lại→X) lên các Attendance của phiếu này.

	THUẦN HIỂN THỊ: chỉ ghi ``custom_attendance_code``/``custom_morning_code``/``custom_afternoon_code``
	qua ``db_set`` — KHÔNG đụng ``status``/``leave_type``/``half_day_status`` → lương bất biến. Ghi đè
	mã mà bridge reverse-derive từ status (vd status "Work From Home" mặc định ra CT → sửa thành W).

	Ngày nửa buổi: buổi yêu cầu = mã reason; buổi còn lại suy TỪ half_day_status native (đúng payroll) —
	đã hiện diện (Present) → X ⇒ **W/X (đi làm đủ, cả ngày trả lương)**; chưa (Absent, native trừ 0.5) →
	K ⇒ **W/K (chỉ làm nửa ngày, nửa kia không lương)**."""
	# Số công phải ghi kèm mã: khi ngày đó ĐÃ có bản ghi (Vắng do auto-attendance), upstream đi nhánh
	# `db_set` nên cầu nối không chạy và `custom_work_credit` nằm nguyên ở 0.0 của mã `V` — form Ngày
	# công hiện "Công = 0" cho một ngày đi công tác. Dùng chung `paid_credit` như cầu nối và bộ đồng
	# bộ (`work_credit`), không chép luật sang đây.
	from hrms.hr.doctype.leave_application.leave_attendance_code import work_credit
	from hrms.vn_payroll.lunch import refresh_lunch_flag

	code = REASON_TO_CODE.get(doc.get("reason"), DEFAULT_CODE)
	lunch = lunch_answer(doc)
	is_half = cint(doc.get("half_day")) and doc.get("half_day_date")
	half_date = getdate(doc.get("half_day_date")) if is_half else None

	for att in frappe.get_all(
		"Attendance",
		filters={"attendance_request": doc.name, "docstatus": ["<", 2]},
		fields=[
			"name",
			"employee",
			"attendance_date",
			"half_day_status",
			"shift",
			"in_time",
			"out_time",
			"leave_type",
		],
	):
		if att.leave_type:
			# Nửa kia là ĐƠN NGHỈ: mã / số công thuộc đơn nghỉ (token 1/2K, 1/2P — quy ước 2026-07-28),
			# đơn này chỉ thêm giờ làm của buổi làm theo đơn.
			vals = {}
		elif is_half and getdate(att.attendance_date) == half_date:
			# buổi còn lại: hiện diện đủ → X (đủ công); không → K không lương (chỉ làm nửa ngày). Khớp
			# đúng cách payroll xử lý half_day_status (chỉ Absent mới trừ 0.5) nên bảng công ↔ lương nhất quán.
			other = WORK_CODE if att.half_day_status == "Present" else UNPAID_CODE
			# Buổi nào được yêu cầu là do NGƯỜI NỘP chọn (`custom_half_day_session`). Trước 2026-08-05
			# luôn gán mã vào buổi SÁNG, nên đơn xin nửa ngày chiều bị ghi ngược buổi trên bảng công.
			vals = {
				"custom_attendance_code": None,
				**(
					{"custom_morning_code": other, "custom_afternoon_code": code}
					if doc.get("custom_half_day_session") == AFTERNOON
					else {"custom_morning_code": code, "custom_afternoon_code": other}
				),
				"custom_work_credit": (work_credit(code) + work_credit(other)) * 0.5,
			}
		else:
			vals = {
				"custom_attendance_code": code,
				"custom_morning_code": None,
				"custom_afternoon_code": None,
				"custom_work_credit": work_credit(code),
			}
		if hours := off_site_working_hours(doc, att):
			vals["working_hours"] = hours
		if lunch:
			vals["custom_lunch_override"] = lunch  # người nộp đã nói rõ, quản lý đã duyệt
		for field, value in vals.items():
			frappe.db.set_value("Attendance", att.name, field, value, update_modified=False)
		# Mã vừa đổi bằng `db_set` → cờ ăn trưa phải theo mã MỚI (quên chấm công được công nhận thì
		# có ăn trưa; làm tại nhà / công tác thì không).
		refresh_lunch_flag(att.name)


def off_site_working_hours(doc, att) -> float | None:
	"""Ô "Giờ làm" của ngày theo đơn: giờ có mặt thật + phần đơn phủ x giờ ca (user chốt 2026-10-29 —
	vẫn làm việc, chỉ không chấm công ở văn phòng). None khi đơn không đổi giờ (đi muộn / về sớm giữ
	giờ thật). Cùng luật với báo cáo giờ làm (`working_hours.day_hours`)."""
	from hrms.hr.working_hours import (
		ShiftHours,
		day_hours,
		get_lunch_window_map,
		off_site_fraction,
		presence_hours,
	)

	if not off_site_fraction(att.attendance_date, doc):
		return None
	lunch_start, lunch_end = get_lunch_window_map().get(att.shift or "", (None, None))
	presence = presence_hours(att.in_time, att.out_time, att.attendance_date, lunch_start, lunch_end)
	row = frappe._dict(att, attendance_request=doc.name)
	return day_hours(row, presence, {doc.name: doc}, ShiftHours())


def approved_request_for(employee: str, date) -> str | None:
	"""Tên Yêu cầu chấm công ĐÃ DUYỆT phủ ngày này, hoặc None."""
	return frappe.db.get_value(
		"Attendance Request",
		{
			"employee": employee,
			"docstatus": 1,
			"from_date": ["<=", date],
			"to_date": [">=", date],
		},
		"name",
	)


def reapply_attendance_request(employee: str, date) -> str | None:
	"""Dựng lại ngày công từ Yêu cầu chấm công đã duyệt. Trả tên yêu cầu nếu có dựng, None nếu không.

	Yêu cầu chấm công chỉ ghi ra Attendance ĐÚNG MỘT LẦN, lúc submit. Sau đó bất kỳ lần nào ngày
	công được dựng lại — chạy công cụ rebuild, HR huỷ rồi chấm lại, bản ghi bị xoá — auto-attendance
	thấy ngày trống là chấm **Vắng**, vì `get_dates_for_attendance` chỉ trừ ngày lễ và ngày đã có
	bản ghi, không hề hỏi Yêu cầu chấm công. Người lao động có đơn WFH đã duyệt mà vẫn bị ghi vắng.

	Hàm này để auto-attendance hỏi lại trước khi chấm vắng: có đơn đã duyệt thì dựng lại đúng ngày
	công đó (WFH / on-duty / quên chấm) thay vì chấm vắng. Dùng chính `create_or_update_attendance`
	của Yêu cầu chấm công nên không đẻ ra đường ghi thứ hai.
	"""
	name = approved_request_for(employee, date)
	if not name:
		return None

	doc = frappe.get_doc("Attendance Request", name)
	if not doc.should_mark_attendance(date):
		return None  # ngày lễ / đang nghỉ phép — chính đơn cũng không chấm ngày này

	doc.create_or_update_attendance(date)
	set_attendance_request_code(doc)
	return name
