import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  EntryRow,
  OccupancyLookup,
  OccupancyQuery,
  OverviewResult,
  PageResult,
  ReceiptView,
  ShiftActionResult,
  ShiftStatus,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

/** 按时段筛选的设备占用查询：拿到上一个占用班和可登记的占用凭据。 */
export async function lookupOccupancy(query: OccupancyQuery): Promise<OccupancyLookup> {
  const params = new URLSearchParams({
    设备编号: query.设备编号,
    班次日期: query.班次日期,
    开始时刻: query.开始时刻,
    结束时刻: query.结束时刻,
    班次名称: query.班次名称,
    检索日期: query.检索日期,
  })
  const response = await request(`/api/equipment-shift/occupancy?${params}`)
  if (!response.ok) throw new Error('设备占用查询失败')
  return await response.json()
}

/** 查该班次是否已有后续预约，以及现在是否具备真实开工资格。 */
export async function loadShiftStatus(query: OccupancyQuery): Promise<ShiftStatus> {
  const params = new URLSearchParams({
    设备编号: query.设备编号,
    班次日期: query.班次日期,
    开始时刻: query.开始时刻,
    结束时刻: query.结束时刻,
    班次名称: query.班次名称,
  })
  const response = await request(`/api/equipment-shift/status?${params}`)
  if (!response.ok) throw new Error('班次状态读取失败')
  return await response.json()
}

async function shiftPost(path: string, values: Record<string, unknown>): Promise<ShiftActionResult> {
  const response = await request(`/api/equipment-shift/${path}`, {
    method: 'POST',
    body: JSON.stringify(values),
  })
  return await response.json()
}

export function registerOccupancy(values: Record<string, unknown>) {
  return shiftPost('occupancy', values)
}

export function registerReservation(values: Record<string, unknown>) {
  return shiftPost('reservations', values)
}

export function handoverShift(values: Record<string, unknown>) {
  return shiftPost('handover', values)
}

export function takeoverShift(values: Record<string, unknown>) {
  return shiftPost('takeover', values)
}

export function replyHandover(values: Record<string, unknown>) {
  return shiftPost('reply', values)
}

export function retryHandover(values: Record<string, unknown>) {
  return shiftPost('retry', values)
}

export function verifyOccupancy(values: Record<string, unknown>) {
  return shiftPost('verify', values)
}

export function startShift(values: Record<string, unknown>) {
  return shiftPost('start', values)
}

export async function loadReceipts(params: Record<string, string>): Promise<ReceiptView[]> {
  const query = new URLSearchParams(params).toString()
  const response = await request(`/api/equipment-shift/receipts?${query}`)
  if (!response.ok) throw new Error('交接回执读取失败')
  const payload: { items: ReceiptView[] } = await response.json()
  return payload.items
}
