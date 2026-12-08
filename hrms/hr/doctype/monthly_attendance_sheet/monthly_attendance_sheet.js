// Copyright (c) 2026, Miyano Việt Nam.
// {% include 'hrms/hr/employee_picker.js' %}
//
// Chặng 3-4 của luồng chấm công: CHỐT CÔNG -> LƯƠNG.
// Nháp thì lấy dữ liệu + quay lại soát; đã chốt thì đi tiếp sang phiếu lương.

frappe.ui.form.on("Monthly Attendance Sheet", {
	refresh(frm) {
		show_selection_headline(frm);
		// Thêm / bớt người chỉ qua nút "Lấy nhân viên": xoá tay một dòng ở lưới thì danh sách "Bỏ nhân
		// viên" không biết → bảng cả phòng vẫn khoá người đó mà họ không nằm trên bảng nào (lương kẹt).
		frm.set_df_property("employees", "cannot_add_rows", true);
		frm.set_df_property("employees", "cannot_delete_rows", true);

		if (frm.doc.docstatus === 0) {
			frm.add_custom_button(__("Lấy nhân viên"), () => pick_employees(frm));

			frm.add_custom_button(__("Lấy dữ liệu chấm công"), () => {
				frm.call({
					doc: frm.doc,
					method: "populate_from_attendance",
					freeze: true,
					freeze_message: __("Đang lấy dữ liệu chấm công..."),
				}).then((r) => {
					frm.refresh_field("employees");
					frappe.show_alert({
						message: __("Đã lấy {0} nhân viên vào bảng công.", [r.message || 0]),
						indicator: "green",
					});
				});
			});

			// còn nháp thì vẫn sửa được — cho quay lại bước soát cho nhanh
			frm.add_custom_button(__("Soát công"), () => {
				frappe.route_options = {
					month: frm.doc.month,
					year: frm.doc.year,
					company: frm.doc.company,
					department: frm.doc.department,
					...sheet_selection(frm),
				};
				frappe.set_route("attendance-review");
			});
		}

		if (frm.doc.docstatus === 1) {
			frm.add_custom_button(__("Tính lương"), () => run_payroll(frm), __("Lương"));
			frm.add_custom_button(
				__("Xem phiếu lương"),
				() => {
					frappe.set_route("List", "Salary Slip", {
						start_date: frm.doc.from_date,
						end_date: frm.doc.to_date,
					});
				},
				__("Lương"),
			);
			frm.page.set_inner_btn_group_as_primary(__("Lương"));
		}

		frm.add_custom_button(__("Bảng công tháng"), () => {
			frappe.route_options = {
				month: frm.doc.month,
				year: frm.doc.year,
				company: frm.doc.company,
				department: frm.doc.department,
				...sheet_selection(frm),
			};
			frappe.set_route("query-report", "Monthly Attendance Report");
		});
	},
});

// Danh sách chọn/bỏ/xếp nhân viên của bảng — đi theo sang Soát công và báo cáo bảng công.
function sheet_selection(frm) {
	const ids = (v) =>
		(v || "")
			.split("\n")
			.map((s) => s.trim())
			.filter(Boolean);
	return {
		only_employees: ids(frm.doc.only_employees),
		excluded_employees: ids(frm.doc.excluded_employees),
		sort_by: frm.doc.sort_by || "Họ và tên",
	};
}

// Hộp "Lấy nhân viên": mọi người trong phạm vi (công ty / phòng ban / tháng) của bảng — đúng danh sách
// báo cáo Bảng chấm công tháng đưa ra khi không lọc ai. Tick = có tên trên bảng, bỏ tick = bỏ khỏi bảng
// (vd tài khoản chỉ dùng hệ thống, không chấm công). Áp dụng → lấy lại dữ liệu chấm công rồi lưu.
function pick_employees(frm) {
	frm.call({
		doc: frm.doc,
		method: "employee_choices",
		freeze: true,
		freeze_message: __("Đang lấy danh sách nhân viên..."),
	}).then((r) => {
		const data = r.message || {};
		const people = data.employees || [];
		if (!people.length) {
			frappe.msgprint(
				__("Không có nhân viên nào trong công ty / phòng ban / tháng của bảng này."),
			);
			return;
		}
		hrms.employee_picker.open({
			title: __("Lấy nhân viên — tháng {0}/{1}", [frm.doc.month, frm.doc.year]),
			people: people,
			note: data.carried_from
				? __(
						"Đã bỏ tick sẵn những người bảng {0} (tháng trước) đã bỏ. Kiểm tra lại rồi bấm Áp dụng.",
						[`<b>${frappe.utils.escape_html(data.carried_from)}</b>`],
				  )
				: "",
			on_apply: (keep) => apply_employee_choice(frm, keep, people.length),
		});
	});
}

function apply_employee_choice(frm, keep, total) {
	frm.call({
		doc: frm.doc,
		method: "apply_employee_choice",
		args: { employees: keep },
		freeze: true,
		freeze_message: __("Đang lấy lại dữ liệu chấm công..."),
	}).then((r) => {
		frm.dirty();
		return frm.save().then(() => {
			frappe.show_alert({
				message: __("Bảng công có {0} nhân viên (bỏ {1}).", [
					r.message || 0,
					total - keep.length,
				]),
				indicator: "green",
			});
		});
	});
}

// Bảng chốt MỘT PHẦN khoá kỳ khác bảng cả phòng — nói rõ ngay đầu form để người chốt khỏi nhầm.
function show_selection_headline(frm) {
	const { only_employees, excluded_employees } = sheet_selection(frm);
	if (!only_employees.length && !excluded_employees.length) {
		frm.dashboard.clear_headline(); // vừa tick lại đủ cả phòng → bỏ dòng báo "bảng một phần"
		return;
	}
	const parts = [];
	if (only_employees.length)
		parts.push(__("chỉ gồm {0} nhân viên đã chọn", [only_employees.length]));
	if (excluded_employees.length) parts.push(__("bỏ {0} nhân viên", [excluded_employees.length]));
	frm.dashboard.set_headline(
		__(
			"Bảng này {0}. Khi chốt, chỉ những người có tên trong bảng bị khoá kỳ; người bị bỏ phải chốt ở một bảng khác.",
			[parts.join(", ")],
		),
		"blue",
	);
}

function run_payroll(frm) {
	frm.call({
		doc: frm.doc,
		method: "create_salary_slips",
		freeze: true,
		freeze_message: __("Đang tính lương theo bảng công đã chốt..."),
	}).then((r) => {
		const m = r.message || {};
		const lines = [];
		if (m.created?.length) lines.push(__("Đã tạo mới: <b>{0}</b> phiếu", [m.created.length]));
		if (m.refreshed?.length)
			lines.push(__("Đã lấy lại số công cho: <b>{0}</b> phiếu nháp", [m.refreshed.length]));
		if (m.submitted?.length)
			lines.push(
				__(
					"Bỏ qua <b>{0}</b> phiếu ĐÃ SUBMIT (muốn đổi số đã trả thì phải huỷ phiếu trước): {1}",
					[m.submitted.length, m.submitted.join(", ")],
				),
			);
		if (m.failed?.length)
			lines.push(
				__("<span class='text-danger'>Không tính được {0} phiếu:</span><br>{1}", [
					m.failed.length,
					m.failed.join("<br>"),
				]),
			);

		frappe.msgprint({
			title: __("Kết quả tính lương"),
			message: lines.join("<br>") || __("Không có gì để tính."),
			indicator: m.failed?.length ? "red" : "green",
		});
	});
}
