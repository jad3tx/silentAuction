import pytest

from app import create_app
from app.config import TestConfig
from app.extensions import db


@pytest.fixture
def app(tmp_path):
    TestConfig.OUTBOX_DIR = str(tmp_path / "outbox")
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def register(client, email, name="Test User", pw="password123"):
    return client.post("/register", data={"email": email, "name": name, "password": pw, "confirm": pw},
                       follow_redirects=True)


def login(client, email, pw="password123"):
    return client.post("/login", data={"email": email, "password": pw}, follow_redirects=True)


def logout(client):
    return client.post("/logout", follow_redirects=True)
