<template>
  <section class="shift-panel" data-testid="shift-panel" :data-panel="meta.key">
    <header class="shift-head">
      <h3>{{ panelTitle }}</h3>
      <p>{{ panelDesc }}</p>
    </header>

    <form class="shift-query" @submit.prevent="runLookup">
      <label>
        <span>设备编号</span>
        <input v-model="form.设备编号" data-testid="shift-设备编号" placeholder="如 Q7" />
      </label>
      <label>
        <span>检索日期</span>
        <select v-model="form.班次日期" data-testid="shift-日期">
          <option value="本日">本日</option>
          <option value="次日">次日</option>
        </select>
      </label>
      <label>
        <span>开始时刻</span>
        <input v-model="form.开始时刻" data-testid="shift-开始时刻" placeholder="18:30" />
      </label>
      <label>
        <span>结束时刻</span>
        <input v-model="form.结束时刻" data-testid="shift-结束时刻" placeholder="19:00" />
      </label>
      <label>
        <span>班次名称</span>
        <input v-model="form.班次名称" data-testid="shift-班次名称" placeholder="甲班 / 乙班 / 丙班" />
      </label>
      <button class="btn primary" data-testid="shift-lookup" type="submit" :disabled="busy">
        查询占用
      </button>
      <button class="btn" data-testid="shift-status" type="button" :disabled="busy" @click="runStatus">
        查开工资格
      </button>
    </form>

    <p v-if="errorMessage" class="error-text" data-testid="shift-error">{{ errorMessage }}</p>
    <p v-if="notice" class="shift-notice" data-testid="shift-notice">{{ notice }}</p>

    <div v-if="lookup" class="shift-result" data-testid="lookup-result">
      <article class="shift-card" data-testid="lookup-certificate">
        <h4>占用凭据</h4>
        <dl>
          <dt>凭据编号</dt><dd><code>{{ lookup.占用凭据.凭据编号 }}</code></dd>
          <dt>设备</dt><dd>{{ lookup.设备.设备编号 }} · {{ lookup.设备.设备名称 }}</dd>
          <dt>时段</dt><dd>{{ lookup.占用凭据.时段 }}</dd>
          <dt>来源</dt><dd>{{ lookup.占用凭据.来源 }}</dd>
        </dl>
      </article>

      <article class="shift-card" data-testid="lookup-previous">
        <h4>上一个占用班</h4>
        <dl v-if="lookup.上一个占用班">
          <dt>班次</dt><dd>{{ lookup.上一个占用班.班次名称 }} · {{ lookup.上一个占用班.班次日期 }}</dd>
          <dt>时段</dt><dd>{{ lookup.上一个占用班.时段 }}</dd>
          <dt>状态</dt><dd>{{ lookup.上一个占用班.状态 }} / 交班 {{ lookup.上一个占用班.交班状态 }}</dd>
          <dt>开工</dt><dd>{{ lookup.上一个占用班.开工状态 }}</dd>
        </dl>
        <p v-else class="muted">该时段没有找到占用班，可按时段新发凭据。</p>
      </article>

      <article class="shift-card" data-testid="lookup-conflict">
        <h4>冲突判断</h4>
        <p :class="lookup.冲突.有冲突 ? 'error-text' : 'muted'">
          {{ lookup.冲突.有冲突 ? lookup.冲突.说明 : '无真实重合，可继续安排' }}
        </p>
        <dl>
          <dt>下一可安排</dt><dd>{{ lookup.下一可安排.时刻 }}</dd>
        </dl>
      </article>

      <article class="shift-card wide" data-testid="lookup-same-name">
        <h4>同名班次（按日期区分）</h4>
        <p class="muted">{{ lookup.同名班次.说明 }}</p>
        <table class="data-table">
          <thead>
            <tr><th>班次</th><th>日期</th><th>时段</th><th>同日</th><th>真实重合</th><th>凭据</th></tr>
          </thead>
          <tbody>
            <tr v-for="row in sameNameRows" :key="String(row.id)" :data-testid="`same-name-${row.id}`">
              <td>{{ row.班次名称 }}</td>
              <td>{{ row.班次日期 }}</td>
              <td>{{ row.时段 }}</td>
              <td>{{ row.同日 ? '是' : '否' }}</td>
              <td>{{ row.重合 ? '是' : '否' }}</td>
              <td><code>{{ row.凭据编号 }}</code></td>
            </tr>
            <tr v-if="!sameNameRows.length"><td colspan="6" class="empty-state">没有同名班次</td></tr>
          </tbody>
        </table>
      </article>
    </div>

    <div v-if="status" class="shift-result" data-testid="status-result">
      <article class="shift-card" data-testid="status-eligibility">
        <h4>{{ status.班次名称 }} · {{ status.班次日期 }}</h4>
        <dl>
          <dt>查询窗口</dt><dd>{{ status.查询窗口 }}</dd>
          <dt>判定时段</dt><dd>{{ status.判定时段 }}</dd>
          <dt>前序交班</dt><dd>{{ status.前序交班.状态 }}（原号 {{ status.前序交班.原号 || '—' }}）</dd>
          <dt>接班回执</dt><dd>{{ status.接班回执.状态 }}（原号 {{ status.接班回执.原号 || '—' }}）</dd>
          <dt>后续预约</dt><dd>{{ status.已有后续预约 ? '已有' : '无' }}</dd>
          <dt>开工资格</dt><dd data-testid="status-state">{{ status.开工资格 }}</dd>
        </dl>
        <p :class="status.可实际开工 ? 'ok-text' : 'error-text'" data-testid="status-message">
          {{ status.开工说明 }}
        </p>
      </article>

      <article class="shift-card wide" data-testid="status-reservations">
        <h4>后续预约 / 本班预约</h4>
        <table class="data-table">
          <thead>
            <tr><th>班次</th><th>时段</th><th>类型</th><th>状态</th><th>开工</th><th>凭据</th></tr>
          </thead>
          <tbody>
            <tr v-for="row in reservationRows" :key="String(row.id)" :data-testid="`reservation-${row.id}`">
              <td>{{ row.班次名称 }}</td>
              <td>{{ row.时段 }}</td>
              <td>{{ row.占用类型 }}</td>
              <td>{{ row.状态 }}</td>
              <td>{{ row.开工状态 }}</td>
              <td><code>{{ row.凭据编号 }}</code></td>
            </tr>
            <tr v-if="!reservationRows.length"><td colspan="6" class="empty-state">暂无后续预约</td></tr>
          </tbody>
        </table>
      </article>
    </div>

    <form class="shift-actions" data-testid="shift-actions" @submit.prevent>
      <label>
        <span>接班/接收班次</span>
        <input v-model="actionForm.接收班次" data-testid="action-接收班次" placeholder="乙班" />
      </label>
      <label>
        <span>交接原号</span>
        <input v-model="actionForm.原号" data-testid="action-原号" placeholder="留空按凭据自动生成" />
      </label>
      <label>
        <span>接收班段</span>
        <input v-model="actionForm.接收班段" data-testid="action-接收班段" placeholder="19:00-19:30" />
      </label>
      <button class="btn" data-testid="action-handover" type="button" :disabled="busy" @click="submit('handover')">
        办理交班
      </button>
      <button class="btn" data-testid="action-takeover" type="button" :disabled="busy" @click="submit('takeover')">
        办理接班
      </button>
      <button class="btn" data-testid="action-reply-receive" type="button" :disabled="busy" @click="submit('reply-receive')">
        交班答复接收
      </button>
      <button class="btn" data-testid="action-reply-fail" type="button" :disabled="busy" @click="submit('reply-fail')">
        交班答复失败
      </button>
      <button class="btn" data-testid="action-reserve" type="button" :disabled="busy" @click="submit('reserve')">
        提交预约
      </button>
      <button class="btn" data-testid="action-verify" type="button" :disabled="busy" @click="submit('verify')">
        核销开工权
      </button>
      <button class="btn primary" data-testid="action-start" type="button" :disabled="busy" @click="submit('start')">
        实际开工
      </button>
      <button class="btn ghost" data-testid="action-retry" type="button" :disabled="busy" @click="submit('retry')">
        原号重试
      </button>
    </form>

    <div v-if="receipt" class="shift-card wide" data-testid="shift-receipt">
      <h4>回执（按原号幂等）</h4>
      <dl>
        <dt>原号</dt><dd data-testid="receipt-origin">{{ receipt.原号 }}</dd>
        <dt>动作</dt><dd>{{ receipt.动作 }}</dd>
        <dt>状态</dt><dd data-testid="receipt-status">{{ receipt.状态 }}</dd>
        <dt>交班班段</dt><dd>{{ receipt.交班班段 || '—' }}</dd>
        <dt>接收班段</dt><dd data-testid="receipt-receive-span">{{ receipt.接收班段 || '—' }}</dd>
        <dt>答复</dt><dd>{{ receipt.答复已送达 === false ? '未送达' : '已送达' }}</dd>
        <dt>说明</dt><dd>{{ receipt.说明 }}</dd>
      </dl>
    </div>

    <div v-if="receiptList.length" class="shift-card wide" data-testid="shift-receipt-list">
      <h4>原号回读</h4>
      <table class="data-table">
        <thead><tr><th>原号</th><th>动作</th><th>状态</th><th>接收班次</th><th>接收班段</th><th>说明</th></tr></thead>
        <tbody>
          <tr v-for="row in receiptList" :key="String(row.id)">
            <td>{{ row.原号 }}</td>
            <td>{{ row.动作 }}</td>
            <td>{{ row.状态 }}</td>
            <td>{{ row.接收班次 }}</td>
            <td>{{ row.接收班段 }}</td>
            <td>{{ row.说明 }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'

import {
  handoverShift,
  loadReceipts,
  loadShiftStatus,
  lookupOccupancy,
  registerReservation,
  replyHandover,
  retryHandover,
  startShift,
  takeoverShift,
  verifyOccupancy,
} from '@/api/backend-service'
import type { ModuleMeta } from '@/data/types'
import type { OccupancyView, ReceiptView, SameNameOccupancy, ShiftActionResult } from '@/data/types'

const props = defineProps<{ meta: ModuleMeta }>()

const form = reactive({
  设备编号: 'Q7',
  班次日期: '本日',
  开始时刻: '18:30',
  结束时刻: '19:00',
  班次名称: '甲班',
})
const actionForm = reactive({ 接收班次: '乙班', 原号: '', 接收班段: '19:00-19:30' })
const lookup = ref<Awaited<ReturnType<typeof lookupOccupancy>> | null>(null)
const status = ref<Awaited<ReturnType<typeof loadShiftStatus>> | null>(null)
const receipt = ref<ReceiptView | null>(null)
const receiptList = ref<ReceiptView[]>([])
const errorMessage = ref('')
const notice = ref('')
const busy = ref(false)

const panelTitle = computed(() => {
  if (props.meta.shiftPanel === 'receipts') return '交接回执与原号重试'
  if (props.meta.shiftPanel === 'occupancy') return '按时段登记占用 / 预约'
  return '设备占用与交接工作台'
})
const panelDesc = computed(() =>
  props.meta.shiftPanel === 'receipts'
    ? '按原号回读交班、接班与核销回执；答复没收到时用原号重试。'
    : '按设备编号和接班时段查上一个占用班，拿到凭据后办理交班与接班。',
)

const sameNameRows = computed(() => {
  if (!lookup.value) return [] as SameNameOccupancy[]
  const { 同日, 其他日期 } = lookup.value.同名班次
  return [...同日, ...其他日期]
})
const reservationRows = computed(() => {
  if (!status.value) return [] as OccupancyView[]
  return [...status.value.本班预约, ...status.value.后续预约]
})

function query() {
  return {
    设备编号: form.设备编号.trim(),
    班次日期: form.班次日期,
    开始时刻: form.开始时刻.trim(),
    结束时刻: form.结束时刻.trim(),
    班次名称: form.班次名称.trim(),
    检索日期: form.班次日期,
  }
}

function fail(error: unknown, fallback: string) {
  errorMessage.value = error instanceof Error ? error.message : fallback
}

async function runLookup() {
  busy.value = true
  errorMessage.value = ''
  notice.value = ''
  try {
    const payload = await lookupOccupancy(query())
    if (!payload.ok) throw new Error(payload.message ?? '设备占用查询失败')
    lookup.value = payload
    status.value = null
  } catch (error) {
    fail(error, '设备占用查询失败')
  } finally {
    busy.value = false
  }
}

async function runStatus() {
  busy.value = true
  errorMessage.value = ''
  try {
    const payload = await loadShiftStatus(query())
    if (!payload.ok) throw new Error(payload.message ?? '班次状态读取失败')
    status.value = payload
  } catch (error) {
    fail(error, '班次状态读取失败')
  } finally {
    busy.value = false
  }
}

function baseValues() {
  return {
    设备编号: form.设备编号.trim(),
    班次日期: form.班次日期,
    开始时刻: form.开始时刻.trim(),
    结束时刻: form.结束时刻.trim(),
    班次名称: form.班次名称.trim(),
    凭据编号: lookup.value?.占用凭据.凭据编号 ?? '',
    原号: actionForm.原号.trim(),
    接收班次: actionForm.接收班次.trim(),
    接收班段: actionForm.接收班段.trim(),
  }
}

async function submit(kind: string) {
  busy.value = true
  errorMessage.value = ''
  notice.value = ''
  try {
    let result: ShiftActionResult
    if (kind === 'handover') {
      result = await handoverShift({ ...baseValues(), 接班班段: actionForm.接收班段.trim() })
    } else if (kind === 'takeover') {
      result = await takeoverShift(baseValues())
    } else if (kind === 'reply-receive') {
      result = await replyHandover({ ...baseValues(), 结果: '接收' })
    } else if (kind === 'reply-fail') {
      result = await replyHandover({ ...baseValues(), 结果: '失败' })
    } else if (kind === 'reserve') {
      result = await registerReservation({ ...baseValues(), 占用类型: '预约' })
    } else if (kind === 'verify') {
      result = await verifyOccupancy(baseValues())
    } else if (kind === 'start') {
      result = await startShift(baseValues())
    } else {
      result = await retryHandover({ 原号: actionForm.原号.trim(), 凭据编号: baseValues().凭据编号 })
    }
    receipt.value = result.回执 ?? null
    if (result.凭据编号) lookup.value && (lookup.value.占用凭据.凭据编号 = result.凭据编号)
    receiptList.value = await loadReceipts(
      result.回执?.原号
        ? { 原号: result.回执.原号 }
        : { 凭据编号: baseValues().凭据编号 },
    )
    if (result.ok) {
      notice.value = result.message
      await runStatus()
    } else {
      errorMessage.value = result.message
    }
  } catch (error) {
    fail(error, '交接操作失败')
  } finally {
    busy.value = false
  }
}
</script>
