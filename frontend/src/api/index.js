import axios from 'axios'
import { ElMessage } from 'element-plus'

const api = axios.create({
  baseURL: '/api',
  timeout: 60000
})

// 响应拦截器：统一处理错误码
api.interceptors.response.use(
  (response) => {
    // blob 响应（如图片）直接返回
    if (response.config.responseType === 'blob') {
      return response
    }
    return response
  },
  (error) => {
    if (axios.isCancel(error)) {
      // 请求被取消，静默处理
      return Promise.reject(error)
    }

    const status = error.response?.status
    const data = error.response?.data

    switch (status) {
      case 400:
        ElMessage.error(data?.message || '请求参数错误')
        break
      case 401:
        ElMessage.error('未授权访问')
        break
      case 403:
        ElMessage.error('无操作权限')
        break
      case 404:
        ElMessage.error(data?.message || '资源不存在')
        break
      case 500:
        ElMessage.error(data?.message || '服务器内部错误')
        break
      default:
        ElMessage.error(data?.message || `请求失败 (${status || '网络异常'})`)
    }
    return Promise.reject(error)
  }
)

// 进行中的 GET 请求缓存（防止重复请求）
const inflightRequests = new Map()

/**
 * 带防重复的 GET 请求。
 * 如果同一 URL 的请求正在进行中，则复用已有请求。
 */
function dedupedGet(url, config = {}) {
  const cacheKey = `${url}${JSON.stringify(config.params || {})}`
  if (inflightRequests.has(cacheKey)) {
    return inflightRequests.get(cacheKey)
  }
  const promise = api.get(url, config).finally(() => {
    inflightRequests.delete(cacheKey)
  })
  inflightRequests.set(cacheKey, promise)
  return promise
}

// 任务管理
export const jobApi = {
  create: (formData) => api.post('/jobs', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 120000 // 大文件上传超时
  }),

  list: (params) => dedupedGet('/jobs', { params }),

  get: (jobId) => dedupedGet(`/jobs/${jobId}`),

  process: (jobId) => api.post(`/jobs/${jobId}/process`)
}

// PDF预览
export const pdfApi = {
  getPreview: (jobId, pageIndex) =>
    api.get(`/jobs/${jobId}/pages/${pageIndex}/preview`, { responseType: 'blob' })
}

// ROI管理
export const roiApi = {
  list: (jobId, pageIndex) =>
    dedupedGet(`/jobs/${jobId}/pages/${pageIndex}/rois`),

  save: (jobId, pageIndex, rois) =>
    api.post(`/jobs/${jobId}/pages/${pageIndex}/rois`, { rois }),

  getRotation: (jobId) => dedupedGet(`/jobs/${jobId}/rotation`),

  saveRotation: (jobId, rotation) =>
    api.put(`/jobs/${jobId}/rotation`, { rotation })
}

// 审核管理
export const reviewApi = {
  getSlotReview: (jobId) => dedupedGet(`/jobs/${jobId}/slot-review`),

  saveSlotReview: (jobId, rois, decision = 'corrected') =>
    api.post(`/jobs/${jobId}/slot-review`, { rois, decision }),

  confirmSlotReview: (jobId) => api.post(`/jobs/${jobId}/slot-review/confirm`, {}),

  confirmSingleSlotReview: (jobId, slotId) =>
    api.post(`/jobs/${jobId}/slot-review/${encodeURIComponent(slotId)}/confirm`, {}),

  getComponentReview: (jobId) => dedupedGet(`/jobs/${jobId}/component-review`),

  saveComponentReview: (jobId, data, overwriteMapping = false, targetMappingKeys = null) =>
    api.post(`/jobs/${jobId}/component-review`, {
      ...data,
      overwrite_mapping: overwriteMapping,
      ...(overwriteMapping && Array.isArray(targetMappingKeys) && targetMappingKeys.length > 0
        ? { target_mapping_keys: targetMappingKeys }
        : {}),
    }),

  confirmComponentReview: (jobId) => api.post(`/jobs/${jobId}/component-review/confirm`, {}),

  detectSlot: (jobId, data) => api.post(`/jobs/${jobId}/detect-slot`, data, {
    timeout: 300000
  }),

  detectSlots: (jobId, data) => api.post(`/jobs/${jobId}/detect-slots`, data, {
    timeout: 600000  // 批量检测超时时间更长
  }),

  // MQ 异步化:按 task_id 查询检测任务状态(轮询使用)
  getDetectTask: (jobId, taskId) => dedupedGet(`/jobs/${jobId}/detect-tasks/${taskId}`),

  // MQ 异步化:取消检测任务
  cancelDetectTask: (jobId, taskId) => api.post(`/jobs/${jobId}/detect-tasks/${taskId}/cancel`, {}),

  // 审核状态(用于确认并导出前的未确认仓位检查)
  getReviewStatus: (jobId) => dedupedGet(`/jobs/${jobId}/review-status`),
}

// 下载
export const downloadApi = {
  getExcel: (jobId) => `/api/jobs/${jobId}/artifacts/excel/result.xlsx`,
  getPdf: (jobId) => `/api/jobs/${jobId}/artifacts/input/source.pdf`
}

// 元件映射表管理
export const componentMappingApi = {
  list: (params) => dedupedGet('/component-mapping', { params }),
  create: (data) => api.post('/component-mapping', data),
  update: (id, data) => api.put(`/component-mapping/${id}`, data),
  delete: (id) => api.delete(`/component-mapping/${id}`)
}

export default api
