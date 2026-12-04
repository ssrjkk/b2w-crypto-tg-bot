"""Unit tests for JWT authentication."""

import pytest
from datetime import datetime, timedelta

import app.auth.jwt as jwt_module
from app.auth.jwt import AuthService

TEST_SECRET = "unit-test-signing-secret-not-used-Anywhere"


class TestAuthService:
    """Tests for JWT authentication."""

    @pytest.fixture
    def auth_service(self):
        return AuthService(secret=TEST_SECRET)

    def test_create_access_token(self, auth_service):
        """Test token creation."""
        token = auth_service.create_access_token(
            user_id=123,
            telegram_id=456,
            username="testuser",
        )

        assert token.access_token is not None
        assert token.token_type == "bearer"
        assert token.expires_in > 0

    def test_verify_valid_token(self, auth_service):
        """Test verifying valid token."""
        token = auth_service.create_access_token(
            user_id=123,
            telegram_id=456,
            username="testuser",
        )

        token_data = auth_service.verify_token(token.access_token)

        assert token_data.user_id == 123
        assert token_data.telegram_id == 456
        assert token_data.username == "testuser"

    def test_verify_invalid_token(self, auth_service):
        """Test verifying invalid token."""
        with pytest.raises(Exception):
            auth_service.verify_token("invalid.token.here")

    def test_verify_expired_token(self, auth_service):
        """Test verifying expired token."""
        import jwt

        secret_key = auth_service.secret_key
        expired_time = datetime.utcnow() - timedelta(hours=1)

        expired_token = jwt.encode(
            {"user_id": 123, "telegram_id": 456, "exp": expired_time.timestamp()},
            secret_key,
            algorithm="HS256",
        )

        with pytest.raises(Exception):
            auth_service.verify_token(expired_token)

    def test_decode_token_unsafe(self, auth_service):
        """Test unsafe token decode."""
        token = auth_service.create_access_token(
            user_id=123,
            telegram_id=456,
        )

        token_data = auth_service.decode_token_unsafe(token.access_token)

        assert token_data is not None
        assert token_data.user_id == 123

    def test_create_token_from_telegram(self, monkeypatch):
        """Test token creation from Telegram initData."""
        monkeypatch.setattr(jwt_module.settings.jwt, "secret", TEST_SECRET)

        init_data = "user=%7B%22id%22%3A123456%2C%22username%22%3A%22testuser%22%7D"

        token = jwt_module.create_token_from_telegram(init_data)

        assert token.access_token is not None


class TestSecretSourcing:
    """The signing key comes from JWT_SECRET and from nothing else."""

    def test_missing_secret_fails_fast(self, monkeypatch):
        monkeypatch.setattr(jwt_module.settings.jwt, "secret", "")

        with pytest.raises(RuntimeError, match="JWT_SECRET"):
            AuthService()

    def test_bot_token_is_not_a_substitute_when_secret_is_missing(self, monkeypatch):
        """The bug this replaces: an unset JWT_SECRET silently signed with the bot token."""
        monkeypatch.setattr(jwt_module.settings.jwt, "secret", "")
        monkeypatch.setattr(jwt_module.settings.telegram, "bot_token", "123456:BOT-TOKEN")

        with pytest.raises(RuntimeError, match="JWT_SECRET"):
            AuthService()

    def test_bot_token_is_never_the_signing_key(self, monkeypatch):
        """Anyone who can message the bot knows its token, so it cannot sign sessions."""
        import jwt

        monkeypatch.setattr(jwt_module.settings.jwt, "secret", TEST_SECRET)
        monkeypatch.setattr(jwt_module.settings.telegram, "bot_token", "123456:BOT-TOKEN")

        service = AuthService()
        forged = jwt.encode(
            {"user_id": 1, "telegram_id": 1, "username": "attacker"},
            "123456:BOT-TOKEN",
            algorithm="HS256",
        )

        with pytest.raises(Exception):
            service.verify_token(forged)

    def test_well_known_dev_secret_is_rejected(self, monkeypatch):
        import jwt

        monkeypatch.setattr(jwt_module.settings.jwt, "secret", TEST_SECRET)
        service = AuthService()

        forged = jwt.encode(
            {"user_id": 1, "telegram_id": 1, "username": "attacker"},
            "dev-secret-key",
            algorithm="HS256",
        )

        with pytest.raises(Exception):
            service.verify_token(forged)

    def test_service_without_argument_uses_configured_secret(self, monkeypatch):
        monkeypatch.setattr(jwt_module.settings.jwt, "secret", TEST_SECRET)

        service = AuthService()

        assert service.secret_key == TEST_SECRET
