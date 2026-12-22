"""Anhänge der Nachweise (ADR 0037): prüfen, ausliefern, löschen; keine öffentliche URL."""

from __future__ import annotations

import logging
import secrets
from pathlib import Path
from typing import TYPE_CHECKING, Any

from django.core.files.uploadedfile import UploadedFile
from django.db.models.signals import post_delete
from django.http import FileResponse

if TYPE_CHECKING:
    from .models import Proof

log = logging.getLogger(__name__)

MAX_SIZE = 10 * 1024 * 1024
TYPES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}
ACCEPT = ",".join(TYPES)


def proof_path(instance: Any, filename: str) -> str:
    """Ablage unter nachweise/<Mitglied>/ mit zufälligem Namen; der Originalname steht in ``Proof.filename``."""
    suffix = Path(filename).suffix.lower()
    return f"nachweise/{instance.member_id}/{secrets.token_hex(12)}{suffix}"


def check(upload: UploadedFile) -> None:
    """Endung und Größe prüfen; sonst ``ComplianceError``."""
    from .services import ComplianceError

    suffix = Path(upload.name or "").suffix.lower()
    if suffix not in TYPES:
        raise ComplianceError("Erlaubt sind PDF, JPG und PNG.")
    if not upload.size:
        raise ComplianceError("Die Datei ist leer.")
    if upload.size > MAX_SIZE:
        raise ComplianceError("Die Datei ist zu groß (höchstens 10 MB).")


def response(proof: Proof) -> FileResponse:
    suffix = Path(proof.filename or proof.file.name).suffix.lower()
    return FileResponse(
        proof.file.open("rb"),
        as_attachment=False,
        filename=proof.filename or Path(proof.file.name).name,
        content_type=TYPES.get(suffix, "application/octet-stream"),
    )


def remove(proof: Proof) -> None:
    """Datei löschen und ``file``/``filename`` des Nachweises leeren."""
    if proof.file:
        try:
            proof.file.delete(save=False)
        except OSError:
            log.warning("Datei %s ließ sich nicht löschen", proof.file.name)
    proof.file = ""
    proof.filename = ""
    proof.save(update_fields=["file", "filename"])


def _remove_file(sender: object, instance: Proof, **kwargs: object) -> None:
    """Datei mit dem Nachweis löschen, auch bei Kaskaden (Mitglied gelöscht)."""
    if instance.file:
        try:
            instance.file.delete(save=False)
        except OSError:
            log.warning("Datei %s ließ sich nicht löschen", instance.file.name)


def register_all() -> None:
    from .models import Proof

    post_delete.connect(_remove_file, sender=Proof, dispatch_uid="compliance_proof_file")
