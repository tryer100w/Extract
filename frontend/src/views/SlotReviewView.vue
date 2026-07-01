<template>
  <div class="slot-review-view">
    <el-card v-if="job">
      <template #header>
        <h2>仓位审核 - {{ job.source_pdf_name }}</h2>
      </template>

      <el-result
        :icon="job?.status === 'pending_slot_detection' ? 'warning' : 'info'"
        :title="job?.status === 'pending_slot_detection' ? '未检测仓位' : '仓位审核'"
        :sub-title="job?.status === 'pending_slot_detection' ? 'YOLO模型不可用，请手动标注仓位' : '请审核YOLO模型检测到的仓位区域'">
        <template #extra>
          <el-space>
            <el-button type="primary" @click="goToAnnotate">返回标注</el-button>
            <el-button type="success" @click="confirmAndContinue" :disabled="job?.status === 'pending_slot_detection'">确认并继续</el-button>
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
import { jobApi, pipelineApi } from '@/api'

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

const goToAnnotate = () => {
  router.push(`/annotate/${jobId}`)
}

const confirmAndContinue = async () => {
  try {
    await pipelineApi.run(jobId)
    ElMessage.success('已确认，开始元件检测')
    router.push(`/component-review/${jobId}`)
  } catch (error) {
    ElMessage.error('操作失败')
  }
}

onMounted(loadJob)
</script>

<style scoped>
.slot-review-view {
  max-width: 800px;
  margin: 0 auto;
}
</style>
