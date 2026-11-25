<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { questionApi, type QuestionImportReport } from '@/api'
import { m2ErrorOf, m2ErrorMessage } from '@/utils/m2Error'

const props = defineProps<{ courseId: string; requestOnly: boolean }>()
const emit = defineEmits<{ completed: [] }>()
const visible = defineModel<boolean>({ required: true })

const file = ref<File | null>(null)
const report = ref<QuestionImportReport | null>(null)
const importing = ref(false)
const importError = ref('')

const pendingRequestId = computed(() => report.value?.status === 'pending' ? report.value.request_id : null)

function onFileChange(event: Event): void {
  const input = event.target as HTMLInputElement
  file.value = input.files?.[0] ?? null
  report.value = null
  importError.value = ''
}

function downloadTemplate(): void {
  const content = [
    'question_type,code,stem,knowledge_point_code,options,correct_answer,difficulty',
    'single_choice,Q-NEW-1,方程 x + 1 = 3 的解是？,LINEAR,A. x = 1|B. x = 2|C. x = 3,B. x = 2,1',
    'multiple_choice,Q-NEW-2,下列属于一元二次方程的有？,QUAD,A. x²=1|B. 2x=1|C. x²+x=0,A. x²=1|C. x²+x=0,4',
    'true_false,Q-NEW-3,函数是一一对应的关系。,FUNC,,false,2',
    'fill_blank,Q-NEW-4,合并同类项 2a + 3a = ______。,ALG,,5a,2',
  ].join('\n')
  const blob = new Blob([`\uFEFF${content}`], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = 'ktrack-questions-template.csv'
  anchor.click()
  URL.revokeObjectURL(url)
}

async function submit(): Promise<void> {
  if (importing.value || !file.value || !props.courseId || pendingRequestId.value) return
  importing.value = true
  report.value = null
  importError.value = ''
  try {
    const result = await questionApi.importFile(file.value, props.courseId)
    report.value = result
    if (props.requestOnly) {
      if (pendingRequestId.value) {
        ElMessage.success('导入申请已提交，等待管理员审核')
        emit('completed')
      } else if (!result.errors.length && result.total) {
        importError.value = '服务端未返回待审核申请编号，请在题目申请列表核对结果。'
      }
    } else {
      ElMessage.success(`导入完成：成功 ${result.created} / ${result.total} 行`)
      emit('completed')
    }
  } catch (err) {
    const detail = m2ErrorOf(err)
    importError.value = detail ? m2ErrorMessage(detail) : err instanceof Error ? err.message : 'CSV 导入失败'
  } finally {
    importing.value = false
  }
}

watch(visible, (open) => {
  if (!open) return
  file.value = null
  report.value = null
  importError.value = ''
})
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="requestOnly ? 'CSV 导入申请' : '批量导入题目'"
    width="min(640px, 94vw)"
    destroy-on-close
    :show-close="!importing"
    :close-on-click-modal="!importing"
    :close-on-press-escape="!importing"
  >
    <el-alert type="info" :closable="false" show-icon class="import-alert"
      title="CSV 列：question_type, code, stem, knowledge_point_code, options, correct_answer, difficulty"
    >
      <p>请使用 UTF-8 编码，并把模板中的知识点编码改为所选课程的实际编码。选项和多选答案用 <span class="kt-mono">|</span> 分隔，选择题答案填写完整选项文本。</p>
      <p v-if="requestOnly">全部数据行校验通过后生成一条待审核申请。</p>
    </el-alert>

    <div class="import-actions">
      <el-button size="small" @click="downloadTemplate">下载 CSV 模板</el-button>
      <label for="question-csv-file">CSV 文件</label>
      <input id="question-csv-file" type="file" accept=".csv,text/csv" :disabled="importing" @change="onFileChange" />
    </div>

    <div v-if="report || importError" class="import-report" aria-live="polite">
      <el-alert v-if="importError" type="error" :closable="false" show-icon :title="importError" />
      <template v-if="report">
        <el-alert v-if="requestOnly && pendingRequestId" type="success" :closable="false" show-icon
          :title="`${report.total} 行校验通过，申请状态：待审核`"
        >
          <span>申请编号 <span class="kt-mono">{{ pendingRequestId }}</span></span>
        </el-alert>
        <el-alert v-else-if="requestOnly && report.errors.length" type="warning" :closable="false" show-icon
          :title="`共 ${report.total} 行，${report.errors.length} 行校验失败，未生成申请`"
        />
        <el-alert v-else-if="requestOnly && !report.total" type="warning" :closable="false" show-icon
          title="CSV 中没有数据行，未生成申请"
        />
        <el-alert v-else-if="!requestOnly" :type="report.errors.length ? 'warning' : 'success'" :closable="false" show-icon
          :title="`共 ${report.total} 行：成功 ${report.created} 行，失败 ${report.errors.length} 行`"
        />
        <el-table v-if="report.errors.length" :data="report.errors" size="small" max-height="180">
          <el-table-column prop="row" label="行号" width="80" />
          <el-table-column prop="error" label="错误原因" />
        </el-table>
      </template>
    </div>

    <template #footer>
      <el-button :disabled="importing" @click="visible = false">关闭</el-button>
      <el-button type="primary" :loading="importing" :disabled="!file || !courseId || Boolean(pendingRequestId)" @click="submit">
        {{ requestOnly ? '上传并提交申请' : '开始导入' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.import-alert {
  margin-bottom: 14px;
}

.import-alert p {
  margin: 4px 0 0;
}

.import-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.import-report {
  display: grid;
  gap: 8px;
  margin-top: 12px;
}
</style>
