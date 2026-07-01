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
          :disabled="!hasSaved"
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

const route = useRoute()
const router = useRouter()
const jobId = route.params.jobId

const job = ref(null)
const loading = ref(true)
const pageIndex = ref(0)
const currentLabel = ref('Component')
const processing = ref(false)
const hasSaved = ref(false)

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
    const response = await jobApi.get(jobId)
    job.value = response.data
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
    ctx.strokeStyle = isSelected ? '#f56c6c' : '#409eff'
    ctx.lineWidth = isSelected ? 3 : 2
    ctx.setLineDash(isSelected ? [5, 5] : [])
    ctx.strokeRect(ann.x0, ann.y0, ann.x1 - ann.x0, ann.y1 - ann.y0)
    ctx.setLineDash([])

    ctx.fillStyle = isSelected ? '#f56c6c' : '#409eff'
    ctx.font = '14px sans-serif'
    ctx.fillText(`${idx + 1}. ${ann.label}`, ann.x0 + 2, ann.y0 + 16)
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
      canvas.width = image.value.width
      canvas.height = image.value.height
      ctx.drawImage(image.value, 0, 0)
      imageData.value = ctx.getImageData(0, 0, canvas.width, canvas.height)
      drawAllAnnotations()
    }
  } catch (error) {
    console.error('加载预览失败', error)
    ElMessage.error('加载预览失败: ' + (error.response?.data?.detail || error.message))
  }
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
  const clickX = e.clientX - rect.left
  const clickY = e.clientY - rect.top

  let clickedIndex = null
  for (let i = 0; i < annotations.value.length; i++) {
    const ann = annotations.value[i]
    if (
      clickX >= ann.x0 &&
      clickX <= ann.x1 &&
      clickY >= ann.y0 &&
      clickY <= ann.y1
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
      popupPos.value = { x: clickX, y: clickY }
    }
    drawAllAnnotations()
  } else {
    selectedAnnotation.value = null
  }
}

const startDraw = (e) => {
  isDrawing = true
  const rect = canvasRef.value.getBoundingClientRect()
  startX = e.clientX - rect.left
  startY = e.clientY - rect.top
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

  const currentX = e.clientX - rect.left
  const currentY = e.clientY - rect.top

  ctx.strokeRect(startX, startY, currentX - startX, currentY - startY)
  ctx.setLineDash([])
}

const endDraw = (e) => {
  if (!isDrawing) return
  isDrawing = false

  const canvas = canvasRef.value
  const ctx = canvas.getContext('2d')
  const rect = canvas.getBoundingClientRect()

  const endX = e.clientX - rect.left
  const endY = e.clientY - rect.top

  const width = Math.abs(endX - startX)
  const height = Math.abs(endY - startY)

  if (width < 5 || height < 5) {
    drawAllAnnotations()
    return
  }

  annotations.value.push({
    page_index: pageIndex.value,
    roi_index: annotations.value.length,
    label: currentLabel.value,
    x0: Math.min(startX, endX),
    y0: Math.min(startY, endY),
    x1: Math.max(startX, endX),
    y1: Math.max(startY, endY),
    preview_w: canvas.width,
    preview_h: canvas.height,
    pdf_x0: Math.min(startX, endX),
    pdf_y0: Math.min(startY, endY),
    pdf_x1: Math.max(startX, endX),
    pdf_y1: Math.max(startY, endY),
  })

  hasSaved.value = false
  saveHistory()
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
    ElMessage.success('模型提取完成')
    router.push(`/slot-review/${jobId}`)
  } catch (error) {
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