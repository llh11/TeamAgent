"""Render the original vector mark and create a multi-resolution Windows icon."""
from pathlib import Path
import io
from PIL import Image
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
def main():
 svg=(ROOT/'shared/brand.svg').read_text(encoding='utf-8')
 out=ROOT/'deploy/backups/20261028/ui19';out.mkdir(parents=True,exist_ok=True)
 with sync_playwright() as p:
  browser=p.chromium.launch();page=browser.new_page(viewport={'width':512,'height':512},device_scale_factor=1)
  page.set_content('<style>html,body{margin:0;background:transparent}svg{display:block;width:512px;height:512px}</style>'+svg)
  data=page.screenshot(omit_background=True);browser.close()
 im=Image.open(io.BytesIO(data));im.save(ROOT/'client/teamagent.ico',format='ICO',sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
 im.save(out/'teamagent-icon.png')
 (ROOT/'hub/web/brand.svg').write_text(svg,encoding='utf-8')
 (out/'teamagent-icon.svg').write_text(svg,encoding='utf-8')
 print('Original SVG, PNG and 7-size Windows ICO built')
if __name__=='__main__':main()
