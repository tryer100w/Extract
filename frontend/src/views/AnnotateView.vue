<template>
  <div class="annotate-view">
    <el-card v-if="job">
      <template #header>
        <div class="card-header">
          <h2>人工标注 - {{ job.source_pdf_name }}</h2>
          <el-space>
            <el-button @click="prevPage" :disabled="pageIndex <= 0">上一页</el-button>
            <span>第 {{ pageIndex + 1 }} / {{ job.page_count }} 页</span>
            <el-button @click="nextPage" :disabled="pageIndex >= job.page_count - 1">下一页</el-button>
            <el-divider direction="vertical" />
            <el-button @click="rotateLeft" icon="el-icon-refresh-left">左旋</el-button>
            <el-button @click="rotateRight" icon="el-icon-refresh-right">右旋</el-button>
            <span>旋转: {{ rotation * 90 }}°</span>
          </el-space>
        </div>
      </template>

      <div class="canvas-container" ref="containerRef">
        <canvas
          ref="canvasRef"
          @click="handleCanvasClick"
          @mousedown="startDraw"
          @mousemove="drawing"
          @mouseup="endDraw"
          @mouseleave="endDraw"
        ></canvas>
        <div
          v-if="selectedAnnotation !== null"
          class="delete-popup"
          :style="{ left: popupPos.x + 'px', top: popupPos.y + 'px' }"
        >
          <el-button type="danger" size="small" @click.stop="deleteAnnotation">删除此标注</el-button>
        </div>
      </div>

      <div class="toolbar">
        <el-form inline>
          <el-form-item label="标注类型">
            <el-select v-model="currentLabel" style="width: 150px">
              <el-option label="ID" value="ID" />
              <el-option label="LineName" value="LineName" />
              <el-option label="ACB" value="ACB" />
              <el-option label="MCCB" value="MCCB" />
              <el-option label="Component" value="Component" />
            </el-select>
          </el-form-item>
        </el-form>
        <div class="shortcuts-hint">
          <span>快捷键：Delete 删除选中标注 | Ctrl+Z 撤销 | Ctrl+Y 恢复</span>
        </div>
      </div>

      <div class="annotation-list">
        <el-table :data="annotations" border style="width: 100%" max-height="200">
          <el-table-column prop="roi_index" label="序号" width="60" />
          <el-table-column prop="label" label="类型" width="100" />
          <el-table-column prop="x0" label="X0" width="70" />
          <el-table-column prop="y0" label="Y0" width="70" />
          <el-table-column prop="x1" label="X1" width="70" />
          <el-table-column prop="y1" label="Y1" width="70" />
          <el-table-column label="操作" width="120">
            <template #default="scope">
              <el-button size="small" type="danger" @click="deleteAnnotationByIndex(scope.$index)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div class="actions">
        <el-button
          type="success"
          @click="runModelExtract"
          :loading="processing"
          :disabled="!hasSaved || processing"
        >
          模型提取仓位
        </el-button>
        <el-button type="primary" @click="saveAnnotations">保存标注</el-button>
        <el-button
          type="info"
          @click="undoAnnotation"
          :disabled="historyIndex <= 0"
        >
          撤销 (Ctrl+Z)
        </el-button>
        <el-button
          type="info"
          @click="redoAnnotation"
          :disabled="historyIndex >= history.length - 1"
        >
          恢复 (Ctrl+Y)
        </el-button>
      </div>

      <el-tooltip
        v-if="!hasSaved && annotations.length > 0"
        content="请先保存标注后再进行模型提取"
        placement="top"
        :open-delay="1000"
      >
        <el-button type="success" disabled style="visibility: hidden; position: absolute;">提示</el-button>
      </el-tooltip>
    </el-card>

    <el-empty v-else-if="loading" description="加载中..." />
    <el-empty v-else description="任务不存在" />
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { jobApi, roiApi, pipelineApi, pdfApi } from '@/api'
import { useJobStore } from '@/store/jobStore'

const route = useRoute()
const router = useRouter()
const jobId = route.params.jobId

const { setJob, getJob, setAnnotations, getAnnotations } = useJobStore()

const job = ref(null)
const loading = ref(true)
const pageIndex = ref(0)
const currentLabel = ref('Component')
const processing = ref(false)
const hasSaved = ref(false)
const rotation = ref(3)

const canvasRef = ref()
const containerRef = ref()
const imageData = ref(null)
const image = ref(null)
const selectedAnnotation = ref(null)
const popupPos = ref({ x: 0, y: 0 })

let isDrawing = false
let startX = 0
let startY = 0
const annotations = ref([])

const history = ref([])
const historyIndex = ref(-1)

const saveHistory = () => {
  history.value = history.value.slice(0, historyIndex.value + 1)
  history.value.push(JSON.parse(JSON.stringify(annotations.value)))
  historyIndex.value = history.value.length - 1
}

const undoAnnotation = () => {
  if (historyIndex.value > 0) {
    historyIndex.value--
    annotations.value = JSON.parse(JSON.stringify(history.value[historyIndex.value]))
    drawAllAnnotations()
    hasSaved.value = false
    ElMessage.info('已撤销')
  }
}

const redoAnnotation = () => {
  if (historyIndex.value < history.value.length - 1) {
    historyIndex.value++
    annotations.value = JSON.parse(JSON.stringify(history.value[historyIndex.value]))
    drawAllAnnotations()
    hasSaved.value = false
    ElMessage.info('已恢复')
  }
}

const loadJob = async () => {
  try {
    const cachedJob = getJob()
    if (cachedJob && cachedJob.job_id === jobId) {
      job.value = cachedJob
    } else {
      const response = await jobApi.get(jobId)
      job.value = response.data
      setJob(job.value)
    }
    await nextTick()
    await loadPage()
    await loadSavedAnnotations()
  } catch (error) {
    ElMessage.error('加载任务失败: ' + (error.response?.data?.detail || error.message))
    console.error('加载任务失败', error)
  } finally {
    loading.value = false
  }
}

const loadSavedAnnotations = async () => {
  const cachedAnnotations = getAnnotations(jobId)
  if (cachedAnnotations) {
    annotations.value = JSON.parse(JSON.stringify(cachedAnnotations))
    hasSaved.value = true
    history.value = [JSON.parse(JSON.stringify(annotations.value))]
    historyIndex.value = 0
    drawAllAnnotations()
    return
  }

  try {
    const response = await roiApi.list(jobId, 0)
    if (response.data && response.data.length > 0) {
      annotations.value = response.data.map((item, index) => ({
        ...item,
        roi_index: index,
      }))
      hasSaved.value = true
    }
  } catch (error) {
    console.error('加载已保存标注失败', error)
  } finally {
    setAnnotations(jobId, JSON.parse(JSON.stringify(annotations.value)))
    history.value = [JSON.parse(JSON.stringify(annotations.value))]
    historyIndex.value = 0
  }
}

const drawAllAnnotations = () => {
  const canvas = canvasRef.value
  const ctx = canvas.getContext('2d')
  if (!imageData.value) return

  ctx.putImageData(imageData.value, 0, 0)

  annotations.value.forEach((ann, idx) => {
    const isSelected = selectedAnnotation.value === idx
    const screen0 = originalToScreen(ann.x0, ann.y0)
    const screen1 = originalToScreen(ann.x1, ann.y1)

    ctx.strokeStyle = isSelected ? '#f56c6c' : '#409eff'
    ctx.lineWidth = isSelected ? 3 : 2
    ctx.setLineDash(isSelected ? [5, 5] : [])
    ctx.strokeRect(
      Math.min(screen0.x, screen1.x),
      Math.min(screen0.y, screen1.y),
      Math.abs(screen1.x - screen0.x),
      Math.abs(screen1.y - screen0.y)
    )
    ctx.setLineDash([])

    ctx.fillStyle = isSelected ? '#f56c6c' : '#409eff'
    ctx.font = '14px sans-serif'
    ctx.fillText(`${idx + 1}. ${ann.label}`, Math.min(screen0.x, screen1.x) + 2, Math.min(screen0.y, screen1.y) + 16)
  })
}

const loadPage = async () => {
  const canvas = canvasRef.value
  if (!canvas) return
  const ctx = canvas.getContext('2d')

  try {
    const response = await pdfApi.getPreview(jobId, pageIndex.value)
    const blob = response.data
    const url = URL.createObjectURL(blob)
    image.value = new Image()
    image.value.src = url

    image.value.onload = () => {
      drawRotatedImage()
    }
  } catch (error) {
    console.error('加载预览失败', error)
    ElMessage.error('加载预览失败: ' + (error.response?.data?.detail || error.message))
  }
}

const drawRotatedImage = () => {
  const canvas = canvasRef.value
  if (!canvas || !image.value) return
  const ctx = canvas.getContext('2d')

  const angle = (rotation.value * 90 * Math.PI) / 180
  const w = image.value.width
  const h = image.value.height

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
  ctx.drawImage(image.value, -w / 2, -h / 2)
  ctx.restore()

  imageData.value = ctx.getImageData(0, 0, canvas.width, canvas.height)
  drawAllAnnotations()
}

const screenToOriginal = (screenX, screenY) => {
  if (!image.value) return { x: screenX, y: screenY }
  const w = image.value.width
  const h = image.value.height
  const rot = rotation.value % 4

  if (rot === 0) {
    return { x: screenX, y: screenY }
  } else if (rot === 1) {
    return { x: screenY, y: h - screenX }
  } else if (rot === 2) {
    return { x: w - screenX, y: h - screenY }
  } else {
    return { x: w - screenY, y: screenX }
  }
}

const originalToScreen = (origX, origY) => {
  if (!image.value) return { x: origX, y: origY }
  const w = image.value.width
  const h = image.value.height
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

const rotateLeft = () => {
  rotation.value = (rotation.value - 1 + 4) % 4
  drawRotatedImage()
}

const rotateRight = () => {
  rotation.value = (rotation.value + 1) % 4
  drawRotatedImage()
}

const prevPage = () => {
  if (pageIndex.value > 0) {
    pageIndex.value--
    loadPage()
  }
}

const nextPage = () => {
  if (job.value && pageIndex.value < job.value.page_count - 1) {
    pageIndex.value++
    loadPage()
  }
}

const handleCanvasClick = (e) => {
  const canvas = canvasRef.value
  const rect = canvas.getBoundingClientRect()
  const screenX = e.clientX - rect.left
  const screenY = e.clientY - rect.top

  let clickedIndex = null
  for (let i = 0; i < annotations.value.length; i++) {
    const ann = annotations.value[i]
    const screen0 = originalToScreen(ann.x0, ann.y0)
    const screen1 = originalToScreen(ann.x1, ann.y1)
    if (
      screenX >= Math.min(screen0.x, screen1.x) &&
      screenX <= Math.max(screen0.x, screen1.x) &&
      screenY >= Math.min(screen0.y, screen1.y) &&
      screenY <= Math.max(screen0.y, screen1.y)
    ) {
      clickedIndex = i
      break
    }
  }

  if (clickedIndex !== null) {
    if (selectedAnnotation.value === clickedIndex) {
      selectedAnnotation.value = null
    } else {
      selectedAnnotation.value = clickedIndex
      popupPos.value = { x: screenX, y: screenY }
    }
    drawAllAnnotations()
  } else {
    selectedAnnotation.value = null
  }
}

const startDraw = (e) => {
  isDrawing = true
  const rect = canvasRef.value.getBoundingClientRect()
  const screenX = e.clientX - rect.left
  const screenY = e.clientY - rect.top
  const orig = screenToOriginal(screenX, screenY)
  startX = orig.x
  startY = orig.y
}

const drawing = (e) => {
  if (!isDrawing) return
  const canvas = canvasRef.value
  const ctx = canvas.getContext('2d')
  const rect = canvas.getBoundingClientRect()

  drawAllAnnotations()
  ctx.strokeStyle = '#409eff'
  ctx.lineWidth = 2
  ctx.setLineDash([5, 5])

  const screenX = e.clientX - rect.left
  const screenY = e.clientY - rect.top
  const orig = screenToOriginal(screenX, screenY)

  const screenStart = originalToScreen(startX, startY)
  const screenEnd = originalToScreen(orig.x, orig.y)

  ctx.strokeRect(
    Math.min(screenStart.x, screenEnd.x),
    Math.min(screenStart.y, screenEnd.y),
    Math.abs(screenEnd.x - screenStart.x),
    Math.abs(screenEnd.y - screenStart.y)
  )
  ctx.setLineDash([])
}

const endDraw = (e) => {
  if (!isDrawing) return
  isDrawing = false

  const canvas = canvasRef.value
  const ctx = canvas.getContext('2d')
  const rect = canvas.getBoundingClientRect()

  const screenX = e.clientX - rect.left
  const screenY = e.clientY - rect.top
  const orig = screenToOriginal(screenX, screenY)

  const width = Math.abs(orig.x - startX)
  const height = Math.abs(orig.y - startY)

  if (width < 5 || height < 5) {
    drawAllAnnotations()
    return
  }

  annotations.value.push({
    page_index: pageIndex.value,
    roi_index: annotations.value.length,
    label: currentLabel.value,
    x0: Math.min(startX, orig.x),
    y0: Math.min(startY, orig.y),
    x1: Math.max(startX, orig.x),
    y1: Math.max(startY, orig.y),
    preview_w: image.value.width,
    preview_h: image.value.height,
    pdf_x0: Math.min(startX, orig.x),
    pdf_y0: Math.min(startY, orig.y),
    pdf_x1: Math.max(startX, orig.x),
    pdf_y1: Math.max(startY, orig.y),
  })

  hasSaved.value = false
  saveHistory()
  setAnnotations(jobId, JSON.parse(JSON.stringify(annotations.value)))
  drawAllAnnotations()
  ElMessage.success(`已添加 ${currentLabel.value} 标注`)
}

const deleteAnnotation = () => {
  if (selectedAnnotation.value !== null) {
    annotations.value.splice(selectedAnnotation.value, 1)
    annotations.value.forEach((ann, idx) => {
      ann.roi_index = idx
    })
    selectedAnnotation.value = null
    hasSaved.value = false
    saveHistory()
    setAnnotations(jobId, JSON.parse(JSON.stringify(annotations.value)))
    drawAllAnnotations()
    ElMessage.success('标注已删除')
  }
}

const deleteAnnotationByIndex = (index) => {
  annotations.value.splice(index, 1)
  annotations.value.forEach((ann, idx) => {
    ann.roi_index = idx
  })
  selectedAnnotation.value = null
  hasSaved.value = false
  saveHistory()
  setAnnotations(jobId, JSON.parse(JSON.stringify(annotations.value)))
  drawAllAnnotations()
  ElMessage.success('标注已删除')
}

const runModelExtract = async () => {
  if (!hasSaved.value) {
    ElMessage.warning('请先保存标注后再进行模型提取')
    return
  }

  processing.value = true
  try {
    await pipelineApi.extractSlots(jobId)
    ElMessage.info('正在提取仓位，请稍候...')
    
    let attempts = 0
    const maxAttempts = 120
    const interval = 2000
    
    while (attempts < maxAttempts) {
      await new Promise(resolve => setTimeout(resolve, interval))
      attempts++
      
      try {
        const response = await jobApi.get(jobId)
        const currentStatus = response.data.status
        setJob(response.data)
        
        console.log(`[轮询] 第 ${attempts} 次，响应数据:`, JSON.stringify(response.data, null, 2))
        console.log(`[轮询] 当前状态: ${currentStatus}`)
        console.log(`[轮询] 目标路由: /slot-review/${jobId}`)
        console.log(`[轮询] 状态匹配: ${currentStatus === 'waiting_slot_review'}`)
        
        if (currentStatus === 'waiting_slot_review') {
          ElMessage.success('模型提取完成')
          router.push(`/slot-review/${jobId}`)
          return
        } else if (currentStatus === 'failed') {
          ElMessage.error('模型提取失败')
          return
        } else if (currentStatus === 'pending_slot_detection') {
          ElMessage.warning('YOLO模型不可用，请手动标注')
          return
        } else if (currentStatus === 'processing_export') {
          if (attempts === 1) {
            ElMessage.info('正在导出标注数据...')
          }
        } else if (currentStatus === 'processing_slot_yolo') {
          if (attempts === 1) {
            ElMessage.info('正在运行YOLO模型检测...')
          }
        } else if (currentStatus === 'completed') {
          ElMessage.success('处理已完成')
          router.push(`/result/${jobId}`)
          return
        }
      } catch (pollError) {
        console.error('轮询状态失败:', pollError)
      }
    }
    
    ElMessage.error('模型提取超时，请稍后手动查看')
  } catch (error) {
    console.error('模型提取请求失败:', error)
    ElMessage.error('模型提取失败')
  } finally {
    processing.value = false
  }
}

const saveAnnotations = async () => {
  if (annotations.value.length === 0) {
    ElMessage.warning('没有可保存的标注')
    return
  }

  try {
    await roiApi.save(jobId, 0, annotations.value)
    hasSaved.value = true
    const updatedJob = { ...job.value, status: 'annotating' }
    setJob(updatedJob)
    ElMessage.success('保存成功')
  } catch (error) {
    ElMessage.error('保存失败')
  }
}

const handleKeydown = (e) => {
  if (e.ctrlKey || e.metaKey) {
    if (e.key === 'z') {
      e.preventDefault()
      undoAnnotation()
    } else if (e.key === 'y') {
      e.preventDefault()
      redoAnnotation()
    }
  } else if ((e.key === 'Delete' || e.key === 'Backspace') && selectedAnnotation.value !== null) {
    e.preventDefault()
    deleteAnnotation()
  }
}

onMounted(() => {
  loadJob()
  window.addEventListener('keydown', handleKeydown)
})

onUnmounted(() => {
  if (image.value) {
    URL.revokeObjectURL(image.value.src)
  }
  window.removeEventListener('keydown', handleKeydown)
})
</script>

<style scoped>
.annotate-view {
  max-width: 1200px;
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

.canvas-container {
  border: 1px solid #dcdfe6;
  margin: 16px 0;
  overflow: auto;
  max-height: 600px;
  position: relative;
}

.canvas-container canvas {
  cursor: crosshair;
}

.delete-popup {
  position: absolute;
  z-index: 100;
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 4px;
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.1);
  padding: 4px;
}

.toolbar {
  padding: 12px;
  background: #f5f7fa;
  border-radius: 4px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}

.shortcuts-hint {
  font-size: 12px;
  color: #909399;
}

.annotation-list {
  margin: 16px 0;
}

.actions {
  margin-top: 16px;
  text-align: right;
}

.actions button {
  margin-left: 8px;
}
</style>