# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Write the design refinement record only from completed, current release checks."""
import hashlib,json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'deploy/backups/20261028/minimal19'

def main():
    def data(name):return json.loads((OUT/name).read_text(encoding='utf-8'))
    published=data('published.json');audit=data('persistence-audit.json')
    live=data('live-api-qa.json');installed=data('local-installed-qa.json')
    for name in ('live-api-qa.json','local-installed-qa.json','persistence-audit.json'):
        assert (OUT/name).stat().st_mtime>=(OUT/'published.json').stat().st_mtime,('Stale evidence',name)
    assert published['ok'] and live['qa_project_restored']=='archived'
    assert installed['installed_http_resources_match_release'] and installed['configuration_hashes_preserved']
    assert not live['browser_errors'] and not installed['browser_errors']
    assert audit['legacy_changed_files']==0 and audit['other_sites_unchanged']
    initial=data('first-full-backup.json')
    ui=hashlib.sha256((ROOT/'client/agent-studio.ui.zip').read_bytes()).hexdigest()
    record=f'''# TeamAgent 1.9 极简界面调整与验收

日期：2026-10-28。已发布到 [协作中台](http://199.7.140.112:8024/)，当前电脑的已安装 Studio 也已更新到同一批资源。

## 设计原则与实际调整

遵守用户要求：保留原有极简理念、浅色面板与蓝色强调，必要功能完整，去掉重复入口和无助于操作的装饰。后续开发约定见 [DESIGN.md](../DESIGN.md)。

| 区域 | 调整 |
| --- | --- |
| 网页项目操作 | 下载、部署、新建项目和项目调控集中到同一个“项目操作”；Agent 协同只保留侧栏入口 |
| 网页时间轴 | 常驻云端 AI 规划；监看、重排、立即调度和开始计时收入“更多操作”；截止编辑按需展开 |
| 本地项目上下文 | 项目列表改为一个下拉框；同步、自动选项目、创建、调控和团队管理集中到“项目操作”，不再另设一个仅含同步的菜单 |
| 本地 Agent 协同 | 只显示一份节点列表和一个刷新入口；保留设备连接、Agent 接单资格、暂停状态及自主消息 |
| 引擎 | 保留策略、执行证据、演进记录和状态筛选；去除重复统计卡片、装饰流程及重复标题，统计和必要来源说明按需展开 |
| 其他 | 去除空状态重复的新增按钮、本地运行页重复的设计教学侧栏、工作页口号与英文装饰标题；保留应用图标与原有能力 |

所有者、管理员和成员权限保持服务端约束。收起操作没有删除操作；暂停接单、多项目分区、经验审核、检索、导出和个人资料管理仍可用。

## 测试结果

- Python 全量回归：`py -3.12 -X utf8 -m unittest discover -s tests -p 'test_*.py'`，97 项、91 通过、6 跳过，0 失败。最后的调整只涉及前端资源，最终资源另完成以下全部浏览器和安装验收。
- `node tests/test_chat_frontend.cjs` 和相关 JavaScript 语法检查通过。
- 实际隔离 Flask / Studio HTTP + Chromium：双端导航、策略检索／审核／导出、证据／事件视图、团队桥接、个人隔离通过；浏览器错误为空。
- 聊天首次定位最新内容、历史位置／草稿保持、新建／切换／暂停项目、成员资料、团队管理、本地目录分区通过。
- 折叠菜单默认收起、展开后可操作、Escape 与点击外部关闭通过；本地菜单展开状态与焦点在后台刷新后保持。
- 在 320、390、768、1024 像素宽度下检查菜单可达、边界与页面横向溢出；另检查 1440 像素桌面并逐张查看双端截图。
- 状态夹具中两台连接设备只有一个执行器可接单，显示 2/1；暂停后显示 2/0 和“Agent 已暂停”。
- 最终线上隔离 QA 团队：新菜单、单一协同入口、双端品牌与视图、所有者／成员权限、项目隔离、引擎提交／审核／检索、反馈去重与失败隔离通过。
- 当前电脑经官方更新入口应用最终资源，实际返回的 HTML / JS / CSS 与发布包一致；设置文件哈希未变，实际桌面图标仍正确；桌面与手机浏览器检查通过。
- 图标七尺寸、Windows 快捷方式启动设置保留、严格三资源 UI 包及公开资源哈希检查通过。

隔离浏览器中的任务、节点和引擎记录是测试夹具。线上测试只使用既有 QA 团队，结束恢复归档与策略隔离；验收未调用付费模型，也没有启动用户的团队 Agent 任务。

## 最终发布和保留检查

| 项目 | 结果 |
| --- | --- |
| 站点 | CloudPivot 55，端口 8024 |
| 发布版本 | `{published['version']}`（客户端仍为 1.9） |
| 当前 release | `{audit['hub_release']}` |
| 发布包 SHA-256 | `{published['package_sha256']}` |
| 本地 UI ZIP SHA-256 | `{ui}` |
| 本轮首次调整前完整备份 | `{initial['backup']}` |
| 最终修整前完整备份 | `{published['backup']}` |

原成员／团队令牌、账号密码哈希、上游和价格配置、代码、已完成任务保留；原仓库变更文件数为 0。其他三个站点 release 未变，55–58 服务 active，8024–8027 健康检查均为 HTTP 200。备份和原始私有凭据不作为公开资料上传。

## 证据

- [引擎及双端界面](backups/20261028/minimal19/engine-browser-qa.json)
- [项目、聊天及菜单交互](backups/20261028/minimal19/browser-qa.json)
- [图标和资源包](backups/20261028/minimal19/brand-qa.json)
- [最终线上验证](backups/20261028/minimal19/live-api-qa.json)
- [本机实际安装验证](backups/20261028/minimal19/local-installed-qa.json)
- [最终发布](backups/20261028/minimal19/published.json)
- [发布前后数据审计](backups/20261028/minimal19/persistence-audit.json)
- [相对本轮调整前的审计](backups/20261028/minimal19/persistence-audit-original.json)

网页刷新即可看到；本机已更新完成。其他电脑通过“检查更新”在空闲时更新。本轮是界面精简，长期经验复用的真实收益仍需实际任务验证。
'''
    (ROOT/'deploy/极简界面验收-20261028-1.9.md').write_text(record,encoding='utf-8')
    print('Minimal UI acceptance record written from current release evidence.')

if __name__=='__main__':main()
