<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { classApi, courseApi, type ClassGroup, type ClassMember, type Course, type InviteCode } from '@/api'
import { formatDate, percent } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

const loading = ref(true)
const error = ref('')
const classes = ref<ClassGroup[]>([])
const courses = ref<Course[]>([])
const selectedId = ref('')
const members = ref<ClassMember[]>([])
const invites = ref<InviteCode[]>([])
const detailLoading = ref(false)
const detailError = ref('')
let detailRequest = 0

const selected = computed(() => classes.value.find((cls) => cls.id === selectedId.value) ?? null)

const createVisible = ref(false)
const createRef = ref<FormInstance>()
const creating = ref(false)
const createForm = reactive({ course_id: '', name: '' })
const createRules: FormRules = {
  course_id: [{ required: true, message: '请选择课程', trigger: 'change' }],
  name: [{ required: true, message: '请输入班级名称', trigger: 'blur' }],
}

async function loadClasses(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const [classList, coursePage] = await Promise.all([
      classApi.list(),
      courseApi.list({ page: 1, page_size: 50 }),
    ])
    classes.value = classList
    courses.value = coursePage.items
    if (!classList.some((group) => group.id === selectedId.value)) {
      selectedId.value = classList[0]?.id ?? ''
    }
    await loadDetail()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '班级加载失败'
  } finally {
    loading.value = false
  }
}

async function loadDetail(): Promise<void> {
  const request = ++detailRequest
  const classId = selectedId.value
  if (!classId) return
  detailLoading.value = true
  detailError.value = ''
  try {
    const [memberList, inviteList] = await Promise.all([
      classApi.members(classId),
      classApi.inviteCodes(classId),
    ])
    if (request !== detailRequest) return
    members.value = memberList
    invites.value = inviteList
  } catch (err) {
    if (request === detailRequest) {
      detailError.value = err instanceof Error ? err.message : '班级详情加载失败'
    }
  } finally {
    if (request === detailRequest) detailLoading.value = false
  }
}

async function selectClass(id: string): Promise<void> {
  selectedId.value = id
  await loadDetail()
}

async function submitCreate(): Promise<void> {
  const valid = await createRef.value?.validate().catch(() => false)
  if (!valid) return
  creating.value = true
  try {
    const created = await classApi.create({ ...createForm })
    ElMessage.success(`班级「${created.name}」已创建，并生成邀请码`)
    createVisible.value = false
    createForm.name = ''
    selectedId.value = created.id
    await loadClasses()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '创建失败')
  } finally {
    creating.value = false
  }
}

async function createInvite(): Promise<void> {
  const classId = selectedId.value
  if (!classId) return
  try {
    const invite = await classApi.createInvite(classId)
    ElMessage.success(`新邀请码：${invite.code}`)
    if (selectedId.value === classId) await loadDetail()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '生成失败')
  }
}

async function revoke(invite: InviteCode): Promise<void> {
  try {
    await ElMessageBox.confirm(`撤销后学生将无法再用 ${invite.code} 加入班级，确认撤销？`, '撤销邀请码', {
      type: 'warning',
      confirmButtonText: '撤销',
    })
  } catch {
    return
  }
  try {
    await classApi.revokeInvite(invite.code)
    ElMessage.success('邀请码已撤销')
    if (selectedId.value === invite.class_id) await loadDetail()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '撤销失败')
  }
}

async function removeMember(member: ClassMember): Promise<void> {
  const group = selected.value
  if (!group) return
  try {
    await ElMessageBox.confirm(`将「${member.display_name}」移出「${group.name}」？`, '移除成员', {
      type: 'warning',
      confirmButtonText: '移除',
    })
  } catch {
    return
  }
  try {
    await classApi.removeMember(group.id, member.user_id)
    ElMessage.success('已移除')
    await loadClasses()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '移除失败')
  }
}

function inviteStatus(invite: InviteCode): '已撤销' | '已过期' | '有效' {
  if (!invite.is_active) return '已撤销'
  return Date.parse(invite.expires_at) <= Date.now() ? '已过期' : '有效'
}

async function copyCode(code: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(code)
    ElMessage.success(`已复制 ${code}`)
  } catch {
    ElMessage.warning('浏览器拒绝了剪贴板访问，请手动选中复制')
  }
}

onMounted(loadClasses)
</script>

<template>
  <div class="kt-page">
    <PageHeader title="班级与邀请码" subtitle="管理课程班名册和六位邀请码。">
      <template #actions>
        <el-button type="primary" @click="createVisible = true">
          <el-icon><Plus /></el-icon>新建班级
        </el-button>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" :empty="!classes.length && !loading" empty-text="还没有班级，先创建一个" @retry="loadClasses">
      <div class="class-layout">
        <aside class="kt-card class-list">
          <div class="class-list__title">我的班级（{{ classes.length }}）</div>
          <button
            v-for="cls in classes"
            :key="cls.id"
            type="button"
            class="class-list__item"
            :class="{ 'is-active': cls.id === selectedId }"
            @click="selectClass(cls.id)"
          >
            <div class="class-list__name">{{ cls.name }}</div>
            <div class="class-list__meta">
              <span>{{ cls.course_name }}</span>
              <span>{{ cls.member_count }} 人</span>
            </div>
          </button>
        </aside>

        <section class="class-detail">
          <AsyncState :loading="detailLoading" :error="detailError" @retry="loadDetail">
            <template v-if="selected">
              <div class="kt-card kt-card--pad detail-head">
                <div>
                  <h2>{{ selected.name }}</h2>
                  <p class="kt-muted">
                    {{ selected.course_name }} · 创建于 {{ formatDate(selected.created_at) }} ·
                    共 {{ members.length }} 名学生
                  </p>
                </div>
                <el-button @click="loadDetail">刷新名册</el-button>
              </div>

              <div class="kt-grid kt-grid--2 detail-grid">
                <div class="kt-card kt-card--pad">
                  <div class="kt-section-title">邀请码</div>
                  <p class="kt-muted hint">把邀请码发给学生，学生在本人的「课程与知识点」页加入。</p>
                  <el-empty v-if="!invites.length" description="暂无邀请码" :image-size="70" />
                  <div class="invite-list">
                    <div v-for="invite in invites" :key="invite.code" class="invite" :class="{ 'is-off': inviteStatus(invite) !== '有效' }">
                      <div class="invite__code kt-mono">{{ invite.code }}</div>
                      <div class="invite__meta">
                        <el-tag size="small" :type="inviteStatus(invite) === '有效' ? 'success' : 'info'">
                          {{ inviteStatus(invite) }}
                        </el-tag>
                        <span class="kt-muted">到期 {{ formatDate(invite.expires_at) }}</span>
                      </div>
                      <div class="invite__actions">
                        <el-button size="small" text type="primary" :disabled="inviteStatus(invite) !== '有效'" @click="copyCode(invite.code)">
                          复制
                        </el-button>
                        <el-button size="small" text type="danger" :disabled="!invite.is_active" @click="revoke(invite)">
                          撤销
                        </el-button>
                      </div>
                    </div>
                  </div>
                  <el-button class="invite__create" @click="createInvite">
                    <el-icon><Refresh /></el-icon>生成新邀请码
                  </el-button>
                </div>

                <div class="kt-card kt-card--pad">
                  <div class="kt-section-title">班级名册</div>
                  <el-empty v-if="!members.length" description="还没有学生加入" :image-size="70" />
                  <el-table v-else :data="members" size="small" max-height="320">
                    <el-table-column prop="display_name" label="学生" min-width="100" />
                    <el-table-column label="平均掌握度" width="130">
                      <template #default="{ row }">
                        {{ row.avg_mastery === null ? '无数据' : percent(row.avg_mastery) }}
                      </template>
                    </el-table-column>
                    <el-table-column label="加入时间" width="110">
                      <template #default="{ row }">{{ formatDate(row.joined_at) }}</template>
                    </el-table-column>
                    <el-table-column label="操作" width="80">
                      <template #default="{ row }">
                        <el-button size="small" text type="danger" @click="removeMember(row)">移除</el-button>
                      </template>
                    </el-table-column>
                  </el-table>
                </div>
              </div>

            </template>
          </AsyncState>
        </section>
      </div>
    </AsyncState>

    <el-dialog v-model="createVisible" title="新建班级" width="440px">
      <el-form ref="createRef" :model="createForm" :rules="createRules" label-width="80px">
        <el-form-item label="所属课程" prop="course_id">
          <el-select v-model="createForm.course_id" placeholder="选择课程" class="full">
            <el-option v-for="course in courses" :key="course.id" :label="course.name" :value="course.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="班级名称" prop="name">
          <el-input v-model="createForm.name" placeholder="例如：2026 级 1 班" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.class-layout {
  display: grid;
  grid-template-columns: 260px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

@media (max-width: 900px) {
  .class-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}

.class-list {
  padding: 10px;
  position: sticky;
  top: 76px;
}

.class-list__title {
  padding: 6px 8px 10px;
  font-size: 12px;
  color: var(--kt-text-muted);
}

.class-list__item {
  width: 100%;
  text-align: left;
  padding: 10px 12px;
  margin-bottom: 6px;
  border: 1px solid transparent;
  border-radius: 10px;
  background: #fbfcfe;
  cursor: pointer;
  transition: all 0.16s ease;
}

.class-list__item:hover {
  background: #f3f7ff;
}

.class-list__item.is-active {
  background: #eef3ff;
  border-color: #c3d3ff;
}

.class-list__name {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--kt-text);
}

.class-list__meta {
  margin-top: 4px;
  display: flex;
  justify-content: space-between;
  font-size: 11.5px;
  color: var(--kt-text-muted);
}

.class-detail {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.detail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.detail-head h2 {
  font-size: 18px;
}

.detail-head p {
  margin: 6px 0 0;
  font-size: 12.5px;
}

.detail-grid {
  align-items: start;
}

.hint {
  margin: -6px 0 12px;
  font-size: 12px;
  line-height: 1.6;
}

.invite-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.invite {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border: 1px dashed var(--kt-border);
  border-radius: 10px;
  background: #fbfcfe;
}

.invite.is-off {
  opacity: 0.55;
}

.invite__code {
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 2px;
  color: var(--kt-primary);
}

.invite__meta {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11.5px;
}

.invite__actions {
  display: flex;
  gap: 2px;
}

.invite__create {
  margin-top: 12px;
  width: 100%;
}

.full {
  width: 100%;
}
</style>
