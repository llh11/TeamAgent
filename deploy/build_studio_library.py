"""Fetch pinned, MIT-licensed design references; package source with provenance."""
import hashlib
import io
import json
from pathlib import Path
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCES = [
    ('claude-design-system-prompt', 'Trystan-SA/claude-design-system-prompt', '3c3ddb07d7aa3fef051d83608596470c95cfd8fe'),
    ('ui-ux-pro-max', 'nextlevelbuilder/ui-ux-pro-max-skill', '28b3b8dee8c976df4fa3e94aed4e092ad43fcb03'),
]


def main():
    entries, manifest = {}, []
    for name, repo, commit in SOURCES:
        url = f'https://codeload.github.com/{repo}/zip/{commit}'
        with urllib.request.urlopen(url, timeout=90) as r:
            data = r.read(20*1024*1024)
        hashes = {}
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for member in z.namelist():
                parts = member.split('/', 1)
                if len(parts) != 2 or member.endswith('/'):
                    continue
                rel = parts[1]
                target = None
                if rel == 'LICENSE':
                    target = name+'/LICENSE'
                elif name == 'claude-design-system-prompt' and (rel == 'claude/system-prompt.md' or rel.startswith('claude/skills/')):
                    target = name+'/'+rel
                elif name == 'ui-ux-pro-max':
                    prefix = '.claude/skills/ui-ux-pro-max/'
                    if rel.startswith(prefix) and '/tests/' not in rel:
                        target = name+'/'+rel[len(prefix):]
                    elif rel in ('stack/CLAUDE.md','stack/README.md','stack/docs/WORKFLOW.md','.claude/skills/ui-ux-pro-max/SKILL.md'):
                        target = name+'/'+rel
                if target:
                    value = z.read(member)
                    entries[target] = value
                    hashes[target] = hashlib.sha256(value).hexdigest()
        manifest.append({'name': name, 'repository': 'https://github.com/'+repo, 'commit': commit,
                         'license': 'MIT', 'modifications': 'none; selected files only', 'sha256': hashes})
    entries['SOURCE.json'] = json.dumps({'sources': manifest}, ensure_ascii=False, indent=2).encode()
    dest = ROOT/'client/design-library.zip'
    with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, value in sorted(entries.items()):
            info = zipfile.ZipInfo(name, (2026, 10, 27, 0, 0, 0)); info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, value)
    print(json.dumps({'files': len(entries), 'bytes': dest.stat().st_size, 'sha256': hashlib.sha256(dest.read_bytes()).hexdigest()}))


if __name__ == '__main__':
    main()
