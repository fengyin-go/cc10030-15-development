<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in tableColumns" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in tableColumns" :key="column">{{ display(row[column]) }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in actionsFor(row)"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              class="link"
              type="button"
              :data-testid="`detail-${row.id}`"
              @click="openDetail(row)"
            >
              查看详情
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="tableColumns.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="detailRow" class="modal-backdrop" data-testid="detail-modal">
      <div class="modal detail-modal">
        <h3>{{ meta.name }} · 记录 {{ detailRow.id }}</h3>
        <p v-if="meta.detailHint" class="detail-hint">{{ meta.detailHint }}</p>
        <dl class="detail-grid">
          <template v-for="field in detailFields" :key="field">
            <dt>{{ detailLabel(field) }}</dt>
            <dd :data-testid="`detail-${field}`">{{ formatValue(detailRow[field]) }}</dd>
          </template>
        </dl>

        <section v-if="commissionRecords.length" class="detail-section" data-testid="commission-record-list">
          <h4>投用核验记录</h4>
          <table class="data-table compact">
            <thead>
              <tr><th>编号</th><th>投用类型</th><th>状态</th><th>适用范围</th><th>可受理</th><th>说明</th><th>操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in commissionRecords" :key="String(item.投用核验编号)" :data-testid="`commission-record-${item.投用核验编号}`">
                <td>{{ item.投用核验编号 }}</td>
                <td>{{ item.投用类型 }}</td>
                <td>{{ item.status }}</td>
                <td>{{ item.适用范围 }}</td>
                <td>{{ item.可受理 ? '是' : '否' }}</td>
                <td>{{ item.说明 }}</td>
                <td>
                  <button class="link" type="button" :data-testid="`open-commission-${item.投用核验编号}`" @click="openCommission(item.投用核验编号)">
                    打开投用核验
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </section>

        <section v-if="sameVesselRecords.length" class="detail-section" data-testid="same-vessel-records">
          <h4>同船投用安排</h4>
          <ul class="detail-list">
            <li v-for="item in sameVesselRecords" :key="String(item.投用核验编号)">
              投用核验 {{ item.投用核验编号 }}（{{ item.投用类型 }}）：{{ item.status }} · {{ item.说明 }}
            </li>
          </ul>
        </section>

        <div class="page-actions">
          <button class="btn" type="button" @click="detailRow = null">关闭</button>
        </div>
      </div>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const router = useRouter()
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const detailRow = ref<EntryRow | null>(null)
const focusedOnce = ref(false)
const tableColumns = computed(() => [...meta.fields, ...(meta.extraColumns ?? [])])
const detailFields = computed(() => meta.detailFields ?? [...meta.fields, 'status'])
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)
const commissionRecords = computed<Record<string, unknown>[]>(() => {
  const payload = detailRow.value?.投用核验 as Record<string, unknown> | undefined
  const records = payload?.投用核验记录
  return Array.isArray(records) ? (records as Record<string, unknown>[]) : []
})
const sameVesselRecords = computed<Record<string, unknown>[]>(() => {
  const records = detailRow.value?.同船投用记录
  return Array.isArray(records) ? (records as Record<string, unknown>[]) : []
})

function actionsFor(row: EntryRow): string[] {
  const actions = meta.statusActions
    ? (meta.statusActions[String(row.status)] ?? meta.actions)
    : meta.actions
  const hidden = (meta.actionExclusions ?? [])
    .filter((rule) => String(row[rule.field] ?? '') === rule.value)
    .flatMap((rule) => rule.actions)
  return actions.filter((action) => !hidden.includes(action))
}

function display(value: unknown): string {
  return formatValue(value)
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (Array.isArray(value)) {
    return value
      .map((item) => (item && typeof item === 'object'
        ? Object.entries(item as Record<string, unknown>).map(([key, val]) => `${key}：${val}`).join('，')
        : String(item)))
      .join('；')
  }
  if (typeof value === 'object') {
    return Object.entries(value as Record<string, unknown>)
      .map(([key, val]) => `${key}：${formatValue(val)}`)
      .join('；')
  }
  return String(value)
}

function detailLabel(field: string): string {
  return field === 'status' ? '当前状态' : field
}

function openDetail(row: EntryRow) {
  detailRow.value = row
}

function openCommission(commissionId: unknown) {
  detailRow.value = null
  void router.push({ path: '/commission', query: { focus: String(commissionId) } })
}

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
    if (detailRow.value) {
      const refreshed = payload.items.find((item) => item.id === detailRow.value?.id)
      detailRow.value = refreshed ?? null
    }
    applyFocus()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

/** 从其他模块的详情跳转过来时，打开对应的投用核验记录，只应用一次。 */
function applyFocus() {
  const focus = new URLSearchParams(window.location.search).get('focus')
  if (!focus || focusedOnce.value) return
  const target = rows.value.find((row) => String(row.id) === focus)
  if (target) {
    detailRow.value = target
    focusedOnce.value = true
  }
}

onMounted(reload)
</script>
