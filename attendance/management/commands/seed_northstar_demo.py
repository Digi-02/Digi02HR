from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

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
    Payslip,
    organization_date_range_filter,
    organization_timezone_name,
    organization_today,
)


ORGANIZATION_NAME = 'Northstar Foods Ltd'
EMPLOYEE_PREFIX = 'NSF-DEMO-'
USER_PREFIX = 'nsf-demo-'
MARKER = '[NSF-DEMO]'
MANAGER_CODE = 'NSF-DEMO-001'
HR_ADMIN_CODE = 'NSF-DEMO-002'
DIVINE_CODE = 'NSF-DEMO-015'
PAST_LEAVE_CODE = 'NSF-DEMO-006'

DEMO_EMPLOYEES = [
    ('001', 'Chidi', 'Okafor', 'MALE', 'OPS', 'MANAGEMENT', 'Operations Manager', 'manager'),
    ('002', 'Aisha', 'Bello', 'FEMALE', 'HR', 'MANAGEMENT', 'HR Administrator', 'hr_admin'),
    ('003', 'Tunde', 'Adeyemi', 'MALE', 'SALES', 'STAFF', 'Sales Associate', None),
    ('004', 'Ngozi', 'Eze', 'FEMALE', 'ACCT', 'STAFF', 'Accounts Officer', None),
    ('005', 'Emeka', 'Nwosu', 'MALE', 'ENG', 'STAFF', 'Engineer', None),
    ('006', 'Amaka', 'Nwankwo', 'FEMALE', 'OPS', 'STAFF', 'Operations Officer', None),
    ('007', 'Bola', 'Danjuma', 'FEMALE', 'ADMIN', 'STAFF', 'Administrator', None),
    ('008', 'Chika', 'Obi', 'FEMALE', 'CS', 'STAFF', 'Customer Support Officer', None),
    ('009', 'Dayo', 'Adebayo', 'MALE', 'TECH', 'STAFF', 'IT Support Officer', None),
    ('010', 'Efe', 'Okoro', 'FEMALE', 'SALES', 'STAFF', 'Sales Associate', None),
    ('011', 'Femi', 'Balogun', 'MALE', 'ACCT', 'STAFF', 'Accounts Officer', None),
    ('012', 'Hauwa', 'Musa', 'FEMALE', 'HR', 'STAFF', 'HR Officer', None),
    ('013', 'Ifeoma', 'Nnamdi', 'FEMALE', 'ENG', 'STAFF', 'Engineer', None),
    ('014', 'Kelechi', 'Ibe', 'MALE', 'OPS', 'STAFF', 'Operations Officer', None),
    ('015', 'Divine', 'Ohien', 'FEMALE', 'ADMIN', 'STAFF', 'Administrative Officer', None),
    ('016', 'Sola', 'Akin', 'MALE', 'CS', 'STAFF', 'Customer Support Officer', None),
    ('017', 'Musa', 'Bello', 'MALE', 'TECH', 'STAFF', 'IT Support Officer', None),
    ('018', 'Ada', 'Uche', 'FEMALE', 'SALES', 'STAFF', 'Sales Associate', None),
    ('019', 'Bayo', 'Ojo', 'MALE', 'ACCT', 'STAFF', 'Accounts Officer', None),
    ('020', 'Chinwe', 'Nkem', 'FEMALE', 'HR', 'STAFF', 'HR Officer', None),
]

INACTIVE_EMPLOYEE = ('021', 'Tomi', 'Fashola', 'FEMALE', 'OPS', 'STAFF', 'Operations Assistant', None)
LATE_CODES = {f'NSF-DEMO-{number:03d}' for number in range(1, 6)}
ON_TIME_CODES = {f'NSF-DEMO-{number:03d}' for number in range(6, 16)}
TODAY_LEAVE_CODES = {'NSF-DEMO-016', 'NSF-DEMO-017'}
TODAY_ABSENT_CODES = {'NSF-DEMO-018', 'NSF-DEMO-019', 'NSF-DEMO-020'}


def last_30_workdays(end_date):
    """Return the latest 30 Monday-to-Friday dates, including end_date if a weekday."""
    days = []
    current = end_date
    while len(days) < 30:
        if current.weekday() < 5:
            days.append(current)
        current -= timedelta(days=1)
    return list(reversed(days))


class Command(BaseCommand):
    help = 'Seed fake attendance and leave data for Northstar Foods Ltd.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force',
            action='store_true',
            help='Allow the command to run when DEBUG is disabled.',
        )
        parser.add_argument(
            '--reset',
            action='store_true',
            help='Remove records associated with the NSF-DEMO employee prefix.',
        )

    def handle(self, *args, **options):
        if not settings.DEBUG and not options['force']:
            raise CommandError('This command requires DEBUG=True unless --force is supplied.')

        organization = self._get_organization()
        with transaction.atomic():
            if options['reset']:
                self._reset(organization)
                self.stdout.write(self.style.SUCCESS('Northstar demo records removed.'))
                return

            summary = self._seed(organization)

        self.stdout.write(self.style.SUCCESS(
            'Northstar demo ready: '
            f"{summary['active_employees']} active demo employees, "
            f"{summary['inactive_employees']} inactive demo employee, "
            f"{summary['attendance_records']} attendance records, "
            f"{summary['leave_requests']} approved demo leave requests."
        ))

    def _get_organization(self):
        organizations = list(
            Organization.objects.filter(name=ORGANIZATION_NAME).order_by('pk')
        )
        if len(organizations) != 1:
            raise CommandError(
                f'Expected exactly one company named {ORGANIZATION_NAME}; '
                f'found {len(organizations)}.'
            )
        return organizations[0]

    def _seed(self, organization):
        today = organization_today(organization)
        employees_by_code = {
            employee.employee_id: employee
            for employee in Employee.objects.filter(
                organization=organization,
                employee_id__startswith=EMPLOYEE_PREFIX,
            )
        }
        expected_codes = {
            f'{EMPLOYEE_PREFIX}{row[0]}' for row in DEMO_EMPLOYEES
        } | {f'{EMPLOYEE_PREFIX}{INACTIVE_EMPLOYEE[0]}'}
        unexpected_codes = set(employees_by_code) - expected_codes
        if unexpected_codes:
            raise CommandError(
                'Unexpected NSF-DEMO employee codes exist; no records were changed.'
            )

        categories = {
            category.code: category
            for category in Category.objects.filter(
                organization=organization,
                code__in=('STAFF', 'MANAGEMENT'),
            )
        }
        departments = {
            department.code: department
            for department in Department.objects.filter(
                organization=organization,
                code__in={row[4] for row in DEMO_EMPLOYEES} | {INACTIVE_EMPLOYEE[4]},
                is_active=True,
            )
        }
        leave_types = {
            leave_type.code: leave_type
            for leave_type in LeaveType.objects.filter(
                organization=organization,
                code__in=('annual_leave', 'sick_leave'),
                is_active=True,
            )
        }
        exception_codes = set(
            AttendanceExceptionType.objects.filter(
                organization=organization,
                code__in=('leave', 'sick'),
            ).values_list('code', flat=True)
        )
        if set(categories) != {'STAFF', 'MANAGEMENT'}:
            raise CommandError('Northstar must have STAFF and MANAGEMENT categories.')
        if len(departments) < 3:
            raise CommandError('Northstar must have at least three active demo departments.')
        if set(leave_types) != {'annual_leave', 'sick_leave'}:
            raise CommandError('Northstar must have active annual_leave and sick_leave types.')
        if exception_codes != {'leave', 'sick'}:
            raise CommandError('Northstar must have leave and sick attendance exception types.')

        settings_obj = AttendanceSettings.objects.filter(
            organization=organization,
        ).first() or AttendanceSettings()
        company_tz = ZoneInfo(organization_timezone_name(organization))
        workday_start = settings_obj.workday_start
        late_threshold = settings_obj.late_threshold
        start_today = datetime.combine(
            today,
            workday_start,
            tzinfo=company_tz,
        )
        threshold_today = datetime.combine(
            today,
            late_threshold,
            tzinfo=company_tz,
        )
        grace_minutes = int((threshold_today - start_today).total_seconds() // 60)
        if grace_minutes <= 0:
            raise CommandError(
                'The configured late threshold must be after workday start '
                'to seed on-time and late arrivals.'
            )

        user_records = {}
        for row in DEMO_EMPLOYEES:
            suffix, first_name, last_name, _, _, _, _, role = row
            if role:
                username = f'{USER_PREFIX}{role.replace("_", "-")}'
                user_records[suffix] = self._get_or_create_demo_user(
                    organization,
                    username,
                    f'{username}@example.com',
                    first_name,
                    last_name,
                    role,
                )

        manager = None
        for row in DEMO_EMPLOYEES:
            suffix, first_name, last_name, gender, department_code, category_code, position, role = row
            code = f'{EMPLOYEE_PREFIX}{suffix}'
            employee = self._get_or_create_employee(
                organization=organization,
                code=code,
                first_name=first_name,
                last_name=last_name,
                gender=gender,
                department=departments[department_code],
                category=categories[category_code],
                position=position,
                user=user_records.get(suffix),
                line_manager=manager if code != MANAGER_CODE else None,
                is_active=True,
                today=today,
            )
            employees_by_code[code] = employee
            if code == MANAGER_CODE:
                manager = employee

        inactive_suffix, first_name, last_name, gender, department_code, category_code, position, _ = INACTIVE_EMPLOYEE
        inactive_code = f'{EMPLOYEE_PREFIX}{inactive_suffix}'
        inactive_employee = self._get_or_create_employee(
            organization=organization,
            code=inactive_code,
            first_name=first_name,
            last_name=last_name,
            gender=gender,
            department=departments[department_code],
            category=categories[category_code],
            position=position,
            user=None,
            line_manager=manager,
            is_active=False,
            today=today,
        )
        employees_by_code[inactive_code] = inactive_employee

        workdays = last_30_workdays(today)
        attendance_plan, leave_plan = self._build_plan(
            today,
            workdays,
            employees_by_code,
            leave_types,
            company_tz,
            workday_start,
            late_threshold,
            grace_minutes,
        )
        record_count = self._ensure_attendance_records(
            organization,
            attendance_plan,
            employees_by_code,
            workdays[0],
            today,
            company_tz,
        )
        self._ensure_leave_requests(
            organization,
            leave_plan,
            employees_by_code,
            user_records,
        )
        return {
            'active_employees': len(DEMO_EMPLOYEES),
            'inactive_employees': 1,
            'attendance_records': record_count,
            'leave_requests': len(leave_plan),
        }

    def _get_or_create_demo_user(self, organization, username, email, first_name, last_name, role):
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                'email': email,
                'first_name': first_name,
                'last_name': last_name,
                'is_active': True,
            },
        )
        if created:
            user.set_unusable_password()
            user.save(update_fields=['password'])
        elif (
            user.email != email
            or user.first_name != first_name
            or user.last_name != last_name
            or not user.is_active
            or user.is_staff
            or user.is_superuser
        ):
            raise CommandError(f'Existing demo account {username} does not match the seed data.')

        memberships = list(
            OrganizationMembership.objects.filter(user=user, organization=organization)
        )
        if len(memberships) > 1:
            raise CommandError(f'Duplicate organization memberships exist for {username}.')
        if memberships:
            membership = memberships[0]
            if membership.role != role or not membership.is_active:
                raise CommandError(f'Existing demo membership for {username} does not match the seed role.')
        elif not created:
            raise CommandError(
                f'Existing account {username} has no Northstar demo membership; no role was changed.'
            )
        else:
            OrganizationMembership.objects.create(
                user=user,
                organization=organization,
                role=role,
                is_active=True,
            )
        return user

    def _get_or_create_employee(
        self,
        organization,
        code,
        first_name,
        last_name,
        gender,
        department,
        category,
        position,
        user,
        line_manager,
        is_active,
        today,
    ):
        email = f'{code.lower()}@example.com'
        if Employee.objects.filter(organization=organization, email=email).exclude(
            employee_id=code
        ).exists():
            raise CommandError(f'A non-demo employee already uses {email}; no employee was changed.')

        employee, created = Employee.objects.get_or_create(
            organization=organization,
            employee_id=code,
            defaults={
                'category': category,
                'department': department,
                'first_name': first_name,
                'last_name': last_name,
                'email': email,
                'phone': f'0800-000-{int(code[-3:]):04d}',
                'gender': gender,
                'position': position,
                'hire_date': today - timedelta(days=365),
                'user': user,
                'line_manager': line_manager,
                'is_active': is_active,
            },
        )
        if not created:
            expected = {
                'category_id': category.pk,
                'department_id': department.pk,
                'first_name': first_name,
                'last_name': last_name,
                'email': email,
                'phone': f'0800-000-{int(code[-3:]):04d}',
                'gender': gender,
                'position': position,
                'is_active': is_active,
                'user_id': user.pk if user else None,
                'line_manager_id': line_manager.pk if line_manager else None,
            }
            if any(getattr(employee, field) != value for field, value in expected.items()):
                raise CommandError(
                    f'Existing demo employee {code} differs from the seed plan; '
                    'no existing employee was changed.'
                )
        return employee

    def _build_plan(
        self,
        today,
        workdays,
        employees_by_code,
        leave_types,
        company_tz,
        workday_start,
        late_threshold,
        grace_minutes,
    ):
        attendance_plan = {}
        leave_plan = []
        on_time_codes = sorted(ON_TIME_CODES)
        late_codes = sorted(LATE_CODES)
        today_by_code = {
            code: 'on_time' for code in on_time_codes
        }
        today_by_code.update({code: 'late' for code in late_codes})
        today_by_code.update({code: 'leave' for code in TODAY_LEAVE_CODES})
        today_by_code.update({code: 'absent' for code in TODAY_ABSENT_CODES})

        divine_absent_indexes = {4, 14, 24}
        divine_late_indexes = {8, 19}
        days_to_seed = sorted(set(workdays) | {today})
        day_indexes = {day: index for index, day in enumerate(workdays)}
        past_leave_date = next(day for day in reversed(workdays) if day < today)
        for day in days_to_seed:
            day_index = day_indexes.get(day, len(workdays))
            for employee_index, row in enumerate(DEMO_EMPLOYEES, start=1):
                code = f'{EMPLOYEE_PREFIX}{row[0]}'
                if day == today:
                    status = today_by_code[code]
                elif code == DIVINE_CODE:
                    status = (
                        'absent' if day_index in divine_absent_indexes
                        else 'late' if day_index in divine_late_indexes
                        else 'on_time'
                    )
                elif code == PAST_LEAVE_CODE and day == past_leave_date:
                    status = 'leave'
                elif (day_index + employee_index * 3) % 29 == 0:
                    status = 'absent'
                elif (day_index * 7 + employee_index * 11) % 23 == 0:
                    status = 'late'
                else:
                    status = 'on_time'

                if status == 'leave':
                    if day == today:
                        leave_type = (
                            leave_types['annual_leave']
                            if code == 'NSF-DEMO-016'
                            else leave_types['sick_leave']
                        )
                        reason = (
                            f'{MARKER} Family event.'
                            if code == 'NSF-DEMO-016'
                            else f'{MARKER} Feeling unwell.'
                        )
                        leave_plan.append((code, leave_type, day, reason))
                    continue
                if status == 'absent':
                    continue

                if status == 'late':
                    offset = 5 + ((employee_index + day_index) % 15)
                    if day == today:
                        offset = 5 + late_codes.index(code) * 5
                    check_in = datetime.combine(
                        day,
                        late_threshold,
                        tzinfo=company_tz,
                    ) + timedelta(minutes=offset)
                else:
                    on_time_index = (
                        on_time_codes.index(code) if day == today else employee_index
                    )
                    offset = min(
                        max((on_time_index + 1) * grace_minutes // 11, 0),
                        grace_minutes - 1,
                    )
                    if day != today:
                        offset = (employee_index * 3 + day_index * 5) % grace_minutes
                    check_in = datetime.combine(
                        day,
                        workday_start,
                        tzinfo=company_tz,
                    ) + timedelta(minutes=offset)
                attendance_plan[(employees_by_code[code].pk, day)] = check_in

        leave_plan.append((
            PAST_LEAVE_CODE,
            leave_types['annual_leave'],
            past_leave_date,
            f'{MARKER} Planned personal leave.',
        ))
        return attendance_plan, leave_plan

    def _ensure_attendance_records(
        self,
        organization,
        attendance_plan,
        employees_by_code,
        start_date,
        end_date,
        company_tz,
    ):
        start_filter = organization_date_range_filter(
            'check_in_time',
            start_date,
            organization,
        )
        end_filter = organization_date_range_filter(
            'check_in_time',
            end_date,
            organization,
        )
        demo_employee_ids = [employee.pk for employee in employees_by_code.values()]
        existing_records = AttendanceRecord.objects.filter(
            organization=organization,
            employee_id__in=demo_employee_ids,
            check_in_time__gte=start_filter['check_in_time__gte'],
            check_in_time__lt=end_filter['check_in_time__lt'],
        ).order_by('employee_id', 'check_in_time', 'pk')
        existing_by_day = {}
        for record in existing_records:
            local_day = record.check_in_time.astimezone(company_tz).date()
            key = (record.employee_id, local_day)
            existing_by_day.setdefault(key, []).append(record)

        for key, records in existing_by_day.items():
            expected_check_in = attendance_plan.get(key)
            if (
                expected_check_in is None
                or len(records) != 1
                or records[0].check_in_time != expected_check_in
            ):
                raise CommandError(
                    'Conflicting attendance exists for an NSF-DEMO employee; '
                    'no records were changed.'
                )

        to_create = []
        for key, check_in in attendance_plan.items():
            if key in existing_by_day:
                continue
            employee_id, day = key
            check_out = None if day == end_date else check_in + timedelta(hours=8)
            to_create.append(AttendanceRecord(
                organization=organization,
                employee_id=employee_id,
                check_in_time=check_in,
                check_out_time=check_out,
            ))
        AttendanceRecord.objects.bulk_create(to_create, batch_size=200)
        return len(to_create)

    def _ensure_leave_requests(self, organization, leave_plan, employees_by_code, user_records):
        from attendance.views import sync_leave_attendance_exception

        manager = user_records['001']
        reviewer = user_records['002']
        for code, leave_type, day, reason in leave_plan:
            employee = employees_by_code[code]
            existing = list(LeaveRequest.objects.filter(
                organization=organization,
                employee=employee,
                leave_type=leave_type,
                start_date=day,
                end_date=day,
                reason=reason,
            ))
            if len(existing) > 1:
                raise CommandError(f'Duplicate demo leave requests exist for {code}.')
            if existing:
                leave_request = existing[0]
                if leave_request.status != 'approved':
                    raise CommandError(f'Demo leave request for {code} is no longer approved.')
            else:
                conflicting = LeaveRequest.objects.filter(
                    organization=organization,
                    employee=employee,
                    start_date__lte=day,
                    end_date__gte=day,
                ).exclude(status__in=('cancelled', 'rejected'))
                if conflicting.exists():
                    raise CommandError(
                        f'An existing leave request conflicts with the demo leave for {code}.'
                    )
                now = timezone.now()
                leave_request = LeaveRequest.objects.create(
                    organization=organization,
                    employee=employee,
                    leave_type=leave_type,
                    start_date=day,
                    end_date=day,
                    reason=reason,
                    manager_approval_status='approved',
                    manager_reviewed_by=manager,
                    manager_reviewed_at=now,
                    manager_review_note=f'{MARKER} Demo manager approval.',
                    status='approved',
                    reviewed_by=reviewer,
                    reviewed_at=now,
                    review_note=f'{MARKER} Demo HR approval.',
                )
            sync_leave_attendance_exception(leave_request)

    def _reset(self, organization):
        employees = list(Employee.objects.filter(
            organization=organization,
            employee_id__startswith=EMPLOYEE_PREFIX,
        ))
        if not employees:
            self.stdout.write('No NSF-DEMO records were found.')
            return

        employee_ids = [employee.pk for employee in employees]
        demo_users = list(User.objects.filter(
            organization_memberships__organization=organization,
            username__startswith=USER_PREFIX,
        ).distinct())
        if LeaveRequest.objects.filter(
            organization=organization,
            employee_id__in=employee_ids,
        ).exclude(reason__startswith=MARKER).exists():
            raise CommandError('Reset refused: a demo employee has an unmarked leave request.')
        if AttendanceException.objects.filter(
            organization=organization,
            employee_id__in=employee_ids,
        ).exclude(notes__contains=MARKER).exists():
            raise CommandError('Reset refused: a demo employee has an unmarked exception.')
        if Payslip.objects.filter(employee_id__in=employee_ids).exists():
            raise CommandError('Reset refused: a demo employee has payroll records.')

        allowed_related_models = {
            AttendanceRecord,
            AttendanceException,
            LeaveRequest,
            Employee,
        }
        for relation in Employee._meta.related_objects:
            if relation.related_model in allowed_related_models:
                continue
            related = relation.related_model._default_manager.filter(
                **{f'{relation.field.name}__in': employee_ids}
            )
            if related.exists():
                raise CommandError(
                    'Reset refused: a demo employee has other associated records.'
                )

        AttendanceRecord.objects.filter(
            organization=organization,
            employee_id__in=employee_ids,
        ).delete()
        AttendanceException.objects.filter(
            organization=organization,
            employee_id__in=employee_ids,
            notes__contains=MARKER,
        ).delete()
        LeaveRequest.objects.filter(
            organization=organization,
            employee_id__in=employee_ids,
            reason__startswith=MARKER,
        ).delete()
        OrganizationMembership.objects.filter(
            organization=organization,
            user__username__startswith=USER_PREFIX,
        ).delete()
        Employee.objects.filter(pk__in=employee_ids).delete()

        for user in demo_users:
            if (
                not user.organization_memberships.exists()
                and not user.work_mailboxes.exists()
                and not user.is_staff
                and not user.is_superuser
            ):
                user.delete()
