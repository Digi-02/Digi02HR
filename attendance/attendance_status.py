from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from .models import (
    AttendanceRecord,
    AttendanceSettings,
    Employee,
    LeaveRequest,
    is_attendance_check_in_late,
    organization_date_range_filter,
    organization_timezone_name,
)


def get_daily_status(organization, target_date, *, include_inactive=False):
    """Return read-only daily statuses, optionally including inactive employees."""
    if isinstance(target_date, datetime) or not isinstance(target_date, date):
        raise TypeError('target_date must be a date')

    employees_query = Employee.objects.filter(organization=organization)
    if not include_inactive:
        employees_query = employees_query.filter(is_active=True)
    employees = list(employees_query.select_related('department').order_by('pk'))
    if not employees:
        return {
            'employees': [],
            'totals': {
                'active': 0,
                'present': 0,
                'on_time': 0,
                'late': 0,
                'on_leave': 0,
                'absent': 0,
            },
        }

    employee_ids = [employee.pk for employee in employees]
    active_employee_ids = {
        employee.pk for employee in employees if employee.is_active
    }
    settings_obj = AttendanceSettings.objects.filter(
        organization=organization,
    ).only('workday_start', 'late_threshold').first()
    if settings_obj is None:
        settings_obj = AttendanceSettings()
    workday_start = settings_obj.workday_start
    late_threshold = settings_obj.late_threshold

    latest_records = {}
    records_query = AttendanceRecord.objects.filter(
        organization=organization,
        employee_id__in=employee_ids,
        **organization_date_range_filter('check_in_time', target_date, organization),
    )
    if not include_inactive:
        records_query = records_query.filter(employee__is_active=True)
    records = records_query.order_by('employee_id', '-check_in_time', '-pk')
    for record in records:
        latest_records.setdefault(record.employee_id, record)

    approved_leaves = {}
    leave_requests = LeaveRequest.objects.filter(
        organization=organization,
        employee_id__in=employee_ids,
        status='approved',
        start_date__lte=target_date,
        end_date__gte=target_date,
    ).select_related('leave_type').order_by('employee_id', '-created_at', '-pk')
    for leave_request in leave_requests:
        approved_leaves.setdefault(leave_request.employee_id, leave_request)

    company_tz = ZoneInfo(organization_timezone_name(organization))
    rows = []
    for employee in employees:
        record = latest_records.get(employee.pk)
        leave_request = approved_leaves.get(employee.pk)
        check_in_time = None
        minutes_late = None

        if record:
            check_in_time = record.check_in_time.astimezone(company_tz)
            is_late = is_attendance_check_in_late(
                record.check_in_time,
                organization,
                late_threshold,
            )
            status = 'late' if is_late else 'present'
            minutes_late = 0
            if is_late:
                workday_start_at = datetime.combine(
                    check_in_time.date(),
                    workday_start,
                    tzinfo=company_tz,
                )
                minutes_late = max(
                    int((check_in_time - workday_start_at).total_seconds() // 60),
                    0,
                )
        elif leave_request:
            status = 'on_leave'
        else:
            status = 'absent'

        rows.append({
            'id': employee.pk,
            'name': employee.full_name,
            'department': employee.department.name if employee.department_id else None,
            'status': status,
            'check_in_time': check_in_time,
            'minutes_late': minutes_late,
            'leave_type': leave_request.leave_type.name if status == 'on_leave' else None,
            'reason': leave_request.reason if status == 'on_leave' else None,
        })

    active_rows = [row for row in rows if row['id'] in active_employee_ids]
    totals = {
        'active': len(active_rows),
        'present': sum(row['status'] in ('present', 'late') for row in active_rows),
        'on_time': sum(row['status'] == 'present' for row in active_rows),
        'late': sum(row['status'] == 'late' for row in active_rows),
        'on_leave': sum(row['status'] == 'on_leave' for row in active_rows),
        'absent': sum(row['status'] == 'absent' for row in active_rows),
    }
    return {'employees': rows, 'totals': totals}
