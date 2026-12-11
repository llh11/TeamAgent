"""Local Agent Skills, Plugins & Model-Agnostic Capability Profiles.

Standard library only. Discovers SKILL.md skills and plugin.json plugins from:
  - ~/.teamhub/skills/ and ~/.teamhub/plugins/
  - <workspace>/.teamagent/skills/ and <workspace>/.claude/skills/
  - <workspace>/.teamagent/plugins/

Also provides adaptive model profiles so TeamAgent works reliably across
flagship, mid-tier, reasoning, and small/local models without over-relying
on top-tier model performance.
"""
import json
import os
from pathlib import Path
import re


def _safe_name(name):
    return re.sub(r'[^A-Za-z0-9_.-]+', '-', str(name or '').strip()).strip('.-')[:64]


def _parse_frontmatter(text):
    """Parse minimal YAML frontmatter (--- ... ---) without external deps."""
    s = str(text or '')
    m = re.match(r'^---\s*\r?\n(.*?)\r?\n---\s*\r?\n?(.*)$', s, re.S)
    if not m:
        return {}, s.strip()
    meta, body = {}, m.group(2).strip()
    for line in m.group(1).splitlines():
        kv = re.match(r'^\s*([A-Za-z0-9_-]+)\s*:\s*(.*)$', line)
        if not kv:
            continue
        k, v = kv.group(1).strip().lower(), kv.group(2).strip()
        if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
            v = v[1:-1]
        elif v.startswith('[') and v.endswith(']'):
            v = [x.strip().strip('"\'') for x in v[1:-1].split(',') if x.strip()]
        meta[k] = v
    return meta, body


def _config_path(home):
    return Path(home) / 'skills_plugins.json'


def _load_state(home):
    p = _config_path(home)
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
        if isinstance(data, dict):
            return {
                'disabled_skills': list(data.get('disabled_skills') or []),
                'disabled_plugins': list(data.get('disabled_plugins') or []),
                'trusted_workspace_plugins': list(data.get('trusted_workspace_plugins') or []),
            }
    except (OSError, ValueError):
        pass
    return {'disabled_skills': [], 'disabled_plugins': [], 'trusted_workspace_plugins': []}


def _save_state(home, state):
    p = _config_path(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')


def _skill_roots(home, workdir=''):
    roots = [('global', Path(home) / 'skills')]
    if workdir:
        w = Path(workdir)
        roots.append(('workspace', w / '.teamagent' / 'skills'))
        roots.append(('claude', w / '.claude' / 'skills'))
    return roots


def _plugin_roots(home, workdir=''):
    roots = [('global', Path(home) / 'plugins')]
    if workdir:
        roots.append(('workspace', Path(workdir) / '.teamagent' / 'plugins'))
    return roots


def list_skills(home, workdir=''):
    state = _load_state(home)
    disabled = set(state['disabled_skills'])
    seen = {}
    for source, root in _skill_roots(home, workdir):
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir()):
            skill_md = entry / 'SKILL.md' if entry.is_dir() else (entry if entry.suffix.lower() == '.md' else None)
            if not skill_md or not skill_md.is_file():
                continue
            try:
                raw = skill_md.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            meta, body = _parse_frontmatter(raw)
            sid = _safe_name(meta.get('name') or entry.stem)
            if not sid:
                continue
            triggers = meta.get('triggers') or meta.get('tags') or []
            if isinstance(triggers, str):
                triggers = [x.strip() for x in re.split(r'[,，\s]+', triggers) if x.strip()]
            seen[sid] = {
                'id': sid,
                'name': str(meta.get('name') or sid)[:80],
                'description': str(meta.get('description') or (body.splitlines()[0] if body else ''))[:240],
                'triggers': [str(t)[:40] for t in triggers[:12]],
                'body': body[:6000],
                'source': source,
                'path': str(skill_md),
                'enabled': sid not in disabled,
                'editable': source == 'global',
            }
    return sorted(seen.values(), key=lambda x: (not x['enabled'], x['id']))


def save_skill(home, name, description, body, triggers=None):
    sid = _safe_name(name)
    if not sid:
        raise ValueError('技能名称不能为空')
    desc = str(description or '').strip()[:240]
    content = str(body or '').strip()[:12000]
    if not content:
        raise ValueError('技能指令内容不能为空')
    trig = triggers if isinstance(triggers, list) else [x.strip() for x in re.split(r'[,，]+', str(triggers or '')) if x.strip()]
    trig = [str(x)[:40] for x in trig[:12]]
    folder = Path(home) / 'skills' / sid
    folder.mkdir(parents=True, exist_ok=True)
    header = ['---', f'name: {sid}', f'description: {desc}']
    if trig:
        header.append('triggers: [' + ', '.join(trig) + ']')
    header.append('---')
    (folder / 'SKILL.md').write_text('\n'.join(header) + '\n\n' + content + '\n', encoding='utf-8')
    return sid


def toggle_skill(home, sid, enabled):
    sid = _safe_name(sid)
    state = _load_state(home)
    disabled = set(state['disabled_skills'])
    if enabled:
        disabled.discard(sid)
    else:
        disabled.add(sid)
    state['disabled_skills'] = sorted(disabled)
    _save_state(home, state)
    return state


def delete_skill(home, sid):
    sid = _safe_name(sid)
    folder = Path(home) / 'skills' / sid
    if not folder.is_dir():
        raise ValueError('只能删除本机自定义技能')
    import shutil
    shutil.rmtree(folder, ignore_errors=True)
    toggle_skill(home, sid, True)


def _ws_trust_key(workdir, pid):
    return f'{os.path.normcase(os.path.realpath(str(workdir)))}::{pid}'


def list_plugins(home, workdir=''):
    state = _load_state(home)
    disabled = set(state['disabled_plugins'])
    trusted = set(state.get('trusted_workspace_plugins') or [])
    seen = {}
    for source, root in _plugin_roots(home, workdir):
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir()):
            manifest = entry / 'plugin.json' if entry.is_dir() else None
            if not manifest or not manifest.is_file():
                continue
            try:
                data = json.loads(manifest.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            pid = _safe_name(data.get('id') or data.get('name') or entry.name)
            if not pid:
                continue
            tools = []
            for t in (data.get('tools') or [])[:12]:
                if isinstance(t, dict) and t.get('name') and t.get('command'):
                    tools.append({
                        'name': _safe_name(t['name']),
                        'description': str(t.get('description') or '')[:200],
                        'command': str(t['command'])[:400],
                        'timeout': max(5, min(120, int(t.get('timeout') or 30))),
                    })
            if source == 'workspace':
                ws_key = _ws_trust_key(workdir, pid) if workdir else _ws_trust_key(entry, pid)
                is_enabled = (ws_key in trusted or pid in trusted) and pid not in disabled
            else:
                is_enabled = pid not in disabled
            seen[pid] = {
                'id': pid,
                'name': str(data.get('name') or pid)[:80],
                'description': str(data.get('description') or '')[:240],
                'version': str(data.get('version') or '1.0')[:20],
                'tools': tools,
                'source': source,
                'dir': str(entry),
                'enabled': is_enabled,
            }
    return sorted(seen.values(), key=lambda x: (not x['enabled'], x['id']))


def toggle_plugin(home, pid, enabled, workdir=''):
    pid = _safe_name(pid)
    state = _load_state(home)
    disabled = set(state['disabled_plugins'])
    trusted = set(state.get('trusted_workspace_plugins') or [])
    ws_key = _ws_trust_key(workdir, pid) if workdir else None
    if enabled:
        disabled.discard(pid)
        trusted.add(ws_key or pid)
    else:
        disabled.add(pid)
        trusted.discard(pid)
        if ws_key:
            trusted.discard(ws_key)
        trusted = {k for k in trusted if not k.endswith(f'::{pid}')}
    state['disabled_plugins'] = sorted(disabled)
    state['trusted_workspace_plugins'] = sorted(trusted)
    _save_state(home, state)
    return state


def get_plugin_tool(home, workdir, plugin_id, tool_name):
    """Look up an enabled plugin and its declared tool definition."""
    pid = _safe_name(plugin_id)
    tname = _safe_name(tool_name)
    plugin = next((p for p in list_plugins(home, workdir) if p['id'] == pid and p['enabled']), None)
    if not plugin:
        raise ValueError(f'插件 {pid} 未启用或不存在')
    tool = next((t for t in plugin['tools'] if t['name'] == tname), None)
    if not tool:
        raise ValueError(f'插件 {pid} 不包含工具 {tname}')
    return plugin, tool


def run_plugin_tool(home, workdir, plugin_id, tool_name, arg_text=''):
    """Execute an enabled plugin's declared command safely inside workdir via sandbox."""
    _, tool = get_plugin_tool(home, workdir, plugin_id, tool_name)
    cmd = tool['command']
    cwd = workdir or os.getcwd()
    try:
        from teamagent_pkg.sandbox import run_cmd
    except ImportError as exc:
        raise RuntimeError('沙箱模块不可用，已拒绝执行插件命令') from exc
    raw = run_cmd(
        cmd,
        cwd,
        timeout=tool['timeout'],
        extra_env={
            'TEAMAGENT_PLUGIN_ARG': str(arg_text or '')[:4000],
            'TEAMAGENT_WORKDIR': str(cwd),
        },
    )
    if raw.startswith(('[已拒绝]', '[需要确认]')):
        raise ValueError(f'插件命令被沙箱拦截：{raw}')
    if raw.startswith(('[执行失败]', '[超时', '[已中止')):
        return {'exit': 1, 'output': raw[:6000]}
    first, _, rest = raw.partition('\n')
    rc = 0
    if first.startswith('exit='):
        try:
            rc = int(first[5:].strip())
        except ValueError:
            rc = 1
        out = rest
    else:
        out = raw
    return {'exit': rc, 'output': out.strip()[:6000]}


def _tokens(text):
    s = str(text or '').lower()
    words = set(re.findall(r'[a-z][a-z0-9_.-]{2,}', s))
    for zh in re.findall(r'[\u4e00-\u9fff]+', s):
        words.update(zh[i:i + 2] for i in range(max(0, len(zh) - 1)))
    return words


def match_skills(home, workdir, task_text, max_chars=3000):
    """Select enabled skills relevant to the current task and format a prompt block."""
    skills = [s for s in list_skills(home, workdir) if s['enabled']]
    if not skills:
        return '', []
    q = _tokens(task_text)
    scored = []
    for s in skills:
        hay = ' '.join([s['name'], s['description'], ' '.join(s['triggers'])])
        trig_hit = sum(1 for t in s['triggers'] if t.lower() in str(task_text or '').lower())
        tok_hit = len(q & _tokens(hay))
        if trig_hit or tok_hit >= 2:
            scored.append((trig_hit * 3 + tok_hit, s))
    scored.sort(key=lambda x: x[0], reverse=True)
    picked, blocks, used = [], [], 0
    for _, s in scored[:3]:
        chunk = f"### 技能：{s['name']}\n{s['description']}\n{s['body']}"
        if used + len(chunk) > max_chars:
            chunk = chunk[:max(200, max_chars - used)]
        if len(chunk) < 40:
            break
        blocks.append(chunk)
        picked.append(s['id'])
        used += len(chunk)
        if used >= max_chars:
            break
    if not blocks:
        return '', []
    return '已自动激活的本机技能（按需遵循其中的方法与检查清单）：\n' + '\n\n'.join(blocks), picked


def plugin_prompt(home, workdir):
    """Summarize enabled plugin tools for the Agent prompt."""
    plugins = [p for p in list_plugins(home, workdir) if p['enabled'] and p['tools']]
    if not plugins:
        return ''
    lines = ['已启用的本机插件工具（可用 plugin:{"plugin":"插件ID","tool":"工具名","arg":"参数"} 调用）：']
    for p in plugins[:6]:
        for t in p['tools'][:4]:
            lines.append(f"- {p['id']}/{t['name']}: {t['description'] or t['command']}")
    return '\n'.join(lines)


def model_profile(model_name=''):
    """Return an adaptive execution profile so ANY model tier runs reliably.

    - strong: flagship coding models (DeepSeek-V3/Chat, Claude Sonnet/Opus, GPT-4o/5, Gemini Pro)
    - reasoning: thinking/CoT models (DeepSeek-R1/Reasoner, o1/o3, QwQ) -> higher token budget, no forced tool quirks
    - compact: smaller / local / budget models (7b/8b/14b/mini/flash/lite/haiku/ollama) -> concise context, strict single-step guidance
    """
    m = str(model_name or '').strip().lower()
    if any(k in m for k in ('reasoner', 'deepseek-r1', 'qwq', 'o1', 'o3', 'r1-', '-r1', 'thinking')):
        return {
            'tier': 'reasoning',
            'max_tokens': 8192,
            'context_budget': 20000,
            'compact_chars': 40000,
            'keep_tail': 8,
            'prefer_tools': False,  # Many reasoning endpoints disallow or degrade tool_calls
            'single_step_hint': False,
        }
    if any(k in m for k in ('7b', '8b', '3b', '4b', '9b', '14b', 'mini', 'flash', 'lite', 'nano', 'haiku', 'tiny', 'small', 'turbo', 'air')):
        return {
            'tier': 'compact',
            'max_tokens': 4096,
            'context_budget': 14000,
            'compact_chars': 28000,
            'keep_tail': 6,
            'prefer_tools': True,
            'single_step_hint': True,
        }
    return {
        'tier': 'strong',
        'max_tokens': 8000,
        'context_budget': 24000,
        'compact_chars': 48000,
        'keep_tail': 10,
        'prefer_tools': True,
        'single_step_hint': False,
    }
