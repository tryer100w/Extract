<template>
  <div class="history-view">
    <el-card>
      <template #header>
        <div class="card-header">
          <h2>任务历史</h2>
          <el-button type="primary" @click="loadJobs">刷新</el-button>
        </div>
      </template>

      <el-form inline @submit.prevent="loadJobs">
        <el-form-item label="工号">
          <el-input v-model="filters.employeeId" placeholder="工号" clearable />
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="filters.status" placeholder="全部" clearable>
            <el-option label="上传中" value="uploaded" />
            <el-option label="处理中" value="processing" />
            <el-option label="未检测仓位" value="pending_slot_detection" />
            <el-option label="仓位审核" value="waiting_slot_review" />
            <el-option label="元件审核" value="waiting_component_review" />
            <el-option label="已完成" value="completed" />
            <el-option label="失败" value="failed" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" native-type="submit">查询</el-button>
        </el-form-item>
      </el-form>

      <el-table :data="jobs" v-loading="loading" stripe>
        <el-table-column prop="job_id" label="任务ID" width="200" />
        <el-table-column prop="employee_id" label="工号" width="120" />
        <el-table-column prop="source_pdf_name" label="文件名" />
        <el-table-column prop="status" label="状态" width="120">
          <template #default="{ row }">
            <el-tag :type="getStatusType(row.status)">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" label="创建时间" width="180" />
        <el-table-column label="操作" width="200" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" size="small" @click="goToAnnotate(row)">
              {{ getActionText(row.status) }}
            </el-button>
            <el-button type="success" size="small" @click="goToResult(row)" :disabled="row.status !== 'completed'">
              结果
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { jobApi } from '@/api'

const router = useRouter()
const loading = ref(false)
const jobs = ref([])
const filters = reactive({
  employeeId: '',
  status: ''
})

const loadJobs = async () => {
  loading.value = true
  try {
    const response = await jobApi.list({
      employee_id: filters.employeeId,
      status: filters.status
    })
    jobs.value = Array.isArray(response.data) ? response.data : (response.data.jobs || [])
  } catch (error) {
    console.error('加载失败', error)
  } finally {
    loading.value = false
  }
}

const getStatusType = (status) => {
  const map = {
    uploaded: 'info',
    processing: 'warning',
    pending_slot_detection: 'warning',
    waiting_slot_review: 'warning',
    waiting_component_review: 'warning',
    completed: 'success',
    failed: 'danger'
  }
  return map[status] || 'info'
}

const getActionText = (status) => {
  const map = {
    uploaded: '标注',
    processing: '查看',
    pending_slot_detection: '仓位检测',
    waiting_slot_review: '仓位审核',
    waiting_component_review: '元件审核'
  }
  return map[status] || '查看'
}

const goToAnnotate = (job) => {
  if (job.status === 'pending_slot_detection') {
    router.push(`/slot-review/${job.job_id}`)
  } else if (job.status === 'waiting_slot_review') {
    router.push(`/slot-review/${job.job_id}`)
  } else if (job.status === 'waiting_component_review') {
    router.push(`/component-review/${job.job_id}`)
  } else {
    router.push(`/annotate/${job.job_id}`)
  }
}

const goToResult = (job) => {
  router.push(`/result/${job.job_id}`)
}

onMounted(loadJobs)
</script>

<style scoped>
.history-view {
  max-width: 1200px;
  margin: 0 auto;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.card-header h2 {
  margin: 0;
  font-size: 18px;
}
</style>
