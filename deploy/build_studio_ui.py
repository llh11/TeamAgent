"""Build the three local, dependency-free Studio assets with an internal manifest."""
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile

ROOT=Path(__file__).resolve().parents[1]

def _stamp_index_html(html_bytes, bundles):
    html = html_bytes.decode('utf-8')
    for name, data in bundles.items():
        digest = hashlib.sha256(data).hexdigest()[:8]
        html = re.sub(rf'(/s/{re.escape(name)}\?v=)[^"\']+', rf'\g<1>{digest}', html)
    return html.encode('utf-8')

def main(out_dir=None, check_only=False):
    hub_web = {}
    for name in ('minimal.css','engine_views.js'):
        hub_web[name.replace('_','-')] = ((ROOT/'shared/source_views.js').read_bytes()+b'\n' if name=='engine_views.js' else b'')+(ROOT/'shared'/name).read_bytes()
    hub_web['highlight.min.js'] = (ROOT/'shared/vendor/highlight.min.js').read_bytes()
    hub_web['two-surface.css'] = (ROOT/'shared/two_surface.css').read_bytes()
    hub_web['network-views.js'] = (ROOT/'shared/network_views.js').read_bytes()
    hub_web['human-views.js'] = (ROOT/'shared/human_views.js').read_bytes()
    hub_web['human-views.css'] = (ROOT/'shared/human_views.css').read_bytes()
    hub_web['paper-views.js'] = (ROOT/'shared/paper_views.js').read_bytes()
    hub_web['paper-views.css'] = (ROOT/'shared/paper_views.css').read_bytes()
    hub_web['issue-views.js'] = (ROOT/'shared/issue_views.js').read_bytes()
    hub_web['issue-views.css'] = (ROOT/'shared/issue_views.css').read_bytes()
    hub_web['orchestration-views.js'] = (ROOT/'shared/orchestration_views.js').read_bytes()
    hub_web['orchestration-views.css'] = (ROOT/'shared/orchestration_views.css').read_bytes()
    hub_web['chat-markdown.js'] = (ROOT/'shared/chat_markdown.js').read_bytes()
    hub_web['chat-markdown.css'] = (ROOT/'shared/chat_markdown.css').read_bytes()

    def read_web(name):
        return hub_web[name] if name in hub_web else (ROOT/'hub/web'/name).read_bytes()

    # Bundle Web 5-layer base CSS + 7 feature CSS into 2 clean stylesheets (12 HTTP requests -> 2)
    base_css = ('style.css', 'price-editor.css', 'workspace.css', 'minimal.css', 'two-surface.css', 'refresh.css')
    feat_css = ('human-views.css', 'paper-views.css', 'chat-markdown.css', 'issue-views.css', 'orchestration-views.css', 'onboarding.css', 'surface.css')
    hub_web['app-bundle.css'] = b'\n'.join(read_web(n) for n in base_css)
    hub_web['features-bundle.css'] = b'\n'.join(read_web(n) for n in feat_css)
    # Bundle 27 Web JS files into 2 ordered bundles (27 HTTP requests -> 2)
    core_js = ('highlight.min.js', 'site-views.js', 'app.js', 'price-editor.js', 'billing.js',
               'admin.js', 'monitor.js', 'chat-markdown.js', 'chat.js', 'accounts.js', 'recovery.js')
    feat_js = ('engine-views.js', 'network-views.js', 'engine.js', 'workspace.js', 'schedules.js',
               'projects.js', 'human-views.js', 'humans.js', 'orchestration-views.js', 'orchestration.js',
               'paper-views.js', 'papers.js', 'issue-views.js', 'issues.js', 'onboarding.js', 'closure.js', 'surface.js')
    hub_web['app-core-bundle.js'] = b';\n'.join(read_web(n) for n in core_js)
    hub_web['app-features-bundle.js'] = b';\n'.join(read_web(n) for n in feat_js)

    bundles = {k: hub_web[k] for k in ('app-bundle.css', 'features-bundle.css', 'app-core-bundle.js', 'app-features-bundle.js')}
    hub_web['index.html'] = _stamp_index_html((ROOT/'hub/web/index.html').read_bytes(), bundles)

    client_files = {'forge_engine.py': (ROOT/'shared/forge_engine.py').read_bytes()}
    files={n:(ROOT/'client/studio'/n).read_bytes() for n in ('index.html','app.js','style.css')}
    files['style.css']+=b'\n'+(ROOT/'client/studio/redesign.css').read_bytes()
    files['style.css']+=b'\n'+(ROOT/'shared/minimal.css').read_bytes()
    files['style.css']+=b'\n'+(ROOT/'shared/two_surface.css').read_bytes()
    files['style.css']+=b'\n'+(ROOT/'client/studio/refresh.css').read_bytes()
    files['style.css']+=b'\n'+(ROOT/'shared/human_views.css').read_bytes()
    files['style.css']+=b'\n'+(ROOT/'shared/paper_views.css').read_bytes()
    files['style.css']+=b'\n'+(ROOT/'shared/issue_views.css').read_bytes()
    files['style.css']+=b'\n'+(ROOT/'shared/chat_markdown.css').read_bytes()
    files['style.css']+=b'\n'+(ROOT/'shared/orchestration_views.css').read_bytes()
    files['app.js']=(ROOT/'shared/vendor/highlight.min.js').read_bytes()+b'\n'+(ROOT/'shared/source_views.js').read_bytes()+b'\n'+(ROOT/'shared/engine_views.js').read_bytes()+b'\n'+(ROOT/'client/studio/team.js').read_bytes()+b'\n'+(ROOT/'client/studio/forge.js').read_bytes()+b'\n'+files['app.js']
    files['app.js']=(ROOT/'shared/network_views.js').read_bytes()+b'\n'+files['app.js']
    files['app.js']=(ROOT/'shared/issue_views.js').read_bytes()+b'\n'+files['app.js']
    files['app.js']=(ROOT/'shared/paper_views.js').read_bytes()+b'\n'+files['app.js']
    files['app.js']=(ROOT/'shared/human_views.js').read_bytes()+b'\n'+files['app.js']
    files['app.js']=(ROOT/'shared/orchestration_views.js').read_bytes()+b'\n'+files['app.js']
    files['app.js']=(ROOT/'shared/chat_markdown.js').read_bytes()+b'\n'+files['app.js']
    files['SOURCE.json']=json.dumps({'version':'2.6.1','engine':'Forge 2.0','sha256':{n:hashlib.sha256(d).hexdigest() for n,d in files.items()}},sort_keys=True).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for name,data in sorted(files.items()):
            info=zipfile.ZipInfo(name,(2026,10,27,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;z.writestr(info,data)
    ui_zip = buf.getvalue()
    client_files['agent-studio.ui.zip'] = ui_zip

    if out_dir is not None:
        base = Path(out_dir)
        (base/'hub/web').mkdir(parents=True, exist_ok=True)
        (base/'client').mkdir(parents=True, exist_ok=True)
        for name, data in hub_web.items():
            (base/'hub/web'/name).write_bytes(data)
        for name, data in client_files.items():
            (base/'client'/name).write_bytes(data)
    elif not check_only:
        for name, data in hub_web.items():
            (ROOT/'hub/web'/name).write_bytes(data)
        for name, data in client_files.items():
            (ROOT/'client'/name).write_bytes(data)

    sha = hashlib.sha256(ui_zip).hexdigest()
    print(json.dumps({'bytes':len(ui_zip),'sha256':sha}))
    return {'hub_web': hub_web, 'client': client_files, 'bytes': len(ui_zip), 'sha256': sha}
if __name__=='__main__':main()
