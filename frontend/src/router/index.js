import { createRouter, createWebHistory } from 'vue-router'

const routes = [
  {
    path: '/',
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
  history: createWebHistory(),
  routes
})

export default router
