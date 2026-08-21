<template>
  <div class="home-view">
    <div class="hero">
      <h1 class="title">UI Extract ROI</h1>
      <p class="subtitle">
        从电气柜图纸 PDF 中自动识别 ROI 区域、提取元件信息并生成结构化结果。
      </p>
      <el-button type="primary" size="large" class="start-btn" @click="goUpload">
        开始使用
      </el-button>
    </div>
  </div>
</template>

<script setup>
import { useRouter } from 'vue-router'

const router = useRouter()

const goUpload = () => {
  router.push('/upload')
}
</script>

<style scoped>
.home-view {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: calc(100vh - 60px - 48px);
}

.hero {
  text-align: center;
  max-width: 640px;
  padding: 48px 32px;
}

.title {
  font-size: 36px;
  font-weight: 600;
  color: #303133;
  margin-bottom: 16px;
}

.subtitle {
  font-size: 16px;
  color: #606266;
  line-height: 1.6;
  margin-bottom: 32px;
}

.start-btn {
  min-width: 160px;
}
</style>