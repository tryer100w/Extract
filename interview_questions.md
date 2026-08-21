# UI ROI Extraction System — 模拟面试问题清单

> 项目：[ui-extract-roi-3](file:///c:/Users/sesa849613/Desktop/上传/ui-extract-roi-3)  
> 模拟形式：技术面（偏后端工程化，含 Python/FastAPI/YOLO+LLM/PostgreSQL/RabbitMQ 实战）  
> 角色定位：候选人（社招 1-3 年 / 高级开发）

---

## 一、项目与背景类（开场）

1. 请用 60 秒介绍这个项目：它解决什么问题、目标用户是谁、核心业务流程是什么？
2. 项目的 **核心目标** 写得很清楚——围绕"电气图纸仓位与元件的全生命周期管理"。能不能展开讲讲：**为什么不做纯人工录入**？YOLO + 豆包视觉模型这两个技术分别负责什么、为什么缺一不可？
3. 项目 README 里提到 "降低人工识图成本与识别错误率"。你有没有具体的指标对比？人工识图 vs 自动识别，准确率/耗时/返工率分别是多少？
4. 为什么选 **FastAPI** 而不是 Flask / Django REST Framework？asyncio 在你这个项目里到底带来了什么收益，哪些接口其实并不受益？

## 二、架构与设计

5. 项目分层是 **Router → Service → Repository**，但我又看到 `app/services/jobs/pipeline.py` 直接 import 了 YOLO runner、doubao api_factory 等底层模块。**为什么不把"模型推理"也包成 Repository 或 Adapter 层**？当前的耦合度你怎么看？
6. 状态机里有一句"**in_flight 前缀拒绝重入**"。Background 任务 + HTTP 重试并发触发同一 job 时，具体是怎么避免状态混乱的？有没有竞态场景？
7. 你把 `pipeline_service` 重构成 `app/services/jobs/pipeline.py` + `app/services/detection/yolo_runners.py` + `app/services/detection/pipeline.py`。**这次重构的驱动力是什么**？拆分原则是怎么定的？
8. `AppContext` 是一个大型 dataclass，承载了 base_dir/config/db/redis/mq/storage_root/dirs/preview_dpi/...。它是不是有点"上帝对象"的味道？后续如果要加"租户/项目/多租户隔离"，这个设计扛得住吗？

## 三、配置 & 环境

9. 配置分 **YAML（非敏感）+ 环境变量（敏感）**，并用 `APP_ENV` 区分 development/production。这个分层有什么好处？production 下你会怎么加日志脱敏？
10. `resolve_storage_root` 里有一段"**空目录保护**：目录为空时回退到 backend/data/runtime_data"。为什么要做这个兜底？实际踩过什么坑？
11. `APP_ENV=production` 时 `LOG_LEVEL=DEBUG` 会被自动降级为 INFO 并 warning。**为什么不允许生产开 DEBUG**？有没有"临时调试但不留痕"的合规方案？

## 四、数据库 & 持久化

12. 为什么用 PostgreSQL 而不是 MySQL？`cabinet_extra` 这个 schema 是怎么决定的？多人协作写 DDL 怎么管？
13. `jobs` / `rois` / `component_detections` / `slot_detections` 等表，**detection_id 是怎么生成的**？为什么把它作为 `ON CONFLICT` 的唯一键？
14. `init_db()` 启动时会用 `ALTER TABLE` 给 `jobs` 加 `project_number` / `cabinet_name` 两列。**这种"启动期迁移"实践你认可吗**？生产环境这样做风险在哪？
15. SQLAlchemy + psycopg2 双驱动同时存在（ORM 用 `session()`，原生 SQL 用 `connect()`）。**为什么不统一**？什么时候应该走 ORM，什么时候该走原生？
16. 数据库连接池 `pool_size=3 + max_overflow=2 = 5 / 进程`，3 个后端 + 1 个 consumer = 20。`pool_pre_ping=True` 是为了什么场景？关闭它能省多少？
17. PG 默认 `max_connections=100`，如果再加 5 个 worker + 跑压测，可能打爆吗？你的**熔断策略**是什么？

## 五、Redis & 缓存

18. 元件映射表用 Redis 做 cache-aside，**Redis 不可用时自动降级直连 PostgreSQL**。这套降级代码具体怎么写的？有没有"缓存击穿"风险？
19. `slot_common_code_cache` 是 Redis 的另一份数据。**为什么这个不放数据库**？MQ consumer 跨进程共享它的场景是什么？
20. 缓存一致性怎么保证：DB 改了映射表，Redis 多长时间能感知到？有没有"读到旧映射导致识别错"的复盘案例？

## 六、MQ & 异步化

21. 引入 RabbitMQ 的**真正收益**是什么？单仓位检测固定走同步，多仓位才走 MQ——为什么单仓位不同步进队列？
22. `prefetch_count=4`、`MQ_DETECT_WORKERS=8`、`detect_multiple_slots(batch_size=4)`——**三处并发数怎么对齐的**？谁该等于谁？
23. Producer publish 重试默认 3 次 / 指数退避 1s/4s/16s。**为什么是 1/4/16 而不是 1/2/4**？重试时怎么保证"至少一次"语义下的去重？
24. **死信交换机 DLX + 主队列 v2** 的设计原因是什么？`DLXPreconditionFailed` 这个异常直接退出 consumer 而不是 fallback，**为什么**？
25. MQ 消息体的 `task_id` / `job_id` / `roi_index` / `slot_index` 字段是怎么生成的？如果 producer 重发同一条消息、consumer 端怎么**幂等**？
26. consumer 内部用 ThreadPoolExecutor + `asyncio.get_running_loop().run_in_executor(...)`。**为什么不在 consumer 进程里直接用 asyncio 调同步 LLM 客户端**？

## 七、YOLO / 模型推理

27. YOLO 推理为什么不放在 Web 进程里跑（推理慢会卡 HTTP）？你用 `BackgroundTasks` 还是独立进程？
28. `FORCE_CPU=1` 是给 Windows + 无 GPU 场景的兜底。Windows 下 Intel MKL DLL 找不到导致 `WinError 126`——**你具体怎么修的**？这个坑背后的原理是什么？
29. YOLO 模型加载是在请求时懒加载、还是启动期预热？冷启动耗时你测过吗？

## 八、豆包 / LLM 集成

30. 你把豆包 Seed 2.0 Mini 当成 OpenAI 兼容 API 调用（`openai` SDK）。**怎么做的协议适配**？有哪些字段不兼容需要 hack？
31. `parse_llm_json` 的 5 步解析流水线（剥离代码块 → 切片首个 JSON → 去注释 → json.loads → 修末尾逗号）。**为什么不用 `json_repair` / `json_repair.completion`** 这种现成库？自研的理由是什么？
32. LLM 偶尔返回的 JSON 顶层是**数组**而不是对象——你的代码会怎么处理？业务侧期待的就是对象吧？
33. 仓号 `top_left_corner` 有两档回退链（`id_text` → `slot_common_code` 公共仓号），并标记 `is_fallback=True`。**为什么需要这个标志位**？下游怎么用它做 DPA/MPA/CVM/DPM 仪表元件过滤？
34. **样式变体**（白底红字 / 白底黑字 / 红底白字 / 黑底白字 4 种）是怎么从一段文字里"按规则挑选"的？`post_validate_matches` 里的归一化索引是为了什么？
35. LLM 调用失败时的重试 / 降级策略是什么？**有没有"豆包限流 / 5xx → 自动降级到本地规则匹配"** 这类降级链？

## 九、Excel 导出 / 业务规则

36. Excel 导出时 `simplify_specification` / `correct_slot_code` / `normalize_jobs_style` 这些文本规整函数，**为什么不在写入数据库前就规整**？现在导出前再处理一遍有什么好处？
37. `line1-line4` 的匹配规则（精确 + 模糊 + 电流/电压数值替换）具体怎么实现？"数值替换"是怎么识别"100A → 100mA"这种语义的？

## 十、可观测性 / 运维

38. 日志有两套：**运行时日志**（`logs/app.log` 按天轮转 30 天）+ **业务日志**（`cabinet_extra.job_logs`）。**为什么不用一套？** 两套的分工是什么？
39. `SafeTimedRotatingFileHandler` 在 Windows 上文件被占用导致轮转失败时，会**自动恢复流**。为什么不直接用 `ConcurrentRotatingFileHandler`？自研的理由？
40. job_logs **故意不暴露 HTTP API**（运维直查 SQL）。如果产品/客服要"前端展示任务日志"，你怎么改？分页怎么设计？
41. /api/health 被 Vite LB / 浏览器 1s 探针刷屏——你在 uvicorn.access 上挂了一个 `Filter`。**有没有更体系化的限流方案**（比如 nginx limit_req）？
42. 如果一条任务卡在某个阶段 30 分钟不动，你怎么**主动告警**？目前是被用户反馈还是？

## 十一、代码质量 / 工程化

43. 你提到这次重构是"按用户决策只写库、不暴露 API"。**这种"决策记录"是怎么沉淀到代码里的**？有没有 ADR？
44. repository 层有大量 `_normalize_*` / `_truncate_*` 函数。**为什么不在 Pydantic schema 层做校验**？当前结构下数据契约是怎么保证的？
45. `tests/` 目录下你只看到 `_test_slot.py` 一个脚本级测试。**为什么没引入 pytest**？补测试的优先级你怎么排？
46. `_verify3.py` / `_verify4.py` / `_debug_fill.py` 这些脚本散落在 backend 根目录。**为什么不归到 `scripts/`**？它们还在用吗？

## 十二、性能 & 容量

47. 单张图纸如果 100 个仓位，全部并发调豆包接口：**(a) 接口侧限流多少**、(b) 你这边限流多少？会不会触发 429？
48. **单仓位 100 张图的批量任务**从 8 worker → 16 worker，吞吐能线性增长吗？瓶颈在哪（CPU / 网络 / LLM 限流）？
49. 假设明天有一张**1000 仓位的图纸**，从上传到 Excel 出库你的 SLO 是多久？当前架构扛得住吗？

## 十三、安全 & 边界

50. 文件上传路径用了 `sanitize_token(employee_id)` / `sanitize_token(job_id)` 防路径穿越。**`sanitize_token` 怎么实现的**？白名单还是黑名单？
51. SQL 全部走 SQLAlchemy `text()` + bind param，**没有手拼字符串**对吧？有没有审计过？
52. 生产环境 Swagger 默认关闭、CORS 强制白名单。**还有哪些"开发便利但生产危险"的开关**？你打算怎么审计？

## 十四、前端（轻量提问）

53. 前端 `useJobPolling.js` 轮询间隔 `POLL_INTERVAL_MS=1800`。**为什么是 1.8 秒**？轮询 vs SSE vs WebSocket 怎么权衡？
54. `jobStore.js` 用 Pinia 管任务状态。**多个视图同时打开同一 job**（如 AnnotateView + HistoryView）状态怎么同步？

## 十五、协作 & 流程

55. 你这个项目**前后端是同一个人写的吗**？接口契约变更怎么通知？有没有契约测试？
56. 数据库 schema 变更通过 `docs/DB_MIGRATION_*.md` 文档化。**为什么不引入 Alembic**？脚本化迁移的利弊？

---

> 备注：标注 *(深挖)* 的问题需要至少追问 2-3 层；标注 *(场景)* 的问题适合用"如果……你会怎么做"开场。