<template>
  <div id="app">
    <el-container>
      <el-header class="app-header">
        <div class="header-content">
          <h1 class="logo">
            <router-link to="/" class="logo-link">UI Extract ROI</router-link>
          </h1>
          <el-menu mode="horizontal" :default-active="currentRoute" router>
            <el-menu-item index="/upload">上传</el-menu-item>
            <el-menu-item index="/history">历史</el-menu-item>
            <el-menu-item index="/mapping">映射管理</el-menu-item>
          </el-menu>
        </div>
      </el-header>
      <el-main>
        <router-view />
      </el-main>
    </el-container>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()
const currentRoute = computed(() => route.path)
</script>

<style>
* {
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}

body {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
}

.app-header {
  background-color: #fff;
  box-shadow: 0 2px 8px rgba(0,0,0,0.1);
  padding: 0;
}

.header-content {
  display: flex;
  align-items: center;
  height: 100%;
  padding: 0 24px;
  width: 100%;
}

.logo {
  font-size: 20px;
  font-weight: 600;
  color: #409eff;
  margin-right: 40px;
  white-space: nowrap;
  flex-shrink: 0;
}

/* 左上角 Logo 点击回首页（landing），覆盖 router-link 默认下划线样式 */
.logo-link {
  color: inherit;
  text-decoration: none;
  cursor: pointer;
}

.logo-link:hover {
  opacity: 0.85;
}

.el-menu {
  border-bottom: none;
  flex: 1;
  min-width: 0;
}

.el-menu :deep(.el-menu-item) {
  padding: 0 20px;
}

.el-main {
  background-color: #f5f7fa;
  min-height: calc(100vh - 60px);
  padding: 24px;
}
</style>
