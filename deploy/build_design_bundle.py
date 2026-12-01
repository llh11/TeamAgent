"""Reproducible, offline packaging of the reviewed Anthropic design skill."""
import hashlib
import json
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[1]
COMMIT='41bbe19d1a1a7eaab5e7bb9050a417e5c6cffc8f'


def build():
    vendor=ROOT/'client/vendor/anthropic-frontend-design'
    files={name:(vendor/name).read_bytes() for name in ('SKILL.md','LICENSE.txt')}
    source={'author':'Anthropic', 'repository':'https://github.com/anthropics/skills', 'commit':COMMIT,
            'path':'skills/frontend-design', 'license':'Apache-2.0', 'modifications':'none',
            'sha256':{name:hashlib.sha256(data).hexdigest() for name,data in files.items()}}
    text=json.dumps(source,ensure_ascii=False,indent=2)+'\n'
    (vendor/'SOURCE.json').write_text(text,encoding='utf-8')
    files['SOURCE.json']=text.encode()
    target=ROOT/'client/frontend-design.skill.zip'
    with zipfile.ZipFile(target,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for name,data in sorted(files.items()):
            item=zipfile.ZipInfo(name,(2026,9,3,16,37,14));item.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(item,data)
    print(json.dumps({'bundle':str(target),'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'source':COMMIT}))


if __name__=='__main__':build()
