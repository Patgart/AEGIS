from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings, read_secret_file


def test_secret_file_strips_single_trailing_newline(tmp_path: Path) -> None:
    secret = tmp_path / "pw"
    secret.write_text("s3cr3t value\n\n", encoding="utf-8")
    assert read_secret_file(secret).get_secret_value() == "s3cr3t value\n"


def test_empty_secret_file_is_rejected(tmp_path: Path) -> None:
    secret = tmp_path / "pw"
    secret.write_text("\n", encoding="utf-8")
    with pytest.raises(ValueError, match="is empty"):
        read_secret_file(secret)


def test_missing_password_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="does not point to a file"):
        Settings(db_password_file=tmp_path / "absent")


def test_database_url_never_renders_password(tmp_path: Path) -> None:
    secret = tmp_path / "pw"
    secret.write_text("hunter2-not-real", encoding="utf-8")
    settings = Settings(db_password_file=secret)
    url = settings.database_url()
    assert url.password == "hunter2-not-real"
    assert "hunter2" not in str(url)
    assert "hunter2" not in repr(settings)


@pytest.mark.parametrize("value", ['aegis"; DROP ROLE x; --', "Aegis", "1abc", "a" * 64, ""])
def test_ddl_identifiers_are_validated(value: str) -> None:
    with pytest.raises(ValidationError):
        Settings(db_runtime_role=value)
    with pytest.raises(ValidationError):
        Settings(db_schema=value)


def test_secrets_are_not_read_from_plain_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AEGIS_DB_PASSWORD", "from-env")
    settings = Settings()
    assert settings.db_password() is None
    assert settings.database_url().password is None


def test_defaults_are_production_and_docs_disabled() -> None:
    settings = Settings()
    assert settings.environment == "production"
    assert settings.enable_api_docs is False


def test_report_intake_is_off_by_default_and_refused_in_production() -> None:
    assert Settings(environment="development").report_intake_enabled is False
    assert Settings(environment="test", report_intake_enabled=True).report_intake_enabled
    with pytest.raises(ValueError, match="REPORT_INTAKE_ENABLED"):
        Settings(environment="production", report_intake_enabled=True)
