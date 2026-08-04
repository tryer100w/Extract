/**
 * 统一解包后端响应。
 * 后端成功响应契约：{ code: 0, message: 'ok', data: <业务数据> }（后端 ok() 包装）。
 * axios 调用后 response.data 即包装壳，调用 unwrap 得到业务数据。
 * 对未使用 ok() 包装的接口（直接返回业务数据，如 ROI 相关接口）做兼容处理，
 * 保持调用方写法统一。
 */
export function unwrap(response) {
  const body = response?.data
  if (body && typeof body === 'object' && 'code' in body && body.code === 0) {
    return body.data
  }
  // 未包装或异常结构：原样返回，由调用方按具体结构处理
  return body
}
