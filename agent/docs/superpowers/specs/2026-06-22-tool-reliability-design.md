# AniPet Agent 工具调用可靠性 —— 四层架构设计

> **日期**：2026-06-22  
> **状态**：已实现  
> **版本**：v1.0  

---

## 设计动机

### 问题诊断

AniPet v1.0 的工具调用存在以下可靠性缺陷：

1. **全部工具一次性加载**：22 个工具全部传给 `model.bind_tools()`，LLM 上下文被大量工具描述占据，干扰多 → 准确率下降
2. **缺少 CoT 强制**：LLM 直接输出 tool_calls，没有 forced thought 阶段 → 参数常常是错的
3. **校验不充分**：虽然 `@tool` 有 Pydantic args_schema，但错误发生时没有反馈给 LLM 重试
4. **没有人机交互确认**：`safety.py` 定义了 confirm 级别，但 `create_agent` 内置 ToolNode 直接执行，绕过了确认流程
5. **缺少错误回传闭环**：工具执行出错后只返回字符串，没有让 LLM 根据错误重试的机制

### 核心洞察

保证 Agent 调用工具可靠性，不是靠"写好 prompt"能解决的，而需要一套从定义到执行再到自愈的全链路体系：

> **可靠性 = 高质量的定义 × 严格的代码约束 × 闭环的反思重试机制**

---

## 架构设计

### 四层全景图

```
┌─────────────────────────────────────────────────────────────────┐
│ 第 1 层：结构化定义层（Structured Definition）                     │
│   职责：让模型不能"猜"参数格式                                     │
│   - JSON Schema 做强类型约束（类型/枚举/必填全部焊死）               │
│   - 工具描述像 prompt 一样优化（场景说明 + 边界条件）                │
│   - 集中式元数据注册中心（definitions.py）                         │
├─────────────────────────────────────────────────────────────────┤
│ 第 2 层：推理策略层（Reasoning Strategy）                          │
│   职责：让模型"想清楚"再调用                                       │
│   - CoT 思维链强制（调用工具前必须先输出 thought）                   │
│   - Few-shot 正确/错误示例（3 组）                                 │
│   - RAG 工具检索（只注入最相关的 ~8 个工具到 LLM 上下文）            │
├─────────────────────────────────────────────────────────────────┤
│ 第 3 层：执行护栏层（Execution Guard）                             │
│   职责：不让"不合格"的调用执行                                     │
│   - Pydantic 参数二次校验（不合法 → 拦截 + 错误回传）               │
│   - 高风险操作人机交互确认（confirm 级暂停执行，等用户确认）         │
│   - 禁止操作直接拒绝（blocked 级绝对不执行）                        │
├─────────────────────────────────────────────────────────────────┤
│ 第 4 层：自愈修复层（Self-Healing）                                │
│   职责：出错了能"自己修"                                           │
│   - 错误回传闭环（错误信息喂回 LLM → 修正参数重试，最多 2 次）      │
│   - 状态反思（"刚才拿到的结果真的解决用户问题了吗？"→ 不符合则重新规划）│
│   - 与 reflect 模式联动（5 维度深度审查）                          │
└─────────────────────────────────────────────────────────────────┘
```

### 中间件执行链

```
before_model:
  ToolRetrievalMiddleware → 筛选 top-K 工具
  SummaryMiddleware       → 管理对话上下文

wrap_tool_call:
  ToolGuardMiddleware     → Pydantic 校验 + 人机确认
  ErrorRecoveryMiddleware → 错误捕获 + 回传重试

after_model:
  ErrorRecoveryMiddleware → 注入反思提示

after_agent:
  SummaryMiddleware       → 保存对话摘要到 Store
```

---

## 各层详细设计

### 第 1 层：结构化定义层

**新增文件**：
- `tools/definitions.py`：22 个工具的元数据注册中心

**字段设计**：
```python
class ToolDefinition(TypedDict, total=False):
    name: str            # 工具唯一标识名
    category: str        # 分类：files/shell/desktop/system/web/rag/subgraph
    risk: str            # 风险等级：auto/confirm/blocked
    description: str     # 功能描述（写给 LLM 的说明书）
    usage_scenario: str  # 使用场景（什么时候该用、什么时候不该用）
    guardrail: str       # 边界条件（参数约束、副作用警告）
```

**增强内容**（`tools/schemas.py`）：
- `additionalProperties: false`：严格模式，拒绝额外参数
- 三段式描述：功能描述 → 使用场景 → 边界条件
- `get_tool_schemas_by_names()`：按名称筛选（配合 RAG 检索）

**设计理念**：
- 分离"定义"和"实现"
- 定义驱动下游：definitions → schemas 生成 → RAG 检索索引 → 安全策略

### 第 2 层：推理策略层

**新增文件**：
- `middleware/tool_retrieval.py`：RAG 工具检索中间件
- `tools/retriever.py`：BGE-M3 向量检索器

**CoT 强制 + Few-shot**（`agent_graph.py` 系统提示词）：
- 调用工具前必须先输出 thought（2-4 句）
- 3 组正确/错误示例：文件读取、复杂任务、工具选择权衡
- 错误回传处理指导
- 等待确认处理指导

**RAG 工具检索流程**：
```
启动时：22 个工具的综合描述 → BGE-M3 向量化 → 内存缓存
运行时：用户消息 → 意图提炼 → 向量检索 top-8 → 筛选注入
```

**兜底策略**：`read_file`、`run_shell`、`web_search` 始终包含

**为什么用中间件 + RAG 而不是硬编码分组？**
- 硬编码分组：静态映射，无法适应新的查询模式
- 多 Agent 路由：架构复杂，子 Agent 状态同步困难
- RAG 检索中间件：语义匹配 → 更智能、更灵活、更轻量

### 第 3 层：执行护栏层

**新增文件**：
- `middleware/tool_guard.py`：参数校验 + 人机确认中间件

**两道防护**：

1. Pydantic 参数二次校验（自动、无例外）：
   - 类型检查（str 不能传 int）
   - 必填检查（required 字段必须在）
   - 枚举检查（限制值不能传非法值）
   - 额外字段检查（`additionalProperties: false`）

2. 人机交互确认（风险驱动）：
   - `auto` → 直接放行
   - `confirm` → 暂停 → state 中设置 `pending_approval` → 前端弹确认框
   - `blocked` → 直接拒绝

**人机确认状态机**：
```
首次 confirm 工具调用
  → state["pending_approval"] = True
  → state["approval_tool"] = {name, input, risk}
  → 返回 "⚠️ 需要确认 [...]"

用户确认（前端写入 state["_approval_response"] = "approved"）
  → ToolGuardMiddleware 检测到确认
  → 放行执行

用户拒绝（前端写入 state["_approval_response"] = "rejected"）
  → 返回 "⛔ 用户取消了操作 [...]"
```

### 第 4 层：自愈修复层

**新增文件**：
- `middleware/error_recovery.py`：错误回传 + 状态反思中间件

**修改文件**：
- `modes/reflect.py`：增加第 5 维度"用户满足度"

**错误回传闭环**：
```
工具执行失败
  → ErrorRecoveryMiddleware 包装错误信息（含修正提示）
  → 注入到 LLM 上下文
  → LLM 看到错误，修正参数后重新调用
  → 最多重试 2 次（防止无限循环）
```

**错误类型与修正提示映射**：
| 错误类型 | 修正提示 |
|---------|---------|
| FileNotFoundError | 文件不存在，检查路径拼写和大小写 |
| NotADirectoryError | 指定路径不是目录 |
| ValueError | 参数值不合法，检查参数格式 |
| TypeError | 参数类型不匹配 |
| TimeoutError | 操作超时，缩小操作范围 |
| PermissionError | 权限不足，在用户目录内操作 |

**状态反思**（after_model）：
- 工具执行完成后自动注入反思提示
- "刚才拿到的结果真的解决了用户的问题吗？"
- 引导 LLM 评估结果质量，不够则继续调用工具

---

## 文件变更清单

### 新增文件（6 个）

| 文件 | 层级 | 职责 |
|------|------|------|
| `tools/definitions.py` | 第 1 层 | 22 个工具的元数据注册中心 |
| `tools/retriever.py` | 第 2 层 | BGE-M3 工具向量检索器 |
| `middleware/tool_retrieval.py` | 第 2 层 | RAG 工具检索中间件 |
| `middleware/tool_guard.py` | 第 3 层 | Pydantic 校验 + 人机确认中间件 |
| `middleware/error_recovery.py` | 第 4 层 | 错误回传 + 状态反思中间件 |
| `docs/superpowers/specs/2026-06-22-tool-reliability-design.md` | — | 本设计文档 |

### 修改文件（7 个）

| 文件 | 变更内容 |
|------|---------|
| `agent_graph.py` | CoT 强制 + Few-shot 系统提示词、四层中间件链、AniPetState 扩展 |
| `tools/schemas.py` | 增强 JSON Schema（additionalProperties: false、三段式描述） |
| `tools/collection.py` | 新增 `get_tools_by_names()` 按名批量筛选 |
| `middleware/__init__.py` | 导出 4 个中间件 |
| `modes/reflect.py` | 增加第 5 审查维度"用户满足度" |
| `DEVELOPMENT_GUIDE.md` | 新增第 15-16 节（四层架构 + RAG 工具检索） |
| `README.md` | 更新架构描述、决策表、中间件、状态、演进表 |

---

## 设计权衡

### 为什么用中间件而不是独立节点？

- 中间件是 LangChain v1.0 的原生扩展点，不需要修改 create_agent 的内部图结构
- 中间件有明确的生命周期钩子（before_model、wrap_tool_call、after_model、after_agent）
- 中间件可以组合和排序（执行顺序由 middleware 列表顺序控制）
- 中间件可以共享状态（通过 state dict），不需要在节点间通过边传递数据

### 为什么 RAG 检索而不是 LLM 自己选择？

- LLM 的上下文窗口有限，22+ 个工具描述可能占用 3000+ tokens
- LLM 的注意力会随上下文增长而衰减（"Lost in the Middle" 问题）
- RAG 检索是确定性的（向量相似度），不消耗 LLM Token
- 检索结果可缓存（相同意图复用上次结果）

### 为什么最多重试 2 次？

- 第 1 次重试：修正简单错误（拼写、格式、参数类型）
- 第 2 次重试：尝试替代方案（换一个工具、换一种参数组合）
- 第 3 次及以上：大概率是 LLM 能力边界问题，重复调用浪费 Token
- 2 次重试后强制返回结果，避免无限循环
