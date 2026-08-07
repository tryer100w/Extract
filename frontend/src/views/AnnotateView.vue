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
          @mouseup="endDrawHandler"
          @mouseleave="endDrawHandler"
        ></canvas>
        <div
          v-if="selectedAnnotation !== null"
          class="delete-popup"
          :style="{ left: popupPos.x + 'px', top: popupPos.y + 'px' }"
        >
          <el-button type="danger" size="small" @click.stop="deleteAnnotationByIndex(selectedAnnotation)">删除此标注</el-button>
        </div>
      </div>

      <div class="toolbar">
        <div class="shortcuts-hint">
          <span>快捷键：Delete 删除选中标注 | Ctrl+Z 撤销 | Ctrl+Y 恢复</span>
        </div>
      </div>

      <div class="annotation-list">
        <el-table :data="annotations" border style="width: 100%" max-height="200" fit>
          <el-table-column prop="roi_index" label="序号" width="80" align="center" />
          <el-table-column prop="x0" label="X0" min-width="100" align="center" />
          <el-table-column prop="y0" label="Y0" min-width="100" align="center" />
          <el-table-column prop="x1" label="X1" min-width="100" align="center" />
          <el-table-column prop="y1" label="Y1" min-width="100" align="center" />
          <el-table-column label="操作" width="120" align="center" fixed="right">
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
        <span class="disabled-tip" aria-hidden="true"></span>
      </el-tooltip>
    </el-card>

    <el-empty v-else-if="loading" description="加载中..." />
    <el-empty v-else description="任务不存在" />
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted, nextTick, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { jobApi, roiApi, pdfApi } from '@/api'
import { unwrap } from '@/utils/response'
import { useJobStore } from '@/store/jobStore'
import { useCanvasAnnotation } from '@/composables/useCanvasAnnotation'

const route = useRoute()
const router = useRouter()
const jobId = route.params.jobId

const { setJob, getJob, setAnnotations, getAnnotations } = useJobStore()

const job = ref(null)
const loading = ref(true)
const pageIndex = ref(0)
const processing = ref(false)
const hasSaved = ref(false)

const canvasRef = ref()
const containerRef = ref()
const annotations = ref([])

// 复用 canvas 标注核心逻辑（画布初始化/绘制/旋转/框选交互/标注渲染）
const {
  rotation,
  selectedAnnotation,
  popupPos,
  drawAllAnnotations,
  drawRotatedImage,
  loadImageFromBlob,
  rotateLeft,
  rotateRight,
  handleCanvasClick,
  startDraw,
  drawing,
  endDraw,
  dispose,
} = useCanvasAnnotation(canvasRef, annotations, pageIndex)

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
      // 修复：后端契约 { code, message, data }，取 response.data.data 才是任务详情
      job.value = unwrap(response)
      setJob(job.value)
    }
    await nextTick()
    await loadPage()
    await loadSavedAnnotations()
    // 加载已保存的旋转角度（Redis），恢复用户标注时的页面方向
    await loadRotation()
  } catch (error) {
    ElMessage.error('加载任务失败: ' + (error.response?.data?.detail || error.message))
    console.error('加载任务失败', error)
  } finally {
    loading.value = false
  }
}

// 标注旋转角度：与仓位/元件审核页共用同一份（存 Redis，整本 PDF 一个角度）
const rotationReady = ref(false)
// 已持久化的角度，避免初始化时把刚加载的值又写回 Redis
const savedRotationValue = ref(null)

/** 从后端加载已保存的旋转角度并重绘画布 */
const loadRotation = async () => {
  try {
    const response = await roiApi.getRotation(jobId)
    const data = unwrap(response)
    const savedRotation = Number(data?.rotation ?? 3) % 4
    savedRotationValue.value = savedRotation
    if (savedRotation !== rotation.value) {
      rotation.value = savedRotation
      drawRotatedImage()
    }
  } catch (error) {
    console.error('加载旋转角度失败', error)
  } finally {
    // 初始化完成，之后用户手动旋转才触发保存
    rotationReady.value = true
  }
}

// 用户旋转页面时持久化角度，供仓位/元件审核页保持一致的显示方向
watch(rotation, (val) => {
  if (!rotationReady.value || val === savedRotationValue.value) return
  savedRotationValue.value = val
  roiApi.saveRotation(jobId, val).catch((error) => {
    console.error('保存旋转角度失败', error)
  })
})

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
    // 修复：兼容后端返回结构（数组 / { rois: [...] } / 统一包装壳），
    // 修复后 ROI 可从后端正确回载，不再依赖 localStorage 兜底
    const data = unwrap(response)
    const rois = Array.isArray(data) ? data : (Array.isArray(data?.rois) ? data.rois : [])
    if (rois.length > 0) {
      annotations.value = rois.map((item, index) => ({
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

const loadPage = async () => {
  if (!canvasRef.value) return
  try {
    const response = await pdfApi.getPreview(jobId, pageIndex.value)
    // 由 composable 统一管理 objectURL 生命周期（替换/卸载时 revoke），避免内存泄漏
    await loadImageFromBlob(response.data)
    drawRotatedImage()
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

/** 框选结束：canvas 绘制由 composable 完成，这里处理缓存/历史/提示等副作用 */
const endDrawHandler = (e) => {
  const newAnnotation = endDraw(e)
  if (newAnnotation) {
    hasSaved.value = false
    saveHistory()
    setAnnotations(jobId, JSON.parse(JSON.stringify(annotations.value)))
    ElMessage.success('已添加 Component 标注')
  }
}

const deleteAnnotationByIndex = (index) => {
  if (index < 0 || index >= annotations.value.length) return
  annotations.value.splice(index, 1)
  annotations.value.forEach((ann, idx) => {
    ann.roi_index = idx
  })
  if (selectedAnnotation.value === index) {
    selectedAnnotation.value = null
  } else if (selectedAnnotation.value !== null && selectedAnnotation.value > index) {
    selectedAnnotation.value--
  }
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
    await jobApi.process(jobId)
    ElMessage.info('正在提取仓位，请稍候...')

    let attempts = 0
    const maxAttempts = 120
    const interval = 2000

    while (attempts < maxAttempts) {
      await new Promise(resolve => setTimeout(resolve, interval))
      attempts++

      try {
        const response = await jobApi.get(jobId)
        const currentStatus = response.data.data.status
        setJob(response.data.data)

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
    deleteAnnotationByIndex(selectedAnnotation.value)
  }
}

onMounted(() => {
  loadJob()
  window.addEventListener('keydown', handleKeydown)
})

onUnmounted(() => {
  // 释放 canvas 资源（revoke objectURL），防止内存泄漏
  dispose()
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

.disabled-tip {
  display: inline-block;
  width: 1px;
  height: 1px;
}
</style>
