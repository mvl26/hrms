from datetime import date, datetime, time

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import format_datetime

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.shift_type.test_shift_type import setup_shift_type
from hrms.hr.report.shift_attendance.shift_attendance import execute
from hrms.tests.test_utils import create_company

# Miyano: the weekly schedule lives on the work schedule (Shift Type → Work Calendar Settings), not in
# Holiday List. Neither test shift declares working days, so both fall back to the company default,
# Mon-Fri on CI (`before_tests`). Fixed dates keep the test independent of today's weekday:
REST_DAY = date(2023, 1, 1)  # Sunday — outside the weekly schedule
MONDAY, TUESDAY, WEDNESDAY = date(2023, 1, 2), date(2023, 1, 3), date(2023, 1, 4)


class TestShiftAttendance(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		create_company()
		super().setUpClass()
		frappe.db.delete("Employee", {"company": "_Test Company"})

		cls.create_records()

	@classmethod
	def tearDownClass(cls):
		frappe.db.rollback()

	@classmethod
	def create_records(cls):
		cls.shift1 = setup_shift_type(
			shift_type="Shift 1",
			start_time="08:00:00",
			end_time="12:00:00",
			working_hours_threshold_for_half_day=2,
			working_hours_threshold_for_absent=1,
			enable_late_entry_marking=1,
			enable_early_exit_marking=1,
			# pinned: an existing "Shift 1" from another test would otherwise keep its own value
			mark_auto_attendance_on_holidays=0,
			process_attendance_after="2023-01-01",
			last_sync_of_checkin="2023-01-05 04:00:00",
		)
		cls.shift2 = setup_shift_type(
			shift_type="Shift 2",
			start_time="22:00:00",
			end_time="02:00:00",
			working_hours_threshold_for_half_day=2,
			working_hours_threshold_for_absent=1,
			enable_late_entry_marking=1,
			enable_early_exit_marking=1,
			mark_auto_attendance_on_holidays=0,
			process_attendance_after="2023-01-01",
			last_sync_of_checkin="2023-01-05 04:00:00",
		)

		cls.emp1 = make_employee(
			"employee1@example.com",
			company="_Test Company",
			default_shift="Shift 1",
		)
		cls.emp2 = make_employee(
			"employee2@example.com",
			company="_Test Company",
			default_shift="Shift 2",
		)

		# Rest day (Sunday): logs are kept but no attendance is generated from them
		cls.rest_day_logs = [
			make_checkin(cls.emp1, datetime(2023, 1, 1, 7, 30), "IN"),
			make_checkin(cls.emp1, datetime(2023, 1, 1, 12, 30), "OUT"),
			make_checkin(cls.emp2, datetime(2023, 1, 1, 22, 30), "IN"),
			make_checkin(cls.emp2, datetime(2023, 1, 2, 1, 30), "OUT"),
		]

		# Present | Early Entry | Late Exit
		make_checkin(cls.emp1, datetime(2023, 1, 2, 7, 30), "IN")
		make_checkin(cls.emp1, datetime(2023, 1, 2, 12, 30), "OUT")
		# Present | Late Entry | Late Exit
		make_checkin(cls.emp1, datetime(2023, 1, 3, 8, 30), "IN")
		make_checkin(cls.emp1, datetime(2023, 1, 3, 12, 30), "OUT")
		# Present | Early Entry | Early Exit
		make_checkin(cls.emp1, datetime(2023, 1, 4, 7, 30), "IN")
		make_checkin(cls.emp1, datetime(2023, 1, 4, 11, 30), "OUT")
		# Present | Late Entry | Early Exit
		make_checkin(cls.emp2, datetime(2023, 1, 2, 22, 30), "IN")
		make_checkin(cls.emp2, datetime(2023, 1, 3, 1, 30), "OUT")
		# Half Day | Early Entry | Early Exit
		make_checkin(cls.emp2, datetime(2023, 1, 3, 21, 30), "IN")
		make_checkin(cls.emp2, datetime(2023, 1, 3, 23, 15), "OUT")
		# Absent | Early Entry | Early Exit
		make_checkin(cls.emp2, datetime(2023, 1, 4, 21, 30), "IN")
		make_checkin(cls.emp2, datetime(2023, 1, 4, 22, 15), "OUT")

		cls.shift1.process_auto_attendance()
		cls.shift2.process_auto_attendance()

	def get_filters(self):
		# the range deliberately starts on the rest day
		return frappe._dict(
			{
				"company": "_Test Company",
				"from_date": REST_DAY,
				"to_date": WEDNESDAY,
			}
		)

	def test_data(self):
		report = execute(self.get_filters())
		data = report[1]
		for i, d in enumerate(data):
			data[i] = {k: d[k] for k in ("shift", "attendance_date", "status", "in_time", "out_time")}
		expected_data = [
			{
				"shift": "Shift 1",
				"attendance_date": MONDAY,
				"status": "Present",
				"in_time": time(7, 30),
				"out_time": time(12, 30),
			},
			{
				"shift": "Shift 1",
				"attendance_date": TUESDAY,
				"status": "Present",
				"in_time": time(8, 30),
				"out_time": time(12, 30),
			},
			{
				"shift": "Shift 1",
				"attendance_date": WEDNESDAY,
				"status": "Present",
				"in_time": time(7, 30),
				"out_time": time(11, 30),
			},
			{
				"shift": "Shift 2",
				"attendance_date": MONDAY,
				"status": "Present",
				"in_time": format_datetime(datetime(2023, 1, 2, 22, 30)),
				"out_time": format_datetime(datetime(2023, 1, 3, 1, 30)),
			},
			{
				"shift": "Shift 2",
				"attendance_date": TUESDAY,
				"status": "Half Day",
				"in_time": time(21, 30),
				"out_time": time(23, 15),
			},
			{
				"shift": "Shift 2",
				"attendance_date": WEDNESDAY,
				"status": "Absent",
				"in_time": time(21, 30),
				"out_time": time(22, 15),
			},
		]
		self.assertEqual(expected_data, data)

	def test_rest_day_checkins_are_kept_but_not_reported(self):
		"""Miyano: check-ins on a day outside the weekly schedule stay on record (overtime will read
		them later) but generate no attendance, so the shift attendance report has no row for them."""
		logs = frappe.get_all(
			"Employee Checkin",
			filters={"name": ["in", self.rest_day_logs]},
			fields=["name", "shift", "attendance"],
		)
		self.assertEqual(len(logs), 4)
		self.assertTrue(all(log.shift for log in logs))
		self.assertFalse([log.name for log in logs if log.attendance])

		data = execute(self.get_filters())[1]
		self.assertNotIn(REST_DAY, [d.attendance_date for d in data])

	def test_chart(self):
		report = execute(self.get_filters())
		chart_data = report[3]["data"]
		expected_labels = ["Shift 1", "Shift 2"]
		self.assertEqual(expected_labels, chart_data["labels"])
		expected_values = [3, 3]
		self.assertEqual(expected_values, chart_data["datasets"][0]["values"])

	def test_report_summary(self):
		report = execute(self.get_filters())
		present_records = report[4][0]["value"]
		self.assertEqual(4, present_records)
		half_day_records = report[4][1]["value"]
		self.assertEqual(1, half_day_records)
		absent_records = report[4][2]["value"]
		self.assertEqual(1, absent_records)
		late_entries = report[4][3]["value"]
		self.assertEqual(2, late_entries)
		early_exits = report[4][4]["value"]
		self.assertEqual(4, early_exits)


def make_checkin(employee, time, log_type):
	return (
		frappe.get_doc(
			{
				"doctype": "Employee Checkin",
				"employee": employee,
				"time": time,
				"log_type": log_type,
			}
		)
		.insert()
		.name
	)
