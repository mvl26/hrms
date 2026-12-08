# Copyright (c) 2026, Miyano Việt Nam.
"""Bảng chấm công tháng — read-only monthly timekeeping sheet.

Pivots by employee x day-of-month. Each cell is the mã công for that day:
- a real Attendance record → its code (or morning/afternoon codes, e.g. "X/P");
- otherwise a calendar marker derived (NOT stored) from the employee's data:
  `-` on a weekly-off (rest day) or after the relieving date, `NL` on a public holiday.

Totals columns sum per category: Công = actual worked công (Σ work_fraction), and the unworked
remainder of each half goes to that code's own category — or to Vắng when the code is itself a
"Công" code that only covers half a day (1/2X), so every attended day still adds up to a full công.
Read-only: never writes, so it is safe against payroll and existing data.
"""

import json
import unicodedata
from calendar import monthrange
from datetime import date

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate
from frappe.utils.nestedset import get_descendants_of

from hrms.hr.attendance_legend import legend_html
from hrms.hr.work_schedule import scheduled_days_map
from hrms.hr.working_hours import avg_office_hours, format_hours_hm, office_hours_map

Filters = frappe._dict

# display-only markers derived from the calendar, not Attendance Code master records
MARKER_TERMINATED = "-"  # after relieving_date — HR convention: rest-day dash
MARKER_NOT_JOINED = "-"  # before date_of_joining — same dash: chưa thuộc biên chế ngày đó
MARKER_WEEKLY_OFF = "-"  # nghỉ hàng tuần (CN/T7) — HR convention: rest-day dash
MARKER_HOLIDAY = "NL"  # ngày nghỉ lễ có lương — kept distinct so paid holidays stay visible

# Loại nhận phần không đi làm của một mã thuộc loại "Công" (mã V cũng thuộc loại này)
CATEGORY_UNEXCUSED = "Vắng"

# Nghỉ kết hôn có cột RIÊNG (HR chốt 2026-08-04) dù cùng loại "Việc riêng" với nghỉ con kết hôn (R1)
# và nghỉ tang (R2). Tách theo MÃ chứ không theo loại: đổi `category` của KH sẽ kéo theo màu ô và
# mọi nơi khác đang gom theo loại. Đây là ngoại lệ có chủ đích, khai báo một chỗ.
BUCKET_MARRIAGE = "Nghỉ kết hôn"
CODE_OWN_BUCKET = {"KH": BUCKET_MARRIAGE}

# Thứ trong tuần theo lối viết của bảng chấm công VN. `date.weekday()`: 0 = thứ Hai … 6 = Chủ nhật.
WEEKDAY_LABELS = ("T2", "T3", "T4", "T5", "T6", "T7", "CN")

# Sắp xếp nhân viên trên bảng công. Một bộ chuỗi dùng chung cho bộ lọc report (JS), trang Soát công
# và trường `sort_by` của Bảng Công Tháng — `test_sort_options_are_one_list_for_every_screen` giữ ba
# nơi khớp nhau. "Họ và tên" là thứ tự xưa nay (ORDER BY employee_name) nên là mặc định.
SORT_FULL_NAME = "Họ và tên"
SORT_GIVEN_NAME = "Tên"  # tên gọi kiểu Việt: chữ CUỐI của họ tên
SORT_EMPLOYEE_ID = "Mã nhân viên"
SORT_DEPARTMENT = "Phòng ban"
SORT_PICKED = "Thứ tự đã chọn"  # đúng thứ tự trong bộ lọc "Nhân viên"
SORT_OPTIONS = (SORT_FULL_NAME, SORT_GIVEN_NAME, SORT_EMPLOYEE_ID, SORT_DEPARTMENT, SORT_PICKED)

# Nghỉ lễ hưởng lương — suy từ Holiday List (không phải Attendance Code), đếm riêng một cột
CATEGORY_HOLIDAY = "Nghỉ lễ"

# "Tổng công" = SỐ NGÀY ĐƯỢC TRẢ LƯƠNG (đi làm + mọi nghỉ có lương: P/Ô/Cô/TS/T/NB/N). Cột chủ đạo,
# in đậm. KHÔNG gồm Vắng / Không lương (không lương) và Nghỉ lễ (đếm riêng nếu cần).
TOTAL_PAID = "Tổng công"

# Cột tổng hợp hiển thị trên report. Nghỉ bù do công ty trả nên đã gộp vào Tổng công; Ốm và Thai
# sản KHÔNG gộp (BHXH chi trả — xem `is_paid_leave`) nên phải có cột riêng, nếu không số ngày đó
# biến mất khỏi mọi cột tổng. Vắng/Nghỉ lễ chỉ còn ký hiệu trong lưới.
REPORT_CATEGORIES = [
	("Phép", "Phép năm"),
	("Ốm", "Ốm / chăm con ốm"),
	("Thai sản", "Thai sản"),
	("TNLĐ", "TNLĐ"),  # nhãn ngắn: cột hẹp, "Tai nạn lao động" phải xuống 2-3 dòng
	(BUCKET_MARRIAGE, "Nghỉ kết hôn"),
	("Việc riêng", "Nghỉ riêng"),
	("Không lương", "Không lương"),
]


# ── Mã màu bảng công (THUẦN HIỂN THỊ) ────────────────────────────────────────────────────────
# Một nguồn màu duy nhất: report on-screen (formatter JS) và print format (Jinja) đều suy màu từ đây.
# Không đụng dữ liệu/status/payroll — chỉ tô nền để trạng thái mỗi ngày đọc được bằng mắt.

# category của Attendance Code → state màu. Mã có work_fraction ∈ (0,1) (1/2P, 1/2K, 1/2X) được
# xử lý riêng thành "half" TRƯỚC khi tra bảng này, nên ở đây chỉ cần map theo category.
CATEGORY_STATE = {
	"Công": "work",
	# Phép năm dùng chung state (và màu tím) với 1/2P: nghỉ phép là nghỉ phép, cả ngày hay nửa ngày
	# thì nhìn phải giống nhau. `1/2P` vốn đã rơi vào "half" qua nhánh work_fraction ở `day_state`,
	# nên map này chỉ đổi màu của đúng mã `P` — không mã nào khác mang category "Phép".
	"Phép": "half",
	"Việc riêng": "leave",  # nghỉ hiếu hỉ có lương — giữ vàng riêng, KHÔNG theo màu phép năm
	"Ốm": "sick",
	"Thai sản": "sick",
	"TNLĐ": "sick",
	"Nghỉ bù": "comp",
	"Không lương": "unpaid",
	"Vắng": "absent",
	CATEGORY_HOLIDAY: "holiday",  # "Nghỉ lễ" — marker lịch, không phải Attendance Code
}

# state → nhãn chú giải + màu nền/chữ (cặp cho nền sáng & nền tối của Desk). Thứ tự = thứ tự chú giải.
STATE_STYLE = {
	# nhãn hằng số ở module level: bọc _() sẽ đóng băng bản dịch lúc import; dịch tại nơi render
	"work": {  # nosemgrep
		"label": "Đi làm đủ / công tác",
		"bg": "#d9efdc",
		"fg": "#1d6b34",
		"bg_dark": "#1f3a2a",
		"fg_dark": "#83dc9d",
	},
	# nhãn hằng số ở module level: bọc _() sẽ đóng băng bản dịch lúc import; dịch tại nơi render
	"half": {  # nosemgrep
		"label": "Nghỉ phép / Làm nửa ngày",
		"bg": "#e8dcf7",
		"fg": "#6b3fb0",
		"bg_dark": "#312145",
		"fg_dark": "#c6aaf2",
	},
	# nhãn hằng số ở module level: bọc _() sẽ đóng băng bản dịch lúc import; dịch tại nơi render
	"leave": {  # nosemgrep
		"label": "Việc riêng",
		"bg": "#fbedc4",
		"fg": "#8a6410",
		"bg_dark": "#3d3416",
		"fg_dark": "#e8ca6b",
	},
	# nhãn hằng số ở module level: bọc _() sẽ đóng băng bản dịch lúc import; dịch tại nơi render
	# nosemgrep
	"sick": {
		"label": "Ốm / thai sản / TNLĐ",
		"bg": "#fbe0cc",
		"fg": "#a54e18",
		"bg_dark": "#3f2a19",
		"fg_dark": "#f2ac7c",
	},
	# nhãn hằng số ở module level: bọc _() sẽ đóng băng bản dịch lúc import; dịch tại nơi render
	# nosemgrep
	"absent": {
		"label": "Vắng",
		"bg": "#f7d3d3",
		"fg": "#b32626",
		"bg_dark": "#3f2020",
		"fg_dark": "#f28d8d",
	},  # nosemgrep
	# nhãn hằng số ở module level: bọc _() sẽ đóng băng bản dịch lúc import; dịch tại nơi render
	"unpaid": {  # nosemgrep
		"label": "Nghỉ không lương",
		"bg": "#ecd7dd",
		"fg": "#8f3a52",
		"bg_dark": "#3a2028",
		"fg_dark": "#e592a6",
	},
	# nhãn hằng số ở module level: bọc _() sẽ đóng băng bản dịch lúc import; dịch tại nơi render
	"comp": {  # nosemgrep
		"label": "Nghỉ bù",
		"bg": "#cfeae5",
		"fg": "#187a6d",
		"bg_dark": "#173430",
		"fg_dark": "#74d3c5",
	},
	# nhãn hằng số ở module level: bọc _() sẽ đóng băng bản dịch lúc import; dịch tại nơi render
	"holiday": {  # nosemgrep
		"label": "Nghỉ lễ (có lương)",
		"bg": "#d3e3f7",
		"fg": "#245fa0",
		"bg_dark": "#1c2c40",
		"fg_dark": "#8fbcee",
	},
	# nhãn hằng số ở module level: bọc _() sẽ đóng băng bản dịch lúc import; dịch tại nơi render
	"off": {  # nosemgrep
		"label": "Nghỉ tuần / nghỉ việc",
		"bg": "#eae8e2",
		"fg": "#918d84",
		"bg_dark": "#2a2924",
		"fg_dark": "#9c988e",
	},
}


def day_state(symbol: str, code_map: dict) -> str | None:
	"""State màu của một ô bảng công (thuần hiển thị; màu tra ở STATE_STYLE).

	Ưu tiên: **có phần đi làm nửa buổi → 'half'** (bắt 1/2P, 1/2K, 1/2X và ô ghép có nửa đi làm),
	rồi tới marker lịch ('-'/'NL'), rồi category của mã. Trả None cho ô trống (không tô)."""
	if not symbol:
		return None
	if symbol == MARKER_WEEKLY_OFF:  # "-" (nghỉ tuần / sau nghỉ việc)
		return "off"
	if symbol == MARKER_HOLIDAY:  # "NL"
		return "holiday"
	# Mã đơn trước — vài mã (1/2P, 1/2K) tự chứa dấu "/" nên không được coi là ô ghép.
	c = code_map.get(symbol)
	if c:
		if 0 < flt(c.work_fraction) < 1:  # nửa ngày đi làm
			return "half"
		return CATEGORY_STATE.get(c.category)
	if "/" in symbol:  # ô ghép sáng/chiều, vd "X/P"
		halves = [code_map.get(h) for h in symbol.split("/", 1)]
		if any(h and 0 < flt(h.work_fraction) for h in halves):
			return "half"  # có ít nhất một nửa đi làm
		morning = halves[0]
		return CATEGORY_STATE.get(morning.category) if morning else None
	return None


@frappe.whitelist()
def get_color_map() -> dict:
	"""Bảng màu {state → {label, bg, fg, bg_dark, fg_dark}} cho formatter JS của report.
	Thuần hiển thị; JS chỉ tra màu theo state đã tính sẵn ở server (`_state_<day>`)."""
	return STATE_STYLE


def _cell_code_map() -> dict:
	"""code_map cache trong 1 request — print format gọi cho từng ô nên tránh query lặp lại."""
	cached = getattr(frappe.local, "_bcct_code_map", None)
	if cached is None:
		cached = frappe.local._bcct_code_map = get_code_map()
	return cached


def attendance_cell_style(symbol: str) -> str:
	"""CSS inline (màu nền bản sáng) cho một ô mã công trên print format. Rỗng nếu không tô.
	Phơi làm Jinja method qua hooks.py để bản in dùng chung nguồn màu với report."""
	state = day_state(symbol, _cell_code_map())
	if not state or state not in STATE_STYLE:
		return ""
	s = STATE_STYLE[state]
	return f"background:{s['bg']};color:{s['fg']};"


def attendance_state_styles() -> dict:
	"""STATE_STYLE cho khối chú giải màu trên print format (Jinja method)."""
	return STATE_STYLE


def execute(filters: Filters | None = None) -> tuple:
	filters = frappe._dict(filters or {})
	if not (filters.month and filters.year):
		frappe.throw(_("Please select month and year."))

	year, month = cint(filters.year), cint(filters.month)
	days = monthrange(year, month)[1]

	code_map = get_code_map()
	rows = get_sheet_rows(filters)

	columns = get_columns(days, year, month)
	data = _rows_to_report_data(rows, days, code_map)
	# Chú thích chỉ đi đường `message`: khối chip màu nằm TRÊN bảng. Bản Excel dựng khối chú thích
	# lưới riêng (`hrms/hr/attendance_xlsx.py`), nên không cần nhét thêm dòng văn bản vào cuối bảng.
	return columns, data, legend_html()


def get_code_map() -> dict:
	"""{code: {category, work_fraction, is_paid, maps_to_status, leave_type}} for every Attendance Code."""
	rows = frappe.get_all(
		"Attendance Code",
		fields=["name", "code_name", "category", "work_fraction", "is_paid", "maps_to_status", "leave_type"],
	)
	return {r.name: r for r in rows}


# Loại nghỉ CÓ LƯƠNG (đếm vào Tổng công): mọi mã is_paid=1 KHÔNG thuộc mấy loại này. "Công" chỉ tính
# phần đi làm thực (work_fraction); "Không lương"/"Vắng" không lương → không vào Tổng công.
NON_PAID_LEAVE_CATEGORIES = ("Công", "Không lương", "Vắng")


def is_paid_leave(code) -> bool:
	"""Mã nghỉ mà DOANH NGHIỆP trả lương → ngày đó tính vào Tổng công.

	Quyết định 2026-07-30: nghỉ do **BHXH chi trả** (ốm Đ.28, chăm con ốm Đ.25, thai sản Đ.39 Luật
	BHXH) KHÔNG phải công của doanh nghiệp — người lao động nhận tiền từ quỹ BHXH, công ty không trả
	lương ngày đó. Ba mã Ô/Cô/TS vì thế mang `is_paid = 0` trong fixtures và rơi khỏi Tổng công.

	Ngược lại, **tai nạn lao động vẫn tính công**: Đ.38.3 Luật ATVSLĐ bắt người sử dụng lao động trả
	đủ lương trong thời gian điều trị — "nghỉ chế độ" không đồng nghĩa "BHXH trả"."""
	return bool(code and cint(code.is_paid) and code.category not in NON_PAID_LEAVE_CATEGORIES)


def paid_credit(code) -> float:
	"""Số công DOANH NGHIỆP TRẢ cho một buổi mang mã này (0 → 1; nhân 0.5 khi cộng từng nửa).

	Phần đi làm luôn được trả (`work_fraction`); phần không đi làm chỉ được trả nếu là nghỉ CÓ
	LƯƠNG của công ty. Đây chính là luật cột "Tổng công" của bảng công, tách ra thành hàm để form
	ngày công và báo cáo không thể lệch nhau."""
	worked = flt(code.work_fraction)
	rest = 1.0 - worked
	return worked + (rest if (rest and is_paid_leave(code)) else 0.0)


def _company_filter(filters: Filters) -> list | None:
	if not filters.get("company"):
		return None
	companies = [filters.company]
	if filters.get("include_company_descendants"):
		companies += get_descendants_of("Company", filters.company)
	return companies


def employee_list(value) -> list[str]:
	"""Mã nhân viên từ một bộ lọc chọn/bỏ nhân viên, ở mọi dạng nó tới: list (gọi Python), chuỗi JSON
	(form_dict, route_options của Desk) hoặc chuỗi mỗi dòng / dấu phẩy một mã (trường Small Text của
	Bảng Công Tháng). Bỏ trùng nhưng GIỮ THỨ TỰ — đó chính là "Thứ tự đã chọn"."""
	if not value:
		return []
	if isinstance(value, str):
		text = value.strip()
		value = json.loads(text) if text.startswith("[") else text.replace(",", "\n").splitlines()
	out = []
	for v in value:
		v = str(v or "").strip()
		if v and v not in out:
			out.append(v)
	return out


def vn_sort_key(text: str | None) -> str:
	"""Khoá so sánh chữ tiếng Việt: không phân biệt hoa thường và dấu (giống collation của DB), nhưng
	`Đ` đứng SAU mọi chữ `D` như bảng chữ cái. So chuỗi Python trần thì `Đ` (U+0110) nhảy ra sau cả `Z`."""
	text = (text or "").casefold().replace("đ", "d\x7f")
	return "".join(ch for ch in unicodedata.normalize("NFD", text) if not unicodedata.combining(ch))


def given_name(full_name: str | None) -> str:
	"""Tên gọi của họ tên Việt — chữ cuối cùng ("Nguyễn Văn Bình" → "Bình")."""
	words = (full_name or "").split()
	return words[-1] if words else ""


def sort_employees(rows: list, sort_by: str | None, picked: list[str] | None = None) -> list:
	"""Xếp danh sách nhân viên theo `sort_by` (một trong `SORT_OPTIONS`).

	`rows` tới đây đã theo họ tên (ORDER BY của truy vấn), và `sorted` của Python ổn định, nên mọi kiểu
	xếp khác tự lấy họ tên làm khoá phụ. Không chọn / giá trị lạ → giữ nguyên thứ tự họ tên."""
	if sort_by == SORT_GIVEN_NAME:
		return sorted(rows, key=lambda e: vn_sort_key(given_name(e.employee_name)))
	if sort_by == SORT_EMPLOYEE_ID:
		return sorted(rows, key=lambda e: e.name)
	if sort_by == SORT_DEPARTMENT:
		# người chưa gán phòng ban xếp cuối
		return sorted(rows, key=lambda e: (not e.department, vn_sort_key(e.department)))
	if sort_by == SORT_PICKED and picked:
		position = {emp: i for i, emp in enumerate(picked)}
		return sorted(rows, key=lambda e: position.get(e.name, len(position)))
	return rows


@frappe.whitelist()
def employee_options(
	company: str | None = None,
	department: str | None = None,
	txt: str | None = None,
	month: int | str | None = None,
	year: int | str | None = None,
	include_company_descendants: int | str | None = None,
) -> list:
	"""Danh sách nhân viên để chọn: ô "Nhân viên" / "Bỏ nhân viên" (MultiSelectList) của trang Soát công
	và hộp tick "Chọn nhân viên" của báo cáo.

	`value` là mã NV (thứ bộ lọc gửi về server), `label` là họ tên để người dùng nhận ra. Đi qua
	`get_list` nên tôn trọng quyền xem Employee của người dùng.

	- Không có kỳ: mọi người của công ty / phòng ban, kể cả đã nghỉ việc (họ vẫn có thể có công trong
	  kỳ đang xem — `get_employees` mới là nơi quyết ai thuộc kỳ).
	- Có `month` + `year`: CHỈ người thuộc kỳ — đúng danh sách báo cáo ra khi không lọc ai (kể cả công ty
	  con nếu `include_company_descendants`), để hộp tick không lẫn người đã nghỉ từ lâu."""
	filters = {}
	if cint(month) and cint(year):
		year_, month_ = cint(year), cint(month)
		start = getdate(f"{year_}-{month_:02d}-01")
		end = getdate(f"{year_}-{month_:02d}-{monthrange(year_, month_)[1]:02d}")
		scope = frappe._dict(
			company=company,
			department=department,
			include_company_descendants=cint(include_company_descendants),
		)
		names = [e.name for e in get_employees(scope, start, end)]
		if not names:
			return []
		filters["name"] = ["in", names]
	else:
		if company:
			filters["company"] = company
		if department:
			filters["department"] = department
	or_filters = None
	if txt:
		like = f"%{txt}%"
		or_filters = {"name": ["like", like], "employee_name": ["like", like]}
	rows = frappe.get_list(
		"Employee",
		filters=filters,
		or_filters=or_filters,
		fields=["name", "employee_name", "department", "status"],
		order_by="employee_name",
		limit_page_length=500,
	)
	return [
		{
			"value": r.name,
			"label": r.employee_name or r.name,
			"description": " · ".join(
				x for x in (r.name, r.department, _(r.status) if r.status != "Active" else None) if x
			),
			"department": r.department,
		}
		for r in rows
	]


def get_employees(filters: Filters, start, end) -> list:
	"""Danh sách nhân viên dựng bảng công: người CÓ ĐI LÀM trong kỳ này.

	Vào làm trước khi hết kỳ, và chưa nghỉ việc trước khi kỳ bắt đầu. Thêm điều kiện **trạng thái**:
	chỉ `Active`, hoặc người đã ngừng làm việc NHƯNG có `relieving_date` rơi vào/sau đầu kỳ.

	Nhánh thứ hai không được bỏ: nghỉ việc ngày 15 thì 15 ngày đầu tháng vẫn phải được trả. Loại
	thẳng mọi người không `Active` là quỵt công đã làm. Ngược lại, người `Inactive`/`Suspended`/
	`Left` mà không có ngày nghỉ việc thì không thuộc kỳ nào — họ mới là thứ phải bỏ đi.

	Bộ lọc chọn / bỏ nhân viên (`only_employees`, `excluded_employees`) chỉ THU HẸP phạm vi trên —
	chọn người phòng khác hay người đã nghỉ trước kỳ thì họ vẫn không hiện. Lọc và xếp ở đây (nguồn
	duy nhất của `get_sheet_rows`) nên báo cáo, file Excel, lưới Soát công và Bảng Công Tháng cùng ra
	một danh sách, một thứ tự.
	"""
	conds = [["Employee", "date_of_joining", "<=", end]]
	picked = employee_list(filters.get("only_employees"))
	excluded = employee_list(filters.get("excluded_employees"))
	if picked:
		conds.append(["Employee", "name", "in", picked])
	if excluded:
		conds.append(["Employee", "name", "not in", excluded])
	companies = _company_filter(filters)
	if companies:
		conds.append(["Employee", "company", "in", companies])
	# Khớp ĐÚNG phòng ban, không kéo theo phòng con: `period_lock.locking_sheet` hiểu bảng có phòng
	# ban là "chỉ khoá nhân viên thuộc phòng đó". Bảng chụp rộng hơn phạm vi nó khoá thì có người
	# nằm trên bảng đã ký mà ngày công vẫn sửa được.
	if filters.get("department"):
		conds.append(["Employee", "department", "=", filters.department])

	rows = frappe.get_all(
		"Employee",
		filters=conds,
		or_filters=[
			["Employee", "relieving_date", "is", "not set"],
			["Employee", "relieving_date", ">=", start],
		],
		fields=[
			"name",
			"employee_name",
			"department",
			"holiday_list",
			"relieving_date",
			"date_of_joining",
			"status",
		],
		# khoá phụ `name`: trùng họ tên vẫn ra một thứ tự cố định — Excel đối chiếu dòng theo VỊ TRÍ
		order_by="employee_name asc, name asc",
	)
	rows = [e for e in rows if e.status == "Active" or e.relieving_date]
	return sort_employees(rows, filters.get("sort_by"), picked)


def get_attendances(filters: Filters, start, end) -> dict:
	"""{employee: {day-of-month: attendance}} for the month.

	Only submitted Attendance (docstatus==1) is counted — the same rows payroll reads. A draft
	may never be submitted (or gets cancelled), so counting it would let a frozen sheet diverge
	from the Salary Slip; the upstream Monthly Attendance Sheet report filters the same way."""
	q = {"attendance_date": ["between", [start, end]], "docstatus": 1}
	companies = _company_filter(filters)
	if companies:
		q["company"] = ["in", companies]

	rows = frappe.get_all(
		"Attendance",
		filters=q,
		fields=[
			"employee",
			"attendance_date",
			"status",
			"leave_type",
			"custom_attendance_code",
			"custom_morning_code",
			"custom_afternoon_code",
		],
	)
	by_emp = {}
	for a in rows:
		by_emp.setdefault(a.employee, {})[getdate(a.attendance_date).day] = a
	return by_emp


def get_day_kinds(employees: list, start, end) -> dict:
	"""{employee: {ngày: "scheduled" | "rest" | "holiday"}} — hai nguồn tách bạch.

	`rest` đến từ LỊCH TUẦN của ca (Shift Type), `holiday` đến từ Holiday List. Trước đây cả hai
	cùng suy từ một cờ `weekly_off` trên Holiday List, nên không phân biệt được "cuối tuần" với
	"ngày nghỉ lễ" ở tầng khái niệm. Xem `hrms/hr/work_schedule.py`.
	"""
	return scheduled_days_map([e.name for e in employees], start, end)


def weekday_label(year: int, month: int, day: int) -> str:
	"""Thứ của một ngày trong tháng — `T2`…`T7`, `CN`. Suy từ lịch, không đọc dữ liệu nào."""
	return WEEKDAY_LABELS[date(cint(year), cint(month), cint(day)).weekday()]


def get_columns(days: int, year: int, month: int) -> list:
	columns = [
		{
			"fieldname": "employee",
			"label": _("Mã NV"),
			"fieldtype": "Link",
			"options": "Employee",
			"width": 110,
		},
		{"fieldname": "employee_name", "label": _("Nhân viên"), "fieldtype": "Data", "width": 180},
	]
	for day in range(1, days + 1):
		# Nhãn gộp ngày + thứ trên MỘT dòng: datatable đặt `white-space: nowrap` + `overflow: hidden`
		# cho ô tiêu đề nên xuống dòng bằng <br> sẽ bị cắt mất nửa dưới. Bản Excel tách được nên xếp
		# thành hai dòng tiêu đề riêng (xem `attendance_xlsx.write_header`).
		# 66px chứ không phải 45px như hồi chỉ có số ngày: ô tiêu đề của datatable ăn mất 24px đệm,
		# hẹp hơn thì nhãn dài nhất ("30 T5") bị cắt thành "30 T…".
		columns.append(
			{
				"fieldname": f"day_{day}",
				"label": f"{day} {weekday_label(year, month, day)}",
				"fieldtype": "Data",
				"width": 66,
			}
		)
	# Cột chủ đạo: Tổng công = số ngày được trả lương (in đậm ở formatter JS + bản in)
	columns.append(
		{"fieldname": "tong_cong", "label": _(TOTAL_PAID), "fieldtype": "Float", "width": 90, "precision": 2}
	)
	for idx, (_cat, label) in enumerate(REPORT_CATEGORIES):
		columns.append(
			{"fieldname": f"cat_{idx}", "label": _(label), "fieldtype": "Float", "width": 85, "precision": 2}
		)
	columns.append(
		{"fieldname": "lunch_days", "label": _("Số buổi ăn trưa"), "fieldtype": "Int", "width": 90}
	)
	# Giờ CÓ MẶT trung bình, không phải giờ quy công — xem `office_hours_map`.
	# Hiển thị dạng thời lượng ("7h45") nên là Data, không phải Float: 7,75 giờ không ai đọc ra 7 giờ 45.
	columns.append(
		{
			"fieldname": "avg_office_hours",
			"label": _("TB giờ/ngày"),
			"fieldtype": "Data",
			"width": 90,
			"align": "center",
		}
	)
	return columns


def _resolve_day(att, code_map: dict) -> tuple:
	"""Return (display, morning_code, afternoon_code) for one attendance, mirroring the bridge:
	explicit morning/afternoon win, then a single day code, else reverse-derive from status."""
	morning = att.custom_morning_code or att.custom_attendance_code
	afternoon = att.custom_afternoon_code or att.custom_attendance_code
	if not (morning or afternoon):
		derived = _reverse_code(att.status, att.leave_type, code_map)
		morning = afternoon = derived
	else:
		morning = morning or afternoon
		afternoon = afternoon or morning

	if not morning:
		return "", None, None
	display = morning if morning == afternoon else f"{morning}/{afternoon}"
	return display, morning, afternoon


def _reverse_code(status, leave_type, code_map: dict):
	if not status:
		return None
	for name, r in code_map.items():
		if r.maps_to_status == status and (r.leave_type or None) == (leave_type or None):
			return name
	return None


def get_sheet_rows(filters: Filters) -> list[dict]:
	"""Semantic per-employee rows shared by this report AND the Bảng Công Tháng DocType:
	``{employee, employee_name, days: {day-of-month: symbol}, totals: {category: float}}``.
	Công total = Σ work_fraction x 0.5 (worked-công); the unworked remainder (1 - work_fraction) x 0.5
	of each half lands in that code's category, falling back to Vắng for a half-covering "Công" code.
	This is the single source of timekeeping derivation — consumers must not re-implement it."""
	filters = frappe._dict(filters or {})
	year, month = cint(filters.year), cint(filters.month)
	days = monthrange(year, month)[1]
	start = getdate(f"{year}-{month:02d}-01")
	end = getdate(f"{year}-{month:02d}-{days:02d}")

	code_map = get_code_map()
	employees = get_employees(filters, start, end)
	attendances = get_attendances(filters, start, end)
	day_kinds = get_day_kinds(employees, start, end)

	from hrms.vn_payroll.lunch import lunch_days_map  # nguồn duy nhất; 1 truy vấn gộp cho cả bảng

	employee_names = [e.name for e in employees]
	lunch_by_emp = lunch_days_map(employee_names, start, end)
	# Giờ CÓ MẶT tại văn phòng — nguồn duy nhất dùng chung với báo cáo Giờ làm việc nhân viên
	office_by_emp = office_hours_map(employee_names, start, end)

	rows = []
	for e in employees:
		emp_att = attendances.get(e.name, {})
		emp_kinds = day_kinds.get(e.name, {})
		relieving = getdate(e.relieving_date) if e.relieving_date else None
		joining = getdate(e.date_of_joining) if e.date_of_joining else None
		day_syms = {}
		totals = {}

		for day in range(1, days + 1):
			d = getdate(f"{year}-{month:02d}-{day:02d}")
			# priority: đã ngừng việc > bản ghi Attendance > ngày lễ/CN > (trước khi vào làm →) trống
			if relieving and d > relieving:
				day_syms[day] = MARKER_TERMINATED
				continue
			att = emp_att.get(day)
			if att:
				display, morning, afternoon = _resolve_day(att, code_map)
				day_syms[day] = display
				if emp_kinds.get(d) == "rest":
					# Đi làm NGOÀI lịch tuần: ghi nhận ký hiệu, KHÔNG cộng vào cột tổng nào.
					#
					# Chưa có chính sách trả công ngày nghỉ (OT chốt "hiện không tính tăng ca"), nên
					# cộng vào Tổng công là hứa trả tiền cho một ngày mà phiếu lương không trả:
					# `set_working_days` đếm mẫu số theo lịch tuần nên `payment_days` không nhúc
					# nhích, và `sheet_gate.reconcile_with_sheet` sẽ chặn SẠCH mọi phiếu của tháng đó.
					#
					# Không cộng thì bảng công nói đúng thực tế hôm nay: ngày đó CÓ đi làm và CHƯA
					# được tính công. Khi OT ra đời chính nó sẽ trả, dựa trên
					# `Employee Checkin.custom_outside_schedule` đã tích sẵn.
					#
					# Chỉ áp cho ngày NGOÀI lịch tuần. Ngày lễ và ngày `Làm bù` đều nằm TRONG lịch
					# tuần nên vẫn cộng bình thường.
					continue
				for half in (morning, afternoon):
					c = code_map.get(half)
					if not c:
						continue
					wf = flt(c.work_fraction)
					totals["Công"] = totals.get("Công", 0.0) + wf * 0.5  # công thực đi làm
					totals[TOTAL_PAID] = totals.get(TOTAL_PAID, 0.0) + wf * 0.5  # phần đi làm luôn có lương
					rest = (1 - wf) * 0.5  # phần không đi làm của nửa buổi này
					if rest:
						# Mã nghỉ (P, Ô, 1/2P…) ghi vào đúng loại của nó. Mã thuộc loại "Công" mà
						# không làm đủ buổi (1/2X = đi làm thiếu giờ) không nói nửa kia nghỉ vì gì, nên
						# nửa đó là nghỉ không lý do -> Vắng. Thiếu nhánh này thì ngày 1/2X chỉ quy ra
						# 0.5 công và dòng bảng công không cân về số ngày công của tháng.
						bucket = CODE_OWN_BUCKET.get(
							c.name, c.category if c.category != "Công" else CATEGORY_UNEXCUSED
						)
						totals[bucket] = totals.get(bucket, 0.0) + rest
						# Nghỉ CÓ LƯƠNG (P/Ô/Cô/TS/T/NB/N) tính vào Tổng công = số ngày được trả lương.
						if is_paid_leave(c):
							totals[TOTAL_PAID] = totals.get(TOTAL_PAID, 0.0) + rest
			elif joining and d < joining:
				# chưa vào làm → cùng dấu với ngày sau khi nghỉ việc. Để trống thì mơ hồ: HR không
				# phân biệt được "chưa vào làm" với "quên chấm công", trong khi payroll đã loại các
				# ngày này khỏi payment_days theo date_of_joining.
				day_syms[day] = MARKER_NOT_JOINED
			elif emp_kinds.get(d) in ("rest", "holiday"):
				if emp_kinds[d] == "rest":
					day_syms[day] = MARKER_WEEKLY_OFF  # ngoài lịch tuần (T7/CN) — không tính công
				else:
					# Nghỉ lễ HƯỞNG NGUYÊN LƯƠNG (Đ.112 BLLĐ) → vừa đếm riêng, vừa vào Tổng công.
					# Quyết định 2026-08-04 (HR chốt): ngày công chuẩn = ngày đi làm + nghỉ lễ + nghỉ
					# có lương. Trước đó ngày lễ bị loại khỏi CẢ tử số lẫn mẫu số nên đi làm đủ vẫn đủ
					# lương, nhưng người có ngày vắng bị chia theo mẫu số nhỏ hơn → thiệt.
					day_syms[day] = MARKER_HOLIDAY
					totals[CATEGORY_HOLIDAY] = totals.get(CATEGORY_HOLIDAY, 0.0) + 1.0
					totals[TOTAL_PAID] = totals.get(TOTAL_PAID, 0.0) + 1.0

		rows.append(
			{
				"employee": e.name,
				"employee_name": e.employee_name,
				"days": day_syms,
				"totals": totals,
				"lunch_days": lunch_by_emp.get(e.name, 0),  # số buổi ăn trưa (nguồn duy nhất)
				"avg_office_hours": avg_office_hours(office_by_emp.get(e.name)),
			}
		)
	return rows


def _rows_to_report_data(rows: list[dict], days: int, code_map: dict) -> list:
	"""Map the shared semantic rows onto this report's flat column layout (day_N / tong_cong / cat_i).

	Also stashes a hidden ``_state_<day>`` (màu state, thuần hiển thị) per day for the JS formatter —
	not a rendered column, just metadata carried on the row so classification stays in Python."""
	data = []
	for r in rows:
		totals = r["totals"]
		row = {
			"employee": r["employee"],
			"employee_name": r["employee_name"],
			"lunch_days": cint(r.get("lunch_days")),
			"avg_office_hours": format_hours_hm(r.get("avg_office_hours")),
			"tong_cong": flt(totals.get(TOTAL_PAID)),
			**{f"cat_{i}": flt(totals.get(cat)) for i, (cat, _label) in enumerate(REPORT_CATEGORIES)},
		}
		for day, sym in r["days"].items():
			row[f"day_{day}"] = sym
			state = day_state(sym, code_map)
			if state:
				row[f"_state_{day}"] = state
		data.append(row)
	return data
