<template>
  <div class="result-view">
    <el-card v-if="job">
      <template #header>
        <div class="card-header">
          <h2>处理结果 - {{ job.source_pdf_name }}</h2>
          <el-space>
            <el-button @click="downloadExcel" type="success">下载Excel</el-button>
            <el-button @click="downloadPdf" type="info">下载原始PDF</el-button>
            <el-button @click="startNew" type="primary">新建任务</el-button>
          </el-space>
        </div>
      </template>

      <el-descriptions :column="2" border>
        <el-descriptions-item label="任务ID">{{ job.job_id }}</el-descriptions-item>
        <el-descriptions-item label="状态">
          <el-tag :type="getStatusTagType(job.status)">
            {{ getStatusText(job.status) }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="工号">{{ job.employee_id }}</el-descriptions-item>
        <el-descriptions-item label="创建时间">{{ job.created_at }}</el-descriptions-item>
        <el-descriptions-item label="项目编号">{{ job.project_number || '-' }}</el-descriptions-item>
        <el-descriptions-item label="柜体名称">{{ job.cabinet_name || '-' }}</el-descriptions-item>
      </el-descriptions>

      <el-divider />

      <el-result
        v-if="job.status === 'completed'"
        icon="success"
        title="处理完成"
        sub-title="点击上方按钮下载处理结果">
      </el-result>

      <el-result
        v-else
        icon="warning"
        title="处理中"
        sub-title="请稍候...">
      </el-result>
    </el-card>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { jobApi, downloadApi } from '@/api'
import { getStatusText, getStatusTagType } from '@/store/jobStore'

const route = useRoute()
const router = useRouter()
const jobId = route.params.jobId
const job = ref(null)

const loadJob = async () => {
  try {
    const response = await jobApi.get(jobId)
    job.value = response.data.data
  } catch (error) {
    ElMessage.error('加载任务失败')
  }
}

const downloadExcel = () => {
  window.open(downloadApi.getExcel(jobId), '_blank')
}

const downloadPdf = () => {
  window.open(downloadApi.getPdf(jobId), '_blank')
}

const startNew = () => {
  router.push('/upload')
}

onMounted(loadJob)
</script>

<style scoped>
.result-view {
  max-width: 900px;
  margin: 0 auto;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}

.card-header h2 {
  margin: 0;
  font-size: 18px;
}
</style>
