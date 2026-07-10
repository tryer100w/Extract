import { reactive } from 'vue'

const jobStore = reactive({
  job: null,
  annotations: {},
  slotData: {},
  componentData: {},
  processingStates: {},
})

export const useJobStore = () => {
  const setJob = (job) => {
    jobStore.job = job
  }

  const getJob = () => {
    return jobStore.job
  }

  const setAnnotations = (jobId, annotations) => {
    jobStore.annotations[jobId] = annotations
  }

  const getAnnotations = (jobId) => {
    return jobStore.annotations[jobId] || null
  }

  const setSlotData = (jobId, data) => {
    jobStore.slotData[jobId] = data
  }

  const getSlotData = (jobId) => {
    return jobStore.slotData[jobId] || null
  }

  const setComponentData = (jobId, data) => {
    jobStore.componentData[jobId] = data
  }

  const getComponentData = (jobId) => {
    return jobStore.componentData[jobId] || null
  }

  const setProcessingState = (jobId, isProcessing) => {
    jobStore.processingStates[jobId] = isProcessing
  }

  const getProcessingState = (jobId) => {
    return jobStore.processingStates[jobId] || false
  }

  const clearJobData = (jobId) => {
    if (jobId) {
      delete jobStore.annotations[jobId]
      delete jobStore.slotData[jobId]
      delete jobStore.componentData[jobId]
      delete jobStore.processingStates[jobId]
    } else {
      jobStore.job = null
      jobStore.annotations = {}
      jobStore.slotData = {}
      jobStore.componentData = {}
      jobStore.processingStates = {}
    }
  }

  return {
    setJob,
    getJob,
    setAnnotations,
    getAnnotations,
    setSlotData,
    getSlotData,
    setComponentData,
    getComponentData,
    setProcessingState,
    getProcessingState,
    clearJobData,
  }
}

export const getStatusText = (status) => {
  const statusMap = {
    'uploaded': '已上传',
    'annotating': '标注中',
    'waiting_slot_review': '等待仓位审核',
    'processing_slot_yolo': '正在检测仓位...',
    'pending_slot_detection': '等待检测仓位',
    'waiting_component_review': '等待元件审核',
    'processing_component_yolo': '正在检测元件...',
    'processing_ocr': '正在OCR识别...',
    'processing_excel': '正在生成Excel...',
    'processing_export': '正在导出...',
    'completed': '已完成',
    'failed': '失败',
  }
  return statusMap[status] || status || '未知状态'
}

export const getStatusTagType = (status) => {
  const typeMap = {
    'uploaded': 'info',
    'annotating': 'warning',
    'waiting_slot_review': 'success',
    'processing_slot_yolo': 'info',
    'pending_slot_detection': 'danger',
    'waiting_component_review': 'success',
    'processing_component_yolo': 'info',
    'processing_ocr': 'info',
    'processing_excel': 'info',
    'processing_export': 'info',
    'completed': 'success',
    'failed': 'danger',
  }
  return typeMap[status] || 'info'
}
