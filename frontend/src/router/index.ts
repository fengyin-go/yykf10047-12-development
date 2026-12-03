import { createRouter, createWebHistory } from 'vue-router'

import BlindReview from '@/views/BlindReview.vue'
import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 固定路径必须排在 /:moduleKey 之前，否则会被动态段吞掉。
    { path: '/review/blind', name: 'blind-review', component: BlindReview },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
