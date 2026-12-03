"""盲审授权领域服务：派发、领取凭证、脱敏读取、意见回执与结论待审清单。

评审材料一律按“稿件 id + 领取凭证”定位：稿件编号可以在不同项目里重复，
因此编号或项目名都不能单独作为读取依据。凭证里同时绑定稿件、轮次、版本和
评审员，改派后旧凭证会被收回并因版本变化而失效。
"""
from __future__ import annotations

import hashlib
import secrets
from typing import Any
from urllib.parse import quote

from app import blind_review as token_tools
from app.store import BLIND_REVIEW_STATE_KEY, store

ROUND_OPEN = "进行中"
ROUND_REASSIGNED = "已改派"
ROUND_CLOSED = "已结束"
OPINION_ACCEPTED = "已受理"
OPINION_SIGNED = "已审签"
MANUSCRIPT_OPEN = "盲审中"


class BlindReviewError(Exception):
    """盲审流程中的业务拒绝。"""

    def __init__(self, message: str, *, status_code: int = 400, revoked: bool = False):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.revoked = revoked


def _new_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _find(rows: list[dict[str, Any]], row_id: Any) -> dict[str, Any] | None:
    return next((row for row in rows if row.get("id") == row_id), None)


def _state() -> dict[str, Any]:
    state = store.rows(BLIND_REVIEW_STATE_KEY)
    if not isinstance(state, dict):
        state = {}
    for key, factory in (
        ("manuscripts", list),
        ("rounds", list),
        ("credentials", list),
        ("opinions", list),
        ("receipts", list),
    ):
        if not isinstance(state.get(key), list):
            state[key] = factory()
    if not state.get("secret"):
        state["secret"] = secrets.token_hex(32)
    return state


def _manuscript(state: dict[str, Any], manuscript_id: int) -> dict[str, Any]:
    manuscript = _find(state["manuscripts"], manuscript_id)
    if manuscript is None:
        raise BlindReviewError(f"稿件 {manuscript_id} 不存在或未进入盲审", status_code=404)
    return manuscript


def _open_round(state: dict[str, Any], manuscript: dict[str, Any]) -> dict[str, Any] | None:
    return next(
        (
            row
            for row in state["rounds"]
            if row.get("manuscript_id") == manuscript["id"]
            and row.get("轮次") == manuscript.get("当前轮次")
            and row.get("状态") == ROUND_OPEN
        ),
        None,
    )


def _round_of(state: dict[str, Any], round_id: Any) -> dict[str, Any] | None:
    return _find(state["rounds"], round_id)


def _credential_record(state: dict[str, Any], token: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """校验令牌签名并找回凭证记录。凭证必须是系统签发过的那一张。"""
    try:
        payload = token_tools.verify_token(state["secret"], token)
    except token_tools.TokenError as error:
        raise BlindReviewError(str(error), status_code=403) from error
    if payload.get("t") != "cred":
        raise BlindReviewError("该令牌不是领取凭证", status_code=403)
    record = next(
        (row for row in state["credentials"] if row.get("token") == token), None
    )
    if record is None:
        raise BlindReviewError("领取凭证不存在或不是本系统签发", status_code=403)
    if record.get("id") != payload.get("id") or record.get("评审员") != payload.get("sub"):
        raise BlindReviewError("领取凭证与持有人不匹配", status_code=403)
    return record, payload


def _authorize(
    state: dict[str, Any],
    token: str | None,
    *,
    manuscript_id: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    """只接受本人、有效且绑定当前稿件版本/轮次的领取凭证。"""
    if not token:
        raise BlindReviewError("缺少领取凭证，无法读取或提交", status_code=401)
    credential, payload = _credential_record(state, token)
    if payload.get("mid") != credential.get("manuscript_id"):
        raise BlindReviewError("领取凭证的稿件绑定与登记不一致", status_code=403)
    if credential.get("收回时间"):
        raise BlindReviewError(
            f"领取凭证已被收回（{credential.get('收回原因') or '改派'}），不能继续读取或提交",
            status_code=403,
            revoked=True,
        )
    round_row = _round_of(state, credential.get("round_id"))
    if round_row is None or round_row.get("状态") != ROUND_OPEN:
        raise BlindReviewError("本轮评审已结束，凭证不可再用于读取或提交", status_code=403)
    manuscript = _manuscript(state, int(credential.get("manuscript_id", 0)))
    if manuscript_id is not None and manuscript["id"] != manuscript_id:
        raise BlindReviewError("领取凭证与所读稿件不匹配，拒绝越权读取", status_code=403)
    if round_row.get("manuscript_id") != manuscript["id"]:
        raise BlindReviewError("领取凭证的评审轮次与稿件不一致", status_code=403)
    if manuscript.get("当前轮次") != round_row.get("轮次"):
        raise BlindReviewError("稿件已进入新一轮评审，旧凭证不可继续使用", status_code=403)
    if credential.get("版本") != manuscript.get("版本"):
        raise BlindReviewError("稿件版本已更新，旧凭证不能读取替换件", status_code=403)
    token_version = token_tools.credential_version(payload)
    if token_version is not None and token_version != manuscript.get("版本"):
        raise BlindReviewError("领取凭证绑定的稿件版本已失效，不能读取替换件", status_code=403)
    if payload.get("rid") != round_row["id"]:
        raise BlindReviewError("领取凭证与评审轮次不匹配", status_code=403)
    if payload.get("sub") != credential.get("评审员"):
        raise BlindReviewError("领取凭证不属于当前评审员", status_code=403)
    return credential, round_row, manuscript, payload


def _sanitized(manuscript: dict[str, Any], *, include_attachment: bool = False) -> dict[str, Any]:
    return token_tools.sanitize_manuscript(
        manuscript, include_attachment=include_attachment
    )


def _round_view(round_row: dict[str, Any] | None) -> dict[str, Any] | None:
    if round_row is None:
        return None
    return {
        "id": round_row.get("id"),
        "轮次": round_row.get("轮次"),
        "评审员": round_row.get("评审员"),
        "状态": round_row.get("状态"),
        "创建时间": round_row.get("创建时间"),
        "结束时间": round_row.get("结束时间"),
    }


def _credential_view(credential: dict[str, Any]) -> dict[str, Any]:
    """凭证状态视图；不返回令牌本身，避免在列表页泄露可用的领取凭证。"""
    return {
        "id": credential.get("id"),
        "轮次": credential.get("轮次"),
        "评审员": credential.get("评审员"),
        "稿件编号": credential.get("稿件编号"),
        "项目": credential.get("项目"),
        "版本": credential.get("版本"),
        "签发时间": credential.get("签发时间"),
        "收回时间": credential.get("收回时间"),
        "收回原因": credential.get("收回原因"),
        "已收回": bool(credential.get("收回时间")),
    }


def _opinion_view(opinion: dict[str, Any], *, consumable: bool, reason: str = "") -> dict[str, Any]:
    view = {
        "id": opinion.get("id"),
        "稿件编号": opinion.get("稿件编号"),
        "项目": opinion.get("项目"),
        "轮次": opinion.get("轮次"),
        "评审员": opinion.get("评审员"),
        "版本": opinion.get("版本"),
        "内容": opinion.get("内容"),
        "提交时间": opinion.get("提交时间"),
        "状态": opinion.get("状态"),
        "结论编号": opinion.get("结论编号"),
        "可审签": consumable,
    }
    if reason:
        view["说明"] = reason
    return view


# ---------------------------------------------------------------- 查询与读取


def list_manuscripts() -> dict[str, Any]:
    state = _state()
    items = []
    for manuscript in state["manuscripts"]:
        open_round = _open_round(state, manuscript)
        view = _sanitized(manuscript)
        view.pop("附件内容", None)
        view["有附件"] = bool(manuscript.get("附件内容"))
        view["当前评审员"] = open_round.get("评审员") if open_round else None
        view["当前轮次"] = manuscript.get("当前轮次", 0)
        view["评审员已领取凭证"] = bool(
            open_round and any(
                row.get("round_id") == open_round.get("id") and not row.get("收回时间")
                for row in state["credentials"]
            )
        )
        view["轮次数量"] = sum(
            1 for row in state["rounds"] if row.get("manuscript_id") == manuscript["id"]
        )
        items.append(view)
    return {"items": items, "total": len(items)}


def get_manuscript(manuscript_id: int) -> dict[str, Any]:
    state = _state()
    manuscript = _manuscript(state, manuscript_id)
    view = _sanitized(manuscript)
    view["轮次"] = [
        _round_view(row)
        for row in state["rounds"]
        if row.get("manuscript_id") == manuscript["id"]
    ]
    return view


def find_manuscript(number: str, project: str | None = None) -> dict[str, Any]:
    state = _state()
    matches = [
        row
        for row in state["manuscripts"]
        if str(row.get("稿件编号")) == str(number)
        and (project is None or str(row.get("项目")) == str(project))
    ]
    if not matches:
        raise BlindReviewError(f"没有找到稿件 {number}", status_code=404)
    if len(matches) > 1:
        raise BlindReviewError(
            f"稿件编号 {number} 对应多份稿件，必须同时指定项目", status_code=409
        )
    return _sanitized(matches[0], include_attachment=False)


def read_material(manuscript_id: int, token: str | None) -> dict[str, Any]:
    state = _state()
    credential, round_row, manuscript, payload = _authorize(
        state, token, manuscript_id=manuscript_id
    )
    return {
        "ok": True,
        "message": (
            f"已按领取凭证开放稿件 {manuscript['稿件编号']}"
            f"（{manuscript['项目']} {manuscript['版本']}）的脱敏材料"
        ),
        "评审员": payload.get("sub"),
        "稿件": _sanitized(manuscript, include_attachment=True),
        "轮次": _round_view(round_row),
        "凭证": _credential_view(credential),
    }


def read_attachment(manuscript_id: int, token: str | None) -> tuple[str, str, dict[str, Any]]:
    """返回（文件名、脱敏后的正文、凭证视图）。下载结果同样不得含作者信息。"""
    state = _state()
    credential, round_row, manuscript, payload = _authorize(
        state, token, manuscript_id=manuscript_id
    )
    author = token_tools.author_of(manuscript)
    content = token_tools.redact_text(manuscript.get("附件内容", ""), author)
    filename = token_tools.redact_text(
        manuscript.get("附件文件名") or f"R{manuscript['稿件编号']}-{manuscript['版本']}.txt",
        author,
    )
    header = {
        "X-Blind-Reviewer": quote(str(payload.get("sub")), safe=""),
        "X-Manuscript-Version": str(manuscript.get("版本")),
        "X-Author-Redacted": "true",
    }
    return str(filename), str(content), header


def credential_status(token: str | None) -> dict[str, Any]:
    """专供旧页面复查：即使凭证已收回，也返回可读的状态。"""
    state = _state()
    if not token:
        raise BlindReviewError("缺少领取凭证", status_code=400)
    try:
        payload = token_tools.verify_token(state["secret"], token)
    except token_tools.TokenError as error:
        raise BlindReviewError(str(error), status_code=400) from error
    if payload.get("t") != "cred":
        raise BlindReviewError("该令牌不是领取凭证", status_code=400)
    credential = next(
        (row for row in state["credentials"] if row.get("token") == token), None
    )
    if credential is None:
        raise BlindReviewError("领取凭证不存在或不是本系统签发", status_code=404)
    round_row = _round_of(state, credential.get("round_id"))
    manuscript = _find(state["manuscripts"], credential.get("manuscript_id"))
    revoked = bool(credential.get("收回时间"))
    round_open = bool(round_row and round_row.get("状态") == ROUND_OPEN)
    version_matches = bool(
        manuscript and credential.get("版本") == manuscript.get("版本")
    )
    same_round = bool(
        manuscript
        and round_row
        and manuscript.get("当前轮次") == round_row.get("轮次")
    )
    valid = not revoked and round_open and version_matches and same_round
    if revoked:
        message = f"此前领取凭证已于 {credential.get('收回时间')} 被收回（{credential.get('收回原因')}）"
    elif not round_open:
        message = "此前领取凭证所属轮次已结束"
    elif manuscript and not version_matches:
        message = "稿件已更新版本，此前领取凭证已不可用于读取替换件"
    elif not same_round:
        message = "稿件已进入新一轮评审，此前领取凭证已失效"
    else:
        message = "领取凭证有效"
    return {
        "valid": valid,
        "已收回": revoked,
        "收回时间": credential.get("收回时间"),
        "收回原因": credential.get("收回原因"),
        "评审员": credential.get("评审员"),
        "轮次": credential.get("轮次"),
        "稿件编号": credential.get("稿件编号"),
        "项目": credential.get("项目"),
        "凭证版本": credential.get("版本"),
        "稿件当前版本": manuscript.get("版本") if manuscript else None,
        "轮次状态": round_row.get("状态") if round_row else None,
        "说明": message,
    }


def list_rounds(manuscript_id: int | None = None) -> dict[str, Any]:
    state = _state()
    items = []
    for round_row in state["rounds"]:
        if manuscript_id is not None and round_row.get("manuscript_id") != manuscript_id:
            continue
        manuscript = _find(state["manuscripts"], round_row.get("manuscript_id"))
        view = _round_view(round_row)
        view["manuscript_id"] = round_row.get("manuscript_id")
        view["稿件编号"] = manuscript.get("稿件编号") if manuscript else None
        view["项目"] = manuscript.get("项目") if manuscript else None
        items.append(view)
    return {"items": items, "total": len(items)}


def list_credentials() -> dict[str, Any]:
    state = _state()
    return {
        "items": [_credential_view(row) for row in state["credentials"]],
        "total": len(state["credentials"]),
    }


# ---------------------------------------------------------------- 派发与改派


def _issue_round(
    state: dict[str, Any],
    manuscript: dict[str, Any],
    reviewer: str,
    *,
    round_number: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    round_row = {
        "id": _new_id(state["rounds"]),
        "manuscript_id": manuscript["id"],
        "轮次": round_number,
        "评审员": reviewer,
        "状态": ROUND_OPEN,
        "创建时间": token_tools.now_iso(),
        "结束时间": None,
    }
    state["rounds"].append(round_row)
    credential_id = _new_id(state["credentials"])
    credential = token_tools.issue_credential(
        state["secret"], credential_id, round_row, manuscript
    )
    credential["轮次"] = round_number
    credential["稿件编号"] = manuscript.get("稿件编号")
    credential["项目"] = manuscript.get("项目")
    state["credentials"].append(credential)
    manuscript["当前轮次"] = round_number
    manuscript["状态"] = MANUSCRIPT_OPEN
    return round_row, credential


def assign(manuscript_id: int, reviewer: str) -> dict[str, Any]:
    reviewer = (reviewer or "").strip()
    if not reviewer:
        raise BlindReviewError("必须指定评审员", status_code=400)
    with store.edit(BLIND_REVIEW_STATE_KEY):
        state = _state()
        manuscript = _manuscript(state, manuscript_id)
        existing = _open_round(state, manuscript)
        if existing is not None:
            raise BlindReviewError(
                f"稿件 {manuscript['稿件编号']}（{manuscript['项目']}）已派给{existing['评审员']}，"
                "如需换人请从旧会话改派",
                status_code=409,
            )
        round_number = max(
            (
                int(row.get("轮次", 0))
                for row in state["rounds"]
                if row.get("manuscript_id") == manuscript["id"]
            ),
            default=0,
        ) + 1
        round_row, credential = _issue_round(
            state, manuscript, reviewer, round_number=round_number
        )
        view = _sanitized(manuscript)
        view["当前评审员"] = reviewer
        return {
            "ok": True,
            "message": (
                f"已把稿件 {manuscript['稿件编号']}（{manuscript['项目']} {manuscript['版本']}）"
                f"第{round_number}轮派给{reviewer}，领取凭证已签发"
            ),
            "entry": view,
            "轮次": _round_view(round_row),
            "评审员": reviewer,
            "credential": credential["token"],
            "credential_id": credential["id"],
        }


def reassign(
    manuscript_id: int,
    reviewer: str,
    acting_credential: str | None,
    *,
    new_attachment: str | None = None,
) -> dict[str, Any]:
    """由当前评审员从旧会话改派。旧凭证收回，稿件生成替换件并升版。"""
    reviewer = (reviewer or "").strip()
    if not reviewer:
        raise BlindReviewError("必须指定新的评审员", status_code=400)
    with store.edit(BLIND_REVIEW_STATE_KEY):
        state = _state()
        manuscript = _manuscript(state, manuscript_id)
        old_credential, old_round, _, acting_payload = _authorize(
            state, acting_credential, manuscript_id=manuscript_id
        )
        if reviewer == acting_payload.get("sub"):
            raise BlindReviewError("改派对象不能是当前评审员本人", status_code=400)
        now = token_tools.now_iso()
        old_round["状态"] = ROUND_REASSIGNED
        old_round["结束时间"] = now
        revoked = [old_credential]
        for credential in state["credentials"]:
            if (
                credential.get("round_id") == old_round["id"]
                and not credential.get("收回时间")
            ):
                credential["收回时间"] = now
                credential["收回原因"] = (
                    f"稿件 {manuscript['稿件编号']}（{manuscript['项目']}）改派给{reviewer}"
                )
                if credential is not old_credential:
                    revoked.append(credential)
        old_version = manuscript.get("版本")
        new_version = _next_version(old_version)
        manuscript["版本"] = new_version
        manuscript["附件文件名"] = f"R{manuscript['稿件编号']}-结论稿-{new_version}.txt"
        manuscript["附件内容"] = (
            new_attachment
            if new_attachment is not None
            else (
                f"稿件编号：{manuscript['稿件编号']}\n版本：{new_version}\n"
                f"项目：{manuscript['项目']}\n作者：{token_tools.author_of(manuscript)}\n"
                "替换件：已按新一轮盲审意见更新附件内容。\n"
            )
        )
        round_number = max(
            (
                int(row.get("轮次", 0))
                for row in state["rounds"]
                if row.get("manuscript_id") == manuscript["id"]
            ),
            default=0,
        ) + 1
        new_round, new_credential = _issue_round(
            state, manuscript, reviewer, round_number=round_number
        )
        view = _sanitized(manuscript)
        view["当前评审员"] = reviewer
        return {
            "ok": True,
            "message": (
                f"稿件 {manuscript['稿件编号']} 已从第{old_round['轮次']}轮的{old_round['评审员']}"
                f"改派给{reviewer}，旧领取凭证已收回，替换件升版为 {new_version}"
            ),
            "entry": view,
            "旧轮次": _round_view(old_round),
            "新轮次": _round_view(new_round),
            "评审员": reviewer,
            "credential": new_credential["token"],
            "credential_id": new_credential["id"],
            "已收回凭证": [_credential_view(row) for row in revoked],
            "旧版本": old_version,
            "新版本": new_version,
        }


def _next_version(version: str | None) -> str:
    text = str(version or "V1")
    if text.startswith("V") and "." in text:
        head, _, tail = text.partition(".")
        try:
            return f"{head}.{int(tail) + 1}"
        except ValueError:
            return f"{text}.1"
    if text.startswith("V") and text[1:].isdigit():
        return f"{text}.1"
    return f"{text}.1"


# ---------------------------------------------------------------- 意见提交


def submit_opinion(
    manuscript_id: int,
    content: str,
    *,
    credential: str | None,
    receipt: str | None = None,
) -> dict[str, Any]:
    state = _state()
    if receipt:
        return _replay_receipt(state, manuscript_id, receipt)
    content = (content or "").strip()
    if not content:
        raise BlindReviewError("评审意见不能为空", status_code=400)
    credential_row, round_row, manuscript, payload = _authorize(
        state, credential, manuscript_id=manuscript_id
    )
    reviewer = str(payload.get("sub"))
    existing = next(
        (
            row
            for row in state["opinions"]
            if row.get("round_id") == round_row["id"]
            and row.get("评审员") == reviewer
        ),
        None,
    )
    with store.edit(BLIND_REVIEW_STATE_KEY):
        live = _state()
        live_round = _round_of(live, round_row["id"])
        if live_round is None or live_round.get("状态") != ROUND_OPEN:
            raise BlindReviewError("本轮评审已结束，不能提交意见", status_code=403)
        live_manuscript = _manuscript(live, manuscript_id)
        if live_manuscript.get("版本") != credential_row.get("版本"):
            raise BlindReviewError("稿件版本已更新，旧凭证不能提交意见", status_code=403)
        if existing is not None:
            # 同一轮同一评审员重复提交时返回原回执，不新增意见。
            stored_receipt = next(
                (row for row in live["receipts"] if row.get("opinion_id") == existing["id"]),
                None,
            )
            return {
                "ok": True,
                "message": "本轮意见已提交，返回原提交决定，未新增意见",
                "entry": _opinion_view(existing, consumable=True),
                "回执": stored_receipt.get("token") if stored_receipt else None,
                "重复提交": True,
            }
        opinion = {
            "id": _new_id(live["opinions"]),
            "manuscript_id": manuscript["id"],
            "round_id": round_row["id"],
            "credential_id": credential_row["id"],
            "评审员": reviewer,
            "轮次": round_row["轮次"],
            "版本": credential_row.get("版本"),
            "稿件编号": manuscript.get("稿件编号"),
            "项目": manuscript.get("项目"),
            "结论编号": manuscript.get("结论编号"),
            "conclusion_id": manuscript.get("conclusion_id"),
            "内容": content,
            "提交时间": token_tools.now_iso(),
            "状态": OPINION_ACCEPTED,
        }
        live["opinions"].append(opinion)
        receipt_token = token_tools.sign_token(
            live["secret"],
            {
                "t": "rcpt",
                "oid": opinion["id"],
                "rid": round_row["id"],
                "mid": manuscript["id"],
                "sub": reviewer,
                "h": hashlib.sha256(content.encode("utf-8")).hexdigest()[:16],
            },
        )
        live["receipts"].append(
            {
                "id": _new_id(live["receipts"]),
                "token": receipt_token,
                "opinion_id": opinion["id"],
                "round_id": round_row["id"],
                "manuscript_id": manuscript["id"],
                "评审员": reviewer,
                "签发时间": opinion["提交时间"],
            }
        )
    return {
        "ok": True,
        "message": (
            f"{reviewer} 的评审意见已签收，并同步到结论 "
            f"{opinion['结论编号']} 的本轮待审清单"
        ),
        "entry": _opinion_view(opinion, consumable=True),
        "回执": receipt_token,
        "重复提交": False,
    }


def _replay_receipt(
    state: dict[str, Any], manuscript_id: int, receipt_token: str
) -> dict[str, Any]:
    """原回执重投：只读回原决定，不新建意见、不改变归属轮次。"""
    try:
        payload = token_tools.verify_token(state["secret"], receipt_token)
    except token_tools.TokenError as error:
        raise BlindReviewError(str(error), status_code=403) from error
    if payload.get("t") != "rcpt":
        raise BlindReviewError("该令牌不是意见回执", status_code=403)
    record = next(
        (row for row in state["receipts"] if row.get("token") == receipt_token), None
    )
    if record is None:
        raise BlindReviewError("意见回执不存在或不是本系统签发", status_code=404)
    if record.get("manuscript_id") != manuscript_id:
        raise BlindReviewError("意见回执与当前稿件不匹配，拒绝重投", status_code=403)
    opinion = _find(state["opinions"], record.get("opinion_id"))
    if opinion is None:
        raise BlindReviewError("回执对应的原意见已不存在", status_code=404)
    return {
        "ok": True,
        "message": (
            f"该意见已在第{opinion.get('轮次')}轮由{opinion.get('评审员')}提交并受理，"
            "本次重投只返回原决定，不新建意见"
        ),
        "entry": _opinion_view(
            opinion,
            consumable=False,
            reason="回执重投，只读回原决定",
        ),
        "回执": receipt_token,
        "重复提交": True,
        "原决定": opinion.get("状态"),
    }


def list_opinions(
    *, manuscript_id: int | None = None, conclusion_id: int | None = None
) -> dict[str, Any]:
    state = _state()
    items = []
    for opinion in state["opinions"]:
        if manuscript_id is not None and opinion.get("manuscript_id") != manuscript_id:
            continue
        if conclusion_id is not None and opinion.get("conclusion_id") != conclusion_id:
            continue
        manuscript = _find(state["manuscripts"], opinion.get("manuscript_id"))
        open_round = _open_round(state, manuscript) if manuscript else None
        consumable = bool(
            open_round
            and opinion.get("round_id") == open_round.get("id")
            and opinion.get("状态") == OPINION_ACCEPTED
        )
        reason = "" if consumable else "非本轮受理意见，仅作历史记录"
        items.append(_opinion_view(opinion, consumable=consumable, reason=reason))
    return {"items": items, "total": len(items)}


# ---------------------------------------------------------------- 结论待审清单


def conclusion_pending(conclusion_id: int) -> dict[str, Any]:
    state = _state()
    manuscripts = [
        row for row in state["manuscripts"] if row.get("conclusion_id") == conclusion_id
    ]
    if not manuscripts:
        raise BlindReviewError(
            f"结论 {conclusion_id} 没有关联的盲审稿件", status_code=404
        )
    conclusion = store.find("conclusion", conclusion_id)
    pending: list[dict[str, Any]] = []
    signed: list[dict[str, Any]] = []
    history: list[dict[str, Any]] = []
    current_rounds: list[dict[str, Any]] = []
    for manuscript in manuscripts:
        open_round = _open_round(state, manuscript)
        if open_round is not None:
            current_rounds.append(_round_view(open_round))
        for opinion in state["opinions"]:
            if opinion.get("manuscript_id") != manuscript["id"]:
                continue
            is_current = bool(open_round and opinion.get("round_id") == open_round["id"])
            if is_current and opinion.get("状态") == OPINION_ACCEPTED:
                pending.append(_opinion_view(opinion, consumable=True))
            elif is_current and opinion.get("状态") == OPINION_SIGNED:
                signed.append(_opinion_view(opinion, consumable=False, reason="本轮意见已审签"))
            else:
                history.append(
                    _opinion_view(
                        opinion,
                        consumable=False,
                        reason=(
                            f"第{opinion.get('轮次')}轮历史意见，"
                            "不属于本轮授权受理范围，不能用于审签"
                        ),
                    )
                )
    conclusion_view = None
    if conclusion is not None:
        conclusion_view = {
            "id": conclusion.get("id"),
            "结论编号": conclusion.get("结论编号"),
            "关联方案": conclusion.get("关联方案"),
            "负责人": conclusion.get("负责人"),
            "status": conclusion.get("status"),
        }
    return {
        "conclusion_id": conclusion_id,
        "conclusion": conclusion_view,
        "manuscripts": [_sanitized(row) for row in manuscripts],
        "本轮": current_rounds[0] if current_rounds else None,
        "待审意见": pending,
        "已审签意见": signed,
        "历史意见": history,
        "待审数量": len(pending),
        "说明": (
            "只有本轮授权所受理的意见可以用于结论审签；"
            "上一轮及更早的意见仅作为历史记录保留"
        ),
    }


def consume_opinions(
    conclusion_id: int, opinion_ids: list[int]
) -> dict[str, Any]:
    ids = [int(value) for value in opinion_ids]
    with store.edit(BLIND_REVIEW_STATE_KEY):
        state = _state()
        manuscripts = [
            row for row in state["manuscripts"] if row.get("conclusion_id") == conclusion_id
        ]
        if not manuscripts:
            raise BlindReviewError(
                f"结论 {conclusion_id} 没有关联的盲审稿件", status_code=404
            )
        manuscript_ids = {row["id"] for row in manuscripts}
        open_rounds = {
            row["id"]: row
            for row in state["rounds"]
            if row.get("manuscript_id") in manuscript_ids
            and row.get("状态") == ROUND_OPEN
        }
        consumed: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        for opinion_id in ids:
            opinion = _find(state["opinions"], opinion_id)
            if opinion is None:
                rejected.append({"id": opinion_id, "说明": "意见不存在"})
                continue
            if opinion.get("manuscript_id") not in manuscript_ids:
                rejected.append({"id": opinion_id, "说明": "意见不属于该结论的稿件"})
                continue
            manuscript = _find(state["manuscripts"], opinion.get("manuscript_id"))
            current_round = next(
                (
                    row
                    for row in open_rounds.values()
                    if row.get("manuscript_id") == opinion.get("manuscript_id")
                    and row.get("轮次") == manuscript.get("当前轮次")
                ),
                None,
            )
            if current_round is None:
                rejected.append({"id": opinion_id, "说明": "稿件当前没有进行中的授权轮次"})
                continue
            if opinion.get("round_id") != current_round["id"]:
                rejected.append(
                    {
                        "id": opinion_id,
                        "说明": (
                            f"第{opinion.get('轮次')}轮历史意见不属于本轮授权受理范围，"
                            "不能用于审签"
                        ),
                    }
                )
                continue
            if opinion.get("状态") != OPINION_ACCEPTED:
                rejected.append(
                    {"id": opinion_id, "说明": f"意见状态为{opinion.get('状态')}，不可重复审签"}
                )
                continue
            opinion["状态"] = OPINION_SIGNED
            opinion["审签时间"] = token_tools.now_iso()
            consumed.append(_opinion_view(opinion, consumable=False, reason="已审签"))
    message = f"已审签 {len(consumed)} 条本轮意见"
    if rejected:
        message += f"，拒绝 {len(rejected)} 条不属于本轮授权的意见"
    return {
        "ok": bool(consumed) and not rejected,
        "message": message,
        "entry": {"已审签": consumed, "被拒绝": rejected},
    }
