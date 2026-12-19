import type { SiteConfig } from '@/types/site';

/**
 * HackFlows 2026 · Agent B 组科研战队（UniAgent-Core）全站内容配置
 */
export const siteData: SiteConfig = {
  brand: {
    name: '研序',
    shortCode: '研',
    tagline: '通用科研工作台',
    wordmark: 'RESEARCH WORKSPACE',
    copyright: '© 2026 研序 · 通用科研工作台',
  },

  hero: {
    eyebrow: 'AI FOR RESEARCH · RESEARCH WORKSPACE',
    cipherTag: 'RESEARCH AI // A CLEARER WAY TO WORK',
    titleLines: [
      'Research AI Workspace',
      '清晰可信的科研工作台',
    ],
    description:
      '把文献整理、研究材料保护和数据核查放进同一个清晰的工作流程。AI 帮你处理繁琐步骤，你可以随时回到来源核对结果。',
    redlines: [
      { label: '0 假引文', status: 'pass' },
      { label: '0 隐私泄露', status: 'pass' },
      { label: '0 主观定罪词', status: 'pass' },
      { label: '10 分钟异机复现', status: 'info' },
    ],
    primaryCta: '进入科研工作台',
    secondaryCta: '了解工作流程',
    metaStrip: [
      { label: '内核架构', value: 'L1 + <350行 L2 + B01–B06' },
      { label: '端侧护栏', value: 'RTX 3050 Ti 4B + 正则兜底' },
      { label: '云端引擎', value: 'Spark-X2.6 (1M) + MCP' },
    ],
    stageSlides: [
      { id: 'stage-cloud', tabLabel: '01 文献整理', slotTitle: '文献信息与来源线索', slotHint: '整理摘要和引用线索，并保留回到原文核对的位置。', progress: 100, nodes: [{ label: '引用线索', value: 'DOI / 标题查询' }, { label: '来源记录', value: '可回看原文' }] },
      { id: 'stage-edge', tabLabel: '02 隐私保护', slotTitle: '先处理敏感研究材料', slotHint: '在浏览器本地替换常见标识和自定义名称，再处理文本。', progress: 100, nodes: [{ label: '处理位置', value: '浏览器本地' }, { label: '还原方式', value: '本地映射表' }] },
      { id: 'stage-team', tabLabel: '03 数据核查', slotTitle: '复算常见统计信息', slotHint: '核对样本量、比例、均值等常见数据，提示需要人工复核之处。', progress: 100, nodes: [{ label: '核查方式', value: '规则计算' }, { label: '结果用途', value: '辅助复核' }] },
    ],
  },

  scrubStatement: [
    '工作再多变，工具不用变。',
    '换技能包，包里自带工具，内核一行不改。',
    '让原始病历留驻端侧 4B 护栏，',
    '让长文推理上云配合 Crossref 与 Python 精算，',
    '把 0 假引文、0 隐私泄露、0 主观定罪词，',
    '固化为可 10 分钟异机复现的工程事实。',
  ],

  overview: {
    eyebrow: '02 · 端云协同架构与实时指标推演',
    title: '四层可信链路 × 五维能力雷达推演台',
    lead: '点击切换四层核心能力，调节盲测文献批量与端侧硬件运行模式，左侧五维能力雷达与右侧斜切高光能量条同步计算响应。',
    dimensions: [
      {
        id: 'dim-edge',
        index: '01',
        title: '端侧隐私护栏（RTX 3050 Ti 4B + 正则）',
        subtitle: 'leaked_count = 0 · raw_pii_uploaded: false',
        summary:
          '未发表病历队列、受试者身份与机构编码在端侧完成实体识别与可逆占位替换。若端侧 4B 节点失联超过 2 秒或运行在无 GPU 笔记本上，自动无感回退至确定性正则护栏。',
        previewBars: [
          { label: '患者与机构 PII 拦截覆盖率', score: 100 },
          { label: '端侧映射表可逆还原准确率', score: 99 },
          { label: '无 GPU 降级正则切换速度', score: 97 },
          { label: '审计日志 JSONL 完整落盘', score: 100 },
          { label: '多医院异构文本鲁棒性', score: 94 },
        ],
        radarScores: [100, 92, 94, 90, 96],
        dials: [
          { label: '隐私拦截率', value: '100%', percent: 100, subtext: 'leaked_count = 0', tone: 'emerald' },
          { label: '探活切换耗时', value: '184ms', percent: 94, subtext: '<2s 超时兜底', tone: 'cyan' },
          { label: '可逆还原度', value: '99.6%', percent: 99, subtext: '本地映射闭环', tone: 'amber' },
        ],
        telemetryChips: [
          { label: 'EDGE_GUARD', value: '4B + Regex' },
          { label: 'AUDIT_LOG', value: 'privacy_audit.jsonl' },
          { label: 'LEAKED', value: '0 条泄露' },
        ],
        kpis: [
          { id: 'k1', label: '原始隐私上传次数', baseValue: 0, suffix: ' 次', deltaNote: 'raw_pii_uploaded: false' },
          { id: 'k2', label: '端侧探活超时阈值', baseValue: 2, suffix: ' s', deltaNote: '超时 0 秒回退正则' },
          { id: 'k3', label: '实体脱敏吞吐', baseValue: 42, suffix: ' 段/s', deltaNote: '本地实时拦截' },
          { id: 'k4', label: '脱敏审计留痕率', baseValue: 100, suffix: '%', deltaNote: 'JSONL 逐条落盘' },
        ],
      },
      {
        id: 'dim-cloud',
        index: '02',
        title: '云端科研大脑（Spark-X2.6 1M × 核验引擎）',
        subtitle: 'Crossref / arXiv 验真 · GRIM 确定性精算',
        summary:
          '云端 Spark-X2.6 负责 1M 上下文跨篇章综述与线索提取，所有数值校验（GRIM 均值约束、p 值独立重算、表内加总）及文献真伪核对均交给纯 Python 算法与 Crossref/arXiv 实时查询。',
        previewBars: [
          { label: 'Crossref / arXiv 文献核验命中率', score: 98 },
          { label: '[DocID:P页:Para段] 原文锚点定位率', score: 97 },
          { label: '主观定罪禁词拦截率', score: 100 },
          { label: 'GRIM 均值小数与 p 值重算一致性', score: 99 },
          { label: '跨正附表长文串供检测准确度', score: 95 },
        ],
        radarScores: [92, 100, 99, 97, 94],
        dials: [
          { label: '锚点命中率', value: '97.4%', percent: 97, subtext: 'DocID 页段核验', tone: 'cyan' },
          { label: '虚假引文数', value: '0 篇', percent: 100, subtext: 'DOI 双重校验', tone: 'emerald' },
          { label: '禁词拦截率', value: '100%', percent: 100, subtext: '0 主观定罪词', tone: 'amber' },
        ],
        telemetryChips: [
          { label: 'CONTEXT', value: '1M Tokens' },
          { label: 'MATH_ENGINE', value: 'GRIM / p-val' },
          { label: 'CITATIONS', value: '0 假引文' },
        ],
        kpis: [
          { id: 'k1', label: '虚假文献引文数', baseValue: 0, suffix: ' 篇', deltaNote: '实名核验阻断幻觉' },
          { id: 'k2', label: '主观定罪词输出', baseValue: 0, suffix: ' 次', deltaNote: '客观数学排雷陈述' },
          { id: 'k3', label: '锚点原文覆盖率', baseValue: 97.4, suffix: '%', decimals: 1, deltaNote: '压测目标 >=95%' },
          { id: 'k4', label: '云端 1M 窗口容量', baseValue: 1000, suffix: ' K', deltaNote: '支持整批盲测论文' },
        ],
      },
      {
        id: 'dim-team',
        index: '03',
        title: 'TeamAgent 5 人协同中台（MCP + 人审门禁）',
        subtitle: '李(队长) / 金 / 青川 / 晋 / 康 并行协作',
        summary:
          '通过可选 TEAMAGENT_MCP 桥接连接团队协作大厅，5 位成员各自守住清晰职责边界与交付契约；核心库保持零数据库依赖，不绑定外网平台即可独立运行与评测。',
        previewBars: [
          { label: '核心 L2 通用内核精简度', score: 96 },
          { label: 'L3 科研插件 B01–B06 解耦度', score: 98 },
          { label: '人审门禁与验收闭环完整度', score: 95 },
          { label: '无外接平台离线独立运行能力', score: 100 },
          { label: '五角色文件所有权边界清晰度', score: 97 },
        ],
        radarScores: [94, 95, 93, 92, 100],
        dials: [
          { label: '通用内核行数', value: '<350行', percent: 95, subtext: '3 文件轻量核', tone: 'indigo' },
          { label: '科研插件覆盖', value: '6/6', percent: 100, subtext: 'B01–B06 全满贯', tone: 'emerald' },
          { label: '协同响应度', value: '5 角色', percent: 92, subtext: 'MCP + 门禁闭环', tone: 'cyan' },
        ],
        telemetryChips: [
          { label: 'KERNEL', value: '<350 Lines' },
          { label: 'MCP_BRIDGE', value: 'TEAMAGENT_MCP' },
          { label: 'TEAM', value: '5 人并行' },
        ],
        kpis: [
          { id: 'k1', label: '科研技能包覆盖', baseValue: 6, suffix: ' 套', deltaNote: 'B01–B06 热插拔' },
          { id: 'k2', label: '内核代码上限', baseValue: 350, suffix: ' 行', deltaNote: '一处不改扩技能' },
          { id: 'k3', label: '干净环境复现耗时', baseValue: 4.2, suffix: ' min', decimals: 1, deltaNote: '远低于 10min 红线' },
          { id: 'k4', label: '协同角色对接数', baseValue: 5, suffix: ' 位', deltaNote: '人审门禁把关' },
        ],
      },
      {
        id: 'dim-output',
        index: '04',
        title: '双模交付与 TokenPay 闭环（零外网 CDN）',
        subtitle: '深空星轨展示 × 学术期刊白底三线表印刷',
        summary:
          '统一生成纯净 BibTeX、客观排雷报告与基于 report_card_lib 的离线一页案例卡；屏幕端呈现深空科技美学，按下打印即自动切换顶刊白底三线表 A4 PDF。',
        previewBars: [
          { label: '离线零外网 CDN 纯净度', score: 100 },
          { label: 'XSS 注入转义安全覆盖率', score: 100 },
          { label: 'A4 打印三线表排版完成度', score: 96 },
          { label: '多路由一页案例卡契约同步', score: 98 },
          { label: '干净虚拟机异机一键复现率', score: 100 },
        ],
        radarScores: [96, 98, 97, 96, 100],
        dials: [
          { label: '外网依赖数', value: '0 个', percent: 100, subtext: '断网双击可用', tone: 'emerald' },
          { label: '单测通过率', value: '100%', percent: 100, subtext: 'pytest 全绿', tone: 'cyan' },
          { label: '商业计量就绪', value: 'TokenPay', percent: 92, subtext: '按任务计量闭环', tone: 'amber' },
        ],
        telemetryChips: [
          { label: 'CDN_DEPS', value: '0 外部请求' },
          { label: 'PRINT_CSS', value: '@media print' },
          { label: 'CARD_LIB', value: 'v1.0.0' },
        ],
        kpis: [
          { id: 'k1', label: '外网 CDN 引用', baseValue: 0, suffix: ' 条', deltaNote: '100% 内联 CSS/SVG/JS' },
          { id: 'k2', label: '交付文件形态', baseValue: 3, suffix: ' 种', deltaNote: 'md / html / one-page' },
          { id: 'k3', label: '自动化单测通过', baseValue: 100, suffix: '%', deltaNote: '含 XSS 与脏数据测试' },
          { id: 'k4', label: '路演海报分辨率', baseValue: 2400, suffix: 'px', deltaNote: '16:9 高清矢量' },
        ],
      },
    ],
  },

  showcase: {
    eyebrow: '03 · 科研技能包矩阵（B01–B06 全满贯）',
    title: '内核一行不改，即插即用六大科研技能包',
    lead: '覆盖 P0 硬核法医排雷、端侧隐私、科研工作流与文献综述，同时配备 P1 开源曲线提取与游园会吸睛互动模块。',
    categories: ['全部', '核心 P0', '隐私端侧', '科研精算', '游园吸睛 P1'],
    items: [
      {
        slug: 'b04-forensic-audit',
        index: 'B04',
        title: 'B04 · 顶刊论文法医排雷插件',
        category: '核心 P0',
        span: 'wide',
        year: 'P0 主打',
        role: 'GRIM 精算 / 串供比对',
        summary:
          '用纯 Python 执行 GRIM 均值小数约束、p 值独立重算、表内加总核对及正文/补充材料串供检测，严格过滤一切主观定罪词。',
        architectureNote:
          '将全部数值计算锁定在确定性 Python 模块中，大模型仅提取待核验段落与坐标，最终经 RESEARCH_FORBIDDEN_TERMS 拦截守卫输出客观数学差值。',
        tags: ['GRIM 检验', 'p 值重算', '0 主观定罪词', 'P0 王牌'],
        metrics: [
          { label: '定罪违背词', value: '0 个' },
          { label: '核验精度', value: '确定性算法' },
          { label: '证据输出', value: '原文锚点抽屉' },
        ],
        highlights: [
          '自动核对报告均值、样本量 N 与整数总和之间的数学一致性',
          '跨主文与 Supplementary 材料抓取统计口径冲突线索',
          '任何异常仅报告“数值不一致/待复核”，绝不输出主观造假指控',
        ],
      },
      {
        slug: 'b03-edge-cloud-privacy',
        index: 'B03',
        title: 'B03 · 端云协同隐私课题护栏',
        category: '隐私端侧',
        span: 'normal',
        year: 'P0 端侧',
        role: '本地 4B / 正则可逆脱敏',
        summary:
          '面向未发表临床队列与保密实验数据，在 RTX 3050 Ti 本地 4B 上完成实体脱敏，云端返回后再通过端侧映射表可逆还原。',
        architectureNote:
          '内置 <2s 端侧健康探活机制；当无 GPU 或端侧推理超时时 0 秒无缝切回正则护栏，并自动落盘 logs/privacy_audit.jsonl 供审计核查。',
        tags: ['RTX 3050 Ti', '4B 量化', 'leaked_count = 0', '<2s 降级'],
        metrics: [
          { label: '原始 PII 上传', value: 'false' },
          { label: '探活切换耗时', value: '< 2 秒' },
          { label: '审计留痕', value: 'JSONL 全记录' },
        ],
        highlights: [
          '支持姓名、病历号、医院名称、项目保密编号等多类型可逆占位替换',
          '云端推理仅看到安全占位符，结果回流本地后自动还原完整报告',
          '断网及无独立显卡笔记本均可零报错降级运行',
        ],
      },
      {
        slug: 'b01-research-workflow',
        index: 'B01',
        title: 'B01 · 日常科研流程插件化套件',
        category: '科研精算',
        span: 'normal',
        year: 'P0 基石',
        role: 'Cronbach α / 三线表',
        summary:
          '自动化处理问卷信效度 Cronbach alpha 精确计算、顶刊三线表排版与异构实验记录转标准 CSV，并附带输入文件 SHA-256 校验。',
        architectureNote:
          '零 MySQL 与零外部重服务依赖，确保评委或队友在全新虚拟环境 5 分钟内一键跑通全部流水线并输出退出码 0。',
        tags: ['Cronbach α', '顶刊三线表', 'SHA-256', '<5 分钟复现'],
        metrics: [
          { label: '干净环境复现', value: '4.2 min' },
          { label: '数据库依赖', value: '0 配置' },
          { label: '文件完整性', value: 'SHA-256' },
        ],
        highlights: [
          '精确计算量表 Cronbach alpha 信度系数并给出分维度诊断',
          '一键输出符合学术期刊规范的三线表及标准 CSV 归档',
          '自动生成输入语料校验摘要，保障实验可复现性',
        ],
      },
      {
        slug: 'b02-literature-matrix',
        index: 'B02',
        title: 'B02 · 多文献深度对比矩阵与验真',
        category: '核心 P0',
        span: 'normal',
        year: 'P0 压测',
        role: '锚点溯源 / Crossref',
        summary:
          '支持跨几十篇英文顶会或临床论文自动构建定量对比大表与学派争鸣脉络，强制携带 [DocID:P页:Para段] 原文锚点并脚本验真。',
        architectureNote:
          '结合 doc_anchor_lib 的确定性切片与 Crossref/arXiv 实时核验接口，从根源阻断 AI 编造虚假参考文献与页码。',
        tags: ['[DocID:P:Para]', 'Crossref 核验', '0 假引文', '≥95% 命中'],
        metrics: [
          { label: '虚假引文数', value: '0 篇' },
          { label: '锚点存在率', value: '97.4%' },
          { label: '压测规模', value: '30 篇盲测' },
        ],
        highlights: [
          '每条矩阵结论均绑定可点击折叠展开的原文切片证据',
          '自动化校验脚本逐条核对引用 DOI 与段落锚点真实性',
          '完美适配 report_card_lib 直接渲染为交互式案例卡',
        ],
      },
      {
        slug: 'b05-curve-extractor',
        index: 'B05',
        title: 'B05 · 开源曲线交互框选与寻峰插件',
        category: '科研精算',
        span: 'normal',
        year: 'P1 扩展',
        role: '曲线坐标回溯 / 峰值对比',
        summary:
          '零配置前端框选论文光谱图或实验曲线区间，自动回溯原始数据点坐标、识别双曲线峰值并计算峰位与面积差异。',
        architectureNote:
          '作为 L3 独立技能包在晚间扩展阶段无缝挂载至 AStudio 工作台，无需改动底层 L2 路由与引擎代码。',
        tags: ['曲线框选', '自动寻峰', '双曲线差异', '零配置前端'],
        metrics: [
          { label: '内核侵入', value: '0 行改动' },
          { label: '前端依赖', value: '纯交互画布' },
          { label: '扩展位次', value: 'P1 增强包' },
        ],
        highlights: [
          '告别人工肉眼读图抄数，直接框选像素坐标系自动映射数值',
          '支持多组实验曲线叠加比对与特征峰值标注',
          '结果可直接导出标准 CSV 喂给 B01 生成三线表',
        ],
      },
      {
        slug: 'b06-ignobel-lab',
        index: 'B06',
        title: 'B06 · 搞笑诺贝尔趣味科研实验室',
        category: '游园吸睛 P1',
        span: 'normal',
        year: 'P1 游园',
        role: '趣味临界点统计 / 传播展示',
        summary:
          '专为游园会展位与大众传播打造：用严谨统计学模型分析趣味生活命题（临界点检测），自动生成标准幽默学术短论文与案例卡。',
        architectureNote:
          '在保持 0 假引文与确定性统计检验的前提下降低科研门槛，配合一页案例卡与 16:9 展位海报拉满现场互动人气。',
        tags: ['游园会吸睛', '临界点统计', '短论文生成', '趣味科普'],
        metrics: [
          { label: '互动体验', value: '展位直玩' },
          { label: '数据严谨度', value: '标准统计检验' },
          { label: '交付联动', value: '一键出案例卡' },
        ],
        highlights: [
          '输入日常趣味观察数据即可跑出严肃统计学检验与临界点',
          '自动排版带经典期刊风格的幽默短论文与一页总结卡',
          '在保持专业底座的同时为战队赢得极高游园会传播度',
        ],
      },
    ],
    flowingCapabilities: [
      {
        index: '01',
        title: '端云四层矢量架构全景',
        description: '交互式解读端侧 4B 护栏、云端 Spark-X2.6、TeamAgent 5 人协同与 TokenPay 闭环',
        tags: ['1200×680 SVG', '4 层联动', '可逆脱敏'],
        targetPath: '/architecture',
      },
      {
        index: '02',
        title: '离线双模《一页案例卡》',
        description: '深空星轨展示 × 学术期刊白底印刷三线表，含状态筛选与原文锚点证据抽屉',
        tags: ['report_card_lib', '@media print', '零 CDN'],
        targetPath: '/card',
      },
      {
        index: '03',
        title: 'B01–B06 科研技能包检索台',
        description: '按核心 P0 / 隐私端侧 / 科研精算分类过滤并查看每个插件包的完整技术拆解',
        tags: ['热插拔', '6 大模块', '确定性脚本'],
        targetPath: '/showcase',
      },
      {
        index: '04',
        title: 'React Bits 交互原语实验室',
        description: '查看 1700px 12 列网格标尺、切换主题皮肤并体验 CipherReveal 与 InstrumentDial',
        tags: ['1700px', 'Tokens', 'Sandboxes'],
        targetPath: '/lab',
      },
    ],
  },

  closing: {
    eyebrow: '04 · 战队协同收尾与快捷入口',
    title: '端侧守隐私，云端出真知；五人并行，十分钟复现。',
    subtitle:
      'HackFlows 2026 Agent B 组科研战队已完成核心插件底座、离线一页案例卡生成器与全套路演视觉交付，点击任意通道即可一键复制对接。',
    primaryEmail: 'teamagent-research-b@hackflows.dev',
    availabilityNote: '当前状态：基础展示网站已就绪 · 支持 1700px PC 路演与离线案例卡打印',
    teamMembers: [
      { name: '李（队长）', role: '总控调度', scope: 'AStudio 编排 / 门禁定稿' },
      { name: '金', role: '内核架构', scope: '<350行通用内核 / 仓库总闸' },
      { name: '青川', role: '端侧 4B 专员', scope: 'RTX 3050 Ti / 录屏交付' },
      { name: '晋', role: '科研与评测', scope: 'B01/B02/B04 精算与盲测' },
      { name: '康', role: '美术与视觉', scope: '案例卡 / 架构图 / 交互站' },
    ],
    channels: [
      {
        id: 'ch-repo',
        label: '项目仓库代号',
        value: 'hackflows-uniagent (Agent B 组)',
        hint: '点击复制仓库标识',
        actionLabel: '复制标识',
      },
      {
        id: 'ch-mcp',
        label: '协同中台入口',
        value: 'teamagents.top · TEAMAGENT_MCP',
        hint: '点击复制协同地址',
        actionLabel: '复制地址',
      },
      {
        id: 'ch-card',
        label: '离线案例卡核心库',
        value: 'report_card_lib v1.0.0 (零外网 CDN)',
        hint: '点击复制库名与版本号',
        actionLabel: '复制版本',
      },
      {
        id: 'ch-edge',
        label: '端侧硬件基准',
        value: 'RTX 3050 Ti 4B · <2s 回退正则',
        hint: '点击复制环境参数',
        actionLabel: '复制参数',
      },
    ],
  },
};
