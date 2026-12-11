<script setup>
import { ref } from 'vue'
import { api } from '../api.js'

const props = defineProps({ data: { type: Object, default: null } })
const downloading = ref('')
const downloadError = ref('')

async function download(fmt) {
  if (!props.data?.session_id) return
  downloading.value = fmt
  downloadError.value = ''
  try {
    await api.download(props.data.session_id, fmt)
  } catch (e) {
    downloadError.value = e.message || '导出失败'
  } finally {
    downloading.value = ''
  }
}
</script>

<template>
  <div>
    <h2>🎯 最终决策</h2>
    <div v-if="!data?.final_results?.final_state?.final_trade_decision" class="card muted">
      尚无最终决策。完成一次完整分析后显示于此。
    </div>
    <div v-else class="card">
      <div class="muted meta">
        会话状态: {{ data.status }}　|　更新时间: {{ (data.updated_at || '').slice(0, 19) }}
      </div>
      <pre class="decision">{{ data.final_results.final_state.final_trade_decision }}</pre>
      <div class="actions">
        <span class="muted">下载报告:</span>
        <button class="dl" :disabled="!!downloading" @click="download('md')">
          {{ downloading === 'md' ? '生成中…' : 'Markdown' }}
        </button>
        <button class="dl" :disabled="!!downloading" @click="download('pdf')">
          {{ downloading === 'pdf' ? '生成中…' : 'PDF' }}
        </button>
        <button class="dl" :disabled="!!downloading" @click="download('docx')">
          {{ downloading === 'docx' ? '生成中…' : 'Word' }}
        </button>
      </div>
      <div v-if="downloadError" class="err">{{ downloadError }}</div>
    </div>
  </div>
</template>

<style scoped>
h2 { font-size: 16px; }
.meta { margin-bottom: 10px; }
.actions { display: flex; gap: 8px; align-items: center; margin-top: 12px; flex-wrap: wrap; }
.actions .muted { font-size: 12px; }
button.dl {
  padding: 6px 12px; border-radius: 8px;
  border: 1px solid var(--border); background: var(--card);
  color: var(--text); font-size: 13px;
}
button.dl:hover:not(:disabled) { border-color: var(--primary); color: var(--primary); }
.err { color: var(--err); margin-top: 8px; font-size: 13px; }
</style>
