# Spec: Tách 2 phiếu lương khi chuyển thử việc → chính thức giữa tháng

> Status: **APPROVED** (2026-12-01). Nối tiếp `docs/spec/vn-payroll-mvl.md` (D6 thử việc).

## Vì sao

HR lập lương tháng 11/2026 cho chị Hà. Chị thử việc 01–02/11, chính thức từ 03/11. HR đã tạo bản
phân bổ cơ cấu "Chính thức" từ 03/11 và gặp lỗi *"Please assign a Salary Structure for Employee None
applicable from or before 01-11-2026"*.

Nguyên nhân: mỗi Salary Slip chỉ có **một** cơ cấu. `check_sal_struct` chọn bản phân bổ mới nhất có
`from_date ≤ end_date`, là bản "Chính thức" từ 03/11. Sau đó `set_salary_structure_assignment` lại
đòi bản phân bổ của cơ cấu đó phải có `from_date ≤ actual_start_date` (01/11), nên báo lỗi.

Cơ chế hiện có (07/2026) là **một** phiếu "Chính thức" có hệ số blend (công thử việc × 0,85), với
mốc lấy từ `Employee.final_confirmation_date`. Cơ chế này **không đúng nghiệp vụ**. HR yêu cầu (đã chốt
2026-12-01): **"cần tính khác nhau, làm 2 phiếu thật"**. Phần thử việc tính theo luật thử việc
(hệ số 0,85, khấu trừ phẳng 10% khi > 5tr, không BHXH). Phần chính thức tính lũy tiến, giảm trừ gia
cảnh đủ tháng, có BHXH/KPCĐ. Trên bảng lương mỗi phần là một dòng riêng.

**Mốc chuyển = `Employee.final_confirmation_date`** (nhãn "Confirmation Date"). HR chốt: đây là nơi
HR ghi ngày chính thức.

## Mục tiêu

1. Tháng có ngày chính thức D nằm giữa kỳ thì Payroll Entry **tự lập 2 phiếu**:
   - A = [đầu kỳ, D−1], cơ cấu Thử việc;
   - B = [D, cuối kỳ], cơ cấu chính thức.
2. Mỗi phiếu tính **đúng như một phiếu riêng của loại đó**. Tiền lương theo công vẫn chia theo công
   chuẩn **cả tháng**, không theo số ngày của đoạn.
3. Bảng lương MVL và file Excel ra **2 dòng** cho người đó: dòng thử việc trước, dòng chính thức sau.
4. Cấu hình sai thì báo lỗi **tiếng Việt, chỉ đúng việc cần sửa**, không còn câu "Employee None".

## Không làm (non-goals)

- Không tách phiếu cho các thay đổi giữa tháng khác (tăng lương, đổi loại không phải thử việc→chính thức).
- Không áp luật "đi làm < 14 ngày thì không đóng BHXH tháng đó". BHXH giữ nguyên cách tính hiện tại
  (đủ tháng trên G cho Chính thức), giống người vào làm giữa tháng.
- Không bù trừ thuế giữa 2 phiếu. Mỗi phiếu tính độc lập; quyết toán năm do kế toán làm.
- Không deploy. Code để uncommitted; migrate/restart/đưa lên server thật là cổng riêng, phải hỏi trước.

## Anti-goals (làm được nhưng vẫn là hỏng)

- Phiếu đoạn A lấy công chuẩn = số ngày của đoạn (ví dụ 1 ngày) → trả **cả tháng lương** cho 1 ngày.
- Phụ cấp cố định tháng (điện thoại, xăng xe, qua Additional Salary định kỳ) bị trả **2 lần**.
- Lương của **bất kỳ** nhân viên nào **không** có ngày chính thức giữa kỳ bị thay đổi dù chỉ 1 đồng.

## Cách làm (Approaches)

| | Cách | Đánh đổi |
| --- | --- | --- |
| **A (chọn)** | Tách theo **Confirmation Date**. Mỗi đoạn lấy bản phân bổ đang hiệu lực trong đoạn đó. Payroll Entry tự lập 2 phiếu. | Khớp đúng chỗ HR ghi ngày chính thức. Cần 2 bản phân bổ: Thử việc (cũ) và Chính thức từ D. |
| B | Tách theo **ngày bắt đầu bản phân bổ** (bản nào bắt đầu giữa kỳ cũng tách). | Tổng quát hơn (tăng lương giữa tháng cũng tách), nhưng tách cả khi HR không muốn, và bỏ qua ngày HR đã ghi. |
| C | Một phiếu, engine tính 2 đoạn bên trong, báo cáo hiện 2 dòng ảo. | HR đã loại: cần "2 phiếu thật". Bút toán và phiếu gửi nhân viên vẫn chỉ có 1. |

Chọn **A** vì đúng nguồn HR dùng. Giữ đúng một luật, không mở rộng sang các thay đổi giữa kỳ khác.

## Thiết kế

### D1 — Khi nào tách

Gọi D = `final_confirmation_date`, kỳ = [đầu tháng, cuối tháng] của phiếu. Mọi cơ cấu MVL đều là
Monthly. Chỉ tách khi **đủ cả hai** điều kiện:

- `đầu kỳ < D ≤ cuối kỳ`, nhân viên vào làm trước D và **chưa nghỉ việc trước D**, **và**
- bản phân bổ hiệu lực ngày D−1 là cơ cấu **Thử việc**, **hoặc** bản phân bổ hiệu lực ngày D là
  **Chính thức**.

Mọi trường hợp khác giữ nguyên như hôm nay. Ví dụ: nhân viên Bán thời gian có ghi Confirmation Date
(HR-EMP-00001 trên site, D = 16/07) thì không tách.

"Bản phân bổ hiệu lực ngày X" = SSA đã submit của nhân viên có `from_date ≤ X` mới nhất, đúng thứ tự
ERPNext dùng.

### D2 — Hai đoạn và kiểm tra cấu hình

- **Đoạn A** = [đầu kỳ, D−1] dùng SSA hiệu lực ngày D−1, **bắt buộc** là "Thử việc".
- **Đoạn B** = [D, cuối kỳ] dùng SSA hiệu lực ngày D, **bắt buộc** khác "Thử việc" và `from_date ≤ D`.

Sai thì chặn, với lỗi nêu đúng ngày và đúng việc cần làm:

- Chưa có bản phân bổ chính thức từ D (SSA hiệu lực ngày D vẫn là Thử việc): *"Chưa có bản phân bổ cơ
  cấu chính thức hiệu lực từ 03/11/2026 …"*
- SSA chính thức bắt đầu sau D (ví dụ D = 03/11 nhưng SSA từ 05/11): nêu cả hai ngày.
- Đoạn A không phải Thử việc (ví dụ HR tạo SSA "Chính thức" từ 01/11 kiểu blend cũ): hướng dẫn huỷ bản
  đó và tạo bản Chính thức từ D.
- **Phiếu "Chính thức" của tháng nằm trọn trước D** (D > cuối kỳ): đây là setup blend cũ, hôm nay trả
  0,85 cho cả tháng. Gỡ blend mà không chặn thì phiếu này lặng lẽ lên 1,0 (thừa ~15%). *Quyết định của
  người viết:* **chặn**, lỗi hướng dẫn dùng bản phân bổ Thử việc cho các ngày trước D. Chỉ áp cho cơ cấu
  "Chính thức" (blend cũng chỉ áp cho loại này), nên Bán thời gian / Khoán / Chuyên gia không đổi.

Hai yêu cầu của đoạn A và đoạn B ép **`from_date` của SSA chính thức = D**. HR chốt "lấy ngày trong
SSA", nên ngày trên SSA và Confirmation Date phải là một. Lệch theo chiều nào cũng bị chặn, lỗi nêu cả
hai ngày.

Ngày vào làm hoặc nghỉ việc nằm trong đoạn thì đoạn tự co lại theo `actual_start/end`, như hôm nay.

### D3 — Lập phiếu

- **Payroll Entry** (`create_salary_slips_for_employees`): với nhân viên cần tách, insert 2 phiếu với
  `start_date`/`end_date` của từng đoạn; nhân viên khác vẫn 1 phiếu như cũ. Nếu cấu hình sai (D2), lỗi
  chặn cả lần chạy theo đúng cách Payroll Entry đang xử lý lỗi (ghi lý do vào `error_message`), nên lỗi
  phải chỉ rõ nhân viên và việc cần sửa.
- **Nút "Tạo phiếu lương" của Bảng Công Tháng** (`MonthlyAttendanceSheet.create_salary_slips`, luồng
  thứ ba): đang tìm/tạo **một** phiếu đúng ngày cả tháng. *Quyết định của người viết:* dùng chung hàm
  chia đoạn. Với người cần tách, tìm/tạo/làm mới **từng phiếu đoạn**. Phiếu đoạn nào đã submit thì không
  đụng (giữ đúng quy tắc hiện tại của nút).
- **Phiếu tạo tay**: trong tháng tách, phiếu **không đúng** một trong 2 đoạn bị chặn: phủ qua D, hoặc lệch
  ngày (gõ nhầm 14/06 thay vì 15/06 sẽ lấy công chuẩn = số ngày của chính nó và trả thừa). Lỗi nêu
  đúng 2 cặp ngày cần lập.
- **Chốt chặn phiếu trùng của Payroll Entry** (`validate_existing_salary_slips`,
  `remove_payrolled_employees`): nhận **mọi phiếu nằm trong kỳ**, không chỉ phiếu đúng ngày cả kỳ. Nếu
  không, sau khi đã lập 2 phiếu qua Bảng Công Tháng, chạy Payroll Entry sẽ lập thêm 2 phiếu nữa (trả 2 lần).
- **Lỗi gốc ERPNext** "Please assign a Salary Structure…" (cũng bật ra khi chọn nhân viên trên form,
  trước `validate`): tên nhân viên lấy `employee_name or employee` (hết chữ "None"). Khi nhận ra
  trường hợp "có SSA bắt đầu giữa kỳ", thêm hướng dẫn tiếng Việt: điền Confirmation Date = ngày đó, rồi
  lập qua Payroll Entry hoặc lập 2 phiếu.

Kiểm tra cấu hình phải chạy **trước** `validate` của controller, tức ở `before_validate` hoặc trong luồng
Payroll Entry, vì lỗi ERPNext nổ trong `validate` gốc.

### D4 — Công chuẩn và công thực tế

Với **phiếu đoạn**, tức phiếu có ngày đúng bằng đoạn A hoặc B của D1:

- `total_working_days` (H7) = công chuẩn của **cả kỳ** (`scheduled_days_between(đầu kỳ, cuối kỳ)`);
- `payment_days` (H) = công của **đoạn**, tính như hôm nay trên `actual_start/end` của phiếu.

Sửa trong `salary_slip_hook.set_working_days`. Phiếu không phải phiếu đoạn thì không đổi.

### D5 — Tính tiền: mỗi phiếu như một phiếu riêng

Engine `compute_mvl` **không đổi luật**:

- **Phiếu A (Thử việc):** I = F × 0,85 / H7 × H_A; ăn trưa theo buổi trong đoạn A; khấu trừ 10% nếu
  P > 5tr; không BHXH/KPCĐ.
- **Phiếu B (Chính thức):** I = F / H7 × H_B; ăn trưa theo buổi trong đoạn B; lũy tiến với giảm trừ
  gia cảnh đủ tháng; BHXH/KPCĐ đủ tháng trên G.

F lấy từ SSA của từng đoạn, nên lương thử việc và lương chính thức có thể khác nhau.

**Số buổi ăn ghi đè trên SSA** (`custom_lunch_days_override`) là con số của cả tháng; dùng cho phiếu
đoạn thì sẽ trả ăn trưa 2 lần. *Quyết định của người viết:* phiếu đoạn **bỏ qua** ghi đè và đếm buổi
ăn thực tế trong đoạn. Hiện không SSA nào trên site dùng ghi đè.

**HR chốt 2026-12-01:** *"trong Salary Structure Assignment sẽ có 2 cấu trúc lương từ lúc thử việc đến
chính thức, lấy các công thức và ngày trong đó để chạy sẽ đúng"*. Mỗi phiếu đọc **toàn bộ** cấu hình từ
SSA của đoạn mình: F, G, số người phụ thuộc, ô "Đăng ký giảm trừ". Phiếu A trừ giảm trừ khi và chỉ khi
SSA Thử việc có tick (đúng D6 hiện hành); muốn không trừ thì HR bỏ tick trên SSA đó. Hệ quả chấp nhận:
nếu cả hai SSA đều tick thì tháng tách trừ giảm trừ ở cả 2 phiếu, kế toán xử lý khi quyết toán năm.

### D6 — Additional Salary

- Khoản **định kỳ** (`is_recurring = 1`): chỉ vào **phiếu B**. ERPNext đang lấy khoản định kỳ theo
  `to_date ≥ end_date`, nên nếu để nguyên thì cả 2 phiếu đều nhận.
- Khoản **không định kỳ** (KPI, thưởng): theo `payroll_date` như cũ, rơi vào phiếu có đoạn chứa ngày đó.

Sửa: trong luồng lấy Additional Salary của Salary Slip, phiếu đoạn A bỏ các khoản định kỳ.

### D7 — Cổng đối soát bảng công (`sheet_gate`, đang bật trên site)

- Phiếu đoạn: `require_submitted_sheet` giữ nguyên, vì đoạn nằm trong bảng tháng đã chốt.
- Đối soát: **tổng `payment_days` của các phiếu đoạn** (không tính phiếu đã huỷ, tính cả phiếu đang
  lưu) so với cột "Tổng công" của bảng đã chốt.
  - Khi lưu nháp: **không so**. Phiếu kia có thể còn số cũ (bảng vừa chốt lại, nút "Tạo phiếu lương"
    làm mới lần lượt từng phiếu); so lúc đó thì kẹt cả hai phiếu nháp. (Sửa sau soát code 2026-12-01;
    bản đầu so cả lúc lưu.)
  - Khi **submit**: thiếu phiếu anh em → chặn ("phải lập đủ 2 phiếu"); có đủ → so tổng, lệch → chặn.
- Phiếu thường: không đổi.

### D8 — Gỡ cơ chế hệ số blend

Bỏ `probation_worked_days` (hook + `MVLInput`), phần blend trong `compute_mvl` / `_effective_coefficient`,
`paid_work_days_between`, và thay các test blend cũ. Sau D1–D2 đường blend không còn chạy tới: phiếu
Chính thức phủ qua D hoặc bị chặn, hoặc đã bị tách.

### D9 — Báo cáo

`MVL Salary Register` và file Excel đã lấy theo từng phiếu. Chỉ đổi `order_by` thành
`employee, start_date`, để dòng thử việc đứng trước. Cột "Loại Hợp đồng" đã phân biệt Thử việc /
Chính thức. Dòng "Số công làm việc chuẩn" lấy H7 cả kỳ nên vẫn đúng.

## Bất biến phải chứng minh (test)

1. Nhân viên **không** có ngày chính thức giữa kỳ: phiếu (I, J, K, Q, R, S, T, U, payment_days,
   total_working_days) **y hệt** trước khi sửa. Chạy toàn bộ suite MVL.
2. Ca chị Hà (D = 03/11/2026, Thử việc 15tr từ 01/10, Chính thức từ 03/11): Payroll Entry ra 2 phiếu,
   **H7 của cả 2 = công chuẩn tháng 11**, H_A + H_B = Tổng công bảng tháng. Số tiền khớp phép tính tay
   theo D5.
3. Additional Salary định kỳ chỉ xuất hiện ở phiếu B. Khoản không định kỳ theo `payroll_date`.
4. Phiếu tay phủ qua D bị chặn. 4 cấu hình sai của D2 ra đúng lỗi, kể cả phiếu "Chính thức" trọn
   tháng trước D. Lỗi gốc không còn "None".
4b. Nút "Tạo phiếu lương" của Bảng Công Tháng ra 2 phiếu đoạn; bấm lại thì làm mới đúng 2 phiếu nháp đó.
4c. Phiếu đoạn không dùng số buổi ăn ghi đè trên SSA.
5. Gate: lưu phiếu A một mình thì qua; lưu lại nháp khi phiếu kia còn số cũ thì qua; submit khi thiếu B
   thì chặn; đủ 2 phiếu mà tổng lệch thì chặn lúc submit.
6. Báo cáo: 2 dòng, thứ tự A rồi B, dòng tổng cộng đúng.

Chạy qua harness rollback trên `miyano` (không `run-tests`), có kiểm tra rò rỉ.

## Để lại cho người làm

Đặt module ở đâu (đề xuất `hrms/vn_payroll/probation_split.py`), tên hàm, cách nhận diện "phiếu đoạn",
cách gắn vào luồng Additional Salary, thứ tự hook trong `hooks.py`.

## Ghi chú vận hành

Site `miyano` trên máy dev **không có** HR-SSA-26-12-00001. HR đang thao tác trên một server khác.
Deploy lên đó phải có `bench migrate` (nếu có schema) và restart app, là cổng riêng.
