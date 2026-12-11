"""teamagent: 本地AI自动执行端入口（核心实现已按领域拆分至 teamagent_pkg 子包）。

  teamagent            打开图形界面(填 API Key / 模型, 点“启动”)
  teamagent --nogui    不开界面, 按已保存的配置常驻运行
"""
import argparse
import json
import os
import sys
import time
import urllib
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import teamctl  # noqa: E402
    from teamagent_pkg import (  # noqa: E402, F401
        ACFG, ACTION_KEYS, AGENT_TOOLS, AGENT_VERSION, CTX_BUDGET, CTX_FILE_CAP,
        DEFAULTS, EXTRA_SKIP, MIN_GAP, PAPER_CITE, PAPER_SYSTEM, READ_CAP,
        SAFE_DEL, SUMMARY_BEGIN, SUMMARY_END, SUMMARY_HEADER, SYSTEM, UPDATE_EVERY,
        Agent, AgentToolsMixin, AgentWorkMixin, LLMError,
        _DRIVE, _ENV_VAR_PATH, _FETCH, _MAX_CMD_OUT_BYTES, _NoRedirect, _POSIX_ABS,
        _TOOLS_UNSUPPORTED, _WIN_FLAG, _check_delete, _clip_output, _compact_messages,
        _decode_out, _drain_stream, _fix_trailing_commas, _http_error_text, _is_action,
        _key, _kill_tree, _llm_once, _llm_supports_tools, _merge_adjacent_roles,
        _msg_size, _no_redirect_opener, _orig_urlopen, _outside_cwd,
        _parse_xml_tool_calls, _repair_json_text, _safe_urlopen, _scan_json,
        _scrub_env, _skip_sync, _split_command, _strip_old_images,
        _strip_summary_block, _ta, _to_int, _tool_calls_to_action, _tools_cache_key,
        _truthy, _unbalanced, _unescape_cmd, extract_json, fmt_ls, hub, in_owns,
        is_dangerous, llm_chat, load_acfg, paper_context, paper_problems,
        paper_prompt, paper_snapshot, read_context, read_text_file, relaunch,
        resolve_model_config, run_cmd, safe_join, save_acfg, test_connection,
    )
except ImportError as _e:  # 源码组件缺失（服务端可能已切换为 exe 发布）
    _IMPORT_ERROR = _e
else:
    _IMPORT_ERROR = None

def _console_log(m):
    try:
        if sys.stdout:
            print(time.strftime("%H:%M:%S ") + m, flush=True)
    except Exception:  # noqa: BLE001 控制台编码/管道问题不能影响运行
        pass


def _fatal_message(msg):
    try:
        if sys.stderr:
            print(msg, file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001
        pass
    if "--nogui" not in sys.argv:
        try:
            import tkinter
            from tkinter import messagebox
            root = tkinter.Tk()
            root.withdraw()
            messagebox.showerror("TeamAgent", msg)
            root.destroy()
        except Exception:  # noqa: BLE001
            pass
    sys.exit(1)


def _missing_components_message(err):
    try:
        import teamctl as tc
    except ImportError:
        return ("客户端文件不完整（" + str(err) + "）。下一步：请到工作台「个人接入与客户端下载」"
                "下载 TeamAgent.exe 并直接运行。")
    try:
        cfg = tc.load()
    except SystemExit:
        cfg = {}
    if not tc.is_frozen() and cfg.get("hub"):
        try:
            if tc.selfupdate(cfg, log=_console_log) and not tc.NEEDS_EXE_MIGRATION:
                return "缺失的客户端组件已自动修复。下一步：请重新运行 teamagent。"
        except SystemExit:
            pass
    return tc.exe_migration_message(cfg)


def _guard_frozen_relaunch():
    """打包版: 交换脚本会在本进程退出后替换并启动新 exe，这里不能先重启旧 exe。"""
    if not teamctl.is_frozen():
        return
    import teamagent_pkg.agent_runtime as rt
    import teamagent_pkg.config as cf
    original = cf.relaunch

    def relaunch_after_swap(*args, **kwargs):
        if getattr(teamctl, "SWAP_PENDING", False):
            os._exit(0)
        return original(*args, **kwargs)
    rt.relaunch = relaunch_after_swap
    cf.relaunch = relaunch_after_swap


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001 pythonw 下流为 None
            pass
    ap = argparse.ArgumentParser(prog="teamagent")
    ap.add_argument("--version", action="store_true", help="打印客户端版本并退出")
    ap.add_argument("--nogui", action="store_true", help="不开界面，按已保存配置常驻运行")
    ap.add_argument('--check-design',action='store_true',help='检查官方设计技能与视觉预览组件')
    ap.add_argument('--install-preview',action='store_true',help='安装隔离的Playwright与Chromium视觉预览组件')
    ap.add_argument('--reminder',action='store_true',help='只运行桌面待办提醒窗（半透明置顶）')
    ap.add_argument('--design-worker',nargs=2,metavar=('REQ','OUT'),help=argparse.SUPPRESS)
    ap.add_argument('--parent',type=int,help=argparse.SUPPRESS)
    a = ap.parse_args()
    if _IMPORT_ERROR is not None:
        _fatal_message(_missing_components_message(_IMPORT_ERROR))
    if a.version:
        print(AGENT_VERSION)
        return
    if a.design_worker:
        import agent_design
        return agent_design._worker(a.design_worker[0], a.design_worker[1])
    if a.reminder:
        from agent_studio import run_reminder
        return run_reminder(a.parent)
    if a.check_design or a.install_preview:
        import agent_design
        if a.install_preview:
            agent_design.install_preview(_console_log)
        print(json.dumps({'agent_version':AGENT_VERSION,'skill_loaded':bool(agent_design.skill_text()),'preview':agent_design.preview_status()},ensure_ascii=False))
        return
    if not a.nogui:
        if not teamctl.is_frozen():
            from pathlib import Path
            here=Path(__file__).parent
            if any(not (here/name).is_file() for name in teamctl.CLIENT_FILES):
                try:teamctl.selfupdate(teamctl.load(),log=_console_log)
                except SystemExit:pass
                if teamctl.NEEDS_EXE_MIGRATION:
                    _fatal_message(teamctl.LAST_UPDATE_ERROR)
            if not os.environ.get("TEAMAGENT_PORTABLE"):
                teamctl.ensure_shortcut_icon()
        from agent_studio import run_studio
        return run_studio()
    try:
        team_cfg = teamctl.load()
    except SystemExit:
        sys.exit(1)
    if not team_cfg.get("hub") or not team_cfg.get("token"):
        sys.exit("还没有登录团队: 先运行 teamctl login 或不带参数运行 teamagent 登录")
    c = resolve_model_config(load_acfg(), team_cfg, scope="team")
    if not c["llm_base"] or not c["llm_key"]:
        sys.exit("还没有配置模型: 先不带参数运行 teamagent，在界面里填写后保存")
    _guard_frozen_relaunch()
    ag = Agent(c, _console_log)
    try:
        ag.loop()
    except KeyboardInterrupt:
        ag.stop.set()


if __name__ == "__main__":
    main()
