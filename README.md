# 施工作业日志台

施工员、监理和项目经理协同填报每日作业日志、核对工序验收、追踪材料进场与设备调度。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/equipment_shift.py  设备占用/交接专用接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/occupancy.py 时段归一化、重合判断、开工资格
│   ├── app/services/handoff.py  交班/接班/核销写事务
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 作业日志 | `daily_log` | 日志 | 施工日期、施工部位、作业内容 |
| 材料进场 | `material_in` | 材料进场 | 材料名称、规格型号、进场数量 |
| 设备调度 | `equipment` | 设备 | 设备名称、设备型号、设备编号、当前占用凭据、下一段开工权、待办 |
| 设备占用 | `device_occupancy` | 占用 | 设备编号、班次名称、班次日期、接班时段、凭据编号、开工状态 |
| 交接回执 | `shift_handoff` | 交接回执 | 原号、动作、状态、凭据编号、交班班段、接收班段 |
| 工序验收 | `inspection` | 工序验收 | 工序名称、验收日期、验收结果 |
| 安全检查 | `safety` | 安全检查 | 检查日期、检查部位、隐患描述 |
| 班组登记 | `worker` | 班组 | 班组名称、值班日期、出勤人数 |
| 砼浇筑记录 | `concrete` | 砼浇筑 | 浇筑部位、浇筑方量、配合比编号 |
| 钢筋验收 | `rebar` | 钢筋验收 | 验收部位、规格等级、绑扎间距 |
| 模板拆除 | `formwork` | 模板拆除 | 拆除部位、浇筑日期、养护天数 |
| 检测报告 | `test_report` | 检测报告 | 报告编号、检测项目、检测结果 |
| 变更签证 | `change_order` | 变更签证 | 变更内容、变更原因、工程量增减 |
| 气象观测 | `weather_log` | 气象观测 | 观测时间、温度读数、风速等级 |
| 余料退场 | `material_out` | 余料退场 | 材料名称、退场数量、退场原因 |
| 节点计划 | `milestone` | 节点计划 | 节点名称、计划日期、实际日期 |
| 现场影像 | `photo_log` | 现场影像 | 拍摄日期、拍摄部位、影像描述 |
| 分包管理 | `subcontractor` | 分包管理 | 分包单位、承包范围、进场日期 |
| 工器具领用 | `tooling` | 工器具 | 工具名称、规格型号、领用数量 |
| 止水节点 | `water_stop` | 止水节点 | 节点部位、止水材料、施工日期 |
| 整改记录 | `rectify` | 整改记录 | 整改事项、责任班组、整改期限 |
| 竣工移交 | `completion` | 竣工移交 | 移交项目、移交日期、接收单位 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。

## 设备占用与班次交接

调度员在设备调度、设备占用、交接回执三个工作台使用同一组时段规则：

- **查上一个占用班**：`GET /api/equipment-shift/occupancy?设备编号=Q7&班次日期=本日&开始时刻=18:30&结束时刻=19:00&班次名称=甲班`
  返回上一个占用班和一份可交给班组登记的**占用凭据**；只有同设备、同日期且时段真实重合才计冲突，
  同名但不同日期的班次单独列出（`班次日期` 支持 `本日` / `次日` / `YYYY-MM-DD`）。
- **查开工资格与后续预约**：`GET /api/equipment-shift/status?设备编号=Q7&班次日期=本日&开始时刻=19:00&结束时刻=19:30&班次名称=乙班`
- **交接动作**：`POST /api/equipment-shift/handover|takeover|reply|retry|verify|start`，
  载荷都可直接平铺或放进 `values`。回执按 `原号` 幂等，重复提交只保留首张回执；
  `retry` 用原号回读真正落库的接收班段。
- `POST /api/equipment-shift/reservations` 登记后续预约，`POST /api/equipment-shift/occupancy` 登记占用。
- 同一段真实占用只允许一个班取得开工权；前一班未交割（交班处理中/交班失败/接班冲突）时不得实际开工。
- 写事务横跨设备占用、交接回执、设备调度与班组登记（`app/store.py` 的 `transaction`），
  交班与接班在同一份快照里校验，避免把同一段时段批给两个班。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
