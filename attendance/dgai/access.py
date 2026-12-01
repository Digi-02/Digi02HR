"""Access rules for the Digi AI feature.

This module is the single source of truth for who can see the Digi AI page and
navigation link. It deliberately avoids importing the endpoint module so the
application shell can use it without pulling in the full views module.
"""

from django.conf import settings

from attendance.models import OrganizationMembership

from .providers import allowed_base_url

ALLOWED_ROLES = ("owner", "hr_admin")


def is_enabled():
    return bool(getattr(settings, "DGAI_ENABLED", False))


def is_configured():
    """The feature is available only when fully configured over HTTPS."""
    if not (getattr(settings, "DGAI_API_KEY", "") or "").strip():
        return False
    if not (getattr(settings, "DGAI_MODEL", "") or "").strip():
        return False
    if (getattr(settings, "DGAI_PROVIDER", "groq") or "groq").strip().lower() != "groq":
        return False
    return allowed_base_url(getattr(settings, "DGAI_BASE_URL", ""))


def user_has_dgai_role(user, organization):
    if not getattr(user, "is_authenticated", False) or organization is None:
        return False
    if not getattr(organization, "is_active", True):
        return False
    return OrganizationMembership.objects.filter(
        user=user,
        organization=organization,
        is_active=True,
        role__in=ALLOWED_ROLES,
    ).exists()


def user_can_use_dgai(user, organization):
    """True only when the feature is on, configured, and the role is allowed."""
    return is_enabled() and is_configured() and user_has_dgai_role(user, organization)
