// Hộp tick chọn nhân viên dùng chung: báo cáo Bảng chấm công tháng ("Chọn nhân viên") và form Bảng Công
// Tháng ("Lấy nhân viên"). Tick cả loạt rồi Áp dụng một lần — không lọc lại sau mỗi người.
//
// Nạp bằng directive include của Frappe đặt sau `//` ở đầu file gọi (xem dòng đầu
// monthly_attendance_report.js): Frappe chèn nguyên file này vào chỗ đó khi phục vụ script báo cáo / form
// — KHÔNG qua bundle, nên không cần `bench build`. Directive nằm sau `//` để prettier vẫn đọc được file
// gọi; vì thế DÒNG ĐẦU file này phải luôn là một dòng comment. Đừng viết nguyên văn directive trong file
// này: Frappe sẽ chèn nó vào chính nó. Gán vào `hrms.*`, không `const`/`let` ở top-level: script báo cáo
// có thể bị eval lại.
frappe.provide("hrms");

hrms.employee_picker = {
	// people: [{employee, employee_name, department, selected}] — `selected` được sửa tại chỗ.
	// on_apply(employees_ticked) chạy khi bấm Áp dụng và có ít nhất một người được tick.
	open({ title, people, note, apply_label, on_apply }) {
		const dialog = new frappe.ui.Dialog({
			title: title,
			size: "large",
			fields: [{ fieldtype: "HTML", fieldname: "picker" }],
			primary_action_label: apply_label || __("Áp dụng"),
			primary_action() {
				const keep = people.filter((p) => p.selected).map((p) => p.employee);
				if (!keep.length) {
					frappe.msgprint(__("Chọn ít nhất một nhân viên."));
					return;
				}
				dialog.hide();
				on_apply(keep);
			},
		});
		hrms.employee_picker.render(dialog.fields_dict.picker.$wrapper, people, note);
		dialog.show();
		return dialog;
	},

	render($wrap, people, note) {
		const esc = frappe.utils.escape_html;
		$wrap.html(`
			${note ? `<div class="text-muted small mb-2">${note}</div>` : ""}
			<div class="d-flex align-items-center mb-2" style="gap: var(--padding-sm)">
				<input type="search" class="form-control input-sm vn-pick-search"
					placeholder="${__("Tìm theo tên, mã, phòng ban...")}">
				<button class="btn btn-xs btn-default text-nowrap vn-pick-all">${__("Chọn hết")}</button>
				<button class="btn btn-xs btn-default text-nowrap vn-pick-none">${__("Bỏ hết")}</button>
			</div>
			<div class="text-muted small mb-1 vn-pick-count"></div>
			<div style="max-height: 55vh; overflow-y: auto">
				<table class="table table-sm table-hover mb-0">
					<thead><tr>
						<th style="width: 2.5rem"></th>
						<th>${__("Mã nhân viên")}</th>
						<th>${__("Họ và tên")}</th>
						<th>${__("Phòng ban")}</th>
					</tr></thead>
					<tbody>${people
						.map(
							(p, i) => `
						<tr data-idx="${i}" style="cursor: pointer">
							<td><input type="checkbox" class="vn-pick-box" ${p.selected ? "checked" : ""}></td>
							<td>${esc(p.employee)}</td>
							<td>${esc(p.employee_name || "")}</td>
							<td>${esc(p.department || "")}</td>
						</tr>`,
						)
						.join("")}</tbody>
				</table>
			</div>`);

		const $rows = $wrap.find("tbody tr");
		const update_count = () => {
			const n = people.filter((p) => p.selected).length;
			$wrap
				.find(".vn-pick-count")
				.text(__("Đang chọn: {0}/{1} · bỏ: {2}", [n, people.length, people.length - n]));
		};
		const set_row = ($tr, on) => {
			people[$tr.data("idx")].selected = on;
			$tr.find(".vn-pick-box").prop("checked", on);
		};

		$rows.on("click", function (e) {
			const $tr = $(this);
			const box = $tr.find(".vn-pick-box").get(0);
			// bấm thẳng vào ô tick thì trình duyệt đã tự đổi trạng thái — chỉ đọc lại
			set_row($tr, e.target === box ? box.checked : !people[$tr.data("idx")].selected);
			update_count();
		});
		// "Chọn hết" / "Bỏ hết" chỉ áp cho những dòng đang hiện sau khi tìm
		$wrap.find(".vn-pick-all").on("click", () => {
			$rows.filter(":visible").each((_, tr) => set_row($(tr), true));
			update_count();
		});
		$wrap.find(".vn-pick-none").on("click", () => {
			$rows.filter(":visible").each((_, tr) => set_row($(tr), false));
			update_count();
		});
		$wrap.find(".vn-pick-search").on("input", function () {
			const q = hrms.employee_picker.fold(this.value).trim();
			$rows.each((_, tr) => {
				const p = people[$(tr).data("idx")];
				const hay = hrms.employee_picker.fold(
					`${p.employee} ${p.employee_name || ""} ${p.department || ""}`,
				);
				$(tr).toggle(!q || hay.includes(q));
			});
		});
		update_count();
	},

	// Tìm không dấu: "duc" khớp "Lê Đức", "binh" khớp "Bình".
	fold(s) {
		return (s || "")
			.normalize("NFD")
			.replace(/[\u0300-\u036f]/g, "")
			.replace(/đ/g, "d")
			.replace(/Đ/g, "D")
			.toLowerCase();
	},
};
