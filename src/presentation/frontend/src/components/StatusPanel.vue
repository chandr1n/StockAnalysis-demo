<script setup>
const props = defineProps({
  status: { type: Object, default: () => ({}) },
  rag: { type: Object, default: () => ({}) },
})
const DISPLAY = {
  company_overview_analyst: '公司概述分析师', market_analyst: '市场分析师',
  sentiment_analyst: '情绪分析师', news_analyst: '新闻分析师',
  fundamentals_analyst: '基本面分析师', shareholder_analyst: '股东分析师',
  product_analyst: '产品分析师', bull_researcher: '看涨研究员',
  bear_researcher: '看跌研究员', research_manager: '研究经理',
  trader: '交易员', aggressive_risk_analyst: '激进风险分析师',
  safe_risk_analyst: '保守风险分析师', neutral_risk_analyst: '中性风险分析师',
  risk_manager: '风险经理',
}
</script>

<template>
  <div>
    <h2>🩺 服务状态</h2>
    <div class="grid">
      <div class="card status-block">
        <div class="title">🛰️ MCP 总开关</div>
        <div class="value">{{ status.mcp_enabled ? '🟢 开启' : '⛔ 关闭（省钱模式）' }}</div>
        <div class="detail">{{ status.mcp_enabled ? '数据调用正常发起' : 'MCP_ENABLED=false 时不连接数据服务器' }}</div>
      </div>
      <div class="card status-block">
        <div class="title">🔌 MCP 连接 / 工具</div>
        <div class="value">{{ (status.mcp_total_tools || 0) > 0 ? '✅ 已连接' : '❌ 未连接' }}</div>
        <div class="detail">发现 {{ status.mcp_total_tools || 0 }} 个工具（call_tool / search_tool）</div>
      </div>
      <div class="card status-block">
        <div class="title">🧠 LLM 模型</div>
        <div class="value">{{ status.llm_model || '未配置' }}</div>
        <div class="detail">{{ status.llm_base_url }}</div>
      </div>
      <div class="card status-block">
        <div class="title">🌀 辩论轮次（默认）</div>
        <div class="value">投资 {{ status.max_debate_rounds }} 轮</div>
        <div class="detail">风险辩论 {{ status.max_risk_debate_rounds }} 轮</div>
      </div>
      <div class="card status-block">
        <div class="title">💾 会话存储</div>
        <div class="value">{{ status.session_count || 0 }} 个会话</div>
        <div class="detail">目录: data/dump/；SESSION_STORE=mysql 时以数据库为准</div>
      </div>
      <div class="card status-block">
        <div class="title">🔑 智能体 MCP 权限</div>
        <div class="value">{{ Object.values(status.agent_permissions || {}).filter(Boolean).length }} / {{ Object.keys(status.agent_permissions || {}).length }} 开启</div>
        <div class="detail">运行任务并发上限: {{ status.max_concurrent }}</div>
      </div>
      <div class="card status-block">
        <div class="title">📚 历史分析索引（RAG）</div>
        <div class="value">{{ rag.enabled ? '🟢 开启' : '⛔ 关闭' }}</div>
        <div v-if="rag.enabled" class="detail">
          已索引 {{ rag.store?.chunks || 0 }} 块 · {{ rag.store?.sessions || 0 }} 个会话
        </div>
        <div v-if="rag.enabled" class="detail">
          向量库: {{ rag.store?.available ? `✅ ${rag.store?.collection || ''}` : '❌ Milvus 未连接' }}
        </div>
        <div v-if="rag.enabled && rag.cache?.enabled" class="detail">
          检索缓存: 命中 {{ rag.cache.hit }} / {{ (rag.cache.hit || 0) + (rag.cache.miss || 0) }}
          <span v-if="rag.cache.hit_rate !== null">（{{ (rag.cache.hit_rate * 100).toFixed(0) }}%）</span>
        </div>
        <div v-if="!rag.enabled" class="detail">RAG_ENABLED=false，分析师不调用历史检索</div>
      </div>
      <div class="card status-block">
        <div class="title">🧬 向量模型</div>
        <div class="value">{{ rag.embedding?.model || '未配置' }}</div>
        <div class="detail" v-if="rag.embedding">
          {{ rag.embedding.dimension }} 维 ·
          {{ rag.embedding.model_exists ? '模型文件就绪' : '模型路径不存在' }} ·
          {{ rag.embedding.loaded ? '已加载' : '按需加载' }}
        </div>
        <div class="detail" v-else>RAG 未启用</div>
      </div>
    </div>
    <details class="card perms">
      <summary>智能体 MCP 权限明细</summary>
      <table>
        <tr><th>智能体</th><th>MCP 权限</th></tr>
        <tr v-for="(v, k) in status.agent_permissions || {}" :key="k">
          <td>{{ DISPLAY[k] || k }}</td>
          <td :class="v ? 'ok' : 'muted'">{{ v ? '✅ 开' : '· 关' }}</td>
        </tr>
      </table>
    </details>
  </div>
</template>

<style scoped>
h2 { font-size: 16px; }
.grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
@media (max-width: 900px) { .grid { grid-template-columns: 1fr; } }
.perms { margin-top: 12px; }
.perms summary { cursor: pointer; color: var(--muted); }
</style>
