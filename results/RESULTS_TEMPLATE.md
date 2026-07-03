# 评测结果（填数模板）

> resolved rate 需在子集上实际运行得出（不可臆造）。跑完 `python -m eval.run_eval` 后，把下面的占位替换成实测结果。
> 每条实例的完整轨迹见 `traces/`，逐条结果见 `results/eval_results.jsonl`。

## 控制变量

| 变量 | baseline | 实验组(主+Subagent) |
|------|----------|--------|
| 模型 | DeepSeek (deepseek-chat，经 AIHubMix) | **同左** |
| 架构 | 单 Agent（`eval/baseline.py`，对齐 mini-swe-agent） | 主 + 4 Subagent |
| 子集 | 相同 | **相同** |
| 判分 | SWE-bench harness + Docker（FAIL_TO_PASS/PASS_TO_PASS） | **同左** |

## 全集 / 子集 resolved rate

| 范围 | n | baseline resolved | subagent resolved | Δ |
|------|---|---|---|---|
| 单条 demo (psf__requests-1142) | 1 | ✅ true (1064 字符) | ✅ true (731 字符) | 0（简单任务，两者都解，符合预期） |
| 复杂子集 | _N_ | _待填_ | _待填_ | _待填_ |

> 参考：官方 mini-swe-agent + 强模型在 SWE-bench Verified 的公开 resolved rate 约 30–40%
> （注：更高数字通常对应特定强配置/子集，引用时务必标注条件）。

## 失败原因分布（基于 ExecutionTrace 回溯）

| 失败环节 | 出现次数 | 说明 |
|------|---|---|
| 定位错（Explorer 找错文件） | _待填_ | 探索未命中 |
| 补丁错（Coder 改错） | _待填_ | 改对位置但逻辑错 |
| 审查漏（Reviewer 误 PASS） | _待填_ | 放行了错误补丁 |
| 测试判错 / 环境问题 | _待填_ | 本地 vs 沙盒差异 |

## token / 延迟开销（多 Agent 的代价）

| 指标 | baseline | subagent |
|------|---|---|
| 平均 input tokens | _待填_ | _待填_（预期更高） |
| 平均端到端耗时 | _待填_ | _待填_（预期更高） |

## 结论模板

- 全集平均：subagent resolved = _X%_ vs baseline _Y%_（_是否超越_）。
- 复杂子集：subagent 在「改动文件多 / 链路长」的任务上 _优势/持平/劣势_。
- 代价：subagent token ≈ baseline 的 _K_ 倍、耗时 ≈ _T_ 倍。
- 适用边界：__任务上 subagent 增益显著；__任务上协调开销超过收益。
