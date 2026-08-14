/**
 * 安全深拷贝工具。
 *
 * 背景:
 * - 直接用 JSON.parse(JSON.stringify(x)) 在大数据上会卡主线程(每次全量 JSON 序列化);
 *   structuredClone() 性能更好,但 Vue3 / Pinia 包装的对象是 Proxy,直接 structuredClone
 *   会抛 "DataCloneError: [object Object] could not be cloned"。
 * - 本工具先用 toRaw() 剥离 Vue/Pinia 的 Proxy 包装层,再调用 structuredClone;
 *   遇到循环引用 / Function / Symbol 时回退到 JSON 深拷贝,确保不抛错。
 */
import { toRaw } from 'vue'

export function deepClone(value) {
  if (value === null || value === undefined) return value
  // 原始类型直接返回
  if (typeof value !== 'object') return value

  try {
    // 先用 toRaw 把 Vue3 reactive / Pinia 包装的 Proxy 还原成普通对象,
    // 再用结构化克隆(性能远优于 JSON.parse(JSON.stringify(...)))
    return structuredClone(toRaw(value))
  } catch (err) {
    // structuredClone 不支持:Function / Symbol / DOM 节点 / 循环引用
    // 这种情况下回退 JSON 方案,保证不抛错阻塞 UI
    try {
      return JSON.parse(JSON.stringify(value))
    } catch (innerErr) {
      // 最后兜底返回原值,调用方决定怎么处理
      console.warn('deepClone fallback failed:', innerErr)
      return value
    }
  }
}