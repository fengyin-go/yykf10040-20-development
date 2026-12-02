/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  shiftPanel?: 'equipment' | 'occupancy' | 'receipts'
  metrics: string[]
}

/** 设备占用工作台的检索与调度载荷。 */
export type OccupancyQuery = {
  设备编号: string
  班次日期: string
  开始时刻: string
  结束时刻: string
  班次名称: string
  检索日期: string
}

export type OccupancyView = {
  id?: number
  设备编号: string
  班次名称: string
  班次日期: string
  时段: string
  占用类型?: string
  状态?: string
  凭据编号: string
  开工状态?: string
  交班状态?: string
  备注?: string
}

export type SameNameOccupancy = OccupancyView & { 同日: boolean; 重合: boolean }

export type OccupancyLookup = {
  ok: boolean
  message?: string
  查询: OccupancyQuery
  设备: { 设备编号: string; 设备名称: string; 设备型号: string }
  占用凭据: { 凭据编号: string; 时段: string; 来源: string; 可接班: boolean }
  上一个占用班: OccupancyView | null
  占用重合: OccupancyView[]
  同名班次: { 同日: SameNameOccupancy[]; 其他日期: SameNameOccupancy[]; 说明: string }
  冲突: { 有冲突: boolean; 说明: string }
  下一可安排: { 时刻: string; 空闲: boolean; 说明: string }
}

export type ShiftStatus = {
  ok: boolean
  message?: string
  设备编号: string
  班次名称: string
  班次日期: string
  查询窗口: string
  判定时段: string
  占用: OccupancyView | null
  凭据编号: string
  前序凭据: string
  前序交班: { 状态: string; 原号: string; 接收班段: string }
  接班回执: { 状态: string; 原号: string; 接收班段: string }
  本班交班: { 状态: string; 原号: string; 接收班次: string }
  核销回执: { 状态: string; 原号: string }
  本班预约: OccupancyView[]
  后续预约: OccupancyView[]
  已有后续预约: boolean
  开工资格: string
  可实际开工: boolean
  开工说明: string
}

export type ReceiptView = {
  id?: number
  原号: string
  动作: string
  状态: string
  凭据编号: string
  设备编号: string
  交班班次: string
  接收班次: string
  交班班段: string
  接收班段: string
  班组登记编号: string
  答复已送达?: boolean
  说明: string
}

export type ShiftActionResult = {
  ok: boolean
  message: string
  idempotent?: boolean
  回执?: ReceiptView | null
  凭据编号?: string
  接收班段?: string
  设备调度?: { 当前占用凭据: string; 下一段开工权: string; 待办: string }
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
