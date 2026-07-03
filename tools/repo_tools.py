"""代码库工具集（OpenAI function-calling 协议）。

设计要点：
1. 所有工具通过 make_repo_tools(ctx) 工厂生成，闭包捕获 RunContext，
   把工具调用范围锁定在「本次任务的代码库」内，避免越权。
2. 用 openai-agents 的 @function_tool 装饰器，即 SDK 原生的 OpenAI 协议工具调用，
   非「自己手搓」——DeepSeek 端识别为标准 tools 字段。
3. 语义全部委托给 tools/_repo_ops.py，同一套实现还被 mcp_servers.py 以 MCP
   协议再次暴露（通过 MCP 统一接入文件系统、检索与命令行工具）。
"""
from __future__ import annotations

from typing import Callable

from agents import function_tool

from core.config import RunContext
from tools import _repo_ops as ops
from tools._repo_ops import git_diff, reset_repo  # 导出供 core/handoff.py 使用


def make_repo_tools(ctx: RunContext) -> list[Callable]:
    """为一次任务构造一组 function_tool，绑定到 ctx.repo_path。"""

    @function_tool
    def list_dir(path: str = ".") -> str:
        """列出仓库内某目录的一层内容（文件/子目录）。path 为相对仓库的路径。"""
        return ops.list_dir(ctx.repo_path, path)

    @function_tool
    def read_file(path: str, max_lines: int = 0) -> str:
        """读取仓库内某个文本文件。max_lines=0 表示读取全部（受上限保护）。"""
        return ops.read_file(ctx.repo_path, path, max_lines)

    @function_tool
    def grep(pattern: str, glob: str = "*.py") -> str:
        """在仓库内按正则 pattern 搜索代码（默认只搜 *.py）。返回命中文件:行:内容。"""
        return ops.grep(ctx.repo_path, pattern, glob)

    @function_tool
    def write_file(path: str, content: str) -> str:
        """【仅用于新建文件】用 content 整体写入仓库内某文件。
        修改既有文件请用 str_replace，禁止用本工具重写整个既有文件（会丢失内容）。"""
        return ops.write_file(ctx.repo_path, path, content)

    @function_tool
    def str_replace(path: str, old_str: str, new_str: str) -> str:
        """【修改既有文件首选】在文件中找到唯一出现的 old_str，替换为 new_str。
        old_str 必须与文件内容精确匹配且唯一；不唯一/未找到都会报错。
        优点：只改必要片段，不重写整文件，产出最小补丁。"""
        return ops.str_replace(ctx.repo_path, path, old_str, new_str)

    @function_tool
    def run_tests(test_path: str = "") -> str:
        """在仓库内运行 pytest（可指定测试文件/节点）。返回截断后的输出。
        注意：本地环境依赖可能与 SWE-bench 官方环境不一致，结果仅供参考；
        权威判分以 eval/grade.py 的 Docker 沙盒为准。
        """
        return ops.run_tests(ctx.repo_path, test_path)

    return [list_dir, read_file, grep, write_file, str_replace, run_tests]
