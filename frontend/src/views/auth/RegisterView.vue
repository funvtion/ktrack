<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { useSessionStore } from '@/stores/session'

const session = useSessionStore()
const router = useRouter()

const formRef = ref<FormInstance>()
const submitting = ref(false)
const form = reactive({
  display_name: '',
  username: '',
  password: '',
  confirm: '',
})

const rules: FormRules = {
  display_name: [{ required: true, message: '请输入姓名或昵称', trigger: 'blur' }],
  username: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    { min: 3, max: 64, message: '用户名长度 3–64', trigger: 'blur' },
    { pattern: /^[a-zA-Z0-9_]+$/, message: '只能包含字母、数字与下划线', trigger: 'blur' },
  ],
  password: [
    { required: true, message: '请输入口令', trigger: 'blur' },
    { min: 8, message: '口令至少 8 位', trigger: 'blur' },
  ],
  confirm: [
    { required: true, message: '请再次输入口令', trigger: 'blur' },
    {
      validator: (_rule, value: string, callback: (error?: Error) => void) => {
        if (value !== form.password) callback(new Error('两次输入的口令不一致'))
        else callback()
      },
      trigger: 'blur',
    },
  ],
}

async function submit(): Promise<void> {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  submitting.value = true
  try {
    const result = await session.register({
      username: form.username,
      password: form.password,
      display_name: form.display_name,
    })
    if (result === 'logged-in') {
      ElMessage.success('注册成功，已自动登录')
      await router.replace('/dashboard')
    } else {
      // 账号已创建但自动登录失败：明确告诉用户去登录，不要谎称已登录
      ElMessage.warning('注册成功，但自动登录未完成，请使用新账号登录')
      await router.replace({ name: 'login', query: { username: form.username } })
    }
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '注册失败')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="register">
    <div class="register__card kt-card kt-card--pad">
      <div class="register__head">
        <div class="register__logo">KT</div>
        <div>
          <h1>注册学生账号</h1>
          <p>教师与管理员账号由管理员在「用户与角色」中分配。</p>
        </div>
      </div>

      <el-form ref="formRef" :model="form" :rules="rules" label-position="top" @submit.prevent="submit">
        <el-form-item label="姓名 / 昵称" prop="display_name">
          <el-input v-model="form.display_name" placeholder="例如：张三" />
        </el-form-item>
        <el-form-item label="用户名" prop="username">
          <el-input v-model="form.username" placeholder="登录用，字母数字下划线" />
        </el-form-item>
        <el-form-item label="口令" prop="password">
          <el-input v-model="form.password" type="password" show-password placeholder="至少 8 位" />
        </el-form-item>
        <el-form-item label="确认口令" prop="confirm">
          <el-input v-model="form.confirm" type="password" show-password @keyup.enter="submit" />
        </el-form-item>

        <el-button type="primary" class="register__submit" :loading="submitting" @click="submit">
          注册并登录
        </el-button>
      </el-form>

      <p class="register__foot">
        已有账号？<router-link to="/login">返回登录</router-link>
      </p>
    </div>
  </div>
</template>

<style scoped>
.register {
  min-height: 100vh;
  display: grid;
  place-items: center;
  padding: 32px 16px;
  background:
    radial-gradient(900px 420px at 15% 0%, rgba(47, 107, 255, 0.12), transparent 60%),
    radial-gradient(700px 380px at 100% 100%, rgba(20, 184, 166, 0.12), transparent 60%),
    var(--kt-bg);
}

.register__card {
  width: 100%;
  max-width: 440px;
}

.register__head {
  display: flex;
  gap: 12px;
  align-items: flex-start;
  margin-bottom: 20px;
}

.register__logo {
  width: 40px;
  height: 40px;
  flex-shrink: 0;
  border-radius: 11px;
  display: grid;
  place-items: center;
  font-weight: 700;
  color: #fff;
  background: linear-gradient(135deg, var(--kt-primary), var(--kt-accent));
}

.register__head h1 {
  font-size: 19px;
}

.register__head p {
  margin: 6px 0 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--kt-text-muted);
}

.register__submit {
  width: 100%;
}

.register__foot {
  margin: 16px 0 0;
  text-align: center;
  font-size: 12.5px;
  color: var(--kt-text-muted);
}
</style>
