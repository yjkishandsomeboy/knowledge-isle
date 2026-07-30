import asyncio
from pathlib import Path

import pytest

from knowledge_isle_dev_agent.config import AgentSettings
from knowledge_isle_dev_agent.database import AgentDatabase
from knowledge_isle_dev_agent.runner import DevelopmentAgent


class FakeGitHub:
    merged: int | None = None
    issues: list[object] = []

    def ready_issues(self) -> list[object]:
        return self.issues

    def merge_pr(self, pr_number: int) -> None:
        self.merged = pr_number

    def set_state(self, _issue_number: int, _label: str) -> None:
        return None


@pytest.mark.asyncio
async def test_merge_requires_quality_approval(tmp_path: Path) -> None:
    database = AgentDatabase(tmp_path / "agent.db")
    github = FakeGitHub()
    settings = AgentSettings(tmp_path, tmp_path, tmp_path / "codex.exe", "gh", "owner/repo", 600)
    agent = DevelopmentAgent(settings, database, github)  # type: ignore[arg-type]
    run_id = database.create_run(21, "Safe merge")
    database.update_run(
        run_id, status="awaiting_review", quality_passed=1, pr_number=8
    )

    with pytest.raises(ValueError):
        await agent.confirm_merge(run_id)
    await agent.approve_merge(run_id)
    await agent.confirm_merge(run_id)

    assert github.merged == 8
    assert database.get_run(run_id)["status"] == "succeeded"  # type: ignore[index]


@pytest.mark.asyncio
async def test_poll_available_claims_up_to_concurrency_limit(tmp_path: Path) -> None:
    from knowledge_isle_dev_agent.github import GitHubIssue

    database = AgentDatabase(tmp_path / "agent.db")
    github = FakeGitHub()
    github.issues = [
        GitHubIssue(number, f"Issue {number}", "body", f"https://example/{number}")
        for number in range(1, 13)
    ]
    settings = AgentSettings(
        tmp_path, tmp_path, tmp_path / "codex.exe", "gh", "owner/repo", 600
    )
    agent = DevelopmentAgent(settings, database, github)  # type: ignore[arg-type]

    async def hold_task(_run_id: int, _issue: object) -> None:
        await asyncio.Event().wait()

    agent._execute = hold_task  # type: ignore[method-assign]
    run_ids = await agent.poll_available()

    assert len(run_ids) == 10
    assert agent.active_count == 10
