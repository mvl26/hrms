// Copyright (c) 2026, Miyano Việt Nam.
//
// Trang SOÁT CÔNG THÁNG — mắt xích HR thiếu bấy lâu.
//
// Lưới nhân viên x ngày, ô nào đáng ngờ thì tô màu; bấm vào ô để đổi mã công kèm lý do; sửa bao
// nhiêu ô cũng được rồi "Lưu tất cả" một lượt. Mọi thay đổi đi qua đúng một API
// (`apply_corrections_bulk` → `apply_correction`) nên luôn có vết trong Nhật ký điều chỉnh công.

frappe.pages["attendance-review"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Soát công tháng"),
		single_column: true,
	});
	new AttendanceReview(page);
};

class AttendanceReview {
	constructor(page) {
		this.page = page;
		this.pending = new Map(); // attendance -> {attendance, code, reason}
		this.make_filters();
		this.make_actions();
		this.body = $('<div class="attendance-review-body">').appendTo(this.page.main);
		this.inject_styles();
		this.refresh();
	}

	make_filters() {
		const today = frappe.datetime.now_date(true);
		this.month = this.page.add_select(
			__("Tháng"),
			Array.from({ length: 12 }, (_, i) => ({ label: String(i + 1), value: String(i + 1) })),
		);
		this.month.val(String(today.getMonth() + 1));

		this.year = this.page.add_field({
			fieldtype: "Int",
			fieldname: "year",
			label: __("Năm"),
			default: today.getFullYear(),
		});
		this.company = this.page.add_field({
			fieldtype: "Link",
			fieldname: "company",
			label: __("Công ty"),
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		});
		this.department = this.page.add_field({
			fieldtype: "Link",
			fieldname: "department",
			label: __("Phòng ban"),
			options: "Department",
		});

		// Chọn / bỏ / xếp nhân viên — y hệt bộ lọc của báo cáo bảng công, mang sang từ đó và chuyển
		// tiếp sang Chốt công tháng: soát và chốt đúng danh sách người dùng đã chọn.
		// Mỗi lần tick là một lần đổi bộ lọc → tải lại lưới. Còn ô sửa chưa lưu thì hỏi trước, không
		// lặng lẽ bỏ (refresh() xoá `pending`).
		const refresh_soon = frappe.utils.debounce(() => this.refresh_unless_unsaved(), 400);
		const employee_picker = (fieldname, label) =>
			this.page.add_field({
				fieldtype: "MultiSelectList",
				fieldname,
				label,
				get_data: (txt) =>
					frappe
						.call({
							method: "hrms.hr.report.monthly_attendance_report.monthly_attendance_report.employee_options",
							args: {
								company: this.company.get_value(),
								department: this.department.get_value(),
								txt,
							},
						})
						.then((r) => r.message || []),
				change: refresh_soon,
			});
		this.only_employees = employee_picker("only_employees", __("Nhân viên"));
		this.excluded_employees = employee_picker("excluded_employees", __("Bỏ nhân viên"));
		// giá trị phải khớp `SORT_OPTIONS` ở monthly_attendance_report.py
		this.sort_by = this.page.add_field({
			fieldtype: "Select",
			fieldname: "sort_by",
			label: __("Sắp xếp"),
			options: ["Họ và tên", "Tên", "Mã nhân viên", "Phòng ban", "Thứ tự đã chọn"],
			default: "Họ và tên",
		});

		// nhận bộ lọc khi được mở từ báo cáo bảng công (giữ nguyên kỳ đang xem, không phải chọn lại)
		const ro = frappe.route_options || {};
		if (ro.month) this.month.val(String(ro.month));
		if (ro.year) this.year.set_value(ro.year);
		if (ro.company) this.company.set_value(ro.company);
		if (ro.department) this.department.set_value(ro.department);
		// mảng (route_options từ báo cáo), chuỗi JSON, hoặc chuỗi mã NV thường (link đánh dấu sẵn)
		const ids = (v) => {
			if (Array.isArray(v)) return v;
			if (typeof v !== "string" || !v.trim()) return [];
			if (v.trim().startsWith("[")) return JSON.parse(v);
			return v
				.split(/[\n,]/)
				.map((x) => x.trim())
				.filter(Boolean);
		};
		this.only_employees.values = ids(ro.only_employees);
		this.only_employees.update_status();
		this.excluded_employees.values = ids(ro.excluded_employees);
		this.excluded_employees.update_status();
		if (ro.sort_by) this.sort_by.set_input(ro.sort_by);
		frappe.route_options = null;

		for (const f of [this.year, this.company, this.department]) {
			f.$input.on("change", () => this.refresh());
		}
		this.sort_by.$input.on("change", () => this.refresh_unless_unsaved());
		this.month.on("change", () => this.refresh());
	}

	make_actions() {
		this.page.set_primary_action(__("Lưu tất cả"), () => this.save_all());
		this.page.set_secondary_action(__("Tải lại"), () => this.refresh());
		// chặng nối của luồng: soát xong thì về báo cáo xem lại, rồi chốt công
		this.page.add_inner_button(__("Về bảng công tháng"), () => this.go_to_report());
		this.page.add_inner_button(__("Chốt công tháng"), () => this.go_to_sheet());
		// Sinh bù công cho nhân viên miễn chấm công. KHÔNG dành cho việc hằng ngày (lượt quét mỗi
		// giờ đã lo) — chỉ cho ba lúc nó không với tới: bù ngoài cửa sổ 31 ngày, dựng lại sau khi
		// huỷ chốt kỳ, và chạy ngay lúc soát công. Xem trước rồi mới ghi vì nó đụng số liệu lương.
		this.page.add_inner_button(__("Sinh công miễn chấm công"), () => this.preview_exempt());
	}

	preview_exempt() {
		frappe.call({
			method: "hrms.hr.attendance_exempt.preview_month",
			args: this.filters(),
			freeze: true,
			freeze_message: __("Đang kiểm tra ngày công..."),
			callback: (r) => this.show_exempt_plan(r.message),
		});
	}

	show_exempt_plan(plan) {
		if (!plan) return;
		const s = plan.summary || {};
		const viec = (s.create || 0) + (s.repair || 0) + (s.attach || 0);
		if (!viec && !(plan.rows || []).length) {
			frappe.msgprint({
				title: __("Không có gì để sửa"),
				message: __("Mọi ngày công của nhân viên miễn chấm công trong tháng này đã đúng."),
				indicator: "green",
			});
			return;
		}

		const NHAN = {
			create: __("Tạo mới (X)"),
			repair: __("Sửa về đủ công"),
			attach: __("Ghi giờ vào/ra"),
			leave: __("Giữ nguyên — nghỉ phép"),
			trip_wfh: __("Giữ nguyên — công tác / làm ở nhà"),
			request: __("Giữ nguyên — có đơn chấm công"),
			locked: __("Bỏ qua — kỳ đã chốt"),
		};
		const hang = (plan.rows || [])
			.map(
				(r) => `<tr>
					<td>${frappe.utils.escape_html(r.employee_name || r.employee)}</td>
					<td>${frappe.datetime.str_to_user(r.date)}</td>
					<td>${NHAN[r.action] || NHAN[r.reason] || r.action}</td>
					<td>${r.code_cu ? frappe.utils.escape_html(r.code_cu) : ""}</td>
				</tr>`,
			)
			.join("");

		const d = new frappe.ui.Dialog({
			title: __("Sinh công cho nhân viên miễn chấm công"),
			size: "large",
			fields: [
				{
					fieldtype: "HTML",
					options: `<p>${
						viec
							? __("Sẽ tạo {0} ngày, sửa {1} ngày, ghi giờ vào/ra {2} ngày.", [
									s.create || 0,
									s.repair || 0,
									s.attach || 0,
							  ])
							: __(
									"Không có ngày nào cần sửa. {0} ngày dưới đây được giữ nguyên có chủ ý:",
									[(plan.rows || []).length],
							  )
					}</p>
					<div style="max-height:50vh;overflow:auto">
					<table class="table table-bordered">
						<thead><tr>
							<th>${__("Nhân viên")}</th><th>${__("Ngày")}</th>
							<th>${__("Việc sẽ làm")}</th><th>${__("Mã cũ")}</th>
						</tr></thead>
						<tbody>${hang}</tbody>
					</table></div>`,
				},
			],
			primary_action_label: __("Ghi {0} thay đổi", [viec]),
			primary_action: () => {
				d.hide();
				frappe.call({
					method: "hrms.hr.attendance_exempt.generate_for_month",
					args: this.filters(),
					freeze: true,
					freeze_message: __("Đang ghi ngày công..."),
					callback: (r) => {
						const done = (r.message && r.message.summary) || {};
						frappe.show_alert({
							message: __("Đã tạo {0}, sửa {1}, ghi giờ {2} ngày.", [
								done.create || 0,
								done.repair || 0,
								done.attach || 0,
							]),
							indicator: "green",
						});
						this.refresh();
					},
				});
			},
		});
		if (!viec) d.get_primary_btn().hide();
		d.show();
	}

	go_to_report() {
		frappe.route_options = this.filters();
		frappe.set_route("query-report", "Monthly Attendance Report");
	}

	go_to_sheet() {
		const f = this.filters();
		frappe.call({
			method: "hrms.hr.doctype.monthly_attendance_sheet.monthly_attendance_sheet.get_or_create_sheet",
			args: f,
			freeze: true,
			freeze_message: __("Đang mở bảng chốt công..."),
			callback: (r) => {
				if (r.message) frappe.set_route("Form", "Monthly Attendance Sheet", r.message);
			},
		});
	}

	filters() {
		return {
			month: this.month.val(),
			year: this.year.get_value(),
			company: this.company.get_value(),
			department: this.department.get_value() || undefined,
			only_employees: this.only_employees.get_value() || [],
			excluded_employees: this.excluded_employees.get_value() || [],
			sort_by: this.sort_by.get_value() || "Họ và tên",
		};
	}

	refresh_unless_unsaved() {
		if (!this.pending.size) return this.refresh();
		frappe.confirm(
			__(
				"Còn {0} ô đã sửa chưa lưu. Tải lại lưới theo danh sách mới sẽ bỏ các thay đổi đó?",
				[this.pending.size],
			),
			() => this.refresh(),
		);
	}

	refresh() {
		this.pending.clear();
		this.update_pending_label();
		// Kỳ của lưới ĐANG HIỆN: ô chưa có bản ghi không có tên Attendance, phải tự dựng ngày từ
		// đây. Chụp lúc tải chứ không đọc lại bộ lọc lúc bấm — người dùng có thể đã đổi tháng.
		const f = this.filters();
		this.period = { year: cint(f.year), month: cint(f.month) };
		frappe
			.call({
				method: "hrms.hr.attendance_review.get_review_grid",
				args: { filters: this.filters() },
			})
			.then((r) => this.render(r.message || { rows: [], flags: {} }));
	}

	render(data) {
		this.data = data;
		if (!data.rows.length) {
			this.body.html(
				`<div class="text-muted p-4">${__("Không có nhân viên nào trong kỳ này.")}</div>`,
			);
			return;
		}

		// vẽ trọn tháng: ngày thiếu bản ghi không có khoá trong `days` nhưng vẫn phải có ô để hiện cờ
		const last = data.days_in_month || 31;
		const days = Array.from({ length: last }, (_, i) => i + 1);

		let html =
			'<div class="table-responsive"><table class="table table-bordered ar-grid"><thead><tr>';
		html += `<th class="ar-emp">${__("Nhân viên")}</th>`;
		for (const d of days) html += `<th>${d}</th>`;
		html += `<th>${__("Tổng công")}</th></tr></thead><tbody>`;

		for (const row of data.rows) {
			const flags = (data.flags || {})[row.employee] || {};
			html += `<tr><td class="ar-emp">${frappe.utils.escape_html(
				row.employee_name || row.employee,
			)}</td>`;
			for (const d of days) {
				const symbol = row.days[d] ?? ""; // rỗng = ngày làm việc chưa có bản ghi công
				const cell_flags = flags[d] || [];
				const name = (row.attendance_names || {})[d];
				const title = cell_flags.map((f) => data.flag_labels[f] || f).join(", ");
				html += `<td class="ar-cell ${cell_flags.length ? "ar-flagged" : ""}"
					data-attendance="${name || ""}" data-day="${d}" data-employee="${row.employee}"
					data-flags="${cell_flags.join(",")}"
					title="${frappe.utils.escape_html(title)}">${frappe.utils.escape_html(symbol)}</td>`;
			}
			html += `<td class="ar-total">${row.totals["Tổng công"] ?? 0}</td></tr>`;
		}
		html += "</tbody></table></div>";
		this.body.html(html);
		this.body.find(".ar-cell").on("click", (e) => this.edit_cell($(e.currentTarget)));
	}

	edit_cell($cell) {
		const attendance = $cell.data("attendance");
		const flags = String($cell.data("flags") || "").split(",");
		// Ô chưa có bản ghi chỉ xử lý được khi là NGÀY LÀM VIỆC bị thiếu công (cờ NO_RECORD).
		// Ngày nghỉ tuần / lễ / ngoài thời gian làm việc cũng không có bản ghi, nhưng đó là đúng.
		const is_new = !attendance && flags.includes("NO_RECORD");
		if (!attendance && !is_new) {
			frappe.msgprint(__("Ngày này không phải ngày làm việc nên không có công để bổ sung."));
			return;
		}

		const d = new frappe.ui.Dialog({
			title: is_new
				? __("Bổ sung công ngày {0}", [$cell.data("day")])
				: __("Sửa mã công ngày {0}", [$cell.data("day")]),
			fields: [
				{
					fieldtype: "Link",
					fieldname: "code",
					label: is_new ? __("Mã công") : __("Mã công mới"),
					options: "Attendance Code",
					reqd: 1,
					default: $cell.text().trim(),
				},
				{
					fieldtype: "Small Text",
					fieldname: "reason",
					label: __("Lý do điều chỉnh"),
					reqd: 1,
					description: __("Bắt buộc — lý do được ghi vào Nhật ký điều chỉnh công."),
				},
			],
			primary_action_label: __("Ghi nhận"),
			primary_action: (values) => {
				if (is_new) {
					const employee = $cell.data("employee");
					const { year, month } = this.period;
					const date = `${year}-${String(month).padStart(2, "0")}-${String(
						$cell.data("day"),
					).padStart(2, "0")}`;
					// khoá theo người + ngày: bấm lại cùng ô là sửa lựa chọn, không thêm dòng thứ hai
					this.pending.set(`${employee}|${date}`, {
						employee,
						date,
						code: values.code,
						reason: values.reason,
					});
				} else {
					this.pending.set(attendance, {
						attendance,
						code: values.code,
						reason: values.reason,
					});
				}
				$cell.text(values.code).addClass("ar-pending");
				this.update_pending_label();
				d.hide();
			},
		});
		d.show();
	}

	update_pending_label() {
		this.page.set_indicator(
			this.pending.size ? __("{0} ô chờ lưu", [this.pending.size]) : __("Chưa có thay đổi"),
			this.pending.size ? "orange" : "gray",
		);
	}

	save_all() {
		if (!this.pending.size) {
			frappe.msgprint(__("Chưa có ô nào được sửa."));
			return;
		}
		frappe
			.call({
				method: "hrms.hr.attendance_review.apply_corrections_bulk",
				args: { corrections: Array.from(this.pending.values()) },
				freeze: true,
				freeze_message: __("Đang lưu điều chỉnh..."),
			})
			.then((r) => {
				const n = (r.message || {}).applied || 0;
				frappe.show_alert({
					message: __("Đã lưu {0} điều chỉnh", [n]),
					indicator: "green",
				});
				this.refresh();
				// soát xong thường là đi tiếp, nên hỏi luôn thay vì bắt tự nhớ đường
				frappe.confirm(
					__("Đã lưu {0} điều chỉnh. Xem lại bảng công tháng bây giờ?", [n]),
					() => this.go_to_report(),
				);
			});
	}

	inject_styles() {
		if (document.getElementById("ar-grid-style")) return;
		$(`<style id="ar-grid-style">
			.ar-grid { font-size: 12px; }
			.ar-grid th, .ar-grid td { text-align: center; padding: 4px; white-space: nowrap; }
			.ar-grid .ar-emp { text-align: left; position: sticky; left: 0; background: var(--fg-color); }
			.ar-cell { cursor: pointer; }
			.ar-cell:hover { outline: 2px solid var(--primary); }
			.ar-flagged { background: var(--bg-red); font-weight: 600; }
			.ar-pending { background: var(--bg-orange); }
			.ar-total { font-weight: 600; }
		</style>`).appendTo(document.head);
	}
}
