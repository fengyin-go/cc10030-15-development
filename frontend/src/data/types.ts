/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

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
  metrics: string[]
  /** 只读展示列，不进入登记表单。 */
  extraColumns?: string[]
  /** 各状态可执行的动作；未配置时展示全部动作。 */
  statusActions?: Record<string, string[]>
  /** 按业务字段值隐藏不适用动作，例如远洋申请不出现「送泊位经办员」。 */
  actionExclusions?: { field: string; value: string; actions: string[] }[]
  /** 详情面板展示的字段。 */
  detailFields?: string[]
  /** 详情面板提示语。 */
  detailHint?: string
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
