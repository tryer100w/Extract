import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  timeout: 60000
})

// 任务管理
export const jobApi = {
  create: (formData) => api.post('/jobs', formData, {
    headers: { 'Content-Type': 'multipart/form-data' }
  }),

  list: (params) => api.get('/jobs', { params }),

  get: (jobId) => api.get(`/jobs/${jobId}`),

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
    api.get(`/jobs/${jobId}/pages/${pageIndex}/rois`),

  save: (jobId, pageIndex, rois) => 
    api.post(`/jobs/${jobId}/pages/${pageIndex}/rois`, { rois })
}

// 审核管理
export const reviewApi = {
  getSlotReview: (jobId) => api.get(`/jobs/${jobId}/slot-review`),
  
  saveSlotReview: (jobId, rois, decision = 'corrected') => 
    api.post(`/jobs/${jobId}/slot-review`, { rois, decision }),
  
  getResult: (jobId) => api.get(`/jobs/${jobId}/result`),
  
  getComponentReview: (jobId) => api.get(`/jobs/${jobId}/component-review`),
  
  saveComponentReview: (jobId, data) => api.post(`/jobs/${jobId}/component-review`, data),
  
  getSlotResult: (jobId) => api.get(`/jobs/${jobId}/slot-result`),
  
  getComponentResult: (jobId) => api.get(`/jobs/${jobId}/component-result`),
  
  detectSlot: (jobId, data) => api.post(`/jobs/${jobId}/detect-slot`, data, {
    timeout: 300000
  })
}

// Pipeline
export const pipelineApi = {
  run: (jobId) => api.post(`/jobs/${jobId}/process`),
  extractSlots: (jobId) => api.post(`/jobs/${jobId}/process`)
}

// 下载
export const downloadApi = {
  getExcel: (jobId) => `/api/jobs/${jobId}/artifacts/excel/result.xlsx`,
  getPdf: (jobId) => `/api/jobs/${jobId}/artifacts/input/source.pdf`
}

// 元件映射表管理
export const componentMappingApi = {
  list: (params) => api.get('/component-mapping', { params }),
  create: (data) => api.post('/component-mapping', data),
  update: (id, data) => api.put(`/component-mapping/${id}`, data),
  delete: (id) => api.delete(`/component-mapping/${id}`)
}

export default api
