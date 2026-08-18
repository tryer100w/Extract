import { defineStore } from 'pinia'

/**
 * 任务（Job）状态 Pinia store。
 * 维护当前任务、标注、仓位数据、元件数据与处理状态缓存。
 * 通过 defineStore 定义，支持跨组件共享响应式状态。
 */
export const useJobStore = defineStore('job', {
  state: () => ({
    job: null,
    annotations: {},
    slotData: {},
    componentData: {},
    processingStates: {},
  }),

  actions: {
    setJob(job) {
      this.job = job
    },
    getJob() {
      return this.job
    },
    setAnnotations(jobId, annotations) {
      this.annotations[jobId] = annotations
    },
    getAnnotations(jobId) {
      return this.annotations[jobId] || null
    },
    setSlotData(jobId, data) {
      this.slotData[jobId] = data
    },
    getSlotData(jobId) {
      return this.slotData[jobId] || null
    },
    setComponentData(jobId, data) {
      this.componentData[jobId] = data
    },
    getComponentData(jobId) {
      return this.componentData[jobId] || null
    },
    setProcessingState(jobId, isProcessing) {
      this.processingStates[jobId] = isProcessing
    },
    getProcessingState(jobId) {
      return this.processingStates[jobId] || false
    },
    /**
     * 清理任务缓存，避免缓存只增不减。
     * 传入 jobId 时仅清理该任务对应的缓存；
     * 不传时清空全部状态（保持现有调用兼容）。
     */
    clearJobData(jobId) {
      if (jobId) {
        delete this.annotations[jobId]
        delete this.slotData[jobId]
        delete this.componentData[jobId]
        delete this.processingStates[jobId]
      } else {
        this.job = null
        this.annotations = {}
        this.slotData = {}
        this.componentData = {}
        this.processingStates = {}
      }
    },
  },
})

export const getStatusText = (status) => {
  const statusMap = {
    'uploaded': '已上传',
    'annotating': '标注中',
    'waiting_slot_review': '等待仓位审核',
    'processing_slot_yolo': '正在检测仓位...',
    'pending_slot_detection': '等待检测仓位',
    'waiting_component_review': '等待元件审核',
    'processing_component_yolo': '正在检测元件...',
    'processing_excel': '正在生成Excel...',
    'processing_export': '正在导出...',
    'review_confirmed': '已确认审核，等待导出',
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
    'processing_excel': 'info',
    'processing_export': 'info',
    'review_confirmed': 'success',
    'completed': 'success',
    'failed': 'danger',
  }
  return typeMap[status] || 'info'
}
