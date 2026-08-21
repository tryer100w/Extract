import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import path from 'path'
import http from 'node:http'

// 与 restart_services.bat 中的 BACKEND_COUNT 保持一致
const BACKEND_PORTS = [8018, 8019, 8020]

// ============================================================
// Backend health checker
// ============================================================
const BACKEND_CHECK_INTERVAL_MS = 1000
const BACKEND_CHECK_TIMEOUT_MS = 1500
// 后端实例在请求级失败(连接错误)后进入冷却,冷却期内不再向它分发新请求。
// 配合 1s 探针:被同步检测阻塞事件循环的实例会很快被剔除,历史任务等
// 请求不会被轮询到繁忙实例上。
const BACKEND_FAIL_COOLDOWN_MS = 5000

let rrCounter = 0
const healthyPorts = new Set()  // start empty: probe determines reality
// port -> 冷却截止时间戳(ms);探针探测成功或冷却到期后自动恢复
const failCooldownUntil = new Map()
let lastProbeStatus = ''

function probeBackend(port) {
  return new Promise((resolve) => {
    const req = http.request(
      {
        host: '127.0.0.1',
        port,
        path: '/api/health',
        method: 'GET',
        timeout: BACKEND_CHECK_TIMEOUT_MS,
      },
      (res) => {
        res.resume()
        resolve(res.statusCode >= 200 && res.statusCode < 500)
      }
    )
    req.on('error', () => resolve(false))
    req.on('timeout', () => { req.destroy(); resolve(false) })
    req.end()
  })
}

async function probeAllBackends() {
  const results = await Promise.all(BACKEND_PORTS.map(probeBackend))
  const newHealthy = new Set()
  BACKEND_PORTS.forEach((p, i) => { if (results[i]) newHealthy.add(p) })
  healthyPorts.clear()
  newHealthy.forEach((p) => healthyPorts.add(p))
  // 探针探测成功的端口视为已恢复,清除请求级失败冷却
  newHealthy.forEach((p) => failCooldownUntil.delete(p))
  const status = BACKEND_PORTS.map((p) => `${p}:${healthyPorts.has(p) ? 'ok' : 'DOWN'}`).join(' ')
  // 状态变化时才打印,避免 1s 探针刷屏
  if (status !== lastProbeStatus) {
    lastProbeStatus = status
    console.log(`[proxy-lb] probe -> ${status}`)
  }
}

probeAllBackends()
setInterval(probeAllBackends, BACKEND_CHECK_INTERVAL_MS).unref()

// ============================================================
// Custom Vite middleware: load-balance /extract-api/* ourselves.
//
// We use a plain Node http.request + streaming response instead of vite's
// http-proxy. Reasons:
//   - http-proxy caches the per-host agent (keep-alive sockets); when a backend
//     dies, the cached socket returns ECONNREFUSED on the next reuse.
//   - vite's `proxy.router` may be ignored in some vite versions when `target`
//     is present, falling back to the static target host.
// A custom middleware gives us full control over target selection and avoids
// the keep-alive pitfall entirely.
//
// IMPORTANT: vite (via connect) calls middleware with `req.url` already
// stripped of the mount prefix. So `server.middlewares.use('/extract-api', ...)`
// receives req.url === '/component-mapping' for an incoming
// '/extract-api/component-mapping'. We re-prepend the prefix when building the
// upstream URL, otherwise the backend would 404 on `/component-mapping`.
// ============================================================
function apiLoadBalancer() {
  // 前端请求带 /extract-api 前缀,与前端静态资源路径 /extract/ 区分;转发到
  // 后端时 rewrite 成 /api(后端 FastAPI 路由全部挂在 /api 下)
  const MOUNT_PREFIX = '/extract-api'
  const UPSTREAM_PREFIX = '/api'
  return {
    name: 'api-load-balancer',
    configureServer(server) {
      server.middlewares.use(MOUNT_PREFIX, (req, res) => {
        // Pick a healthy backend (round-robin over the healthy pool).
        // 跳过处于失败冷却期的实例(如被同步检测阻塞事件循环),避免把
        // 历史任务等请求也分给繁忙实例;全部冷却时回退到全端口,避免直接 502。
        const now = Date.now()
        const notCooling = (p) => (failCooldownUntil.get(p) || 0) <= now
        const healthy = BACKEND_PORTS.filter((p) => healthyPorts.has(p) && notCooling(p))
        const fallback = BACKEND_PORTS.filter(notCooling)
        const pool = healthy.length > 0 ? healthy : (fallback.length > 0 ? fallback : BACKEND_PORTS)
        const port = pool[rrCounter % pool.length]
        rrCounter += 1

        // Re-attach the mount prefix that connect stripped from req.url,
        // 然后把前端 /extract-api 前缀替换成后端 /api 前缀。
        const mountPath = MOUNT_PREFIX + (req.url || '/')
        const upstreamPath = mountPath.replace(MOUNT_PREFIX, UPSTREAM_PREFIX)
        const targetUrl = new URL(upstreamPath, `http://127.0.0.1:${port}`)

        const proxyReq = http.request(
          {
            host: targetUrl.hostname,
            port: targetUrl.port,
            method: req.method,
            path: targetUrl.pathname + targetUrl.search,
            headers: {
              ...req.headers,
              host: `${targetUrl.hostname}:${targetUrl.port}`,
            },
            // No agent reuse: fresh socket per request so a freshly-restarted
            // backend is immediately reachable.
            agent: false,
          },
          (proxyRes) => {
            res.statusCode = proxyRes.statusCode || 502
            for (const [k, v] of Object.entries(proxyRes.headers)) {
              res.setHeader(k, v)
            }
            proxyRes.pipe(res)
          }
        )

        proxyReq.on('error', (err) => {
          console.error(`[proxy-lb] upstream ${targetUrl.host} error:`, err.message)
          // 请求级失败:立即将该实例移出健康池并进入冷却,不用等下一轮探针
          healthyPorts.delete(port)
          failCooldownUntil.set(port, Date.now() + BACKEND_FAIL_COOLDOWN_MS)
          if (!res.headersSent) {
            res.statusCode = 502
            res.setHeader('Content-Type', 'application/json')
            res.end(JSON.stringify({
              error: 'upstream_unreachable',
              target: `${targetUrl.hostname}:${targetUrl.port}`,
              message: err.message,
            }))
          }
        })

        req.pipe(proxyReq)
      })
    },
  }
}

export default defineConfig({
  base: '/extract/',
  plugins: [vue(), apiLoadBalancer()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, 'src')
    }
  },
  server: {
    host: '0.0.0.0',
    port: 3000,
    strictPort: true,
    // Disable vite's built-in /api proxy; we handle it ourselves in the plugin.
    proxy: undefined,
  },
  build: {
    outDir: 'dist'
  }
})