<template>
  <div class="component-review-view">
    <el-card v-if="job">
      <template #header>
        <div class="card-header">
          <h2>元件审核 - {{ job.source_pdf_name }}</h2>
          <div class="status-badge">
            <el-tag :type="getCurrentStatusTagType()" size="small">{{ getCurrentStatusText() }}</el-tag>
          </div>
        </div>
      </template>

      <el-alert
        v-if="isProcessing"
        type="info"
        :closable="false"
        :title="processingTitle"
        :description="processingDesc"
        show-icon />

      <el-result
        v-if="!componentData.rois || componentData.rois.length === 0"
        icon="loading"
        title="正在加载仓位信息...">
        <template #extra>
          <el-button @click="goBack">返回仓位审核</el-button>
        </template>
      </el-result>

      <div v-for="(roi, roiIndex) in componentData.rois" :key="roi.roi_id" class="details-section">
        <div class="roi-header">
          <h3>ROI区域 {{ roi.roi_index }}</h3>
        </div>
        <div v-for="(slot, slotIndex) in roi.slots" :key="slot.slot_id" class="slot-detail">
          <div class="slot-header">
            <el-checkbox 
              v-model="selectedSlots[`${roi.roi_index}-${slot.slot_index}`]" 
              class="slot-checkbox"
              @change="onSlotSelectionChange">
            </el-checkbox>
            <span class="slot-title">仓位 #{{ slot.slot_index }}</span>
            <div class="slot-actions">
              <span class="slot-count">{{ getSlotComponents(slot).length }} 个元件</span>
              <el-button
                :type="isSlotReviewed(slot) ? 'success' : 'info'"
                size="small"
                :icon="isSlotReviewed(slot) ? 'Check' : 'CircleCheck'"
                :disabled="isSlotReviewed(slot) || confirmingSlots[slot.slot_id]"
                :loading="confirmingSlots[slot.slot_id]"
                @click="confirmSingleSlot(roi.roi_index, slot.slot_index, slot.slot_id)">
                {{ isSlotReviewed(slot) ? '已确认元件审核' : '确认元件审核' }}
              </el-button>
              <el-button type="primary" size="small" icon="Plus" @click="addComponent(roiIndex, slotIndex)">添加元件</el-button>
              <el-button type="success" size="small" icon="Search" @click="detectSlot(roi.roi_index, slot.slot_index)" :loading="detectingSlots[`${roi.roi_index}-${slot.slot_index}`]">检测元件</el-button>
            </div>
          </div>

          <div class="slot-content">
            <div v-if="slot.slot_image_url" class="slot-image-container">
              <div class="slot-image-wrapper">
                <img
                  :src="resolveAssetUrl(slot.slot_image_url)"
                  class="slot-image"
                  :style="{
                    ...slotImageStyles[`${roiIndex}-${slotIndex}`],
                    '--rotation-deg': rotation * 90 + 'deg',
                  }"
                  @load="onSlotImageLoad($event, roiIndex, slotIndex)" />
              </div>
            </div>

            <el-table v-if="slot.components && slot.components.length > 0" :data="getSlotComponents(slot)" border style="width: 100%" max-height="300" :virtual="true">
              <el-table-column prop="line1" label="line1" min-width="120" />
              <el-table-column prop="line2" label="line2" min-width="120" />
              <el-table-column prop="line3" label="line3" min-width="120" />
              <el-table-column prop="line4" label="line4" min-width="120" />
              <el-table-column prop="top_left_corner" label="仓号" width="80" />
              <el-table-column prop="top_right_corner" label="线路名" width="80" />
              <el-table-column prop="style" label="风格" width="110" />
              <el-table-column prop="review_reason" label="审核备注" min-width="200" />
              <el-table-column label="操作" width="150" fixed="right">
                <template #default="scope">
                  <div class="action-buttons">
                    <el-button size="small" @click="editComponent(roiIndex, slotIndex, scope.row._origIdx)">编辑</el-button>
                    <el-button size="small" type="danger" @click="deleteComponent(roiIndex, slotIndex, scope.row._origIdx)">删除</el-button>
                  </div>
                </template>
              </el-table-column>
            </el-table>
            <div v-else class="empty-slot">
              <el-empty description="该仓位未识别到元件" />
              <el-button type="primary" size="small" style="margin-top: 16px" @click="addComponent(roiIndex, slotIndex)">添加元件</el-button>
              <el-button type="success" size="small" style="margin-top: 16px; margin-left: 8px" @click="detectSlot(roi.roi_index, slot.slot_index)" :loading="detectingSlots[`${roi.roi_index}-${slot.slot_index}`]">检测元件</el-button>
            </div>
          </div>
        </div>
      </div>

      <div class="actions">
        <el-button type="primary" @click="goBack">返回仓位审核</el-button>
        <el-tag
          :type="totalSlotCount > 0 && reviewedSlotCount === totalSlotCount ? 'success' : 'warning'"
          size="default"
          effect="plain"
          class="review-progress-tag">
          元件审核确认: {{ reviewedSlotCount }} / {{ totalSlotCount }}
        </el-tag>
        <el-button
          type="primary"
          @click="batchDetectAll"
          :disabled="isBatchDetecting"
          :loading="isBatchDetecting">
          {{ isBatchDetecting ? `批量检测中 ${batchDetectProgress.done}/${batchDetectProgress.total}` : `批量检测所有仓位` }}
        </el-button>
        <div class="selection-actions">
          <el-checkbox v-model="isAllSelected" @change="toggleSelectAll">全选</el-checkbox>
          <el-button @click="clearSelection">清空选择</el-button>
          <span class="selected-count">已选 {{ selectedCount }} 个仓位</span>
        </div>
        <el-button
          type="warning"
          @click="batchDetectSelected"
          :disabled="isBatchDetecting || selectedCount === 0"
          :loading="isBatchDetecting">
          {{ isBatchDetecting ? `批量检测中 ${batchDetectProgress.done}/${batchDetectProgress.total}` : `批量检测选中仓位 (${selectedCount})` }}
        </el-button>
        <el-button type="info" @click="confirmReviewFinished" :disabled="isProcessing" :loading="confirmingReview">
          {{ confirmingReview ? '确认中...' : (componentReviewed ? '已确认元件审核完成' : '一键确认元件审核') }}
        </el-button>
        <el-button
          type="success"
          @click="confirmAndExport"
          :disabled="isProcessing || !isReadyToExport">
          确认并导出
        </el-button>
      </div>
    </el-card>

    <el-dialog :title="editingCompIndex >= 0 ? '编辑元件信息' : '添加元件'" v-model="showEditForm" width="700px" draggable>
      <div v-if="showMappingSelector">
        <div class="mapping-search">
          <el-input 
            v-model="mappingSearchKeyword" 
            placeholder="搜索元件映射项..." 
            @input="loadMappingItems"
            style="margin-bottom: 16px" />
        </div>
        <el-table :data="mappingItems" border style="width: 100%" max-height="400" :virtual="true">
          <el-table-column prop="text_info" label="元件名称" min-width="150" />
          <el-table-column prop="feature" label="特征" min-width="120" />
          <el-table-column prop="line1" label="line1" min-width="100" />
          <el-table-column prop="line2" label="line2" min-width="100" />
          <el-table-column label="操作" width="80">
            <template #default="scope">
              <el-button size="small" type="primary" @click="selectMappingItem(scope.row)">选择</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="mappingItems.length === 0" class="empty-mapping">
          <el-empty description="暂无映射项" />
        </div>
      </div>
      
      <el-form v-else :model="editComponentForm" label-width="100px">
        <el-button size="small" type="info" @click="backToMappingSelector" style="margin-bottom: 12px">← 返回选择映射项</el-button>
        <el-form-item label="line1 (工牌第一行)">
          <el-input v-model="editComponentForm.line1" placeholder="工牌第一行文字" />
        </el-form-item>
        <el-form-item label="line2 (工牌第二行)">
          <el-input v-model="editComponentForm.line2" placeholder="工牌第二行文字" />
        </el-form-item>
        <el-form-item label="line3 (工牌第三行)">
          <el-input v-model="editComponentForm.line3" placeholder="工牌第三行文字" />
        </el-form-item>
        <el-form-item label="line4 (工牌第四行)">
          <el-input v-model="editComponentForm.line4" placeholder="工牌第四行文字" />
        </el-form-item>
        <el-form-item label="仓号">
          <el-input v-model="editComponentForm.top_left_corner" placeholder="如 #1H" />
        </el-form-item>
        <el-form-item label="线路名">
          <el-input v-model="editComponentForm.top_right_corner" placeholder="线路名" />
        </el-form-item>
        <el-form-item label="风格">
          <el-select v-model="editComponentForm.style" placeholder="请选择风格" clearable>
            <el-option label="白底红字" value="白底红字" />
            <el-option label="白底黑字" value="白底黑字" />
            <el-option label="红底白字" value="红底白字" />
            <el-option label="黑底白字" value="黑底白字" />
          </el-select>
        </el-form-item>
        <el-form-item label="审核备注">
          <el-input v-model="editComponentForm.review_reason" type="textarea" rows="3" />
        </el-form-item>
        <el-form-item label="覆盖映射表">
          <el-checkbox v-model="editComponentForm.overwrite_mapping">
            保存时把以上 line1-line4 覆盖到元件映射表中对应项（默认不覆盖）
          </el-checkbox>
        </el-form-item>
      </el-form>
      
      <template #footer>
        <el-button @click="showEditForm = false">取消</el-button>
        <el-button type="primary" @click="saveComponentEdit" :disabled="showMappingSelector">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog
      title="存在未确认元件审核的仓位"
      v-model="showUnreviewedWarning"
      width="480px"
      :close-on-click-modal="false">
      <div class="unreviewed-warning">
        <p>当前任务共有 <b>{{ totalSlotCount }}</b> 个仓位，<b style="color: #f56c6c">{{ totalSlotCount - reviewedSlotCount }}</b> 个仓位还未点击过“确认元件审核”。</p>
        <p style="color: #e6a23c">必须所有仓位都确认元件审核后，任务状态才会推进为 review_confirmed，才能点击“确认并导出”。</p>
        <p style="color: #909399; font-size: 12px">可以逐个仓位点击右侧的“确认元件审核”按钮，或点击页面底部的“一键确认元件审核”。</p>
      </div>
      <template #footer>
        <el-button type="primary" @click="cancelExportWithUnreviewed">返回继续确认</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, nextTick, reactive, triggerRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { jobApi, reviewApi, componentMappingApi, roiApi } from '@/api'
import { useJobStore, getStatusText, getStatusTagType } from '@/store/jobStore'
import { useJobPolling } from '@/composables/useJobPolling'
import { deepClone } from '@/utils/clone'
import { resolveAssetUrl } from '@/utils/assetUrl'

const route = useRoute()
const router = useRouter()
const jobId = route.params.jobId

const { setJob, getJob, setComponentData, getComponentData, setProcessingState, getProcessingState } = useJobStore()

const job = ref(null)
const componentData = ref({ rois: [] })
const isProcessing = ref(true)

// 批量检测每批的仓位数量
const BATCH_SIZE = 8

const autoDetectTriggered = ref(false)

const detectingSlots = reactive({})
const isBatchDetecting = ref(false)
// 批量检测进度: 已完成 / 该任务仓位总数
const batchDetectProgress = reactive({ done: 0, total: 0 })

/** 计算该任务当前已检测完成的仓位数(以本地 componentData.components 非空为准)。 */
const countDetectedSlots = () => {
  let n = 0
  for (const roi of componentData.value.rois || []) {
    for (const slot of roi.slots || []) {
      if (slot.components && slot.components.length > 0) n += 1
    }
  }
  return n
}

/** 计算该任务的仓位总数(按 ROI 内 slot 数累加)。 */
const countTotalSlots = () => {
  let n = 0
  for (const roi of componentData.value.rois || []) {
    n += (roi.slots || []).length
  }
  return n
}

// 仓位选择状态
const selectedSlots = reactive({})
const isAllSelected = ref(false)

const getAllSlotKeys = () => {
  const keys = []
  for (const roi of componentData.value.rois) {
    for (const slot of roi.slots) {
      keys.push(`${roi.roi_index}-${slot.slot_index}`)
    }
  }
  return keys
}

const selectedCount = computed(() => {
  return getAllSlotKeys().filter(key => selectedSlots[key]).length
})

const toggleSelectAll = (val) => {
  const keys = getAllSlotKeys()
  keys.forEach(key => {
    selectedSlots[key] = val
  })
}

const clearSelection = () => {
  Object.keys(selectedSlots).forEach(key => {
    selectedSlots[key] = false
  })
  isAllSelected.value = false
}

const onSlotSelectionChange = () => {
  const keys = getAllSlotKeys()
  const selectedKeys = keys.filter(key => selectedSlots[key])
  isAllSelected.value = selectedKeys.length === keys.length && keys.length > 0
}

const showEditForm = ref(false)
const editComponentForm = reactive({
  line1: '',
  line2: '',
  line3: '',
  line4: '',
  top_left_corner: '',
  top_right_corner: '',
  style: '',
  review_reason: '',
  overwrite_mapping: false,
})

// 审核确认相关
const componentReviewed = ref(false)
const confirmingReview = ref(false)
const showUnreviewedWarning = ref(false)
const unreviewedInfo = reactive({
  total_slot_count: 0,
  unreviewed_count: 0,
})
const pendingExportPayload = ref(null)
const currentJobStatus = ref('')

// 单仓位 reviewed 状态: slot_id -> bool;同时记录正在 confirm 的 slot_id 防止重复点击
const slotReviewedMap = reactive({})
const confirmingSlots = reactive({})

const editingRoiIndex = ref(-1)
const editingSlotIndex = ref(-1)
const editingCompIndex = ref(-1)

const mappingItems = ref([])
const mappingSearchKeyword = ref('')
const selectedMappingId = ref(null)
const showMappingSelector = ref(true)

const MIN_SCALE = 0.1
const MAX_SCALE = 3

// 页面旋转角度（0-3，表示 0/90/180/270 度）：与标注页共用同一份（存 Redis），保持一致的显示方向
const rotation = ref(3)

const slotImageStyles = reactive({})

const onSlotImageLoad = (event, roiIndex, slotIndex) => {
  const img = event.target
  const containerWidth = 200
  const containerHeight = 200

  const scale = Math.min(containerWidth / img.naturalWidth, containerHeight / img.naturalHeight, 1)

  slotImageStyles[`${roiIndex}-${slotIndex}`] = {
    width: `${img.naturalWidth * scale}px`,
    height: `${img.naturalHeight * scale}px`,
    // 旋转角度由父容器 .slot-image-wrapper 的 --rotation-deg CSS 变量驱动，
    // 这样 rotation 在 loadRotation 完成后再变化也能自动同步，无需重算此对象。
  }
}

/** 从后端加载标注页保存的旋转角度，用于仓位图显示 */
const loadRotation = async () => {
  try {
    const response = await roiApi.getRotation(jobId)
    rotation.value = Number(response.data.data?.rotation ?? 3) % 4
  } catch (error) {
    console.error('加载旋转角度失败', error)
  }
}

const canConfirm = computed(() => {
  return !isProcessing.value && componentData.value.rois.length > 0
})

/**
 * 真正渲染在页面上的仓位总数和已确认数,直接从 componentData.rois[].slots[] 实时计算,
 * 不依赖 DB 中 slot_detections.corrected 行数(避免 slot_count=0 显示 1/0 这种边界)。
 */
const totalSlotCount = computed(() => {
  let n = 0
  for (const roi of componentData.value?.rois || []) {
    n += (roi?.slots || []).length
  }
  return n
})

const reviewedSlotCount = computed(() => {
  let n = 0
  for (const roi of componentData.value?.rois || []) {
    for (const slot of roi?.slots || []) {
      if (slot?.slot_id && slotReviewedMap[slot.slot_id]) n += 1
    }
  }
  return n
})

/**
 * "确认并导出"按钮可用条件:
 *  - 所有页面渲染的仓位都已 reviewed=true
 *  满足即可点。后端会在 confirmAndExport 流程里:
 *    1) save_component_review 同步编辑, 若所有 slot reviewed → 推到 completed
 *    2) confirmComponentReview 把所有 slot 标记 reviewed 并推到 completed (终态)
 *  这两步步后端会自动跑, 前端不需要等用户先点过"一键确认"。
 */
const isReadyToExport = computed(() => {
  if (totalSlotCount.value <= 0) return false
  if (reviewedSlotCount.value !== totalSlotCount.value) return false
  return true
})

const processingTitle = computed(() => {
  if (job.value?.status === 'processing_component_yolo') return '正在检测元件...'
  if (job.value?.status === 'processing_excel') return '正在生成Excel...'
  return '正在处理...'
})

const processingDesc = computed(() => {
  if (job.value?.status === 'processing_component_yolo') return '正在调用大语言模型检测每个仓位中的元件，请稍候...'
  if (job.value?.status === 'processing_excel') return '正在生成最终Excel报告，请稍候...'
  return '处理结果将实时更新，请稍候...'
})

const getSlotComponents = (slot) => {
  return (slot.components || []).reduce((result, comp, origIdx) => {
    const reviewReason = comp.review_reason || ''
    // 过滤掉未匹配到映射表（兼容"未匹配到"和"未在元件映射表中找到匹配"两种写法）
    // 和明确标注为非元件标识的元件
    if (reviewReason.includes('未匹配到')) return result
    if (reviewReason.includes('未在元件映射表中找到匹配')) return result
    if (reviewReason.includes('非元件标识')) return result
    result.push({
      // 后端会用 comp.id(对应 component_detections 表主键)反查 Redis 中的
      // component_detections.id → component_mappings.id 映射,实现
      // "覆盖元件映射表"按 DB 主键精确锁定唯一 mapping 行,不需要文本兜底。
      id: comp.id,
      // detection_id(字符串)供前端/排查/Excel 使用,本次需求不直接走它,
      // 但保留方便调试与服务端其他流程。
      detection_id: comp.detection_id || '',
      matched_mapping_key: comp.matched_mapping_key || '',
      // 检测阶段匹配到的 component_mappings.id; 保存时原样回传,
      // 后端会以 (component_detections.id, mapping_id) 一对直接写 Redis, 不做文本反查。
      mapping_id: comp.mapping_id,
      specification: comp.specification || '',
      line1: comp.line1 || '',
      line2: comp.line2 || '',
      line3: comp.line3 || '',
      line4: comp.line4 || '',
      top_left_corner: comp.top_left_corner || '',
      top_right_corner: comp.top_right_corner || '',
      style: comp.style || '',
      review_reason: comp.review_reason || '',
      _origIdx: origIdx,
    })
    return result
  }, [])
}

const getCurrentStatusTagType = () => {
  if (isProcessing.value) return 'info'
  return getStatusTagType(job.value?.status)
}

const getCurrentStatusText = () => {
  if (isProcessing.value) {
    if (job.value?.status === 'processing_component_yolo') return '正在检测元件...'
    if (job.value?.status === 'processing_excel') return '正在生成Excel...'
    return '正在处理...'
  }
  return getStatusText(job.value?.status)
}



const addComponent = (roiIndex, slotIndex) => {
  editingRoiIndex.value = roiIndex
  editingSlotIndex.value = slotIndex
  editingCompIndex.value = -1

  editComponentForm.line1 = ''
  editComponentForm.line2 = ''
  editComponentForm.line3 = ''
  editComponentForm.line4 = ''
  editComponentForm.top_left_corner = ''
  editComponentForm.top_right_corner = ''
  editComponentForm.style = ''
  editComponentForm.review_reason = ''
  editComponentForm.overwrite_mapping = false

  selectedMappingId.value = null
  showMappingSelector.value = true
  mappingSearchKeyword.value = ''

  loadMappingItems()
  showEditForm.value = true
}

const editComponent = (roiIndex, slotIndex, compIndex) => {
  const roi = componentData.value.rois[roiIndex]
  const slot = roi.slots[slotIndex]
  const comp = slot.components[compIndex]

  editingRoiIndex.value = roiIndex
  editingSlotIndex.value = slotIndex
  editingCompIndex.value = compIndex

  editComponentForm.line1 = comp.line1 || ''
  editComponentForm.line2 = comp.line2 || ''
  editComponentForm.line3 = comp.line3 || ''
  editComponentForm.line4 = comp.line4 || ''
  editComponentForm.top_left_corner = comp.top_left_corner || ''
  editComponentForm.top_right_corner = comp.top_right_corner || ''
  editComponentForm.style = comp.style || ''
  editComponentForm.review_reason = comp.review_reason || ''

  showMappingSelector.value = false
  showEditForm.value = true
}

const selectMappingItem = (item) => {
  selectedMappingId.value = item.id
  editComponentForm.line1 = item.line1 || ''
  editComponentForm.line2 = item.line2 || ''
  editComponentForm.line3 = item.line3 || ''
  editComponentForm.line4 = item.line4 || ''
  showMappingSelector.value = false
}

const backToMappingSelector = () => {
  showMappingSelector.value = true
  selectedMappingId.value = null
}

const deleteComponent = async (roiIndex, slotIndex, compIndex) => {
  componentData.value.rois[roiIndex].slots[slotIndex].components.splice(compIndex, 1)
  setComponentData(jobId, deepClone(componentData.value))
  
  try {
    await reviewApi.saveComponentReview(jobId, { rois: componentData.value.rois })
    ElMessage.success('元件已删除')
  } catch (error) {
    console.error('删除元件失败:', error)
    ElMessage.error('删除元件失败')
  }
}

const saveComponentEdit = async () => {
  const roi = componentData.value.rois[editingRoiIndex.value]
  const slot = roi.slots[editingSlotIndex.value]

  const overwriteMapping = !!editComponentForm.overwrite_mapping

  // 计算本次编辑 component 的 target_key(与后端 _overwrite_component_mapping 规则一致):
  //   matched_mapping_key > id_text > specification,任一非空即作为覆盖目标
  // 注意:同时记录"原 comp.target_key",因为用户可能清空后端某字段(避免误把
  // 编辑前的 mapping_key 也加进 target_mapping_keys,导致覆盖其它 mapping)
  let editedTargetKey = ''
  let prevComp = null
  if (editingCompIndex.value >= 0) {
    prevComp = slot.components[editingCompIndex.value]
    // 解析候选 target_key:matched_mapping_key(后端精确匹配)> review_reason 兜底 > id_text > spec
    const candidates = [
      String(prevComp?.matched_mapping_key || '').trim(),
      // review_reason 里"匹配：xxx"渲染用的是后端 LLM/匹配阶段写入的 id_text 字段,
      // 该字段在映射表中通常匹配 (例如 BBC)。这是兜底手段。
      (String(prevComp?.review_reason || '').match(/匹配[：:]\s*([^）)\s]+)/) || [])[1] || '',
      String(prevComp?.id_text || '').trim(),
      String(prevComp?.specification || '').trim(),
    ]
    editedTargetKey = candidates.find((k) => k) || ''
    const comp = prevComp
    // 仅当用户确实修改了至少一个被覆盖目标字段(line1-4)时才标记 __edited__,
    // 否则后端会判定"应覆盖"但值未变,产生"updated=1 但 DB 未变"的误导。
    // (style / top_left_corner 等不影响 mapping 表覆盖,不参与此判断。)
    const prevLines = [
      String(comp.line1 || ''),
      String(comp.line2 || ''),
      String(comp.line3 || ''),
      String(comp.line4 || ''),
    ]
    const nextLines = [
      String(editComponentForm.line1 || ''),
      String(editComponentForm.line2 || ''),
      String(editComponentForm.line3 || ''),
      String(editComponentForm.line4 || ''),
    ]
    const linesChanged = prevLines.some((v, i) => v !== nextLines[i])
    comp.line1 = editComponentForm.line1
    comp.line2 = editComponentForm.line2
    comp.line3 = editComponentForm.line3
    comp.line4 = editComponentForm.line4
    comp.top_left_corner = editComponentForm.top_left_corner
    comp.top_right_corner = editComponentForm.top_right_corner
    comp.style = editComponentForm.style
    comp.review_reason = editComponentForm.review_reason
    // 已编辑的 comp 在下次保存时必须把 component_detections.id(DB 主键)
    // 发给后端, 才能走 Redis 精确路径覆盖 component_mappings。
    // 同样的, 透传 detection_id / matched_mapping_key 以便服务端其他逻辑。
    // 仅在确实改了 line1-4 时才标记 __edited__,否则保留旧值(避免误标)
    if (linesChanged) {
      comp.__edited__ = true
    }
  } else {
    const newComp = {
      // 新增元件没有 DB 主键,后端 _overwrite_component_mapping 会因 id 缺失跳过该 comp
      id: undefined,
      detection_id: '',
      matched_mapping_key: '',
      line1: editComponentForm.line1,
      line2: editComponentForm.line2,
      line3: editComponentForm.line3,
      line4: editComponentForm.line4,
      top_left_corner: editComponentForm.top_left_corner,
      top_right_corner: editComponentForm.top_right_corner,
      style: editComponentForm.style,
      review_reason: editComponentForm.review_reason,
      bbox_px: [0, 0, 0, 0],
      score: 1.0,
      ocr_text: '',
      __edited__: true,
    }
    slot.components.push(newComp)
  }

  setComponentData(jobId, deepClone(componentData.value))

  try {
    // 只有用户勾选了"覆盖映射表" + 解析到 target_key 时,才向后端传白名单,
    // 后端仅对该 key 做覆盖,不会误覆盖其它 component 的 mapping。
    // 兜底:解析不到 key 时回退到"只覆盖当前编辑 component",避免仍走全量覆盖。
    let targetKeys = null
    if (overwriteMapping) {
      if (editedTargetKey) {
        targetKeys = [editedTargetKey]
      } else {
        // 没解析到 matched_mapping_key/id_text/spec,标记本次编辑 component 的
        // (roi_index, slot_index, comp_index) 三元组,后端根据它定位单条 comp。
        targetKeys = [`__comp__:${editingRoiIndex.value}:${editingSlotIndex.value}:${editingCompIndex.value}`]
      }
    }
    const result = await reviewApi.saveComponentReview(
      jobId,
      { rois: componentData.value.rois },
      overwriteMapping,
      targetKeys
    )
    if (overwriteMapping) {
      const updatedCount = result?.data?.data?.overwritten_mapping_count ?? -1
      if (updatedCount > 0) {
        ElMessage.success(`元件信息已保存，并已覆盖映射表 ${updatedCount} 条`)
      } else {
        ElMessage.success('元件信息已保存（未匹配到可覆盖的映射项）')
      }
    } else {
      ElMessage.success('元件信息已保存')
    }
  } catch (error) {
    console.error('保存元件信息失败:', error)
    ElMessage.error('保存元件信息失败')
  }

  showEditForm.value = false
}

// MQ 异步路径:轮询单个 task_id 直到 succeeded/failed
const pollDetectTask = async (taskId, { timeoutMs = 5 * 60 * 1000, intervalMs = 1800 } = {}) => {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, intervalMs))
    try {
      const resp = await reviewApi.getDetectTask(jobId, taskId)
      const data = resp?.data?.data
      if (!data) continue
      if (data.status === 'succeeded' || data.status === 'failed' || data.status === 'cancelled') {
        return data
      }
    } catch (err) {
      console.warn('[pollDetectTask] poll failed:', err)
    }
  }
  return { status: 'timeout', task_id: taskId }
}

const detectSlot = async (roiIndex, slotIndex) => {
  const key = `${roiIndex}-${slotIndex}`
  if (detectingSlots[key]) return

  detectingSlots[key] = true

  try {
    const response = await reviewApi.detectSlot(jobId, {
      roi_index: roiIndex,
      slot_index: slotIndex,
    })

    const payload = response.data.data || {}

    // MQ 路径:后端返回 {mode: 'queued', task_id}
    if (payload.mode === 'queued' && payload.task_id) {
      const final = await pollDetectTask(payload.task_id)
      if (final.status !== 'succeeded') {
        ElMessage.error(`检测失败：${final.error_message || final.status}`)
        return
      }
      // 拉取最新 component-review
      await loadComponentData(true)
      ElMessage.success(`成功检测到 ${final.detection_count ?? 0} 个元件`)
      return
    }

    // 同步路径(向下兼容)
    if (payload.error) {
      ElMessage.error(`检测失败：${payload.error}`)
      return
    }

    const components = payload.components || []
    if (components.length === 0) {
      ElMessage.info('未检测到元件')
      return
    }

    // 通过 roi_index/slot_index 查找正确的数组索引
    const roiIdx = componentData.value.rois.findIndex(r => r.roi_index === roiIndex)
    if (roiIdx < 0) {
      ElMessage.error('未找到对应的ROI区域')
      return
    }
    const slotIdx = componentData.value.rois[roiIdx].slots.findIndex(s => s.slot_index === slotIndex)
    if (slotIdx < 0) {
      ElMessage.error('未找到对应的仓位')
      return
    }

    componentData.value.rois[roiIdx].slots[slotIdx].components = components
    triggerRef(componentData)

    // 保存检测结果到后端
    try {
      await reviewApi.saveComponentReview(jobId, { rois: componentData.value.rois })
    } catch (saveErr) {
      console.error('[detectSlot] 保存失败:', saveErr)
    }
    // 同步缓存，避免再次进入页面时命中空缓存而重复触发自动检测
    setComponentData(jobId, deepClone(componentData.value))

    ElMessage.success(`成功检测到 ${components.length} 个元件`)
  } catch (error) {
    if (error?.response) {
      console.error(`检测元件失败: HTTP ${error.response.status}`, error.response.data)
    }
    ElMessage.error(`检测元件失败: ${error?.message || '未知错误'}`)
  } finally {
    detectingSlots[key] = false
  }
}

// 检查是否已有任何仓位存在元件数据
const hasAnyComponentData = () => {
  for (const roi of componentData.value.rois) {
    for (const slot of roi.slots) {
      if (slot.components && slot.components.length > 0) {
        return true
      }
    }
  }
  return false
}

const batchDetectAll = async () => {
  if (isBatchDetecting.value) return

  // 收集所有需要检测的仓位
  const slotsToDetect = []
  for (const roi of componentData.value.rois) {
    for (const slot of roi.slots) {
      if (!slot.components || slot.components.length === 0) {
        slotsToDetect.push({
          roi_index: roi.roi_index,
          slot_index: slot.slot_index,
        })
      }
    }
  }

  if (slotsToDetect.length === 0) {
    ElMessage.info('所有仓位都已检测完毕')
    return
  }

  await batchDetectRequest(slotsToDetect, '所有仓位')
}

const batchDetectSelected = async () => {
  if (isBatchDetecting.value) return
  
  const slotsToDetect = []
  const allKeys = getAllSlotKeys()
  for (const key of allKeys) {
    if (selectedSlots[key]) {
      const [roiIndex, slotIndex] = key.split('-').map(Number)
      slotsToDetect.push({
        roi_index: roiIndex,
        slot_index: slotIndex,
      })
    }
  }
  
  if (slotsToDetect.length === 0) {
    ElMessage.info('请先选择要检测的仓位')
    return
  }
  
  await batchDetectRequest(slotsToDetect, '选中仓位')
}

// 分批检测，每批完成后立即更新UI
const batchDetectRequest = async (slotsToDetect, label) => {
  try {
    isBatchDetecting.value = true
    // 总数按任务实际仓位总数展示, 起始已完成按当前已检测数(避免重复检测时进度倒退)
    batchDetectProgress.total = countTotalSlots()
    batchDetectProgress.done = countDetectedSlots()

    const batchSize = BATCH_SIZE
    const totalBatches = Math.ceil(slotsToDetect.length / batchSize)
    let processedCount = 0
    let mqModeActive = false
    let mqTasks = []

    for (let batchIdx = 0; batchIdx < totalBatches; batchIdx++) {
      const start = batchIdx * batchSize
      const end = Math.min(start + batchSize, slotsToDetect.length)
      const batch = slotsToDetect.slice(start, end)

      const response = await reviewApi.detectSlots(jobId, {
        slots: batch,
        batch_size: batch.length,
      })

      const payload = response.data.data || {}

      // MQ 路径:后端返回 {mode: 'queued', tasks: [...]}
      if (payload.mode === 'queued' && Array.isArray(payload.tasks)) {
        mqModeActive = true
        mqTasks.push(...payload.tasks)
        processedCount += payload.tasks.length
        batchDetectProgress.done = processedCount
        batchDetectProgress.total = countTotalSlots()
        continue
      }

      if (payload.error) {
        ElMessage.error(`第 ${batchIdx + 1} 批检测失败：${payload.error}`)
        continue
      }

      const results = payload.results || []

      // 立即更新UI - 检测完一个批次就显示一个批次
      for (const result of results) {
        if (result.error) {
          console.error(`仓位 ${result.roi_index}-${result.slot_index} 检测失败:`, result.error)
          continue
        }

        const components = result.components || []

        const roiIdx = componentData.value.rois.findIndex(r => r.roi_index === result.roi_index)

        if (roiIdx >= 0) {
          const slotIdx = componentData.value.rois[roiIdx].slots.findIndex(s => s.slot_index === result.slot_index)

          if (slotIdx >= 0) {
            componentData.value.rois[roiIdx].slots[slotIdx].components = components
          } else {
            console.warn(`[batchDetectRequest] Slot ${result.slot_index} not found in ROI ${result.roi_index}`)
          }
        } else {
          console.warn(`[batchDetectRequest] ROI ${result.roi_index} not found`)
        }
      }

      processedCount += results.length
      // 进度按"该任务仓位总数"展示; 已完成数取本地实际含 components 的仓位
      batchDetectProgress.total = countTotalSlots()
      batchDetectProgress.done = countDetectedSlots()
      triggerRef(componentData)
    }

    // MQ 路径:轮询所有 task,每完成一个就增量合并一次,实现"边检测边显示"
    if (mqModeActive) {
      const taskIds = mqTasks.map((t) => t.task_id)
      const taskMap = new Map(mqTasks.map((t) => [t.task_id, t]))
      const finishedStates = new Set(['succeeded', 'failed', 'cancelled'])
      const deadline = Date.now() + 10 * 60 * 1000
      while (taskIds.length > 0 && Date.now() < deadline) {
        await new Promise((resolve) => setTimeout(resolve, 3000))
        const stillPending = []
        let hasFinishedThisRound = false
        for (const tid of taskIds) {
          try {
            const r = await reviewApi.getDetectTask(jobId, tid)
            const d = r?.data?.data
            if (d && finishedStates.has(d.status)) {
              const t = taskMap.get(tid)
              if (t && d.status === 'failed') {
                console.error(`仓位 ${t.roi_index}-${t.slot_index} 检测失败:`, d.error_message)
              }
              hasFinishedThisRound = true
            } else {
              stillPending.push(tid)
            }
          } catch (err) {
            stillPending.push(tid)
            console.warn('[batchDetectRequest] poll failed:', err)
          }
        }
        taskIds.splice(0, taskIds.length, ...stillPending)
        // 每轮有 task 结束时,增量合并到本地,实现边检测边显示
        if (hasFinishedThisRound) {
          try {
            const resp = await reviewApi.getComponentReview(jobId)
            if (resp?.data?.data) {
              mergeComponentDataFromServer(resp.data.data)
              batchDetectProgress.total = countTotalSlots()
              batchDetectProgress.done = countDetectedSlots()
            }
          } catch (mergeErr) {
            console.warn('[batchDetectRequest] 增量合并失败:', mergeErr)
          }
        }
      }
      // 最后再拉一次兜底
      await loadComponentData(true)
      if (label === '选中仓位') {
        clearSelection()
      }
      ElMessage.success(`批量检测完成，共处理 ${slotsToDetect.length} 个仓位`)
      return
    }

    // 全部完成后保存一次
    try {
      await reviewApi.saveComponentReview(jobId, { rois: componentData.value.rois })
    } catch (saveErr) {
      console.error('[batchDetectRequest] 保存失败:', saveErr)
    }
    // 同步缓存，避免再次进入页面时命中空缓存而重复触发自动检测
    setComponentData(jobId, deepClone(componentData.value))

    if (label === '选中仓位') {
      clearSelection()
    }

    ElMessage.success(`批量检测完成，共处理 ${slotsToDetect.length} 个仓位`)
  } catch (error) {
    console.error('[batchDetectRequest] Error:', error)
    if (error?.response) {
      console.error(`批量检测失败: HTTP ${error.response.status}`, error.response.data)
    }
    ElMessage.error(`批量检测失败: ${error?.message || '未知错误'}`)
  } finally {
    isBatchDetecting.value = false
    batchDetectProgress.done = 0
    batchDetectProgress.total = 0
  }
}

const loadJob = async () => {
  try {
    const cachedJob = getJob()
    if (cachedJob && cachedJob.job_id === jobId && !cachedJob.status.startsWith('processing_')) {
      job.value = cachedJob
    } else {
      const response = await jobApi.get(jobId)
      job.value = response.data.data
      setJob(job.value)
    }
    currentJobStatus.value = job.value?.status || ''
    // 注：componentReviewed 现在按"所有 slot 都 reviewed"判断（在下面 watch 里维护），
    // 不再绑定 jobs.status —— 用户即使逐个点"确认元件审核"也应让按钮变成"已确认"。
  } catch (error) {
    ElMessage.error('加载任务失败')
  }
}

const loadComponentData = async (forceRefresh = false) => {
  if (showEditForm.value) return

  const isJobProcessing = job.value?.status && job.value.status.startsWith('processing_')
  const cachedData = getComponentData(jobId)

  // ★ 关键：无论缓存是否命中,都要先把 server 端 reviewed/slot 状态同步下来,
  // 否则用户刷新后 slotReviewedMap 是默认值(全 false),与按钮文案/计数不一致。
  try {
    const statusResp = await reviewApi.getReviewStatus(jobId)
    const sd = statusResp?.data?.data
    if (sd) {
      currentJobStatus.value = sd.job_status || currentJobStatus.value
      // 注：componentReviewed 不再依赖 jobs.status 绑定，由下面的 watch(reviewedSlotCount) 维护
      if (Array.isArray(sd.slots)) {
        for (const s of sd.slots) {
          if (s && s.slot_id) slotReviewedMap[s.slot_id] = !!s.reviewed
        }
      }
      unreviewedInfo.total_slot_count = sd.total_slot_count || 0
      unreviewedInfo.unreviewed_count = sd.unreviewed_count || 0
    }
  } catch (statusErr) {
    console.warn('[loadComponentData] 查询 review-status 失败:', statusErr)
  }

  if (!forceRefresh && cachedData && cachedData.rois && cachedData.rois.length > 0 && !isJobProcessing) {
    // 判断缓存中是否已有元件数据，避免命中"检测前存入的空缓存"而误判为未检测
    let hasCachedComponents = false
    for (const roi of cachedData.rois) {
      for (const slot of roi.slots || []) {
        if (slot.components && slot.components.length > 0) {
          hasCachedComponents = true
          break
        }
      }
      if (hasCachedComponents) break
    }
    if (hasCachedComponents) {
      componentData.value = deepClone(cachedData)
      return
    }
    // 缓存为空时继续走接口，从后端获取最新检测结果
  }

  try {
    const response = await reviewApi.getComponentReview(jobId)
    // 首次加载用服务端数据填充骨架；后续增量合并避免仓位图闪烁。
    if (!componentData.value.rois || componentData.value.rois.length === 0) {
      componentData.value = response.data.data
    } else {
      mergeComponentDataFromServer(response.data.data)
    }
    setComponentData(jobId, deepClone(componentData.value))
  } catch (error) {
    console.error('加载元件数据失败', error)
  }
}

/** 单仓位是否已被用户确认审核(只读,数据源: slotReviewedMap). */
const isSlotReviewed = (slot) => {
  if (!slot || !slot.slot_id) return false
  return !!slotReviewedMap[slot.slot_id]
}

/** 单仓位"确认审核"按钮:把该 slot 的 reviewed 置 true,刷新本地状态. */
const confirmSingleSlot = async (roiIndex, slotIndex, slotId) => {
  if (!slotId) return
  if (confirmingSlots[slotId]) return
  if (slotReviewedMap[slotId]) {
    ElMessage.info('该仓位已确认审核')
    return
  }
  confirmingSlots[slotId] = true
  try {
    const resp = await reviewApi.confirmSingleSlotReview(jobId, slotId)
    const data = resp?.data?.data || {}
    // 后端 updated_rows===0 但没有抛错:幂等(已 reviewed)的情况
    // 已 reviewed → 后端短路返回,这里走 if (data.reviewed) 分支
    if (data.reviewed && Number(data.updated_rows) === 0) {
      // 幂等命中(此前已 reviewed):保持 map 现状
      ElMessage.info('该仓位已确认元件审核')
    } else {
      slotReviewedMap[slotId] = true
      ElMessage.success('仓位已确认元件审核')
    }
    // 重新拉一次 review-status 同步全局计数(供"确认并导出"弹窗使用)
    try {
      const resp2 = await reviewApi.getReviewStatus(jobId)
      const data2 = resp2?.data?.data
      if (data2) {
        currentJobStatus.value = data2.job_status || currentJobStatus.value
        if (Array.isArray(data2.slots)) {
          for (const s of data2.slots) {
            if (s && s.slot_id) slotReviewedMap[s.slot_id] = !!s.reviewed
          }
        }
        unreviewedInfo.total_slot_count = data2.total_slot_count || 0
        unreviewedInfo.unreviewed_count = data2.unreviewed_count || 0
      }
    } catch (refreshErr) {
      console.warn('[confirmSingleSlot] 同步审核状态失败:', refreshErr)
    }
  } catch (err) {
    console.error('[confirmSingleSlot] 确认失败:', err)
    // 关键:不要乐观置 true(后端已抛错);保持 map 当前状态(一般是 false)。
    // 错误信息已由 axios 拦截器通过 ElMessage 弹出。
  } finally {
    confirmingSlots[slotId] = false
  }
}

/**
 * 按 slot_id 维度把服务端返回的最新 components / ocr_text / ocr_confidence
 * 合并到本地 componentData，避免整个 rois 重写导致仓位图骨架闪烁。
 * 本地新增/编辑/删除的元件会先调 saveComponentReview 落库再合并，所以服务端
 * 数据总是最新的权威值。
 */
const mergeComponentDataFromServer = (serverData) => {
  if (!serverData || !serverData.rois) return
  const serverSlotMap = new Map()
  for (const roi of serverData.rois) {
    for (const slot of roi.slots || []) {
      if (slot.slot_id) serverSlotMap.set(slot.slot_id, slot)
    }
  }
  for (const localRoi of componentData.value.rois) {
    for (const localSlot of localRoi.slots || []) {
      const serverSlot = serverSlotMap.get(localSlot.slot_id)
      if (!serverSlot) continue
      localSlot.components = serverSlot.components || []
      localSlot.ocr_text = serverSlot.ocr_text || ''
      localSlot.ocr_confidence = serverSlot.ocr_confidence ?? 0.0
      localSlot.bbox_px = serverSlot.bbox_px || localSlot.bbox_px
    }
  }
  triggerRef(componentData)
}

let searchTimeout = null
const loadMappingItems = async () => {
  if (searchTimeout) {
    clearTimeout(searchTimeout)
  }
  searchTimeout = setTimeout(async () => {
    try {
      const response = await componentMappingApi.list({ keyword: mappingSearchKeyword.value })
      mappingItems.value = response.data.data
    } catch (error) {
      console.error('加载元件映射表失败', error)
      ElMessage.error('加载元件映射表失败')
    }
  }, 300)
}

const checkProcessing = async () => {
  await loadJob()
  const cachedProcessing = getProcessingState(jobId)
  
  if (job.value?.status === 'completed') {
    if (isProcessing.value) {
      isProcessing.value = false
      setProcessingState(jobId, false)
      await loadComponentData(true)
      // 处理完成，停止轮询
      stop()
      ElMessage.success('元件检测完成')
    }
  } else if (job.value?.status === 'processing_component_yolo' || 
             job.value?.status === 'processing_excel') {
    isProcessing.value = true
    setProcessingState(jobId, true)
  } else if (job.value?.status === 'waiting_component_review') {
    isProcessing.value = false
    setProcessingState(jobId, false)
    // 确保元件数据已加载
    if (!componentData.value.rois || componentData.value.rois.length === 0) {
      await loadComponentData(true)
    }
  } else {
    isProcessing.value = cachedProcessing || false
  }
}

// 复用通用轮询逻辑（约 3 秒间隔），组件卸载时自动清理定时器
const { start, stop } = useJobPolling({
  fetchFn: checkProcessing,
  intervalMs: 3000,
  immediate: false,
})

const goBack = () => {
  stop()
  router.push(`/slot-review/${jobId}`)
}

const confirmAndExport = async () => {
  if (!canConfirm.value) return

  // 1) 先用前端渲染的 slot 数判断:有未确认的仓位 → 弹窗拦截
  if (totalSlotCount.value > 0 && reviewedSlotCount.value !== totalSlotCount.value) {
    unreviewedInfo.total_slot_count = totalSlotCount.value
    unreviewedInfo.unreviewed_count = totalSlotCount.value - reviewedSlotCount.value
    pendingExportPayload.value = { rois: componentData.value.rois }
    showUnreviewedWarning.value = true
    return
  }

  // 2) 保存最新编辑
  try {
    await reviewApi.saveComponentReview(jobId, { rois: componentData.value.rois })
  } catch (error) {
    ElMessage.error('保存审核结果失败')
    return
  }

  // 3) 检查 jobs.status;若还没推进到 review_confirmed 且前端已全部 reviewed,
  //    自动调 confirmComponentReview 把所有 slot 标 reviewed + 推进 status
  try {
    const resp = await reviewApi.getReviewStatus(jobId)
    const data = resp?.data?.data
    if (data) {
      const allReviewedFront = totalSlotCount.value > 0 &&
                              reviewedSlotCount.value === totalSlotCount.value
      const statusNotConfirmed = data.job_status !== 'review_confirmed' &&
                                 data.job_status !== 'completed'
      if (allReviewedFront && statusNotConfirmed) {
        // 自动补一次"一键确认",同步后端 status
        try {
          await reviewApi.confirmComponentReview(jobId)
        } catch (cfmErr) {
          console.warn('[confirmAndExport] 自动 confirmComponentReview 失败:', cfmErr)
        }
      }
    }
  } catch (statusErr) {
    console.warn('[confirmAndExport] 查询审核状态失败:', statusErr)
  }

  await doExport()
}

const cancelExportWithUnreviewed = () => {
  showUnreviewedWarning.value = false
  pendingExportPayload.value = null
}

const doExport = async () => {
  // 二次校验:即使 UI 上按钮被绕过,这里再检查一次
  if (!isReadyToExport.value) {
    ElMessage.error('未全部确认元件审核,无法导出')
    return
  }
  try {
    // 不再做本地乐观 status='completed' 的覆盖: 后端 confirm_component_review
    // 已经把 status 推到 'completed', ResultView 会通过 jobApi.get 重新拉到真实 status。
    // 之前 setJob({status:'completed'}) + push 路由的组合会出现"前端本地看到 completed,
    // 服务端还是 review_confirmed"的不一致, 导致 ResultView 一直停在"等待导出"。
    ElMessage.success('确认成功, 正在跳转结果页')
    router.push(`/result/${jobId}`)
  } catch (error) {
    console.error('导出失败:', error)
    ElMessage.error('导出失败')
  }
}

const confirmReviewFinished = async () => {
  if (confirmingReview.value) return
  if (componentReviewed.value) {
    ElMessage.info('该任务已完成元件审核确认')
    return
  }

  // 先保存最新编辑,再标记完成
  try {
    await reviewApi.saveComponentReview(jobId, { rois: componentData.value.rois })
  } catch (saveErr) {
    console.error('[confirmReviewFinished] 保存审核失败:', saveErr)
    ElMessage.error('保存审核结果失败,无法完成确认')
    return
  }

  confirmingReview.value = true
  try {
    const resp = await reviewApi.confirmComponentReview(jobId)
    const data = resp?.data?.data || {}
    currentJobStatus.value = data.job_status || 'review_confirmed'
    const updatedJob = { ...(job.value || {}), status: currentJobStatus.value }
    setJob(updatedJob)
    job.value = updatedJob

    // ★ 关键：后端"一键确认"成功后,把每个 slot 的 reviewed 状态同步到本地 map,
    // 否则各 slot 的"确认元件审核"按钮文案不变,显得按钮没生效。
    try {
      const rs = await reviewApi.getReviewStatus(jobId)
      const sd = rs?.data?.data
      if (sd) {
        if (Array.isArray(sd.slots)) {
          for (const s of sd.slots) {
            if (s && s.slot_id) slotReviewedMap[s.slot_id] = !!s.reviewed
          }
        }
        unreviewedInfo.total_slot_count = sd.total_slot_count || 0
        unreviewedInfo.unreviewed_count = sd.unreviewed_count || 0
      }
    } catch (rsErr) {
      console.warn('[confirmReviewFinished] 同步 reviewed 状态失败:', rsErr)
    }
    ElMessage.success('元件审核已确认完成')
  } catch (err) {
    console.error('[confirmReviewFinished] 确认失败:', err)
    ElMessage.error('确认审核完成失败')
  } finally {
    confirmingReview.value = false
  }
}

/**
 * componentReviewed 按"全部 slot 都 reviewed"判定, 不再绑定 jobs.status:
 *  - 用户逐个点"确认元件审核"到位 → 按钮直接变"已确认元件审核完成"
 *  - 任何一格未 reviewed → 显示"一键确认元件审核"
 *  这样无论用户走"逐个点击"还是"一键确认",都得到一致 UI 反馈。
 */
watch(
  () => [totalSlotCount.value, reviewedSlotCount.value, currentJobStatus.value],
  () => {
    const allReviewed = totalSlotCount.value > 0 &&
                        reviewedSlotCount.value === totalSlotCount.value
    // jobs.status 已经走完 confirm 流程,也视为"已确认"
    const statusConfirmed = currentJobStatus.value === 'review_confirmed' ||
                            currentJobStatus.value === 'completed'
    componentReviewed.value = allReviewed || statusConfirmed
  },
  { immediate: true }
)

onMounted(async () => {
  // 动态获取 autoDetect 参数
  const autoDetectRequested = route.query.autoDetect === 'true'

  await loadJob()

  // 先加载旋转角度，确保仓位图渲染时使用与标注页一致的显示方向
  await loadRotation()

  await loadComponentData()

  // 首次从仓位审核进入时，自动触发批量元件检测
  if (autoDetectRequested && !autoDetectTriggered.value &&
      componentData.value.rois && componentData.value.rois.length > 0 && !hasAnyComponentData()) {
    autoDetectTriggered.value = true
    await nextTick()
    batchDetectAll()
  }
  
  start()
})

onUnmounted(() => {
  if (searchTimeout) {
    clearTimeout(searchTimeout)
    searchTimeout = null
  }
})
</script>

<style scoped>
.component-review-view {
  max-width: 1400px;
  margin: 0 auto;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.status-badge {
  margin-left: 16px;
}

.details-section {
  margin-bottom: 32px;
}

.details-section h3 {
  margin: 0 0 16px 0;
  font-size: 16px;
  color: #303133;
}

.slot-detail {
  margin-bottom: 20px;
  border: 1px solid #e4e7ed;
  border-radius: 8px;
  overflow: hidden;
}

.slot-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 16px;
  background: #f5f7fa;
  border-bottom: 1px solid #e4e7ed;
}

.slot-title {
  font-size: 14px;
  font-weight: 600;
  color: #303133;
}

.slot-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}

.slot-count {
  font-size: 12px;
  color: #909399;
}

.slot-content {
  padding: 16px;
}

.slot-image-container {
  margin: 0 auto 16px;
  width: 200px;
  height: 200px;
  overflow: hidden;
  border: 1px solid #e4e7ed;
  border-radius: 4px;
  background: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
}

.slot-image-wrapper {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
}

.slot-image {
  display: block;
  object-fit: contain;
  /* 旋转角度由父容器 .slot-image-wrapper 的 --rotation-deg CSS 变量驱动，
     这样 rotation 在 loadRotation 完成后再变化也能自动同步 */
  transform: rotate(var(--rotation-deg, 270deg));
  transform-origin: center center;
}

.empty-slot {
  padding: 40px;
  text-align: center;
}

.empty-mapping {
  padding: 40px;
  text-align: center;
}

.mapping-search {
  display: flex;
  align-items: center;
}

.actions {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 12px;
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px solid #dcdfe6;
}

.selection-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-right: auto;
}

.selected-count {
  font-size: 12px;
  color: #909399;
}

.slot-checkbox {
  margin-right: 8px;
}

.roi-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
}

.action-buttons {
  display: flex;
  gap: 4px;
  white-space: nowrap;
}

.unreviewed-warning {
  font-size: 14px;
  line-height: 1.8;
  color: #303133;
}

.unreviewed-warning p {
  margin: 8px 0;
}

.review-progress-tag {
  margin-right: 4px;
  font-weight: 500;
}
</style>
