<script setup>
import { ref } from 'vue'

const props = defineProps({
  running: Boolean,
  task: { type: Object, default: null },
  error: { type: String, default: '' },
})
const emit = defineEmits(['submit', 'cancel'])

const query = ref('')
const inv = ref(1)
const risk = ref(1)
</script>

<template>
  <div>
    <h2>🎛️ 控制</h2>
    <div class="card">
      <label class="lbl">分析查询</label>
      <input type="text" v-model="query" placeholder="例如：分析苹果公司股票" />

      <div class="sliders">
        <div>
          <label class="lbl">投资辩论轮次: {{ inv }}</label>
          <input type="range" min="0" max="10" v-model.number="inv" />
        </div>
        <div>
          <label class="lbl">风险辩论轮次: {{ risk }}</label>
          <input type="range" min="0" max="9" v-model.number="risk" />
        </div>
      </div>

      <div class="btns">
        <button :disabled="running || !query.trim()" @click="emit('submit', query.trim(), inv, risk)">
          🚀 开始分析
        </button>
        <button class="secondary" :disabled="!running" @click="emit('cancel')">
          ⏹️ 停止分析
        </button>
        <span v-if="!query.trim() && !running" class="muted">输入查询后按钮可用</span>
      </div>

      <div v-if="running" class="run">🔄 {{ task?.status }}：{{ task?.progress || '进行中…' }}</div>
      <template v-else-if="task">
        <div v-if="task.status === 'failed'" class="err-block">
          <div class="err">❌ 任务失败</div>
          <pre class="err-detail">{{ task.error || task.progress || '未知错误（可查看执行器日志）' }}</pre>
          <div class="muted">可调整查询后重新提交。</div>
        </div>
        <div v-else-if="task.status === 'cancelled'" class="muted">⏹️ 任务已取消</div>
        <div v-else class="ok">✅ 任务 {{ task.status }}</div>
      </template>
      <div v-if="error" class="err">❌ {{ error }}</div>
    </div>
  </div>
</template>

<style scoped>
h2 { font-size: 16px; }
.lbl { display: block; color: var(--muted); font-size: 12px; margin: 8px 0 4px; }
.sliders { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.btns { display: flex; gap: 10px; align-items: center; margin-top: 14px; }
.run { color: var(--run); margin-top: 10px; }
.ok { color: var(--ok); margin-top: 10px; }
.err { color: var(--err); margin-top: 10px; }
.err-block { margin-top: 10px; }
.err-detail {
  white-space: pre-wrap; word-break: break-word;
  background: var(--bg); border: 1px solid var(--border); border-radius: 8px;
  padding: 8px 10px; margin: 6px 0; font-size: 12px; color: var(--text);
  max-height: 160px; overflow: auto;
}
</style>
