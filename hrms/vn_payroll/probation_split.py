# Copyright (c) 2026, Miyano Việt Nam.
"""Tách 2 phiếu lương khi chuyển thử việc → chính thức GIỮA tháng (spec probation-split-payslips).

ERPNext chỉ cho một cơ cấu lương mỗi phiếu, và cơ cấu đó phải hiệu lực từ đầu kỳ. Tháng nhân viên
hết thử việc vì thế được lập thành HAI phiếu thật:

    đoạn A = [đầu kỳ, D-1]  — cơ cấu Thử việc   (SSA hiệu lực ngày D-1)
    đoạn B = [D, cuối kỳ]   — cơ cấu chính thức (SSA hiệu lực ngày D, bắt đầu đúng ngày D)

với D = ``Employee.final_confirmation_date`` (nhãn "Confirmation Date" — nơi HR ghi ngày chính thức).
Mỗi phiếu đọc cấu hình từ SSA của đoạn mình; công chuẩn vẫn là của cả tháng (xem
``salary_slip_hook.set_working_days``).

Mọi điểm chạm (Payroll Entry, nút tạo phiếu của Bảng Công Tháng, hook phiếu lương, cổng bảng công,
Additional Salary) hỏi module này — một chỗ trả lời "tháng này có tách không, tách ra sao".
"""

import frappe
from frappe import _
from frappe.utils import add_days, formatdate, get_first_day, get_last_day, getdate

from hrms.vn_payroll.setup_mvl import salary_type_of

PROBATION = "Thử việc"
OFFICIAL = "Chính thức"


def period_bounds(day) -> tuple:
	"""Kỳ lương chứa ``day``. Mọi cơ cấu MVL đều Monthly nên kỳ = tháng dương lịch."""
	day = getdate(day)
	return getdate(get_first_day(day)), getdate(get_last_day(day))


def assignment_on(employee: str, day):
	"""SSA đã submit hiệu lực ngày ``day``: ``from_date ≤ day`` mới nhất — đúng thứ tự ERPNext chọn."""
	rows = frappe.get_all(
		"Salary Structure Assignment",
		filters={"employee": employee, "docstatus": 1, "from_date": ["<=", getdate(day)]},
		fields=["name", "salary_structure", "from_date"],
		order_by="from_date desc, creation desc",
		limit=1,
	)
	return rows[0] if rows else None


def type_on(employee: str, day) -> str | None:
	ssa = assignment_on(employee, day)
	return salary_type_of(ssa.salary_structure) if ssa else None


def confirmation_date(employee: str):
	value = frappe.db.get_value("Employee", employee, "final_confirmation_date")
	return getdate(value) if value else None


def split_date(employee: str, period_start, period_end):
	"""Ngày chính thức D nếu kỳ này phải tách 2 phiếu, ngược lại None.

	Tách khi D nằm trong (đầu kỳ, cuối kỳ], nhân viên đã vào làm trước D, và ngày trước D đang là Thử
	việc HOẶC ngày D đã là Chính thức. Vế "hoặc" để bắt cả cấu hình sai (thiếu một trong hai bản phân
	bổ) — `validate_split_setup` sẽ nói rõ thiếu gì thay vì im lặng lập một phiếu cả tháng."""
	d = confirmation_date(employee)
	if not d or not (getdate(period_start) < d <= getdate(period_end)):
		return None
	joining, relieving = frappe.db.get_value("Employee", employee, ["date_of_joining", "relieving_date"])
	if joining and getdate(joining) >= d:
		return None  # vào làm thẳng chính thức — không có ngày thử việc nào trong kỳ
	if relieving and getdate(relieving) < d:
		return None  # nghỉ việc ngay trong thử việc — không có ngày chính thức nào trong kỳ
	if type_on(employee, add_days(d, -1)) == PROBATION or type_on(employee, d) == OFFICIAL:
		return d
	return None


def segments(employee: str, period_start, period_end) -> list | None:
	"""``[(đầu kỳ, D-1), (D, cuối kỳ)]`` khi kỳ phải tách, ngược lại None."""
	d = split_date(employee, period_start, period_end)
	if not d:
		return None
	return [(getdate(period_start), getdate(add_days(d, -1))), (d, getdate(period_end))]


def validate_split_setup(employee: str, period_start, period_end) -> None:
	"""Chặn cấu hình không lập được 2 phiếu đúng, với lỗi nói rõ việc HR cần làm (spec D2).

	Hai yêu cầu dưới đây cùng ép SSA chính thức bắt đầu ĐÚNG ngày D — ngày trên SSA và Confirmation
	Date phải là một (HR chốt 2026-12-01: "lấy các công thức và ngày trong SSA")."""
	d = split_date(employee, period_start, period_end)
	if not d:
		return
	name = frappe.db.get_value("Employee", employee, "employee_name") or employee
	day_before = add_days(d, -1)

	official = assignment_on(employee, d)
	if not official or salary_type_of(official.salary_structure) == PROBATION:
		later = frappe.get_all(
			"Salary Structure Assignment",
			filters={
				"employee": employee,
				"docstatus": 1,
				"from_date": ["between", [add_days(d, 1), getdate(period_end)]],
			},
			fields=["name", "from_date"],
			order_by="from_date asc",
			limit=1,
		)
		if later:
			frappe.throw(
				_(
					"Nhân viên {0} có Confirmation Date (ngày chính thức) là {1} nhưng bản phân bổ cơ cấu "
					"chính thức {2} lại bắt đầu từ {3}. Hai ngày này phải trùng nhau: sửa Confirmation "
					"Date, hoặc huỷ {2} và tạo lại bản phân bổ bắt đầu từ {1}."
				).format(frappe.bold(name), formatdate(d), later[0].name, formatdate(later[0].from_date)),
				title=_("Ngày chính thức không khớp"),
			)
		frappe.throw(
			_(
				"Nhân viên {0} chính thức từ {1} (Confirmation Date) nhưng chưa có bản phân bổ cơ cấu chính "
				"thức hiệu lực từ {1}. Hãy tạo và submit Salary Structure Assignment cơ cấu chính thức với "
				"From Date = {1}."
			).format(frappe.bold(name), formatdate(d)),
			title=_("Thiếu bản phân bổ chính thức"),
		)

	probation = assignment_on(employee, day_before)
	if not probation or salary_type_of(probation.salary_structure) != PROBATION:
		frappe.throw(
			_(
				"Nhân viên {0} chính thức từ {1}, nên các ngày trước {1} phải dùng bản phân bổ cơ cấu Thử "
				"việc. Đang hiệu lực ngày {2} là {3} (cơ cấu {4}, từ {5}). Hãy huỷ bản đó và tạo bản phân "
				"bổ cơ cấu chính thức bắt đầu từ {1}."
			).format(
				frappe.bold(name),
				formatdate(d),
				formatdate(day_before),
				probation.name if probation else "-",
				probation.salary_structure if probation else "-",
				formatdate(probation.from_date) if probation else "-",
			),
			title=_("Sai bản phân bổ giai đoạn thử việc"),
		)


def missing_assignment_hint(employee: str, start, end) -> str:
	"""Gợi ý nối vào lỗi gốc ERPNext "Please assign a Salary Structure…" khi nguyên nhân là một bản
	phân bổ bắt đầu GIỮA kỳ (đúng ca HR gặp tháng 11/2026). Trả "" nếu không nhận ra ca này.

	Form Salary Slip gọi ``get_emp_and_working_day_details`` TRƯỚC ``before_validate``, nên khi HR đã
	điền Confirmation Date thì lỗi gốc vẫn nổ trên form — lúc đó chỉ cần nói 2 cặp ngày phải lập."""
	parts = segments(employee, *period_bounds(start))
	if parts:
		(a_start, a_end), (d, b_end) = parts
		return _(
			"Nhân viên chính thức từ {0} (Confirmation Date) nên kỳ lương này phải lập 2 phiếu: {1} – {2} "
			"(thử việc) và {0} – {3} (chính thức). Payroll Entry tự tách; lập tay thì đặt Từ ngày / Đến "
			"ngày theo đúng hai cặp ngày trên."
		).format(formatdate(d), formatdate(a_start), formatdate(a_end), formatdate(b_end))
	mid = frappe.get_all(
		"Salary Structure Assignment",
		filters={
			"employee": employee,
			"docstatus": 1,
			"from_date": ["between", [add_days(getdate(start), 1), getdate(end)]],
		},
		fields=["name", "salary_structure", "from_date"],
		order_by="from_date asc",
		limit=1,
	)
	if not mid:
		return ""
	ssa = mid[0]
	return _(
		"Bản phân bổ {0} (cơ cấu {1}) bắt đầu từ {2}, giữa kỳ lương. Nếu đây là ngày chính thức: điền "
		"Confirmation Date = {2} trong hồ sơ nhân viên rồi lập lương qua Payroll Entry — hệ thống tự "
		"tách 2 phiếu — hoặc lập tay 2 phiếu (thử việc đến {3}, chính thức từ {2})."
	).format(
		ssa.name, ssa.salary_structure, formatdate(ssa.from_date), formatdate(add_days(ssa.from_date, -1))
	)


def slip_segment(doc) -> int | None:
	"""0 = phiếu đoạn thử việc, 1 = phiếu đoạn chính thức, None = không phải phiếu đoạn.

	Phiếu đoạn = phiếu có ngày ĐÚNG BẰNG một đoạn của tháng tách. Phiếu ngày tuỳ ý khác (không phủ qua
	D) không phải phiếu đoạn và đi đường cũ."""
	if not (doc.get("employee") and doc.get("start_date") and doc.get("end_date")):
		return None
	period_start, period_end = period_bounds(doc.start_date)
	parts = segments(doc.employee, period_start, period_end)
	key = (getdate(doc.start_date), getdate(doc.end_date))
	return parts.index(key) if parts and key in parts else None


def before_validate(doc, method=None):
	"""Hook ``before_validate`` của Salary Slip — chạy TRƯỚC controller, vì chính controller nổ lỗi
	"Please assign a Salary Structure…" khi phiếu cả tháng gặp bản phân bổ bắt đầu giữa kỳ.

	- Phiếu không đúng một trong hai đoạn (phủ qua ngày chính thức, hay lệch ngày) → chặn, nêu đúng hai
	  cặp ngày phải lập.
	- Phiếu đoạn → kiểm cấu hình hai bản phân bổ (``validate_split_setup``)."""
	if not (doc.get("employee") and doc.get("start_date") and doc.get("end_date")):
		return
	period_start, period_end = period_bounds(doc.start_date)
	parts = segments(doc.employee, period_start, period_end)
	if not parts:
		return
	start, end = getdate(doc.start_date), getdate(doc.end_date)
	(a_start, a_end), (d, b_end) = parts
	if (start, end) not in parts:
		# phủ qua D, hoặc lệch đoạn (gõ nhầm ngày): phiếu không khớp đoạn nào sẽ lấy công chuẩn = số
		# ngày của chính nó → trả cả tháng cho một phần tháng. Tháng tách chỉ nhận đúng 2 cặp ngày.
		name = doc.get("employee_name") or frappe.db.get_value("Employee", doc.employee, "employee_name")
		frappe.throw(
			_(
				"Nhân viên {0} chính thức từ {1} (Confirmation Date) nên kỳ lương này phải lập 2 phiếu: "
				"{2} – {3} (thử việc) và {1} – {4} (chính thức). Payroll Entry tự tách; lập tay thì sửa "
				"Từ ngày / Đến ngày theo đúng hai cặp ngày trên."
			).format(
				frappe.bold(name or doc.employee),
				formatdate(d),
				formatdate(a_start),
				formatdate(a_end),
				formatdate(b_end),
			),
			title=_("Kỳ lương phải tách 2 phiếu"),
		)
	validate_split_setup(doc.employee, period_start, period_end)


def check_official_before_confirmation(doc, method=None):
	"""Hook ``validate``: phiếu cơ cấu Chính thức cho kỳ nằm trọn TRƯỚC ngày chính thức → chặn.

	Đây là cấu hình blend cũ (một bản phân bổ Chính thức từ ngày vào làm + Confirmation Date về sau),
	trước đây trả hệ số 0,85 cho những ngày đó. Blend đã gỡ; để im thì phiếu lặng lẽ lên 1,0."""
	if salary_type_of(doc.get("salary_structure")) != OFFICIAL:
		return
	d = confirmation_date(doc.employee)
	if not d or getdate(doc.end_date) >= d:
		return
	name = doc.get("employee_name") or doc.employee
	frappe.throw(
		_(
			"Nhân viên {0} chính thức từ {1} (Confirmation Date), nên kỳ {2} – {3} còn là thử việc và phải "
			"dùng bản phân bổ cơ cấu Thử việc, không phải cơ cấu {4}. Hãy tạo bản phân bổ Thử việc cho giai "
			"đoạn trước {1} và bản phân bổ chính thức bắt đầu từ {1}."
		).format(
			frappe.bold(name),
			formatdate(d),
			formatdate(doc.start_date),
			formatdate(doc.end_date),
			doc.salary_structure,
		),
		title=_("Kỳ lương trước ngày chính thức"),
	)
