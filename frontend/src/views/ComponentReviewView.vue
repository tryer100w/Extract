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
        v-if="!componentData.rois || componentData.rois.length === 0"
        icon="loading"
        title="正在加载仓位信息...">
        <template #extra>
          <el-button @click="goBack">返回仓位审核</el-button>
        </template>
      </el-result>

      <div v-for="(roi, roiIndex) in componentData.rois" :key="roi.roi_id" class="details-section">
        <div class="roi-header">
          <h3>ROI区域 {{ roi.roi_index }}</h3>
        </div>
        <div v-for="(slot, slotIndex) in roi.slots" :key="slot.slot_id" class="slot-detail">
          <div class="slot-header">
            <el-checkbox 
              v-model="selectedSlots[`${roi.roi_index}-${slot.slot_index}`]" 
              class="slot-checkbox"
              @change="onSlotSelectionChange">
            </el-checkbox>
            <span class="slot-title">仓位 #{{ slot.slot_index }}</span>
            <div class="slot-actions">
              <span class="slot-count">{{ getSlotComponents(slot).length }} 个元件</span>
              <el-button type="primary" size="small" icon="Plus" @click="addComponent(roiIndex, slotIndex)">添加元件</el-button>
              <el-button type="success" size="small" icon="Search" @click="detectSlot(roi.roi_index, slot.slot_index)" :loading="detectingSlots[`${roi.roi_index}-${slot.slot_index}`]">检测元件</el-button>
            </div>
          </div>

          <div class="slot-content">
            <div v-if="slot.slot_image_url" class="slot-image-container">
              <div class="slot-image-wrapper">
                <img
                  :src="slot.slot_image_url"
                  class="slot-image"
                  :style="{
                    ...slotImageStyles[`${roiIndex}-${slotIndex}`],
                    '--rotation-deg': rotation * 90 + 'deg',
                  }"
                  @load="onSlotImageLoad($event, roiIndex, slotIndex)" />
              </div>
            </div>

            <el-table v-if="slot.components && slot.components.length > 0" :data="getSlotComponents(slot)" border style="width: 100%" max-height="300">
              <el-table-column prop="line1" label="line1" min-width="120" />
              <el-table-column prop="line2" label="line2" min-width="120" />
              <el-table-column prop="line3" label="line3" min-width="120" />
              <el-table-column prop="line4" label="line4" min-width="120" />
              <el-table-column prop="top_left_corner" label="仓号" width="80" />
              <el-table-column prop="top_right_corner" label="线路名" width="80" />
              <el-table-column prop="style" label="风格" width="110" />
              <el-table-column prop="review_reason" label="审核备注" min-width="200" />
              <el-table-column label="操作" width="150" fixed="right">
                <template #default="scope">
                  <div class="action-buttons">
                    <el-button size="small" @click="editComponent(roiIndex, slotIndex, scope.row._origIdx)">编辑</el-button>
                    <el-button size="small" type="danger" @click="deleteComponent(roiIndex, slotIndex, scope.row._origIdx)">删除</el-button>
                  </div>
                </template>
              </el-table-column>
            </el-table>
            <div v-else class="empty-slot">
              <el-empty description="该仓位未识别到元件" />
              <el-button type="primary" size="small" style="margin-top: 16px" @click="addComponent(roiIndex, slotIndex)">添加元件</el-button>
              <el-button type="success" size="small" style="margin-top: 16px; margin-left: 8px" @click="detectSlot(roi.roi_index, slot.slot_index)" :loading="detectingSlots[`${roi.roi_index}-${slot.slot_index}`]">检测元件</el-button>
            </div>
          </div>
        </div>
      </div>

      <div class="actions">
        <el-button type="primary" @click="goBack">返回仓位审核</el-button>
        <el-button 
          type="primary" 
          @click="batchDetectAll" 
          :disabled="isBatchDetecting" 
          :loading="isBatchDetecting">
          {{ isBatchDetecting ? `批量检测中 ${batchDetectProgress.done}/${batchDetectProgress.total}` : `批量检测所有仓位` }}
        </el-button>
        <div class="selection-actions">
          <el-checkbox v-model="isAllSelected" @change="toggleSelectAll">全选</el-checkbox>
          <el-button @click="clearSelection">清空选择</el-button>
          <span class="selected-count">已选 {{ selectedCount }} 个仓位</span>
        </div>
        <el-button
          type="warning"
          @click="batchDetectSelected"
          :disabled="isBatchDetecting || selectedCount === 0"
          :loading="isBatchDetecting">
          {{ isBatchDetecting ? `批量检测中 ${batchDetectProgress.done}/${batchDetectProgress.total}` : `批量检测选中仓位 (${selectedCount})` }}
        </el-button>
        <el-button type="success" @click="confirmAndExport" :disabled="isProcessing">确认并导出</el-button>
      </div>
    </el-card>

    <el-dialog :title="editingCompIndex >= 0 ? '编辑元件信息' : '添加元件'" v-model="showEditForm" width="700px" draggable>
      <div v-if="showMappingSelector">
        <div class="mapping-search">
          <el-input 
            v-model="mappingSearchKeyword" 
            placeholder="搜索元件映射项..." 
            @input="loadMappingItems"
            style="margin-bottom: 16px" />
        </div>
        <el-table :data="mappingItems" border style="width: 100%" max-height="400">
          <el-table-column prop="text_info" label="元件名称" min-width="150" />
          <el-table-column prop="feature" label="特征" min-width="120" />
          <el-table-column prop="line1" label="line1" min-width="100" />
          <el-table-column prop="line2" label="line2" min-width="100" />
          <el-table-column label="操作" width="80">
            <template #default="scope">
              <el-button size="small" type="primary" @click="selectMappingItem(scope.row)">选择</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="mappingItems.length === 0" class="empty-mapping">
          <el-empty description="暂无映射项" />
        </div>
      </div>
      
      <el-form v-else :model="editComponentForm" label-width="100px">
        <el-button size="small" type="info" @click="backToMappingSelector" style="margin-bottom: 12px">← 返回选择映射项</el-button>
        <el-form-item label="line1 (工牌第一行)">
          <el-input v-model="editComponentForm.line1" placeholder="工牌第一行文字" />
        </el-form-item>
        <el-form-item label="line2 (工牌第二行)">
          <el-input v-model="editComponentForm.line2" placeholder="工牌第二行文字" />
        </el-form-item>
        <el-form-item label="line3 (工牌第三行)">
          <el-input v-model="editComponentForm.line3" placeholder="工牌第三行文字" />
        </el-form-item>
        <el-form-item label="line4 (工牌第四行)">
          <el-input v-model="editComponentForm.line4" placeholder="工牌第四行文字" />
        </el-form-item>
        <el-form-item label="仓号">
          <el-input v-model="editComponentForm.top_left_corner" placeholder="如 #1H" />
        </el-form-item>
        <el-form-item label="线路名">
          <el-input v-model="editComponentForm.top_right_corner" placeholder="线路名" />
        </el-form-item>
        <el-form-item label="风格">
          <el-select v-model="editComponentForm.style" placeholder="请选择风格" clearable>
            <el-option label="白底红字" value="白底红字" />
            <el-option label="白底黑字" value="白底黑字" />
            <el-option label="红底白字" value="红底白字" />
            <el-option label="黑底白字" value="黑底白字" />
          </el-select>
        </el-form-item>
        <el-form-item label="审核备注">
          <el-input v-model="editComponentForm.review_reason" type="textarea" rows="3" />
        </el-form-item>
      </el-form>
      
      <template #footer>
        <el-button @click="showEditForm = false">取消</el-button>
        <el-button type="primary" @click="saveComponentEdit" :disabled="showMappingSelector">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, nextTick, reactive, triggerRef } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { jobApi, reviewApi, componentMappingApi, roiApi } from '@/api'
import { useJobStore, getStatusText, getStatusTagType } from '@/store/jobStore'
import { useJobPolling } from '@/composables/useJobPolling'

const route = useRoute()
const router = useRouter()
const jobId = route.params.jobId

const { setJob, getJob, setComponentData, getComponentData, setProcessingState, getProcessingState } = useJobStore()

const job = ref(null)
const componentData = ref({ rois: [] })
const isProcessing = ref(true)

// 批量检测每批的仓位数量
const BATCH_SIZE = 8

const autoDetectTriggered = ref(false)

const detectingSlots = reactive({})
const isBatchDetecting = ref(false)
// 批量检测进度: 已完成 / 该任务仓位总数
const batchDetectProgress = reactive({ done: 0, total: 0 })

/** 计算该任务当前已检测完成的仓位数(以本地 componentData.components 非空为准)。 */
const countDetectedSlots = () => {
  let n = 0
  for (const roi of componentData.value.rois || []) {
    for (const slot of roi.slots || []) {
      if (slot.components && slot.components.length > 0) n += 1
    }
  }
  return n
}

/** 计算该任务的仓位总数(按 ROI 内 slot 数累加)。 */
const countTotalSlots = () => {
  let n = 0
  for (const roi of componentData.value.rois || []) {
    n += (roi.slots || []).length
  }
  return n
}

// 仓位选择状态
const selectedSlots = reactive({})
const isAllSelected = ref(false)

const getAllSlotKeys = () => {
  const keys = []
  for (const roi of componentData.value.rois) {
    for (const slot of roi.slots) {
      keys.push(`${roi.roi_index}-${slot.slot_index}`)
    }
  }
  return keys
}

const selectedCount = computed(() => {
  return getAllSlotKeys().filter(key => selectedSlots[key]).length
})

const toggleSelectAll = (val) => {
  const keys = getAllSlotKeys()
  keys.forEach(key => {
    selectedSlots[key] = val
  })
}

const clearSelection = () => {
  Object.keys(selectedSlots).forEach(key => {
    selectedSlots[key] = false
  })
  isAllSelected.value = false
}

const onSlotSelectionChange = () => {
  const keys = getAllSlotKeys()
  const selectedKeys = keys.filter(key => selectedSlots[key])
  isAllSelected.value = selectedKeys.length === keys.length && keys.length > 0
}

const showEditForm = ref(false)
const editComponentForm = reactive({
  line1: '',
  line2: '',
  line3: '',
  line4: '',
  top_left_corner: '',
  top_right_corner: '',
  style: '',
  review_reason: '',
})

const editingRoiIndex = ref(-1)
const editingSlotIndex = ref(-1)
const editingCompIndex = ref(-1)

const mappingItems = ref([])
const mappingSearchKeyword = ref('')
const selectedMappingId = ref(null)
const showMappingSelector = ref(true)

const MIN_SCALE = 0.1
const MAX_SCALE = 3

// 页面旋转角度（0-3，表示 0/90/180/270 度）：与标注页共用同一份（存 Redis），保持一致的显示方向
const rotation = ref(3)

const slotImageStyles = reactive({})

const onSlotImageLoad = (event, roiIndex, slotIndex) => {
  const img = event.target
  const containerWidth = 200
  const containerHeight = 200

  const scale = Math.min(containerWidth / img.naturalWidth, containerHeight / img.naturalHeight, 1)

  slotImageStyles[`${roiIndex}-${slotIndex}`] = {
    width: `${img.naturalWidth * scale}px`,
    height: `${img.naturalHeight * scale}px`,
    // 旋转角度由父容器 .slot-image-wrapper 的 --rotation-deg CSS 变量驱动，
    // 这样 rotation 在 loadRotation 完成后再变化也能自动同步，无需重算此对象。
  }
}

/** 从后端加载标注页保存的旋转角度，用于仓位图显示 */
const loadRotation = async () => {
  try {
    const response = await roiApi.getRotation(jobId)
    rotation.value = Number(response.data.data?.rotation ?? 3) % 4
  } catch (error) {
    console.error('加载旋转角度失败', error)
  }
}

const canConfirm = computed(() => {
  return !isProcessing.value && componentData.value.rois.length > 0
})

const processingTitle = computed(() => {
  if (job.value?.status === 'processing_component_yolo') return '正在检测元件...'
  if (job.value?.status === 'processing_excel') return '正在生成Excel...'
  return '正在处理...'
})

const processingDesc = computed(() => {
  if (job.value?.status === 'processing_component_yolo') return '正在调用大语言模型检测每个仓位中的元件，请稍候...'
  if (job.value?.status === 'processing_excel') return '正在生成最终Excel报告，请稍候...'
  return '处理结果将实时更新，请稍候...'
})

const getSlotComponents = (slot) => {
  return (slot.components || []).reduce((result, comp, origIdx) => {
    const reviewReason = comp.review_reason || ''
    // 过滤掉未匹配到映射表（兼容"未匹配到"和"未在元件映射表中找到匹配"两种写法）
    // 和明确标注为非元件标识的元件
    if (reviewReason.includes('未匹配到')) return result
    if (reviewReason.includes('未在元件映射表中找到匹配')) return result
    if (reviewReason.includes('非元件标识')) return result
    result.push({
      specification: comp.specification || '',
      line1: comp.line1 || '',
      line2: comp.line2 || '',
      line3: comp.line3 || '',
      line4: comp.line4 || '',
      top_left_corner: comp.top_left_corner || '',
      top_right_corner: comp.top_right_corner || '',
      style: comp.style || '',
      review_reason: comp.review_reason || '',
      _origIdx: origIdx,
    })
    return result
  }, [])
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



const addComponent = (roiIndex, slotIndex) => {
  editingRoiIndex.value = roiIndex
  editingSlotIndex.value = slotIndex
  editingCompIndex.value = -1

  editComponentForm.line1 = ''
  editComponentForm.line2 = ''
  editComponentForm.line3 = ''
  editComponentForm.line4 = ''
  editComponentForm.top_left_corner = ''
  editComponentForm.top_right_corner = ''
  editComponentForm.style = ''
  editComponentForm.review_reason = ''

  selectedMappingId.value = null
  showMappingSelector.value = true
  mappingSearchKeyword.value = ''

  loadMappingItems()
  showEditForm.value = true
}

const editComponent = (roiIndex, slotIndex, compIndex) => {
  const roi = componentData.value.rois[roiIndex]
  const slot = roi.slots[slotIndex]
  const comp = slot.components[compIndex]

  editingRoiIndex.value = roiIndex
  editingSlotIndex.value = slotIndex
  editingCompIndex.value = compIndex

  editComponentForm.line1 = comp.line1 || ''
  editComponentForm.line2 = comp.line2 || ''
  editComponentForm.line3 = comp.line3 || ''
  editComponentForm.line4 = comp.line4 || ''
  editComponentForm.top_left_corner = comp.top_left_corner || ''
  editComponentForm.top_right_corner = comp.top_right_corner || ''
  editComponentForm.style = comp.style || ''
  editComponentForm.review_reason = comp.review_reason || ''

  showMappingSelector.value = false
  showEditForm.value = true
}

const selectMappingItem = (item) => {
  selectedMappingId.value = item.id
  editComponentForm.line1 = item.line1 || ''
  editComponentForm.line2 = item.line2 || ''
  editComponentForm.line3 = item.line3 || ''
  editComponentForm.line4 = item.line4 || ''
  showMappingSelector.value = false
}

const backToMappingSelector = () => {
  showMappingSelector.value = true
  selectedMappingId.value = null
}

const deleteComponent = async (roiIndex, slotIndex, compIndex) => {
  componentData.value.rois[roiIndex].slots[slotIndex].components.splice(compIndex, 1)
  setComponentData(jobId, JSON.parse(JSON.stringify(componentData.value)))
  
  try {
    await reviewApi.saveComponentReview(jobId, { rois: componentData.value.rois })
    ElMessage.success('元件已删除')
  } catch (error) {
    console.error('删除元件失败:', error)
    ElMessage.error('删除元件失败')
  }
}

const saveComponentEdit = async () => {
  const roi = componentData.value.rois[editingRoiIndex.value]
  const slot = roi.slots[editingSlotIndex.value]

  if (editingCompIndex.value >= 0) {
    const comp = slot.components[editingCompIndex.value]
    comp.line1 = editComponentForm.line1
    comp.line2 = editComponentForm.line2
    comp.line3 = editComponentForm.line3
    comp.line4 = editComponentForm.line4
    comp.top_left_corner = editComponentForm.top_left_corner
    comp.top_right_corner = editComponentForm.top_right_corner
    comp.style = editComponentForm.style
    comp.review_reason = editComponentForm.review_reason
  } else {
    const newComp = {
      line1: editComponentForm.line1,
      line2: editComponentForm.line2,
      line3: editComponentForm.line3,
      line4: editComponentForm.line4,
      top_left_corner: editComponentForm.top_left_corner,
      top_right_corner: editComponentForm.top_right_corner,
      style: editComponentForm.style,
      review_reason: editComponentForm.review_reason,
      bbox_px: [0, 0, 0, 0],
      score: 1.0,
      ocr_text: '',
    }
    slot.components.push(newComp)
  }

  setComponentData(jobId, JSON.parse(JSON.stringify(componentData.value)))

  try {
    await reviewApi.saveComponentReview(jobId, { rois: componentData.value.rois })
    ElMessage.success('元件信息已保存')
  } catch (error) {
    console.error('保存元件信息失败:', error)
    ElMessage.error('保存元件信息失败')
  }

  showEditForm.value = false
}

// MQ 异步路径:轮询单个 task_id 直到 succeeded/failed
const pollDetectTask = async (taskId, { timeoutMs = 5 * 60 * 1000, intervalMs = 1800 } = {}) => {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, intervalMs))
    try {
      const resp = await reviewApi.getDetectTask(jobId, taskId)
      const data = resp?.data?.data
      if (!data) continue
      if (data.status === 'succeeded' || data.status === 'failed' || data.status === 'cancelled') {
        return data
      }
    } catch (err) {
      console.warn('[pollDetectTask] poll failed:', err)
    }
  }
  return { status: 'timeout', task_id: taskId }
}

const detectSlot = async (roiIndex, slotIndex) => {
  const key = `${roiIndex}-${slotIndex}`
  if (detectingSlots[key]) return

  detectingSlots[key] = true

  try {
    const response = await reviewApi.detectSlot(jobId, {
      roi_index: roiIndex,
      slot_index: slotIndex,
    })

    const payload = response.data.data || {}

    // MQ 路径:后端返回 {mode: 'queued', task_id}
    if (payload.mode === 'queued' && payload.task_id) {
      const final = await pollDetectTask(payload.task_id)
      if (final.status !== 'succeeded') {
        ElMessage.error(`检测失败：${final.error_message || final.status}`)
        return
      }
      // 拉取最新 component-review
      await loadComponentData(true)
      ElMessage.success(`成功检测到 ${final.detection_count ?? 0} 个元件`)
      return
    }

    // 同步路径(向下兼容)
    if (payload.error) {
      ElMessage.error(`检测失败：${payload.error}`)
      return
    }

    const components = payload.components || []
    if (components.length === 0) {
      ElMessage.info('未检测到元件')
      return
    }

    // 通过 roi_index/slot_index 查找正确的数组索引
    const roiIdx = componentData.value.rois.findIndex(r => r.roi_index === roiIndex)
    if (roiIdx < 0) {
      ElMessage.error('未找到对应的ROI区域')
      return
    }
    const slotIdx = componentData.value.rois[roiIdx].slots.findIndex(s => s.slot_index === slotIndex)
    if (slotIdx < 0) {
      ElMessage.error('未找到对应的仓位')
      return
    }

    componentData.value.rois[roiIdx].slots[slotIdx].components = components
    triggerRef(componentData)

    // 保存检测结果到后端
    try {
      await reviewApi.saveComponentReview(jobId, { rois: componentData.value.rois })
    } catch (saveErr) {
      console.error('[detectSlot] 保存失败:', saveErr)
    }
    // 同步缓存，避免再次进入页面时命中空缓存而重复触发自动检测
    setComponentData(jobId, JSON.parse(JSON.stringify(componentData.value)))

    ElMessage.success(`成功检测到 ${components.length} 个元件`)
  } catch (error) {
    if (error?.response) {
      console.error(`检测元件失败: HTTP ${error.response.status}`, error.response.data)
    }
    ElMessage.error(`检测元件失败: ${error?.message || '未知错误'}`)
  } finally {
    detectingSlots[key] = false
  }
}

// 检查是否已有任何仓位存在元件数据
const hasAnyComponentData = () => {
  for (const roi of componentData.value.rois) {
    for (const slot of roi.slots) {
      if (slot.components && slot.components.length > 0) {
        return true
      }
    }
  }
  return false
}

const batchDetectAll = async () => {
  if (isBatchDetecting.value) return

  // 收集所有需要检测的仓位
  const slotsToDetect = []
  for (const roi of componentData.value.rois) {
    for (const slot of roi.slots) {
      if (!slot.components || slot.components.length === 0) {
        slotsToDetect.push({
          roi_index: roi.roi_index,
          slot_index: slot.slot_index,
        })
      }
    }
  }

  if (slotsToDetect.length === 0) {
    ElMessage.info('所有仓位都已检测完毕')
    return
  }

  await batchDetectRequest(slotsToDetect, '所有仓位')
}

const batchDetectSelected = async () => {
  if (isBatchDetecting.value) return
  
  const slotsToDetect = []
  const allKeys = getAllSlotKeys()
  for (const key of allKeys) {
    if (selectedSlots[key]) {
      const [roiIndex, slotIndex] = key.split('-').map(Number)
      slotsToDetect.push({
        roi_index: roiIndex,
        slot_index: slotIndex,
      })
    }
  }
  
  if (slotsToDetect.length === 0) {
    ElMessage.info('请先选择要检测的仓位')
    return
  }
  
  await batchDetectRequest(slotsToDetect, '选中仓位')
}

// 分批检测，每批完成后立即更新UI
const batchDetectRequest = async (slotsToDetect, label) => {
  try {
    isBatchDetecting.value = true
    // 总数按任务实际仓位总数展示, 起始已完成按当前已检测数(避免重复检测时进度倒退)
    batchDetectProgress.total = countTotalSlots()
    batchDetectProgress.done = countDetectedSlots()

    const batchSize = BATCH_SIZE
    const totalBatches = Math.ceil(slotsToDetect.length / batchSize)
    let processedCount = 0
    let mqModeActive = false
    let mqTasks = []

    for (let batchIdx = 0; batchIdx < totalBatches; batchIdx++) {
      const start = batchIdx * batchSize
      const end = Math.min(start + batchSize, slotsToDetect.length)
      const batch = slotsToDetect.slice(start, end)

      const response = await reviewApi.detectSlots(jobId, {
        slots: batch,
        batch_size: batch.length,
      })

      const payload = response.data.data || {}

      // MQ 路径:后端返回 {mode: 'queued', tasks: [...]}
      if (payload.mode === 'queued' && Array.isArray(payload.tasks)) {
        mqModeActive = true
        mqTasks.push(...payload.tasks)
        processedCount += payload.tasks.length
        batchDetectProgress.done = processedCount
        batchDetectProgress.total = countTotalSlots()
        continue
      }

      if (payload.error) {
        ElMessage.error(`第 ${batchIdx + 1} 批检测失败：${payload.error}`)
        continue
      }

      const results = payload.results || []

      // 立即更新UI - 检测完一个批次就显示一个批次
      for (const result of results) {
        if (result.error) {
          console.error(`仓位 ${result.roi_index}-${result.slot_index} 检测失败:`, result.error)
          continue
        }

        const components = result.components || []

        const roiIdx = componentData.value.rois.findIndex(r => r.roi_index === result.roi_index)

        if (roiIdx >= 0) {
          const slotIdx = componentData.value.rois[roiIdx].slots.findIndex(s => s.slot_index === result.slot_index)

          if (slotIdx >= 0) {
            componentData.value.rois[roiIdx].slots[slotIdx].components = components
          } else {
            console.warn(`[batchDetectRequest] Slot ${result.slot_index} not found in ROI ${result.roi_index}`)
          }
        } else {
          console.warn(`[batchDetectRequest] ROI ${result.roi_index} not found`)
        }
      }

      processedCount += results.length
      // 进度按"该任务仓位总数"展示; 已完成数取本地实际含 components 的仓位
      batchDetectProgress.total = countTotalSlots()
      batchDetectProgress.done = countDetectedSlots()
      triggerRef(componentData)
    }

    // MQ 路径:轮询所有 task,每完成一个就增量合并一次,实现"边检测边显示"
    if (mqModeActive) {
      const taskIds = mqTasks.map((t) => t.task_id)
      const taskMap = new Map(mqTasks.map((t) => [t.task_id, t]))
      const finishedStates = new Set(['succeeded', 'failed', 'cancelled'])
      const deadline = Date.now() + 10 * 60 * 1000
      while (taskIds.length > 0 && Date.now() < deadline) {
        await new Promise((resolve) => setTimeout(resolve, 3000))
        const stillPending = []
        let hasFinishedThisRound = false
        for (const tid of taskIds) {
          try {
            const r = await reviewApi.getDetectTask(jobId, tid)
            const d = r?.data?.data
            if (d && finishedStates.has(d.status)) {
              const t = taskMap.get(tid)
              if (t && d.status === 'failed') {
                console.error(`仓位 ${t.roi_index}-${t.slot_index} 检测失败:`, d.error_message)
              }
              hasFinishedThisRound = true
            } else {
              stillPending.push(tid)
            }
          } catch (err) {
            stillPending.push(tid)
            console.warn('[batchDetectRequest] poll failed:', err)
          }
        }
        taskIds.splice(0, taskIds.length, ...stillPending)
        // 每轮有 task 结束时,增量合并到本地,实现边检测边显示
        if (hasFinishedThisRound) {
          try {
            const resp = await reviewApi.getComponentReview(jobId)
            if (resp?.data?.data) {
              mergeComponentDataFromServer(resp.data.data)
              batchDetectProgress.total = countTotalSlots()
              batchDetectProgress.done = countDetectedSlots()
            }
          } catch (mergeErr) {
            console.warn('[batchDetectRequest] 增量合并失败:', mergeErr)
          }
        }
      }
      // 最后再拉一次兜底
      await loadComponentData(true)
      if (label === '选中仓位') {
        clearSelection()
      }
      ElMessage.success(`批量检测完成，共处理 ${slotsToDetect.length} 个仓位`)
      return
    }

    // 全部完成后保存一次
    try {
      await reviewApi.saveComponentReview(jobId, { rois: componentData.value.rois })
    } catch (saveErr) {
      console.error('[batchDetectRequest] 保存失败:', saveErr)
    }
    // 同步缓存，避免再次进入页面时命中空缓存而重复触发自动检测
    setComponentData(jobId, JSON.parse(JSON.stringify(componentData.value)))

    if (label === '选中仓位') {
      clearSelection()
    }

    ElMessage.success(`批量检测完成，共处理 ${slotsToDetect.length} 个仓位`)
  } catch (error) {
    console.error('[batchDetectRequest] Error:', error)
    if (error?.response) {
      console.error(`批量检测失败: HTTP ${error.response.status}`, error.response.data)
    }
    ElMessage.error(`批量检测失败: ${error?.message || '未知错误'}`)
  } finally {
    isBatchDetecting.value = false
    batchDetectProgress.done = 0
    batchDetectProgress.total = 0
  }
}

const loadJob = async () => {
  try {
    const cachedJob = getJob()
    if (cachedJob && cachedJob.job_id === jobId && !cachedJob.status.startsWith('processing_')) {
      job.value = cachedJob
    } else {
      const response = await jobApi.get(jobId)
      job.value = response.data.data
      setJob(job.value)
    }
  } catch (error) {
    ElMessage.error('加载任务失败')
  }
}

const loadComponentData = async (forceRefresh = false) => {
  if (showEditForm.value) return
  
  const isJobProcessing = job.value?.status && job.value.status.startsWith('processing_')
  const cachedData = getComponentData(jobId)

  if (!forceRefresh && cachedData && cachedData.rois && cachedData.rois.length > 0 && !isJobProcessing) {
    // 判断缓存中是否已有元件数据，避免命中"检测前存入的空缓存"而误判为未检测
    let hasCachedComponents = false
    for (const roi of cachedData.rois) {
      for (const slot of roi.slots || []) {
        if (slot.components && slot.components.length > 0) {
          hasCachedComponents = true
          break
        }
      }
      if (hasCachedComponents) break
    }
    if (hasCachedComponents) {
      componentData.value = JSON.parse(JSON.stringify(cachedData))
      return
    }
    // 缓存为空时继续走接口，从后端获取最新检测结果
  }

  try {
    const response = await reviewApi.getComponentReview(jobId)
    // 首次加载用服务端数据填充骨架；后续增量合并避免仓位图闪烁。
    if (!componentData.value.rois || componentData.value.rois.length === 0) {
      componentData.value = response.data.data
    } else {
      mergeComponentDataFromServer(response.data.data)
    }
    setComponentData(jobId, JSON.parse(JSON.stringify(componentData.value)))
  } catch (error) {
    console.error('加载元件数据失败', error)
  }
}

/**
 * 按 slot_id 维度把服务端返回的最新 components / ocr_text / ocr_confidence
 * 合并到本地 componentData，避免整个 rois 重写导致仓位图骨架闪烁。
 * 本地新增/编辑/删除的元件会先调 saveComponentReview 落库再合并，所以服务端
 * 数据总是最新的权威值。
 */
const mergeComponentDataFromServer = (serverData) => {
  if (!serverData || !serverData.rois) return
  const serverSlotMap = new Map()
  for (const roi of serverData.rois) {
    for (const slot of roi.slots || []) {
      if (slot.slot_id) serverSlotMap.set(slot.slot_id, slot)
    }
  }
  for (const localRoi of componentData.value.rois) {
    for (const localSlot of localRoi.slots || []) {
      const serverSlot = serverSlotMap.get(localSlot.slot_id)
      if (!serverSlot) continue
      localSlot.components = serverSlot.components || []
      localSlot.ocr_text = serverSlot.ocr_text || ''
      localSlot.ocr_confidence = serverSlot.ocr_confidence ?? 0.0
      localSlot.bbox_px = serverSlot.bbox_px || localSlot.bbox_px
    }
  }
  triggerRef(componentData)
}

let searchTimeout = null
const loadMappingItems = async () => {
  if (searchTimeout) {
    clearTimeout(searchTimeout)
  }
  searchTimeout = setTimeout(async () => {
    try {
      const response = await componentMappingApi.list({ keyword: mappingSearchKeyword.value })
      mappingItems.value = response.data.data
    } catch (error) {
      console.error('加载元件映射表失败', error)
      ElMessage.error('加载元件映射表失败')
    }
  }, 300)
}

const checkProcessing = async () => {
  await loadJob()
  const cachedProcessing = getProcessingState(jobId)
  
  if (job.value?.status === 'completed') {
    if (isProcessing.value) {
      isProcessing.value = false
      setProcessingState(jobId, false)
      await loadComponentData(true)
      // 处理完成，停止轮询
      stop()
      ElMessage.success('元件检测完成')
    }
  } else if (job.value?.status === 'processing_component_yolo' || 
             job.value?.status === 'processing_excel') {
    isProcessing.value = true
    setProcessingState(jobId, true)
  } else if (job.value?.status === 'waiting_component_review') {
    isProcessing.value = false
    setProcessingState(jobId, false)
    // 确保元件数据已加载
    if (!componentData.value.rois || componentData.value.rois.length === 0) {
      await loadComponentData(true)
    }
  } else {
    isProcessing.value = cachedProcessing || false
  }
}

// 复用通用轮询逻辑（约 3 秒间隔），组件卸载时自动清理定时器
const { start, stop } = useJobPolling({
  fetchFn: checkProcessing,
  intervalMs: 3000,
  immediate: false,
})

const goBack = () => {
  stop()
  router.push(`/slot-review/${jobId}`)
}

const confirmAndExport = async () => {
  if (!canConfirm.value) return
  
  try {
    await reviewApi.saveComponentReview(jobId, { rois: componentData.value.rois })
    const updatedJob = { ...job.value, status: 'completed' }
    setJob(updatedJob)
    ElMessage.success('确认成功，开始导出Excel')
    router.push(`/result/${jobId}`)
  } catch (error) {
    ElMessage.error('保存审核结果失败')
  }
}

onMounted(async () => {
  // 动态获取 autoDetect 参数
  const autoDetectRequested = route.query.autoDetect === 'true'

  await loadJob()

  // 先加载旋转角度，确保仓位图渲染时使用与标注页一致的显示方向
  await loadRotation()

  await loadComponentData()

  // 首次从仓位审核进入时，自动触发批量元件检测
  if (autoDetectRequested && !autoDetectTriggered.value &&
      componentData.value.rois && componentData.value.rois.length > 0 && !hasAnyComponentData()) {
    autoDetectTriggered.value = true
    await nextTick()
    batchDetectAll()
  }
  
  start()
})

onUnmounted(() => {
  if (searchTimeout) {
    clearTimeout(searchTimeout)
    searchTimeout = null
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

.slot-content {
  padding: 16px;
}

.slot-image-container {
  margin: 0 auto 16px;
  width: 200px;
  height: 200px;
  overflow: hidden;
  border: 1px solid #e4e7ed;
  border-radius: 4px;
  background: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
}

.slot-image-wrapper {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
}

.slot-image {
  display: block;
  object-fit: contain;
  /* 旋转角度由父容器 .slot-image-wrapper 的 --rotation-deg CSS 变量驱动，
     这样 rotation 在 loadRotation 完成后再变化也能自动同步 */
  transform: rotate(var(--rotation-deg, 270deg));
  transform-origin: center center;
}

.empty-slot {
  padding: 40px;
  text-align: center;
}

.empty-mapping {
  padding: 40px;
  text-align: center;
}

.mapping-search {
  display: flex;
  align-items: center;
}

.actions {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 12px;
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px solid #dcdfe6;
}

.selection-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-right: auto;
}

.selected-count {
  font-size: 12px;
  color: #909399;
}

.slot-checkbox {
  margin-right: 8px;
}

.roi-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
}

.action-buttons {
  display: flex;
  gap: 4px;
  white-space: nowrap;
}
</style>
