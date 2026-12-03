# Copyright (c) 2026, Miyano Việt Nam.
"""`PerTestRollback` phải cô lập test kể cả khi code dưới test COMMIT.

CI 12/2026: `process_auto_attendance` commit giữa test → Yêu cầu chấm công của test trước ở lại DB,
test sau nổ `OverlappingAttendanceRequestError`. Harness trên máy chặn commit nên không lộ.

Chạy qua harness rollback — KHÔNG `bench --site miyano run-tests`.
"""

import unittest

import frappe
from frappe.tests.utils import FrappeTestCase

from hrms.tests.isolation import PerTestRollback

MARKER = "hrms isolation probe — must never persist"


class _CommitsMidTest(PerTestRollback, unittest.TestCase):
	"""Test con: ghi một bản ghi rồi commit, như `process_auto_attendance`."""

	def test_writes_then_commits(self):
		frappe.get_doc({"doctype": "ToDo", "description": MARKER}).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep


def run_inner():
	suite = unittest.defaultTestLoader.loadTestsFromTestCase(_CommitsMidTest)
	return unittest.TextTestRunner(stream=open("/dev/null", "w"), verbosity=0).run(suite)


class TestPerTestRollbackSurvivesCommit(FrappeTestCase):
	def test_commit_inside_a_test_does_not_leak_its_records(self):
		result = run_inner()
		self.assertTrue(result.wasSuccessful(), result.errors or result.failures)
		self.assertFalse(
			frappe.db.exists("ToDo", {"description": MARKER}),
			"bản ghi của test đã commit lọt ra ngoài — test sau sẽ đâm vào nó",
		)

	def test_commit_is_handed_back_exactly_as_it_was(self):
		# Harness trên miyano chặn commit bằng cách gán lên instance; mixin gỡ nhầm cái đó thì test
		# sau commit thẳng vào dữ liệu thật.
		before = frappe.local.db.__dict__.get("commit")
		run_inner()
		self.assertIs(frappe.local.db.__dict__.get("commit"), before)
