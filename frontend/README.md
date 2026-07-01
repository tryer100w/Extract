# 前端开发说明

## 技术栈
- Vue 3 (Composition API)
- Vue Router 4
- Pinia (状态管理)
- Axios (HTTP客户端)
- Element Plus (UI组件库)
- Vite (构建工具)

## 开发

```bash
cd frontend
npm install
npm run dev
```

开发服务器会在 http://localhost:3000 启动，并自动代理 `/api` 请求到后端服务。

## 构建生产版本

```bash
cd frontend
npm run build
```

构建产物输出到 `frontend/dist` 目录。

## Docker部署

使用 docker-compose 启动完整服务（包括前端、Nginx反向代理、后端API）：

```bash
docker-compose up -d
```

访问 http://localhost 即可使用系统。

## 项目结构

```
frontend/
├── src/
│   ├── api/          # API接口定义
│   ├── components/   # Vue组件
│   ├── router/       # 路由配置
│   ├── stores/       # Pinia状态管理
│   ├── views/        # 页面视图
│   ├── App.vue       # 根组件
│   └── main.js       # 入口文件
├── public/           # 静态资源
├── index.html        # HTML模板
├── package.json
└── vite.config.js
```
