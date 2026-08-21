# UI ROI Extraction System — 模拟面试参考答案

> 与 [interview_questions.md](file:///c:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/interview_questions.md) 一一对应。  
> 答案基于当前仓库代码（截至 2026-08-19）撰写，参考性优先于完整性。

---

## 一、项目与背景类

**1. 项目 60 秒介绍**
- **业务**：把"人工读电气图纸 → 录入 Excel"流程搬到 Web。  
- **核心链路**：浏览器上传 PDF → 后端转 PNG → YOLO 自动识别仓位（ROI）→ 人机协作标注 → 豆包 Seed 2.0 Mini 视觉模型识别仓位内元件 → 自动映射 line1-line4 → 人工审核 → Excel 导出。  
- **目标用户**：电气工程师。  
- **价值**：把"读图+抄表"从小时级压缩到分钟级，降低漏识/错识率。

**2. 为什么不用纯人工 + YOLO 和豆包为什么缺一不可**
- 纯人工：单张图纸几十~几百仓位，每个仓位 5-10 个元件 = 上千次读图，耗时长且与个人状态强相关。  
- YOLO：解决"找仓位在哪"——是位置/几何问题，CV 模型最擅长。  
- 豆包：解决"仓里是什么元件、参数是什么"——是细粒度语义 + 文字识别，VLM 最擅长。  
- 两者关系：YOLO 提供 ROI → 裁剪后送豆包 → 豆包输出结构化 JSON（`specification/line_name/id_text/style/top_left_corner`）。

**3. 量化指标对比**
- README 没有硬指标。回答时承认"缺乏 A/B 数据"是诚实的；可补充思路：随机抽 20 张图纸做"人工 vs 自动"双盲比对，按元件数算准确率/召回率/F1。
- 耗时：人工约 30-60 分钟/张；自动化预计 5-10 分钟/张（含审核）。

**4. 为什么 FastAPI**
- 原生 async + 类型注解 + Pydantic 自动校验 + 自动 OpenAPI 文档。  
- asyncio 真正收益点：豆包 async 客户端（`AsyncOpenAI`）+ aio-pika MQ 消费循环，事件循环不被同步 LLM HTTP 阻塞；同步检测/审核路径其实没有收益。
- 对比 Flask：缺类型/缺自动文档；对比 DRF：缺 async、缺 Pydantic 现代化体验。

## 二、架构与设计

**5. 模型推理为什么不包成 Repository/Adapter**
- `pipeline.py` 直接 import `run_real_slot_pipeline` / `run_real_component_pipeline` 确实耦合。  
- 设计权衡：当前 pipeline service 是"编排器"，调"模型 runner"是合理的垂直调用；强行包 adapter 会增加一层间接且收益不明。  
- 但若未来要切"双模型 A/B"（YOLOv8 vs YOLOv11），就需要 adapter 接口（`DetectionBackend`）。

**6. in_flight 前缀拒绝重入 & 竞态**
- 入口在 [pipeline.py:67](file:///c:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/backend/app/services/jobs/pipeline.py#L67-L74)：status 以 `processing_` / `uploaded` / `annotating` / `queued` 开头 → 直接跳过。  
- 竞态：Background 任务与 HTTP 重试并发触发同一 job，两次都通过 `get_job` 读到 `processing_slot_yolo`，但只有一个真正跑，另一个被短路。  
- 仍存在的薄弱点：DB 读 → 写 status 之间有 TOCTOU 窗口；理想做法是 `UPDATE ... WHERE status IN (...) RETURNING` 的原子 CAS。

**7. 重构驱动力 & 拆分原则**
- 旧 `pipeline_service.py` 单文件上千行，YOLO 加载、推理、OCR 融合、状态机、Excel 落库都堆一起。  
- 拆分原则：稳定 vs 易变分离——`pipeline.py` 只留编排（状态机、日志），YOLO runner / 检测 pipeline / excel_export 各成模块。  
- 文档依据：[docs/REFACTORING_PLAN.md](file:///c:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/docs/REFACTORING_PLAN.md)。

**8. AppContext 是不是上帝对象**
- 是的，14 个字段+3 个懒加载 client。  
- 短期可接受（dataclass 无方法污染）。  
- 多租户化时拆：`TenantContext` + `InfraContext`，并引入 `TenantScope` 依赖注入。

## 三、配置 & 环境

**9. YAML + 环境变量分层**
- 静态/非敏感（模型路径、阈值、目录名）→ YAML，便于版本化 review。  
- 凭据/多环境差异 → 环境变量，便于 secret manager 注入。  
- 生产日志脱敏：`log_startup_summary` 里 password `_mask` 为 `***`；生产打印 DB host/MQ host 不打密码。  
- 进阶：可考虑结构化日志（JSON）+ OpenTelemetry，让敏感字段在采集端就 redact。

**10. 空目录保护**
- 代码在 [config.py:120-130](file:///c:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/backend/app/core/config.py#L120-L130)：解析后的 storage_root 若空，自动回退到 `backend/data/runtime_data`。  
- 踩坑场景：运维把 STORAGE_ROOT_DIR 指向新挂载点但忘记 rsync 历史数据 → 历史任务列表正常但 ROI/裁剪图全 404 → 用户看到"明明有任务却没图"。  
- 兜底让"找数据"和"读数据"在过渡期保持可用。

**11. production 禁用 DEBUG**
- 防止日志里泄露：完整堆栈 / 用户输入 / 内部路径 / 模型 prompt。  
- 合规方案：临时调试可以走 **旁路文件日志**（独立 logger 单独路径，事后审计删除），或本地调试副本。

## 四、数据库 & 持久化

**12. PostgreSQL vs MySQL + schema**
- 选 PG：`ON CONFLICT ... DO UPDATE` 幂等写、JSONB、CTE、窗口函数、`gen_random_uuid()`、`RETURNING`。  
- schema 选择：`cabinet_extra` 与其他业务表隔离，未来可独立 backup/restore/授权。  
- DDL 协作：当前用文档化迁移脚本（`docs/DB_MIGRATION_*.md`）+ `init_db()` 启动期 ALTER。痛点是没有版本号。

**13. detection_id 生成**
- `app.utils.build_detection_id`：`{job_id}_{slot_id}_{idx}` 拼接 + 哈希，控制在 64 字符内。  
- 选它作为唯一键的原因：跨 (job_id, slot_id, idx) 三元组天然唯一 + 便于"按 job 范围扫"。

**14. 启动期 ALTER TABLE 的风险**
- 不认可用于正式生产。多 worker 并发启动时可能死锁；  
- 长事务 / 大表 ALTER 会持锁阻塞查询；  
- 没有版本号，无法回滚；  
- 替代：Alembic，迁移与启动解耦，dry-run 校验，DDL 与 ORM 同 PR review。

**15. SQLAlchemy + psycopg2 双驱动**
- 现状：ORM 走 `ctx.session()`（写明字段、走 ORM 类型映射），高吞吐/复杂查询走原生 `text()` + `executemany`。  
- 分工：业务新增/修改用 ORM 拿到对象便利；明细 upsert（`bulk_upsert`）走原生 `INSERT ... ON CONFLICT` 拿批量性能。  
- 不统一是对的。

**16. pool 参数**
- `pool_size=3 max_overflow=2 = 5/进程` × (3 后端 + 1 consumer) = 20，远低于 PG 默认 100，留出余量给 DBA / ETL / 其他应用。  
- `pool_pre_ping=True`：每次 checkout 发 `SELECT 1`，防止连接被中间网络设备 / PG 服务端主动断开后"拿着死连接"第一次执行才报错。代价是每次 checkout 多一次轻量 RTT。  
- 可关闭的场景：内网直连 + 短连接 + 强保证 `pool_recycle=1800`。

**17. PG 连接打爆**
- 多 worker + 压测 + 长事务 → 真可能。  
- 熔断：用 `psycopg2.pool.ThreadedConnectionPool` 之外，业务侧加重试 + 降级（MQ 入队失败 → 同步路径 fallback）；监控 `pg_stat_activity` 告警阈值。

## 五、Redis & 缓存

**18. cache-aside 降级 + 击穿**
- `redis_client.create_redis_client` 失败返回 None；调用方用 `if redis:` 判空降级直连 PG。  
- 击穿风险：映射表缓存 miss 时所有请求都打到 PG——目前映射表行数小（<1000），PG 完全扛得住；高 QPS 场景可加 `SETNX` 单飞锁。

**19. slot_common_code_cache 为何不存 DB**
- 临时上下文：MQ consumer 检测时算出"该仓位的公共仓号"，下游 mapping 阶段需要；写 DB 太重 + 跨进程共享需要低延迟。  
- 失效场景：用户改 slot_review → 缓存应失效。当前是 TTL + 显式 put（无主动 invalidate）。

**20. 缓存一致性**
- 当前是"DB 改 → 重启或等 TTL"。  
- 风险：审核阶段改了 mapping_key 但 Redis 还是旧值 → 后续识别走错映射。  
- 改进：mapping CRUD 接口里同步 `DEL` 对应 Redis key。

## 六、MQ & 异步化

**21. MQ 真正收益 & 单仓位不同步**
- 收益：HTTP 入队立即返回 + 独立 consumer 可水平扩展 + 不阻塞 Web 进程。  
- 单仓位不走 MQ：单次 LLM 调用 < 5s，用户期望同步看到结果；入队反而引入"轮询 task 状态"复杂度。

**22. 三处并发对齐**
- `prefetch_count=4`：MQ 端单 consumer 同时未 ACK 消息数。  
- `MQ_DETECT_WORKERS=8`：consumer 进程内 ThreadPoolExecutor 大小（默认 8）。  
- `detect_multiple_slots(batch_size=4)`：HTTP 路径 async gather 的并发上限。  
- 关系：`prefetch ≥ workers ≥ batch_size`，避免"消息已收但 worker 不够"导致 ACK 延迟。

**23. 重试退避 1/4/16**
- 指数退避基数 1s，乘数 4：1s, 4s, 16s，最长等 21s 内放弃。  
- 选 4 而不是 2：避免在豆包短时故障（~5s）下与下游重试周期共振。  
- "至少一次"去重：consumer 端 `mark_succeeded` 是幂等的（`ON CONFLICT (detection_id) DO UPDATE`），redelivery 也只是覆盖写，不会重复扣豆包配额。  
- 真正的浪费在 API 调用本身——所以"终态短路"是关键（task 已 succeeded/failed 直接 ACK）。

**24. DLX + 主队列 v2 & DLXPreconditionFailed 直接退出**
- 旧队列 `component.detect.queue` 无 `x-dead-letter-exchange`，与 v2 不冲突；v2 启动期 declare 时若已存在但参数不匹配 → PRECONDITION_FAILED。  
- fallback 不可行：继续启动 consumer 会无限死循环 declare。直接退出 + 给"一键恢复命令"（HTTP API 或 rabbitmqctl）是唯一正确做法。

**25. 幂等**
- producer：每条消息 `task_id = uuid`，写入 `component_detection_tasks` 表做唯一键。  
- consumer：(a) `get_by_task_id` 终态短路 (b) `bulk_upsert(detection_id)` ON CONFLICT 幂等 (c) JSON 落盘按 slot_id 增量 (d) Redis slot_common_code put-覆盖。

**26. ThreadPoolExecutor + run_in_executor**
- 因为 LLM 客户端是同步 `OpenAI` SDK，在协程里直接 `client.chat(...)` 会阻塞事件循环。  
- 用 `loop.run_in_executor(executor, fn)` 把同步调用丢到线程池，await 不阻塞 loop。  
- 真正的优化是用 `AsyncOpenAI` 全程 await（已经在 batch_async 改造中做了一部分，consumer 尚未切）。

## 七、YOLO / 模型推理

**27. 推理不放 Web 进程**
- 推理慢（CPU 上 1 张图几秒、GPU 上也几十 ms），同进程内会卡 HTTP event loop。  
- 当前用 `BackgroundTasks` 在同进程内跑——妥协方案，CPU 密集 + 长任务会把 worker 占满。  
- 演进：长任务（>30s）应该走 MQ + 独立推理 worker。

**28. FORCE_CPU + WinError 126**
- Windows 下 `mkl` 包把 `mkl_intel_thread.1.dll` 等装到 `.venv\Library\bin`，不在默认 DLL 搜索路径。  
- PyTorch CPU 版依赖这些 DLL → 找不到 → `OSError: [WinError 126]`。  
- 修法：[main.py:95-108](file:///c:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/backend/app/main.py#L95-L108) 在 import torch 前把 `.venv\Library\bin` 加入 `PATH` + `os.add_dll_directory`。  
- 原理：Windows DLL 搜索顺序（safe DLL search mode）默认从 PATH/KnownDLLs 当前目录顺序查找；`add_dll_directory` 是显式注册。

**29. YOLO 模型加载策略**
- 当前是首次推理时懒加载（ultralytics `YOLO("path")`）。  
- 冷启动耗时：CPU 上 YOLOv8 加载 3-5s，GPU 上 1-2s。  
- 改进：启动期在 lifespan 事件里预热到内存。

## 八、豆包 / LLM 集成

**30. OpenAI 兼容适配**
- 豆包提供 OpenAI 兼容 endpoint；用 `openai.OpenAI(base_url=DOUBAO_BASE, api_key=...)`。  
- 不兼容点：图片字段用 `image_url` + base64 字符串；tool_call 不支持；response_format 限制；模型名映射 (`doubao-seed-2-0-mini-260215`)。

**31. 自研 `parse_llm_json` 而不用 json_repair**
- 库依赖：内部部署不希望引入额外三方库（合规/审计）。  
- 业务可控：5 步策略贴合实际错误模式（代码块、注释、末尾逗号、首 JSON 切片）。  
- 失败可见：抛 `LLMJSONParseError` 让上层决定重试/降级；json_repair 会"尽力"修复，可能掩盖模型问题。

**32. JSON 顶层是数组**
- 当前 `parse_llm_json` 强制要求 `dict`，否则抛错。  
- 业务侧 100% 期望对象（要拿 `components` / `results` 字段）。  
- 实际很少见——LLM 严格按 prompt 返回时不会越界。

**33. top_left_corner 回退链 + is_fallback**
- LLM 偶发不返回或返回非规范值（如 "1"、"A1"），业务要求 `#数字字母` 格式。  
- 回退链：`top_left_corner` 不规范 → 用 `id_text`；仍不规范 → 用 `slot_common_code`（该仓位公共仓号）。  
- `is_fallback=True` 让下游精准识别"无独立仓号的元件"：当元件 top_left_corner = slot_common_code，说明它是仪表/指示灯（共享仓号），应过滤掉。

**34. 样式变体挑选**
- 4 种合法 style：`白底红字` / `白底黑字` / `红底白字` / `黑底白字`。  
- `extract_style_keywords` 从文本里抽关键词集合（实心/空心/白底/红字…）。  
- `resolve_style_variant`：在映射表里查 LLM 返回的母线标识（L1/L2/L3），挑出含样式关键词的候选；再用线索文本匹配哪个具体样式。  
- 归一化索引：把映射表所有 key 预处理成 `{normalized_key: original_key}` 字典，避免每次比对都做 case/空格规整。

**35. LLM 限流/降级**
- 当前：失败抛错 → 任务 `failed` 入 DLQ，运维 requeue 或丢弃。  
- 没有自动降级到"本地规则匹配"链路；如果做，是合理的工程化方向：LLM 失败 → 走 mapping 表精确匹配 + 正则兜底（接受识别精度下降）。

## 九、Excel 导出 / 业务规则

**36. 导出前再规整的原因**
- 库内值是"原始值"，规整在导出阶段做，可以让数据可追溯、可回放。  
- 改了规整规则（比如新的 simplify 规则）不用回写库。  
- 代价：每次导出都重算，性能成本可忽略（一次任务几千行）。

**37. line1-line4 匹配**
- 精确匹配：`specification` 字符串 == 映射表 key → 取该行 line1-4。  
- 模糊匹配：忽略大小写/空格/全半角后匹配。  
- 数值替换：识别 "100A" 但映射表只有 "100mA" → 抽取数字 + 单位 → 在同数值集合里找匹配。  
- 文档参考：[config/元件映射表.md](file:///c:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/config/元件映射表.md)。

## 十、可观测性 / 运维

**38. 两套日志分工**
- **运行时日志**（`logs/app.log`）：所有 `logger.info/warning/error` 输出，**全量**、含堆栈、按天轮转 30 天。用于排查"服务为什么崩"。  
- **业务日志**（`cabinet_extra.job_logs`）：**仅 stage 级**（pipeline 阶段、MQ 任务状态、检测 start/done/failed），用于回溯"这个 job 走到哪一步"。  
- 不合并的原因：业务日志需要按 job_id 聚合查询 + 跨进程共享，文件日志做不到；反之，全量堆栈放进 job_logs 表会爆。

**39. 自研 SafeTimedRotatingFileHandler**
- 标准库 `TimedRotatingFileHandler` 在 Windows 上 `doRollover` 用 `os.rename`，文件被占用时直接抛异常并**断开流**，后续写入静默丢失。  
- 自研版 `doRollover` 失败时调用 `self._open()` 重建流 + `emit` 失败时也重建一次。  
- 替代：`concurrent-log-handler`（`ConcurrentRotatingFileHandler`）基于 `RenameOnRelease` 更稳，但引入三方依赖。  
- 当前自研更可控，且逻辑简单（<50 行）。

**40. 前端展示 job_logs**
- 加 `GET /api/jobs/{job_id}/logs?level=&step=&page=&size=`。  
- 分页按 `id DESC` + 时间窗；前端虚拟滚动（上千条）。  
- 权限：仅 job 创建者可见，或加 `viewer` 角色。

**41. /api/health 刷屏**
- 当前：在 uvicorn.access logger 上挂 `Filter` 直接丢弃该 path。  
- 更体系化：nginx `limit_req zone=health burst=5 nodelay`；或在网关侧只放行 `/api/health` 走 LB。

**42. 卡住主动告警**
- 暂无。  
- 改进：(a) component_detection_tasks 表里 `updated_at` 超过阈值（比如 10 分钟 status 仍是 running）→ 监控告警；(b) pipeline 关键阶段超时 watchdog。

## 十一、代码质量 / 工程化

**43. 决策记录**
- 当前通过 **docstring / 模块注释 / 提交信息** 沉淀（如 log.py 的"按用户决策本次只恢复写库能力、不新增 API"）。  
- 缺失：结构化 ADR（`docs/adr/0001-no-http-api-for-job-logs.md`）。  
- 改进：建立 `docs/adr/` 目录 + 模板（背景/决策/后果/备选）。

**44. 为什么不走 Pydantic 校验**
- repository 层只做"原子 SQL + 字段归一"，不接触 schema；service 层才构造 Pydantic 对象。  
- 好处：repository 可被多种 schema 复用（前后端、批处理、迁移脚本）。  
- 数据契约保证：service 层 + ORM + DB CHECK 约束 + repository 的 `_truncate/_normalize` 四重防护。

**45. 缺 pytest**
- 当前 `_test_slot.py` 是脚本式 smoke test。  
- 补测试优先级：(1) `llm_json_parser` 五种边界用例（已成型、自研核心）；(2) `pipeline` 状态机 in_flight 短路；(3) repository `bulk_upsert` 幂等；(4) DLX 一键恢复命令路径。  
- 引入 pytest + pytest-asyncio + httpx AsyncClient。

**46. _verify*.py 散落根目录**
- 历史遗留的临时验证脚本，未清理。  
- 应当 (a) 移到 `backend/scripts/` (b) 加 `__main__.py` 支持 `python -m scripts.verify_xxx` (c) 长期没用的删掉。

## 十二、性能 & 容量

**47. 豆包限流 & 429**
- 当前**未做主动限流**，依赖豆包侧返回 429 后 retry。  
- 100 仓位全并发：理论 100 路 in-flight，触发限流概率高。  
- 改进：semaphore 上限 + 滑动窗口 + 429 时指数退避 + `X-RateLimit-Remaining` 监听。

**48. 8 → 16 worker 线性增长**
- 不一定线性。瓶颈往往在：  
  - **豆包侧限流**（最快瓶颈）  
  - **网络带宽**（单图 base64 ~ 几百 KB × 16 路）  
  - **CPU 密集预处理**（PIL 解码、resize）  
- 实测应在 1.5-2x 之间，再多边际收益为零。

**49. 1000 仓位 SLO**
- 假设 1 仓 5s、8 路并发：1000 / 8 × 5 = 625s ≈ 10 分钟（LLM）+ YOLO 30s + 审核 + Excel ≈ **15-20 分钟**。  
- 当前架构可扛但**没有余量**：(a) consumer 单点；(b) PG 写放大；(c) 豆包限流风险。  
- 改进方向：多 consumer 水平扩展 + DB 批量 insert 优化 + 豆包并发协商。

## 十三、安全 & 边界

**50. sanitize_token 实现**
- 白名单字符：`[A-Za-z0-9_-]` + 长度上限。  
- 不在白名单的全部替换为 `_`，防止 `../`、空字符、unicode 控制字符。

**51. SQL 注入审计**
- 全部走 `text("... :param")` + `session.execute(sql, params)`，bind param 防注入。  
- 静态扫描：`grep -rn 'f"SELECT\|f"INSERT\|format.*SELECT' backend/` 应为空。

**52. 开发开关审计**
- 已知开关：Swagger（已按 env 控制）、CORS（已控制）、DEBUG 日志（已降级）、MQ（默认关）。  
- 待审计：旧版 API 兼容 shim、`PIPELINE_MODE=mock` 是否要关、ESB/管理端点是否暴露。

## 十四、前端

**53. 轮询 1.8s + 协议选择**
- 1.8s 是经验值：人眼可感知延迟 ~ 200ms，1.8s 既不太激进也不让用户干等。  
- 轮询 vs SSE vs WS：状态变更频率不高（job 阶段转换几次/分钟），轮询最简；SSE 适合推送通知；WS 投入产出比低。

**54. 多视图同步**
- Pinia 单 store → 所有视图订阅同一个 reactive 引用；只要某处改 store，其他视图自动重渲染。  
- 风险：长任务大对象（component_summary 几 MB）共享引用会触发全量响应；可考虑 `shallowRef` + 按需 fetch。

## 十五、协作 & 流程

**55. 接口契约变更**
- 当前**无契约测试**，靠人工同步。  
- 改进：(a) OpenAPI schema 自动生成 TS 类型 (`openapi-typescript`)；(b) 后端改 schema 时跑契约测试 fail 提醒前端；(c) 主版本号 + 兼容期。

**56. 不用 Alembic**
- 历史包袱：项目早期直接 SQLAlchemy `create_all`；后用文档化迁移脚本。  
- 演进路径：保留当前 DDL 文档做"业务变更说明"，引入 Alembic 做"自动迁移 + 回滚"，两者并行 1-2 个版本后切到 Alembic 主导。

---

> 注：本答卷为基于当前代码 + 业务背景的"理想回答"参考；候选人应结合自己实际实现深度作答，并诚实标注"这块我们目前是这样做的/这块我们还没做"。  
> 部分问题（如 35/47/49）超出当前实现范围，回答时应**承认现状 + 给出演进思路**，比硬编实现细节更可信。