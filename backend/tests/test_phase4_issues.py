import os
import io
import json
import zipfile
import pytest
from unittest.mock import patch
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.database import get_db
from app.models import Base, Project, Issue, IssueComment, User
from app.auth import hash_password, create_user_session
from app.bcf.bcf_service import (
    export_bcf_zip,
    import_bcf_zip,
    get_version_schema,
    get_markup_schema,
    get_visinfo_schema,
)


@pytest.fixture
def client_and_db(tmp_path):
    db_file = tmp_path / "test_p4.db"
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
    session = TestingSessionLocal()

    with TestClient(app) as c:
        yield c, session

    session.close()
    app.dependency_overrides.clear()


def test_issue_crud_and_comments(client_and_db):
    client, db = client_and_db

    proj = Project(name="Issue Test Project", is_confidential=False)
    db.add(proj)
    db.commit()

    # 1. Create Issue
    payload = {
        "title": "Clash between Duct and Beam",
        "description": "HVAC duct penetrates structural beam B-102 without sleeve",
        "status": "open",
        "priority": "critical",
        "topic_type": "Clash",
        "stage": "Design Review",
        "assigned_to": "engineer@example.com",
        "viewpoint_data": {
            "camera_position": {"x": 12.5, "y": 3.2, "z": 45.0},
            "camera_target": {"x": 10.0, "y": 3.0, "z": 40.0},
            "section_plane": {
                "enabled": True,
                "point": {"x": 0, "y": 3.2, "z": 0},
                "normal": {"x": 0, "y": -1, "z": 0},
            },
        },
        "linked_elements": [
            {"global_id": "2O2Fr$t4X7Zf8NOew3FL9m", "name": "Beam-102", "ifc_type": "IfcBeam"},
            {"global_id": "1A2B3C4D5E6F7G8H9J0K1L", "name": "Duct-55", "ifc_type": "IfcDuctSegment"},
        ],
        "snapshot_png_base64": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=",
    }

    res = client.post(f"/api/projects/{proj.id}/issues", json=payload)
    assert res.status_code == 201, res.text
    issue_data = res.json()
    assert issue_data["title"] == "Clash between Duct and Beam"
    assert issue_data["priority"] == "critical"
    assert len(issue_data["linked_elements"]) == 2
    issue_id = issue_data["id"]

    # 2. Add Comment
    res_comment = client.post(f"/api/issues/{issue_id}/comments", json={"comment": "Rerouting duct underneath beam."})
    assert res_comment.status_code == 201
    comment_data = res_comment.json()
    assert comment_data["comment"] == "Rerouting duct underneath beam."
    assert comment_data["author"] == "admin"

    # 3. Read Issue Details
    res_get = client.get(f"/api/issues/{issue_id}")
    assert res_get.status_code == 200
    issue_detail = res_get.json()
    assert len(issue_detail["comments"]) == 1
    assert issue_detail["comments"][0]["comment"] == "Rerouting duct underneath beam."

    # 4. Filter Issues by Status and Priority
    res_list = client.get(f"/api/projects/{proj.id}/issues?status=open&priority=critical")
    assert res_list.status_code == 200
    assert len(res_list.json()) == 1

    res_list_empty = client.get(f"/api/projects/{proj.id}/issues?status=closed")
    assert res_list_empty.status_code == 200
    assert len(res_list_empty.json()) == 0

    # 5. Update Issue
    res_update = client.patch(f"/api/issues/{issue_id}", json={"status": "in_progress", "priority": "high"})
    assert res_update.status_code == 200
    assert res_update.json()["status"] == "in_progress"
    assert res_update.json()["priority"] == "high"

    # 6. Delete Issue
    res_del = client.delete(f"/api/issues/{issue_id}")
    assert res_del.status_code == 204

    res_get_del = client.get(f"/api/issues/{issue_id}")
    assert res_get_del.status_code == 404


def test_bcf_xsd_validation_and_roundtrip(client_and_db):
    client, db = client_and_db

    # Validate that BCF 2.1 XSD schemas load correctly
    ver_schema = get_version_schema()
    markup_schema = get_markup_schema()
    vis_schema = get_visinfo_schema()
    assert ver_schema is not None
    assert markup_schema is not None
    assert vis_schema is not None

    proj = Project(name="BCF Roundtrip Project", is_confidential=False)
    db.add(proj)
    db.commit()

    # Create issue with full viewpoint and elements
    issue_payload = {
        "title": "Door Clearance Issue",
        "description": "Door swing conflicts with electrical distribution panel.",
        "status": "open",
        "priority": "high",
        "topic_type": "Clash",
        "stage": "Coordination",
        "assigned_to": "arch@example.com",
        "viewpoint_data": {
            "camera_position": {"x": 20.0, "y": 1.5, "z": -10.0},
            "camera_target": {"x": 22.0, "y": 1.5, "z": -12.0},
            "section_plane": {
                "enabled": True,
                "point": {"x": 20.0, "y": 1.2, "z": 0.0},
                "normal": {"x": 0.0, "y": -1.0, "z": 0.0},
            },
        },
        "linked_elements": [
            {"global_id": "3abc1234567890def12345", "name": "Door-101", "ifc_type": "IfcDoor"}
        ],
        "snapshot_png_base64": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=",
    }
    res = client.post(f"/api/projects/{proj.id}/issues", json=issue_payload)
    assert res.status_code == 201
    issue_id = res.json()["id"]

    # Add 2 comments
    client.post(f"/api/issues/{issue_id}/comments", json={"comment": "Please rotate door swing."})
    client.post(f"/api/issues/{issue_id}/comments", json={"comment": "Agreed, updating model."})

    # Export BCF 2.1 archive
    res_export = client.get(f"/api/projects/{proj.id}/issues/export-bcf")
    assert res_export.status_code == 200, res_export.text
    assert res_export.headers["content-type"] == "application/zip"
    zip_bytes = res_export.content

    # Inspect zip contents and schemas
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = zf.namelist()
        assert "bcf.version" in names
        ver_xml = zf.read("bcf.version").decode("utf-8")
        ver_schema.validate(ver_xml)

        markups = [n for n in names if n.endswith("markup.bcf")]
        visinfos = [n for n in names if n.endswith("viewpoint.bcfv")]
        snapshots = [n for n in names if n.endswith("snapshot.png")]
        assert len(markups) == 1
        assert len(visinfos) == 1
        assert len(snapshots) == 1

        markup_xml = zf.read(markups[0]).decode("utf-8")
        markup_schema.validate(markup_xml)

        vis_xml = zf.read(visinfos[0]).decode("utf-8")
        vis_schema.validate(vis_xml)

    # Import BCF into a second fresh project
    proj2 = Project(name="Import Target Project", is_confidential=False)
    db.add(proj2)
    db.commit()

    import_files = {"file": ("exported.bcfzip", zip_bytes, "application/zip")}
    res_import = client.post(f"/api/projects/{proj2.id}/issues/import-bcf", files=import_files)
    assert res_import.status_code == 200, res_import.text
    imported_issues = res_import.json()
    assert len(imported_issues) == 1

    imp = imported_issues[0]
    assert imp["title"] == "Door Clearance Issue"
    assert imp["description"] == "Door swing conflicts with electrical distribution panel."
    assert imp["status"] == "open"
    assert imp["priority"] == "high"
    assert imp["topic_type"] == "Clash"
    assert imp["assigned_to"] == "arch@example.com"
    assert len(imp["comments"]) == 2
    assert imp["comments"][0]["comment"] == "Please rotate door swing."
    assert imp["comments"][1]["comment"] == "Agreed, updating model."
    assert imp["viewpoint_data"] is not None
    assert imp["viewpoint_data"]["camera_position"]["x"] == 20.0
    assert imp["viewpoint_data"]["section_plane"]["enabled"] is True
    assert len(imp["linked_elements"]) == 1
    assert imp["linked_elements"][0]["global_id"] == "3abc1234567890def12345"
    assert imp["snapshot_png_base64"] is not None


def test_issue_role_permissions(client_and_db):
    """When MT_AUTH_ENABLED=true, viewer is read-only; editor and admin have full issue management."""
    client, db = client_and_db

    admin_user = User(
        username="admin_user",
        password_hash=hash_password("admin_pass_123"),
        role="admin",
    )
    editor_user = User(
        username="editor_user",
        password_hash=hash_password("editor_pass_123"),
        role="editor",
    )
    viewer_user = User(
        username="viewer_user",
        password_hash=hash_password("viewer_pass_123"),
        role="viewer",
    )
    db.add_all([admin_user, editor_user, viewer_user])

    proj = Project(name="Role Project", is_confidential=False)
    db.add(proj)
    db.commit()

    admin_sess = create_user_session(db, admin_user)
    editor_sess = create_user_session(db, editor_user)
    viewer_sess = create_user_session(db, viewer_user)
    db.commit()

    with patch.dict(os.environ, {"MT_AUTH_ENABLED": "true"}):
        # 1. Viewer tries to create an issue -> 403 Forbidden
        viewer_headers = {"X-CSRF-Token": viewer_sess.csrf_token}
        viewer_cookies = {"session_id": viewer_sess.id}
        res_viewer_create = client.post(
            f"/api/projects/{proj.id}/issues",
            json={"title": "Viewer Issue"},
            headers=viewer_headers,
            cookies=viewer_cookies,
        )
        assert res_viewer_create.status_code == 403

        # 2. Editor creates issue -> 201 Created
        editor_headers = {"X-CSRF-Token": editor_sess.csrf_token}
        editor_cookies = {"session_id": editor_sess.id}
        res_editor_create = client.post(
            f"/api/projects/{proj.id}/issues",
            json={"title": "Editor Issue", "priority": "high"},
            headers=editor_headers,
            cookies=editor_cookies,
        )
        assert res_editor_create.status_code == 201
        issue_id = res_editor_create.json()["id"]

        # 3. Viewer tries to add comment -> 403 Forbidden
        res_viewer_comment = client.post(
            f"/api/issues/{issue_id}/comments",
            json={"comment": "Viewer comment"},
            headers=viewer_headers,
            cookies=viewer_cookies,
        )
        assert res_viewer_comment.status_code == 403

        # 4. Viewer can read issue list -> 200 OK
        res_viewer_read = client.get(
            f"/api/projects/{proj.id}/issues",
            cookies=viewer_cookies,
        )
        assert res_viewer_read.status_code == 200
        assert len(res_viewer_read.json()) == 1

        # 5. Viewer can export BCF -> 200 OK
        res_viewer_export = client.get(
            f"/api/projects/{proj.id}/issues/export-bcf",
            cookies=viewer_cookies,
        )
        assert res_viewer_export.status_code == 200

        # 6. Viewer tries to delete issue -> 403 Forbidden
        res_viewer_del = client.delete(
            f"/api/issues/{issue_id}",
            headers=viewer_headers,
            cookies=viewer_cookies,
        )
        assert res_viewer_del.status_code == 403

        # 7. Admin can delete issue -> 204 No Content
        admin_headers = {"X-CSRF-Token": admin_sess.csrf_token}
        admin_cookies = {"session_id": admin_sess.id}
        res_admin_del = client.delete(
            f"/api/issues/{issue_id}",
            headers=admin_headers,
            cookies=admin_cookies,
        )
        assert res_admin_del.status_code == 204
