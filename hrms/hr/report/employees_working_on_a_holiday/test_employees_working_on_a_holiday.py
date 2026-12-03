import frappe
from frappe import _
from frappe.tests.utils import FrappeTestCase
from frappe.utils import getdate

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.attendance.attendance import mark_attendance
from hrms.hr.report.employees_working_on_a_holiday.employees_working_on_a_holiday import execute
from hrms.tests.work_calendar_fixture import ALL_WEEK, ensure_shift

# Miyano: an employee's weekly rest days come from the work schedule of their shift, and Holiday List
# only holds public holidays. A fixed month keeps the test independent of today's weekday.
FROM_DATE, TO_DATE = getdate("2025-03-01"), getdate("2025-03-31")
FIRST_SUNDAY = getdate("2025-03-02")
FIRST_MONDAY = getdate("2025-03-03")
FIRST_TUESDAY = getdate("2025-03-04")
SECOND_SUNDAY = getdate("2025-03-09")
SECOND_TUESDAY = getdate("2025-03-11")
PUBLIC_HOLIDAY = getdate("2025-03-12")  # a Wednesday, i.e. a scheduled day for every shift below

HOLIDAY_LIST = "_Test WOH Public Holidays"


class TestEmployeesWorkingOnAHoliday(FrappeTestCase):
	def setUp(self):
		self.company = "_Test Company"
		frappe.db.delete("Attendance")

	def test_report(self):
		holiday_list = make_public_holiday_list()
		sunday_off = make_shift_with_day_off("Sunday")
		monday_off = make_shift_with_day_off("Monday")
		tuesday_off = make_shift_with_day_off("Tuesday")

		emp1 = make_employee(
			"testemp@sunday.com", company=self.company, holiday_list=holiday_list, default_shift=sunday_off
		)
		emp2 = make_employee(
			"testemp2@monday.com", company=self.company, holiday_list=holiday_list, default_shift=monday_off
		)
		emp3 = make_employee(
			"testemp3@tuesday.com", company=self.company, holiday_list=holiday_list, default_shift=tuesday_off
		)

		# employees working on their own rest day
		mark_attendance(emp1, FIRST_SUNDAY, "Present")
		mark_attendance(emp1, SECOND_SUNDAY, "Present")
		mark_attendance(emp2, FIRST_MONDAY, "Present")
		mark_attendance(emp3, SECOND_TUESDAY, "Present")
		# employee working on a public holiday
		mark_attendance(emp3, PUBLIC_HOLIDAY, "Present")

		# employees working on working days — Sunday is one for emp2, whose shift works Sundays
		mark_attendance(emp1, FIRST_TUESDAY, "Present")
		mark_attendance(emp2, FIRST_SUNDAY, "Present")
		mark_attendance(emp3, FIRST_MONDAY, "Present")

		filters = frappe._dict(
			{
				"from_date": FROM_DATE,
				"to_date": TO_DATE,
				"company": self.company,
			}
		)
		report = execute(filters=filters)
		rows = report[1]

		self.assertEqual(len(rows), 5)

		rest_day, public_holiday = _("Nghỉ cuối tuần"), _("Nghỉ lễ")
		self.assertEqual(
			{(d[0], getdate(d[2]), d[4]) for d in rows},
			{
				(emp1, FIRST_SUNDAY, rest_day),
				(emp1, SECOND_SUNDAY, rest_day),
				(emp2, FIRST_MONDAY, rest_day),
				(emp3, SECOND_TUESDAY, rest_day),
				(emp3, PUBLIC_HOLIDAY, public_holiday),
			},
		)

		weekly_offs = {
			emp1: "Sunday",
			emp2: "Monday",
			emp3: "Tuesday",
		}
		for d in rows:
			if d[4] == rest_day:
				self.assertEqual(weekly_offs[d[0]], getdate(d[2]).strftime("%A"))


def make_shift_with_day_off(day_off: str) -> str:
	"""A shift whose weekly schedule is every day except `day_off`."""
	return ensure_shift(f"_Test WOH {day_off} Off", [d for d in ALL_WEEK if d != day_off])


def make_public_holiday_list() -> str:
	"""A Holiday List holding a single public holiday and no weekly offs, as Miyano keeps them."""
	frappe.delete_doc_if_exists("Holiday List", HOLIDAY_LIST, force=True)
	return (
		frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": HOLIDAY_LIST,
				"from_date": FROM_DATE,
				"to_date": TO_DATE,
				"holidays": [{"holiday_date": PUBLIC_HOLIDAY, "description": "_Test Public Holiday"}],
			}
		)
		.insert()
		.name
	)
