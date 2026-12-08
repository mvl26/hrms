# Chọn / bỏ / sắp xếp nhân viên trên Bảng chấm công tháng

Ngày: 2026-12-01 · Trạng thái: BUILT, chưa commit. Schema đã nạp riêng lên miyano (`reload_doc` Monthly Attendance Sheet, 3 cột trống); code đang chạy live do `bench restart` lúc 16:53 cùng ngày.
2026-12-08: thêm nút **Lấy nhân viên** trên Bảng Công Tháng (mục riêng bên dưới) — BUILT, chưa commit, không đổi schema.

## Vì sao

HR cần xem và xuất bảng chấm công tháng cho **đúng một danh sách nhân viên**, theo **thứ tự mình muốn**
— ví dụ bỏ một người khỏi cả màn hình lẫn file Excel. Trước đây báo cáo chỉ lọc theo Công ty / Phòng ban,
luôn xếp theo họ tên đầy đủ (tức theo HỌ), và file Excel bỏ qua thứ tự sắp xếp trên màn hình. Lọc tay
bằng ô lọc đầu cột thì có lỗi: ẩn đúng MỘT người mà người đó ở cuối danh sách → Excel vẫn đưa họ vào lại
(đoạn bù "dòng chú thích" cũ trong JS export, dòng đó đã bỏ khỏi `data` từ lâu).

Quyết định của người dùng (2026-12-01): **Soát công và Chốt công tháng cũng lấy theo danh sách đã chọn**,
không lấy tất cả.

## Hành vi

### Báo cáo `Monthly Attendance Report`

Hai bộ lọc ẩn (2026-12-08; bản 12-01 là hai ô MultiSelectList + ô Sắp xếp):

| fieldname | Kiểu | Ý nghĩa |
|---|---|---|
| `only_employees` | Data, ẩn | Trống = mọi người trong phạm vi; có giá trị = CHỈ những người này (chỉ còn tới qua route_options) |
| `excluded_employees` | Data, ẩn | Loại những người này |

- Đặt bằng nút **Chọn nhân viên** (2026-12-08): hộp tick mọi người thuộc kỳ + công ty + phòng ban đang lọc
  (`employee_options` có `month`/`year` → đúng `get_employees`), tick cả loạt rồi bấm **Lọc** → người
  không tick vào `excluded_employees`, xoá `only_employees`, chạy báo cáo MỘT lần (trước: mỗi người chọn
  ở ô MultiSelectList là chạy lại một lần). Nhãn nút báo đang bỏ bao nhiêu người.
- **Bỏ ô Sắp xếp** khỏi báo cáo (2026-12-08): sắp theo cột ngay trên bảng; Excel theo đúng thứ tự đang hiện.
  Server vẫn nhận `sort_by` (trang Soát công, trường của Bảng Công Tháng); không gửi thì là `Họ và tên`.
- Hộp tick dùng chung với nút "Lấy nhân viên" của Bảng Công Tháng: `hrms/hr/employee_picker.js`, nạp
  bằng directive include của Frappe đặt sau `//` ở đầu file gọi — không qua bundle, không cần `bench build`.

- Lọc và sắp xếp làm ở **server** (`get_employees`), nên mọi nơi đi qua `get_sheet_rows` đều theo:
  màn hình, Excel, CSV, lưới Soát công, Bảng Công Tháng.
- Phạm vi nền (công ty, phòng ban, người có đi làm trong kỳ) không đổi: chọn một người ngoài phạm vi
  thì người đó không hiện.
- `Thứ tự đã chọn` = thứ tự trong `only_employees`; danh sách trống thì giữ thứ tự mặc định.
- So sánh tên kiểu Việt: bỏ dấu thanh, `Đ` đứng sau mọi chữ `D`; trùng khoá thì giữ thứ tự họ tên.

### Xuất Excel / CSV

- Client gửi `visible_idx` theo **đúng thứ tự đang hiện** (`datamanager.rowViewOrder` lọc theo dòng đang
  thấy) → file theo cả bộ lọc server lẫn ô lọc / sắp xếp cột trên màn hình. (Đường CSV của Frappe chỉ
  giữ tập dòng, không giữ thứ tự sắp xếp cột — ra theo họ tên.)
- Bỏ đoạn bù dòng chú thích (lỗi trả lại người bị ẩn).

### Soát công (`attendance-review`)

- Trang có thêm 3 ô y hệt; nhận từ báo cáo qua `route_options`, chuyển tiếp khi về báo cáo / sang
  Chốt công tháng. Lưới chỉ gồm danh sách đã chọn.

### Bảng Công Tháng (`Monthly Attendance Sheet`)

Trường mới (chỉ đọc, đặt từ báo cáo/Soát công qua nút "Chốt công tháng"):
`only_employees` (Small Text, mỗi dòng một mã NV), `excluded_employees` (Small Text), `sort_by` (Select).

- `populate_from_attendance` và cảnh báo ô bất thường lúc chốt dùng đúng danh sách này.
- **Bảng có chọn nhân viên** (có `only_employees` hoặc `excluded_employees`) chỉ **khoá đúng những người
  có tên trong bảng** (`period_lock.locking_sheet`). Người bị bỏ không bị khoá kỳ, và cổng lương
  (`sheet_gate`) không tìm thấy bảng chốt cho họ → phải chốt họ ở một bảng khác rồi mới lập phiếu.
- **Bảng không chọn ai** giữ nguyên quy tắc cũ: khoá cả phòng ban (hoặc cả công ty).
- **Mỗi người chỉ nằm trên MỘT bảng chốt của kỳ** (`check_duplicate`):
  1. trong một phạm vi (công ty, phòng ban, tháng): một bảng cả phạm vi, HOẶC nhiều bảng có chọn nhân viên;
  2. có bảng chọn nhân viên dính vào thì xét cả các phạm vi khác cùng công ty — bảng một phần phủ đúng
     người có tên, bảng cả phạm vi phủ mọi người thuộc phòng ban hiện tại (y luật khoá). Hai bảng cả phạm
     vi ở hai phạm vi khác nhau (công ty + một phòng) vẫn được như trước.
- Bảng có chọn nhân viên mà **0 dòng** thì không cho chốt (chốt vào không khoá ai mà lại chặn bảng cả phạm vi).
- `get_or_create_sheet(..., only_employees, excluded_employees, sort_by)`:
  1. có bảng cùng phạm vi, cùng tập chọn/bỏ → mở nó;
  2. có bảng CẢ PHẠM VI đã chốt → mở nó (đã phủ mọi người, như trước khi có bộ lọc);
  3. có bảng NHÁP dùng lại được → ghi danh sách mới vào đó, lấy lại dữ liệu. Dùng lại được = bảng nháp cả
     phạm vi, hoặc bảng nháp một phần **có người trùng** danh sách mới. Bảng nháp của những người khác
     (không trùng ai) để yên — ghi đè là âm thầm gạt họ khỏi bảng người khác sắp ký;
  4. còn lại → tạo bảng mới (trùng người thì báo lỗi kèm tên).
- **Báo cáo / Soát công KHÔNG chọn ai** mà phạm vi đã có bảng một phần (2026-12-08) → mở bảng đó, giữ
  nguyên danh sách của nó (ưu tiên bảng nháp, rồi bảng chốt mới nhất). Trống bộ lọc = "chưa chọn gì",
  không phải "lấy lại tất cả": trước đây nó ghi đè bảng nháp về cả phòng (tài khoản đã bỏ quay lại) hoặc
  báo lỗi trùng với bảng đã chốt.

### Nút "Lấy nhân viên" trên Bảng Công Tháng (2026-12-08)

Vì sao: bảng công đưa ra mọi tài khoản Employee, kể cả tài khoản chỉ dùng hệ thống, không chấm công. HR
cần thêm / bớt người ngay trên bảng (người dùng chọn cách này thay vì nút trên báo cáo hay cờ cố định
trên hồ sơ nhân viên).

- Bảng nháp có nút **Lấy nhân viên** → hộp liệt kê mọi người trong phạm vi của bảng (công ty, phòng ban,
  người có đi làm trong kỳ — đúng danh sách báo cáo ra khi không lọc), xếp theo họ tên. Ai đang có tên
  trên bảng thì đã tick. Có ô tìm (gõ không dấu được), **Chọn hết** / **Bỏ hết** (chỉ áp cho dòng đang hiện).
- **Áp dụng** (`apply_employee_choice`) → người KHÔNG tick ghi vào `excluded_employees`, xoá
  `only_employees` (sắp xếp `Thứ tự đã chọn` về `Họ và tên`), lấy lại dữ liệu chấm công rồi lưu.
  Lưu dạng "Bỏ" chứ không "Chỉ gồm": người mới vào làm vẫn tự có tên. Tick đủ cả phạm vi → bảng cả phòng.
  Không tick ai → từ chối. Bảng đã chốt → từ chối.
- Bảng chưa có danh sách riêng thì hộp **bỏ tick sẵn** những người bị bỏ ở KỲ ĐÃ CHỐT GẦN NHẤT trước kỳ
  này (cùng công ty + phòng ban), kèm dòng báo tên bảng (`employee_choices` → `carried_from`). "Bị bỏ" =
  có trong "Bỏ nhân viên" của một bảng chốt kỳ đó mà không nằm trên bảng chốt nào của kỳ đó (bỏ ở bảng này
  rồi chốt riêng ở bảng khác thì không tính); kỳ gần nhất chốt cả phòng thì không bỏ sẵn ai. Chỉ là gợi
  ý: chưa bấm Áp dụng thì bảng không đổi.
- Lưới chi tiết khoá thêm / xoá dòng (`cannot_add_rows`, `cannot_delete_rows`): xoá tay một dòng thì
  danh sách "Bỏ nhân viên" không biết, bảng cả phòng vẫn khoá người đó mà họ không nằm trên bảng nào.
- Khoá kỳ / cổng lương giữ luật bảng một phần ở trên: người bị bỏ không bị khoá, không lập được phiếu
  lương từ bảng này (đúng ý với tài khoản không chấm công).

## Không đổi

- Không ghi Attendance, không đổi `status`/`leave_type`/`half_day_status` → `payment_days` bất biến.
- `sheet_gate.sheet_row_for` vẫn đọc toàn công ty (không theo tập chọn).
- "Đồng bộ mã công", "Sinh công miễn chấm công" giữ phạm vi cũ.

## Giới hạn đã biết

- Excel đối chiếu dòng theo VỊ TRÍ (`visible_idx`) với một lần chạy lại báo cáo ở server. Có nhân viên
  mới chen vào giữa lúc xem và lúc bấm xuất thì vị trí lệch — tải lại báo cáo trước khi xuất. (Trùng họ
  tên thì đã có khoá phụ `name` nên thứ tự cố định.)
- Ẩn hết mọi dòng bằng ô lọc đầu cột: Excel ra file rỗng, còn CSV (đường của Frappe) ra đủ dòng.

## Triển khai

Đổi schema `Monthly Attendance Sheet` (3 cột). Trên miyano đã nạp riêng bằng
`bench --site miyano execute frappe.reload_doc --args "['hr', 'doctype', 'monthly_attendance_sheet']"`
— KHÔNG `migrate` vì còn patch `merge_mvl_payroll_settings` chờ ký. Không có bundle JS nào đổi (report /
page / form JS nạp thẳng từ đĩa), nên không cần `bench build`.
