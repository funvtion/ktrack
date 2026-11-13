<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { isMockMode } from '@/api'
import { useSessionStore } from '@/stores/session'

const session = useSessionStore()
const route = useRoute()
const router = useRouter()

const formRef = ref<FormInstance>()
const submitting = ref(false)
const form = reactive({ username: '', password: '' })

const rules: FormRules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [
    { required: true, message: '请输入口令', trigger: 'blur' },
    { min: 8, message: '演示口令至少 8 位', trigger: 'blur' },
  ],
}

const demos = [
  { label: '学生', username: 'student_demo', hint: '做题 · 错题本 · 学情' },
  { label: '教师', username: 'teacher_demo', hint: '题库 · 组卷 · 班级学情' },
  { label: '管理员', username: 'admin_demo', hint: '用户 · 参数 · 审计' },
]

function fillDemo(username: string): void {
  form.username = username
  form.password = 'KTrackDemo123!'
  ElMessage.info('已填入演示账号，直接点击「登录」')
}

async function submit(): Promise<void> {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  submitting.value = true
  try {
    await session.login({ ...form })
    ElMessage.success('登录成功')
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/dashboard'
    await router.replace(redirect)
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '登录失败')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="auth">
    <section class="auth__brand">
      <div class="auth__logo">KT</div>
      <h1>KTrack</h1>
      <p class="auth__slogan">基于知识追踪的自适应学习与错题诊断平台</p>
      <ul class="auth__points">
        <li><el-icon><TrendCharts /></el-icon> BKT 五参数模型，作答即更新掌握度</li>
        <li><el-icon><Warning /></el-icon> 错题自动归档，按错因归类订正</li>
        <li><el-icon><Reading /></el-icon> 按薄弱知识点推荐下一题</li>
        <li><el-icon><DataAnalysis /></el-icon> 教师班级学情与个人学习曲线</li>
      </ul>
      <div class="auth__meta">
        <span>山东大学 · 软件工程课程设计</span>
        <span>FastAPI + Vue 3</span>
      </div>
    </section>

    <section class="auth__panel">
      <div class="auth__card">
        <h2>登录</h2>
        <p class="auth__sub">使用演示账号或你自己的账号登录，不同角色看到不同的工作台。</p>

        <el-form ref="formRef" :model="form" :rules="rules" label-position="top" @submit.prevent="submit">
          <el-form-item label="用户名" prop="username">
            <el-input v-model="form.username" size="large" placeholder="student_demo" clearable>
              <template #prefix><el-icon><User /></el-icon></template>
            </el-input>
          </el-form-item>
          <el-form-item label="口令" prop="password">
            <el-input
              v-model="form.password"
              type="password"
              size="large"
              show-password
              placeholder="至少 8 位"
              @keyup.enter="submit"
            >
              <template #prefix><el-icon><Lock /></el-icon></template>
            </el-input>
          </el-form-item>

          <el-button type="primary" size="large" class="auth__submit" :loading="submitting" @click="submit">
            登 录
          </el-button>
        </el-form>

        <div class="auth__demo">
          <div class="auth__demo-title">
            演示账号（公开口令 KTrackDemo123!）
            <el-tag v-if="isMockMode" size="small" type="warning" effect="plain">本地 Mock</el-tag>
          </div>
          <div class="auth__demo-list">
            <button v-for="item in demos" :key="item.username" type="button" class="auth__demo-item" @click="fillDemo(item.username)">
              <strong>{{ item.label }}</strong>
              <span>{{ item.hint }}</span>
            </button>
          </div>
        </div>

        <div class="auth__foot">
          还没有账号？<router-link to="/register">注册学生账号</router-link>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.auth {
  min-height: 100vh;
  display: grid;
  grid-template-columns: minmax(0, 1.05fr) minmax(420px, 0.95fr);
  background: #fff;
}

.auth__brand {
  position: relative;
  padding: 56px 64px;
  color: #fff;
  background:
    radial-gradient(1200px 500px at 10% 10%, rgba(20, 184, 166, 0.35), transparent 60%),
    radial-gradient(900px 600px at 90% 90%, rgba(47, 107, 255, 0.45), transparent 55%),
    linear-gradient(160deg, #0b1730 0%, #122a52 100%);
  display: flex;
  flex-direction: column;
}

.auth__logo {
  width: 46px;
  height: 46px;
  border-radius: 12px;
  display: grid;
  place-items: center;
  font-weight: 700;
  letter-spacing: 0.5px;
  color: #0b1730;
  background: linear-gradient(135deg, #7dd3fc, #14b8a6);
}

.auth__brand h1 {
  margin-top: 22px;
  font-size: 34px;
  letter-spacing: 1px;
  color: #fff;
}

.auth__slogan {
  margin: 10px 0 0;
  font-size: 15px;
  color: #a9bad8;
  letter-spacing: 0.3px;
}

.auth__points {
  list-style: none;
  padding: 0;
  margin: 44px 0 0;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.auth__points li {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 13.5px;
  color: #cfdcf0;
}

.auth__points .el-icon {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  display: grid;
  place-items: center;
  background: rgba(255, 255, 255, 0.1);
  color: #7dd3fc;
}

.auth__meta {
  margin-top: auto;
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  color: #8598b8;
}

.auth__panel {
  display: grid;
  place-items: center;
  padding: 40px 24px;
  background: #f7f9fd;
}

.auth__card {
  width: 100%;
  max-width: 400px;
  padding: 34px 32px 28px;
  background: #fff;
  border: 1px solid var(--kt-border);
  border-radius: 16px;
  box-shadow: var(--kt-shadow);
}

.auth__card h2 {
  font-size: 22px;
}

.auth__sub {
  margin: 8px 0 22px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--kt-text-muted);
}

.auth__submit {
  width: 100%;
  margin-top: 4px;
  letter-spacing: 4px;
}

.auth__demo {
  margin-top: 24px;
  padding-top: 18px;
  border-top: 1px dashed var(--kt-border);
}

.auth__demo-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--kt-text-muted);
}

.auth__demo-list {
  margin-top: 10px;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}

.auth__demo-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px;
  text-align: left;
  border: 1px solid var(--kt-border);
  border-radius: 9px;
  background: #fbfcfe;
  cursor: pointer;
  transition: all 0.18s ease;
}

.auth__demo-item:hover {
  border-color: var(--kt-primary);
  background: #f3f7ff;
}

.auth__demo-item strong {
  font-size: 13px;
  color: var(--kt-text);
}

.auth__demo-item span {
  font-size: 11px;
  color: var(--kt-text-muted);
  line-height: 1.4;
}

.auth__foot {
  margin-top: 20px;
  font-size: 12.5px;
  color: var(--kt-text-muted);
  text-align: center;
}

@media (max-width: 980px) {
  .auth {
    grid-template-columns: minmax(0, 1fr);
  }
  .auth__brand {
    display: none;
  }
  .auth__panel {
    min-height: 100vh;
  }
}
</style>
