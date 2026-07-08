<template>
  <div class="component-review-view">
    <el-card v-if="job">
      <template #header>
        <div class="card-header">
          <h2>元件审核 - {{ job.source_pdf_name }}</h2>
          <div class="status-badge">
            <el-tag :type="getStatusTagType()" size="small">{{ getStatusText() }}</el-tag>
          </div>
        </div>
      </template>

      <el-result
        v-if="isProcessing"
        icon="loading"
        title="正在处理..."
        sub-title="请等待元件检测和OCR识别完成">
      </el-result>

      <template v-else>
        <div v-for="roi in componentData.rois" :key="roi.roi_id" class="roi-section">
          <h3>ROI区域 {{ roi.roi_index }} - {{ roi.slots.length }} 个仓位 / {{ getComponentCount(roi) }} 个元件</h3>
          <div class="preview-scroll">
            <div class="stage" :style="getStageStyle(roi)">
              <div class="rotation-wrapper" :style="getRotationWrapperStyle(roi.roi_index)">
                <img
                  :src="roi.image_url"
                  class="roi-image"
                  :ref="el => setImageRef(el, roi.roi_index)"
                  @load="onImageLoad(roi.roi_index)" />
                <div class="overlay">
                  <div
                    v-for="slot in roi.slots"
                    :key="slot.slot_id"
                    class="slot-box"
                    :style="getSlotStyle(slot, roi.roi_index)">
                    <span class="slot-tag">{{ slot.slot_index }}</span>
                  </div>
                  <div
                    v-for="slot in roi.slots"
                    :key="'comp-' + slot.slot_id">
                    <div
                      v-for="(comp, idx) in slot.components"
                      :key="idx"
                      class="component-box"
                      :style="getComponentStyle(comp, roi.roi_index)">
                      <span class="component-label" :style="{ background: getComponentColor(comp.label) }">
                        {{ comp.label }}
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="details-section">
          <h3>元件检测结果</h3>
          <el-table :data="componentTableData" border style="width: 100%" max-height="400">
            <el-table-column prop="roi" label="ROI" width="100" />
            <el-table-column prop="slot" label="仓位" width="80" />
            <el-table-column prop="label" label="元件类型" width="120" />
            <el-table-column prop="score" label="置信度" width="100">
              <template #default="scope">
                <span :style="{ color: scope.row.score >= 0.8 ? '#67c23a' : '#e6a23c' }">
                  {{ scope.row.score.toFixed(4) }}
                </span>
              </template>
            </el-table-column>
            <el-table-column prop="ocr_text" label="OCR识别" min-width="200" />
          </el-table>
        </div>

        <div class="details-section">
          <h3>OCR识别结果</h3>
          <el-table :data="ocrTableData" border style="width: 100%" max-height="300">
            <el-table-column prop="roi" label="ROI" width="100" />
            <el-table-column prop="slot" label="仓位" width="80" />
            <el-table-column prop="text" label="识别文本" min-width="300" />
            <el-table-column prop="confidence" label="置信度" width="100">
              <template #default="scope">
                <span :style="{ color: scope.row.confidence >= 0.8 ? '#67c23a' : '#e6a23c' }">
                  {{ scope.row.confidence.toFixed(4) }}
                </span>
              </template>
            </el-table-column>
          </el-table>
        </div>

        <div class="actions">
          <el-button type="primary" @click="goBack">返回仓位审核</el-button>
          <el-button type="success" @click="confirmAndExport" :disabled="!canConfirm">确认并导出</el-button>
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
const componentData = ref({ rois: [] })
const isProcessing = ref(true)
let pollTimer = null

const imageRefs = ref([])
const scaleValues = ref([])
const naturalWidths = ref([])
const naturalHeights = ref([])

const MIN_SCALE = 0.1
const MAX_SCALE = 3

const canConfirm = computed(() => {
  return !isProcessing.value && componentData.value.rois.length > 0
})

const componentTableData = computed(() => {
  const rows = []
  componentData.value.rois.forEach(roi => {
    roi.slots.forEach(slot => {
      (slot.components || []).forEach(comp => {
        rows.push({
          roi: `ROI ${roi.roi_index}`,
          slot: `#${slot.slot_index}`,
          label: comp.label,
          score: comp.score,
          ocr_text: comp.ocr_text || '',
        })
      })
    })
  })
  return rows
})

const ocrTableData = computed(() => {
  const rows = []
  componentData.value.rois.forEach(roi => {
    roi.slots.forEach(slot => {
      if (slot.ocr_text && slot.ocr_text.trim()) {
        rows.push({
          roi: `ROI ${roi.roi_index}`,
          slot: `#${slot.slot_index}`,
          text: slot.ocr_text,
          confidence: slot.ocr_confidence || 0,
        })
      }
    })
  })
  return rows
})

const getStatusTagType = () => {
  if (isProcessing.value) return 'info'
  return 'success'
}

const getStatusText = () => {
  if (isProcessing.value) return '正在处理...'
  return '处理完成'
}

const getComponentColor = (label) => {
  const colors = {
    'TPN': '#409eff',
    'DPR': '#67c23a',
    'ACB': '#e6a23c',
    'MCCB': '#f56c6c',
    'Components': '#909399',
    '2_OFF': '#c0c4cc',
  }
  return colors[label] || '#909399'
}

const setImageRef = (el, index) => {
  imageRefs.value[index] = el
}

const clamp = (value, min, max) => {
  return Math.max(min, Math.min(max, value))
}

const getStageStyle = (roi) => {
  const naturalWidth = naturalWidths.value[roi.roi_index] || 0
  const naturalHeight = naturalHeights.value[roi.roi_index] || 0
  const scale = scaleValues.value[roi.roi_index] || 1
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
  const [x0, y0, x1, y1] = slot.bbox_px || [0, 0, 0, 0]
  
  return {
    left: `${x0 * scale}px`,
    top: `${y0 * scale}px`,
    width: `${Math.max(1, (x1 - x0) * scale)}px`,
    height: `${Math.max(1, (y1 - y0) * scale)}px`,
  }
}

const getComponentStyle = (comp, roiIndex) => {
  const scale = scaleValues.value[roiIndex] || 1
  const [x0, y0, x1, y1] = comp.bbox_px || [0, 0, 0, 0]
  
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
    
    const container = document.querySelector('.preview-scroll')
    if (container) {
      const availableWidth = Math.max(120, container.getBoundingClientRect().width - 24)
      const scale = clamp(availableWidth / image.naturalHeight, MIN_SCALE, MAX_SCALE)
      scaleValues.value[roiIndex] = scale
    }
  })
}

const getComponentCount = (roi) => {
  return roi.slots.reduce((sum, slot) => sum + (slot.components?.length || 0), 0)
}

const loadJob = async () => {
  try {
    const response = await jobApi.get(jobId)
    job.value = response.data
  } catch (error) {
    ElMessage.error('加载任务失败')
  }
}

const loadComponentData = async () => {
  try {
    const response = await reviewApi.getComponentReview(jobId)
    componentData.value = response.data
  } catch (error) {
    console.error('加载元件数据失败', error)
  }
}

const checkProcessing = async () => {
  await loadJob()
  if (job.value?.status === 'completed') {
    isProcessing.value = false
    await loadComponentData()
    if (pollTimer) {
      clearInterval(pollTimer)
      pollTimer = null
    }
  }
}

const goBack = () => {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
  router.push(`/slot-review/${jobId}`)
}

const confirmAndExport = async () => {
  if (!canConfirm.value) return
  
  ElMessage.success('确认成功，开始导出Excel')
  router.push(`/result/${jobId}`)
}

onMounted(() => {
  loadJob()
  loadComponentData()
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
.component-review-view {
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

.slot-box {
  position: absolute;
  border: 3px solid #409eff;
  background: rgba(64, 158, 255, 0.08);
  box-shadow:
    0 0 0 1px #fff,
    0 0 0 4px rgba(64, 158, 255, 0.36);
  pointer-events: none;
}

.component-box {
  position: absolute;
  border: 2px dashed #e6a23c;
  background: rgba(230, 162, 60, 0.1);
  pointer-events: none;
}

.slot-tag {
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
  background: #409eff;
  color: #fff;
  font-size: 13px;
  font-weight: 800;
  line-height: 1;
  box-shadow: 0 1px 5px rgba(31, 28, 24, 0.42);
}

.slot-components {
  position: absolute;
  bottom: 4px;
  left: 4px;
  display: flex;
  gap: 4px;
}

.component-tag {
  color: #fff;
  font-size: 11px;
  padding: 2px 6px;
  border-radius: 2px;
}

.component-label {
  position: absolute;
  top: -20px;
  left: 0;
  color: #fff;
  font-size: 11px;
  padding: 1px 5px;
  border-radius: 2px;
  font-weight: 600;
}

.details-section {
  margin-bottom: 32px;
}

.details-section h3 {
  margin: 0 0 16px 0;
  font-size: 16px;
  color: #303133;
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
