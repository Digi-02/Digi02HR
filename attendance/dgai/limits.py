"""Daily message limits for Digi AI.

This reuses the project's existing cache counter pattern (``cache.add`` /
``cache.incr``) instead of adding a database model or migration. Counters are
keyed by company, user and local date, and expire automatically.

Note: with the default local-memory cache, counters reset when the process
restarts. A shared cache backend makes them durable across processes.
"""

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

COUNTER_TIMEOUT_SECONDS = 24 * 60 * 60
DEFAULT_USER_LIMIT = 30
DEFAULT_COMPANY_LIMIT = 200


def _limit(name, default):
    raw = getattr(settings, name, default)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return max(value, 0)


def _today():
    return timezone.localdate().isoformat()


def _user_key(organization, user):
    return f"dgai:limit:user:{organization.pk}:{user.pk}:{_today()}"


def _company_key(organization):
    return f"dgai:limit:company:{organization.pk}:{_today()}"


def _increment(key):
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=COUNTER_TIMEOUT_SECONDS)


def check_and_consume(organization, user):
    """Reserve one message. Returns False when either daily limit is reached."""
    user_limit = _limit("DGAI_USER_DAILY_LIMIT", DEFAULT_USER_LIMIT)
    company_limit = _limit("DGAI_COMPANY_DAILY_LIMIT", DEFAULT_COMPANY_LIMIT)

    user_key = _user_key(organization, user)
    company_key = _company_key(organization)
    cache.add(user_key, 0, timeout=COUNTER_TIMEOUT_SECONDS)
    cache.add(company_key, 0, timeout=COUNTER_TIMEOUT_SECONDS)

    user_used = int(cache.get(user_key, 0) or 0)
    company_used = int(cache.get(company_key, 0) or 0)
    if user_used >= user_limit or company_used >= company_limit:
        return False

    _increment(user_key)
    _increment(company_key)
    return True
