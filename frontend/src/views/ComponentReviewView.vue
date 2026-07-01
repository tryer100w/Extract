<template>
  <div class="component-review-view">
    <el-card v-if="job">
      <template #header>
        <h2>元件审核 - {{ job.source_pdf_name }}</h2>
      </template>

      <el-result
        icon="info"
        title="元件审核"
        sub-title="请审核OCR识别结果和元件信息">
        <template #extra>
          <el-space>
            <el-button type="primary" @click="goBack">返回</el-button>
            <el-button type="success" @click="confirmAndExport">确认并导出</el-button>
          </el-space>
        </template>
      </el-result>
    </el-card>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { jobApi } from '@/api'

const route = useRoute()
const router = useRouter()
const jobId = route.params.jobId
const job = ref(null)

const loadJob = async () => {
  try {
    const response = await jobApi.get(jobId)
    job.value = response.data
  } catch (error) {
    ElMessage.error('加载任务失败')
  }
}

const goBack = () => {
  router.push(`/slot-review/${jobId}`)
}

const confirmAndExport = async () => {
  ElMessage.success('确认成功，开始导出Excel')
  router.push(`/result/${jobId}`)
}

onMounted(loadJob)
</script>

<style scoped>
.component-review-view {
  max-width: 800px;
  margin: 0 auto;
}
</style>
