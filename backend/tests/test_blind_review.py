"""盲审授权回归测试：派发、越权拒绝、改派、回执重投与结论待审清单。"""
from __future__ import annotations

import os
import tempfile

import pytest

# 每个测试模块使用独立的临时数据库，避免污染仓库里的运行期数据。
os.environ.setdefault("WORKBENCH_DB", tempfile.mktemp(prefix="blind-review-test-", suffix=".sqlite3"))

from app.store import store  # noqa: E402
from app.services import blind_review as service  # noqa: E402


def _credential(reviewer: str | None = None) -> str:
    state = store.rows("__blind_review__")
    for row in state["credentials"]:
        if reviewer is None or row.get("评审员") == reviewer:
            return str(row["token"])
    raise AssertionError(f"没有找到 {reviewer} 的领取凭证")


def _reset_state() -> None:
    with store.edit("__blind_review__"):
        fresh = __import__("app.blind_review", fromlist=["create_state"]).create_state()
        current = store.rows("__blind_review__")
        current.clear()
        current.update(fresh)


@pytest.fixture(autouse=True)
def _fresh_state():
    _reset_state()
    yield


def test_assigned_reviewer_reads_redacted_material():
    material = service.read_material(1, _credential("甲"))
    assert material["评审员"] == "甲"
    assert "作者" not in material["稿件"]
    assert "张明" not in material["稿件"]["附件内容"]
    assert "作者信息已隐去" in material["稿件"]["附件内容"]


def test_unassigned_reviewer_is_rejected():
    with pytest.raises(service.BlindReviewError) as denied:
        service.read_material(2, _credential("甲"))
    assert denied.value.status_code == 403
    assert "越权" in denied.value.message


def test_missing_credential_is_rejected():
    with pytest.raises(service.BlindReviewError) as denied:
        service.read_material(1, None)
    assert denied.value.status_code == 401


def test_same_number_in_other_project_requires_project():
    with pytest.raises(service.BlindReviewError) as ambiguous:
        service.find_manuscript("R6")
    assert ambiguous.value.status_code == 409
    found = service.find_manuscript("R6", "项目乙")
    assert found["id"] == 2
    assert "作者" not in found


def test_reassign_revokes_old_credential_and_old_page_can_check_status():
    old_token = _credential("甲")
    result = service.reassign(1, "乙", old_token)
    new_token = result["credential"]
    assert result["新版本"] != result["旧版本"]

    with pytest.raises(service.BlindReviewError) as revoked:
        service.read_material(1, old_token)
    assert revoked.value.status_code == 403
    assert revoked.value.revoked is True

    status = service.credential_status(old_token)
    assert status["valid"] is False
    assert status["已收回"] is True
    assert status["评审员"] == "甲"
    assert status["凭证版本"] == result["旧版本"]
    assert status["稿件当前版本"] == result["新版本"]

    replaced = service.read_material(1, new_token)
    assert replaced["稿件"]["版本"] == result["新版本"]
    assert "作者" not in replaced["稿件"]


def test_attachment_download_never_leaks_author():
    filename, content, headers = service.read_attachment(1, _credential("甲"))
    assert "张明" not in content
    assert "张明" not in filename
    assert headers["X-Author-Redacted"] == "true"


def test_receipt_replay_returns_original_decision_only():
    old_token = _credential("甲")
    first = service.submit_opinion(1, "原意见", credential=old_token)
    receipt = first["回执"]
    service.reassign(1, "乙", old_token)

    replay = service.submit_opinion(1, "试图改写的意见", credential=old_token, receipt=receipt)
    assert replay["ok"] is True
    assert replay["重复提交"] is True
    assert replay["entry"]["评审员"] == "甲"
    assert replay["entry"]["内容"] == "原意见"
    assert replay["entry"]["可审签"] is False

    opinions = service.list_opinions(manuscript_id=1)["items"]
    assert len(opinions) == 1


def test_conclusion_pending_keeps_history_but_only_current_is_consumable():
    old_token = _credential("甲")
    first = service.submit_opinion(1, "上一轮意见", credential=old_token)
    reassigned = service.reassign(1, "乙", old_token)
    second = service.submit_opinion(1, "本轮意见", credential=reassigned["credential"])

    pending = service.conclusion_pending(1)
    assert [item["评审员"] for item in pending["待审意见"]] == ["乙"]
    assert [item["评审员"] for item in pending["历史意见"]] == ["甲"]
    assert pending["历史意见"][0]["可审签"] is False
    assert first["entry"]["id"] != second["entry"]["id"]

    refused = service.consume_opinions(1, [first["entry"]["id"]])
    assert refused["ok"] is False
    assert refused["entry"]["已审签"] == []
    assert "不属于本轮授权" in refused["entry"]["被拒绝"][0]["说明"]

    accepted = service.consume_opinions(1, [second["entry"]["id"]])
    assert accepted["ok"] is True
    assert len(accepted["entry"]["已审签"]) == 1

    # 历史意见仍然查得回，只是不会变成新评审员的意见。
    opinions = service.list_opinions(conclusion_id=1)["items"]
    assert {item["评审员"] for item in opinions} == {"甲", "乙"}


def test_reassigned_round_accepts_only_new_reviewer():
    old_token = _credential("甲")
    assigned = service.assign(2, "乙")
    state = store.rows("__blind_review__")
    assert assigned["entry"]["当前评审员"] == "乙"
    material = service.read_material(2, assigned["credential"])
    assert "李强" not in str(material)

    with pytest.raises(service.BlindReviewError):
        # 甲只持有项目甲稿件的凭证，不能借它读项目乙的同编号稿件。
        service.read_material(2, old_token)
    assert any(row.get("稿件编号") == "R6" and row.get("项目") == "项目乙" for row in state["manuscripts"])


def test_forged_credential_is_rejected():
    from app import blind_review as token_tools

    forged = token_tools.sign_token(
        "other-secret", {"t": "cred", "id": 1, "mid": 1, "rid": 1, "sub": "甲"}
    )
    with pytest.raises(service.BlindReviewError) as denied:
        service.read_material(1, forged)
    assert denied.value.status_code == 403
