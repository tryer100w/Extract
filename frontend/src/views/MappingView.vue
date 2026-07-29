<template>
  <div class="mapping-view">
    <el-card>
      <template #header>
        <div class="card-header">
          <h2>元件映射表管理</h2>
          <el-button type="primary" @click="showAddDialog = true">添加映射项</el-button>
        </div>
      </template>

      <el-form inline @submit.prevent="loadMappings">
        <el-form-item label="搜索">
          <el-input v-model="keyword" placeholder="搜索文字信息" clearable @keyup.enter="loadMappings" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" native-type="submit">查询</el-button>
          <el-button @click="resetSearch">重置</el-button>
        </el-form-item>
      </el-form>

      <el-table :data="mappings" v-loading="loading" stripe>
        <el-table-column prop="text_info" label="文字信息" min-width="200" />
        <el-table-column prop="feature" label="特征" min-width="150" />
        <el-table-column prop="line1" label="Line1" min-width="150" />
        <el-table-column prop="line2" label="Line2" min-width="150" />
        <el-table-column prop="line3" label="Line3" min-width="150" />
        <el-table-column prop="line4" label="Line4" min-width="150" />
        
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" size="small" @click="editMapping(row)">编辑</el-button>
            <el-button type="danger" size="small" @click="deleteMapping(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="showAddDialog" :title="isEdit ? '编辑映射项' : '添加映射项'" width="600px">
      <el-form :model="formData" label-width="100px">
        <el-form-item label="文字信息" required>
          <el-input v-model="formData.text_info" placeholder="请输入文字信息" />
        </el-form-item>
        <el-form-item label="特征">
          <el-input v-model="formData.feature" placeholder="请输入特征描述" />
        </el-form-item>
        <el-form-item label="Line1">
          <el-input v-model="formData.line1" placeholder="请输入Line1内容" />
        </el-form-item>
        <el-form-item label="Line2">
          <el-input v-model="formData.line2" placeholder="请输入Line2内容" />
        </el-form-item>
        <el-form-item label="Line3">
          <el-input v-model="formData.line3" placeholder="请输入Line3内容" />
        </el-form-item>
        <el-form-item label="Line4">
          <el-input v-model="formData.line4" placeholder="请输入Line4内容" />
        </el-form-item>
        
      </el-form>
      <template #footer>
        <el-button @click="showAddDialog = false">取消</el-button>
        <el-button type="primary" @click="saveMapping">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive } from 'vue'
import { componentMappingApi } from '@/api'
import { ElMessage, ElMessageBox } from 'element-plus'

const loading = ref(false)
const mappings = ref([])
const keyword = ref('')
const showAddDialog = ref(false)
const isEdit = ref(false)
const editingId = ref('')

const formData = reactive({
  text_info: '',
  feature: '',
  line1: '',
  line2: '',
  line3: '',
  line4: ''
})

const loadMappings = async () => {
  loading.value = true
  try {
    const params = keyword.value ? { keyword: keyword.value } : {}
    const response = await componentMappingApi.list(params)
    mappings.value = response.data.data
  } catch (error) {
    console.error('加载失败', error)
    ElMessage.error('加载映射表失败')
  } finally {
    loading.value = false
  }
}

const resetSearch = () => {
  keyword.value = ''
  loadMappings()
}

const editMapping = (row) => {
  isEdit.value = true
  editingId.value = row.id
  formData.text_info = row.text_info
  formData.feature = row.feature
  formData.line1 = row.line1
  formData.line2 = row.line2
  formData.line3 = row.line3
  formData.line4 = row.line4
  showAddDialog.value = true
}

const saveMapping = async () => {
  if (!formData.text_info) {
    ElMessage.warning('文字信息不能为空')
    return
  }

  try {
    if (isEdit.value) {
      await componentMappingApi.update(editingId.value, formData)
      ElMessage.success('更新成功')
    } else {
      await componentMappingApi.create(formData)
      ElMessage.success('添加成功')
    }
    showAddDialog.value = false
    loadMappings()
  } catch (error) {
    console.error('保存失败', error)
    ElMessage.error(error.response?.data?.detail || '保存失败')
  }
}

const deleteMapping = (row) => {
  ElMessageBox.confirm('确定要删除该映射项吗？', '提示', {
    type: 'warning'
  }).then(async () => {
    try {
      await componentMappingApi.delete(row.id)
      ElMessage.success('删除成功')
      loadMappings()
    } catch (error) {
      console.error('删除失败', error)
      ElMessage.error('删除失败')
    }
  }).catch(() => {})
}

loadMappings()
</script>

<style scoped>
.mapping-view {
  max-width: 1400px;
  margin: 0 auto;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.card-header h2 {
  margin: 0;
  font-size: 18px;
}
</style>