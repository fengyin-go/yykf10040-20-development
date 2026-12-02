"""设备占用与班次交接登记：占用、预约、交班、接班、核销与开工。

- 班组凭“设备占用凭据”办理交班和接班，回执按原号幂等，重复提交只保留原回执。
- 同一段真实占用只能有一个班取得开工权；前一班尚未交割时，新班不能实际开工。
- 交班与接班的结果回写到设备调度待办，调度员据此核销并分配下一段开工权。
"""

from __future__ import annotations

from datetime import date as Date
from datetime import datetime
from typing import Any

from app.store import store
from app.services import occupancy as occ


class DomainError(Exception):
    """业务规则不满足；对外统一转成 ok=False 的普通回执。"""


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _crew_registration(number: str, day: Date, shift: str, provided: str) -> str:
    if provided:
        return provided
    for row in store.rows("worker"):
        if (
            occ.same_text(row.get("设备编号"), number)
            and occ.parse_day(row.get("值班日期")) == day
            and occ.same_text(row.get("班组名称"), shift)
        ):
            return occ.clean(row.get("登记编号"))
    return ""


def _equipment(number: str) -> dict[str, Any] | None:
    return occ.equipment_row(number)


def _ensure_equipment(number: str) -> None:
    if _equipment(number) is not None:
        return
    rows = store.rows("equipment")
    info = occ.equipment_info(number)
    rows.append({
        "id": _next_id(rows),
        "status": "待确认",
        "pending": True,
        "abnormal": False,
        "设备名称": info["设备名称"] or number,
        "设备型号": info["设备型号"],
        "设备编号": number,
        "调度时间": f"{occ.today():%Y-%m-%d}",
        "操作人员": "",
        "登记编号": f"EQUI-{number}",
        "负责人": "",
        "当前占用凭据": "",
        "下一段开工权": "",
        "待办": "",
        "附注": "",
    })


def _sync_equipment(number: str) -> dict[str, Any] | None:
    """按占用记录重算设备调度上的当前凭据、下一段开工权与待办。"""
    eq = _equipment(number)
    if eq is None:
        return None
    now = datetime.now()
    active = []
    for row in occ.device_rows(number):
        if not occ.is_live(row):
            continue
        span = occ.row_span(row)
        if span is None or span[1] <= now:
            continue
        active.append(row)
    active.sort(key=lambda row: occ.row_span(row)[0])

    holder = next(
        (row for row in active
         if occ.clean(row.get("凭据编号")) == occ.clean(eq.get("当前占用凭据"))),
        None,
    )
    if holder is None:
        holder = active[0] if active else None
    if holder is not None:
        eq["当前占用凭据"] = occ.clean(holder.get("凭据编号"))

    ready = next(
        (row for row in active if occ.clean(row.get("开工状态")) == occ.START_READY),
        None,
    )
    eq["下一段开工权"] = (
        f"{occ.clean(ready.get('班次名称'))} {occ.span_text(occ.row_span(ready))}"
        if ready is not None else ""
    )
    pending_bits = []
    for row in active:
        if occ.clean(row.get("开工状态")) in {
            occ.START_WAIT, occ.START_CONFIRM, occ.START_VERIFY,
        }:
            pending_bits.append(
                f"{occ.clean(row.get('班次名称'))} {occ.span_text(occ.row_span(row))} "
                f"{occ.clean(row.get('开工状态'))}"
            )
    eq["待办"] = "；".join(pending_bits)
    eq["pending"] = bool(pending_bits)
    # 有后续预约时，班组需要知道下一段已被谁占到，调度员据此继续接单。
    for row in active:
        if row.get("占用类型") == occ.RESERVE and occ.clean(row.get("开工状态")) != occ.START_DONE:
            bit = (
                f"{occ.clean(row.get('班次名称'))} {occ.span_text(occ.row_span(row))} "
                f"后续预约"
            )
            if bit not in eq["待办"]:
                eq["待办"] = f"{eq['待办']}；{bit}" if eq["待办"] else bit
            eq["pending"] = True
    return eq


def _ui(result: dict[str, Any]) -> dict[str, Any]:
    receipt = result.get("receipt")
    if receipt is not None:
        result["回执"] = receipt
    return result


def _receipt(
    rows: list[dict[str, Any]],
    *,
    action: str,
    origin: str,
    number: str,
    certificate: str,
    handover_shift: str = "",
    takeover_shift: str = "",
    handover_span: str = "",
    takeover_span: str = "",
    status: str,
    crew_id: str = "",
    note: str = "",
    reference: str = "",
    delivered: bool = True,
) -> dict[str, Any]:
    receipt = {
        "id": _next_id(rows),
        "动作": action,
        "原号": origin,
        "状态": status,
        "凭据编号": certificate,
        "设备编号": number,
        "设备名称": occ.equipment_info(number)["设备名称"],
        "班次名称": handover_shift or takeover_shift,
        "交班班次": handover_shift,
        "接收班次": takeover_shift,
        "交班班段": handover_span,
        "接收班段": takeover_span,
        "引用原号": reference,
        "班组登记编号": crew_id,
        "答复已送达": delivered,
        "时间": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
        "说明": note,
    }
    rows.append(receipt)
    return receipt


# ---------------------------------------------------------------- 占用 / 预约

def register_occupancy(values: dict[str, Any]) -> dict[str, Any]:
    kind = occ.RESERVE if occ.clean(values.get("占用类型")) == occ.RESERVE else occ.OCCUPY
    with store.transaction(*occ.RELATED_MODULES):
        try:
            return _register(values, kind)
        except DomainError as error:
            return {"ok": False, "message": str(error)}


def register_reservation(values: dict[str, Any]) -> dict[str, Any]:
    merged = dict(values)
    merged["占用类型"] = occ.RESERVE
    return register_occupancy(merged)


def _register(values: dict[str, Any], kind: str) -> dict[str, Any]:
    try:
        spec = occ.resolve_window(values)
    except ValueError as error:
        raise DomainError(str(error))
    shift = spec["班次名称"]
    if not shift:
        raise DomainError("缺少班次名称")
    number, day, span = spec["设备编号"], spec["班次日期"], spec["时段"]

    existing = [
        row for row in occ.crew_rows(number, day, shift)
        if occ.clean(row.get("占用类型")) == kind and occ.is_live(row)
        and occ.row_span(row) is not None
        and occ.overlaps(occ.row_span(row), span)
    ]
    if existing:
        row = existing[0]
        return _ui({
            "ok": True,
            "message": (
                f"{shift} 已登记同一段{kind}，沿用原凭据 {occ.clean(row.get('凭据编号'))}"
            ),
            "idempotent": True,
            "entry": occ.occupancy_view(row),
            "凭据编号": occ.clean(row.get("凭据编号")),
        })

    glares = [
        row for row in occ.overlapping_rows(number, span, live_only=True)
        if not occ.same_text(row.get("班次名称"), shift)
    ]
    if kind == occ.OCCUPY and glares:
        names = "、".join(
            f"{occ.clean(row.get('班次名称'))}（{occ.span_text(occ.row_span(row))}）"
            for row in glares
        )
        raise DomainError(f"同一段真实占用已有 {names}，不能再登记同段占用")

    certificate = occ.clean(values.get("凭据编号")) or occ.certificate_id(
        number, day, span, shift)
    predecessor = occ.preceding_occupancy(number, span)

    handover_state = occ.HANDOVER_NONE
    if kind == occ.RESERVE and predecessor is not None:
        handover = occ.latest(occ.receipts(
            occ.RECEIPT_HANDOVER,
            certificate=occ.clean(predecessor.get("凭据编号")),
            number=number,
        ))
        handover_state = occ.clean(handover.get("状态")) if handover else occ.HANDOVER_NONE

    rows = store.rows(occ.OCCUPANCY_MODULE)
    record = {
        "id": _next_id(rows),
        "设备编号": number,
        "设备名称": occ.equipment_info(number)["设备名称"],
        "班次名称": shift,
        "班次日期": day.isoformat(),
        "开始时刻": spec["开始时刻"],
        "结束时刻": spec["结束时刻"],
        "占用类型": kind,
        "状态": occ.STATUS_RESERVED if kind == occ.RESERVE else occ.STATUS_OCCUPYING,
        "凭据编号": certificate,
        "交班状态": occ.HANDOVER_NONE,
        "交班原号": "",
        "开工状态": occ.START_WAIT if kind == occ.RESERVE else occ.START_VERIFY,
        "前序凭据": occ.clean(predecessor.get("凭据编号")) if predecessor else "",
        "班组登记编号": _crew_registration(
            number, day, shift, occ.clean(values.get("班组登记编号"))),
        "备注": occ.clean(values.get("说明")),
    }
    rows.append(record)
    _ensure_equipment(number)
    _sync_equipment(number)

    if kind == occ.RESERVE:
        message = (
            f"{shift} {occ.span_text(span)} 后续预约已登记，凭据 {certificate}"
            + (
                "；前一班已交割，待接班确认"
                if handover_state == occ.HANDOVER_DONE
                else "；待前一班交割后才能转为占用"
            )
        )
    else:
        message = f"{shift} {occ.span_text(span)} 占用已登记，凭据 {certificate}"
    return _ui({
        "ok": True,
        "message": message,
        "idempotent": False,
        "entry": occ.occupancy_view(record),
        "凭据编号": certificate,
        "后续预约": kind == occ.RESERVE,
    })


# ---------------------------------------------------------------- 交班

def handover(values: dict[str, Any]) -> dict[str, Any]:
    with store.transaction(*occ.RELATED_MODULES):
        try:
            return _handover(values)
        except DomainError as error:
            return {"ok": False, "message": str(error)}


def _locate(certificate: str, number: str) -> dict[str, Any]:
    candidates = [
        row for row in store.rows(occ.OCCUPANCY_MODULE)
        if occ.clean(row.get("凭据编号")) == certificate and occ.is_live(row)
        and (not number or occ.same_text(row.get("设备编号"), number))
    ]
    if not candidates:
        raise DomainError(f"找不到凭据 {certificate} 对应的有效占用记录")
    return candidates[0]


def _handover(values: dict[str, Any]) -> dict[str, Any]:
    certificate = occ.clean(values.get("凭据编号"))
    if not certificate:
        raise DomainError("缺少凭据编号，无法办理交班")
    number = occ.clean(values.get("设备编号"))
    origin = occ.clean(values.get("原号"))

    existing = occ.latest(occ.receipts(
        occ.RECEIPT_HANDOVER, origin=origin, number=number or None
    )) if origin else None
    if existing is not None:
        return _ui({
            "ok": occ.clean(existing.get("状态")) != occ.HANDOVER_FAILED,
            "message": _handover_message(existing),
            "idempotent": True,
            "receipt": occ.receipt_view(existing),
        })

    holder = _locate(certificate, number)
    number = number or occ.clean(holder.get("设备编号"))
    day = occ.parse_day(holder.get("班次日期")) or occ.today()
    span = occ.row_span(holder)
    from_shift = occ.clean(values.get("班次名称")) or occ.clean(holder.get("班次名称"))
    to_shift = occ.clean(values.get("接收班次") or values.get("接班班次"))
    if not to_shift:
        for row in occ.device_rows(number):
            row_span_value = occ.row_span(row)
            if (
                row_span_value is not None
                and span is not None
                and row_span_value[0] >= span[1]
                and occ.is_live(row)
                and not occ.same_text(row.get("班次名称"), from_shift)
            ):
                to_shift = occ.clean(row.get("班次名称"))
                break
    if occ.clean(holder.get("交班状态")) == occ.HANDOVER_DONE:
        raise DomainError(f"凭据 {certificate} 已交班完成，不能重复交班")

    origin = origin or f"HAND-{certificate}"
    accept_span = None
    raw_span = occ.clean(values.get("接收班段") or values.get("接班时段"))
    if raw_span:
        accept_span = occ.parse_window_text(raw_span, day)
    receiver = _receiver_row(number, day, to_shift, span, accept_span) if to_shift else None
    receiver_span = (
        (occ.row_span(receiver) if receiver is not None else None) or accept_span
    )
    rows = store.rows(occ.HANDOFF_MODULE)
    receipt = _receipt(
        rows,
        action=occ.RECEIPT_HANDOVER,
        origin=origin,
        number=number,
        certificate=certificate,
        handover_shift=from_shift,
        takeover_shift=to_shift,
        handover_span=occ.span_text(span) if span else "",
        takeover_span=occ.span_text(receiver_span) if receiver_span else "",
        status=occ.HANDOVER_PENDING,
        reference=occ.clean(values.get("引用原号")),
        crew_id=_crew_registration(
            number, day, from_shift, occ.clean(values.get("班组登记编号"))),
        note=f"{from_shift} 办理交班，等待接班确认",
        delivered=bool(values.get("答复") not in (False, "未收到", "没收到")),
    )
    holder["交班状态"] = occ.HANDOVER_PENDING
    holder["交班原号"] = origin
    # 接收班自己的班段在交班回执里回写，便于班组和调度员按原号核对。
    if receiver is not None and receiver_span is not None:
        receiver["前序凭据"] = certificate
    _sync_equipment(number)
    return _ui({
        "ok": True,
        "message": f"{from_shift} 交班已受理，原号 {origin} 处于交班处理中",
        "idempotent": False,
        "receipt": occ.receipt_view(receipt),
    })


def _handover_message(receipt: dict[str, Any]) -> str:
    status = occ.clean(receipt.get("状态"))
    if status == occ.HANDOVER_FAILED:
        return f"原号 {occ.clean(receipt.get('原号'))} 交班失败：{occ.clean(receipt.get('说明'))}"
    if status == occ.HANDOVER_PENDING:
        return f"原号 {occ.clean(receipt.get('原号'))} 交班处理中，等待接班确认"
    return f"原号 {occ.clean(receipt.get('原号'))} 交班已完成"


# ---------------------------------------------------------------- 接班

def takeover(values: dict[str, Any]) -> dict[str, Any]:
    with store.transaction(*occ.RELATED_MODULES):
        try:
            return _takeover(values)
        except DomainError as error:
            return {"ok": False, "message": str(error)}


def _takeover(values: dict[str, Any]) -> dict[str, Any]:
    certificate = occ.clean(values.get("凭据编号"))
    if not certificate:
        raise DomainError("缺少凭据编号，无法办理接班")
    number = occ.clean(values.get("设备编号"))
    origin = occ.clean(values.get("原号"))
    take_shift = occ.clean(
        values.get("班次名称") or values.get("接班班次") or values.get("班组名称"))

    existing = _partner(_related(origin), origin, occ.RECEIPT_TAKEOVER) if origin else None
    if existing is not None:
        recorded = occ.clean(existing.get("接收班次"))
        if take_shift and recorded and not occ.same_text(recorded, take_shift):
            # 原号只对应一个接收班；别的班拿同一原号重试不能顶替。
            day = occ.parse_day(existing.get("接收班段")[:10] if occ.clean(
                existing.get("接收班段")) else "")
            rows = store.rows(occ.HANDOFF_MODULE)
            receipt = _receipt(
                rows,
                action=occ.RECEIPT_TAKEOVER,
                origin=origin,
                number=number or occ.clean(existing.get("设备编号")),
                certificate=certificate,
                takeover_shift=take_shift,
                status=occ.TAKEOVER_CONFLICT,
                note=f"原号 {origin} 的交接回执已由 {recorded} 接收，{take_shift} 不能顶替",
                delivered=bool(values.get("答复") not in (False, "未收到", "没收到")),
            )
            _ = day
            return _ui({
                "ok": False,
                "message": (
                    f"接班未接收：原号 {origin} 的交接回执已由 {recorded} 接收，"
                    f"{take_shift} 不能顶替"),
                "receipt": occ.receipt_view(receipt),
            })
        return _ui({
            "ok": occ.clean(existing.get("状态")) == occ.TAKEOVER_RECEIVED,
            "message": _takeover_message(existing),
            "idempotent": True,
            "receipt": occ.receipt_view(existing),
        })

    holder = _locate(certificate, number)
    number = number or occ.clean(holder.get("设备编号"))
    day = occ.parse_day(holder.get("班次日期")) or occ.today()
    span = occ.row_span(holder)
    take_shift = take_shift or occ.clean(holder.get("班次名称"))

    handover_receipt = occ.latest(occ.receipts(
        occ.RECEIPT_HANDOVER, certificate=certificate, number=number,
        shift=take_shift))

    # 接班确认要落在接收班自己的时段上；显式给了班段就按班段判断。
    accept_span = None
    raw_span = occ.clean(values.get("接收班段") or values.get("接班时段"))
    if raw_span:
        accept_span = occ.parse_window_text(raw_span, day)
    receiver = _receiver_row(number, day, take_shift, span, accept_span)
    receive_span = (
        (occ.row_span(receiver) if receiver is not None else None)
        or accept_span
        or span
    )

    # 同一段真实占用已由其他班次持有：接班未接收，绝不实际开工。
    predecessors = []
    if receive_span is not None:
        predecessors = [
            row for row in occ.device_rows(number)
            if row.get("占用类型", occ.OCCUPY) == occ.OCCUPY
            and occ.is_live(row)
            and not occ.same_text(row.get("班次名称"), take_shift)
            and occ.row_span(row) is not None
            and occ.overlaps(occ.row_span(row), receive_span)
        ]
    if predecessors:
        names = "、".join(
            f"{occ.clean(row.get('班次名称'))}（{occ.span_text(occ.row_span(row))}）"
            for row in predecessors
        )
        rows = store.rows(occ.HANDOFF_MODULE)
        receipt = _receipt(
            rows,
            action=occ.RECEIPT_TAKEOVER,
            origin=origin or f"TAKE-{certificate}-{take_shift}",
            number=number,
            certificate=certificate,
            handover_shift=occ.clean(predecessors[0].get("班次名称")),
            takeover_shift=take_shift,
            handover_span=occ.span_text(occ.row_span(predecessors[0])),
            takeover_span=occ.span_text(receive_span) if receive_span else "",
            status=occ.TAKEOVER_CONFLICT,
            reference=occ.clean(values.get("引用原号")),
            crew_id=_crew_registration(
                number, day, take_shift, occ.clean(values.get("班组登记编号"))),
            note=f"与现有占用重合：{names}",
            delivered=bool(values.get("答复") not in (False, "未收到", "没收到")),
        )
        return _ui({
            "ok": False,
            "message": f"接班未接收：凭据 {certificate} 与现有占用重合（{names}）",
            "receipt": occ.receipt_view(receipt),
        })

    rows = store.rows(occ.HANDOFF_MODULE)
    receipt_origin = origin or (
        occ.clean(handover_receipt.get("原号"))
        if handover_receipt is not None else f"TAKE-{certificate}-{take_shift}"
    )
    receiver_span = receive_span
    receipt = _receipt(
        rows,
        action=occ.RECEIPT_TAKEOVER,
        origin=receipt_origin,
        number=number,
        certificate=certificate,
        handover_shift=occ.clean(handover_receipt.get("交班班次")) if handover_receipt else "",
        takeover_shift=take_shift,
        handover_span=occ.clean(handover_receipt.get("交班班段")) if handover_receipt else (
            occ.span_text(span) if span else ""),
        takeover_span=occ.span_text(receiver_span) if receiver_span else "",
        status=occ.TAKEOVER_RECEIVED,
        reference=occ.clean(values.get("引用原号")),
        crew_id=_crew_registration(
            number, day, take_shift, occ.clean(values.get("班组登记编号"))),
        note=f"{take_shift} 接班已接收",
        delivered=bool(values.get("答复") not in (False, "未收到", "没收到")),
    )
    # 接班回执只落在接收班自己的占用段上；没有独立记录时沿用交班凭据所在记录。
    target = receiver if receiver is not None else holder
    # 同一段真实占用只发给已接收的那一个班；后到的班次不能借同一条回执入账。
    blocker = next(
        (
            row for row in occ.overlapping_rows(number, receive_span, live_only=True)
            if row is not target
            and not occ.same_text(row.get("班次名称"), take_shift)
            and occ.clean(row.get("开工状态"))
            in (occ.START_READY, occ.START_DONE, occ.START_VERIFY)
        ),
        None,
    ) if receive_span is not None else None
    if blocker is not None:
        rows = store.rows(occ.HANDOFF_MODULE)
        receipt = _receipt(
            rows,
            action=occ.RECEIPT_TAKEOVER,
            origin=receipt_origin,
            number=number,
            certificate=certificate,
            takeover_shift=take_shift,
            takeover_span=occ.span_text(receive_span),
            status=occ.TAKEOVER_CONFLICT,
            crew_id=_crew_registration(
                number, day, take_shift, occ.clean(values.get("班组登记编号"))),
            note=(
                f"同一段真实占用已由 {occ.clean(blocker.get('班次名称'))} 持有，"
                f"{take_shift} 不能再次接班"
            ),
            delivered=bool(values.get("答复") not in (False, "未收到", "没收到")),
        )
        return {
            "ok": False,
            "message": (
                f"接班未接收：同一段真实占用已由 {occ.clean(blocker.get('班次名称'))} "
                f"持有，{take_shift} 不能再次接班"
            ),
            "receipt": occ.receipt_view(receipt),
            "回执": occ.receipt_view(receipt),
        }

    target["状态"] = occ.STATUS_OCCUPYING
    target["交班状态"] = occ.HANDOVER_DONE
    target["交班原号"] = receipt_origin
    target["前序凭据"] = certificate
    target["开工状态"] = occ.START_VERIFY
    if target is holder and receiver is not None:
        holder["状态"] = occ.STATUS_HANDED
    # 接班确认即交班已交割，交班回执同步收口。
    if handover_receipt is not None:
        handover_receipt["状态"] = occ.HANDOVER_DONE

    # 接收班自己的下一段预约同步挂到新的占用凭据下。
    if target is receiver and receiver is not None:
        cert = occ.clean(receiver.get("凭据编号"))
        for row in occ.crew_rows(number, day, take_shift):
            if row.get("占用类型") == occ.RESERVE and occ.is_live(row):
                row["前序凭据"] = cert
    _sync_equipment(number)
    _touch_todo(number, day, take_shift, "接班回执待核销")
    return _ui({
        "ok": True,
        "message": (
            f"{take_shift} 接班已接收，原号 {receipt_origin}，待调度员核销开工资格"
            if receipt.get("答复已送达", True)
            else f"{take_shift} 接班已登记，答复未送达，请用原号 {receipt_origin} 重试"
        ),
        "idempotent": False,
        "receipt": occ.receipt_view(receipt),
    })


def _receiver_row(
    number: str,
    day: Date,
    shift: str,
    holder_span: tuple[datetime, datetime] | None,
    accept_span: tuple[datetime, datetime] | None,
) -> dict[str, Any] | None:
    """接收班在同一台设备上的下一段占用/预约记录。

    优先取“紧接交班窗口之后”的那一段，避免把接收班当天晚些时候的预约
    误认成交接班段；显式给了接班班段时按班段匹配。
    """
    rows = [
        row for row in occ.crew_rows(number, day, shift)
        if occ.is_live(row) and occ.row_span(row) is not None
    ]
    if accept_span is not None:
        matches = [row for row in rows if occ.overlaps(occ.row_span(row), accept_span)]
        if matches:
            return min(matches, key=lambda row: occ.row_span(row)[0])
    if holder_span is not None:
        later = [row for row in rows if occ.row_span(row)[0] >= holder_span[1]]
        if later:
            return min(later, key=lambda row: occ.row_span(row)[0])
    return None


def _takeover_message(receipt: dict[str, Any]) -> str:
    status = occ.clean(receipt.get("状态"))
    if status == occ.TAKEOVER_RECEIVED:
        return f"原号 {occ.clean(receipt.get('原号'))} 接班已接收"
    if status == occ.TAKEOVER_CONFLICT:
        return f"原号 {occ.clean(receipt.get('原号'))} 接班未接收：{occ.clean(receipt.get('说明'))}"
    return f"原号 {occ.clean(receipt.get('原号'))} 状态：{status}"


# ---------------------------------------------------------------- 答复回写与重试

def reply(values: dict[str, Any]) -> dict[str, Any]:
    """交班答复回写：按原号幂等，失败结果同样保留首张回执。"""
    origin = occ.clean(values.get("原号"))
    if not origin:
        raise DomainError("缺少交接原号")
    with store.transaction(*occ.RELATED_MODULES):
        try:
            return _reply(values, origin)
        except DomainError as error:
            return {"ok": False, "message": str(error)}


def _related(origin: str) -> list[dict[str, Any]]:
    return [
        row for row in store.rows(occ.HANDOFF_MODULE)
        if occ.clean(row.get("原号")) == origin
        or occ.clean(row.get("引用原号")) == origin
        or occ.clean(row.get("凭据编号")) == origin
    ]


def _partner(rows: list[dict[str, Any]], origin: str, action: str) -> dict[str, Any] | None:
    """同一个原号下（排除冲突单）另一侧的交接回执。"""
    return occ.latest(
        row for row in rows
        if row.get("动作") == action
        and occ.clean(row.get("原号")) == origin
        and row.get("状态") != occ.TAKEOVER_CONFLICT
    )


def _reply(values: dict[str, Any], origin: str) -> dict[str, Any]:
    outcome = occ.clean(values.get("结果") or values.get("答复") or "接收")
    failed = outcome in {"失败", "拒绝", "驳回", "未接收", "fail", "failed", "reject"}
    related = _related(origin)
    handover = _partner(related, origin, occ.RECEIPT_HANDOVER)
    takeover = _partner(related, origin, occ.RECEIPT_TAKEOVER)
    if takeover is not None:
        return _ui({
            "ok": occ.clean(takeover.get("状态")) == occ.TAKEOVER_RECEIVED,
            "message": f"原号 {origin} 已有接班回执，重复提交保留原回执",
            "idempotent": True,
            "receipt": occ.receipt_view(takeover),
        })
    if handover is not None and occ.clean(handover.get("状态")) != occ.HANDOVER_PENDING:
        ok = occ.clean(handover.get("状态")) == occ.HANDOVER_DONE
        return _ui({
            "ok": ok,
            "message": _handover_message(handover),
            "idempotent": True,
            "receipt": occ.receipt_view(handover),
        })

    certificate = occ.clean(values.get("凭据编号")) or (
        occ.clean(handover.get("凭据编号")) if handover else "")
    if not certificate:
        raise DomainError("缺少凭据编号，无法回写交班结果")
    number = occ.clean(values.get("设备编号")) or (
        occ.clean(handover.get("设备编号")) if handover else "")
    holder = _locate(certificate, number)
    number = number or occ.clean(holder.get("设备编号"))
    day = occ.parse_day(holder.get("班次日期")) or occ.today()

    rows = store.rows(occ.HANDOFF_MODULE)
    if handover is not None:
        handover["状态"] = occ.HANDOVER_FAILED if failed else occ.HANDOVER_DONE
        handover["说明"] = (
            f"交班答复{outcome}：{occ.clean(values.get('说明'))}"
            if occ.clean(values.get("说明")) else f"交班答复{outcome}"
        )
        if failed:
            holder["交班状态"] = occ.HANDOVER_FAILED
            holder["开工状态"] = occ.START_BLOCKED
        else:
            holder["交班状态"] = occ.HANDOVER_DONE
            holder["状态"] = occ.STATUS_HANDED
            holder["开工状态"] = occ.START_WAIT
        _sync_equipment(number)
        return _ui({
            "ok": not failed,
            "message": (
                f"原号 {origin} 交班失败：设备仍视为被 {occ.clean(holder.get('班次名称'))} 占用"
                if failed else f"原号 {origin} 交班已完成"
            ),
            "receipt": occ.receipt_view(handover),
        })

    takeover = _receipt(
        rows,
        action=occ.RECEIPT_TAKEOVER,
        origin=origin,
        number=number,
        certificate=certificate,
        handover_shift=occ.clean(holder.get("班次名称")),
        takeover_shift=occ.clean(values.get("接收班次")),
        handover_span=occ.span_text(occ.row_span(holder)) if occ.row_span(holder) else "",
        takeover_span=occ.clean(values.get("接收班段")),
        status=occ.TAKEOVER_FAILED if failed else occ.TAKEOVER_RECEIVED,
        crew_id=occ.clean(values.get("班组登记编号")),
        note=occ.clean(values.get("说明")) or f"答复：{outcome}",
        delivered=bool(values.get("答复") not in (False, "未收到", "没收到")),
    )
    if failed:
        holder["交班状态"] = occ.HANDOVER_FAILED
        holder["开工状态"] = occ.START_BLOCKED
    else:
        holder["交班状态"] = occ.HANDOVER_DONE
        holder["状态"] = occ.STATUS_OCCUPYING
        holder["开工状态"] = occ.START_VERIFY
        holder["前序凭据"] = certificate
        _sync_equipment(number)
        _touch_todo(number, day, occ.clean(takeover.get("接收班次")))
    return _ui({
        "ok": not failed,
        "message": (
            f"原号 {origin} 交班失败" if failed
            else f"原号 {origin} 交班已完成，待调度员核销开工资格"
        ),
        "receipt": occ.receipt_view(takeover),
    })


def _touch_todo(number: str, day: Date, shift: str, text: str = "交班答复待核销") -> None:
    if not shift:
        return
    eq = _equipment(number)
    if eq is None:
        return
    line = f"{shift} {day:%Y-%m-%d} {text}"
    todo = occ.clean(eq.get("待办"))
    if line not in todo:
        eq["待办"] = f"{todo}；{line}" if todo else line
    eq["pending"] = True


def retry(values: dict[str, Any]) -> dict[str, Any]:
    """模拟“答复没收到”：用原号重新回读，返回真正落库的接收班段。"""
    origin = occ.clean(values.get("原号") or values.get("凭据编号"))
    if not origin:
        raise DomainError("缺少交接原号，无法重试")
    with store.transaction(*occ.RELATED_MODULES):
        related = _related(origin)
        handover = _partner(related, origin, occ.RECEIPT_HANDOVER)
        takeover = _partner(related, origin, occ.RECEIPT_TAKEOVER)
        if handover is None and takeover is None:
            raise DomainError(f"原号 {origin} 没有可重试的交接记录")
        accepted = (
            takeover if takeover is not None
            and occ.clean(takeover.get("状态")) == occ.TAKEOVER_RECEIVED else None)
        if accepted is None:
            return {
                "ok": False,
                "message": f"原号 {origin} 尚未收到接收班段的回执，可稍后用原号重试",
                "原号": origin,
                "交班回执": occ.receipt_view(handover),
                "接班回执": occ.receipt_view(takeover),
                "接收班段": "",
            }
        certificate = occ.clean(accepted.get("凭据编号"))
        number = occ.clean(accepted.get("设备编号"))
        holder = next(
            (row for row in store.rows(occ.OCCUPANCY_MODULE)
             if occ.clean(row.get("凭据编号")) == certificate and occ.is_live(row)),
            None,
        )
        if holder is not None and occ.clean(holder.get("交班状态")) == occ.HANDOVER_PENDING:
            holder["交班状态"] = occ.HANDOVER_DONE
            holder["交班原号"] = origin
            _sync_equipment(number)
        return {
            "ok": True,
            "message": (
                f"原号 {origin} 已收到接收班段：{occ.clean(accepted.get('接收班段'))}"
            ),
            "原号": origin,
            "接收班次": occ.clean(accepted.get("接收班次")),
            "接收班段": occ.clean(accepted.get("接收班段")),
            "凭据编号": certificate,
            "交班回执": occ.receipt_view(handover),
            "接班回执": occ.receipt_view(accepted),
        }


# ---------------------------------------------------------------- 调度员核销 / 开工

def verify(values: dict[str, Any]) -> dict[str, Any]:
    """调度员按实际交接结果核销，并把下一段开工权写回设备调度待办。"""
    with store.transaction(*occ.RELATED_MODULES):
        try:
            return _verify(values)
        except DomainError as error:
            return {"ok": False, "message": str(error)}


def _verify(values: dict[str, Any]) -> dict[str, Any]:
    number = occ.clean(values.get("设备编号"))
    day = occ.resolve_day(values.get("班次日期"), occ.clean(values.get("设备编号")))
    if not number or day is None:
        raise DomainError("缺少设备编号或班次日期")
    shift = occ.clean(values.get("班次名称"))
    origin = occ.clean(values.get("原号"))

    existing = occ.latest(occ.receipts(
        occ.RECEIPT_VERIFY, origin=origin, number=number
    )) if origin else None
    if existing is not None:
        return _ui({
            "ok": True,
            "message": f"原号 {origin} 已核销，重复提交保留原回执",
            "idempotent": True,
            "receipt": occ.receipt_view(existing),
        })

    if shift:
        target = occ.pick_own(number, day, shift, occ.make_span(
            day, values.get("开始时刻") or "00:00", values.get("结束时刻") or "23:59"))
    else:
        options = [
            row for row in occ.day_rows(number, day)
            if occ.is_live(row) and occ.clean(row.get("开工状态")) == occ.START_VERIFY
        ]
        target = options[0] if len(options) == 1 else None
    if target is None:
        raise DomainError("没有找到待核销的占用班次")
    if occ.clean(target.get("开工状态")) in (occ.START_BLOCKED, occ.START_DONE):
        raise DomainError(
            f"{occ.clean(target.get('班次名称'))} 当前 {occ.clean(target.get('开工状态'))}，不能核销分配开工权")

    certificate = occ.clean(target.get("凭据编号"))
    earlier_handover = occ.latest(occ.receipts(
        occ.RECEIPT_HANDOVER, certificate=certificate, number=number))
    target_shift = occ.clean(target.get("班次名称"))
    valid_takeover = occ.latest(occ.receipts(
        occ.RECEIPT_TAKEOVER, certificate=certificate, number=number, shift=target_shift))
    if (
        occ.clean(target.get("交班状态")) != occ.HANDOVER_DONE
        and earlier_handover is None
        and valid_takeover is None
    ):
        raise DomainError(
            f"凭据 {certificate} 的接班确认尚未返回，不能核销开工资格")
    receipt_origin = origin or (
        occ.clean(earlier_handover.get("原号")) if earlier_handover else ""
    ) or f"VERIFY-{certificate}"
    span = occ.row_span(target)
    conflicts = [
        row for row in occ.overlapping_rows(number, span, live_only=True)
        if not occ.same_text(row.get("班次名称"), occ.clean(target.get("班次名称")))
    ] if span else []
    rows = store.rows(occ.HANDOFF_MODULE)
    if conflicts:
        names = "、".join(occ.clean(row.get("班次名称")) for row in conflicts)
        receipt = _receipt(
            rows,
            action=occ.RECEIPT_VERIFY,
            origin=receipt_origin,
            number=number,
            certificate=certificate,
            takeover_shift=occ.clean(target.get("班次名称")),
            takeover_span=occ.span_text(span) if span else "",
            status=occ.VERIFY_FAILED,
            crew_id=occ.clean(target.get("班组登记编号")),
            note=f"同一段真实占用已由 {names} 持有，不能分配开工权",
        )
        target["开工状态"] = occ.START_BLOCKED
        _sync_equipment(number)
        return _ui({
            "ok": False,
            "message": f"核销失败：同一段真实占用已由 {names} 持有开工权",
            "receipt": occ.receipt_view(receipt),
        })

    takeover = occ.latest(occ.receipts(
        occ.RECEIPT_TAKEOVER, certificate=certificate, number=number,
        shift=occ.clean(target.get("班次名称"))))
    receipt = _receipt(
        rows,
        action=occ.RECEIPT_VERIFY,
        origin=receipt_origin,
        number=number,
        certificate=certificate,
        takeover_shift=occ.clean(target.get("班次名称")),
        takeover_span=occ.span_text(span) if span else "",
        status=occ.VERIFY_DONE,
        crew_id=occ.clean(target.get("班组登记编号")),
        note=f"调度员按实际交接核销 {occ.clean(target.get('班次名称'))} 的开工权",
    )
    target["开工状态"] = occ.START_READY
    target["状态"] = occ.STATUS_OCCUPYING
    target["交班状态"] = occ.HANDOVER_DONE
    target["交班原号"] = receipt_origin

    # 被替代的前序占用班至此交割完毕，不再具备开工资格。
    for row in conflicts:
        row["状态"] = occ.STATUS_HANDED
        row["开工状态"] = occ.START_DONE if row.get("占用类型", occ.OCCUPY) == occ.OCCUPY else occ.START_BLOCKED
    eq = _sync_equipment(number)
    if eq is not None:
        eq["当前占用凭据"] = certificate
        eq["下一段开工权"] = (
            f"{occ.clean(target.get('班次名称'))} {occ.span_text(span)}" if span else "")
        eq["待办"] = (
            f"{occ.clean(target.get('班次名称'))} "
            f"{occ.span_text(span) if span else ''} 开工权已核销"
        ).strip()
        eq["pending"] = False
        if occ.clean(eq.get("status")) in {"草稿", "待确认"}:
            eq["status"] = "已确认"
    return _ui({
        "ok": True,
        "message": f"{occ.clean(target.get('班次名称'))} 开工权已核销，凭据 {certificate}",
        "receipt": occ.receipt_view(receipt),
        "占用": occ.occupancy_view(target),
        "设备调度": {
            "设备编号": number,
            "当前占用凭据": certificate,
            "下一段开工权": eq.get("下一段开工权") if eq else "",
            "待办": eq.get("待办") if eq else "",
        },
    })


def start(values: dict[str, Any]) -> dict[str, Any]:
    """真正开工：只有取得开工权、且同段没有其他班次时才允许。"""
    with store.transaction(*occ.RELATED_MODULES):
        try:
            return _start(values)
        except DomainError as error:
            return {"ok": False, "message": str(error)}


def _start(values: dict[str, Any]) -> dict[str, Any]:
    number = occ.clean(values.get("设备编号"))
    day = occ.resolve_day(values.get("班次日期"), occ.clean(values.get("设备编号")))
    shift = occ.clean(values.get("班次名称") or values.get("班组名称"))
    if not number or day is None or not shift:
        raise DomainError("缺少设备编号、班次日期或班次名称")
    target = occ.pick_own(
        number, day, shift,
        occ.make_span(day, values.get("开始时刻") or "00:00", values.get("结束时刻") or "23:59"),
    )
    if target is None:
        raise DomainError(f"{shift} 在 {day} 没有有效占用")
    span = occ.row_span(target)
    conflicts = [
        row for row in occ.overlapping_rows(number, span, live_only=True)
        if not occ.same_text(row.get("班次名称"), shift)
        and occ.clean(row.get("开工状态"))
        in (occ.START_READY, occ.START_DONE, occ.START_VERIFY)
    ] if span else []
    if conflicts:
        names = "、".join(occ.clean(row.get("班次名称")) for row in conflicts)
        raise DomainError(f"同一段真实占用已由 {names} 持有，{shift} 不得实际开工")
    state = occ.clean(target.get("开工状态"))
    if state not in (occ.START_READY, occ.START_DONE):
        if occ.clean(target.get("前序凭据")) and occ.latest(occ.receipts(
            occ.RECEIPT_TAKEOVER,
            certificate=occ.clean(target.get("前序凭据")),
            number=number,
        )) is None:
            raise DomainError(
                f"{shift} 尚未取得开工权（前序交割未完成），不得实际开工")
        if state in (occ.START_WAIT, occ.START_CONFIRM, occ.START_VERIFY):
            raise DomainError(
                f"{shift} 尚未取得开工权（当前 {state}），前序交割未完成"
            )
        raise DomainError(f"{shift} 不得实际开工")
    target["开工状态"] = occ.START_DONE
    eq = _sync_equipment(number)
    if eq is not None:
        eq["下一段开工权"] = ""
    return {
        "ok": True,
        "message": f"{shift} {occ.span_text(span) if span else ''} 已实际开工",
        "占用": occ.occupancy_view(target),
    }
