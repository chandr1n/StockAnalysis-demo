<script setup>
import { onMounted, onUnmounted, ref, computed } from 'vue'
import { api, setToken } from './api.js'
import AuthView from './components/AuthView.vue'
import StatusPanel from './components/StatusPanel.vue'
import ControlPanel from './components/ControlPanel.vue'
import FinalDecision from './components/FinalDecision.vue'
import PipelineView from './components/PipelineView.vue'

const apiDown = ref(false)
const authChecked = ref(false)
const user = ref(null)
const loading = ref(true)
const status = ref({})
const rag = ref({})
const sessions = ref([])
const selectedId = ref('')          // '' = 最新会话
const sessionFilter = ref('')
const sessionData = ref(null)
const taskId = ref(localStorage.getItem('ta_task_id') || '')
const task = ref(null)
const submitError = ref('')

let timer = null
let ragAt = 0

const viewingData = computed(() => sessionData.value)
const filteredSessions = computed(() => {
  const kw = sessionFilter.value.trim().toLowerCase()
  if (!kw) return sessions.value
  return sessions.value.filter(s =>
    (s.query || '').toLowerCase().includes(kw) ||
    (s.session_id || '').toLowerCase().includes(kw))
})

// RAG 状态变化慢（Milvus 块数），30 秒刷新一次即可，避免每 5 秒查库
async function refreshRag(force = false) {
  if (!force && Date.now() - ragAt < 30000) return
  try {
    rag.value = await api.ragStatus()
    ragAt = Date.now()
  } catch { /* 状态面板降级，不影响主流程 */ }
}

async function refresh() {
  if (!user.value) return
  try {
    status.value = await api.status()
    sessions.value = await api.sessions(50)
    refreshRag()
    apiDown.value = false
  } catch {
    apiDown.value = true
    loading.value = false
    return
  }
  // 展示目标: 未选历史时取最新；选中会话已不存在则回退最新
  const target = selectedId.value
    ? sessions.value.find(s => s.session_id === selectedId.value)
    : sessions.value[0]
  if (target) {
    try { sessionData.value = await api.session(target.session_id) } catch {}
  } else if (!sessions.value.length) {
    sessionData.value = null
  }
  loading.value = false
  // 当前任务状态
  if (taskId.value) {
    try {
      task.value = await api.task(taskId.value)
      localStorage.setItem('ta_task_id', taskId.value)
      if (['completed', 'failed', 'cancelled'].includes(task.value.status)) {
        // 刚结束 → 未手动选历史时强制取最新会话展示结果
        if (!selectedId.value && sessions.value.length) {
          sessionData.value = await api.session(sessions.value[0].session_id)
        }
      }
    } catch {
      task.value = null
      taskId.value = ''
      localStorage.removeItem('ta_task_id')
    }
  }
}

async function onSubmit(query, inv, risk) {
  submitError.value = ''
  try {
    const r = await api.submit(query, inv, risk)
    taskId.value = r.task_id
    task.value = { task_id: r.task_id, status: 'queued', progress: '已提交' }
    selectedId.value = ''
    await refresh()
  } catch (e) {
    submitError.value = e.message
  }
}

async function onCancel() {
  if (!taskId.value) return
  try { await api.cancel(taskId.value) } catch {}
  await refresh()
}

function onSelectSession(id) {
  selectedId.value = id || ''
  refresh()
}

function resetSessionView() {
  selectedId.value = ''
  sessionFilter.value = ''
  sessionData.value = null
  sessions.value = []
  task.value = null
  taskId.value = ''
  localStorage.removeItem('ta_task_id')
}

function onUnauthorized() {
  user.value = null
  resetSessionView()
}

async function bootstrap() {
  try {
    await api.auth.config()
  } catch {
    apiDown.value = true
    authChecked.value = true
    return
  }
  try {
    user.value = await api.auth.me()
  } catch {
    user.value = null
  }
  authChecked.value = true
  if (user.value) await refresh()
}

async function onLogin(u) {
  user.value = u
  resetSessionView()
  loading.value = true
  await refresh()
}

function logout() {
  setToken('')
  onUnauthorized()
}

onMounted(async () => {
  window.addEventListener('ta-unauthorized', onUnauthorized)
  await bootstrap()
  timer = setInterval(() => { if (user.value) refresh() }, 5000)
})
onUnmounted(() => {
  clearInterval(timer)
  window.removeEventListener('ta-unauthorized', onUnauthorized)
})

const running = computed(() =>
  task.value && ['queued', 'running'].includes(task.value.status))
</script>

<template>
  <div class="page">
    <div class="topbar">
      <h1>🛰️ TradingAgents 流程监控台（DDD 版）</h1>
      <div v-if="user" class="userbox">
        <span class="muted">👤 {{ user.username }}</span>
        <button class="secondary small" @click="logout">退出登录</button>
      </div>
    </div>

    <div v-if="apiDown" class="card err-block">
      ❌ 无法连接 API 服务（默认 http://127.0.0.1:8000）。请先启动:
      <pre>uvicorn src.presentation.api.main:app --port 8000</pre>
    </div>

    <div v-else-if="!authChecked" class="card muted">正在检查登录状态…</div>

    <AuthView v-else-if="!user" @success="onLogin" />

    <div v-else-if="loading" class="skeleton-grid">
      <div v-for="i in 3" :key="i" class="card sk-card">
        <div class="sk-line w40"></div>
        <div class="sk-line w70 tall"></div>
        <div class="sk-line w90"></div>
        <div class="sk-line w60"></div>
      </div>
    </div>

    <template v-else>
      <StatusPanel :status="status" :rag="rag" />
      <hr />
      <ControlPanel
        :running="!!running" :task="task" :error="submitError"
        @submit="onSubmit" @cancel="onCancel" />
      <hr />
      <div v-if="sessions.length" class="session-bar">
        <label>查看会话（默认=最新）</label>
        <div class="session-controls">
          <input type="text" v-model="sessionFilter" class="filter"
                 placeholder="搜索问题 / 会话 ID…" />
          <select :value="selectedId" @change="onSelectSession($event.target.value)">
            <option value="">最新会话</option>
            <option v-for="s in filteredSessions" :key="s.session_id" :value="s.session_id">
              {{ (s.query || '（无查询）').slice(0, 30) }} · {{ (s.created_at || '').slice(5, 16).replace('T', ' ') }}
            </option>
          </select>
          <span class="muted count">{{ filteredSessions.length }} 条</span>
        </div>
        <div v-if="sessionFilter && !filteredSessions.length" class="muted">
          没有匹配「{{ sessionFilter }}」的会话
        </div>
      </div>
      <div v-else class="card empty">
        👋 还没有分析记录。输入查询并点击「开始分析」，完成后会显示在这里。
      </div>
      <FinalDecision v-if="sessions.length || running" :data="viewingData" />
      <PipelineView v-if="sessions.length || running" :data="viewingData" />
    </template>
  </div>
</template>

<style scoped>
.page { max-width: 1200px; margin: 0 auto; padding: 20px 24px 60px; }
.topbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.userbox { display: flex; align-items: center; gap: 10px; white-space: nowrap; }
button.small { padding: 6px 12px; font-size: 13px; }
h1 { font-size: 22px; }
hr { border: none; border-top: 1px solid var(--border); margin: 18px 0; }
.err-block { color: var(--err); }
.err-block pre { background: var(--bg); padding: 8px; border-radius: 6px; }
.session-bar { margin-bottom: 14px; }
.session-bar label { display: block; color: var(--muted); font-size: 12px; margin-bottom: 6px; }
.session-controls { display: flex; gap: 10px; align-items: center; }
.session-controls .filter { max-width: 280px; }
.session-controls select { flex: 1; max-width: 480px; }
.session-controls .count { white-space: nowrap; font-size: 12px; }
.empty { color: var(--muted); text-align: center; padding: 28px 16px; }

/* 首屏骨架 */
.skeleton-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 8px; }
@media (max-width: 900px) { .skeleton-grid { grid-template-columns: 1fr; } }
.sk-line {
  height: 12px; border-radius: 6px; margin-bottom: 10px;
  background: linear-gradient(90deg, var(--border) 25%, var(--bg) 50%, var(--border) 75%);
  background-size: 200% 100%;
  animation: shimmer 1.4s infinite;
}
.sk-line.tall { height: 26px; }
.sk-line.w40 { width: 40%; } .sk-line.w60 { width: 60%; }
.sk-line.w70 { width: 70%; } .sk-line.w90 { width: 90%; }
@keyframes shimmer { 0% { background-position: 200% 0; } 100% { background-position: -200% 0; } }
</style>
