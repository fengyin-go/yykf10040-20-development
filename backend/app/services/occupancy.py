"""设备占用与班次时段规则：归一化时段、重合判断、上一个占用班与开工资格。

设备工作台按“设备编号 + 班次日期 + 接班时段”检索上一个占用班；
同名班次跨日期不算重合，只有同一台设备、同一天的真实时间交集才成立。
本模块只读取仓库并提供纯规则，真正改记录的动作在 `handoff.py` 里完成。
"""

from __future__ import annotations

from datetime import date as Date
from datetime import datetime, timedelta
from typing import Any, Iterable
import re

from app.store import store

OCCUPANCY_MODULE = "device_occupancy"
HANDOFF_MODULE = "shift_handoff"
RELATED_MODULES = (OCCUPANCY_MODULE, HANDOFF_MODULE, "equipment", "worker")

OCCUPY = "占用"
RESERVE = "预约"

STATUS_OCCUPYING = "占用中"
STATUS_RESERVED = "已预约"
STATUS_HANDED = "已交班"
STATUS_RELEASED = "已释放"
STATUS_CANCELLED = "已取消"

HANDOVER_NONE = "无"
HANDOVER_PENDING = "交班处理中"
HANDOVER_DONE = "交班已完成"
HANDOVER_FAILED = "交班失败"

TAKEOVER_NONE = "无"
TAKEOVER_RECEIVED = "已接收"
TAKEOVER_PENDING = "处理中"
TAKEOVER_CONFLICT = "冲突"
TAKEOVER_FAILED = "失败"

VERIFY_DONE = "已核销"
VERIFY_FAILED = "核销失败"

RECEIPT_HANDOVER = "交班"
RECEIPT_TAKEOVER = "接班"
RECEIPT_VERIFY = "核销"

START_NONE = "待开工"
START_WAIT = "待前序交割"
START_CONFIRM = "待接班确认"
START_VERIFY = "待调度核销"
START_READY = "可开工"
START_BLOCKED = "禁止开工"
START_DONE = "已开工"

LIVE_STATUSES = {STATUS_OCCUPYING, STATUS_RESERVED}

_DAY_OFFSETS = {
    "today": 0, "本日": 0, "今日": 0, "当天": 0, "当日": 0,
    "tomorrow": 1, "次日": 1, "明日": 1, "第二天": 1, "隔日": 1,
}
_SPAN_RE = re.compile(
    r"(\d{1,2})[:：](\d{2})(?:[:：](\d{2}))?"
    r"\s*(?:-|~|～|—|至|到)\s*"
    r"(\d{1,2})[:：](\d{2})(?:[:：](\d{2}))?"
)


def today() -> Date:
    return Date.today()


def anchor_day(number: Any = "") -> Date:
    """“本日/次日”的基准日：取该设备仍有效占用记录里最早的一天。

    示例数据是固定日期，跟着系统时钟走会让“本日”漂到没有数据的日期；
    以最早的有效班次日期为锚点，同一批数据里的“本日/次日”才稳定可复现。
    """
    dates = []
    for row in store.rows(OCCUPANCY_MODULE):
        if not is_live(row):
            continue
        if clean(number) and not same_text(row.get("设备编号"), number):
            continue
        day = parse_day(row.get("班次日期"))
        if day is not None:
            dates.append(day)
    if not dates:
        for row in store.rows(OCCUPANCY_MODULE):
            day = parse_day(row.get("班次日期"))
            if day is not None and not clean(number):
                dates.append(day)
    return min(dates, default=today())


def is_relative_day(value: Any) -> bool:
    return clean(value).casefold() in _DAY_OFFSETS


def resolve_day(value: Any, number: Any = "") -> Date | None:
    """班次日期归一化；“本日/次日”以该设备的数据锚点日为准。"""
    return parse_day(value, base=anchor_day(number))


def clean(value: Any) -> str:
    return str(value or "").strip()


def same_text(left: Any, right: Any) -> bool:
    return clean(left).casefold() == clean(right).casefold()


def parse_day(value: Any, default: Date | None = None,
              base: Date | None = None) -> Date | None:
    raw = clean(value)
    if not raw:
        return default
    key = raw.casefold()
    if key in _DAY_OFFSETS:
        return (base or today()) + timedelta(days=_DAY_OFFSETS[key])
    for pattern in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d"):
        try:
            return datetime.strptime(raw, pattern).date()
        except ValueError:
            continue
    match = re.match(r"^(\d{1,2})-(\d{1,2})$", raw)
    if match:
        try:
            return Date(today().year, int(match.group(1)), int(match.group(2)))
        except ValueError:
            return default
    return default


def parse_clock(value: Any) -> tuple[int, int] | None:
    raw = clean(value).replace("：", ":")
    if not raw:
        return None
    match = re.search(r"(\d{1,2}):(\d{2})(?::\d{2})?", raw)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
    elif raw.isdigit() and len(raw) in (3, 4):
        padded = raw.zfill(4)
        hour, minute = int(padded[:2]), int(padded[2:])
    else:
        return None
    if 0 <= hour <= 23 and 0 <= minute < 60:
        return hour, minute
    return None


def clock_text(value: Any) -> str:
    parsed = parse_clock(value)
    return f"{parsed[0]:02d}:{parsed[1]:02d}" if parsed else clean(value)


def make_span(day: Date, start: Any, end: Any) -> tuple[datetime, datetime] | None:
    begin = parse_clock(start)
    finish = parse_clock(end)
    if begin is None or finish is None:
        return None
    left = datetime.combine(day, datetime.min.time()).replace(hour=begin[0], minute=begin[1])
    right = datetime.combine(day, datetime.min.time()).replace(hour=finish[0], minute=finish[1])
    if right <= left:
        right += timedelta(days=1)
    return left, right


def row_span(row: dict[str, Any]) -> tuple[datetime, datetime] | None:
    day = parse_day(row.get("班次日期"))
    if day is None:
        return None
    span = make_span(day, row.get("开始时刻"), row.get("结束时刻"))
    if span is not None:
        return span
    match = _SPAN_RE.search(clean(row.get("接班时段")))
    if not match:
        return None
    return make_span(day, f"{match.group(1)}:{match.group(2)}", f"{match.group(4)}:{match.group(5)}")


def span_text(span: tuple[datetime, datetime]) -> str:
    return f"{span[0]:%Y-%m-%d %H:%M}-{span[1]:%H:%M}"


def parse_window_text(value: Any, day: Date) -> tuple[datetime, datetime] | None:
    """解析 `19:00-19:30` 或 `2026-12-01 19:00-19:30` 这类班段文本。"""
    match = _SPAN_RE.search(clean(value))
    if not match:
        return None
    begin = parse_clock(f"{match.group(1)}:{match.group(2)}")
    finish = parse_clock(f"{match.group(4)}:{match.group(5)}")
    if begin is None or finish is None:
        return None
    return make_span(day, begin, finish)


def overlaps(left: tuple[datetime, datetime], right: tuple[datetime, datetime]) -> bool:
    return left[0] < right[1] and right[0] < left[1]


def certificate_id(
    number: Any,
    day: Date,
    span: tuple[datetime, datetime],
    shift: Any = "",
) -> str:
    """一张设备占用凭据只属于一台设备、一个日期、一段真实时间和一个班次。"""
    base = f"OCC-{clean(number)}-{day:%Y%m%d}-{span[0]:%H%M}-{span[1]:%H%M}"
    shift = clean(shift)
    return f"{base}-{shift}" if shift else base


def equipment_row(number: Any) -> dict[str, Any] | None:
    return next(
        (row for row in store.rows("equipment") if same_text(row.get("设备编号"), number)),
        None,
    )


def equipment_info(number: Any) -> dict[str, Any]:
    row = equipment_row(number)
    if row:
        return {
            "设备编号": clean(row.get("设备编号")) or clean(number),
            "设备名称": clean(row.get("设备名称")),
            "设备型号": clean(row.get("设备型号")),
        }
    return {"设备编号": clean(number), "设备名称": "", "设备型号": ""}


def is_live(row: dict[str, Any]) -> bool:
    return clean(row.get("状态")) in LIVE_STATUSES


def device_rows(number: Any) -> list[dict[str, Any]]:
    return [row for row in store.rows(OCCUPANCY_MODULE) if same_text(row.get("设备编号"), number)]


def day_rows(number: Any, day: Date) -> list[dict[str, Any]]:
    return [row for row in device_rows(number) if parse_day(row.get("班次日期")) == day]


def crew_rows(number: Any, day: Date, shift: Any) -> list[dict[str, Any]]:
    return [row for row in day_rows(number, day) if same_text(row.get("班次名称"), shift)]


def overlapping_rows(
    number: Any, span: tuple[datetime, datetime], *, live_only: bool = True
) -> list[dict[str, Any]]:
    found = []
    for row in device_rows(number):
        row_span_value = row_span(row)
        if row_span_value is None:
            continue
        if live_only and not is_live(row):
            continue
        if overlaps(row_span_value, span):
            found.append(row)
    return sorted(found, key=lambda row: row_span(row)[0])


def primary_occupancy(number: Any, span: tuple[datetime, datetime]) -> dict[str, Any] | None:
    candidates = [
        row for row in overlapping_rows(number, span, live_only=True)
        if row.get("占用类型", OCCUPY) == OCCUPY
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda row: row_span(row)[1])


def preceding_occupancy(number: Any, span: tuple[datetime, datetime]) -> dict[str, Any] | None:
    """上一个占用班：优先同设备同时段真实重合，其次取最近结束的前一段占用。"""
    overlapping = primary_occupancy(number, span)
    if overlapping:
        return overlapping
    candidates = []
    for row in device_rows(number):
        if row.get("占用类型", OCCUPY) != OCCUPY:
            continue
        row_span_value = row_span(row)
        if row_span_value is None:
            continue
        if row_span_value[1] <= span[0]:
            candidates.append(row)
    return max(candidates, key=lambda row: row_span(row)[1], default=None)


def receipts(
    action: str,
    *,
    certificate: str | None = None,
    number: str | None = None,
    origin: str | None = None,
    shift: str | None = None,
) -> list[dict[str, Any]]:
    found = []
    for row in store.rows(HANDOFF_MODULE):
        if row.get("动作") != action:
            continue
        if certificate is not None and clean(row.get("凭据编号")) != clean(certificate):
            continue
        if number is not None and not same_text(row.get("设备编号"), number):
            continue
        if origin is not None and clean(row.get("原号")) != clean(origin):
            continue
        if shift is not None and not same_text(row.get("接收班次"), shift):
            continue
        found.append(row)
    return found


def latest(rows: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
    return max(list(rows), key=lambda row: int(row.get("id", 0)), default=None)


def next_free_after(number: Any, after: datetime) -> datetime:
    """从 after 起跳过所有仍在占用的时段（含预约），返回最早可再安排的时刻。"""
    cursor = after
    changed = True
    while changed:
        changed = False
        for row in device_rows(number):
            if not is_live(row):
                continue
            span = row_span(row)
            if span is None:
                continue
            if span[0] <= cursor < span[1]:
                cursor = span[1]
                changed = True
    return cursor


def occupancy_view(row: dict[str, Any]) -> dict[str, Any]:
    span = row_span(row)
    return {
        "id": row.get("id"),
        "设备编号": clean(row.get("设备编号")),
        "设备名称": clean(row.get("设备名称")),
        "班次名称": clean(row.get("班次名称")),
        "班次日期": clean(row.get("班次日期")),
        "开始时刻": clock_text(row.get("开始时刻")),
        "结束时刻": clock_text(row.get("结束时刻")),
        "时段": span_text(span) if span else "",
        "占用类型": clean(row.get("占用类型")) or OCCUPY,
        "状态": clean(row.get("状态")),
        "凭据编号": clean(row.get("凭据编号")),
        "交班状态": clean(row.get("交班状态")) or HANDOVER_NONE,
        "交班原号": clean(row.get("交班原号")),
        "开工状态": clean(row.get("开工状态")) or START_NONE,
        "前序凭据": clean(row.get("前序凭据")),
        "班组登记编号": clean(row.get("班组登记编号")),
        "备注": clean(row.get("备注")),
    }


def receipt_view(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row.get("id"),
        "原号": clean(row.get("原号")),
        "动作": clean(row.get("动作")),
        "状态": clean(row.get("状态")),
        "凭据编号": clean(row.get("凭据编号")),
        "设备编号": clean(row.get("设备编号")),
        "设备名称": clean(row.get("设备名称")),
        "班次名称": clean(row.get("班次名称")),
        "交班班次": clean(row.get("交班班次")),
        "接收班次": clean(row.get("接收班次")),
        "交班班段": clean(row.get("交班班段")),
        "接收班段": clean(row.get("接收班段")),
        "引用原号": clean(row.get("引用原号")),
        "班组登记编号": clean(row.get("班组登记编号")),
        "答复已送达": row.get("答复已送达", True),
        "时间": clean(row.get("时间")),
        "说明": clean(row.get("说明")),
    }


def resolve_window(values: dict[str, Any]) -> dict[str, Any]:
    """把请求里的日期/时刻归一化，返回可直接用于计算的一组值。"""
    raw_date = values.get("班次日期") or values.get("日期") or values.get("检索日期")
    number = clean(values.get("设备编号"))
    day = parse_day(raw_date, base=anchor_day(number))
    if day is None:
        if clean(raw_date):
            raise ValueError("班次日期无法识别，请使用 本日 / 次日 / YYYY-MM-DD")
        day = today()
    raw_start = values.get("开始时刻") or values.get("开始时间")
    raw_end = values.get("结束时刻") or values.get("结束时间")
    if not clean(raw_start):
        raise ValueError("缺少开始时刻")
    if not clean(raw_end):
        raise ValueError("缺少结束时刻")
    span = make_span(day, raw_start, raw_end)
    if span is None:
        raise ValueError("开始/结束时刻无法识别，请使用 HH:MM")
    number = clean(values.get("设备编号"))
    if not number:
        raise ValueError("缺少设备编号")
    return {
        "设备编号": number,
        "班次日期": day,
        "开始时刻": clock_text(raw_start),
        "结束时刻": clock_text(raw_end),
        "时段": span,
        "班次名称": clean(values.get("班次名称") or values.get("班组名称")),
    }


def lookup(values: dict[str, Any]) -> dict[str, Any]:
    """按时段筛选的设备占用查询，并给出一份可交给班组登记的占用凭据。"""
    try:
        spec = resolve_window(values)
    except ValueError as error:
        return {"ok": False, "message": str(error)}
    number, day, span, shift = spec["设备编号"], spec["班次日期"], spec["时段"], spec["班次名称"]
    device = equipment_info(number)

    overlapping = overlapping_rows(number, span, live_only=True)
    previous = preceding_occupancy(number, span)
    certificate = (
        clean(previous.get("凭据编号"))
        if previous is not None and previous.get("占用类型", OCCUPY) == OCCUPY
        else ""
    )
    certificate_source = "上一个占用班"
    if not certificate:
        # 没有前序占用时，按本时段给班组发一张待登记凭据。
        certificate = certificate_id(number, day, span, shift)
        certificate_source = "按时段新发"

    same_date = []
    for row in day_rows(number, day):
        if shift and not same_text(row.get("班次名称"), shift):
            continue
        row_span_value = row_span(row)
        same_date.append({
            **occupancy_view(row),
            "同日": True,
            "自身": True,
            "重合": False,
        })
    other_dates = []
    if shift:
        for row in device_rows(number):
            row_day = parse_day(row.get("班次日期"))
            if row_day == day or not same_text(row.get("班次名称"), shift):
                continue
            row_span_value = row_span(row)
            other_dates.append({
                **occupancy_view(row),
                "同日": False,
                "重合": False,
            })

    conflicts = [
        occupancy_view(row) for row in overlapping
        if not shift or not same_text(row.get("班次名称"), shift)
    ]
    conflict_note = ""
    if conflicts:
        names = "、".join(
            f"{item['班次名称']}（{item['时段']}）" for item in conflicts)
        conflict_note = f"班次 {shift or '未指定'} 与现有占用重合：{names}"

    free_at = next_free_after(number, span[1])
    return {
        "ok": True,
        "查询": {
            "设备编号": number,
            "班次日期": day.isoformat(),
            "开始时刻": spec["开始时刻"],
            "结束时刻": spec["结束时刻"],
            "班次名称": shift,
            "检索词": clean(values.get("检索日期") or values.get("日期") or values.get("班次日期")),
        },
        "设备": device,
        "占用凭据": {
            "凭据编号": certificate,
            "设备编号": number,
            "设备名称": device["设备名称"],
            "班次日期": day.isoformat(),
            "开始时刻": spec["开始时刻"],
            "结束时刻": spec["结束时刻"],
            "时段": span_text(span),
            "前序凭据": clean(previous.get("凭据编号")) if previous else "",
            "来源": certificate_source,
            "可接班": True,
        },
        "上一个占用班": occupancy_view(previous) if previous else None,
        "占用重合": [occupancy_view(row) for row in overlapping],
        "同名班次": {
            "同日": same_date,
            "其他日期": other_dates,
            "说明": "仅同设备、同日期且时段真实重合的班次才计为冲突",
        },
        "冲突": {"有冲突": bool(conflicts), "说明": conflict_note},
        "下一可安排": {
            "时刻": f"{free_at:%Y-%m-%d %H:%M}",
            "空闲": free_at >= span[1],
            "说明": "窗口结束后仍有占用，需等到该时刻" if free_at > span[1] else "窗口结束即可继续安排",
        },
    }


def pick_own(
    number: str, day: Date, shift: str, span: tuple[datetime, datetime]
) -> dict[str, Any] | None:
    rows = [row for row in crew_rows(number, day, shift) if is_live(row)]
    linked = [row for row in rows if row_span(row) and overlaps(row_span(row), span)]
    if linked:
        actual = [row for row in linked if row.get("占用类型", OCCUPY) == OCCUPY]
        return max(actual or linked, key=lambda row: row_span(row)[0])
    later = [row for row in rows if row_span(row) and row_span(row)[0] >= span[1]]
    if later:
        return min(later, key=lambda row: row_span(row)[0])
    return max(rows, key=lambda row: row_span(row)[1], default=None)


def shift_status(values: dict[str, Any]) -> dict[str, Any]:
    """查询某班次在指定时段的占用、后续预约与“真实开工资格”。"""
    try:
        spec = resolve_window(values)
    except ValueError as error:
        return {"ok": False, "message": str(error)}
    number, day, span, shift = (
        spec["设备编号"], spec["班次日期"], spec["时段"], spec["班次名称"])
    if not shift:
        return {"ok": False, "message": "缺少班次名称"}

    own = pick_own(number, day, shift, span)
    eq = equipment_row(number)
    device = equipment_info(number)
    own_certificate = clean(own.get("凭据编号")) if own else ""
    judge_span = (row_span(own) if own else None) or span

    predecessor = preceding_occupancy(number, judge_span)
    if predecessor is not None and same_text(predecessor.get("班次名称"), shift):
        predecessor = None
    previous_cert = clean((own or {}).get("前序凭据")) or (
        clean(predecessor.get("凭据编号")) if predecessor else ""
    )
    certificate = own_certificate or previous_cert or certificate_id(
        number, day, span, shift)
    handover = latest(receipts(
        RECEIPT_HANDOVER, certificate=previous_cert, number=number
    )) if previous_cert else None
    # 本班自己的交班（把设备交给下一班）是另一条回执，不能混进“前序是否交割”。
    own_handover = latest(receipts(
        RECEIPT_HANDOVER, certificate=own_certificate, number=number
    )) if own_certificate else None
    takeover = latest(receipts(
        RECEIPT_TAKEOVER,
        certificate=own_certificate or previous_cert,
        number=number,
        shift=shift,
    )) if (own_certificate or previous_cert) else None
    verify = latest(receipts(
        RECEIPT_VERIFY, certificate=own_certificate, number=number, shift=shift,
    )) if own_certificate else None

    handover_state = clean(handover.get("状态")) if handover else HANDOVER_NONE
    own_handover_state = clean(own_handover.get("状态")) if own_handover else HANDOVER_NONE
    takeover_state = clean(takeover.get("状态")) if takeover else TAKEOVER_NONE
    own_start = clean((own or {}).get("开工状态"))
    # 本班自己的交班已经失败时，即使前序没问题也不能开工。
    own_failed = own_handover_state == HANDOVER_FAILED
    own_blocked = own_start == START_BLOCKED

    crew_reservations = sorted(
        (occupancy_view(row) for row in crew_rows(number, day, shift)
         if row.get("占用类型") == RESERVE and is_live(row)),
        key=lambda item: item["时段"],
    )
    following = sorted(
        (occupancy_view(row) for row in day_rows(number, day)
         if row.get("占用类型") == RESERVE and is_live(row)
         and row_span(row) and row_span(row)[0] >= judge_span[1]
         and not same_text(row.get("班次名称"), shift)),
        key=lambda item: item["时段"],
    )

    started = own_start == START_DONE
    eligible = False
    if own is None:
        state = START_NONE
        reason = "该班次在此设备当日没有占用或预约"
    else:
        others = [
            row for row in overlapping_rows(number, judge_span, live_only=True)
            if not same_text(row.get("班次名称"), shift)
        ]
        # 本班已开工或已取得开工权时，交班与开工不冲突。
        if started or own_start == START_READY:
            state = own_start
            eligible = own_start == START_READY
            reason = (
                "本班已实际开工" if started
                else "调度员已核销，本班可实际开工"
            )
        elif others:
            state = START_BLOCKED
            reason = (
                "同一段真实占用已有 "
                + "、".join(clean(row.get("班次名称")) for row in others)
                + " 持有，本班不得实际开工"
            )
        elif own_failed:
            state = START_BLOCKED
            reason = (
                f"本班交班失败（原号 {clean(own_handover.get('原号'))}），不能实际开工")
        elif own.get("占用类型") == RESERVE:
            if previous_cert and handover_state != HANDOVER_DONE:
                state = START_WAIT
                reason = (
                    f"前序交班尚未交割（{handover_state or '未交班'}），预约不能转为占用")
            elif takeover_state in (TAKEOVER_RECEIVED, TAKEOVER_PENDING):
                state = START_VERIFY
                reason = "前序已交割，接班回执已登记，待调度员核销开工权"
            elif handover_state == HANDOVER_DONE:
                state = START_VERIFY
                reason = "前序已交割，等待调度员核销后转为占用"
            else:
                state = START_WAIT
                reason = "等待前一班交割"
        elif handover_state == HANDOVER_FAILED:
            state = START_BLOCKED
            reason = (
                f"前序交班失败（原号 {clean(handover.get('原号'))}），设备仍被视为被占用")
        elif handover_state != HANDOVER_DONE and previous_cert:
            state = START_WAIT
            reason = f"前序交班尚未交付（{handover_state}），前一班尚未交割"
        elif verify is not None:
            state = START_READY
            eligible = True
            reason = f"交班与接班均已核销（原号 {clean(verify.get('原号'))}），可实际开工"
        else:
            state = START_VERIFY
            reason = "前序已交割，待调度员按实际交接结果核销开工权"

    return {
        "ok": True,
        "设备编号": number,
        "设备名称": device["设备名称"],
        "班次名称": shift,
        "班次日期": day.isoformat(),
        "查询窗口": span_text(span),
        "判定时段": span_text(judge_span),
        "占用": occupancy_view(own) if own else None,
        "凭据编号": certificate,
        "前序凭据": previous_cert,
        "前序占用": occupancy_view(predecessor) if predecessor else None,
        "前序交班": {
            "状态": handover_state,
            "原号": clean(handover.get("原号")) if handover else "",
            "交班班段": clean(handover.get("交班班段")) if handover else "",
            "接收班段": clean(handover.get("接收班段")) if handover else "",
        },
        "接班回执": {
            "状态": takeover_state,
            "原号": clean(takeover.get("原号")) if takeover else "",
            "已接收": bool(takeover and takeover_state == TAKEOVER_RECEIVED),
            "交班班段": clean(takeover.get("交班班段")) if takeover else "",
            "接收班段": clean(takeover.get("接收班段")) if takeover else "",
        },
        "本班交班": {
            "状态": own_handover_state,
            "原号": clean(own_handover.get("原号")) if own_handover else "",
            "接收班次": clean(own_handover.get("接收班次")) if own_handover else "",
            "接收班段": clean(own_handover.get("接收班段")) if own_handover else "",
        },
        "核销回执": {
            "状态": clean(verify.get("状态")) if verify else "",
            "原号": clean(verify.get("原号")) if verify else "",
        },
        "本班预约": crew_reservations,
        "后续预约": following,
        "已有后续预约": bool(crew_reservations),
        "设备当前凭据": clean((eq or {}).get("当前占用凭据")),
        "设备待办": clean((eq or {}).get("待办")),
        "下一段开工权": clean((eq or {}).get("下一段开工权")),
        "开工资格": state,
        "可实际开工": eligible,
        "开工说明": reason,
    }
