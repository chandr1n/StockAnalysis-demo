<script setup>
import { computed, ref } from 'vue'
import { PIPELINE, DISPLAY } from '../api.js'

const props = defineProps({ data: { type: Object, default: null } })
const active = ref(0)   // 0 = 总览

const agents = computed(() => {
  const m = {}
  for (const a of props.data?.agents || []) {
    if (a.agent_name) m[a.agent_name] = a
  }
  return m
})
const completed = computed(() =>
  Object.values(agents.value).filter(a => a.status === 'completed').length)
const total = computed(() => props.data?.active_agents?.length || 15)

function stageProgress(names) {
  const list = names.map(n => agents.value[n]).filter(Boolean)
  const done = list.filter(a => a.status === 'completed').length
  if (list.some(a => a.status === 'running')) return `🔄 ${done}/${names.length}`
  if (list.some(a => a.status === 'failed')) return `❌ ${done}/${names.length}`
  if (done === names.length) return `✅ ${done}/${names.length}`
  if (done > 0) return `⏳ ${done}/${names.length}`
  return `· 0/${names.length}`
}

function row(name) {
  const a = agents.value[name]
  if (!a) return { 智能体: DISPLAY[name], 状态: '⏳ 待执行', 开始: '', 结束: '', 结果字数: 0 }
  const icon = { completed: '✅', running: '🔄', failed: '❌' }[a.status] || '⏳'
  return {
    智能体: DISPLAY[name],
    状态: `${icon} ${a.status || '未知'}`,
    开始: (a.start_time || '').slice(11, 19),
    结束: (a.end_time || '').slice(11, 19),
    结果字数: (a.result || '').length,
  }
}

const overviewRows = computed(() => {
  const rows = []
  for (const stage of PIPELINE) {
    for (const n of stage.agents) rows.push(row(n))
  }
  return rows
})

function iconOf(a) {
  if (!a) return '⏳'
  return { completed: '✅', running: '🔄', failed: '❌' }[a.status] || '⏳'
}

function timeLine(a) {
  if (!a?.start_time) return '⏳ 待执行'
  let s = `${iconOf(a)} ${a.status}（${(a.start_time || '').slice(11, 19)}`
  if (a.end_time) s += ` → ${(a.end_time || '').slice(11, 19)}`
  s += '）'
  if (a.status === 'completed' && a.result) s += `　结果 ${(a.result || '').length} 字`
  return s
}
</script>

<template>
  <div>
    <h2>🧭 执行流程</h2>
    <div v-if="!data?.agents" class="card muted">
      尚无会话。输入查询并点击「开始分析」后，此处实时显示 15 个智能体的执行状态。
    </div>
    <div v-else>
      <div class="progress-wrap">
        <div class="progress"><div class="bar" :style="{ width: (completed / total * 100) + '%' }"></div></div>
        <span class="muted">完成 {{ completed }}/{{ total }}</span>
      </div>

      <div class="layout">
        <div class="nav">
          <button class="stage-item" :class="{ active: active === 0 }" @click="active = 0">
            📊 总览
          </button>
          <button v-for="(stage, i) in PIPELINE" :key="stage.name"
                  class="stage-item" :class="{ active: active === i + 1 }" @click="active = i + 1">
            {{ stage.name }}<br /><span class="muted" style="font-size:12px">{{ stageProgress(stage.agents) }}</span>
          </button>
        </div>

        <div class="detail card">
          <template v-if="active === 0">
            <table>
              <tr><th>智能体</th><th>状态</th><th>开始</th><th>结束</th><th>结果字数</th></tr>
              <tr v-for="r in overviewRows" :key="r.智能体">
                <td>{{ r.智能体 }}</td>
                <td :class="{ run: r.状态.includes('running'), ok: r.状态.includes('completed') }">{{ r.状态 }}</td>
                <td>{{ r.开始 }}</td>
                <td>{{ r.结束 }}</td>
                <td>{{ r.结果字数 }}</td>
              </tr>
            </table>

            <div class="stats" v-if="data.final_results?.final_state">
              <div class="card"><div class="muted">投资辩论发言</div><b>{{ data.final_results.final_state.investment_debate_state?.count || 0 }}</b></div>
              <div class="card"><div class="muted">风险辩论发言</div><b>{{ data.final_results.final_state.risk_debate_state?.count || 0 }}</b></div>
              <div class="card"><div class="muted">MCP 工具调用</div><b>{{ (data.final_results.final_state.mcp_tool_calls || []).length }}</b></div>
            </div>
          </template>

          <template v-else>
            <p><b>{{ PIPELINE[active - 1].name }}</b>　{{ stageProgress(PIPELINE[active - 1].agents) }}</p>
            <div v-for="n in PIPELINE[active - 1].agents" :key="n" class="card agent-card">
              <div class="agent-line">
                <b>{{ DISPLAY[n] }}</b>
                <span :class="{ run: (agents[n]?.status) === 'running', ok: (agents[n]?.status) === 'completed' }">
                  {{ timeLine(agents[n]) }}
                </span>
              </div>
              <details v-if="(agents[n]?.result) && (agents[n]?.status) === 'completed'">
                <summary class="muted">查看结果</summary>
                <pre class="decision">{{ agents[n].result }}</pre>
              </details>
            </div>
          </template>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
h2 { font-size: 16px; }
.progress-wrap { display: flex; align-items: center; gap: 12px; margin-bottom: 14px; }
.progress { flex: 1; height: 8px; background: var(--border); border-radius: 4px; overflow: hidden; }
.bar { height: 100%; background: var(--primary); transition: width 0.5s; }
.layout { display: grid; grid-template-columns: 220px 1fr; gap: 14px; }
@media (max-width: 800px) { .layout { grid-template-columns: 1fr; } }
.nav { position: sticky; top: 12px; align-self: start; }
.detail { min-height: 200px; }
.stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 14px; }
.agent-card { margin-bottom: 10px; }
.agent-line { display: flex; gap: 16px; flex-wrap: wrap; justify-content: space-between; }
details summary { cursor: pointer; margin-top: 8px; }
</style>
