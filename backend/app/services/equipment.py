"""设备调度领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class EquipmentService(BaseModuleService):
    MODULE = "equipment"
    ENTITY = "设备"
    OPERATION_TERM = "确认调度"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "设备名称", "设备型号", "设备编号", "调度时间", "操作人员",
        "当前占用凭据", "下一段开工权", "待办", "登记编号", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["设备名称", "设备型号", "调度时间"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认调度": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
