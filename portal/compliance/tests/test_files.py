from __future__ import annotations

import os

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from portal.compliance import files
from portal.compliance.models import Proof
from portal.compliance.services import ComplianceError
from portal.compliance.tests.conftest import make_member, make_template

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def test_file_check_rejects_exe_and_oversize():
    with pytest.raises(ComplianceError):
        files.check(SimpleUploadedFile("a.exe", b"x"))
    with pytest.raises(ComplianceError):
        files.check(SimpleUploadedFile("a.docx", b"x"))
    with pytest.raises(ComplianceError):
        files.check(SimpleUploadedFile("a.pdf", b"x" * (files.MAX_SIZE + 1)))
    with pytest.raises(ComplianceError):
        files.check(SimpleUploadedFile("a.pdf", b""))
    for name in ("a.pdf", "A.JPG", "a.jpeg", "a.png"):
        files.check(SimpleUploadedFile(name, b"x"))


def _proof_with_file(name="EH"):
    member = make_member("Anna")
    proof = Proof(template=make_template(name, kind="proof"), member=member, filename="kurs.pdf")
    proof.file.save("kurs.pdf", SimpleUploadedFile("kurs.pdf", b"%PDF"), save=False)
    proof.save()
    return proof


def test_path_and_response():
    proof = _proof_with_file()
    assert proof.file.name.startswith(f"nachweise/{proof.member_id}/")
    assert proof.file.name.endswith(".pdf")
    response = files.response(proof)
    assert response["Content-Type"] == "application/pdf"
    assert b"".join(response.streaming_content) == b"%PDF"


def test_remove_and_post_delete():
    proof = _proof_with_file()
    path = proof.file.path
    files.remove(proof)
    proof.refresh_from_db()
    assert not proof.file and not proof.filename and not os.path.exists(path)
    other = _proof_with_file("EH2")
    path = other.file.path
    other.delete()
    assert not os.path.exists(path)
