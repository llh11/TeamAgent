# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Render the actual task-list code with long fixtures, without production writes."""
import argparse
import json
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'deploy/backups/20261027/hub-layout'

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--baseline',action='store_true');parser.add_argument('--live',action='store_true');args=parser.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    base='http://199.7.140.112:8024' if args.live else 'http://127.0.0.1:18324'
    report={'live_assets':args.live,'synthetic_tasks':True,'production_tasks_modified':False,'views':[]}
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page(reduced_motion='reduce')
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        def route(r):
            path=r.request.url.removeprefix(base)
            if path in ('/','/s/style.css','/s/app.js'):
                if args.live:return r.continue_()
                name='index.html' if path=='/' else path.rsplit('/',1)[1]
                return r.fulfill(body=(ROOT/'hub/web'/name).read_bytes(),content_type='text/html' if name.endswith('html') else 'text/css' if name.endswith('css') else 'application/javascript')
            # Keep all production API writes/reads and unrelated scripts out of fixtures.
            if path.startswith('/s/') and path.endswith('.js'):return r.fulfill(body='',content_type='application/javascript')
            return r.fulfill(status=204,body='')
        page.route('**/*',route)
        page.goto(base+'/',wait_until='networkidle')
        def seed(count):
            page.evaluate('''count=>{
                window.scrollTo(0,0);$('app').hidden=false;$('login').hidden=true;
                ME={id:1,name:'验证管理员',role:'admin'};
                const o={members:Array.from({length:4},(_,i)=>({id:i+1,name:'测试成员 '+(i+1),agent:{state:'never'},activity:''})),tasks:Array.from({length:count},(_,i)=>({id:i+1,title:'布局验证任务 '+(i+1)+'：界面实现与交互检查',assignee:i%4+1,status:i%5===0?'done':i%7===0?'blocked':'todo',progress:i%5===0?100:25,est_min:15,deps:[]}))};
                O=o;renderList(o);
                $('tl').innerHTML='<div style="height:176px">时间轴布局测试资料</div>';
                $('clock').textContent='未开始';
                $('events').innerHTML=Array.from({length:50},(_,i)=>'<div class="ev"><time>12:30:00</time><span>测试团队动态 '+(i+1)+'：任务进度已更新</span></div>').join('');
            }''',count)
        for width,height in ((1440,1000),(1100,800),(1000,800),(768,1024),(390,844)):
            page.set_viewport_size({'width':width,'height':height})
            for count in (0,4,120):
                seed(count)
                geometry=page.evaluate('''()=>{
                    const rect=s=>{const r=document.querySelector(s).getBoundingClientRect();return {top:r.top+scrollY,bottom:r.bottom+scrollY,left:r.left,right:r.right,height:r.height}};
                    return {conversation:rect('.conv'),tasks:rect('#cols'),taskPanel:rect('#cols').top,activity:rect('.side'),header:rect('.top'),overflow:document.documentElement.scrollWidth>innerWidth+2,taskRows:document.querySelectorAll('.trow').length,feedScroll:document.querySelector('.feed').scrollHeight>document.querySelector('.feed').clientHeight};
                }''')
                row=dict(width=width,height=height,task_count=count,**geometry)
                if not args.baseline:
                    assert geometry['taskRows']==count
                    assert not geometry['overflow'],row
                    if width>1000:
                        assert abs(geometry['activity']['top']-geometry['conversation']['top'])<2,row
                        assert geometry['activity']['left']>=geometry['conversation']['right']-2,row
                        assert geometry['tasks']['top']>geometry['conversation']['bottom'],row
                        if count==120:
                            page.evaluate('window.scrollTo(0,1500)');page.wait_for_timeout(50)
                            sticky=page.locator('.side').bounding_box();header=page.locator('.top').bounding_box()
                            assert sticky['y']>=header['y']+header['height']-1,(sticky,header)
                            assert sticky['y']<110,sticky
                    else:
                        assert geometry['activity']['top']>=geometry['conversation']['bottom']-2,row
                        assert geometry['activity']['bottom']<geometry['tasks']['top'],row
                    assert geometry['feedScroll']
                report['views'].append(row)
                if count==120 and width in (1440,390):
                    page.evaluate('window.scrollTo(0,0)')
                    suffix='before' if args.baseline else 'live' if args.live else 'after'
                    page.screenshot(path=str(OUT/f'{suffix}-{width}.png'))
        assert not errors,errors
        browser.close()
    report['console_errors']=errors;report['ok']=not args.baseline
    suffix='before' if args.baseline else 'live' if args.live else 'after'
    (OUT/f'{suffix}-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ok':report['ok'],'checks':len(report['views']),'live_assets':args.live,'console_errors':errors}))

if __name__=='__main__':main()
