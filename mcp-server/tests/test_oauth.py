import time

import pytest
from pydantic import AnyUrl

from jobs_mcp.oauth import (
    DEFAULT_REDIRECT_ALLOWLIST,
    JobsOAuthProvider,
    LoginLimiter,
    OwnerTokens,
    RegistrationError,
    Store,
    redirect_allowed,
    sha256_hex,
)
from mcp.server.auth.provider import AuthorizationParams
from mcp.shared.auth import OAuthClientInformationFull

TOKEN = "avj_test-owner-token-0123456789abcdef"


@pytest.fixture
def provider(tmp_path):
    return JobsOAuthProvider(Store(tmp_path / "o.sqlite3"), OwnerTokens([sha256_hex(TOKEN)]),
                             "https://mcp.example.test", DEFAULT_REDIRECT_ALLOWLIST)


def client(redirect="https://claude.ai/api/mcp/auth_callback"):
    return OAuthClientInformationFull(client_id="c1", redirect_uris=[AnyUrl(redirect)], client_name="Claude")


def test_redirect_allowlist():
    assert redirect_allowed("https://claude.ai/api/mcp/auth_callback", DEFAULT_REDIRECT_ALLOWLIST)
    assert redirect_allowed("http://localhost:53211/callback", DEFAULT_REDIRECT_ALLOWLIST)
    assert redirect_allowed("http://127.0.0.1:9/cb", DEFAULT_REDIRECT_ALLOWLIST)
    assert not redirect_allowed("https://evil.example/cb", DEFAULT_REDIRECT_ALLOWLIST)
    assert not redirect_allowed("http://localhost.evil.example/cb", DEFAULT_REDIRECT_ALLOWLIST)


async def test_registration_rejects_foreign_redirects(provider):
    with pytest.raises(RegistrationError):
        await provider.register_client(client("https://evil.example/cb"))
    await provider.register_client(client())
    assert (await provider.get_client("c1")).scope == "jobs:read"


def test_owner_token():
    owner = OwnerTokens([sha256_hex(TOKEN)])
    assert owner.check(TOKEN)
    assert not owner.check(TOKEN + "x") and not owner.check("")
    with pytest.raises(RuntimeError):
        OwnerTokens([])


async def test_full_flow_rotation_and_replay(provider):
    c = client()
    await provider.register_client(c)
    params = AuthorizationParams(state="s", scopes=None, code_challenge="x" * 43,
                                 redirect_uri=c.redirect_uris[0], redirect_uri_provided_explicitly=True)
    url = await provider.authorize(c, params)
    request_id = url.split("request=")[1]
    pending = await provider.load_pending(request_id)
    redirect = provider.finish_pending(pending, approved=True)
    assert redirect.startswith("https://claude.ai/api/mcp/auth_callback?") and "state=s" in redirect
    assert await provider.load_pending(request_id) is None  # single use
    code = redirect.split("code=")[1].split("&")[0]
    auth_code = await provider.load_authorization_code(c, code)
    assert auth_code.scopes == ["jobs:read"] and auth_code.expires_at > time.time()
    tokens = await provider.exchange_authorization_code(c, auth_code)
    assert await provider.load_authorization_code(c, code) is None
    access = await provider.load_access_token(tokens.access_token)
    assert access and access.scopes == ["jobs:read"]

    rt = await provider.load_refresh_token(c, tokens.refresh_token)
    new = await provider.exchange_refresh_token(c, rt, [])
    assert await provider.load_access_token(tokens.access_token) is None  # old access retired
    assert await provider.load_access_token(new.access_token)
    # Replaying the rotated refresh token revokes the whole family.
    assert await provider.load_refresh_token(c, tokens.refresh_token) is None
    assert await provider.load_access_token(new.access_token) is None


async def test_denied_and_owner_bearer(provider):
    c = client()
    await provider.register_client(c)
    params = AuthorizationParams(state="s", scopes=None, code_challenge="x" * 43,
                                 redirect_uri=c.redirect_uris[0], redirect_uri_provided_explicitly=True)
    pending = await provider.load_pending((await provider.authorize(c, params)).split("request=")[1])
    assert "error=access_denied" in provider.finish_pending(pending, approved=False)
    assert (await provider.load_access_token(TOKEN)).client_id == "owner-token"
    assert await provider.load_access_token("nope") is None


def test_limiter():
    limiter = LoginLimiter(per_ip=2, global_max=3, window=60)
    limiter.fail("a"); limiter.fail("a")
    assert limiter.blocked("a") and not limiter.blocked("b")
    limiter.fail("b")
    assert limiter.blocked("c")  # global cap
