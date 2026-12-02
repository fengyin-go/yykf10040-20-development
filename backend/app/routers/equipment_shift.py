"""设备占用 / 班次交接接口：查询、登记、交班、接班、核销与重试。

全部动作都在 `app.services.handoff` 的写事务里完成，路由层只做参数解包。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.services import handoff
from app.services import occupancy as occ
from app.store import store

router = APIRouter(prefix="/api/equipment-shift", tags=["设备占用与班次交接"])


def _body(payload: dict[str, Any]) -> dict[str, Any]:
    """兼容 `{values: {...}}` 与直接平铺两种提交方式。"""
    merged: dict[str, Any] = {}
    values = payload.get("values")
    if isinstance(values, dict):
        merged.update(values)
    merged.update({key: value for key, value in payload.items()
                   if key != "values" and value is not None})
    return merged


@router.get("/occupancy", response_model=dict)
def query_occupancy(
    设备编号: str = "",
    班次日期: str = "",
    开始时刻: str = "",
    结束时刻: str = "",
    班次名称: str = "",
    检索日期: str = "",
) -> dict[str, Any]:
    """按设备编号和接班时段查上一个占用班，返回可交给班组登记的占用凭据。"""
    return occ.lookup({
        "设备编号": 设备编号,
        "班次日期": 班次日期,
        "开始时刻": 开始时刻,
        "结束时刻": 结束时刻,
        "班次名称": 班次名称,
        "检索日期": 检索日期,
    })


@router.get("/status", response_model=dict)
def query_status(
    设备编号: str = "",
    班次日期: str = "",
    开始时刻: str = "",
    结束时刻: str = "",
    班次名称: str = "",
) -> dict[str, Any]:
    """查询该班次是否已有后续预约，以及现在是否具备真实开工资格。"""
    return occ.shift_status({
        "设备编号": 设备编号,
        "班次日期": 班次日期,
        "开始时刻": 开始时刻,
        "结束时刻": 结束时刻,
        "班次名称": 班次名称,
    })


@router.post("/occupancy", response_model=dict)
def register_occupancy(payload: dict[str, Any]) -> dict[str, Any]:
    return handoff.register_occupancy(_body(payload))


@router.post("/reservations", response_model=dict)
def register_reservation(payload: dict[str, Any]) -> dict[str, Any]:
    return handoff.register_reservation(_body(payload))


@router.post("/handover", response_model=dict)
def handover(payload: dict[str, Any]) -> dict[str, Any]:
    return handoff.handover(_body(payload))


@router.post("/takeover", response_model=dict)
def takeover(payload: dict[str, Any]) -> dict[str, Any]:
    return handoff.takeover(_body(payload))


@router.post("/reply", response_model=dict)
def reply(payload: dict[str, Any]) -> dict[str, Any]:
    return handoff.reply(_body(payload))


@router.post("/retry", response_model=dict)
def retry(payload: dict[str, Any]) -> dict[str, Any]:
    return handoff.retry(_body(payload))


@router.post("/verify", response_model=dict)
def verify(payload: dict[str, Any]) -> dict[str, Any]:
    return handoff.verify(_body(payload))


@router.post("/start", response_model=dict)
def start(payload: dict[str, Any]) -> dict[str, Any]:
    return handoff.start(_body(payload))


@router.get("/receipts", response_model=dict)
def receipts(
    凭据编号: str = "",
    原号: str = "",
    设备编号: str = "",
    动作: str = "",
) -> dict[str, Any]:
    """按凭据编号或原号回读交接回执；重复提交后仍能看到首张回执。"""
    rows = [
        row for row in store.rows("shift_handoff")
        if (not 凭据编号 or occ.clean(row.get("凭据编号")) == occ.clean(凭据编号))
        and (not 原号 or occ.clean(row.get("原号")) == occ.clean(原号))
        and (not 设备编号 or occ.same_text(row.get("设备编号"), 设备编号))
        and (not 动作 or row.get("动作") == 动作)
    ]
    return {"ok": True, "items": [occ.receipt_view(row) for row in rows], "total": len(rows)}
