from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from knowledge_isle_dev_agent.app import app


def test_dashboard_is_bound_to_local_application() -> None:
    response = TestClient(app).get("/")
    assert response.status_code == 200
    assert "Knowledge Isle" in response.text
    assert "Build" in response.text
    assert "Planner / project audit" in response.text


def test_status_exposes_planner_state() -> None:
    response = TestClient(app).get("/api/status")
    assert response.status_code == 200
    assert response.json()["plannerIntervalHours"] == 24
    assert "plannerCandidates" in response.json()
    assert response.json()["maxConcurrentTasks"] == 10


def test_merge_conflict_returns_json_error(monkeypatch) -> None:
    from knowledge_isle_dev_agent import app as app_module

    monkeypatch.setattr(
        app_module.agent,
        "confirm_merge",
        AsyncMock(side_effect=RuntimeError("Pull Request has merge conflicts")),
    )

    response = TestClient(app).post("/api/runs/10/merge")

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "PR 与 main 存在合并冲突，请先更新 PR 分支并解决冲突后再合并。"
    )
