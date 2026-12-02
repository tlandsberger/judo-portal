from __future__ import annotations

import re
from typing import Any

from django.conf import settings
from django.http import HttpRequest

from portal.accounts.permissions import can_manage_users


def version_url(version: str) -> str:
    """Link zu den Release-Notes der laufenden Version, beim Stand von main (Testinstanz) zum Commit, sonst zur
    Release-Übersicht."""
    if re.fullmatch(r"\d+\.\d+\.\d+", version):
        return f"{settings.RELEASES_URL}/tag/v{version}"
    if match := re.fullmatch(r"main-([0-9a-f]{7,40})", version):
        return f"{settings.RELEASES_URL.removesuffix('/releases')}/commit/{match[1]}"
    return settings.RELEASES_URL


def portal(request: HttpRequest) -> dict[str, Any]:
    user = getattr(request, "user", None)
    return {
        "club_name": "Wedeler TSV e.V. – Abteilung Judo",
        "club_short": "Wedeler TSV · Judo",
        "club_email": "judo@wedeler-tsv.de",
        "club_website": "https://www.wedeler-tsv.de/sportangebote-judo/",
        "portal_version": settings.VERSION,
        "portal_version_url": version_url(settings.VERSION),
        "can_manage_users": bool(user and can_manage_users(user)),
    }
