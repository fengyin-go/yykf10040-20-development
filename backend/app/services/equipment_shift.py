"""设备占用与交接回执的领域服务：列表展示、导出和动作分派。

动作按钮全部转交给 `app.services.handoff` 里的写事务，基类只负责查询、
分页和导出，避免同一段占用的状态在两条代码路径里被改两次。
"""
from __future__ import annotations

from typing import Any

from app.services import handoff
from app.services import occupancy as occ
from app.services.base import BaseModuleService


class EquipmentOccupancyService(BaseModuleService):
    MODULE = occ.OCCUPANCY_MODULE
    ENTITY = "设备占用"
    OPERATION_TERM = "办理交接"
    ACTION_HOLD = None
    STATUS_FIELD = "状态"
    LIST_FIELDS = [
        "设备编号", "设备名称", "班次名称", "班次日期", "开始时刻", "结束时刻",
        "占用类型", "凭据编号", "开工状态", "交班状态", "班组登记编号",
    ]
    REQUIRED_FIELDS = ["设备编号", "班次名称", "班次日期", "开始时刻", "结束时刻"]
    STATUS_ORDER = ["占用中", "已预约", "已交班", "已释放", "已取消"]
    ACTION_RULES = {}
    NEGATIVE_ACTIONS = []

    def create_entry(self, values: dict[str, Any]):
        result = handoff.register_occupancy(dict(values))
        if not result.get("ok"):
            return None, [str(result.get("message", "登记失败"))]
        return result.get("entry"), []

    def _with_days(self, row: dict[str, Any]) -> dict[str, Any]:
        view = occ.occupancy_view(row)
        return {
            "设备编号": view["设备编号"],
            "班次名称": view["班次名称"],
            "班次日期": occ.resolve_day(view["班次日期"], view["设备编号"]).isoformat(),
            "开始时刻": view["开始时刻"],
            "结束时刻": view["结束时刻"],
            "凭据编号": view["凭据编号"],
        }

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        """把占用记录上的按钮动作转成交接动作，回写同一份持久状态。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        payload = self._with_days(entry)
        payload["原号"] = occ.clean(entry.get("交班原号"))
        if action == "办理交班":
            result = handoff.handover(payload)
        elif action in ("交班答复接收", "交班答复失败"):
            result = handoff.reply({
                **payload,
                "结果": "失败" if action == "交班答复失败" else "接收",
            })
        elif action == "办理接班":
            result = handoff.takeover(payload)
        elif action == "核销开工权":
            result = handoff.verify(payload)
        elif action == "实际开工":
            result = handoff.start(payload)
        elif action == "登记后续预约":
            result = handoff.register_reservation({
                "设备编号": payload["设备编号"],
                "班次日期": payload["班次日期"],
                "开始时刻": payload["开始时刻"],
                "结束时刻": payload["结束时刻"],
                "班次名称": payload["班次名称"],
                "占用类型": occ.RESERVE,
            })
        else:
            return None, f"动作「{action}」不属于设备占用可执行范围"
        if not result.get("ok"):
            return None, str(result.get("message", "操作失败"))
        fresh = self.get_entry(entry_id) or entry
        return occ.occupancy_view(fresh), str(result.get("message", ""))


class ShiftHandoffService(BaseModuleService):
    MODULE = occ.HANDOFF_MODULE
    ENTITY = "交接回执"
    OPERATION_TERM = "回写回执"
    ACTION_HOLD = None
    STATUS_FIELD = "状态"
    LIST_FIELDS = [
        "原号", "动作", "状态", "凭据编号", "设备编号", "设备名称",
        "交班班次", "接收班次", "交班班段", "接收班段", "班组登记编号",
    ]
    REQUIRED_FIELDS = ["原号", "动作"]
    STATUS_ORDER = [
        "交班处理中", "交班已完成", "交班失败", "已接收", "冲突", "失败",
        "已核销", "核销失败",
    ]
    ACTION_RULES = {}
    NEGATIVE_ACTIONS = []

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        items, total = super().list_entries(
            filters=filters, keyword=keyword, status=status, page=page, size=size)
        return [occ.receipt_view(row) for row in items], total

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        payload = {
            "原号": occ.clean(entry.get("原号")),
            "凭据编号": occ.clean(entry.get("凭据编号")),
            "设备编号": occ.clean(entry.get("设备编号")),
            "班次名称": occ.clean(entry.get("接收班次")),
            "接收班段": occ.clean(entry.get("接收班段")),
        }
        if action == "重试答复":
            result = handoff.retry(payload)
        elif action == "重新核销":
            result = handoff.verify(payload)
        else:
            return None, f"动作「{action}」不属于交接回执可执行范围"
        if not result.get("ok"):
            return None, str(result.get("message", "操作失败"))
        return occ.receipt_view(entry), str(result.get("message", ""))


__all__ = ["EquipmentOccupancyService", "ShiftHandoffService"]
