"""Admin endpoints: off without a token, and unreachable without the right one."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kb.admin import admin_enabled, token_matches
from kb.api import create_app
from kb.embed import FakeEmbedder

TOKEN = "s3cret-admin-token-for-tests"
ADMIN_CALLS = [
    ("post", "/admin/jobs", {"kind": "ingest"}),
    ("get", "/admin/jobs", None),
    ("get", "/admin/jobs/abc", None),
]


def no_db():  # noqa: ANN201 - never returns
    raise AssertionError("database used by an unauthorized admin call")


def client(tmp_path: Path, token: str | None) -> TestClient:
    app = create_app(
        embedder=FakeEmbedder(), glossary={}, connect=no_db, schema="kb_test_admin",
        data_dir=tmp_path, evals_dir=tmp_path, admin_token=token,
    )  # fmt: skip
    return TestClient(app)


def call(api: TestClient, method: str, url: str, body: dict | None, headers: dict | None = None):  # noqa: ANN201
    return api.request(method.upper(), url, json=body, headers=headers or {})


@pytest.mark.parametrize("token", [None, "", "too-short"])
@pytest.mark.parametrize(("method", "url", "body"), ADMIN_CALLS)
def test_admin_is_off_without_a_proper_token(tmp_path: Path, token, method, url, body) -> None:  # noqa: ANN001
    api = client(tmp_path, token)
    response = call(api, method, url, body, {"X-Admin-Token": token or "anything"})
    assert response.status_code == 403
    assert api.get("/admin/status").json() == {"enabled": False}


@pytest.mark.parametrize(("method", "url", "body"), ADMIN_CALLS)
@pytest.mark.parametrize(
    "given", [None, "", "wrong-token-of-enough-length", TOKEN + "x", TOKEN[:-1]]
)
def test_wrong_or_missing_token_is_rejected(tmp_path: Path, method, url, body, given) -> None:  # noqa: ANN001
    api = client(tmp_path, TOKEN)
    headers = {} if given is None else {"X-Admin-Token": given}
    response = call(api, method, url, body, headers)
    assert response.status_code == 401
    assert TOKEN not in response.text


def test_right_token_is_accepted_and_never_echoed(tmp_path: Path) -> None:
    api = client(tmp_path, TOKEN)
    assert api.get("/admin/status").json() == {"enabled": True}
    response = api.get("/admin/jobs", headers={"X-Admin-Token": TOKEN})
    assert response.status_code == 200 and response.json() == []
    assert TOKEN not in response.text


def test_unknown_job_kind_is_rejected(tmp_path: Path) -> None:
    api = client(tmp_path, TOKEN)
    response = api.post(
        "/admin/jobs", json={"kind": "drop_tables"}, headers={"X-Admin-Token": TOKEN}
    )
    assert response.status_code == 422


def test_token_helpers() -> None:
    assert not admin_enabled(None) and not admin_enabled("short")
    assert admin_enabled("x" * 16)
    assert token_matches(TOKEN, TOKEN)
    assert not token_matches(TOKEN, None) and not token_matches(None, TOKEN)
