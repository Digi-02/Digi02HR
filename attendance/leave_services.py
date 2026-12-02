"""Shared leave-decision operations used by HR screens and Digi AI tools."""

from django.db import transaction
from django.utils import timezone

from .models import (
    AttendanceException,
    AttendanceExceptionType,
    LeaveRequest,
)


class LeaveDecisionError(Exception):
    """A leave request cannot be decided in its current state."""


def sync_leave_attendance_exception(leave_request):
    """Keep approved leave visible in attendance exception reports."""
    exception_code = {
        "annual_leave": "leave",
        "unpaid_leave": "leave",
        "sick_leave": "sick",
    }.get(leave_request.leave_type.code, leave_request.leave_type.code)

    exception_type, _created = AttendanceExceptionType.objects.get_or_create(
        organization=leave_request.organization,
        code=exception_code,
        defaults={
            "name": leave_request.leave_type.name,
            "description": "Approved leave from leave management.",
            "color": leave_request.leave_type.color,
            "is_active": True,
        },
    )
    note_parts = [
        f"{leave_request.leave_type.name} approved via leave management."
    ]
    if leave_request.reason:
        note_parts.append(f"Reason: {leave_request.reason}")
    if leave_request.review_note:
        note_parts.append(f"Review note: {leave_request.review_note}")

    AttendanceException.objects.get_or_create(
        organization=leave_request.organization,
        employee=leave_request.employee,
        exception_type=exception_type.code,
        start_date=leave_request.start_date,
        end_date=leave_request.end_date,
        defaults={"notes": " ".join(note_parts)},
    )


def decide_leave_request(*, request, organization, leave_request_id, decision, review_note=""):
    """Approve or reject one currently pending request, with its normal audit."""
    if decision not in {"approved", "rejected"}:
        raise ValueError("Unsupported leave decision.")

    with transaction.atomic():
        leave_request = (
            LeaveRequest.objects.select_for_update()
            .select_related("employee", "leave_type")
            .filter(organization=organization, pk=leave_request_id)
            .first()
        )
        if leave_request is None or leave_request.status != "pending":
            raise LeaveDecisionError("Only a pending leave request can be decided.")

        leave_request.status = decision
        leave_request.reviewed_by = request.user
        leave_request.reviewed_at = timezone.now()
        leave_request.review_note = review_note
        leave_request.save()

        if decision == "approved":
            sync_leave_attendance_exception(leave_request)

        from .views import write_audit_log

        action = "leave_hr_approved" if decision == "approved" else "leave_hr_rejected"
        verb = "approved" if decision == "approved" else "rejected"
        write_audit_log(
            request,
            organization=organization,
            area="leave",
            action=action,
            target=leave_request,
            summary=f"HR {verb} leave for {leave_request.employee.full_name}.",
            metadata={"employee_id": leave_request.employee.employee_id},
        )

    return leave_request
