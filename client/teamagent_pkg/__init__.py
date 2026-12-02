"""TeamAgent 本地执行器子包：按领域拆分为 config / llm_client / protocol / sandbox / context / agent_tools / agent_work / agent_runtime。"""
from .config import (
    ACFG, ACTION_KEYS, AGENT_TOOLS, AGENT_VERSION, CTX_BUDGET, CTX_FILE_CAP,
    DEFAULTS, EXTRA_SKIP, MIN_GAP, READ_CAP, SAFE_DEL, UPDATE_EVERY,
    _TOOLS_UNSUPPORTED, _key, _skip_sync, _ta, _truthy, hub, load_acfg,
    relaunch, resolve_model_config, save_acfg,
)
from .llm_client import (
    LLMError, _NoRedirect, _http_error_text, _llm_once, _llm_supports_tools,
    _no_redirect_opener, _orig_urlopen, _safe_urlopen, _to_int,
    _tool_calls_to_action, _tools_cache_key, llm_chat, test_connection,
)
from .protocol import (
    SUMMARY_BEGIN, SUMMARY_END, SUMMARY_HEADER, SYSTEM,
    _compact_messages, _fix_trailing_commas, _is_action, _merge_adjacent_roles,
    _msg_size, _parse_xml_tool_calls, _repair_json_text, _scan_json,
    _strip_old_images, _strip_summary_block, _unbalanced, extract_json,
)
from .sandbox import (
    _DRIVE, _ENV_VAR_PATH, _FETCH, _MAX_CMD_OUT_BYTES, _POSIX_ABS, _WIN_FLAG,
    _check_delete, _clip_output, _decode_out, _drain_stream, _kill_tree,
    _outside_cwd, _scrub_env, _split_command, _unescape_cmd, in_owns,
    is_dangerous, read_text_file, run_cmd, safe_join,
)
from .sandbox_docker import DEFAULT_SANDBOX_IMAGE, build_docker_cmd, docker_available, run_in_docker
from .context import (
    PAPER_CITE, PAPER_SYSTEM, fmt_ls, paper_context, paper_problems,
    paper_prompt, paper_snapshot, read_context,
)
from .agent_tools import AgentToolsMixin
from .agent_work import AgentWorkMixin
from .agent_runtime import Agent
