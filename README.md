# 基于 Subagent 架构的协作式 Coding Agent

> 一主四从（Orchestrator + Explorer/Coder/Reviewer/Tester）的协作式 Coding Agent，
> 覆盖「定位—实现—审查—验证」全流程，在 **SWE-bench Verified** 上与单 Agent 基线做
> 控制变量评测，分析多智能体架构的增益与代价。

本仓库为该系统的完整工程实现与 SWE-bench 评测代码。

---

## 一、系统架构

### 1.1 一主四从

| 角色 | 类型 | 职责 | 独立上下文的价值 |
|------|------|------|------------------|
| **Orchestrator** | 主 Agent | 任务拆解、Handoff 调度、汇总 | 唯一持有全局上下文 |
| **Explorer** | Subagent | grep/read 定位相关代码 | 探索脏活在独立上下文，不污染主线 |
| **Coder** | Subagent | `str_replace` 生成最小补丁 | 隔离实现细节 |
| **Reviewer** | Subagent | 审查补丁，可打回 | 独立视角对抗 Coder |
| **Tester** | Subagent | 跑测试判定 resolved | 独立判定，避免自证通过 |

### 1.2 两种调度方式

- **编排闭环模式**（`core/handoff.py::run_subagent_pipeline`，**评测默认走这条**）：
  程序化驱动 `Explorer → Coder ⇄ Reviewer(打回重做) → Tester`，带**重试上限**与
  **超时降级**，确定性、可复现，形成「审查未通过—回退实现—再次验证」的迭代闭环与容错。
- **自动 Handoff 模式**（`roles/orchestrator.py::build_orchestrator`）：
  Orchestrator 通过 `handoffs=[...]` 把 4 个 Subagent 注册为可转交对象，由模型在推理时
  自主决定何时转交——忠实于 openai-agents SDK 的 Handoff 机制。

### 1.3 协作流程

```
Issue
  → Orchestrator
  → Explorer   (独立上下文，只回结论: 文件路径 + bug 定位)
  → Coder      (str_replace 落地最小修复)
  → Reviewer   (对抗审查: VERDICT PASS/REJECT)
       │  REJECT → 回退 Coder 重做（受 MAX_REVIEW_RETRIES=3 约束）
  → Tester     (跑 FAIL_TO_PASS，判 RESOLVED YES/NO)
  → 最终补丁（仓库 git diff）
```

---

## 二、核心机制

1. **上下文隔离（Explorer）**：Explorer 在独立上下文里大量 grep/read，只把「相关文件 + bug
   定位」结论交回主线，主线上下文始终保持精炼（解决单 Agent 探索撑爆上下文）。
2. **对抗审查（Reviewer）**：Reviewer 是独立 Agent、**无工具、不碰代码库**，只基于 diff 与
   issue 做纯推理审查；打回则回退 Coder，形成迭代闭环（打破「自己写自己审」的盲区）。
3. **编排闭环与容错**：`MAX_REVIEW_RETRIES`（审查打回上限，防死循环）+ `STAGE_TIMEOUT_S`
   （单阶段超时降级）+ 阶段级**重试**（对工具幻觉/限流/网络抖动等瞬态错误重试，`MaxTurnsExceeded`
   不重试直接降级）。解决多智能体常见的空转、不收敛、上下文丢失。

---

## 三、项目结构

```
Coding-agentZ/
├── roles/                  # 一主四从的角色定义
│   ├── orchestrator.py     # 主 Agent：任务拆解 + Handoff 调度 + 汇总
│   ├── explorer.py         # Subagent：代码定位（只读工具）
│   ├── coder.py            # Subagent：str_replace 最小补丁
│   ├── reviewer.py         # Subagent：对抗审查（无工具，纯推理）
│   └── tester.py           # Subagent：测试验证
├── tools/
│   ├── _repo_ops.py        # 工具纯函数实现（单一事实来源）
│   ├── repo_tools.py       # @function_tool 包装（OpenAI 协议）
│   └── mcp_servers.py      # FastMCP 包装（MCP 协议，纯 Python，无需 Node）
├── core/
│   ├── config.py           # DeepSeek(经 AIHubMix)/重试/超时 配置 + RunContext
│   ├── handoff.py          # 编排闭环（Explorer→Coder⇄Reviewer→Tester）+ 容错
│   └── trace.py            # ExecutionTrace 记录（落盘 JSON）
├── eval/
│   ├── subset.py           # SWE-bench 加载 + 复杂子集筛选 + 单条选取
│   ├── baseline.py         # 单 Agent baseline（对齐 mini-swe-agent）
│   ├── grade.py            # Docker 沙盒判分（Windows 经 WSL2 跑 harness）
│   ├── repos.py            # 代码库克隆 + 复位到 base_commit
│   └── run_eval.py         # 评测主循环（baseline vs subagent，控制变量）
├── baselines/
│   └── crewai_proto.py     # CrewAI 早期原型（迁移对照，对应责任描述①）
├── run_one.py              # 跑单条 issue 的入口（端到端 demo）
├── .env / .env.example     # DeepSeek/AIHubMix 配置（.env 已 gitignore）
└── requirements.txt
```

---

## 四、技术栈

| 类别 | 选型 | 用途 |
|------|------|------|
| 语言 | Python 3.11 | — |
| Agent 框架 | **openai-agents** SDK | Agent / Runner / `@function_tool` / Handoff |
| 大模型 | **DeepSeek**（经 AIHubMix 的 OpenAI-Compatible 接口） | 统一基座（控制变量） |
| 协议 | **MCP**（FastMCP，纯 Python）+ OpenAI function-calling | 工具双协议暴露 |
| 评测 | **SWE-bench Verified**（500 道） | 真实 issue 修复基准 |
| 判分 | swebench harness + Docker（WSL2） | FAIL_TO_PASS/PASS_TO_PASS 沙盒判分 |

**工具调用方案**：用 openai-agents SDK 原生的 `@function_tool`（OpenAI function-calling 协议），
同一套工具实现再用 **FastMCP** 以 MCP 协议二次暴露（`tools/mcp_servers.py`，纯 Python、无需
Node）。Explorer 可经 `MCPServerStdio` 连接该 MCP 服务（USE_MCP 路径），实现文件系统/检索/命令行工具的 MCP 统一接入。

---

## 五、环境准备

```bash
# 0) 用 uv 装 Python 并建 venv（无需管理员）
uv python install 3.11
uv venv --python 3.11 .venv

# 1) 装依赖
uv pip install --python .venv/Scripts/python.exe -r requirements.txt

# 2) 配置 .env（复制 .env.example，填 AIHubMix key + base_url）
cp .env.example .env
#   DEEPSEEK_API_KEY=sk-...
#   DEEPSEEK_BASE_URL=https://aihubmix.com/v1   # 经聚合调用 deepseek-chat
#   DEEPSEEK_MODEL=deepseek-chat

# 3) GitHub 访问（国内必做）：让 git 走本地代理
git config --global http.proxy  http://127.0.0.1:7890
git config --global https.proxy http://127.0.0.1:7890
```

**判分（可选，需 Docker）**：本机 Windows 上 Docker Engine 已在 WSL2(Ubuntu-22.04) 内运行；
swebench harness 只能在 Linux 跑（依赖 unix-only 的 `resource` 模块），故判分经 WSL2 执行：

```bash
# 在 WSL2 内装一次 swebench（harness 依赖）
wsl -d Ubuntu-22.04 -- bash -lc "pip3 install --user swebench"
```

---

## 六、快速开始：跑单条 issue（端到端）

```bash
.venv/Scripts/python.exe run_one.py --repo psf/requests --idx 0 --no-grade
```

产出：
- `results/patch__<instance>.diff` —— 系统生成的补丁（仓库 git diff）
- `traces/subagent__<instance>__*.json` —— 完整 ExecutionTrace（各阶段输入/输出/耗时/token/重试）

### 实测结果（psf__requests-1142，Docker 权威判分）

端到端跑通，并由 SWE-bench 官方 harness 在 Docker 沙盒判分（FAIL_TO_PASS 全过 + PASS_TO_PASS 不退化）：

| 架构 | 补丁大小 | 审查闭环 | **resolved** |
|------|---------|---------|------------|
| 主 + 4 Subagent | 731 字符（最小 `str_replace`） | code→review(REJECT)→code→review→code→review，命中重试上限 | ✅ **true** |
| 单 Agent baseline | 1064 字符 | 无（单上下文自写自审） | ✅ true |

- **Explorer**（独立上下文）→ 精准定位到 `requests/models.py:390-395` 的 `prepare_content_length`。
- **Coder** → `str_replace` 外科手术式修改，与 gold 改的是**同一函数、同一根因**（函数开头无条件
  `self.headers['Content-Length']='0'`）。
- **Reviewer** → 对抗审查生效，给出 `VERDICT` + 正确性/副作用/规范四要点理由。
- 判分明细：`test_no_content_length`(FAIL_TO_PASS) 通过；5 个 PASS_TO_PASS 全部不退化。报告见
  `results/logs/run_evaluation/.../report.json`。

> **观察**：本例为「单函数、描述清晰」的简单任务，两种架构均能解决。多智能体架构的增益预期
> 体现在改动文件多、定位链路长的复杂任务上——这类任务的统计性对比见 §七（`run_eval --subset N`
> 在复杂子集上跑，结果记录于 `results/RESULTS_TEMPLATE.md`）。


---

## 七、评测（控制变量）

```bash
# 单条：baseline vs subagent，含 Docker 判分
.venv/Scripts/python.exe -m eval.run_eval --repo psf/requests --idx 0

# 复杂子集 N 条
.venv/Scripts/python.exe -m eval.run_eval --subset 10
```

控制变量：**相同子集 + 相同模型(DeepSeek) + 相同 Docker 判分**，唯一变量是 Agent 架构。
判分定义：补丁使 `FAIL_TO_PASS` 全过且 `PASS_TO_PASS` 不退化。结果落 `results/eval_results.jsonl`。

> resolved rate 需在子集上实际运行得出（记录模板见 `results/RESULTS_TEMPLATE.md`）。
> 预期：全集平均未必超过单 Agent 基线；在复杂子集上多智能体架构有相对优势；
> 「在哪些任务上增益、哪些任务上反而引入开销」本身就是有价值的分析结论。

---

## 八、关键设计决策

- **为什么 openai-agents 而非 CrewAI**：CrewAI 对等角色在代码任务里上下文耦合、通信开销大、
  回退闭环需自行实现；Agents SDK 的 Handoff 原生支持「主控自主转交 + 独立上下文 + MCP」，控制更细。
- **为什么一主四从**：刚好覆盖「定位—实现—审查—验证」全流程，无冗余；角色再多，Handoff 协调
  与 token 开销会吃掉收益。
- **为什么所有 Subagent 用同一模型**：控制变量——评测对比的是「架构差异」，模型必须统一，
  跨模型会引入能力差异、污染结论。
- **多 Agent 的代价**：① token 与延迟翻倍（每个 Subagent 独立上下文）；② 同模型对抗审查的增益
  不如跨模型（盲区可能重叠）；③ 简单任务上协调开销可能超过收益。因此本项目不主张「多 Agent
  一定更好」，而是分析其适用边界。
