import { createRouter, createWebHistory } from 'vue-router'

const routes = [
  // 首页：根路径渲染着陆页（landing），点击"开始使用"后进入上传界面
  {
    path: '/',
    name: 'Home',
    component: () => import('../views/HomeView.vue')
  },
  {
    path: '/upload',
    name: 'Upload',
    component: () => import('../views/UploadView.vue')
  },
  {
    path: '/history',
    name: 'History',
    component: () => import('../views/HistoryView.vue')
  },
  {
    path: '/mapping',
    name: 'Mapping',
    component: () => import('../views/MappingView.vue')
  },
  {
    path: '/annotate/:jobId',
    name: 'Annotate',
    component: () => import('../views/AnnotateView.vue')
  },
  {
    path: '/slot-review/:jobId',
    name: 'SlotReview',
    component: () => import('../views/SlotReviewView.vue')
  },
  {
    path: '/component-review/:jobId',
    name: 'ComponentReview',
    component: () => import('../views/ComponentReviewView.vue')
  },
  {
    path: '/result/:jobId',
    name: 'Result',
    component: () => import('../views/ResultView.vue')
  }
]

const router = createRouter({
  // 与 vite.config.js 的 base 保持一致:前端部署在 /extract/ 子路径下,
  // history 模式必须显式指定 base,否则 vue-router 会以 '/' 为基准匹配路由,
  // 导致 /extract/history 等子路径刷新时找不到对应 route,页面空白。
  history: createWebHistory(import.meta.env.BASE_URL),
  routes
})

export default router
