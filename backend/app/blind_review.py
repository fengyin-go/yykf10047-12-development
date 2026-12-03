"""盲审授权的令牌、脱敏与示例数据。

这个模块只放纯函数和种子构造，不依赖 `app.store`，避免与仓库初始化互相导入。
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
import secrets
from typing import Any

TOKEN_PREFIX = "br"
AUTHOR_MASK = "（作者信息已隐去）"


class TokenError(ValueError):
    """令牌不合法、签名不符或不属于当前评审员。"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _encode(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def _decode(encoded: str) -> dict[str, Any]:
    padding = "=" * (-len(encoded) % 4)
    raw = base64.urlsafe_b64decode(encoded + padding).decode("utf-8")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise TokenError("令牌内容格式不正确")
    return value


def sign_token(secret: str, payload: dict[str, Any]) -> str:
    """签发可离线校验的领取凭证 / 回执令牌。"""
    body = _encode(payload)
    signature = hmac.new(
        secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256
    ).hexdigest()[:32]
    return f"{TOKEN_PREFIX}.{body}.{signature}"


def verify_token(secret: str, token: str) -> dict[str, Any]:
    if not token or not isinstance(token, str):
        raise TokenError("缺少有效令牌")
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
        raise TokenError("令牌格式不正确")
    _, body, signature = parts
    expected = hmac.new(
        secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256
    ).hexdigest()[:32]
    if not hmac.compare_digest(expected, signature):
        raise TokenError("令牌签名校验失败")
    try:
        return _decode(body)
    except Exception as error:  # noqa: BLE001 - 统一成令牌错误
        raise TokenError("令牌内容无法解析") from error


def author_of(manuscript: dict[str, Any]) -> str:
    return str(manuscript.get("作者") or manuscript.get("作者信息") or "").strip()


def redact_text(text: Any, author: str) -> Any:
    if not isinstance(text, str) or not author:
        return text
    return text.replace(author, AUTHOR_MASK)





def sanitize_manuscript(
    manuscript: dict[str, Any], *, include_attachment: bool = False
) -> dict[str, Any]:
    """评审材料视图：永远不返回作者字段，正文中的作者姓名同样隐去。"""
    author = author_of(manuscript)
    hidden_keys = {"作者", "作者信息", "通讯作者", "作者单位"}
    view: dict[str, Any] = {}
    for key, value in manuscript.items():
        if key in hidden_keys:
            continue
        if isinstance(value, str):
            value = redact_text(value, author)
        view[key] = value
    view["盲审"] = True
    if include_attachment:
        view["附件内容"] = redact_text(manuscript.get("附件内容", ""), author)
    return view


def create_state() -> dict[str, Any]:
    """构造带示例场景的盲审状态。

    场景：R6 在“项目甲”里有一份 V1 结论稿，已派给甲；
    另一个“项目乙”也有一份同编号 R6，但版本与附件都不同，尚未分配。
    """
    secret = secrets.token_hex(32)
    manuscript_a = {
        "id": 1,
        "稿件编号": "R6",
        "项目": "项目甲",
        "版本": "V1",
        "conclusion_id": 1,
        "结论编号": "CONC-0001",
        "关联方案": "实验结论样例1",
        "结论摘要": "项目甲 R6 结论稿（V1）：数据完整，结论成立。",
        "作者": "张明",
        "附件文件名": "R6-结论稿-V1.txt",
        "附件内容": "稿件编号：R6\n版本：V1\n项目：项目甲\n作者：张明\n结论：数据完整，结论成立。\n",
        "状态": "盲审中",
        "当前轮次": 1,
        "创建时间": "2026-10-01T09:00:00+08:00",
    }
    manuscript_b = {
        "id": 2,
        "稿件编号": "R6",
        "项目": "项目乙",
        "版本": "V2",
        "conclusion_id": 2,
        "结论编号": "CONC-0002",
        "关联方案": "实验结论样例2",
        "结论摘要": "项目乙 R6 结论稿（V2）：补充了复核数据。",
        "作者": "李强",
        "附件文件名": "R6-结论稿-V2.txt",
        "附件内容": "稿件编号：R6\n版本：V2\n项目：项目乙\n作者：李强\n结论：补充复核数据，结论维持。\n",
        "状态": "盲审中",
        "当前轮次": 0,
        "创建时间": "2026-10-02T09:00:00+08:00",
    }
    round_a = {
        "id": 1,
        "manuscript_id": 1,
        "轮次": 1,
        "评审员": "甲",
        "状态": "进行中",
        "创建时间": "2026-10-01T09:10:00+08:00",
        "结束时间": None,
    }
    credential_a = issue_credential(
        secret, 1, round_a, manuscript_a, "2026-10-01T09:10:00+08:00"
    )
    return {
        "secret": secret,
        "manuscripts": [manuscript_a, manuscript_b],
        "rounds": [round_a],
        "credentials": [credential_a],
        "opinions": [],
        "receipts": [],
    }


def _credential(secret, credential_id, round_row, manuscript, issued_at):
    token = sign_token(
        secret,
        {
            "t": "cred",
            "id": credential_id,
            "mid": manuscript["id"],
            "rid": round_row["id"],
            "sub": round_row["评审员"],
            "ver": manuscript.get("版本"),
        },
    )
    return {
        "id": credential_id,
        "token": token,
        "round_id": round_row["id"],
        "轮次": round_row.get("轮次"),
        "manuscript_id": manuscript["id"],
        "稿件编号": manuscript.get("稿件编号"),
        "项目": manuscript.get("项目"),
        "评审员": round_row["评审员"],
        "版本": manuscript.get("版本"),
        "签发时间": issued_at,
        "收回时间": None,
        "收回原因": None,
    }


def issue_credential(secret, credential_id, round_row, manuscript, issued_at=None):
    return _credential(
        secret, credential_id, round_row, manuscript, issued_at or now_iso()
    )


def credential_version(payload: dict[str, Any]) -> str | None:
    """令牌内绑定的稿件版本；签名一致时以它为准判断凭证是否仍对应当前稿件。"""
    return payload.get("ver")
