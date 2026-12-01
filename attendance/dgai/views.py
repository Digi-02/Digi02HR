"""Digi AI message endpoint.

POST /dgai/message/

The assistant has no tools and no access to company data. Only the static
system prompt plus the conversation supplied in the request is sent to the
provider.
"""

import json

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import render

from attendance.organization import get_active_organization
from attendance.views import write_audit_log

from .access import ALLOWED_ROLES, is_configured, is_enabled, user_can_use_dgai
from .limits import check_and_consume
from .prompts import SYSTEM_PROMPT
from .providers import (
    PROVIDER_ERROR_MESSAGE,
    ProviderError,
    get_provider,
    redact_secret,
)

MAX_MESSAGE_CHARS = 1000
MAX_HISTORY_ITEMS = 10
MAX_HISTORY_CONTENT_CHARS = 2000
AUDIT_ACTION = "dgai.message_received"

FORBIDDEN_MESSAGE = "You do not have access to Digi AI."
UNAVAILABLE_MESSAGE = "Digi AI is not available."
INVALID_MESSAGE = "That message could not be sent. Check it and try again."
LIMIT_MESSAGE = "You have reached today's Digi AI limit. Please try again tomorrow."
METHOD_MESSAGE = "Method not allowed."


def _error(message, status):
    return JsonResponse({"error": message}, status=status)


def _configured():
    """The feature is available only when switched on and fully configured."""
    return is_enabled() and is_configured()


def _audit(request, organization, outcome, *, message_chars, history_count):
    """Audit only counts and the model; never message or reply text."""
    write_audit_log(
        request,
        organization=organization,
        area="security",
        action=AUDIT_ACTION,
        summary="Digi AI message request received.",
        metadata={
            "outcome": outcome,
            "message_chars": message_chars,
            "history_count": history_count,
            "model": (getattr(settings, "DGAI_MODEL", "") or "").strip(),
        },
    )


def _invalid_metadata(payload):
    message_chars = 0
    history_count = 0
    if isinstance(payload, dict):
        message = payload.get("message")
        history = payload.get("history")
        if isinstance(message, str):
            message_chars = len(message)
        if isinstance(history, list):
            history_count = min(len(history), MAX_HISTORY_ITEMS)
    return message_chars, history_count


def _parse_message(payload):
    """Validate the request body. Raises ValueError on anything unexpected."""
    if not isinstance(payload, dict):
        raise ValueError("Body must be a JSON object.")

    message = payload.get("message")
    if not isinstance(message, str):
        raise ValueError("Message must be text.")
    if len(message) > MAX_MESSAGE_CHARS:
        raise ValueError("Message is too long.")
    message = message.strip()
    if not message:
        raise ValueError("Message is empty.")

    history = payload.get("history")
    if history is None:
        history = []
    if not isinstance(history, list):
        raise ValueError("History must be a list.")

    cleaned = []
    for item in history:
        if not isinstance(item, dict):
            raise ValueError("History items must be objects.")
        if set(item) - {"role", "content"}:
            raise ValueError("Unsupported history fields.")
        role = item.get("role")
        content = item.get("content")
        if role not in {"user", "assistant"}:
            raise ValueError("Unsupported history role.")
        if not isinstance(content, str):
            raise ValueError("History content must be text.")
        if len(content) > MAX_HISTORY_CONTENT_CHARS:
            raise ValueError("History content is too long.")
        cleaned.append({"role": role, "content": content})

    return message, cleaned[-MAX_HISTORY_ITEMS:]


@login_required
def dgai_message(request):
    if request.method != "POST":
        return _error(METHOD_MESSAGE, 405)

    organization = get_active_organization(request)
    if organization is None:
        return _error(FORBIDDEN_MESSAGE, 403)

    has_allowed_role = organization.memberships.filter(
        user=request.user,
        is_active=True,
        role__in=ALLOWED_ROLES,
    ).exists()
    if not has_allowed_role:
        return _error(FORBIDDEN_MESSAGE, 403)

    if not _configured():
        return _error(UNAVAILABLE_MESSAGE, 404)

    payload = None
    try:
        payload = json.loads(request.body.decode("utf-8"))
        message, history = _parse_message(payload)
    except (UnicodeDecodeError, ValueError):
        message_chars, history_count = _invalid_metadata(payload)
        _audit(
            request,
            organization,
            "invalid",
            message_chars=message_chars,
            history_count=history_count,
        )
        return _error(INVALID_MESSAGE, 400)

    message_chars = len(message)
    history_count = len(history)

    if not check_and_consume(organization, request.user):
        _audit(
            request,
            organization,
            "limit_reached",
            message_chars=message_chars,
            history_count=history_count,
        )
        return _error(LIMIT_MESSAGE, 429)

    conversation = history + [{"role": "user", "content": message}]
    try:
        reply = get_provider().send(conversation, SYSTEM_PROMPT)
    except ProviderError:
        _audit(
            request,
            organization,
            "provider_error",
            message_chars=message_chars,
            history_count=history_count,
        )
        return _error(PROVIDER_ERROR_MESSAGE, 502)

    _audit(
        request,
        organization,
        "success",
        message_chars=message_chars,
        history_count=history_count,
    )
    return JsonResponse({"reply": redact_secret(reply)})


@login_required
def dgai_page(request):
    """Render the Digi AI chat page for owners and HR admins only.

    A missing organisation, a disallowed role, or a disabled/unconfigured
    feature all render as 404 so the page does not advertise its existence.
    """
    organization = get_active_organization(request)
    if not user_can_use_dgai(request.user, organization):
        raise Http404("Digi AI is not available.")
    return render(request, "attendance/dgai.html", {"organization": organization})
