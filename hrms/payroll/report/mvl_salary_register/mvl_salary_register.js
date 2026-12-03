// Copyright (c) 2026, Miyano Việt Nam.
frappe.query_reports["MVL Salary Register"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Công ty"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
		},
		{
			fieldname: "month",
			label: __("Tháng"),
			fieldtype: "Select",
			options: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12].map((m) => ({
				value: m,
				label: String(m),
			})),
			default: new Date().getMonth() + 1,
			reqd: 1,
		},
		{
			fieldname: "year",
			label: __("Năm"),
			fieldtype: "Int",
			default: new Date().getFullYear(),
			reqd: 1,
		},
		{
			fieldname: "department",
			label: __("Phòng ban"),
			fieldtype: "Link",
			options: "Department",
		},
		{
			// Mặc định TẮT: bảng lương là chứng từ trình ký, không trộn phiếu chưa chốt vào.
			// Bật để soát số trước khi duyệt — bản Excel xuất ra sẽ tự ghi rõ là có phiếu nháp.
			fieldname: "include_drafts",
			label: __("Gồm cả phiếu nháp"),
			fieldtype: "Check",
			default: 0,
		},
	],

	onload: function (report) {
		// Export mặc định của Frappe dựng file qua `make_xlsx()`: ra lưới trần, không tiêu đề công
		// ty, không dòng tổng in đậm, không chỗ ký. Bảng lương phải KÝ được nên đi đường riêng.
		//
		// CẨN THẬN: `frappe.query_report` là MỘT instance dùng chung cho MỌI query report —
		// `load_report()` chỉ đổi `report_name` chứ không dựng lại object. Ghi đè thẳng
		// `export_report` vì thế rò sang mọi báo cáo khác trong cùng phiên. Nên phải bọc MỘT LẦN
		// và luôn kiểm tên báo cáo lúc bấm (đúng bẫy đã dính với bảng chấm công, 2026-08-03).
		if (!report._mvl_export_patched) {
			report._mvl_export_patched = true;
			const fallback = report.export_report.bind(report); // bản gốc trên prototype
			report.export_report = function () {
				// gồm cả bản lưu riêng (Save As) của báo cáo này — nó dùng lại đúng script này
				const is_mvl =
					this.report_name === "MVL Salary Register" ||
					this.report_doc?.reference_report === "MVL Salary Register";
				if (is_mvl) return mvl_salary_export_dialog(this);
				return fallback();
			};
		}
	},
};

// Tên hàm ĐẶT RIÊNG, không trùng `vn_export_dialog` của bảng chấm công: cả hai file đều được
// `frappe.dom.eval` chèn vào phạm vi TOÀN CỤC, trùng tên là file nạp sau đè file nạp trước và một
// trong hai báo cáo xuất nhầm biểu mẫu của báo cáo kia.
function mvl_salary_export_dialog(report) {
	const d = new frappe.ui.Dialog({
		title: __("Xuất bảng lương"),
		fields: [
			{
				fieldname: "file_format",
				label: __("Định dạng"),
				fieldtype: "Select",
				options: [
					{ value: "Excel", label: __("Excel — mẫu Miyano, có khối ký") },
					{ value: "CSV", label: __("CSV — dữ liệu thô") },
				],
				default: "Excel",
				reqd: 1,
			},
			{
				fieldtype: "Section Break",
				label: __("Khối trình ký"),
				depends_on: "eval:doc.file_format=='Excel'",
			},
			{
				fieldname: "prepared_by",
				label: __("Người lập"),
				fieldtype: "Data",
				description: __("Để trống = tên người đang đăng nhập"),
			},
			{
				fieldname: "prepared_title",
				label: __("Chức vụ người lập"),
				fieldtype: "Data",
				description: __("Để trống = chức vụ trên hồ sơ nhân viên của người đăng nhập"),
			},
			{ fieldtype: "Column Break" },
			{
				fieldname: "approved_by",
				label: __("Người duyệt"),
				fieldtype: "Data",
				description: __("Để trống = chỉ in chức danh, ký tên tay"),
			},
			{
				fieldname: "approved_title",
				label: __("Chức vụ người duyệt"),
				fieldtype: "Data",
				default: __("Giám đốc vận hành"),
			},
		],
		primary_action_label: __("Tải về"),
		primary_action: ({
			file_format,
			prepared_by,
			approved_by,
			prepared_title,
			approved_title,
		}) => {
			d.hide();
			report.make_access_log("Export", file_format);

			const filters = report.get_filter_values(true);
			const view = mvl_salary_current_view(report);

			// Cả Excel lẫn CSV đi một đường: server chạy lại báo cáo rồi áp ĐÚNG bố cục đang xem.
			open_url_post(frappe.request.url, {
				cmd: "hrms.vn_payroll.salary_xlsx.download",
				file_format,
				filters,
				view_columns: view.columns,
				row_keys: view.row_keys,
				prepared_by: prepared_by || "",
				approved_by: approved_by || "",
				prepared_title: prepared_title || "",
				approved_title: approved_title || "",
			});
		},
	});
	d.show();
}

// Bố cục của danh sách ĐANG XEM — chỉ bố cục, không số liệu (server lấy lại số từ phiếu lương).
// - columns: cột đang hiện, đúng thứ tự, gồm cột tự thêm bằng "Add Column" (vd Mã nhân viên) kèm
//   doctype + cột Link nó treo vào để server tự đọc giá trị.
// - row_keys: tên phiếu lương của các dòng đang hiện, ĐÚNG thứ tự trên màn hình. Thứ tự lấy từ
//   `rowViewOrder` (đã xếp) giao với các dòng đang hiện (đã lọc): `visibleRowIndices` một mình
//   KHÔNG giữ thứ tự khi vừa lọc vừa xếp — datatable cố ý để nguyên nó cho tương thích.
function mvl_salary_current_view(report) {
	const dt = report.datatable;
	if (!dt) return { columns: null, row_keys: null };

	const columns = report.get_visible_columns().map((c) => ({
		fieldname: c.fieldname,
		doctype: c.doctype,
		// báo cáo lưu kiểu cũ ghi link_field là chuỗi
		link_field: c.link_field
			? {
					fieldname:
						typeof c.link_field === "string" ? c.link_field : c.link_field.fieldname,
			  }
			: null,
	}));

	const shown = new Set(dt.bodyRenderer.visibleRowIndices || []);
	const row_keys = (dt.datamanager.rowViewOrder || [])
		.filter((i) => shown.has(i))
		.map((i) => report.data[i] && report.data[i].salary_slip)
		.filter(Boolean);

	return { columns, row_keys };
}
