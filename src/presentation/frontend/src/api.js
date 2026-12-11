// FastAPI 接口客户端。开发环境走 vite 代理（相对路径），构建后同源。
// 如需指向其他地址: localStorage.setItem('ta_api_base', 'http://host:8000')

const BASE = localStorage.getItem('ta_api_base') || ''
const TOKEN_KEY = 'ta_token'

let token = localStorage.getItem(TOKEN_KEY) || ''

export function setToken(value) {
  token = value || ''
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}

export function getToken() {
  return token
}

function authHeaders(extra = {}) {
  return token ? { ...extra, Authorization: `Bearer ${token}` } : extra
}

async function request(method, path, body) {
  const headers = authHeaders(body !== undefined ? { 'Content-Type': 'application/json' } : {})
  const r = await fetch(BASE + path, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (r.status === 401) {
    setToken('')
    window.dispatchEvent(new Event('ta-unauthorized'))
    throw new Error('未登录或登录已过期')
  }
  return r
}

async function get(path) {
  const r = await request('GET', path)
  if (!r.ok) throw new Error(`GET ${path} → ${r.status}`)
  return r.json()
}

async function post(path, body = {}) {
  const r = await request('POST', path, body)
  const data = await r.json().catch(() => ({}))
  if (!r.ok) {
    const err = new Error(data.detail || `POST ${path} → ${r.status}`)
    err.status = r.status
    throw err
  }
  return data
}

export const api = {
  auth: {
    config: () => get('/api/auth/config'),
    register: (username, password) => post('/api/auth/register', { username, password }),
    login: (username, password) => post('/api/auth/login', { username, password }),
    me: () => get('/api/auth/me'),
  },
  status: () => get('/api/status'),
  ragStatus: () => get('/api/rag/status'),
  sessions: (limit = 20) => get(`/api/sessions?limit=${limit}`),
  session: (id) => get(`/api/sessions/${id}`),
  submit: (query, investRounds, riskRounds) =>
    post('/api/analysis', { query, invest_rounds: investRounds, risk_rounds: riskRounds }),
  task: (taskId) => get(`/api/analysis/${taskId}`),
  cancel: (taskId) => post(`/api/analysis/${taskId}/cancel`),
  exportUrl: (sessionId, fmt = 'md', keyOnly = false) =>
    `${BASE}/api/export/${sessionId}?fmt=${fmt}&key_agents_only=${keyOnly}`,
  // 带鉴权下载（<a href> 不会携带 Authorization，必须用 fetch + blob）
  download: async (sessionId, fmt = 'md', keyOnly = false) => {
    const r = await request('GET', `/api/export/${sessionId}?fmt=${fmt}&key_agents_only=${keyOnly}`)
    if (!r.ok) throw new Error(`导出失败（${r.status}）`)
    const blob = await r.blob()
    const ext = { md: 'md', pdf: 'pdf', docx: 'docx' }[fmt] || 'md'
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `report_${sessionId}.${ext}`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  },
}

// 执行流水线固定顺序（与 domain/service/workflow_policy 一致）
export const PIPELINE = [
  { name: '第0阶段 公司概述', agents: ['company_overview_analyst'] },
  { name: '第1阶段 分析师并行', agents: ['market_analyst', 'sentiment_analyst', 'news_analyst', 'fundamentals_analyst', 'shareholder_analyst', 'product_analyst'] },
  { name: '第2阶段 投资辩论', agents: ['bull_researcher', 'bear_researcher'] },
  { name: '第3阶段 管理层', agents: ['research_manager', 'trader'] },
  { name: '第4阶段 风险辩论', agents: ['aggressive_risk_analyst', 'safe_risk_analyst', 'neutral_risk_analyst'] },
  { name: '第5阶段 最终决策', agents: ['risk_manager'] },
]

export const DISPLAY = {
  company_overview_analyst: '公司概述分析师', market_analyst: '市场分析师',
  sentiment_analyst: '情绪分析师', news_analyst: '新闻分析师',
  fundamentals_analyst: '基本面分析师', shareholder_analyst: '股东分析师',
  product_analyst: '产品分析师', bull_researcher: '看涨研究员',
  bear_researcher: '看跌研究员', research_manager: '研究经理',
  trader: '交易员', aggressive_risk_analyst: '激进风险分析师',
  safe_risk_analyst: '保守风险分析师', neutral_risk_analyst: '中性风险分析师',
  risk_manager: '风险经理',
}
