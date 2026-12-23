import os
import tempfile

_TEST_ROOT = tempfile.mkdtemp(prefix="acc-test-")
os.environ["APP_HOME"] = _TEST_ROOT
os.environ["APP_DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_ROOT}/test.db"
os.environ["APP_DATA_DIR"] = _TEST_ROOT
os.environ["APP_WORKSPACES_DIR"] = f"{_TEST_ROOT}/workspaces"
os.environ["APP_AUTH_TOKEN"] = "test-token"
os.environ["LLM_API_KEY"] = "test-key"
os.environ["LLM_BASE_URL"] = "https://api.deepseek.com"
os.environ["LLM_MODEL"] = "deepseek-v4-flash"
for _proxy_name in (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
):
    os.environ.pop(_proxy_name, None)

import pytest  # noqa: E402  (env above must precede app import)
from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402  (env above must precede app import)


@pytest.fixture(autouse=True)
def _reset_settings_store():
    """Keep the module-level settings store from leaking between tests."""
    from app.services import mcp_state, settings_store

    settings_store._settings_store = None
    mcp_state._mcp_state = None
    yield
    settings_store._settings_store = None
    mcp_state._mcp_state = None


@pytest.fixture(autouse=True)
def _reset_session_modes():
    """Keep the auto/manual mode file and singleton from leaking between tests."""
    from app.config import settings as app_settings
    from app.services import session_modes

    path = app_settings.app_data_dir / "session_modes.json"
    session_modes.reset_session_modes()
    path.unlink(missing_ok=True)
    yield
    session_modes.reset_session_modes()
    path.unlink(missing_ok=True)


@pytest.fixture(autouse=True)
def _reset_mcp_endpoint_limits():
    """Reset OAuth codes, throttles and the gateway request counter."""
    from app.services import mcp_gateway, mcp_oauth

    mcp_oauth.reset_authorization_codes()
    mcp_oauth.reset_rate_limits()
    mcp_gateway.reset_request_limits()
    yield
    mcp_oauth.reset_authorization_codes()
    mcp_oauth.reset_rate_limits()
    mcp_gateway.reset_request_limits()
    mcp_gateway.REQUEST_RATE_LIMITER.set_limit(60)


@pytest.fixture
def client():
    with TestClient(create_app(start_worker=False)) as test_client:
        response = test_client.post("/api/auth/login", json={"token": "test-token"})
        assert response.status_code == 200
        yield test_client
