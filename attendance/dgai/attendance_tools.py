"""Read-only attendance tools available to Digi AI."""

from attendance.attendance_status import get_daily_status, get_company_working_dates
from attendance.models import Employee, organization_today

from .registry import READ, Tool, ToolResult, register_tool

MAX_LIST_ROWS = 50
MAX_HISTORY_DAYS = 90
ALLOWED_ROLES = ("owner", "hr_admin")


def _today_status(context):
    organization = context["organization"]
    target_date = organization_today(organization)
    return target_date, get_daily_status(organization, target_date)


def _filtered_rows(context, status):
    _target_date, result = _today_status(context)
    return [
        row for row in result["employees"]
        if row["status"] == status
    ]


def _limited_result(rows):
    limited_rows = rows[:MAX_LIST_ROWS]
    return {
        "employees": limited_rows,
        "total": len(rows),
        "truncated": len(rows) > MAX_LIST_ROWS,
    }, len(limited_rows)


def _attendance_summary_today(_context, _arguments):
    target_date, result = _today_status(_context)
    totals = result["totals"]
    return ToolResult(
        {
            "date": target_date.isoformat(),
            "day_type": result["day_type"],
            "active": totals["active"],
            "present": totals["present"],
            "late": totals["late"],
            "absent": totals["absent"],
            "on_leave": totals["on_leave"],
        },
        1,
    )


def _list_late_today(context, _arguments):
    rows = _filtered_rows(context, "late")
    data, row_count = _limited_result([
        {
            "name": row["name"],
            "department": row["department"],
            "check_in_time": row["check_in_time"].strftime("%H:%M"),
            "minutes_late": row["minutes_late"],
        }
        for row in rows
    ])
    return ToolResult(data, row_count)


def _list_absent_today(context, _arguments):
    rows = _filtered_rows(context, "absent")
    data, row_count = _limited_result([
        {"name": row["name"], "department": row["department"]}
        for row in rows
    ])
    return ToolResult(data, row_count)


def _list_on_leave_today(context, _arguments):
    rows = _filtered_rows(context, "on_leave")
    leave_rows = []
    for row in rows:
        leave_row = {
            "name": row["name"],
            "department": row["department"],
            "leave_type": row["leave_type"],
        }
        leave_type = (row["leave_type"] or "").casefold()
        if not any(term in leave_type for term in ("sick", "medical", "health")):
            leave_row["reason"] = row["reason"]
        leave_rows.append(leave_row)
    data, row_count = _limited_result(leave_rows)
    return ToolResult(data, row_count)


def _normalize_name(value):
    return " ".join(value.split()).casefold()


def _employee_attendance(context, arguments):
    organization = context["organization"]
    requested_name = _normalize_name(arguments["employee_name"])
    employees = list(
        Employee.objects.filter(organization=organization)
        .select_related("department")
        .only(
            "pk",
            "first_name",
            "middle_name",
            "last_name",
            "department__name",
        )
        .order_by("pk")
    )
    exact_matches = [
        employee for employee in employees
        if _normalize_name(employee.full_name) == requested_name
    ]
    matches = exact_matches or [
        employee for employee in employees
        if requested_name in _normalize_name(employee.full_name)
    ]

    if not matches:
        return ToolResult({"message": "no employee found"}, 0)
    if len(matches) > 1:
        return ToolResult(
            {
                "candidates": [
                    {
                        "name": employee.full_name,
                        "department": (
                            employee.department.name if employee.department_id else None
                        ),
                    }
                    for employee in matches[:MAX_LIST_ROWS]
                ],
                "total": len(matches),
                "truncated": len(matches) > MAX_LIST_ROWS,
            },
            min(len(matches), MAX_LIST_ROWS),
        )

    employee = matches[0]
    today = organization_today(organization)
    days = arguments.get("days", 30)
    target_dates = get_company_working_dates(
        organization,
        today,
        count=days,
        max_calendar_days=days * 8,
    )
    working_days_covered = 0
    history = {
        "absent": [],
        "late": [],
        "on_leave": [],
    }
    for target_date in target_dates:
        result = get_daily_status(
            organization,
            target_date,
            include_inactive=True,
        )
        if result["day_type"] != "working":
            continue
        working_days_covered += 1
        row = next(
            (item for item in result["employees"] if item["id"] == employee.pk),
            None,
        )
        if row is not None and row["status"] in history:
            history[row["status"]].append(target_date.isoformat())

    data = {
        "name": employee.full_name,
        "department": employee.department.name if employee.department_id else None,
        "working_days_covered": working_days_covered,
        "absent": {"count": len(history["absent"]), "dates": history["absent"]},
        "late": {"count": len(history["late"]), "dates": history["late"]},
        "on_leave": {
            "count": len(history["on_leave"]),
            "dates": history["on_leave"],
        },
    }
    return ToolResult(data, 1)


def _object_schema(properties, required=()):
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


register_tool(Tool(
    name="attendance_summary_today",
    description="Return today's active employee, present, late, absent, and on-leave counts and date.",
    arguments=_object_schema({}),
    risk=READ,
    allowed_roles=ALLOWED_ROLES,
    handler=_attendance_summary_today,
))
register_tool(Tool(
    name="list_late_today",
    description="List up to 50 active employees marked late today with department, check-in time, and minutes late.",
    arguments=_object_schema({}),
    risk=READ,
    allowed_roles=ALLOWED_ROLES,
    handler=_list_late_today,
))
register_tool(Tool(
    name="list_absent_today",
    description="List up to 50 active employees marked absent today with department.",
    arguments=_object_schema({}),
    risk=READ,
    allowed_roles=ALLOWED_ROLES,
    handler=_list_absent_today,
))
register_tool(Tool(
    name="list_on_leave_today",
    description=(
        "List up to 50 active employees on approved leave today with department "
        "and leave type. Omit reasons for sick leave because they may contain "
        "private medical information."
    ),
    arguments=_object_schema({}),
    risk=READ,
    allowed_roles=ALLOWED_ROLES,
    handler=_list_on_leave_today,
))
register_tool(Tool(
    name="employee_attendance",
    description=(
        "Return an employee's absence, lateness, and approved-leave counts and "
        "dates for up to 90 calendar days. Match within the current company, "
        "including inactive employees; return candidate names and departments "
        "when a name is ambiguous."
    ),
    arguments=_object_schema(
        {
            "employee_name": {
                "type": "string",
                "minLength": 1,
                "maxLength": 150,
            },
            "days": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_HISTORY_DAYS,
            },
        },
        required=("employee_name",),
    ),
    risk=READ,
    allowed_roles=ALLOWED_ROLES,
    handler=_employee_attendance,
))
