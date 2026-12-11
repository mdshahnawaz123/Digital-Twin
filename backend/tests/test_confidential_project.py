import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.database import get_db
from app.models import Base, Project


@pytest.fixture
def client_and_db(tmp_path):
    db_file = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    db = TestingSessionLocal()
    conf_proj = Project(name="P2001 Confidential Test", is_confidential=True)
    normal_proj = Project(name="Normal Open Project", is_confidential=False)
    db.add_all([conf_proj, normal_proj])
    db.commit()
    db.refresh(conf_proj)
    db.refresh(normal_proj)
    db.close()

    with TestClient(app) as c:
        yield c, conf_proj.id, normal_proj.id

    app.dependency_overrides.clear()


def test_confidential_project_refuses_ask_ai(client_and_db):
    client, conf_id, _ = client_and_db

    res = client.post(
        f"/api/projects/{conf_id}/ask",
        json={"question": "What is the average area of spaces?"},
    )
    assert res.status_code == 200
    data = res.json()

    # Confirms refusal message and no execution
    assert "Ask AI is disabled for confidential projects" in data["answer"]
    assert "confidential" in data["error"].lower()
    assert data["count"] == 0
    assert data["items"] == []
