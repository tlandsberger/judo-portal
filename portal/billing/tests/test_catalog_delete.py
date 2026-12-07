"""Eine Rolle mit Stundensatz lässt sich nicht löschen (früher ProtectedError)."""

from __future__ import annotations

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse

from portal.events.models import ParticipantRole

from .conftest import set_rate

pytestmark = pytest.mark.django_db


def test_role_with_rate_is_blocked_not_a_server_error(client, head, trainer):
    set_rate(trainer, "Trainer")
    assert client.login(email=head.email, password="Sicher-12345!")
    role = ParticipantRole.objects.get(name="Trainer")
    response = client.post(reverse("role_delete", args=[role.pk]), {"from_list": "1", "confirmed": "1"})
    assert response.status_code == 302
    assert ParticipantRole.objects.filter(pk=role.pk).exists()
    messages = [str(m) for m in get_messages(response.wsgi_request)]
    assert messages == ["„Trainer“ wird noch verwendet: 1 Stundensatz. Du kannst sie deaktivieren."]
    page = client.get(reverse("role_list")).content.decode()
    assert reverse("role_delete", args=[role.pk]) not in page
    assert "1 Stundensatz" in page
