<template>
  <div class="component-review-view">
    <el-card v-if="job">
      <template #header>
        <div class="card-header">
          <h2>元件审核 - {{ job.source_pdf_name }}</h2>
          <div class="status-badge">
            <el-tag :type="getCurrentStatusTagType()" size="small">{{ getCurrentStatusText() }}</el-tag>
          </div>
        </div>
      </template>

      <el-alert
        v-if="isProcessing"
        type="info"
        :closable="false"
        :title="processingTitle"
        :description="processingDesc"
        show-icon />

      <el-result
        v-else-if="componentData.rois.length === 0"
        icon="warning"
        title="暂无元件数据"
        sub-title="元件检测尚未完成，请等待处理...">
        <template #extra>
          <el-button type="primary" @click="loadComponentData">刷新数据</el-button>
          <el-button @click="goBack">返回仓位审核</el-button>
        </template>
      </el-result>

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

        <div v-for="(roi, roiIndex) in componentData.rois" :key="roi.roi_id" class="details-section">
          <h3>ROI区域 {{ roi.roi_index }}</h3>
          <div v-for="(slot, slotIndex) in roi.slots" :key="slot.slot_id" class="slot-detail">
            <div class="slot-header">
              <span class="slot-title">仓位 #{{ slot.slot_index }}</span>
              <div class="slot-actions">
                <span class="slot-count">{{ slot.components?.length || 0 }} 个元件</span>
                <el-button type="primary" size="small" icon="Plus" @click="addComponent(roiIndex, slotIndex)">添加元件</el-button>
              </div>
            </div>
            <el-table v-if="slot.components && slot.components.length > 0" :data="getSlotComponents(slot)" border style="width: 100%" max-height="300">
              <el-table-column prop="label" label="元件类型" width="120">
                <template #default="scope">
                  <span :style="{ background: getComponentColor(scope.row.label), padding: '2px 8px', borderRadius: '4px', color: '#fff', fontSize: '12px' }">
                    {{ scope.row.label }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column prop="line1_en" label="line1" min-width="120" />
              <el-table-column prop="line2_en" label="line2" min-width="120" />
              <el-table-column prop="line3_zh" label="line3" min-width="120" />
              <el-table-column prop="line4_zh" label="line4" min-width="120" />
              <el-table-column prop="top_left_corner" label="仓号" width="80" />
              <el-table-column prop="top_right_corner" label="右上角" width="80" />
              <el-table-column prop="review_reason" label="审核备注" min-width="200" />
              <el-table-column label="操作" width="120" fixed="right">
                <template #default="scope">
                  <el-button size="small" @click="editComponent(roiIndex, slotIndex, scope.$index)">编辑</el-button>
                  <el-button size="small" type="danger" @click="deleteComponent(roiIndex, slotIndex, scope.$index)">删除</el-button>
                </template>
              </el-table-column>
            </el-table>
            <div v-else class="empty-slot">
              <el-empty description="该仓位未识别到元件" />
              <el-button type="primary" size="small" style="margin-top: 16px" @click="addComponent(roiIndex, slotIndex)">添加元件</el-button>
            </div>
          </div>
        </div>

        <div class="actions">
          <el-button type="primary" @click="goBack">返回仓位审核</el-button>
          <el-button type="success" @click="confirmAndExport" :disabled="isProcessing">确认并导出</el-button>
          <el-button type="warning" @click="skipToResult" :disabled="isProcessing">跳过并查看结果</el-button>
        </div>
    </el-card>

    <el-dialog title="编辑元件信息" v-model="showEditForm" width="600px">
      <el-form :model="editComponentForm" label-width="100px">
        <el-form-item label="元件类型">
          <el-select v-model="editComponentForm.label" placeholder="请选择元件类型">
            <el-option label="ACB" value="ACB" />
            <el-option label="MCCB" value="MCCB" />
            <el-option label="DPR" value="DPR" />
            <el-option label="TPN" value="TPN" />
            <el-option label="KWH" value="KWH" />
            <el-option label="CVM" value="CVM" />
            <el-option label="DMM" value="DMM" />
            <el-option label="MPA" value="MPA" />
            <el-option label="SPACE" value="SPACE" />
            <el-option label="DUMMY" value="DUMMY" />
            <el-option label="L1_B" value="L1_B" />
            <el-option label="L2_B" value="L2_B" />
            <el-option label="L3_B" value="L3_B" />
            <el-option label="L1_A" value="L1_A" />
            <el-option label="L2_A" value="L2_A" />
            <el-option label="L3_A" value="L3_A" />
            <el-option label="1_ON" value="1_ON" />
            <el-option label="2_OFF" value="2_OFF" />
            <el-option label="3_TRIP" value="3_TRIP" />
            <el-option label="4_RESET" value="4_RESET" />
            <el-option label="L_T" value="L_T" />
            <el-option label="H" value="H" />
            <el-option label="T" value="T" />
            <el-option label="CABLE_COMPARTMENT" value="CABLE_COMPARTMENT" />
            <el-option label="BUSDUCT_COMPARTMENT" value="BUSDUCT_COMPARTMENT" />
            <el-option label="CONTROL_COMPARTMENT" value="CONTROL_COMPARTMENT" />
            <el-option label="CDG11" value="CDG11" />
            <el-option label="CDG31" value="CDG31" />
            <el-option label="C_T" value="C_T" />
            <el-option label="30V_DC" value="30V_DC" />
            <el-option label="其他" value="OTHER" />
          </el-select>
        </el-form-item>
        <el-form-item label="line1 (英文名第一行)">
          <el-input v-model="editComponentForm.line1_en" placeholder="电流+极数+功能+设备类型" />
        </el-form-item>
        <el-form-item label="line2 (英文名第二行)">
          <el-input v-model="editComponentForm.line2_en" placeholder="设备对象，FOR/FROM等" />
        </el-form-item>
        <el-form-item label="line3 (中文名第一行)">
          <el-input v-model="editComponentForm.line3_zh" placeholder="中文名前缀" />
        </el-form-item>
        <el-form-item label="line4 (中文名第二行)">
          <el-input v-model="editComponentForm.line4_zh" placeholder="中文设备对象" />
        </el-form-item>
        <el-form-item label="仓号">
          <el-input v-model="editComponentForm.top_left_corner" placeholder="如 #1H" />
        </el-form-item>
        <el-form-item label="右上角">
          <el-input v-model="editComponentForm.top_right_corner" placeholder="线路名" />
        </el-form-item>
        <el-form-item label="审核备注">
          <el-input v-model="editComponentForm.review_reason" type="textarea" rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showEditForm = false">取消</el-button>
        <el-button type="primary" @click="saveComponentEdit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, nextTick, reactive } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { jobApi, reviewApi } from '@/api'
import { useJobStore, getStatusText, getStatusTagType } from '@/store/jobStore'

const route = useRoute()
const router = useRouter()
const jobId = route.params.jobId

const { setJob, getJob, setComponentData, getComponentData, setProcessingState, getProcessingState } = useJobStore()

const job = ref(null)
const componentData = ref({ rois: [] })
const isProcessing = ref(true)
let pollTimer = null

const imageRefs = ref([])
const scaleValues = ref([])
const naturalWidths = ref([])
const naturalHeights = ref([])

const showEditForm = ref(false)
const editComponentForm = reactive({
  label: '',
  line1_en: '',
  line2_en: '',
  line3_zh: '',
  line4_zh: '',
  top_left_corner: '',
  top_right_corner: '',
  review_reason: '',
})

const editingRoiIndex = ref(-1)
const editingSlotIndex = ref(-1)
const editingCompIndex = ref(-1)

const MIN_SCALE = 0.1
const MAX_SCALE = 3

const canConfirm = computed(() => {
  return !isProcessing.value && componentData.value.rois.length > 0
})

const processingTitle = computed(() => {
  if (job.value?.status === 'processing_component_yolo') return '正在检测元件...'
  if (job.value?.status === 'processing_excel') return '正在生成Excel...'
  return '正在处理...'
})

const processingDesc = computed(() => {
  if (job.value?.status === 'processing_component_yolo') return '正在调用MiniMax API检测每个仓位中的元件，请稍候...'
  if (job.value?.status === 'processing_excel') return '正在生成最终Excel报告，请稍候...'
  return '处理结果将实时更新，请稍候...'
})

const extraActions = ref([
  { key: 'refresh', label: '刷新数据', type: 'primary', action: 'refresh' },
  { key: 'back', label: '返回仓位审核', type: '', action: 'back' }
])

const getSlotComponents = (slot) => {
  return (slot.components || []).map(comp => ({
    label: comp.label || '',
    line1_en: comp.line1_en || '',
    line2_en: comp.line2_en || '',
    line3_zh: comp.line3_zh || '',
    line4_zh: comp.line4_zh || '',
    top_left_corner: comp.top_left_corner || '',
    top_right_corner: comp.top_right_corner || '',
    review_reason: comp.review_reason || '',
  }))
}

const getCurrentStatusTagType = () => {
  if (isProcessing.value) return 'info'
  return getStatusTagType(job.value?.status)
}

const getCurrentStatusText = () => {
  if (isProcessing.value) {
    if (job.value?.status === 'processing_component_yolo') return '正在检测元件...'
    if (job.value?.status === 'processing_excel') return '正在生成Excel...'
    return '正在处理...'
  }
  return getStatusText(job.value?.status)
}

const getComponentColor = (label) => {
  const colors = {
    'TPN': '#409eff',
    'DPR': '#67c23a',
    'ACB': '#e6a23c',
    'MCCB': '#f56c6c',
    'Components': '#909399',
    '2_OFF': '#c0c4cc',
    'KWH': '#9b59b6',
    'CVM': '#1abc9c',
    'DMM': '#3498db',
    'MPA': '#e74c3c',
    'SPACE': '#95a5a6',
    'DUMMY': '#bdc3c7',
    'L1_B': '#16a085',
    'L2_B': '#27ae60',
    'L3_B': '#2ecc71',
    'L1_A': '#f39c12',
    'L2_A': '#d35400',
    'L3_A': '#e67e22',
    '1_ON': '#34495e',
    '3_TRIP': '#c0392b',
    '4_RESET': '#17a2b8',
    'L_T': '#8e44ad',
    'H': '#00b894',
    'T': '#fdcb6e',
    'CABLE_COMPARTMENT': '#0984e3',
    'BUSDUCT_COMPARTMENT': '#6c5ce7',
    'CONTROL_COMPARTMENT': '#a29bfe',
    'CDG11': '#fd79a8',
    'CDG31': '#fab1a0',
    'C_T': '#ffeaa7',
    '30V_DC': '#dfe6e9',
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

const addComponent = (roiIndex, slotIndex) => {
  editingRoiIndex.value = roiIndex
  editingSlotIndex.value = slotIndex
  editingCompIndex.value = -1
  
  editComponentForm.label = ''
  editComponentForm.line1_en = ''
  editComponentForm.line2_en = ''
  editComponentForm.line3_zh = ''
  editComponentForm.line4_zh = ''
  editComponentForm.top_left_corner = ''
  editComponentForm.top_right_corner = ''
  editComponentForm.review_reason = ''
  
  showEditForm.value = true
}

const editComponent = (roiIndex, slotIndex, compIndex) => {
  const roi = componentData.value.rois[roiIndex]
  const slot = roi.slots[slotIndex]
  const comp = slot.components[compIndex]
  
  editingRoiIndex.value = roiIndex
  editingSlotIndex.value = slotIndex
  editingCompIndex.value = compIndex
  
  editComponentForm.label = comp.label || ''
  editComponentForm.line1_en = comp.line1_en || ''
  editComponentForm.line2_en = comp.line2_en || ''
  editComponentForm.line3_zh = comp.line3_zh || ''
  editComponentForm.line4_zh = comp.line4_zh || ''
  editComponentForm.top_left_corner = comp.top_left_corner || ''
  editComponentForm.top_right_corner = comp.top_right_corner || ''
  editComponentForm.review_reason = comp.review_reason || ''
  
  showEditForm.value = true
}

const deleteComponent = (roiIndex, slotIndex, compIndex) => {
  componentData.value.rois[roiIndex].slots[slotIndex].components.splice(compIndex, 1)
  setComponentData(jobId, JSON.parse(JSON.stringify(componentData.value)))
  ElMessage.success('元件已删除')
}

const saveComponentEdit = () => {
  const roi = componentData.value.rois[editingRoiIndex.value]
  const slot = roi.slots[editingSlotIndex.value]
  
  if (editingCompIndex.value >= 0) {
    const comp = slot.components[editingCompIndex.value]
    comp.label = editComponentForm.label
    comp.line1_en = editComponentForm.line1_en
    comp.line2_en = editComponentForm.line2_en
    comp.line3_zh = editComponentForm.line3_zh
    comp.line4_zh = editComponentForm.line4_zh
    comp.top_left_corner = editComponentForm.top_left_corner
    comp.top_right_corner = editComponentForm.top_right_corner
    comp.review_reason = editComponentForm.review_reason
    ElMessage.success('元件信息已更新')
  } else {
    const newComp = {
      label: editComponentForm.label,
      line1_en: editComponentForm.line1_en,
      line2_en: editComponentForm.line2_en,
      line3_zh: editComponentForm.line3_zh,
      line4_zh: editComponentForm.line4_zh,
      top_left_corner: editComponentForm.top_left_corner,
      top_right_corner: editComponentForm.top_right_corner,
      review_reason: editComponentForm.review_reason,
      bbox_px: [0, 0, 0, 0],
      score: 1.0,
      ocr_text: '',
    }
    slot.components.push(newComp)
    ElMessage.success('元件已添加')
  }
  
  setComponentData(jobId, JSON.parse(JSON.stringify(componentData.value)))
  showEditForm.value = false
}

const loadJob = async () => {
  try {
    const cachedJob = getJob()
    if (cachedJob && cachedJob.job_id === jobId && !cachedJob.status.startsWith('processing_')) {
      job.value = cachedJob
    } else {
      const response = await jobApi.get(jobId)
      job.value = response.data
      setJob(job.value)
    }
  } catch (error) {
    ElMessage.error('加载任务失败')
  }
}

const loadComponentData = async (forceRefresh = false) => {
  if (showEditForm.value) return
  
  const isProcessing = job.value?.status && job.value.status.startsWith('processing_')
  const cachedData = getComponentData(jobId)
  
  if (!forceRefresh && cachedData && cachedData.rois && cachedData.rois.length > 0 && !isProcessing) {
    componentData.value = JSON.parse(JSON.stringify(cachedData))
    return
  }

  try {
    const response = await reviewApi.getComponentReview(jobId)
    componentData.value = response.data
    setComponentData(jobId, JSON.parse(JSON.stringify(response.data)))
  } catch (error) {
    console.error('加载元件数据失败', error)
  }
}

const checkProcessing = async () => {
  await loadJob()
  const cachedProcessing = getProcessingState(jobId)
  
  console.log(`[组件审核轮询] 当前状态: ${job.value?.status}`)
  
  if (job.value?.status === 'completed') {
    if (isProcessing.value) {
      isProcessing.value = false
      setProcessingState(jobId, false)
      await loadComponentData(true)
      if (pollTimer) {
        clearInterval(pollTimer)
        pollTimer = null
      }
      ElMessage.success('元件检测完成')
    }
  } else if (job.value?.status === 'processing_component_yolo' || 
             job.value?.status === 'processing_excel') {
    isProcessing.value = true
    setProcessingState(jobId, true)
  } else if (job.value?.status === 'waiting_component_review') {
    isProcessing.value = false
    setProcessingState(jobId, false)
    if (!getComponentData(jobId) || !getComponentData(jobId).rois || getComponentData(jobId).rois.length === 0) {
      await loadComponentData(true)
    }
  } else {
    isProcessing.value = cachedProcessing || false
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
  
  try {
    await reviewApi.saveComponentReview(jobId, componentData.value)
    const updatedJob = { ...job.value, status: 'completed' }
    setJob(updatedJob)
    ElMessage.success('确认成功，开始导出Excel')
    router.push(`/result/${jobId}`)
  } catch (error) {
    ElMessage.error('保存审核结果失败')
  }
}

const skipToResult = () => {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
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

.slot-detail {
  margin-bottom: 20px;
  border: 1px solid #e4e7ed;
  border-radius: 8px;
  overflow: hidden;
}

.slot-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 16px;
  background: #f5f7fa;
  border-bottom: 1px solid #e4e7ed;
}

.slot-title {
  font-size: 14px;
  font-weight: 600;
  color: #303133;
}

.slot-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}

.slot-count {
  font-size: 12px;
  color: #909399;
}

.empty-slot {
  padding: 40px;
  text-align: center;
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
