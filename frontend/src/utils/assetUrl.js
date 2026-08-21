/**
 * 把后端返回的相对资源 URL 归一化为当前前端部署可访问的路径。
 *
 * 背景: 前端部署在 /extract/ 子路径下, API 通过 /extract-api/* 反代到后端 /api/*。
 * 后端 artifact URL 形如 "/api/jobs/.../artifacts/..."(见 app.services.roi.query / component.review)，
 * 浏览器用 new Image().src 或 <img :src> 直接加载时不会走 axios, 会请求
 * "/api/..." 而 nginx 并没有匹配该路径的 location, 因此图片 404。
 * 这里统一把前缀 /api/ 替换为 /extract-api/, 与 axios baseURL 保持一致。
 *
 * 用法:
 *   img.src = resolveAssetUrl(roi.image_url)
 *   <img :src="resolveAssetUrl(slot.slot_image_url)" />
 */
export function resolveAssetUrl(url) {
  if (!url) return ''
  // 已经是绝对 URL(http/https/blob/data)直接返回
  if (/^(https?:|blob:|data:)/i.test(url)) return url
  // 后端返回的 /api/* 资源路径 → 走前端的 /extract-api/* 转发
  if (url.startsWith('/api/')) return `/extract-api${url.slice(4)}`
  // 其他相对路径原样返回(例如 '/extract/...' 静态资源)
  return url
}
