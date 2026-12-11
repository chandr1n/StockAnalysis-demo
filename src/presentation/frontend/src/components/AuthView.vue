<script setup>
import { computed, onMounted, ref } from 'vue'
import { api, setToken } from '../api.js'

const emit = defineEmits(['success'])

const mode = ref('login')          // login | register
const allowRegister = ref(true)
const username = ref('')
const password = ref('')
const confirm = ref('')
const loading = ref(false)
const error = ref('')

const isRegister = computed(() => mode.value === 'register')
const canSubmit = computed(() =>
  username.value.trim().length >= 3 && password.value.length >= 8 && !loading.value)

onMounted(async () => {
  try {
    const cfg = await api.auth.config()
    allowRegister.value = cfg.allow_register !== false
  } catch { /* 保持默认 */ }
})

function switchMode(next) {
  mode.value = next
  error.value = ''
}

async function submit() {
  if (!canSubmit.value) return
  if (isRegister.value && password.value !== confirm.value) {
    error.value = '两次输入的密码不一致'
    return
  }
  loading.value = true
  error.value = ''
  try {
    const result = isRegister.value
      ? await api.auth.register(username.value.trim(), password.value)
      : await api.auth.login(username.value.trim(), password.value)
    setToken(result.token)
    emit('success', result.user)
  } catch (e) {
    error.value = e.message || '操作失败'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="auth-wrap">
    <div class="card auth-card">
      <h2>🛰️ TradingAgents 流程监控台</h2>
      <p class="muted">登录后只能看到自己的分析会话</p>

      <div class="tabs">
        <button class="tab" :class="{ active: !isRegister }" @click="switchMode('login')">登录</button>
        <button v-if="allowRegister" class="tab" :class="{ active: isRegister }"
                @click="switchMode('register')">注册</button>
      </div>

      <label class="lbl">用户名</label>
      <input v-model="username" type="text" autocomplete="username"
             placeholder="3~32 位字母、数字、下划线或中文" @keyup.enter="submit" />

      <label class="lbl">密码</label>
      <input v-model="password" type="password"
             :autocomplete="isRegister ? 'new-password' : 'current-password'"
             placeholder="至少 8 位" @keyup.enter="submit" />

      <template v-if="isRegister">
        <label class="lbl">确认密码</label>
        <input v-model="confirm" type="password" autocomplete="new-password"
               placeholder="再次输入密码" @keyup.enter="submit" />
      </template>

      <div v-if="error" class="err">❌ {{ error }}</div>

      <button class="submit" :disabled="!canSubmit" @click="submit">
        {{ loading ? '请稍候…' : (isRegister ? '注册并登录' : '登录') }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.auth-wrap { min-height: 70vh; display: flex; align-items: center; justify-content: center; }
.auth-card { width: 100%; max-width: 380px; padding: 26px 28px; }
h2 { font-size: 18px; margin: 0 0 6px; }
.muted { color: var(--muted); font-size: 13px; margin: 0 0 18px; }
.tabs { display: flex; gap: 8px; margin-bottom: 8px; }
.tab {
  flex: 1; background: transparent; color: var(--muted);
  border: 1px solid var(--border); border-radius: 8px; padding: 8px;
}
.tab.active { color: var(--primary); border-color: var(--primary); font-weight: 600; }
.lbl { display: block; color: var(--muted); font-size: 12px; margin: 12px 0 5px; }
.err { color: var(--err); margin-top: 12px; font-size: 13px; }
.submit { width: 100%; margin-top: 18px; padding: 10px; }
</style>
