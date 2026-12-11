"""TeamAgent 本地执行器配置、常量、工具 Schema 与 Hub/重启辅助。"""
import os
import sys
import json
import time
import subprocess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import teamctl  # noqa: E402

def _ta(name, default):
    mod = sys.modules.get('teamagent')
    return getattr(mod, name, default) if mod is not None else default

AGENT_VERSION = teamctl.VERSION
ACFG = os.path.join(teamctl.HOME, "agent.json")
DEFAULTS = {"llm_base": "", "llm_key": "", "model": "", "parallel": 3, "max_steps": 40, "allow_run": True, "confirm_commands": False, "browser_enabled": False, "poll": 20, "design_preferences": "", "team_experience": True, "native_tools": True}
MIN_GAP = 20            # 同一任务两次本地尝试之间的最短间隔(秒)
UPDATE_EVERY = 600      # 检查客户端更新的间隔(秒)
READ_CAP = 12000        # read 单个文件一次最多返回的字符数
CTX_FILE_CAP = 6000     # 初始上下文里单个文件最多放的字符数
CTX_BUDGET = 24000      # 初始上下文的总字符预算
ACTION_KEYS = ("say", "write", "edit", "delete", "read", "ls", "grep", "glob", "run", "done", "progress", "accept_done", "blocked", "design_brief", "preview", "design_review", "browser", "learn", "exchange", "inbox", "forge", "issue", "contract", "human_request", "plugin")
SAFE_DEL = frozenset({"node_modules", "dist", "build", "__pycache__", ".pytest_cache", ".cache", "venv", ".venv"})
_TOOLS_UNSUPPORTED = set()

AGENT_TOOLS = [
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Read one or more files in the repository (any path, read-only). Supports line ranges (start_line/end_line, 1-indexed) or char offset (from).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Relative file path using forward slashes"},
            "start_line": {"type": "integer", "description": "Optional 1-indexed start line"},
            "end_line": {"type": "integer", "description": "Optional 1-indexed end line (inclusive)"},
            "from": {"type": "integer", "description": "Optional char offset for continuation"}
        }, "required": ["path"]}
    }},
    {"type": "function", "function": {
        "name": "edit_file",
        "description": "Surgically replace an exact block of text in an existing file inside task owns. Preferred over write_file for modifying existing files.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Relative file path inside task owns"},
            "old_text": {"type": "string", "description": "Exact existing text to find and replace"},
            "new_text": {"type": "string", "description": "Replacement text"},
            "replace_all": {"type": "boolean", "description": "Replace all occurrences (default false)"}
        }, "required": ["path", "old_text", "new_text"]}
    }},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "Create a new file or completely overwrite an existing file inside task owns.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Relative file path inside task owns"},
            "content": {"type": "string", "description": "Complete file contents"},
            "allow_shrink": {"type": "boolean", "description": "Allow shrinking an existing file below 30%"}
        }, "required": ["path", "content"]}
    }},
    {"type": "function", "function": {
        "name": "delete_file",
        "description": "Delete a file inside task owns.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Relative file path inside task owns"}
        }, "required": ["path"]}
    }},
    {"type": "function", "function": {
        "name": "grep",
        "description": "Search text or regex pattern across files in the repository.",
        "parameters": {"type": "object", "properties": {
            "pattern": {"type": "string", "description": "Regex or literal text pattern"},
            "path": {"type": "string", "description": "Relative directory or file path (default '.')"},
            "glob": {"type": "string", "description": "Optional filename glob filter, e.g. '*.py'"},
            "max_results": {"type": "integer", "description": "Maximum matching lines (default 40, max 100)"}
        }, "required": ["pattern"]}
    }},
    {"type": "function", "function": {
        "name": "glob",
        "description": "Recursively find files matching a glob pattern (e.g. '**/*.py' or 'src/*.js').",
        "parameters": {"type": "object", "properties": {
            "pattern": {"type": "string", "description": "Glob pattern"},
            "path": {"type": "string", "description": "Base relative directory (default '.')"}
        }, "required": ["pattern"]}
    }},
    {"type": "function", "function": {
        "name": "ls",
        "description": "List entries in a directory.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Relative directory path ('.' for root)"}
        }, "required": ["path"]}
    }},
    {"type": "function", "function": {
        "name": "run_command",
        "description": "Run a shell command in the workspace directory to test, lint, build, or run scripts.",
        "parameters": {"type": "object", "properties": {
            "cmd": {"type": "string", "description": "Shell command to execute"},
            "timeout": {"type": "integer", "description": "Optional timeout in seconds (paper tasks up to 3600s)"}
        }, "required": ["cmd"]}
    }},
    {"type": "function", "function": {
        "name": "run_plugin",
        "description": "Invoke an enabled local plugin tool declared in the workspace or ~/.teamhub/plugins.",
        "parameters": {"type": "object", "properties": {
            "plugin": {"type": "string", "description": "Enabled plugin ID"},
            "tool": {"type": "string", "description": "Declared tool name inside the plugin"},
            "arg": {"type": "string", "description": "Optional argument string passed via TEAMAGENT_PLUGIN_ARG"}
        }, "required": ["plugin", "tool"]}
    }},
    {"type": "function", "function": {
        "name": "report_progress",
        "description": "Report progress, acceptance count, or finish/block the task, or invoke team collaboration actions (issue/contract/human_request/forge/design/browser/plugin/learn/exchange/inbox).",
        "parameters": {"type": "object", "properties": {
            "say": {"type": "string", "description": "Brief 1-sentence summary of this step"},
            "progress": {"type": "integer", "description": "Completion percentage 0-99"},
            "accept_done": {"type": "integer", "description": "Number of acceptance criteria met"},
            "done": {"type": "boolean", "description": "Set true only when all acceptance criteria are verified"},
            "blocked": {"type": "boolean", "description": "Set true only when genuinely blocked"},
            "human_request": {"type": "object", "description": "Request human action: {title, detail, accept}"},
            "issue": {"type": "object", "description": "Team issue action"},
            "contract": {"type": "object", "description": "Prerequisite contract action"},
            "forge": {"type": "object", "description": "Forge strategy candidate or strategy_id"},
            "design_brief": {"type": "object", "description": "Visual design brief for UI tasks"},
            "preview": {"type": "object", "description": "Capture desktop/mobile UI preview"},
            "design_review": {"type": "boolean", "description": "Request independent visual design review"},
            "browser": {"type": "object", "description": "Playwright browser action"},
            "plugin": {"type": "object", "description": "Invoke local plugin tool: {plugin, tool, arg}"},
            "learn": {"type": "object", "description": "Save reusable local memory/lesson"},
            "exchange": {"type": "object", "description": "Send team agent exchange message"},
            "inbox": {"type": "boolean", "description": "Read team agent messages for this task"}
        }}
    }},
]



def load_acfg():
    c = dict(DEFAULTS)
    inherited = os.environ.get("OPENAI_BASE_URL", "")
    c["llm_base"] = teamctl.current_server_url(inherited)
    if inherited != c["llm_base"]:
        os.environ["OPENAI_BASE_URL"] = c["llm_base"]
    c["llm_key"] = os.environ.get("OPENAI_API_KEY", "")
    try:
        with open(ACFG, encoding="utf-8") as fh:
            c.update(json.load(fh))
    except (OSError, ValueError):
        pass
    c["llm_base"] = teamctl.current_server_url(c["llm_base"])
    return c


def save_acfg(c):
    c = dict(c, llm_base=teamctl.current_server_url(c.get("llm_base", "")))
    os.makedirs(teamctl.HOME, exist_ok=True)
    with open(ACFG, "w", encoding="utf-8") as fh:
        json.dump(c, fh, ensure_ascii=False, indent=1)


def resolve_model_config(acfg, cfg=None, scope="auto"):
    """Shared model-connection resolver for Studio, test-model, and --nogui.
    scope='personal' always uses personal acfg; scope='team' or 'auto' uses the active
    account-team relay when connected to an account team."""
    base_acfg = dict(acfg or {})
    team_cfg = cfg if isinstance(cfg, dict) else {}
    if scope != "personal" and team_cfg.get("account_team"):
        return dict(
            base_acfg,
            llm_base=teamctl.current_server_url(team_cfg.get("relay_url", "")),
            llm_key=team_cfg.get("relay_key", ""),
            model="",
        )
    return base_acfg



def hub(cfg, path, body=None):
    """调 hub(teamctl.call 自带重试/退避/按路径的超时)。重试后仍失败返回 None, 不会退出进程。"""
    try:
        return teamctl.call(path, body, cfg=cfg, quiet=True)
    except SystemExit:
        return None
    except Exception:  # noqa: BLE001
        return None


def relaunch():
    """用相同参数拉起一个脱离当前控制台的新进程。"""
    args = [sys.executable] + sys.argv[1:] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(sys.argv[0])] + sys.argv[1:]
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen(args, **kw)


def _truthy(v):
    return v is True or (isinstance(v, str) and v.strip().lower() in ("true", "yes", "1"))


def _key(rel):
    return os.path.normcase(rel.replace("\\", "/"))


EXTRA_SKIP = (".pytest_cache", ".cache", ".mypy_cache")


def _skip_sync(rel):
    return teamctl.ignored(rel) or any(p in EXTRA_SKIP for p in rel.split("/"))

