import { ref, onUnmounted } from 'vue'

/**
 * Canvas 标注核心逻辑组合式函数。
 * 负责画布初始化、图片绘制（含旋转）、坐标变换、框选交互与标注渲染。
 * 从 AnnotateView.vue 抽取，供人工标注视图复用。
 *
 * @param {import('vue').Ref} canvasRef 画布 DOM 引用（模板 ref="canvasRef"）
 * @param {import('vue').Ref} annotationsRef 标注数组引用（组件持有，与 store/history 联动）
 * @param {import('vue').Ref} pageIndexRef 当前页码引用（新标注写入 page_index 字段）
 */
export function useCanvasAnnotation(canvasRef, annotationsRef, pageIndexRef) {
  const image = ref(null)
  const imageData = ref(null)
  const rotation = ref(3)
  const selectedAnnotation = ref(null)
  const popupPos = ref({ x: 0, y: 0 })

  let isDrawing = false
  let startX = 0
  let startY = 0
  let objectUrl = null

  const getContext = () => canvasRef.value?.getContext('2d') || null

  /** 将屏幕坐标转换为原图坐标（考虑旋转） */
  const screenToOriginal = (screenX, screenY) => {
    if (!image.value) return { x: screenX, y: screenY }
    const w = image.value.width
    const h = image.value.height
    const rot = rotation.value % 4
    if (rot === 0) {
      return { x: screenX, y: screenY }
    } else if (rot === 1) {
      return { x: screenY, y: h - screenX }
    } else if (rot === 2) {
      return { x: w - screenX, y: h - screenY }
    } else {
      return { x: w - screenY, y: screenX }
    }
  }

  /** 将原图坐标转换为屏幕坐标（考虑旋转） */
  const originalToScreen = (origX, origY) => {
    if (!image.value) return { x: origX, y: origY }
    const w = image.value.width
    const h = image.value.height
    const rot = rotation.value % 4
    if (rot === 0) {
      return { x: origX, y: origY }
    } else if (rot === 1) {
      return { x: h - origY, y: origX }
    } else if (rot === 2) {
      return { x: w - origX, y: h - origY }
    } else {
      return { x: origY, y: w - origX }
    }
  }

  /** 渲染全部标注（先恢复底图再逐个绘制） */
  const drawAllAnnotations = () => {
    const ctx = getContext()
    if (!ctx || !imageData.value) return

    ctx.putImageData(imageData.value, 0, 0)

    annotationsRef.value.forEach((ann, idx) => {
      const isSelected = selectedAnnotation.value === idx
      const screen0 = originalToScreen(ann.x0, ann.y0)
      const screen1 = originalToScreen(ann.x1, ann.y1)

      ctx.strokeStyle = isSelected ? '#f56c6c' : '#409eff'
      ctx.lineWidth = isSelected ? 3 : 2
      ctx.setLineDash(isSelected ? [5, 5] : [])
      ctx.strokeRect(
        Math.min(screen0.x, screen1.x),
        Math.min(screen0.y, screen1.y),
        Math.abs(screen1.x - screen0.x),
        Math.abs(screen1.y - screen0.y)
      )
      ctx.setLineDash([])

      ctx.fillStyle = isSelected ? '#f56c6c' : '#409eff'
      ctx.font = '14px sans-serif'
      ctx.fillText(`${idx + 1}. ${ann.label}`, Math.min(screen0.x, screen1.x) + 2, Math.min(screen0.y, screen1.y) + 16)
    })
  }

  /** 绘制旋转后的底图并叠加标注 */
  const drawRotatedImage = () => {
    const canvas = canvasRef.value
    const ctx = getContext()
    if (!canvas || !ctx || !image.value) return

    const angle = (rotation.value * 90 * Math.PI) / 180
    const w = image.value.width
    const h = image.value.height

    if (rotation.value % 2 === 1) {
      canvas.width = h
      canvas.height = w
    } else {
      canvas.width = w
      canvas.height = h
    }

    ctx.clearRect(0, 0, canvas.width, canvas.height)
    ctx.save()
    ctx.translate(canvas.width / 2, canvas.height / 2)
    ctx.rotate(angle)
    ctx.drawImage(image.value, -w / 2, -h / 2)
    ctx.restore()

    imageData.value = ctx.getImageData(0, 0, canvas.width, canvas.height)
    drawAllAnnotations()
  }

  /**
   * 从 Blob 加载预览图。
   * 自动管理 objectURL 生命周期：替换旧图时 revoke 旧 URL，避免内存泄漏。
   * @returns {Promise<HTMLImageElement>}
   */
  const loadImageFromBlob = (blob) => {
    return new Promise((resolve, reject) => {
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl)
      }
      objectUrl = URL.createObjectURL(blob)
      const img = new Image()
      img.onload = () => {
        image.value = img
        resolve(img)
      }
      img.onerror = (err) => {
        reject(err)
      }
      img.src = objectUrl
    })
  }

  const rotateLeft = () => {
    rotation.value = (rotation.value - 1 + 4) % 4
    drawRotatedImage()
  }

  const rotateRight = () => {
    rotation.value = (rotation.value + 1) % 4
    drawRotatedImage()
  }

  /** 处理画布点击：选中/取消选中标注 */
  const handleCanvasClick = (e) => {
    const canvas = canvasRef.value
    if (!canvas) return
    const rect = canvas.getBoundingClientRect()
    const screenX = e.clientX - rect.left
    const screenY = e.clientY - rect.top

    let clickedIndex = null
    for (let i = 0; i < annotationsRef.value.length; i++) {
      const ann = annotationsRef.value[i]
      const screen0 = originalToScreen(ann.x0, ann.y0)
      const screen1 = originalToScreen(ann.x1, ann.y1)
      if (
        screenX >= Math.min(screen0.x, screen1.x) &&
        screenX <= Math.max(screen0.x, screen1.x) &&
        screenY >= Math.min(screen0.y, screen1.y) &&
        screenY <= Math.max(screen0.y, screen1.y)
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
        popupPos.value = { x: screenX, y: screenY }
      }
      drawAllAnnotations()
    } else {
      selectedAnnotation.value = null
    }
  }

  /** 开始框选 */
  const startDraw = (e) => {
    isDrawing = true
    const rect = canvasRef.value.getBoundingClientRect()
    const screenX = e.clientX - rect.left
    const screenY = e.clientY - rect.top
    const orig = screenToOriginal(screenX, screenY)
    startX = orig.x
    startY = orig.y
  }

  /** 框选过程中绘制虚线框 */
  const drawing = (e) => {
    if (!isDrawing) return
    const canvas = canvasRef.value
    const ctx = getContext()
    if (!canvas || !ctx) return
    const rect = canvas.getBoundingClientRect()

    drawAllAnnotations()
    ctx.strokeStyle = '#409eff'
    ctx.lineWidth = 2
    ctx.setLineDash([5, 5])

    const screenX = e.clientX - rect.left
    const screenY = e.clientY - rect.top
    const orig = screenToOriginal(screenX, screenY)

    const screenStart = originalToScreen(startX, startY)
    const screenEnd = originalToScreen(orig.x, orig.y)

    ctx.strokeRect(
      Math.min(screenStart.x, screenEnd.x),
      Math.min(screenStart.y, screenEnd.y),
      Math.abs(screenEnd.x - screenStart.x),
      Math.abs(screenEnd.y - screenStart.y)
    )
    ctx.setLineDash([])
  }

  /**
   * 结束框选：若绘制区域有效则追加一条新标注并返回该标注，
   * 否则仅重绘并返回 null。
   * @returns {Object|null}
   */
  const endDraw = (e) => {
    if (!isDrawing) return null
    isDrawing = false

    const canvas = canvasRef.value
    const ctx = getContext()
    if (!canvas || !ctx || !image.value) {
      drawAllAnnotations()
      return null
    }
    const rect = canvas.getBoundingClientRect()

    const screenX = e.clientX - rect.left
    const screenY = e.clientY - rect.top
    const orig = screenToOriginal(screenX, screenY)

    const width = Math.abs(orig.x - startX)
    const height = Math.abs(orig.y - startY)

    if (width < 5 || height < 5) {
      drawAllAnnotations()
      return null
    }

    const newAnnotation = {
      page_index: pageIndexRef.value,
      roi_index: annotationsRef.value.length,
      label: 'Component',
      x0: Math.min(startX, orig.x),
      y0: Math.min(startY, orig.y),
      x1: Math.max(startX, orig.x),
      y1: Math.max(startY, orig.y),
      preview_w: image.value.width,
      preview_h: image.value.height,
      pdf_x0: Math.min(startX, orig.x),
      pdf_y0: Math.min(startY, orig.y),
      pdf_x1: Math.max(startX, orig.x),
      pdf_y1: Math.max(startY, orig.y),
    }
    annotationsRef.value.push(newAnnotation)
    drawAllAnnotations()
    return newAnnotation
  }

  /** 释放资源：撤销 objectURL、清空图片与底图引用（组件卸载或替换时调用） */
  const dispose = () => {
    if (objectUrl) {
      URL.revokeObjectURL(objectUrl)
      objectUrl = null
    }
    image.value = null
    imageData.value = null
    isDrawing = false
  }

  // 组件卸载时兜底清理 objectURL，防止内存泄漏
  onUnmounted(dispose)

  return {
    image,
    imageData,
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
  }
}
