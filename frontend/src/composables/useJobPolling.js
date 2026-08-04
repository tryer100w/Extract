import { ref, onUnmounted } from 'vue'

/**
 * 固定间隔轮询组合式函数。
 * 封装轮询定时器的启动/停止生命周期，组件卸载（onUnmounted）时自动清理定时器，
 * 防止内存泄漏。
 *
 * @param {Object} options
 * @param {Function} options.fetchFn 每次轮询执行的异步函数
 * @param {number} [options.intervalMs=3000] 轮询间隔（毫秒）
 * @param {boolean} [options.immediate=true] 是否在创建时立即开始轮询
 * @param {Function} [options.onSuccess] 轮询成功回调（收到 fetchFn 返回值）
 * @param {Function} [options.onError] 轮询失败回调
 * @returns {{ data: import('vue').Ref, loading: import('vue').Ref, error: import('vue').Ref, isPolling: import('vue').Ref, start: Function, stop: Function }}
 */
export function useJobPolling({
  fetchFn,
  intervalMs = 3000,
  immediate = true,
  onSuccess,
  onError,
}) {
  const data = ref(null)
  const loading = ref(false)
  const error = ref(null)
  const isPolling = ref(false)
  let timer = null

  /** 停止轮询并清理定时器 */
  const stop = () => {
    if (timer) {
      clearInterval(timer)
      timer = null
    }
    isPolling.value = false
  }

  /** 开始轮询（已开始时忽略） */
  const start = () => {
    if (timer) return
    isPolling.value = true
    timer = setInterval(async () => {
      // 上一次轮询未完成时跳过本次，避免并发请求
      if (loading.value) return
      loading.value = true
      try {
        const result = await fetchFn()
        data.value = result
        error.value = null
        if (onSuccess) onSuccess(result)
      } catch (err) {
        error.value = err
        if (onError) onError(err)
      } finally {
        loading.value = false
      }
    }, intervalMs)
  }

  if (immediate) {
    start()
  }

  // 组件卸载时清理定时器，防止内存泄漏
  onUnmounted(stop)

  return { data, loading, error, isPolling, start, stop }
}
