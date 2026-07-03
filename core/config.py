"""全局配置：模型 / 重试 / 超时 / 运行上下文。

关键设计：
- 统一基座模型 DeepSeek（OpenAI-Compatible 接口），通过 openai-agents SDK 的
  OpenAIChatCompletionsModel 接入，确保「控制变量」——所有 Subagent 同模型。
- MAX_REVIEW_RETRIES / STAGE_TIMEOUT_S 是「审查闭环」的容错上限，防死循环。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Optional

from openai import AsyncOpenAI

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:  # python-dotenv 缺失时不阻塞
    pass

# 关闭 openai-agents SDK 的云端 trace 上报（避免无关的 OpenAI 网络请求与噪声日志）
os.environ.setdefault("OPENAI_AGENTS_DISABLE_TRACING", "1")

# ---------- DeepSeek（OpenAI-Compatible）----------
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
# 最便宜的 DeepSeek 通用模型（DeepSeek-V3），支持 function calling。
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

# ---------- 容错上限（对应责任描述③）----------
MAX_REVIEW_RETRIES = int(os.getenv("MAX_REVIEW_RETRIES", "3"))   # Reviewer 打回后最多重做次数
STAGE_TIMEOUT_S = int(os.getenv("STAGE_TIMEOUT_S", "300"))       # 单个 Subagent 超时（秒）
MAX_AGENT_STEPS = int(os.getenv("MAX_AGENT_STEPS", "20"))        # 单个 Subagent 内部循环上限

# ---------- 路径 ----------
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPOS_DIR = os.path.join(PROJECT_ROOT, "repos")
TRACES_DIR = os.path.join(PROJECT_ROOT, "traces")
RESULTS_DIR = os.path.join(PROJECT_ROOT, "results")
for _d in (REPOS_DIR, TRACES_DIR, RESULTS_DIR):
    os.makedirs(_d, exist_ok=True)


@dataclass
class RunContext:
    """单次任务运行上下文：绑定被测代码库与实例元信息。

    工具函数（function_tool）通过闭包捕获本对象，从而把 Subagent 的工具调用
    限定在「本次任务的代码库」范围内，避免越权读写其它路径。
    """
    repo_path: str
    instance_id: str = ""
    problem_statement: str = ""
    fail_to_pass: list[str] = field(default_factory=list)
    pass_to_pass: list[str] = field(default_factory=list)
    base_commit: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


# ---------- 模型工厂：所有 Agent 共享同一个 AsyncOpenAI client ----------
_shared_client: Optional[AsyncOpenAI] = None


def _get_client() -> AsyncOpenAI:
    global _shared_client
    if _shared_client is None:
        if not DEEPSEEK_API_KEY:
            raise RuntimeError("DEEPSEEK_API_KEY 未配置，请检查 .env")
        _shared_client = AsyncOpenAI(base_url=DEEPSEEK_BASE_URL, api_key=DEEPSEEK_API_KEY)
    return _shared_client


def get_model(model_name: Optional[str] = None):
    """返回一个 openai-agents 可用的模型对象，指向 DeepSeek。"""
    from agents.models.openai_chatcompletions import OpenAIChatCompletionsModel
    return OpenAIChatCompletionsModel(
        model=model_name or DEEPSEEK_MODEL,
        openai_client=_get_client(),
    )
