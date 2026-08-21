<template>
  <div class="slot-review-view">
    <el-card>
      <template v-if="job" #header>
        <div class="card-header">
          <h2>仓位审核 - {{ job.source_pdf_name }}</h2>
          <div class="status-badge">
            <el-tag :type="getCurrentStatusTagType()" size="small">{{ getCurrentStatusText() }}</el-tag>
          </div>
        </div>
      </template>

      <el-result
        v-if="!job"
        icon="loading"
        title="正在加载任务..."
        sub-title="请稍候">
      </el-result>

      <el-result
        v-else-if="isProcessing"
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

      <template v-else-if="!slotData.rois || slotData.rois.length === 0">
        <el-result
          icon="info"
          title="暂无可审核仓位"
          sub-title="请确认 PDF 已完成仓位检测，或前往标注页补标">
          <template #extra>
            <el-button type="primary" @click="goToAnnotate">返回标注</el-button>
          </template>
        </el-result>
      </template>

      <template v-else>
        <div class="toolbar">
          <span class="toolbar-title">编辑工具：</span>
          <el-button type="primary" size="small" @click="toggleAddMode" :class="{ active: isAddMode }">
            {{ isAddMode ? '取消添加' : '添加仓位' }}
          </el-button>
          <el-button type="danger" size="small" @click="deleteSelectedSlot" :disabled="!selectedSlot">删除选中</el-button>
          <el-button type="info" size="small" @click="clearSelection">取消选择</el-button>
        </div>

        <div v-for="(roi, roiIndex) in slotData.rois" :key="roi.roi_id" class="roi-section">
          <h3>仓位区域 {{ roi.roi_index }} - 检测到 {{ roi.slots.length }} 个仓位</h3>
          <div class="preview-scroll">
            <div class="canvas-container">
              <canvas
                :ref="(el) => setCanvasRef(el, roiIndex)"
                @mousedown="startDraw($event, roiIndex)"
                @mousemove="drawing($event, roiIndex)"
                @mouseup="endDraw($event, roiIndex)"
                @mouseleave="endDraw($event, roiIndex)"
                @click="handleCanvasClick($event, roiIndex)"
              ></canvas>
            </div>
          </div>
        </div>

        <div class="actions">
          <el-button type="primary" @click="goToAnnotate">返回标注</el-button>
          <el-button type="success" @click="confirmAndContinue" :disabled="!canConfirm">确认并继续</el-button>
        </div>
      </template>
    </el-card>

    <el-dialog title="确认添加仓位" v-model="showAddConfirm" width="350px">
      <div class="add-confirm-content">
        <p>确定要添加这个仓位吗？</p>
        <p class="coordinates">坐标: {{ pendingSlot?.bbox?.join(', ') || '' }}</p>
      </div>
      <template #footer>
        <el-button @click="cancelAddSlot">取消</el-button>
        <el-button type="primary" @click="confirmAddSlot">确认添加</el-button>
      </template>
    </el-dialog>

    <el-dialog
      title="存在未确认元件审核的仓位"
      v-model="showUnreviewedWarning"
      width="480px"
      :close-on-click-modal="false">
      <div class="unreviewed-warning">
        <p>当前任务共有 <b>{{ unreviewedInfo.total_slot_count }}</b> 个仓位，<b>{{ unreviewedInfo.unreviewed_count }}</b> 个仓位还未点击过“一键确认元件审核”。</p>
        <p style="color: #e6a23c">继续进入元件审核后，未确认的仓位仍会出现在元件审核中，请确认是否继续？</p>
      </div>
      <template #footer>
        <el-button @click="cancelContinueWithUnreviewed">返回继续确认</el-button>
        <el-button type="primary" @click="proceedContinueAnyway">仍然继续</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, nextTick, watch, reactive } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { jobApi, reviewApi, roiApi } from '@/api'
import { unwrap } from '@/utils/response'
import { useJobStore, getStatusText, getStatusTagType } from '@/store/jobStore'
import { useJobPolling } from '@/composables/useJobPolling'
import { deepClone } from '@/utils/clone'
import { resolveAssetUrl } from '@/utils/assetUrl'

const route = useRoute()
const router = useRouter()
const jobId = route.params.jobId

const { setJob, getJob, setSlotData, getSlotData, setProcessingState, getProcessingState } = useJobStore()

const job = ref(null)
const slotData = ref({ rois: [] })
const isProcessing = ref(true)

const canvasRefs = ref([])
const images = ref([])
const imageData = ref([])

const isAddMode = ref(false)
const selectedSlot = ref(null)
const selectedRoiIndex = ref(-1)
const selectedSlotIndex = ref(-1)
const showAddConfirm = ref(false)

const isDrawing = ref(false)
const drawingStart = ref({ x: 0, y: 0 })
const drawingEnd = ref({ x: 0, y: 0 })
const drawingRoiIndex = ref(-1)
const pendingSlot = ref(null)

// 页面旋转角度（0-3，表示 0/90/180/270 度）：与标注页共用同一份（存 Redis），保持一致的显示方向
const rotation = ref(3)

const canConfirm = computed(() => {
  return !isProcessing.value &&
         job.value?.status !== 'pending_slot_detection' &&
         slotData.value.rois.some(r => r.slots && r.slots.length > 0)
})

// 审核确认相关
const slotReviewed = ref(false)
const confirmingReview = ref(false)
const showUnreviewedWarning = ref(false)
const unreviewedInfo = reactive({
  total_slot_count: 0,
  unreviewed_count: 0,
})
const pendingContinueTarget = ref(null)

const getCurrentStatusTagType = () => {
  if (isProcessing.value) return 'info'
  return getStatusTagType(job.value?.status)
}

const getCurrentStatusText = () => {
  if (isProcessing.value) return '正在提取仓位...'
  return getStatusText(job.value?.status)
}

const setCanvasRef = (el, index) => {
  canvasRefs.value[index] = el
}

const normalizeBBox = (bbox, roiIndex) => {
  const w = images.value[roiIndex]?.naturalWidth || 0
  const h = images.value[roiIndex]?.naturalHeight || 0
  let [x0, y0, x1, y1] = bbox.map((value) => Math.round(Number(value) || 0))
  x0 = Math.max(0, Math.min(x0, w))
  x1 = Math.max(0, Math.min(x1, w))
  y0 = Math.max(0, Math.min(y0, h))
  y1 = Math.max(0, Math.min(y1, h))
  const left = Math.min(x0, x1)
  const right = Math.max(x0, x1)
  const top = Math.min(y0, y1)
  const bottom = Math.max(y0, y1)
  return [left, top, right, bottom]
}

const screenToOriginal = (screenX, screenY, roiIndex) => {
  const image = images.value[roiIndex]
  if (!image) return { x: screenX, y: screenY }
  const w = image.naturalWidth
  const h = image.naturalHeight
  const rot = rotation.value % 4

  if (rot === 0) {
    return { x: Math.round(screenX), y: Math.round(screenY) }
  } else if (rot === 1) {
    return { x: Math.round(screenY), y: Math.round(h - screenX) }
  } else if (rot === 2) {
    return { x: Math.round(w - screenX), y: Math.round(h - screenY) }
  } else {
    return { x: Math.round(w - screenY), y: Math.round(screenX) }
  }
}

const originalToScreen = (origX, origY, roiIndex) => {
  const image = images.value[roiIndex]
  if (!image) return { x: origX, y: origY }
  const w = image.naturalWidth
  const h = image.naturalHeight
  const rot = rotation.value % 4

  if (rot === 0) {
    return { x: origX, y: origY }
  } else if (rot === 1) {
    return { x: h - origY, y: origX }
  } else if (rot === 2) {
    return { x: w - origX, y: h - origY }
  } else {
    return { x: origY, y: w - origX }
  }
}

const drawSlot = (ctx, slot, roiIndex, isSelected) => {
  const bbox = normalizeBBox(slot.bbox_px || [0, 0, 0, 0], roiIndex)
  const [x0, y0, x1, y1] = bbox
  
  const screen0 = originalToScreen(x0, y0, roiIndex)
  const screen1 = originalToScreen(x1, y1, roiIndex)
  
  ctx.strokeStyle = isSelected ? '#f56c6c' : (slot.source === 'manual' ? '#00c853' : '#409eff')
  ctx.lineWidth = isSelected ? 3 : 2
  ctx.setLineDash(isSelected ? [5, 5] : [])
  ctx.strokeRect(
    Math.min(screen0.x, screen1.x),
    Math.min(screen0.y, screen1.y),
    Math.abs(screen1.x - screen0.x),
    Math.abs(screen1.y - screen0.y)
  )
  ctx.setLineDash([])
  
  ctx.fillStyle = isSelected ? '#f56c6c' : (slot.source === 'manual' ? '#00a64a' : '#409eff')
  ctx.font = '14px sans-serif'
  const tag = slot.source === 'manual' ? 'M' : 'Y'
  ctx.fillText(`${tag}${slot.slot_index}`, Math.min(screen0.x, screen1.x) + 2, Math.min(screen0.y, screen1.y) + 16)
}

const drawRotatedImage = (roiIndex) => {
  const canvas = canvasRefs.value[roiIndex]
  if (!canvas) return
  
  const ctx = canvas.getContext('2d')
  const image = images.value[roiIndex]
  if (!image) return
  
  const w = image.naturalWidth
  const h = image.naturalHeight
  const angle = (rotation.value * 90 * Math.PI) / 180
  
  if (rotation.value % 2 === 1) {
    canvas.width = h
    canvas.height = w
  } else {
    canvas.width = w
    canvas.height = h
  }
  
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  ctx.save()
  ctx.translate(canvas.width / 2, canvas.height / 2)
  ctx.rotate(angle)
  ctx.drawImage(image, -w / 2, -h / 2)
  ctx.restore()
  
  imageData.value[roiIndex] = ctx.getImageData(0, 0, canvas.width, canvas.height)
}

const drawAllSlots = (roiIndex) => {
  const canvas = canvasRefs.value[roiIndex]
  if (!canvas) return
  
  const ctx = canvas.getContext('2d')
  
  if (imageData.value[roiIndex]) {
    ctx.putImageData(imageData.value[roiIndex], 0, 0)
  } else {
    drawRotatedImage(roiIndex)
    if (imageData.value[roiIndex]) {
      ctx.putImageData(imageData.value[roiIndex], 0, 0)
    }
  }
  
  const roi = slotData.value.rois[roiIndex]
  if (!roi || !roi.slots) return
  
  roi.slots.forEach((slot) => {
    const isSelected = selectedSlot.value?.slot_id === slot.slot_id
    drawSlot(ctx, slot, roiIndex, isSelected)
  })
}

const loadImage = (roiIndex, url) => {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => {
      images.value[roiIndex] = img
      resolve()
    }
    img.onerror = reject
    // 后端返回的 /api/... 资源路径在 /extract/ 子路径下需走 /extract-api/ 转发
    img.src = resolveAssetUrl(url)
  })
}

const renderAllCanvases = async () => {
  for (let roiIndex = 0; roiIndex < slotData.value.rois.length; roiIndex++) {
    const roi = slotData.value.rois[roiIndex]
    if (roi.image_url) {
      try {
        await loadImage(roiIndex, roi.image_url)
        drawRotatedImage(roiIndex)
        drawAllSlots(roiIndex)
      } catch (err) {
        console.error('Failed to load image for roi', roiIndex, err)
      }
    }
  }
}

const toggleAddMode = () => {
  isAddMode.value = !isAddMode.value
  if (!isAddMode.value) {
    clearSelection()
    isDrawing.value = false
  }
}

const selectSlot = (roi, slot, roiIndex, slotIndex) => {
  if (isAddMode.value) return
  
  if (selectedSlot.value?.slot_id === slot.slot_id) {
    clearSelection()
  } else {
    selectedSlot.value = slot
    selectedRoiIndex.value = roiIndex
    selectedSlotIndex.value = slotIndex
    drawAllSlots(roiIndex)
  }
}

const clearSelection = () => {
  const prevRoiIndex = selectedRoiIndex.value
  selectedSlot.value = null
  selectedRoiIndex.value = -1
  selectedSlotIndex.value = -1
  if (prevRoiIndex >= 0) {
    drawAllSlots(prevRoiIndex)
  }
}

const deleteSelectedSlot = () => {
  if (!selectedSlot.value || selectedRoiIndex.value < 0) return
  
  slotData.value.rois[selectedRoiIndex.value].slots.splice(selectedSlotIndex.value, 1)
  setSlotData(jobId, deepClone(slotData.value))
  ElMessage.success('仓位已删除')
  drawAllSlots(selectedRoiIndex.value)
  clearSelection()
}

const startDraw = (e, roiIndex) => {
  if (!isAddMode.value) return
  
  isDrawing.value = true
  drawingRoiIndex.value = roiIndex
  
  const canvas = canvasRefs.value[roiIndex]
  const rect = canvas.getBoundingClientRect()
  
  const screenX = e.clientX - rect.left
  const screenY = e.clientY - rect.top
  const orig = screenToOriginal(screenX, screenY, roiIndex)
  
  drawingStart.value = { x: orig.x, y: orig.y }
  drawingEnd.value = { x: orig.x, y: orig.y }
}

const drawing = (e, roiIndex) => {
  if (!isDrawing.value || drawingRoiIndex.value !== roiIndex) return
  
  const canvas = canvasRefs.value[roiIndex]
  const ctx = canvas.getContext('2d')
  const rect = canvas.getBoundingClientRect()
  
  drawAllSlots(roiIndex)
  
  ctx.strokeStyle = '#f56c6c'
  ctx.lineWidth = 2
  ctx.setLineDash([5, 5])
  
  const screenX = e.clientX - rect.left
  const screenY = e.clientY - rect.top
  const orig = screenToOriginal(screenX, screenY, roiIndex)
  
  drawingEnd.value = { x: orig.x, y: orig.y }
  
  const screenStart = originalToScreen(drawingStart.value.x, drawingStart.value.y, roiIndex)
  const screenEnd = originalToScreen(drawingEnd.value.x, drawingEnd.value.y, roiIndex)
  
  ctx.strokeRect(
    Math.min(screenStart.x, screenEnd.x),
    Math.min(screenStart.y, screenEnd.y),
    Math.abs(screenEnd.x - screenStart.x),
    Math.abs(screenEnd.y - screenStart.y)
  )
  ctx.setLineDash([])
}

const endDraw = (e, roiIndex) => {
  if (!isDrawing.value || drawingRoiIndex.value !== roiIndex) return
  
  isDrawing.value = false
  
  const canvas = canvasRefs.value[roiIndex]
  const rect = canvas.getBoundingClientRect()
  
  const screenX = e.clientX - rect.left
  const screenY = e.clientY - rect.top
  const orig = screenToOriginal(screenX, screenY, roiIndex)
  
  drawingEnd.value = { x: orig.x, y: orig.y }
  
  const width = Math.abs(drawingEnd.value.x - drawingStart.value.x)
  const height = Math.abs(drawingEnd.value.y - drawingStart.value.y)
  
  if (width < 10 || height < 10) {
    ElMessage.warning('请绘制更大的区域')
    drawAllSlots(roiIndex)
    return
  }
  
  const roi = slotData.value.rois[roiIndex]
  const bbox = normalizeBBox([drawingStart.value.x, drawingStart.value.y, drawingEnd.value.x, drawingEnd.value.y], roiIndex)
  
  pendingSlot.value = {
    roi: roi,
    roiIndex: roiIndex,
    bbox: bbox,
  }
  
  showAddConfirm.value = true
  drawAllSlots(roiIndex)
}

const handleCanvasClick = (e, roiIndex) => {
  if (isAddMode.value || isDrawing.value) return
  
  const canvas = canvasRefs.value[roiIndex]
  const rect = canvas.getBoundingClientRect()
  const screenX = e.clientX - rect.left
  const screenY = e.clientY - rect.top
  
  const roi = slotData.value.rois[roiIndex]
  if (!roi || !roi.slots) return
  
  let clickedSlot = null
  let clickedSlotIndex = -1
  
  for (let i = 0; i < roi.slots.length; i++) {
    const slot = roi.slots[i]
    const bbox = normalizeBBox(slot.bbox_px || [0, 0, 0, 0], roiIndex)
    const [x0, y0, x1, y1] = bbox
    
    const screen0 = originalToScreen(x0, y0, roiIndex)
    const screen1 = originalToScreen(x1, y1, roiIndex)
    
    if (
      screenX >= Math.min(screen0.x, screen1.x) &&
      screenX <= Math.max(screen0.x, screen1.x) &&
      screenY >= Math.min(screen0.y, screen1.y) &&
      screenY <= Math.max(screen0.y, screen1.y)
    ) {
      clickedSlot = slot
      clickedSlotIndex = i
      break
    }
  }
  
  if (clickedSlot) {
    selectSlot(roi, clickedSlot, roiIndex, clickedSlotIndex)
  } else {
    clearSelection()
  }
}

const confirmAddSlot = async () => {
  if (!pendingSlot.value) return
  
  const { roi, bbox, roiIndex } = pendingSlot.value
  
  const newSlot = {
    slot_index: roi.slots.length + 1,
    slot_id: `${roi.roi_id}_slot_${(roi.slots.length + 1).toString().padStart(3, '0')}`,
    bbox_px: bbox,
    source: 'manual',
    score: 1.0,
  }
  
  roi.slots.push(newSlot)
  setSlotData(jobId, deepClone(slotData.value))
  
  try {
    await reviewApi.saveSlotReview(jobId, slotData.value.rois)
    ElMessage.success('仓位已添加')
    drawAllSlots(roiIndex)
  } catch (error) {
    ElMessage.error('保存仓位失败')
    roi.slots.pop()
    setSlotData(jobId, deepClone(slotData.value))
    return
  }
  
  cancelAddSlot()
}

const cancelAddSlot = () => {
  pendingSlot.value = null
  showAddConfirm.value = false
  isDrawing.value = false
  drawingRoiIndex.value = -1
  isAddMode.value = false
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

const loadSlotData = async (forceRefresh = false) => {
  const isProcessing = job.value?.status && job.value.status.startsWith('processing_')
  const cachedData = getSlotData(jobId)
  
  if (!forceRefresh && cachedData && cachedData.rois && cachedData.rois.length > 0 && !isProcessing) {
    slotData.value = deepClone(cachedData)
    return
  }

  try {
    const response = await reviewApi.getSlotReview(jobId)
    // 后端 /slot-review 已统一 ok() 包装，unwrap 解出业务数据 { job, rois }
    const data = unwrap(response)
    slotData.value = data
    setSlotData(jobId, deepClone(data))
  } catch (error) {
    console.error('加载仓位数据失败', error)
  }
}

/** 从后端加载标注页保存的旋转角度，保持与标注页一致的显示方向 */
const loadRotation = async () => {
  try {
    const response = await roiApi.getRotation(jobId)
    const data = unwrap(response)
    rotation.value = Number(data?.rotation ?? 3) % 4
  } catch (error) {
    console.error('加载旋转角度失败', error)
  }
}

const checkProcessing = async () => {
  await loadJob()
  const cachedProcessing = getProcessingState(jobId)
  
  if (job.value?.status === 'waiting_slot_review' || 
      job.value?.status === 'completed') {
    if (isProcessing.value) {
      isProcessing.value = false
      setProcessingState(jobId, false)
      await loadSlotData(true)
      // 处理完成，停止轮询
      stop()
    }
  } else {
    isProcessing.value = cachedProcessing || true
    setProcessingState(jobId, isProcessing.value)
  }
}

// 复用通用轮询逻辑（约 3 秒间隔），组件卸载时自动清理定时器
const { start, stop } = useJobPolling({
  fetchFn: checkProcessing,
  intervalMs: 3000,
  immediate: false,
})

watch([() => slotData.value, isProcessing], async () => {
  if (!isProcessing.value && slotData.value.rois && slotData.value.rois.length > 0) {
    await nextTick()
    await renderAllCanvases()
  }
}, { deep: true })

// 旋转角度变化后重新绘制所有画布，保持与标注页一致的显示方向
watch(rotation, async () => {
  if (isProcessing.value || !slotData.value.rois || slotData.value.rois.length === 0) return
  await nextTick()
  await renderAllCanvases()
})

const goToAnnotate = () => {
  stop()
  router.push(`/annotate/${jobId}`)
}

const confirmAndContinue = async () => {
  if (!canConfirm.value) return

  const isFirstTime = job.value?.status === 'waiting_slot_review'

  try {
    await reviewApi.saveSlotReview(jobId, slotData.value.rois)
  } catch (error) {
    ElMessage.error('操作失败')
    return
  }

  // 检查仓位审核状态,如有未确认仓位则弹窗提醒
  try {
    const resp = await reviewApi.getReviewStatus(jobId)
    const data = resp?.data?.data
    if (data && data.total_slot_count > 0 && data.unreviewed_count > 0) {
      unreviewedInfo.total_slot_count = data.total_slot_count
      unreviewedInfo.unreviewed_count = data.unreviewed_count
      pendingContinueTarget.value = { isFirstTime }
      showUnreviewedWarning.value = true
      return
    }
  } catch (statusErr) {
    console.warn('[confirmAndContinue] 查询审核状态失败,继续:', statusErr)
  }

  await doContinue(isFirstTime)
}

const proceedContinueAnyway = async () => {
  showUnreviewedWarning.value = false
  const target = pendingContinueTarget.value
  pendingContinueTarget.value = null
  if (target) {
    await doContinue(target.isFirstTime)
  }
}

const cancelContinueWithUnreviewed = () => {
  showUnreviewedWarning.value = false
  pendingContinueTarget.value = null
}

const doContinue = async (isFirstTime) => {
  try {
    if (isFirstTime) {
      ElMessage.success('已确认仓位，正在自动检测元件...')
      router.push({ path: `/component-review/${jobId}`, query: { autoDetect: 'true' } })
    } else {
      ElMessage.success('已确认仓位')
      router.push(`/component-review/${jobId}`)
    }
  } catch (error) {
    console.error('跳转失败:', error)
    ElMessage.error('跳转失败')
  }
}

const confirmReviewFinished = async () => {
  if (confirmingReview.value) return
  if (slotReviewed.value) {
    ElMessage.info('该任务已完成仓位审核确认')
    return
  }

  // 先保存最新编辑
  try {
    await reviewApi.saveSlotReview(jobId, slotData.value.rois)
  } catch (saveErr) {
    console.error('[confirmReviewFinished] 保存仓位失败:', saveErr)
    ElMessage.error('保存仓位失败,无法完成确认')
    return
  }

  confirmingReview.value = true
  try {
    const resp = await reviewApi.confirmSlotReview(jobId)
    slotReviewed.value = true
    const reviewedCount = resp?.data?.data?.reviewed_slots ?? 0
    ElMessage.success(`元件审核已确认完成（共 ${reviewedCount} 个仓位）`)
  } catch (err) {
    console.error('[confirmReviewFinished] 确认失败:', err)
    ElMessage.error('确认元件审核完成失败')
  } finally {
    confirmingReview.value = false
  }
}

const loadReviewStatus = async () => {
  try {
    const resp = await reviewApi.getReviewStatus(jobId)
    const data = resp?.data?.data
    if (data) {
      // 所有仓位都已 reviewed 时,按钮文案切换为"已确认元件审核"
      slotReviewed.value = data.total_slot_count > 0 && data.unreviewed_count === 0
    }
  } catch (err) {
    console.warn('[loadReviewStatus] 查询失败:', err)
  }
}

onMounted(async () => {
  await loadJob()
  await loadRotation()
  await loadSlotData()
  await loadReviewStatus()
  start()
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

.toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 16px;
  background: #f5f7fa;
  border-radius: 8px;
  margin-bottom: 20px;
}

.toolbar-title {
  font-size: 14px;
  color: #606266;
}

.toolbar .el-button.active {
  background: #409eff;
  border-color: #409eff;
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

.canvas-container {
  position: relative;
}

.canvas-container canvas {
  display: block;
  cursor: crosshair;
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px solid #dcdfe6;
}

.unreviewed-warning {
  font-size: 14px;
  line-height: 1.8;
  color: #303133;
}

.unreviewed-warning p {
  margin: 8px 0;
}
</style>