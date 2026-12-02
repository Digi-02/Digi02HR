from datetime import date, datetime, time
from zoneinfo import ZoneInfo
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse

from .attendance_status import get_daily_status
from .models import (
    AttendanceRecord,
    AttendanceSettings,
    Category,
    CompanyHoliday,
    Employee,
    LeaveRequest,
    LeaveType,
    Organization,
    OrganizationMembership,
)


class CompanyWorkCalendarTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name="Northstar Foods Ltd",
            slug="northstar-work-calendar",
            setup_completed=True,
            timezone="Africa/Lagos",
        )
        self.category = Category.objects.create(
            organization=self.organization,
            name="Staff",
            code="STAFF",
        )
        self.settings = AttendanceSettings.objects.create(
            organization=self.organization,
            workday_start=time(8, 0),
            late_threshold=time(8, 30),
        )
        self.employee = self._employee("Amaka", "Nwankwo", "NSF-CAL-001")
        self.on_leave_employee = self._employee(
            "Bola",
            "Danjuma",
            "NSF-CAL-002",
        )
        self.unaccounted_employee = self._employee(
            "Chidi",
            "Okafor",
            "NSF-CAL-003",
        )
        self.late_employee = self._employee(
            "Ngozi",
            "Eze",
            "NSF-CAL-004",
        )
        self.annual_leave = LeaveType.objects.create(
            organization=self.organization,
            name="Annual Leave",
            code="annual_leave",
            annual_entitlement_days=20,
        )

        self.owner = User.objects.create_user(
            username="calendar-owner",
            password="test-password",
        )
        OrganizationMembership.objects.create(
            user=self.owner,
            organization=self.organization,
            role="owner",
            is_active=True,
        )
        self.client = Client()
        self.client.force_login(self.owner)

    def _employee(self, first_name, last_name, employee_id, organization=None):
        organization = organization or self.organization
        category = self.category
        if organization != self.organization:
            category = Category.objects.create(
                organization=organization,
                name="Staff",
                code="STAFF",
            )
        return Employee.objects.create(
            organization=organization,
            employee_id=employee_id,
            category=category,
            first_name=first_name,
            last_name=last_name,
            email=f"{employee_id.lower()}@example.com",
            phone="0800-000-0001",
            gender="FEMALE",
            hire_date=date(2026, 1, 1),
            is_active=True,
        )

    def _check_in(self, employee, day, at=time(8, 10), organization=None):
        organization = organization or self.organization
        return AttendanceRecord.objects.create(
            organization=organization,
            employee=employee,
            check_in_time=datetime.combine(
                day,
                at,
                tzinfo=ZoneInfo(organization.timezone),
            ),
        )

    def test_weekend_has_no_absences_but_checkins_and_leave_remain_visible(self):
        saturday = date(2026, 12, 5)
        self._check_in(self.employee, saturday)
        self._check_in(self.late_employee, saturday, at=time(8, 30))
        LeaveRequest.objects.create(
            organization=self.organization,
            employee=self.on_leave_employee,
            leave_type=self.annual_leave,
            start_date=saturday,
            end_date=saturday,
            reason="Family commitment",
            status="approved",
        )

        result = get_daily_status(self.organization, saturday)
        rows = {row["id"]: row for row in result["employees"]}

        self.assertEqual(result["day_type"], "weekend")
        self.assertEqual(result["totals"]["absent"], 0)
        self.assertEqual(rows[self.employee.pk]["status"], "present")
        self.assertEqual(rows[self.late_employee.pk]["status"], "late")
        self.assertEqual(rows[self.on_leave_employee.pk]["status"], "on_leave")
        self.assertEqual(
            rows[self.unaccounted_employee.pk]["status"],
            "not_scheduled",
        )
        self.assertEqual(
            sum(row["status"] == "not_scheduled" for row in result["employees"]),
            1,
        )
        self.assertEqual(result["totals"]["present"], 2)
        self.assertEqual(result["totals"]["late"], 1)

    def test_holiday_has_no_absences_and_keeps_real_checkins(self):
        holiday_date = date(2026, 12, 7)
        CompanyHoliday.objects.create(
            organization=self.organization,
            date=holiday_date,
            name="Founders Day",
        )
        self._check_in(self.employee, holiday_date)

        result = get_daily_status(self.organization, holiday_date)

        self.assertEqual(result["day_type"], "holiday")
        self.assertEqual(result["totals"]["absent"], 0)
        self.assertEqual(result["employees"][0]["status"], "present")
        self.assertEqual(
            sum(row["status"] == "not_scheduled" for row in result["employees"]),
            3,
        )

    def test_weekday_absence_and_lateness_rules_remain_unchanged(self):
        monday = date(2026, 12, 7)
        self._check_in(self.employee, monday, at=time(8, 30))

        result = get_daily_status(self.organization, monday)

        self.assertEqual(result["day_type"], "working")
        self.assertEqual(result["totals"]["late"], 1)
        self.assertEqual(result["totals"]["absent"], 3)
        self.assertEqual(result["employees"][0]["status"], "late")

    def test_calendar_is_isolated_by_company(self):
        saturday = date(2026, 12, 5)
        other_organization = Organization.objects.create(
            name="Other Foods Ltd",
            slug="other-work-calendar",
            setup_completed=True,
            timezone="Africa/Lagos",
        )
        other_settings = AttendanceSettings.objects.create(
            organization=other_organization,
            working_weekdays=[5],
        )
        other_employee = self._employee(
            "Other",
            "Employee",
            "OTHER-CAL-001",
            organization=other_organization,
        )

        northstar = get_daily_status(self.organization, saturday)
        other_company = get_daily_status(other_organization, saturday)

        self.assertEqual(northstar["day_type"], "weekend")
        self.assertEqual(northstar["totals"]["absent"], 0)
        self.assertEqual(other_company["day_type"], "working")
        self.assertEqual(other_company["totals"]["absent"], 1)
        self.assertEqual(other_settings.working_weekdays, [5])
        self.assertEqual(other_employee.organization, other_organization)

    def test_attendance_settings_screen_saves_weekdays_and_holidays(self):
        url = reverse("organization_attendance_settings")
        settings_response = self.client.post(
            url,
            {
                "action": "save_settings",
                "workday_start": "08:00",
                "late_threshold": "08:30",
                "working_weekdays": ["0", "2", "4", "5"],
                "birthday_reminder_days": "7",
                "internship_reminder_days": "14",
            },
        )
        self.assertEqual(settings_response.status_code, 302)
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.working_weekdays, [0, 2, 4, 5])

        holiday_response = self.client.post(
            url,
            {
                "action": "add_holiday",
                "date": "2026-12-07",
                "name": "Founders Day",
            },
        )
        self.assertEqual(holiday_response.status_code, 302)
        holiday = CompanyHoliday.objects.get(organization=self.organization)
        self.assertEqual(holiday.name, "Founders Day")

        settings_page = self.client.get(url)
        self.assertEqual(settings_page.status_code, 200)
        self.assertContains(settings_page, "Working Weekdays")
        self.assertContains(settings_page, "Founders Day")

        delete_response = self.client.post(
            url,
            {"action": "delete_holiday", "holiday_id": str(holiday.pk)},
        )
        self.assertEqual(delete_response.status_code, 302)
        self.assertFalse(
            CompanyHoliday.objects.filter(pk=holiday.pk).exists(),
        )

    def test_dashboard_absent_filter_uses_company_work_calendar(self):
        saturday = date(2026, 12, 5)
        with patch(
            "attendance.models.organization_today",
            return_value=saturday,
        ):
            response = self.client.get(
                reverse("dashboard"),
                {"attendance_status": "absent"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["day_type"], "weekend")
        self.assertEqual(response.context["absent_count"], 0)
        self.assertEqual(response.context["attendance_people"], [])
