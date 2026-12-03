# Copyright (c) 2026, Miyano Việt Nam.
"""Cô lập từng test method — thứ `FrappeTestCase` KHÔNG cung cấp.

`FrappeTestCase.setUpClass` chỉ đăng ký `cls.addClassCleanup(_rollback_db)`
(xem `frappe/tests/utils.py`), nghĩa là rollback đúng một lần ở `tearDownClass`. Mọi test method
trong cùng một class vì thế dùng chung MỘT transaction: bản ghi test trước tạo ra vẫn còn nguyên
khi test sau chạy.

Với test của Miyano, phần lớn dùng đi dùng lại cùng một nhân viên và cùng một mốc thời gian neo
(ví dụ 2099-06-15, hay kỳ phép 2099), điều đó làm test thứ hai trở đi đâm vào bản ghi của test đầu
— `DuplicateAttendanceError`, trùng Leave Allocation, v.v. Harness console của repo mở savepoint
quanh mỗi test nên cục bộ không lộ; CI chạy `bench run-tests` thì lộ ngay.

Cho class kế thừa `PerTestRollback` TRƯỚC `FrappeTestCase` để mỗi test tự dọn sau lưng nó.
"""

import frappe

SAVEPOINT = "hrms_per_test"
_UNSET = object()


def restore_commit(db, previous):
	if previous is _UNSET:
		db.__dict__.pop("commit", None)  # `commit` thật của class hiện lại
	else:
		db.commit = previous


class PerTestRollback:
	"""Mở savepoint ở `setUp`, rollback về đúng đó sau mỗi test.

	Chỉ hoàn tác thay đổi DB — savepoint không gọi được rollback watcher, nên test nào ghi ra
	filesystem vẫn phải tự dọn.
	"""

	def _callSetUp(self):
		# Móc vào `_callSetUp` chứ KHÔNG phải `setUp`: rất nhiều test class ở đây tự định nghĩa
		# `setUp` mà không gọi `super().setUp()` — móc vào `setUp` thì bản của mixin không bao giờ
		# chạy và cô lập biến mất trong im lặng. `unittest.TestCase.run()` luôn đi qua `_callSetUp`
		# (có từ Python 3.8), nên savepoint được mở kể cả khi lớp con ghi đè `setUp`.
		frappe.db.savepoint(SAVEPOINT)
		# đăng ký trước mọi cleanup của chính test → chạy sau cùng (LIFO), dọn nốt phần còn lại
		self.addCleanup(self.rollback_to_savepoint)
		self.suspend_commit()
		super()._callSetUp()

	def suspend_commit(self):
		"""Chặn COMMIT trong lúc test chạy — y như harness rollback trên miyano.

		Code dưới test vẫn commit ở vài chỗ (`process_auto_attendance`, sinh công miễn chấm công…).
		Một lần commit thật vừa huỷ savepoint vừa ghi vĩnh viễn mọi thứ test đã tạo, nên test SAU
		đâm vào bản ghi của test TRƯỚC: CI 12/2026 đỏ `OverlappingAttendanceRequestError` vì Yêu cầu
		chấm công của test đầu đã được commit. Harness trên máy chặn commit nên không bao giờ lộ —
		chặn ở đây để CI chạy đúng điều kiện test đã được kiểm."""
		db = frappe.local.db
		# Trả lại ĐÚNG thứ đang có, không gỡ bừa: harness trên miyano cũng chặn commit bằng cách gán
		# lên instance — gỡ mất cái đó là test sau commit thẳng vào dữ liệu thật.
		previous = db.__dict__.get("commit", _UNSET)
		db.commit = lambda *args, **kwargs: None
		self.addCleanup(restore_commit, db, previous)

	def rollback_to_savepoint(self):
		try:
			frappe.db.rollback(save_point=SAVEPOINT)
		except Exception:
			# Phòng hờ: commit lọt qua đường khác (DDL là implicit commit) huỷ savepoint → savepoint
			# không còn, lùi về rollback cả transaction.
			frappe.db.rollback()
