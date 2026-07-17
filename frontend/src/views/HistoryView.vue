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
        <el-form-item label="开始日期">
          <el-date-picker
            v-model="filters.startDate"
            type="date"
            placeholder="开始日期"
            value-format="YYYY-MM-DD"
            clearable
          />
        </el-form-item>
        <el-form-item label="结束日期">
          <el-date-picker
            v-model="filters.endDate"
            type="date"
            placeholder="结束日期"
            value-format="YYYY-MM-DD"
            clearable
          />
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="filters.status" placeholder="全部" clearable>
            <el-option label="已上传" value="uploaded" />
            <el-option label="标注中" value="annotating" />
            <el-option label="正在检测仓位" value="processing_slot_yolo" />
            <el-option label="等待检测仓位" value="pending_slot_detection" />
            <el-option label="等待仓位审核" value="waiting_slot_review" />
            <el-option label="正在检测元件" value="processing_component_yolo" />
            <el-option label="等待元件审核" value="waiting_component_review" />
            <el-option label="正在OCR识别" value="processing_ocr" />
            <el-option label="正在生成Excel" value="processing_excel" />
            <el-option label="已完成" value="completed" />
            <el-option label="失败" value="failed" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" native-type="submit">查询</el-button>
          <el-button @click="resetFilters">重置</el-button>
        </el-form-item>
      </el-form>

      <el-table :data="jobs" v-loading="loading" stripe>
        <el-table-column prop="job_id" label="任务ID" width="200" />
        <el-table-column prop="employee_id" label="工号" width="120" />
        <el-table-column prop="source_pdf_name" label="文件名" />
        <el-table-column prop="status" label="状态" width="120">
          <template #default="{ row }">
            <el-tag :type="getStatusType(row.status)">{{ getStatusDisplayText(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" label="创建时间" width="180" />
        <el-table-column label="操作" width="300" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" size="small" @click="goToAnnotate(row)">
              {{ getActionText(row.status) }}
            </el-button>
            <el-button type="success" size="small" @click="goToResult(row)" :disabled="row.status !== 'completed'">
              结果
            </el-button>
            <el-button type="info" size="small" @click="goToSlotReview(row)" :disabled="row.status !== 'completed'">
              仓位审核
            </el-button>
            <el-button type="warning" size="small" @click="goToComponentReview(row)" :disabled="row.status !== 'completed'">
              元件审核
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
import { getStatusText, getStatusTagType } from '@/store/jobStore'

const router = useRouter()
const loading = ref(false)
const jobs = ref([])
const filters = reactive({
  employeeId: '',
  startDate: '',
  endDate: '',
  status: ''
})

const loadJobs = async () => {
  loading.value = true
  try {
    const params = {}
    if (filters.employeeId) params.employee_id = filters.employeeId
    if (filters.startDate) params.start_date = filters.startDate
    if (filters.endDate) params.end_date = filters.endDate
    if (filters.status) params.status = filters.status
    
    const response = await jobApi.list(params)
    jobs.value = Array.isArray(response.data) ? response.data : (response.data.jobs || [])
  } catch (error) {
    console.error('加载失败', error)
  } finally {
    loading.value = false
  }
}

const resetFilters = () => {
  filters.employeeId = ''
  filters.startDate = ''
  filters.endDate = ''
  filters.status = ''
  loadJobs()
}

const getStatusType = (status) => {
  return getStatusTagType(status)
}

const getStatusDisplayText = (status) => {
  return getStatusText(status)
}

const getActionText = (status) => {
  const map = {
    uploaded: '标注',
    annotating: '标注',
    processing_slot_yolo: '查看',
    processing_component_yolo: '查看',
    processing_ocr: '查看',
    processing_excel: '查看',
    pending_slot_detection: '仓位检测',
    waiting_slot_review: '仓位审核',
    waiting_component_review: '元件审核',
    completed: '结果',
    failed: '查看'
  }
  return map[status] || '查看'
}

const goToAnnotate = (job) => {
  if (job.status === 'pending_slot_detection') {
    router.push(`/slot-review/${job.job_id}`)
  } else if (job.status === 'waiting_slot_review' || job.status === 'processing_slot_yolo') {
    router.push(`/slot-review/${job.job_id}`)
  } else if (job.status === 'waiting_component_review' || 
             job.status === 'processing_component_yolo' || 
             job.status === 'processing_ocr' || 
             job.status === 'processing_excel') {
    router.push(`/component-review/${job.job_id}`)
  } else if (job.status === 'completed') {
    router.push(`/result/${job.job_id}`)
  } else {
    router.push(`/annotate/${job.job_id}`)
  }
}

const goToResult = (job) => {
  router.push(`/result/${job.job_id}`)
}

const goToSlotReview = (job) => {
  router.push(`/slot-review/${job.job_id}`)
}

const goToComponentReview = (job) => {
  router.push(`/component-review/${job.job_id}`)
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
