from datetime import time
from io import StringIO

from django.core.management import call_command, CommandError
from django.test import TestCase, override_settings

from attendance.attendance_status import get_daily_status
from attendance.management.commands.seed_northstar_demo import (
    EMPLOYEE_PREFIX,
    MARKER,
    last_30_workdays,
)
from attendance.models import (
    AttendanceException,
    AttendanceExceptionType,
    AttendanceRecord,
    AttendanceSettings,
    Category,
    Department,
    Employee,
    LeaveRequest,
    LeaveType,
    Organization,
    OrganizationMembership,
    organization_today,
)


@override_settings(DEBUG=True)
class NorthstarDemoSeedCommandTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name='Northstar Foods Ltd',
            slug='northstar-foods-ltd',
            setup_completed=True,
            timezone='Africa/Lagos',
        )
        self.today = organization_today(self.organization)
        self.staff_category = Category.objects.create(
            organization=self.organization,
            name='Staff',
            code='STAFF',
            icon='bi-person',
            color='primary',
        )
        self.management_category = Category.objects.create(
            organization=self.organization,
            name='Management',
            code='MANAGEMENT',
            icon='bi-briefcase',
            color='primary',
        )
        self.departments = {}
        for code in ('OPS', 'HR', 'SALES', 'ACCT', 'ENG', 'ADMIN', 'CS', 'TECH'):
            self.departments[code] = Department.objects.create(
                organization=self.organization,
                name=code.title(),
                code=code,
                is_active=True,
            )
        AttendanceSettings.objects.create(
            organization=self.organization,
            workday_start=time(8, 0),
            late_threshold=time(8, 30),
        )
        self.annual_leave = LeaveType.objects.create(
            organization=self.organization,
            name='Annual Leave',
            code='annual_leave',
            annual_entitlement_days=20,
        )
        self.sick_leave = LeaveType.objects.create(
            organization=self.organization,
            name='Sick Leave',
            code='sick_leave',
            annual_entitlement_days=10,
        )
        for code, name in (('leave', 'Annual Leave'), ('sick', 'Sick Leave')):
            AttendanceExceptionType.objects.create(
                organization=self.organization,
                code=code,
                name=name,
            )

        self.legacy_employees = []
        for index in range(50):
            self.legacy_employees.append(Employee.objects.create(
                organization=self.organization,
                employee_id=f'LEGACY-{index + 1:03d}',
                category=self.staff_category,
                department=self.departments['OPS'],
                first_name=f'Legacy{index + 1}',
                last_name='Employee',
                email=f'legacy{index + 1}@example.com',
                phone=f'0800-111-{index + 1:04d}',
                gender='MALE',
                hire_date=self.today,
                is_active=True,
            ))
        self.legacy_snapshot = {
            employee.pk: (employee.employee_id, employee.is_active, employee.email)
            for employee in self.legacy_employees
        }

        other_organization = Organization.objects.create(
            name='Other Company',
            slug='other-company',
            timezone='Africa/Lagos',
        )
        other_category = Category.objects.create(
            organization=other_organization,
            name='Staff',
            code='STAFF',
            icon='bi-person',
            color='primary',
        )
        self.other_employee = Employee.objects.create(
            organization=other_organization,
            employee_id='OTHER-001',
            category=other_category,
            first_name='Other',
            last_name='Employee',
            email='other@example.com',
            phone='0800-222-0001',
            gender='FEMALE',
            hire_date=self.today,
            is_active=True,
        )

    def _run_command(self, *args):
        output = StringIO()
        call_command('seed_northstar_demo', *args, stdout=output, stderr=output)
        return output.getvalue()

    def _assert_legacy_employees_unchanged(self):
        current = Employee.objects.filter(
            organization=self.organization,
            pk__in=self.legacy_snapshot,
        ).order_by('pk')
        self.assertEqual(
            {
                employee.pk: (employee.employee_id, employee.is_active, employee.email)
                for employee in current
            },
            self.legacy_snapshot,
        )

    def test_seed_creates_expected_demo_statuses_and_synced_leave(self):
        self._run_command()

        demo_employees = Employee.objects.filter(
            organization=self.organization,
            employee_id__startswith=EMPLOYEE_PREFIX,
        )
        self.assertEqual(demo_employees.filter(is_active=True).count(), 20)
        self.assertEqual(demo_employees.filter(is_active=False).count(), 1)

        result = get_daily_status(self.organization, self.today)
        demo_ids = set(demo_employees.filter(is_active=True).values_list('pk', flat=True))
        demo_rows = [row for row in result['employees'] if row['id'] in demo_ids]
        self.assertEqual(len(demo_rows), 20)
        self.assertEqual(
            {
                key: sum(row['status'] in statuses for row in demo_rows)
                for key, statuses in (
                    ('present', {'present', 'late'}),
                    ('on_time', {'present'}),
                    ('late', {'late'}),
                    ('on_leave', {'on_leave'}),
                    ('absent', {'absent'}),
                )
            },
            {
                'present': 15,
                'on_time': 10,
                'late': 5,
                'on_leave': 2,
                'absent': 3,
            },
        )
        self.assertEqual(result['totals']['active'], 70)
        self.assertEqual(result['totals']['present'], 15)
        self.assertEqual(result['totals']['on_leave'], 2)
        self.assertEqual(result['totals']['absent'], 53)
        self.assertNotIn(
            Employee.objects.get(
                organization=self.organization,
                employee_id=f'{EMPLOYEE_PREFIX}021',
            ).pk,
            {row['id'] for row in result['employees']},
        )

        divine = Employee.objects.get(
            organization=self.organization,
            employee_id=f'{EMPLOYEE_PREFIX}015',
        )
        divine_statuses = [
            next(
                row['status']
                for row in get_daily_status(self.organization, day)['employees']
                if row['id'] == divine.pk
            )
            for day in last_30_workdays(self.today)
        ]
        self.assertEqual(divine_statuses.count('absent'), 3)
        self.assertEqual(divine_statuses.count('late'), 2)

        demo_leave_requests = LeaveRequest.objects.filter(
            organization=self.organization,
            reason__startswith=MARKER,
            status='approved',
        )
        self.assertEqual(demo_leave_requests.count(), 3)
        self.assertEqual(
            AttendanceException.objects.filter(
                organization=self.organization,
                notes__contains=MARKER,
            ).count(),
            3,
        )
        self.assertEqual(
            demo_leave_requests.filter(leave_type=self.annual_leave).count(),
            2,
        )
        self.assertEqual(
            demo_leave_requests.filter(leave_type=self.sick_leave).count(),
            1,
        )
        self.assertEqual(
            OrganizationMembership.objects.filter(
                organization=self.organization,
                role='manager',
                is_active=True,
            ).count(),
            1,
        )
        self.assertEqual(
            OrganizationMembership.objects.filter(
                organization=self.organization,
                role='hr_admin',
                is_active=True,
            ).count(),
            1,
        )
        self._assert_legacy_employees_unchanged()
        self.assertTrue(Employee.objects.filter(pk=self.other_employee.pk).exists())
        self.assertTrue(self.other_employee.is_active)

    def test_running_twice_does_not_duplicate_demo_records(self):
        self._run_command()
        before = (
            Employee.objects.filter(
                organization=self.organization,
                employee_id__startswith=EMPLOYEE_PREFIX,
            ).count(),
            AttendanceRecord.objects.filter(
                organization=self.organization,
                employee__employee_id__startswith=EMPLOYEE_PREFIX,
            ).count(),
            LeaveRequest.objects.filter(
                organization=self.organization,
                reason__startswith=MARKER,
            ).count(),
            AttendanceException.objects.filter(
                organization=self.organization,
                notes__contains=MARKER,
            ).count(),
        )

        self._run_command()

        after = (
            Employee.objects.filter(
                organization=self.organization,
                employee_id__startswith=EMPLOYEE_PREFIX,
            ).count(),
            AttendanceRecord.objects.filter(
                organization=self.organization,
                employee__employee_id__startswith=EMPLOYEE_PREFIX,
            ).count(),
            LeaveRequest.objects.filter(
                organization=self.organization,
                reason__startswith=MARKER,
            ).count(),
            AttendanceException.objects.filter(
                organization=self.organization,
                notes__contains=MARKER,
            ).count(),
        )
        self.assertEqual(after, before)

    def test_reset_removes_only_marked_northstar_demo_records(self):
        self._run_command()

        self._run_command('--reset')

        self.assertFalse(Employee.objects.filter(
            organization=self.organization,
            employee_id__startswith=EMPLOYEE_PREFIX,
        ).exists())
        self.assertFalse(AttendanceRecord.objects.filter(
            organization=self.organization,
            employee__employee_id__startswith=EMPLOYEE_PREFIX,
        ).exists())
        self.assertFalse(LeaveRequest.objects.filter(
            organization=self.organization,
            reason__startswith=MARKER,
        ).exists())
        self.assertFalse(AttendanceException.objects.filter(
            organization=self.organization,
            notes__contains=MARKER,
        ).exists())
        self._assert_legacy_employees_unchanged()
        self.assertTrue(Employee.objects.filter(pk=self.other_employee.pk).exists())

    def test_refuses_when_debug_is_disabled_or_company_is_missing(self):
        with override_settings(DEBUG=False):
            with self.assertRaises(CommandError):
                self._run_command()

        self.organization.name = 'Renamed Company'
        self.organization.save(update_fields=['name'])
        with self.assertRaises(CommandError):
            self._run_command()
