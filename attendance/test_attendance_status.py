from datetime import datetime, time
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .attendance_status import get_daily_status
from .models import (
    AttendanceException,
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


class DailyAttendanceStatusTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name='Northstar Foods Ltd',
            slug='northstar-foods-ltd',
            setup_completed=True,
            timezone='Africa/Lagos',
        )
        self.day = organization_today(self.organization)
        self.category = Category.objects.create(
            organization=self.organization,
            name='Staff',
            code='STAFF',
            icon='bi-person',
            color='primary',
        )
        self.department = Department.objects.create(
            organization=self.organization,
            name='Operations',
            code='OPS',
        )
        AttendanceSettings.objects.create(
            organization=self.organization,
            workday_start=time(8, 0),
            late_threshold=time(8, 30),
        )
        self.employees = {}

        on_time_names = [
            'Amaka Nwankwo',
            'Bola Danjuma',
            'Chika Obi',
            'Dayo Adebayo',
            'Efe Okoro',
            'Femi Balogun',
            'Hauwa Musa',
            'Ifeoma Nnamdi',
            'Kelechi Ibe',
            'Lara Bassey',
        ]
        late_names = [
            'Chidi Okafor',
            'Aisha Bello',
            'Tunde Adeyemi',
            'Ngozi Eze',
            'Emeka Nwosu',
        ]
        leave_names = ['Sola Akin', 'Musa Bello']
        absent_names = ['Ada Uche', 'Bayo Ojo', 'Chinwe Nkem']

        for index, name in enumerate(
            on_time_names + late_names + leave_names + absent_names,
            start=1,
        ):
            employee = self._create_employee(name, index)
            self.employees[name] = employee

        for index, name in enumerate(on_time_names):
            self._create_check_in(self.employees[name], time(8, index * 2))
        late_times = [
            time(8, 30),
            time(8, 45),
            time(9, 5),
            time(9, 10),
            time(9, 30),
        ]
        for name, check_in_time in zip(late_names, late_times):
            self._create_check_in(self.employees[name], check_in_time)
        self._create_check_in(self.employees['Chidi Okafor'], time(8, 5))

        annual_leave = LeaveType.objects.create(
            organization=self.organization,
            name='Annual Leave',
            code='annual_leave',
            annual_entitlement_days=20,
        )
        sick_leave = LeaveType.objects.create(
            organization=self.organization,
            name='Sick Leave',
            code='sick_leave',
            annual_entitlement_days=10,
        )
        for employee_name, leave_type, reason, exception_type in (
            ('Sola Akin', annual_leave, 'Family event', 'leave'),
            ('Musa Bello', sick_leave, 'Feeling unwell', 'sick'),
        ):
            employee = self.employees[employee_name]
            LeaveRequest.objects.create(
                organization=self.organization,
                employee=employee,
                leave_type=leave_type,
                start_date=self.day,
                end_date=self.day,
                reason=reason,
                status='approved',
            )
            AttendanceException.objects.create(
                organization=self.organization,
                employee=employee,
                exception_type=exception_type,
                start_date=self.day,
                end_date=self.day,
                notes=f'{leave_type.name} approved through leave management.',
            )

        AttendanceException.objects.create(
            organization=self.organization,
            employee=self.employees['Ada Uche'],
            exception_type='training',
            start_date=self.day,
            end_date=self.day,
            notes='Non-leave exception is counted as absent.',
        )

        self.inactive_employee = self._create_employee('Inactive Demo', 21, active=False)
        self._create_check_in(self.inactive_employee, time(9, 0))

        self.user = User.objects.create_user(
            username='northstar-owner',
            password='test-password',
            first_name='Northstar',
        )
        OrganizationMembership.objects.create(
            user=self.user,
            organization=self.organization,
            role='owner',
            is_active=True,
        )
        self.client.force_login(self.user)

    def _create_employee(self, full_name, index, active=True):
        first_name, last_name = full_name.rsplit(' ', 1)
        return Employee.objects.create(
            organization=self.organization,
            employee_id=f'NSF-DEMO-{index:03d}',
            category=self.category,
            department=self.department,
            first_name=first_name,
            last_name=last_name,
            email=f'northstar{index}@example.com',
            phone=f'0800-000-{index:04d}',
            gender='FEMALE',
            hire_date=self.day,
            is_active=active,
        )

    def _create_check_in(self, employee, check_in_time):
        check_in = datetime.combine(
            self.day,
            check_in_time,
            tzinfo=ZoneInfo(self.organization.timezone),
        )
        return AttendanceRecord.objects.create(
            organization=self.organization,
            employee=employee,
            check_in_time=check_in,
        )

    def test_returns_northstar_status_totals_and_details(self):
        result = get_daily_status(self.organization, self.day)
        totals = result['totals']
        employees_by_name = {row['name']: row for row in result['employees']}

        self.assertEqual(totals, {
            'active': 20,
            'present': 15,
            'on_time': 10,
            'late': 5,
            'on_leave': 2,
            'absent': 3,
        })
        self.assertEqual(len(result['employees']), 20)
        self.assertEqual(
            {name for name, row in employees_by_name.items() if row['status'] == 'late'},
            {'Chidi Okafor', 'Aisha Bello', 'Tunde Adeyemi', 'Ngozi Eze', 'Emeka Nwosu'},
        )
        self.assertEqual(
            [employees_by_name[name]['minutes_late'] for name in (
                'Chidi Okafor', 'Aisha Bello', 'Tunde Adeyemi', 'Ngozi Eze', 'Emeka Nwosu',
            )],
            [30, 45, 65, 70, 90],
        )
        self.assertEqual(employees_by_name['Sola Akin']['status'], 'on_leave')
        self.assertEqual(employees_by_name['Sola Akin']['leave_type'], 'Annual Leave')
        self.assertEqual(employees_by_name['Sola Akin']['reason'], 'Family event')
        self.assertEqual(employees_by_name['Musa Bello']['leave_type'], 'Sick Leave')
        self.assertEqual(employees_by_name['Ada Uche']['status'], 'absent')
        self.assertNotIn('Inactive Demo', employees_by_name)

    def test_inactive_employees_are_opt_in_and_do_not_change_active_totals(self):
        default_result = get_daily_status(self.organization, self.day)
        inclusive_result = get_daily_status(
            self.organization,
            self.day,
            include_inactive=True,
        )

        self.assertNotIn(
            self.inactive_employee.pk,
            {row['id'] for row in default_result['employees']},
        )
        self.assertIn(
            self.inactive_employee.pk,
            {row['id'] for row in inclusive_result['employees']},
        )
        self.assertEqual(inclusive_result['totals'], default_result['totals'])
        self.assertEqual(
            next(
                row['status']
                for row in inclusive_result['employees']
                if row['id'] == self.inactive_employee.pk
            ),
            'late',
        )

    def test_statuses_are_tenant_isolated(self):
        other_organization = Organization.objects.create(
            name='Other Demo Company',
            slug='other-demo-company',
            timezone='Africa/Lagos',
        )
        other_category = Category.objects.create(
            organization=other_organization,
            name='Staff',
            code='STAFF',
            icon='bi-person',
            color='primary',
        )
        other_employee = Employee.objects.create(
            organization=other_organization,
            employee_id='OTHER-001',
            category=other_category,
            first_name='Other',
            last_name='Employee',
            email='other@example.com',
            phone='0800-111-0001',
            gender='MALE',
            is_active=True,
        )
        other_check_in = datetime.combine(
            self.day,
            time(8, 0),
            tzinfo=ZoneInfo(other_organization.timezone),
        )
        AttendanceRecord.objects.create(
            organization=other_organization,
            employee=other_employee,
            check_in_time=other_check_in,
        )

        result = get_daily_status(self.organization, self.day)

        self.assertNotIn(
            other_employee.pk,
            {row['id'] for row in result['employees']},
        )
        self.assertEqual(result['totals']['active'], 20)

    def test_service_performs_no_database_writes(self):
        with CaptureQueriesContext(connection) as captured:
            get_daily_status(self.organization, self.day)

        write_queries = [
            query['sql']
            for query in captured.captured_queries
            if query['sql'].lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE', 'REPLACE'))
        ]
        self.assertEqual(write_queries, [])

    def test_missing_settings_use_defaults_without_creating_a_row(self):
        organization = Organization.objects.create(
            name='Northstar Settings Test',
            slug='northstar-settings-test',
            timezone='Africa/Lagos',
        )
        category = Category.objects.create(
            organization=organization,
            name='Staff',
            code='STAFF',
            icon='bi-person',
            color='primary',
        )
        employee = Employee.objects.create(
            organization=organization,
            employee_id='NSF-DEMO-DEFAULT',
            category=category,
            first_name='Default',
            last_name='Settings',
            email='default-settings@example.com',
            phone='0800-000-0999',
            gender='MALE',
            is_active=True,
        )
        check_in = datetime.combine(
            self.day,
            time(8, 29),
            tzinfo=ZoneInfo(organization.timezone),
        )
        AttendanceRecord.objects.create(
            organization=organization,
            employee=employee,
            check_in_time=check_in,
        )

        with CaptureQueriesContext(connection) as captured:
            result = get_daily_status(organization, self.day)

        self.assertEqual(result['employees'][0]['status'], 'present')
        self.assertEqual(
            AttendanceSettings.objects.filter(organization=organization).count(),
            0,
        )
        self.assertFalse(any(
            query['sql'].lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE', 'REPLACE'))
            for query in captured.captured_queries
        ))

    def test_dashboard_and_category_numbers_match_the_service(self):
        result = get_daily_status(self.organization, self.day)
        totals = result['totals']

        dashboard = self.client.get(reverse('dashboard'))
        self.assertEqual(dashboard.status_code, 200)
        self.assertEqual(dashboard.context['total_employees'], totals['active'])
        self.assertEqual(dashboard.context['present_count'], totals['present'])
        self.assertEqual(dashboard.context['late_count'], totals['late'])
        self.assertEqual(dashboard.context['absent_count'], totals['absent'])
        self.assertEqual(dashboard.context['approved_exception_count'], totals['on_leave'])

        category_dashboard = self.client.get(
            reverse('category_dashboard', kwargs={'code': 'STAFF'}),
        )
        self.assertEqual(category_dashboard.status_code, 200)
        self.assertEqual(category_dashboard.context['total_employees'], totals['active'])
        self.assertEqual(category_dashboard.context['present_count'], totals['present'])
        self.assertEqual(category_dashboard.context['late_count'], totals['late'])
        self.assertEqual(category_dashboard.context['absent_count'], totals['absent'])
