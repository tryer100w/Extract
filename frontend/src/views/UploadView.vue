<template>
  <div class="upload-view">
    <el-card class="upload-card">
      <template #header>
        <h2>上传 PDF 文件</h2>
      </template>

      <el-form :model="form" label-width="120px">
        <el-form-item label="工号">
          <el-input v-model="form.employeeId" placeholder="请输入工号" />
        </el-form-item>

        <el-form-item label="项目编号">
          <el-input v-model="form.projectNumber" placeholder="请输入项目编号（可选）" />
        </el-form-item>

        <el-form-item label="柜体名称">
          <el-input v-model="form.cabinetName" placeholder="请输入柜体名称（可选）" />
        </el-form-item>

        <el-form-item label="PDF文件">
          <el-upload
            ref="uploadRef"
            :auto-upload="false"
            :limit="1"
            accept=".pdf"
            :on-change="handleFileChange"
            :on-remove="handleFileRemove"
          >
            <el-button type="primary">选择文件</el-button>
            <template #tip>
              <div class="el-upload__tip">只能上传 PDF 文件</div>
            </template>
          </el-upload>
        </el-form-item>

        <el-form-item label="风格">
          <el-radio-group v-model="form.style">
            <el-radio-button value="白底">白底</el-radio-button>
            <el-radio-button value="白字">白字</el-radio-button>
          </el-radio-group>
        </el-form-item>

        <el-form-item>
          <el-button type="success" :loading="uploading" @click="handleUpload">
            上传并开始处理
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>
  </div>
</template>

<script setup>
import { ref, reactive } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { jobApi } from '@/api'

const router = useRouter()
const uploadRef = ref()
const uploading = ref(false)

const form = reactive({
  employeeId: '',
  projectNumber: '',
  cabinetName: '',
  file: null,
  style: '白底'
})

const handleFileChange = (file) => {
  form.file = file.raw
}

const handleFileRemove = () => {
  form.file = null
}

const handleUpload = async () => {
  if (!form.employeeId) {
    ElMessage.warning('请输入工号')
    return
  }

  if (!form.file) {
    ElMessage.warning('请选择PDF文件')
    return
  }

  const formData = new FormData()
  formData.append('employee_id', form.employeeId)
  formData.append('project_number', form.projectNumber)
  formData.append('cabinet_name', form.cabinetName)
  formData.append('style', form.style)
  formData.append('pdf_file', form.file)

  uploading.value = true

  try {
    const response = await jobApi.create(formData)
    ElMessage.success('上传成功！')
    router.push(`/annotate/${response.data.data.job_id}`)
  } catch (error) {
    ElMessage.error('上传失败：' + (error.message || '未知错误'))
  } finally {
    uploading.value = false
  }
}
</script>

<style scoped>
.upload-view {
  max-width: 600px;
  margin: 0 auto;
}

.upload-card h2 {
  margin: 0;
  font-size: 18px;
}
</style>
