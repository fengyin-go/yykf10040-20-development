"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import equipment_shift, resource

# 固定路径的设备占用接口必须排在通用资源路由之前，否则会被
# `/api/{module}/{entry_id}` 抢先匹配。
ROUTERS = [equipment_shift, resource]
