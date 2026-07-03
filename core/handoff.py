"""编排闭环与容错。

run_subagent_pipeline：
  Explorer(定位) → Coder(补丁) → Reviewer(审查) ──打回──┐
                          ↑                              │
                          └──────── 受 MAX_REVIEW_RETRIES 约束
                        → Tester(验证) → resolved?

容错策略：
- 重试上限 MAX_REVIEW_RETRIES：Reviewer 打回后回退 Coder 重做，超限则不再重做，
  输出「当前最优解」（降级，不死循环）。
- 超时降级 STAGE_TIMEOUT_S：单个 Subagent 超时则记录并跳过该阶段，尽力产出补丁。
上下文隔离：每个 Subagent 由 Runner 独立运行，各自独立上下文，只把结论字符串
交回本编排层（主线）。
"""
from __future__ import annotations

import asyncio
import re
import time

from agents import Runner

from roles.orchestrator import build_all_agents
from core.config import MAX_AGENT_STEPS, MAX_REVIEW_RETRIES, STAGE_TIMEOUT_S, RunContext
from core.trace import ExecutionTrace
from tools.repo_tools import git_diff, reset_repo


# ---------- 判定解析 ----------
def parse_verdict(text: str) -> str:
    """Reviewer 输出 → 'PASS' | 'REJECT' | 'UNKNOWN'。"""
    m = re.search(r"VERDICT:\s*(PASS|REJECT)", text or "", re.IGNORECASE)
    return m.group(1).upper() if m else "UNKNOWN"


def parse_resolved(text: str) -> bool | None:
    """Tester 输出 → True/False/None(未知)。"""
    m = re.search(r"RESOLVED:\s*(YES|NO)", text or "", re.IGNORECASE)
    if not m:
        return None
    return m.group(1).upper() == "YES"


# ---------- 单阶段运行（带超时降级）----------
async def _run_stage(agent, prompt: str, trace: ExecutionTrace,
                     stage: str, attempt: int, max_turns: int = MAX_AGENT_STEPS,
                     retries: int = 2) -> tuple[str, bool]:
    t0 = time.time()
    last_err = ""
    for trial in range(1, retries + 2):  # 首次 + retries 次重试
        try:
            result = await asyncio.wait_for(
                Runner.run(agent, prompt, max_turns=max_turns),
                timeout=STAGE_TIMEOUT_S,
            )
            out = str(result.final_output)
            usage = {}
            u = getattr(result, "usage", None)
            if u is not None:
                usage = {"input": getattr(u, "input_tokens", None),
                         "output": getattr(u, "output_tokens", None)}
            trace.add(stage=stage, attempt=attempt, input=prompt[:2000], output=out,
                      ok=True, elapsed_s=time.time() - t0, usage=usage,
                      note="成功" if trial == 1 else f"第{trial}次尝试成功")
            return out, True
        except asyncio.TimeoutError:
            trace.add(stage=stage, attempt=attempt, input=prompt[:2000], output="",
                      ok=False, elapsed_s=STAGE_TIMEOUT_S, error="TIMEOUT_DEGRADED",
                      note=f"阶段超时({STAGE_TIMEOUT_S}s)，降级跳过")
            return "", False
        except Exception as e:  # noqa: BLE001
            last_err = repr(e)
            name = type(e).__name__
            if name == "MaxTurnsExceeded":
                # 轮次耗尽是确定性失败，重试无益，直接降级
                trace.add(stage=stage, attempt=attempt, input=prompt[:2000], output="",
                          ok=False, elapsed_s=time.time() - t0, error=last_err,
                          note="超出最大轮次(探索过多)，降级跳过")
                return "", False
            # 其它异常（工具幻觉 ModelBehaviorError / 限流 / 网络抖动）→ 重试
            if trial <= retries:
                await asyncio.sleep(2 * trial)
                continue
    trace.add(stage=stage, attempt=attempt, input=prompt[:2000], output="",
              ok=False, elapsed_s=time.time() - t0, error=last_err,
              note=f"阶段异常，重试{retries}次仍失败，降级跳过")
    return "", False


# ---------- 主流水线 ----------
async def run_subagent_pipeline(ctx: RunContext, trace: ExecutionTrace | None = None) -> ExecutionTrace:
    """主 + 4 Subagent 协作的完整流水线。返回 ExecutionTrace。"""
    if trace is None:
        trace = ExecutionTrace(instance_id=ctx.instance_id, system="subagent")

    agents = build_all_agents(ctx)
    issue = ctx.problem_statement

    # --- Stage 1: Explorer 定位（独立上下文，只回结论）---
    explore_out, ok = await _run_stage(
        agents["explorer"],
        f"Issue:\n{issue}\n\n请在仓库中定位与该 issue 相关的代码。",
        trace, "explore", 1, max_turns=30,
    )
    if not ok or not explore_out.strip():
        trace.final_patch = ""
        trace.resolved = False
        trace.add(stage="orchestrator", attempt=1, note="Explorer 失败/超时，流水线终止（降级）")
        return trace

    coder_conclusion = explore_out  # 主线只持有 Explorer 的结论，不持有其探索中间产物

    # --- Stage 2/3: Coder ⇄ Reviewer 的审查闭环 ---
    review_verdict = "REJECT"
    last_review_out = ""
    for attempt in range(1, MAX_REVIEW_RETRIES + 1):
        # Coder 落地补丁
        coder_prompt = (
            f"Issue:\n{issue}\n\nExplorer 定位结论：\n{coder_conclusion}\n\n"
            f"请实现最小修复。"
        )
        coder_out, cok = await _run_stage(agents["coder"], coder_prompt, trace, "code", attempt, max_turns=30)

        patch = git_diff(ctx.repo_path)
        if not patch.strip():
            # Coder 本轮未产生任何改动
            last_review_out = "补丁为空，未产生任何改动。"
            review_verdict = "REJECT"
            trace.add(stage="review", attempt=attempt, output=last_review_out,
                      note="空补丁", ok=False)
            if not cok:
                break  # Coder 异常且无改动 → 降级结束
            continue
        # 注意：即便 Coder 因 MaxTurns 中断，只要改动已落地（diff 非空），仍进入审查闭环。

        # Reviewer 独立审查（不知道补丁怎么写出来的）
        review_prompt = (
            f"Issue:\n{issue}\n\n待审查补丁（git diff）：\n{patch[:20000]}\n\n请审查。"
        )
        review_out, rok = await _run_stage(agents["reviewer"], review_prompt, trace, "review", attempt, max_turns=12)
        last_review_out = review_out
        review_verdict = parse_verdict(review_out) if rok else "UNKNOWN"

        if review_verdict == "PASS":
            break  # 审查通过，进入测试
        # REJECT / UNKNOWN：把 Reviewer 建议带回 Coder 重做（带 attempt 反馈）
        coder_conclusion = explore_out + f"\n\n[第{attempt}轮审查意见]：\n{review_out}"

    trace.final_patch = git_diff(ctx.repo_path)

    # 审查未收敛（用尽重试）—— 仍输出当前最优解，不死循环
    if review_verdict != "PASS":
        trace.add(stage="orchestrator", attempt=1,
                  note=f"审查未通过(末次={review_verdict})，已用尽{MAX_REVIEW_RETRIES}次重试，输出当前最优补丁")

    # --- Stage 4: Tester 独立验证 ---
    ftp = ", ".join(ctx.fail_to_pass) if ctx.fail_to_pass else "(未提供具体测试)"
    test_prompt = (
        f"Issue:\n{issue}\n\n必须由修复后通过的测试（FAIL_TO_PASS）：{ftp}\n\n"
        f"请运行并判定是否 resolved。"
    )
    test_out, tok = await _run_stage(agents["tester"], test_prompt, trace, "test", 1, max_turns=24)
    local_resolved = parse_resolved(test_out) if tok else None
    trace.resolved = local_resolved  # 本地信号；权威 resolved 由 eval/grade.py 的 Docker 判分给出

    return trace


def run_subagent_pipeline_sync(ctx: RunContext) -> ExecutionTrace:
    """同步入口（评测主循环与 run_one.py 用）。"""
    return asyncio.run(run_subagent_pipeline(ctx))
