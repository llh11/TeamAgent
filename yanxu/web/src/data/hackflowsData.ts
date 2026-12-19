import type { ArchLayerDetail, CaseBundleData, ResearchScene } from '@/types/site';

export const ARCHITECTURE_LAYERS: ArchLayerDetail[] = [
  {
    id: 'layer-edge',
    code: 'LAYER 01 // EDGE GUARD',
    title: '端侧隐私护栏（4B 模型 + 正则兜底）',
    subtitle: 'leaked_count = 0 · 原始敏感数据全程不出本地',
    tone: 'emerald',
    summary:
      '所有未发表临床病历、受试者编号与保密科研参数首先经过端侧 RTX 3050 Ti 4B 量化模型做语义识别与可逆占位替换。若检测到无独立显卡或推理服务超时超过 2 秒，自动 0 秒切换确定性正则脱敏网关，并将每一笔脱敏记录写入 logs/privacy_audit.jsonl。',
    specs: [
      { label: '本地模型规格', value: 'Spark-4B Q4（RTX 3050 Ti 4GB）' },
      { label: '容错降级策略', value: '<2s 健康探活自动切换正则' },
      { label: '审计日志格式', value: 'logs/privacy_audit.jsonl' },
    ],
    guarantees: [
      '严格保证 raw_pii_uploaded: false 与 leaked_count = 0',
      '本地维护可逆实体映射表，云端结果回流后自动还原',
      '在无 GPU 普通笔记本上可跳过模型加载，毫秒级完成正则脱敏',
    ],
    relatedSlug: 'b03-edge-cloud-privacy',
  },
  {
    id: 'layer-cloud',
    code: 'LAYER 02 // CLOUD BRAIN',
    title: '云端科研大脑（AStudio × Spark-X2.6）',
    subtitle: '1M 长上下文推理 · Crossref/arXiv 验真 · Python 精算',
    tone: 'cyan',
    summary:
      '讯飞 AStudio /init 提供技能包热插拔入口，Spark-X2.6（1M 上下文）只处理去敏后的学术段落与跨文献脉络梳理；所有涉及数学计算、文献 DOI 真实性及主观措辞风控的环节，均交由纯 Python 确定性引擎和外部权威数据库实时核验。',
    specs: [
      { label: '长文本窗口', value: 'Spark-X2.6 · 1,000,000 Tokens' },
      { label: '引文验真通道', value: 'Crossref API + arXiv 实时查重' },
      { label: '精算与合规', value: 'GRIM / p值 / RESEARCH_FORBIDDEN_TERMS' },
    ],
    guarantees: [
      '拦截任何 AI 幻觉编造的参考文献，做到 0 假引文',
      '硬隔离学术排雷中的主观定罪词汇，只给客观数学差异',
      '所有定量结论均附带 [DocID:P页:Para段] 原文溯源坐标',
    ],
    relatedSlug: 'b04-forensic-audit',
  },
  {
    id: 'layer-team',
    code: 'LAYER 03 // TEAMAGENT HUB',
    title: 'TeamAgent 5 人协同中台',
    subtitle: 'MCP 协议桥接 · 人工审批门禁 · 职责硬隔离',
    tone: 'indigo',
    summary:
      'TeamAgent 作为可选外部协作中台（TEAMAGENT_MCP=off|on），串联 李（队长）/ 金 / 青川 / 晋 / 康 五名队员的并行开发与材料归总。核心代码仓不依赖外部数据库，所有高风险修改与阶段交付均经过人审门禁签收把关。',
    specs: [
      { label: '协作成员规模', value: '5 人并行（总控/内核/端侧/科研/美术）' },
      { label: '桥接耦合度', value: '约 20 行可选 MCP 桥接代码' },
      { label: '复现时间红线', value: '<10 分钟干净环境一键复现' },
    ],
    guarantees: [
      '离线状态下关闭 TEAMAGENT_MCP 仍可完整跑通科研主流程',
      '明确文件所有权边界，消除多 Agent 并行冲突',
      '关键节点留存截图与日志证据，支持评委现场复核',
    ],
    relatedSlug: 'b01-research-workflow',
  },
  {
    id: 'layer-output',
    code: 'LAYER 04 // VERIFIED OUTPUTS',
    title: '高可信科研产出与双模案例卡',
    subtitle: '纯净 BibTeX · 客观排雷 · 零 CDN 一页卡 · TokenPay',
    tone: 'amber',
    summary:
      '最终产物统一按结构化 bundle.json 输出：包括核验通过的纯净 BibTeX、客观数学排雷报告、基于 report_card_lib 生成的零外网 CDN《一页案例卡》（支持屏幕深空星轨展示与 @media print 学术期刊白底三线表印刷），并对接 TokenPay 按技能包与任务量形成商业计量闭环。',
    specs: [
      { label: '核心渲染包', value: 'report_card_lib v1.0.0（零三方依赖）' },
      { label: '视觉双模', value: '深海夜空展示 / 学术期刊三线表打印' },
      { label: '路演与商业化', value: '16:9 封面 + TokenPay 计量闭环' },
    ],
    guarantees: [
      '所有输出 HTML 100% 内联 CSS/SVG/JS，断网双击即可渲染',
      '全字段 HTML 转义防护，免疫任意恶意脚本注入',
      '端侧映射表在最后一跳本地还原实体，完成安全闭环',
    ],
    relatedSlug: 'b02-literature-matrix',
  },
];

export const DEMO_CASE_BUNDLE: CaseBundleData = {
  title: 'TeamAgent × AStudio · 端云零幻觉科研插件底座评测卡',
  subtitle: 'HackFlows 2026 Agent B 组科研战队 · 确定性算法核验 × 端侧 4B 隐私脱敏 × 原文锚点溯源',
  meta: {
    project: 'UniAgent-Core v1.0',
    track: 'HackFlows 2026 · Agent B 组科研',
    generated_at: '在线交互同步版 · 同构 report_card_lib 契约',
  },
  badges: [
    { label: '0 假引文', status: 'pass' },
    { label: '0 隐私泄露', status: 'pass' },
    { label: '0 主观定罪词', status: 'pass' },
    { label: '10 分钟异机复现', status: 'info' },
  ],
  kpis: [
    { label: '虚假文献引文数', value: '0 篇', subtext: 'Crossref / arXiv 实时核验', tone: 'emerald' },
    { label: '端侧隐私泄露次数', value: '0 次', subtext: 'RTX 3050 Ti 4B + 正则可逆兜底', tone: 'cyan' },
    { label: '锚点原文覆盖率', value: '97.4%', subtext: '[DocID:P页:Para段] 自动验真', tone: 'amber' },
    { label: '干净环境复现耗时', value: '4.2 min', subtext: '零数据库配置 · 退出码 0', tone: 'indigo' },
  ],
  matrix: {
    columns: ['科研插件包', '确定性核验机制', '端云隐私路由', '客观排雷指标', '复现状态'],
    rows: [
      ['B04 顶刊论文法医排雷', 'GRIM 均值小数 + p 值独立重算', '脱敏摘要上云 · 数值本地计算', '0 主观定罪词', '已通过'],
      ['B03 端云协同隐私课题', '本地 4B 实体脱敏 + 映射表还原', 'leaked_count = 0（<2s 降级正则）', '100% 审计留痕', '已通过'],
      ['B01 日常科研流程插件', 'Cronbach α 精确计算 + 三线表生成', '全本地零外传 · SHA-256 校验', '零配置 5 分钟复现', '已通过'],
      ['B02 多文献深度对比矩阵', '跨论文定量指标表 + 锚点存在性验证', '仅传输去敏学术段落', '锚点命中≥95%', '已通过'],
    ],
  },
  findings: [
    {
      id: 'F-01',
      title: 'B04 GRIM 与表内加总一致性通过纯 Python 重算',
      status: 'pass',
      category: '法医排雷',
      metric: '0 违背词',
      summary:
        '所有数值异常仅输出客观数学差值与核验建议，严格经由 RESEARCH_FORBIDDEN_TERMS 拦截主观定罪表述。',
      anchor_id: 'DocA:P4:Para2',
    },
    {
      id: 'F-02',
      title: 'B03 本地 4B 隐私护栏压测验证 raw_pii_uploaded = false',
      status: 'pass',
      category: '隐私安全',
      metric: 'leaked = 0',
      summary:
        '断网或本地 RTX 3050 Ti 4B 服务超时 <2s 自动切换确定性正则替换，确保原始病历/受试者信息不出域。',
      anchor_id: 'DocB:P2:Para1',
    },
    {
      id: 'F-03',
      title: 'B02 跨文献对比矩阵发现 1 处统计口径跨年差异',
      status: 'warn',
      category: '文献对比',
      metric: '需人工复核',
      summary:
        '两篇临床队列论文对随访终点时间窗定义相差 30 天，已自动标注为可比性提示交由人审门禁确认。',
      anchor_id: 'DocC:P7:Para4',
    },
    {
      id: 'F-04',
      title: 'TeamAgent 5 人协同链路与 TokenPay 闭环就绪',
      status: 'info',
      category: '协同交付',
      metric: '5 角色对齐',
      summary:
        '李（队长）/ 金 / 青川 / 晋 / 康 经由可选 MCP 桥接同步任务单与案例卡交付。',
      anchor_id: 'DocD:P1:Para1',
    },
  ],
  audit_trace: [
    {
      id: 'DocA:P4:Para2',
      anchor: 'DocA:P4:Para2',
      source: 'Supplementary Table S2 · 样本统计校验',
      quote:
        'Reported N=42 with subgroup mean 6.38; deterministic GRIM test verifies integer sum 268 yields exact mean 6.3809.',
      status: 'pass',
      note: '纯 Python 精算结果与正文完全一致，未发现小数舍入矛盾。',
    },
    {
      id: 'DocB:P2:Para1',
      anchor: 'DocB:P2:Para1',
      source: 'logs/privacy_audit.jsonl · 端侧脱敏审计日志',
      quote:
        '{"mode": "local_4b_with_regex_guard", "leaked_count": 0, "raw_pii_uploaded": false, "latency_ms": 184}',
      status: 'pass',
      note: '本地正则 + 4B 双重脱敏成功拦截全部 14 处患者标识与机构号。',
    },
    {
      id: 'DocC:P7:Para4',
      anchor: 'DocC:P7:Para4',
      source: 'Cohort Paper 2024 vs 2025 · 终点指标段落',
      quote:
        'Primary composite outcome was assessed at 90 days post-discharge (vs. 60 days in baseline study).',
      status: 'warn',
      note: '客观标记时间窗差异供审稿人审阅，不使用任何主观否定词。',
    },
    {
      id: 'DocD:P1:Para1',
      anchor: 'DocD:P1:Para1',
      source: 'TeamAgent MCP 协同台 · 验收门禁记录',
      quote:
        'All P0 research packs verified on clean environment within 4.2 minutes; TokenPay & Case Card assets archived.',
      status: 'info',
      note: '符合 <10 分钟异机复现与双模式印刷级视觉验收标准。',
    },
  ],
  outline_markdown:
    'L1 入口层（AStudio /init 与双模一页案例卡）+ L2 <350 行通用内核（privacy_router / evidence_validator / mcp_server）+ L3 B01–B06 科研技能包。',
};

export const SCENE_CASE_BUNDLES: Record<ResearchScene, CaseBundleData> = {
  compare: {
    title: 'B02 · 多文献深度对比与零幻觉开题',
    subtitle: '1M 超长上下文锚点精读 · Crossref / arXiv 实名核验 · 0 假引文 BibTeX 红线',
    meta: {
      project: 'doc_anchor_lib + cite_verify_lib',
      track: 'HackFlows 2026 · Agent B组 (金)',
      generated_at: '内置真实样本对齐版',
    },
    badges: [
      { label: '0 假引文', status: 'pass' },
      { label: '0 隐私泄露', status: 'pass' },
      { label: '0 主观定罪词', status: 'pass' },
      { label: '10 分钟异机复现', status: 'info' },
    ],
    kpis: [
      { label: '解析文献 / 锚点', value: '2 篇 / 6 锚点', subtext: '全局唯一段落溯源', tone: 'cyan' },
      { label: '1M 上下文预算', value: '208 tok', subtext: 'PASS (远低于 1M)', tone: 'emerald' },
      { label: '权威核验通过', value: '2/3 条', subtext: 'Crossref / arXiv 核验', tone: 'amber' },
      { label: '假引文拦截', value: '拦截 1 条', subtext: 'BibTeX 0 假引文', tone: 'indigo' },
    ],
    matrix: {
      columns: ['文献 ID', '文献标题', '预算 Token', '原文锚点跨度', '核心结论'],
      rows: [
        ['D01', 'Attention Is All You Need & Long-Context Scaling Benchmark', '106', 'D01_p1_c01 ~ D01_p1_c03', '对比 1M 上下文与切片 RAG 基线'],
        ['D02', 'Privacy-Preserving Edge-Cloud Collaborative Scientific Agents', '102', 'D02_p1_c01 ~ D02_p1_c03', '本地 4B 脱敏后 F1=0.87 且零泄露'],
      ],
    },
    findings: [
      {
        id: 'CITE-01',
        title: '[VERIFIED] 10.48550/arXiv.1706.03762',
        status: 'pass',
        category: 'arxiv',
        metric: '置信度 0.99',
        summary: 'Attention Is All You Need (Vaswani et al., 2017) 实名核验通过并写入 BibTeX。',
        anchor_id: 'D01_p1_c03',
      },
      {
        id: 'CITE-02',
        title: '[UNVERIFIED] 10.9999/fake.2026.0001',
        status: 'warn',
        category: 'redline_blocker',
        metric: '已拦截剔除',
        summary: '疑似测试保留或编造号段，已被 cite_verify_lib 强标拦截，禁止进入 BibTeX。',
        anchor_id: 'D01_p1_c03',
      },
      {
        id: 'CITE-03',
        title: '[VERIFIED] 10.48550/arXiv.1810.04805',
        status: 'pass',
        category: 'arxiv',
        metric: '置信度 0.99',
        summary: 'BERT (Devlin et al., 2018) 实名核验通过。',
        anchor_id: 'D02_p1_c03',
      },
    ],
    audit_trace: [
      {
        id: 'D01_p1_c03',
        anchor: 'D01_p1_c03',
        source: 'cite_verify_lib@1.0.0',
        quote: 'VERIFIED 10.48550/arXiv.1706.03762 ｜ BLOCKED 10.9999/fake.2026.0001',
        status: 'pass',
        note: 'BibTeX 仅产出真实核验条目，守住 0 假引文红线。',
      },
    ],
    outline_markdown: 'doc_anchor_lib × cite_verify_lib 真实契约产出 · 支持在首页 B02 实时运行后刷新数据。',
  },
  private: {
    title: 'B03 · 端云协同隐私脱敏与改参双测',
    subtitle: '端侧可逆脱敏 leaked_count = 0 · 云端建模 · 单变量隔离改参对比',
    meta: {
      project: 'privacy_vault_lib + TokenPay',
      track: 'HackFlows 2026 · Agent B组 (青川)',
      generated_at: '内置真实样本对齐版',
    },
    badges: [
      { label: '0 假引文', status: 'pass' },
      { label: '0 隐私泄露', status: 'pass' },
      { label: '0 主观定罪词', status: 'pass' },
      { label: '10 分钟异机复现', status: 'info' },
    ],
    kpis: [
      { label: '脱敏敏感实体', value: '5 个', subtext: '4B + 正则可逆 Vault', tone: 'cyan' },
      { label: '隐私泄露审计', value: 'leaked = 0', subtext: 'PASS (0 出端)', tone: 'emerald' },
      { label: '隔离改参校验', value: '单变量有效', subtext: '仅改 learning_rate', tone: 'amber' },
      { label: '本地无损还原', value: '5/5 映射', subtext: '100% 精确还原', tone: 'indigo' },
    ],
    matrix: {
      columns: ['对比项', 'Run A 基线', 'Run B 对比', '变化率'],
      rows: [
        ['参数: learning_rate', '0.001', '0.003', '+200.0%'],
        ['参数: epochs', '10', '10', '0.0%'],
        ['指标: auc', '0.86', '0.91', '+5.81%'],
        ['指标: f1', '0.81', '0.87', '+7.41%'],
      ],
    },
    findings: [
      {
        id: 'PRV-01',
        title: '端侧可逆脱敏与零泄露审计通过',
        status: 'pass',
        category: 'privacy_vault_lib',
        metric: 'leaked = 0',
        summary: '受试者<<PER_001>>在<<ORG_001>>参与临床科研课题，联系电话 <<PHONE_001>>，联系邮箱 <<EMAIL_001>>，内网节点 <<IP_001>>，基线模型 F1=0.81。',
        anchor_id: 'VAULT-01',
      },
    ],
    audit_trace: [
      {
        id: 'VAULT-01',
        anchor: '<<ORG_001>>',
        source: '端侧本地映射 Vault',
        quote: '<<ORG_001>> ⇄ 本地锁定原文（仅在端侧还原，云端全程零接触）',
        status: 'pass',
        note: 'isolation_valid: true · Run A/B 单变量对照成立。',
      },
    ],
    outline_markdown: 'privacy_vault_lib@1.0.0 真实契约产出 · 端侧脱敏后云端建模与单变量对比闭环。',
  },
  audit: {
    title: 'B04 · 顶刊论文双轨“疑点排雷”侦探',
    subtitle: '5 类确定性统计复算（含 GRIM）· 0 主观定罪词中性门禁',
    meta: {
      project: 'numeric_audit_lib (108单测全绿)',
      track: 'HackFlows 2026 · Agent B组 (晋)',
      generated_at: '内置真实样本对齐版',
    },
    badges: [
      { label: '0 假引文', status: 'pass' },
      { label: '0 隐私泄露', status: 'pass' },
      { label: '0 主观定罪词', status: 'pass' },
      { label: '10 分钟异机复现', status: 'info' },
    ],
    kpis: [
      { label: '确定性规则复算', value: '4 项', subtext: '样本量/闭合/GRIM/p值', tone: 'cyan' },
      { label: '定位可核查疑点', value: '4 项', subtext: '高优 4 项', tone: 'amber' },
      { label: '主观定罪词残留', value: '0 个', subtext: '拦截清理 4 处禁词', tone: 'emerald' },
      { label: '中性措辞门禁', value: 'PASS', subtext: '100% 客观表述', tone: 'indigo' },
    ],
    matrix: {
      columns: ['规则编号', '复算规则', '原文锚点', '实测观测', '确定性预期'],
      rows: [
        ['CHK_01', 'sample_size_sum', 'D01_p1_c02', 'sum([62, 49]) = 111', '分组之和 = 100'],
        ['CHK_02', 'percentage_closure', 'D01_p1_c02', '111.5%', '100.0% (±1.5%)'],
        ['CHK_03', 'grim_consistency', 'D01_p1_c03', 'N=23 均值 3.45', '邻近合法值 3.43'],
        ['CHK_04', 'pvalue_range', 'D01_p1_c03', 'p = 1.25', 'p ∈ [0, 1]'],
      ],
    },
    findings: [
      {
        id: 'CHK_01',
        title: '[sample_size_sum] 分组加总 111 与总样本 N=100 偏差 11',
        status: 'warn',
        category: 'sample_size_sum',
        metric: '偏差 11',
        summary: '建议核对是否存在未说明脱落样本或录入遗漏。',
        anchor_id: 'D01_p1_c02',
      },
      {
        id: 'CHK_03',
        title: '[grim_consistency] N=23 报告均值 3.45 违背整数约束',
        status: 'warn',
        category: 'grim_consistency',
        metric: '邻近值 3.43',
        summary: '最接近合法两位小数值为 3.43，建议复核缺失值处理。',
        anchor_id: 'D01_p1_c03',
      },
    ],
    audit_trace: [
      {
        id: 'D01_p1_c02',
        anchor: 'D01_p1_c02',
        source: 'numeric_audit_lib@1.0.0',
        quote: 'sum([62, 49]) = 111 vs N=100; sum([62.5, 49]) = 111.5%',
        status: 'warn',
        note: 'forbidden_hits_before: 4 -> forbidden_hits_after: 0 (客观改写 PASS)',
      },
      {
        id: 'D01_p1_c03',
        anchor: 'D01_p1_c03',
        source: 'numeric_audit_lib@1.0.0',
        quote: 'GRIM N=23, mean=3.45 (nearest 3.43); p=1.25 out of [0,1]',
        status: 'warn',
        note: '全句无任何“造假/学术不端/篡改”定罪词。',
      },
    ],
    outline_markdown: 'numeric_audit_lib@1.0.0 真实契约产出 · 支持在首页 B04 实测后实时同步刷新。',
  },
};
