"""Startup configuration and request-level protections."""
import pytest

import config
from tests.conftest import PASSWORD


def test_missing_secret_key_fails_startup(monkeypatch):
    monkeypatch.delenv('SECRET_KEY', raising=False)
    with pytest.raises(config.ConfigError, match='SECRET_KEY'):
        config.Config()


def test_missing_database_url_fails_startup(monkeypatch):
    monkeypatch.delenv('DATABASE_URL', raising=False)
    with pytest.raises(config.ConfigError, match='DATABASE_URL'):
        config.Config()


def test_debug_is_off_by_default(monkeypatch):
    monkeypatch.delenv('FLASK_DEBUG', raising=False)
    assert config.Config().DEBUG is False
    monkeypatch.setenv('FLASK_DEBUG', '1')
    assert config.Config().DEBUG is True


def test_csrf_is_enforced_when_enabled(database, world):
    from app import create_app
    from models import db
    app = create_app({'TESTING': True})
    assert app.config['WTF_CSRF_ENABLED'] is True
    client = app.test_client()
    resp = client.post('/login', data={'email': 'student@test.local', 'password': PASSWORD, 'role': 'STUDENT'})
    assert resp.status_code == 400
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def test_load_user_rejects_malformed_ids(app):
    from app import login_manager
    with app.app_context():
        assert login_manager._user_callback('nobody_1') is None
        assert login_manager._user_callback('student_abc') is None
        assert login_manager._user_callback('garbage') is None
