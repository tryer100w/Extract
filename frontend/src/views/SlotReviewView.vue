<template>
  <div class="slot-review-view">
    <el-card v-if="job">
      <template #header>
        <div class="card-header">
          <h2>仓位审核 - {{ job.source_pdf_name }}</h2>
          <div class="status-badge">
            <el-tag :type="getStatusTagType()" size="small">{{ getStatusText() }}</el-tag>
          </div>
        </div>
      </template>

      <el-result
        v-if="isProcessing"
        icon="loading"
        title="正在提取仓位..."
        sub-title="请等待模型检测完成">
      </el-result>

      <template v-else-if="job?.status === 'pending_slot_detection'">
        <el-result
          icon="warning"
          title="未检测仓位"
          sub-title="YOLO模型不可用，请手动标注仓位">
          <template #extra>
            <el-button type="primary" @click="goToAnnotate">返回标注</el-button>
          </template>
        </el-result>
      </template>

      <template v-else>
        <div v-for="(roi, roiIndex) in slotData.rois" :key="roi.roi_id" class="roi-section">
          <h3>仓位区域 {{ roi.roi_index }} - 检测到 {{ roi.slots.length }} 个仓位</h3>
          <div class="preview-scroll" ref="scrollRefs[roiIndex]">
            <div class="stage" :style="getStageStyle(roiIndex)">
              <div class="rotation-wrapper" :style="getRotationWrapperStyle(roiIndex)">
                <img
                  :src="roi.image_url"
                  class="roi-image"
                  :ref="el => setImageRef(el, roiIndex)"
                  @load="onImageLoad(roiIndex)" />
                <div class="overlay">
                  <div
                    v-for="(slot, slotIndex) in roi.slots"
                    :key="slot.slot_id"
                    class="roi-box slot-box"
                    :class="slot.source === 'manual' ? 'slot-source-manual' : 'slot-source-yolo'"
                    :style="getSlotStyle(slot, roiIndex)">
                    <span class="roi-tag">{{ slot.source === 'manual' ? 'M' : 'Y' }}{{ slotIndex + 1 }}</span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="actions">
          <el-button type="primary" @click="goToAnnotate">返回标注</el-button>
          <el-button type="success" @click="confirmAndContinue" :disabled="!canConfirm">确认并继续</el-button>
        </div>
      </template>
    </el-card>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { jobApi, reviewApi } from '@/api'

const route = useRoute()
const router = useRouter()
const jobId = route.params.jobId
const job = ref(null)
const slotData = ref({ rois: [] })
const isProcessing = ref(true)
let pollTimer = null

const imageRefs = ref([])
const scrollRefs = ref([])
const scaleValues = ref([])
const naturalWidths = ref([])
const naturalHeights = ref([])

const MIN_SCALE = 0.1
const MAX_SCALE = 3

const canConfirm = computed(() => {
  return !isProcessing.value && 
         job.value?.status !== 'pending_slot_detection' && 
         slotData.value.rois.some(r => r.slots && r.slots.length > 0)
})

const getStatusTagType = () => {
  if (isProcessing.value) return 'info'
  if (job.value?.status === 'pending_slot_detection') return 'danger'
  return 'success'
}

const getStatusText = () => {
  if (isProcessing.value) return '正在提取仓位...'
  if (job.value?.status === 'pending_slot_detection') return '未检测仓位'
  return '仓位提取完成'
}

const setImageRef = (el, index) => {
  imageRefs.value[index] = el
}

const clamp = (value, min, max) => {
  return Math.max(min, Math.min(max, value))
}

const normalizeBBox = (bbox, roiIndex) => {
  const naturalWidth = naturalWidths.value[roiIndex] || 0
  const naturalHeight = naturalHeights.value[roiIndex] || 0
  let [x0, y0, x1, y1] = bbox.map((value) => Math.round(Number(value) || 0))
  x0 = clamp(x0, 0, naturalWidth)
  x1 = clamp(x1, 0, naturalWidth)
  y0 = clamp(y0, 0, naturalHeight)
  y1 = clamp(y1, 0, naturalHeight)
  const left = Math.min(x0, x1)
  const right = Math.max(x0, x1)
  const top = Math.min(y0, y1)
  const bottom = Math.max(y0, y1)
  return [left, top, right, bottom]
}

const getStageStyle = (roiIndex) => {
  const naturalWidth = naturalWidths.value[roiIndex] || 0
  const naturalHeight = naturalHeights.value[roiIndex] || 0
  const scale = scaleValues.value[roiIndex] || 1
  if (!naturalWidth || !naturalHeight) {
    return {
      width: '800px',
      height: '600px',
      minHeight: '400px',
    }
  }
  const width = Math.round(naturalHeight * scale)
  const height = Math.round(naturalWidth * scale)
  return {
    width: `${width}px`,
    height: `${height}px`,
  }
}

const getRotationWrapperStyle = (roiIndex) => {
  const naturalWidth = naturalWidths.value[roiIndex] || 0
  const naturalHeight = naturalHeights.value[roiIndex] || 0
  const scale = scaleValues.value[roiIndex] || 1
  if (!naturalWidth || !naturalHeight) {
    return {
      width: '600px',
      height: '800px',
      transform: 'rotate(-90deg)',
      transformOrigin: 'top left',
      marginTop: '600px',
      position: 'absolute',
      top: 0,
      left: 0,
    }
  }
  return {
    width: `${naturalWidth * scale}px`,
    height: `${naturalHeight * scale}px`,
    transform: 'rotate(-90deg)',
    transformOrigin: 'top left',
    marginTop: `${naturalWidth * scale}px`,
    position: 'absolute',
    top: 0,
    left: 0,
  }
}

const getSlotStyle = (slot, roiIndex) => {
  const scale = scaleValues.value[roiIndex] || 1
  const bbox = normalizeBBox(slot.bbox_px || [0, 0, 0, 0], roiIndex)
  const [x0, y0, x1, y1] = bbox
  
  return {
    left: `${x0 * scale}px`,
    top: `${y0 * scale}px`,
    width: `${Math.max(1, (x1 - x0) * scale)}px`,
    height: `${Math.max(1, (y1 - y0) * scale)}px`,
  }
}

const onImageLoad = (roiIndex) => {
  nextTick(() => {
    const image = imageRefs.value[roiIndex]
    if (!image) return
    
    naturalWidths.value[roiIndex] = image.naturalWidth
    naturalHeights.value[roiIndex] = image.naturalHeight
    
    const scrollContainer = scrollRefs.value[roiIndex]
    if (scrollContainer) {
      const availableWidth = Math.max(120, scrollContainer.getBoundingClientRect().width - 24)
      const scale = clamp(availableWidth / image.naturalHeight, MIN_SCALE, MAX_SCALE)
      scaleValues.value[roiIndex] = scale
    }
  })
}

const loadJob = async () => {
  try {
    const response = await jobApi.get(jobId)
    job.value = response.data
  } catch (error) {
    ElMessage.error('加载任务失败')
  }
}

const loadSlotData = async () => {
  try {
    const response = await reviewApi.getSlotReview(jobId)
    slotData.value = response.data
  } catch (error) {
    console.error('加载仓位数据失败', error)
  }
}

const checkProcessing = async () => {
  await loadJob()
  if (job.value?.status === 'waiting_slot_review' || 
      job.value?.status === 'completed') {
    isProcessing.value = false
    await loadSlotData()
    if (pollTimer) {
      clearInterval(pollTimer)
      pollTimer = null
    }
  }
}

const goToAnnotate = () => {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
  router.push(`/annotate/${jobId}`)
}

const confirmAndContinue = async () => {
  if (!canConfirm.value) return
  
  try {
    await reviewApi.saveSlotReview(jobId, slotData.value.rois)
    await jobApi.process(jobId)
    ElMessage.success('已确认仓位，开始元件检测')
    router.push(`/component-review/${jobId}`)
  } catch (error) {
    ElMessage.error('操作失败')
  }
}

onMounted(() => {
  loadJob()
  loadSlotData()
  pollTimer = setInterval(checkProcessing, 3000)
})

onUnmounted(() => {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
})
</script>

<style scoped>
.slot-review-view {
  max-width: 1400px;
  margin: 0 auto;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.status-badge {
  margin-left: 16px;
}

.roi-section {
  margin-bottom: 32px;
}

.roi-section h3 {
  margin: 0 0 16px 0;
  font-size: 16px;
  color: #303133;
}

.preview-scroll {
  overflow: auto;
  max-height: 700px;
  border: 1px solid #dcdfe6;
  border-radius: 8px;
  background: #fff;
}

.stage {
  position: relative;
}

.roi-image {
  display: block;
  width: 100%;
  height: 100%;
}

.rotation-wrapper {
  overflow: hidden;
}

.overlay {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
}

.roi-box {
  position: absolute;
  border: 3px solid #00c853;
  background: rgba(0, 200, 83, 0.08);
  box-shadow:
    0 0 0 1px #fff,
    0 0 0 4px rgba(0, 200, 83, 0.36);
  pointer-events: none;
}

.roi-tag {
  position: absolute;
  top: 4px;
  left: 4px;
  min-width: 24px;
  min-height: 24px;
  padding: 0 7px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 2px solid #fff;
  background: #00a64a;
  color: #fff;
  font-size: 13px;
  font-weight: 800;
  line-height: 1;
  box-shadow: 0 1px 5px rgba(31, 28, 24, 0.42);
}

.slot-source-manual {
  border-color: #00c853;
  background: rgba(0, 200, 83, 0.08);
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px solid #dcdfe6;
}
</style>
