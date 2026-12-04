# Copyright (c) 2026, Miyano Việt Nam.
"""Email phiếu lương: phiếu nào có địa chỉ là phải ra Email Queue, và Submit không chờ PDF.

HR báo 2026-11-04: tích 10 phiếu, chỉ 6 email được tạo. Hai đường rơi không ai thấy:
- nhân viên chưa có Email ưu tiên → `email_salary_slip` chỉ `msgprint` TRONG job nền;
- một phiếu lỗi (PDF / email template) → cả job dừng, các phiếu sau không bao giờ được gửi.

HR báo 2026-12-04: Submit phiếu lương chậm, email "lúc có lúc không", ERP không tạo Email Queue.
- Người nhận chỉ đọc `prefered_email` — ô này trống khi chưa chọn "Preferred Contact Email", mà cả
  6/6 nhân viên thật đều chưa chọn (dù có email cá nhân) → không email nào được tạo.
- PDF render NGAY trong request Submit (đo trên miyano: 80-90% thời gian Submit, 0,5-2 s/phiếu) và
  job gửi được đẩy TRƯỚC commit → Submit lỗi/rollback vẫn có thể gửi phiếu.

HR quyết 2026-12-04: KHÔNG sinh PDF — nội dung phiếu nằm ngay trong thân email. Ngoại lệ duy nhất:
bật "Encrypt salary slips in emails" thì vẫn là PDF có mật khẩu và thân email không chứa số lương
(thân email không khoá được).

`tabError Log` là MyISAM — rollback KHÔNG xoá được — nên test chặn `frappe.log_error` chứ không đếm
bản ghi (bản cũ đếm bản ghi và để rác lại trên miyano mỗi lần chạy).
"""

import email
from io import BytesIO
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.payroll.doctype.salary_slip import salary_slip as module
from hrms.tests.isolation import PerTestRollback
from hrms.tests.vn_test_utils import default_company

EMAIL_FIELDS = ("prefered_email", "prefered_contact_email", "user_id", "company_email", "personal_email")


def bare_slip(employee) -> str:
	"""Phiếu tối thiểu chỉ để có tên + nhân viên (bỏ qua validate — test không tính lương)."""
	doc = frappe.get_doc(
		{
			"doctype": "Salary Slip",
			"employee": employee,
			"employee_name": frappe.db.get_value("Employee", employee, "employee_name"),
			"company": default_company(),
			"start_date": "2099-06-01",
			"end_date": "2099-06-30",
			"posting_date": "2099-06-30",
		}
	)
	doc.set_new_name()
	doc.db_insert()
	return doc.name


def employee_with_emails(user: str, **emails) -> str:
	"""Nhân viên chỉ có đúng các ô email truyền vào — mọi ô email khác để trống."""
	emp = make_employee(user, company=default_company())
	fields = dict.fromkeys(EMAIL_FIELDS)
	fields.update(emails)
	frappe.db.set_value("Employee", emp, fields)
	return emp


def queued_recipients(slip: str) -> list[str]:
	queues = frappe.get_all(
		"Email Queue", filters={"reference_doctype": "Salary Slip", "reference_name": slip}, pluck="name"
	)
	return frappe.get_all("Email Queue Recipient", filters={"parent": ["in", queues]}, pluck="recipient")


def queued_mail(slip: str) -> tuple[str, list]:
	"""(thân HTML, các phần đính kèm) của đúng email đã xếp hàng — thứ nhân viên sẽ nhận."""
	(raw,) = frappe.get_all(
		"Email Queue", filters={"reference_doctype": "Salary Slip", "reference_name": slip}, pluck="message"
	)
	mime = email.message_from_string(raw)
	html = "".join(
		p.get_payload(decode=True).decode(p.get_content_charset() or "utf-8")
		for p in mime.walk()
		if p.get_content_type() == "text/html" and p.get_content_disposition() != "attachment"
	)
	return html, [p for p in mime.walk() if p.get_content_disposition() == "attachment"]


class TestEmailSalarySlips(PerTestRollback, FrappeTestCase):
	def test_slips_without_any_email_are_reported_not_silently_dropped(self):
		ok = bare_slip(employee_with_emails("ss_mail_ok@codes.com", prefered_email="ss_mail_ok@codes.com"))
		missing_emp = employee_with_emails("ss_mail_missing@codes.com")
		missing = bare_slip(missing_emp)

		with patch.object(frappe, "enqueue") as enqueue, patch.object(frappe, "msgprint") as msgprint:
			module.enqueue_email_salary_slips([ok, missing])

		self.assertEqual(enqueue.call_args.kwargs["names"], [ok], "chỉ xếp hàng phiếu có người nhận")
		shown = " ".join(str(c.args[0]) for c in msgprint.call_args_list)
		self.assertIn(frappe.db.get_value("Employee", missing_emp, "employee_name"), shown)
		self.assertIn("1", shown)  # số phiếu đã xếp hàng

	def test_nothing_sendable_enqueues_nothing(self):
		missing = bare_slip(employee_with_emails("ss_mail_none@codes.com"))
		with patch.object(frappe, "enqueue") as enqueue, patch.object(frappe, "msgprint"):
			module.enqueue_email_salary_slips([missing])
		enqueue.assert_not_called()

	def test_list_view_counts_company_or_personal_email_as_sendable(self):
		company = bare_slip(employee_with_emails("ss_mail_co@codes.com", company_email="ss.co@codes.com"))
		personal = bare_slip(employee_with_emails("ss_mail_pe@codes.com", personal_email="ss.pe@codes.com"))

		self.assertEqual(module.split_slips_by_receiver([company, personal]), ([company, personal], []))

	def test_one_failing_slip_does_not_stop_the_rest(self):
		names = [
			bare_slip(employee_with_emails(f"ss_mail_loop{i}@codes.com", personal_email=f"loop{i}@codes.com"))
			for i in range(3)
		]
		sent = []

		def fake_deliver(self, receiver):
			if self.name == names[0]:
				raise frappe.ValidationError("PDF hỏng")
			sent.append(self.name)

		with (
			patch.object(module.SalarySlip, "deliver_email", fake_deliver),
			patch.object(frappe, "log_error") as log_error,
			patch.object(frappe, "publish_realtime"),
		):
			module.email_salary_slips(names)

		self.assertEqual(sent, names[1:], "phiếu lỗi không chặn các phiếu sau")
		log_error.assert_called_once()
		self.assertEqual(log_error.call_args.kwargs["reference_name"], names[0], "phiếu lỗi được ghi log")


class TestSalarySlipEmailQueue(PerTestRollback, FrappeTestCase):
	"""Tiêu chí HR 2026-12-04: có địa chỉ là có Email Queue (không cần gửi thật)."""

	def test_falls_back_to_personal_email_when_preferred_is_not_chosen(self):
		slip = bare_slip(employee_with_emails("ss_mail_fb@codes.com", personal_email="ss.fb@codes.com"))

		frappe.get_doc("Salary Slip", slip).email_salary_slip()

		self.assertEqual(queued_recipients(slip), ["ss.fb@codes.com"])

	def test_preferred_email_still_wins(self):
		slip = bare_slip(
			employee_with_emails(
				"ss_mail_pref@codes.com",
				prefered_email="ss.pref@codes.com",
				personal_email="ss.other@codes.com",
			)
		)

		frappe.get_doc("Salary Slip", slip).email_salary_slip()

		self.assertEqual(queued_recipients(slip), ["ss.pref@codes.com"])

	def test_list_job_queues_an_email_for_every_slip(self):
		a = bare_slip(employee_with_emails("ss_mail_la@codes.com", prefered_email="ss.la@codes.com"))
		b = bare_slip(employee_with_emails("ss_mail_lb@codes.com", personal_email="ss.lb@codes.com"))

		module.email_salary_slips([a, b])

		self.assertEqual(queued_recipients(a), ["ss.la@codes.com"])
		self.assertEqual(queued_recipients(b), ["ss.lb@codes.com"])

	def test_submit_does_not_render_pdf_and_queues_only_after_commit(self):
		slip = bare_slip(employee_with_emails("ss_mail_fast@codes.com", personal_email="ss.fast@codes.com"))

		with patch.object(module, "enqueue") as enqueue, patch.object(frappe, "attach_print") as attach_print:
			frappe.get_doc("Salary Slip", slip).email_salary_slip()

		attach_print.assert_not_called()  # PDF thuộc về job nền, không chặn request Submit
		enqueue.assert_called_once()
		kwargs = enqueue.call_args.kwargs
		self.assertIs(enqueue.call_args.args[0], module.deliver_salary_slip_email)
		self.assertTrue(kwargs["enqueue_after_commit"], "rollback thì không được gửi")
		self.assertEqual((kwargs["salary_slip"], kwargs["receiver"]), (slip, "ss.fast@codes.com"))


class TestSalarySlipEmailContent(PerTestRollback, FrappeTestCase):
	"""HR 2026-12-04: phiếu lương nằm trong thân email, không sinh PDF."""

	def test_slip_is_in_the_email_body_and_no_pdf_is_generated(self):
		emp = employee_with_emails("ss_mail_body@codes.com", personal_email="ss.body@codes.com")
		slip = bare_slip(emp)

		with patch.object(frappe, "attach_print", wraps=frappe.attach_print) as attach_print:
			frappe.get_doc("Salary Slip", slip).email_salary_slip()

		attach_print.assert_not_called()  # không wkhtmltopdf
		html, attachments = queued_mail(slip)
		self.assertEqual(attachments, [], "không đính kèm file")
		self.assertIn(
			frappe.db.get_value("Employee", emp, "employee_name"), html, "nội dung phiếu trong thân"
		)

	def test_encrypted_setting_still_sends_a_locked_pdf_and_keeps_numbers_out_of_the_body(self):
		from pypdf import PdfReader

		frappe.db.set_single_value(
			"Payroll Settings", {"encrypt_salary_slips_in_emails": 1, "password_policy": "{name}"}
		)
		emp = employee_with_emails("ss_mail_lock@codes.com", personal_email="ss.lock@codes.com")
		slip = bare_slip(emp)

		frappe.get_doc("Salary Slip", slip).email_salary_slip()

		html, attachments = queued_mail(slip)
		self.assertEqual(len(attachments), 1)
		self.assertTrue(PdfReader(BytesIO(attachments[0].get_payload(decode=True))).is_encrypted)
		self.assertNotIn(
			frappe.db.get_value("Employee", emp, "employee_name"), html, "thân email không lộ phiếu"
		)
