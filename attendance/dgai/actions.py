"""Short-lived, single-use cache records for actions awaiting confirmation."""

import hashlib
import hmac
import json
import secrets
from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone

from .registry import CONFIRM, ToolValidationError

PENDING_ACTION_TTL_SECONDS = 10 * 60


def _arguments_hash(arguments):
    encoded = json.dumps(
        arguments,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _cache_key(prefix, token):
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return f"dgai:action:{prefix}:{digest}"


def prepare_action(tool, context, arguments):
    if tool.risk != CONFIRM or not callable(tool.preview_handler):
        raise ToolValidationError("This tool cannot prepare an action.")
    preview = tool.preview_handler(context, arguments)
    if not isinstance(preview, dict):
        raise TypeError("A confirmation preview must be an object.")
    json.dumps(preview)

    token = secrets.token_urlsafe(32)
    expires_at = timezone.now() + timedelta(seconds=PENDING_ACTION_TTL_SECONDS)
    cache.set(
        _cache_key("pending", token),
        {
            "user_id": context["user"].pk,
            "organization_id": context["organization"].pk,
            "tool": tool.name,
            "arguments": arguments,
            "arguments_hash": _arguments_hash(arguments),
            "expires_at": expires_at.timestamp(),
        },
        timeout=PENDING_ACTION_TTL_SECONDS,
    )
    return {
        "token": token,
        "tool": tool.name,
        "preview": preview,
        "expires_at": expires_at.isoformat(),
    }


def consume_action(token, user, organization):
    if not isinstance(token, str) or not token or len(token) > 128:
        raise ToolValidationError("Confirmation token is invalid.")
    pending_key = _cache_key("pending", token)
    record = cache.get(pending_key)
    if not isinstance(record, dict):
        raise ToolValidationError("Confirmation token is invalid or expired.")

    if (
        record.get("user_id") != user.pk
        or record.get("organization_id") != organization.pk
    ):
        raise ToolValidationError("Confirmation token is not valid for this user.")
    if record.get("expires_at", 0) <= timezone.now().timestamp():
        cache.delete(pending_key)
        raise ToolValidationError("Confirmation token has expired.")

    arguments = record.get("arguments")
    stored_hash = record.get("arguments_hash")
    if (
        not isinstance(arguments, dict)
        or not isinstance(stored_hash, str)
        or not hmac.compare_digest(_arguments_hash(arguments), stored_hash)
    ):
        cache.delete(pending_key)
        raise ToolValidationError("Confirmation data is invalid.")

    claim_key = _cache_key("claimed", token)
    if not cache.add(
        claim_key,
        True,
        timeout=PENDING_ACTION_TTL_SECONDS,
    ):
        raise ToolValidationError("Confirmation token has already been used.")
    cache.delete(pending_key)
    return record


def discard_action(token):
    if not isinstance(token, str) or not token or len(token) > 128:
        raise ToolValidationError("Confirmation token is invalid.")
    pending_key = _cache_key("pending", token)
    record = cache.get(pending_key)
    if not isinstance(record, dict):
        raise ToolValidationError("Confirmation token is invalid or expired.")
    claim_key = _cache_key("claimed", token)
    if not cache.add(
        claim_key,
        True,
        timeout=PENDING_ACTION_TTL_SECONDS,
    ):
        raise ToolValidationError("Confirmation token has already been used.")
    cache.delete(pending_key)
    return record
