"""Leave tools for Digi AI; request references never expose database IDs."""

import hashlib
import secrets

from django.core.cache import cache

from attendance.models import Employee, LeaveRequest
from attendance.views import build_leave_balances
from attendance.leave_services import LeaveDecisionError, decide_leave_request

from .registry import CONFIRM, READ, Tool, ToolResult, ToolValidationError, register_tool

MAX_LIST_ROWS = 50
LEAVE_REF_TTL_SECONDS = 10 * 60
LEAVE_REF_CACHE_PREFIX = "dgai:leave-request-ref:"
ALLOWED_ROLES = ("owner", "hr_admin")
REFRESH_SENSITIVE_TERMS = ("sick", "medical", "health")


def _reference_cache_key(reference):
    digest = hashlib.sha256(reference.encode("utf-8")).hexdigest()
    return f"{LEAVE_REF_CACHE_PREFIX}{digest}"


def _issue_reference(leave_request, context):
    reference = secrets.token_urlsafe(32)
    cache.set(
        _reference_cache_key(reference),
        {
            "request_id": leave_request.pk,
            "user_id": context["user"].pk,
            "organization_id": context["organization"].pk,
        },
        timeout=LEAVE_REF_TTL_SECONDS,
    )
    return reference


def _resolve_request(reference, context):
    if not isinstance(reference, str) or not reference or len(reference) > 128:
        raise ToolValidationError("Leave request reference is invalid.")
    record = cache.get(_reference_cache_key(reference))
    if not isinstance(record, dict):
        raise ToolValidationError("Leave request reference is invalid or expired.")
    if (
        record.get("user_id") != context["user"].pk
        or record.get("organization_id") != context["organization"].pk
    ):
        raise ToolValidationError("Leave request reference is out of scope.")
    request_id = record.get("request_id")
    if not isinstance(request_id, int) or isinstance(request_id, bool):
        raise ToolValidationError("Leave request reference is invalid.")

    leave_request = (
        LeaveRequest.objects.select_related("employee", "employee__department", "leave_type")
        .filter(
            pk=request_id,
            organization=context["organization"],
            status="pending",
        )
        .first()
    )
    if leave_request is None:
        raise ToolValidationError("Leave request is no longer pending.")
    return leave_request


def _sensitive_leave_type(leave_type_name):
    normalized = (leave_type_name or "").casefold()
    return any(term in normalized for term in REFRESH_SENSITIVE_TERMS)


def _leave_request_preview(leave_request, action, rejection_reason=None):
    preview = {
        "action": action,
        "employee": leave_request.employee.full_name,
        "leave_type": leave_request.leave_type.name,
        "start_date": leave_request.start_date.isoformat(),
        "end_date": leave_request.end_date.isoformat(),
        "days": leave_request.day_count,
    }
    if action == "Reject":
        preview["rejection_reason"] = rejection_reason
    return preview


def _list_pending_leave(context, _arguments):
    requests = list(
        LeaveRequest.objects.filter(
            organization=context["organization"],
            status="pending",
        )
        .select_related("employee", "leave_type")
        .order_by("-created_at", "-pk")
    )
    limited = requests[:MAX_LIST_ROWS]
    rows = []
    for leave_request in limited:
        reason = None
        if not _sensitive_leave_type(leave_request.leave_type.name):
            reason = leave_request.reason
        rows.append({
            "request_ref": _issue_reference(leave_request, context),
            "employee": leave_request.employee.full_name,
            "leave_type": leave_request.leave_type.name,
            "start_date": leave_request.start_date.isoformat(),
            "end_date": leave_request.end_date.isoformat(),
            "days": leave_request.day_count,
            "reason": reason,
        })
    return ToolResult(
        {
            "requests": rows,
            "total": len(requests),
            "truncated": len(requests) > MAX_LIST_ROWS,
        },
        len(rows),
    )


def _normalize_name(value):
    return " ".join(value.split()).casefold()


def _leave_balance(context, arguments):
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
        if requested_name and requested_name in _normalize_name(employee.full_name)
    ]

    if not matches:
        return ToolResult({"message": "no employee found"}, 0)
    if len(matches) > 1:
        limited = matches[:MAX_LIST_ROWS]
        return ToolResult(
            {
                "candidates": [
                    {
                        "employee": employee.full_name,
                        "department": (
                            employee.department.name if employee.department_id else None
                        ),
                    }
                    for employee in limited
                ],
                "total": len(matches),
                "truncated": len(matches) > MAX_LIST_ROWS,
            },
            len(limited),
        )

    employee = matches[0]
    balances = build_leave_balances(employee)
    return ToolResult(
        {
            "employee": employee.full_name,
            "balances": [
                {
                    "leave_type": row["leave_type"].name,
                    "remaining_days": row["remaining"],
                }
                for row in balances
            ],
        },
        len(balances),
    )


def _preview_approval(context, arguments):
    leave_request = _resolve_request(arguments["request_ref"], context)
    return _leave_request_preview(leave_request, "Approve")


def _preview_rejection(context, arguments):
    leave_request = _resolve_request(arguments["request_ref"], context)
    return _leave_request_preview(
        leave_request,
        "Reject",
        rejection_reason=arguments["reason"],
    )


def _decide_leave(context, arguments, decision):
    leave_request = _resolve_request(arguments["request_ref"], context)
    try:
        decided = decide_leave_request(
            request=context["request"],
            organization=context["organization"],
            leave_request_id=leave_request.pk,
            decision=decision,
            review_note=arguments.get("reason", ""),
        )
    except LeaveDecisionError as exc:
        raise ToolValidationError("Leave request is no longer pending.") from exc
    return ToolResult({"status": decided.status}, 1)


def _approve_leave(context, arguments):
    return _decide_leave(context, arguments, "approved")


def _reject_leave(context, arguments):
    return _decide_leave(context, arguments, "rejected")


def _object_schema(properties, required=()):
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


register_tool(Tool(
    name="list_pending_leave",
    description=(
        "List up to 50 pending leave requests in the active company, including "
        "employee, leave type, dates, days and non-medical reason. Sensitive "
        "reasons for sick, medical or health leave types are omitted."
    ),
    arguments=_object_schema({}),
    risk=READ,
    allowed_roles=ALLOWED_ROLES,
    handler=_list_pending_leave,
))
register_tool(Tool(
    name="leave_balance",
    description=(
        "Look up remaining days by leave type for an employee in the active "
        "company, or return matching names and departments when ambiguous."
    ),
    arguments=_object_schema(
        {
            "employee_name": {
                "type": "string",
                "minLength": 1,
                "maxLength": 150,
            },
        },
        required=("employee_name",),
    ),
    risk=READ,
    allowed_roles=ALLOWED_ROLES,
    handler=_leave_balance,
))
register_tool(Tool(
    name="approve_leave",
    description=(
        "Prepare approval of a pending leave request using its request_ref "
        "from list_pending_leave. Approval only happens after user confirmation."
    ),
    arguments=_object_schema(
        {
            "request_ref": {
                "type": "string",
                "minLength": 1,
                "maxLength": 128,
            },
        },
        required=("request_ref",),
    ),
    risk=CONFIRM,
    allowed_roles=ALLOWED_ROLES,
    handler=_approve_leave,
    preview_handler=_preview_approval,
))
register_tool(Tool(
    name="reject_leave",
    description=(
        "Prepare rejection of a pending leave request using its request_ref "
        "from list_pending_leave and a reason. Rejection only happens after "
        "user confirmation."
    ),
    arguments=_object_schema(
        {
            "request_ref": {
                "type": "string",
                "minLength": 1,
                "maxLength": 128,
            },
            "reason": {
                "type": "string",
                "minLength": 1,
                "maxLength": 1000,
            },
        },
        required=("request_ref", "reason"),
    ),
    risk=CONFIRM,
    allowed_roles=ALLOWED_ROLES,
    handler=_reject_leave,
    preview_handler=_preview_rejection,
))
