/**
 * HackFlows 2026 · 全队 5 插件合龙状态 & AStudio 原生实据（对齐 kang_ui_context_kit 真实契约）
 */
export interface AStudioChecklistItem {
  id: string;
  label: string;
  status: 'ready' | 'pending-team';
  detail: string;
}

export interface AStudioEvidenceConfig {
  badge: string;
  statusNote: string;
  initRecord: {
    command: string;
    workspace: string;
    loadedPacks: string;
    anchorContract: string;
  };
  sparkTrace: {
    model: string;
    contextWindow: string;
    pipeline: string[];
    jsonPreview: string;
  };
  submissionChecklist: AStudioChecklistItem[];
}

export const ASTUDIO_EVIDENCE: AStudioEvidenceConfig = {
  badge: 'ASTUDIO NATIVE × 5-PLUGIN REAL CONTRACT',
  statusNote:
    '已同步全队真实契约：金（B01/B02）、青川（B03/TokenPay）、晋（B04/108 单测全绿）4 组后端模块已合龙 real_plugin；康（report_card_lib）已完成严格 CSP 与三场景兼容升级。',
  initRecord: {
    command: 'astudio /init --workspace uniagent-research-b --packs doc_anchor,cite_verify,privacy_vault,numeric_audit,report_card',
    workspace: '隔离科研沙箱：https://research.teamagents.top/research-b · 5 人 TeamAgent MCP 协同',
    loadedPacks:
      'P1 doc_anchor_lib(金) / P2 cite_verify_lib(金) / P3 privacy_vault_lib+TokenPay(青川) / P4 numeric_audit_lib(晋) / P5 report_card_lib(康)',
    anchorContract: '强制段落溯源锚点 D01_p1_c01..c03 + leaked_count == 0 + forbidden_hits_after == 0',
  },
  sparkTrace: {
    model: '讯飞 Spark-X2.6（1M 上下文）× 4 大真实后端引擎合龙',
    contextWindow: '1,000,000 Tokens（doc_anchor_lib Token 预算裁剪 + 端侧脱敏前置）',
    pipeline: [
      'P1/P2（金）：doc_anchor_lib 绑定 D01_p1_c03 锚点，cite_verify_lib 放行 10.48550/arXiv.1706.03762，强拦假 DOI 10.9999/fake.2026.0001',
      'P3（青川）：privacy_vault_lib 替换为 <<PER_001>>/<<ORG_001>>/<<PHONE_001>>/<<EMAIL_001>>/<<IP_001>>，audited leaked_count=0 后发云端建模与 Run A/B 改参',
      'P4（晋 · 108 单测全绿）：numeric_audit_lib 执行 5 类确定性统计复算（含 N=23, mean=3.45 GRIM），禁词命中 4 → 0',
      'P5（康 · 9 单测全绿）：report_card_lib 零 inline onclick、零 CDN，一包产出深空展示 + @media print 白底三线表',
    ],
    jsonPreview: JSON.stringify(
      {
        schema: 'kang_ui_context_kit/01_ui_contract_and_live_samples.json',
        public_sandbox: 'https://research.teamagents.top/research-b',
        plugins_status: [
          { module: 'doc_anchor_lib@1.0.0', owner: '金', mode: 'real_plugin', ready: true },
          { module: 'cite_verify_lib@1.0.0', owner: '金', mode: 'real_plugin', ready: true },
          { module: 'privacy_vault_lib@1.0.0', owner: '青川', mode: 'real_plugin', ready: true },
          { module: 'numeric_audit_lib@1.0.0', owner: '晋 (108 tests)', mode: 'real_plugin', ready: true },
          { module: 'report_card_lib@1.0.0', owner: '康 (9 tests)', mode: 'strict_csp_upgraded', ready: true },
        ],
        redline_verdicts: {
          zero_fake_bibtex: true,
          leaked_count: 0,
          forbidden_hits_before: 4,
          forbidden_hits_after: 0,
          isolation_valid: true,
        },
      },
      null,
      2,
    ),
  },
  submissionChecklist: [
    {
      id: 'chk-backend',
      label: 'P1–P4 真实后端引擎 + TokenPay 客户端',
      status: 'ready',
      detail: '金 / 青川 / 晋 模块均已合龙 real_plugin（含 108 单测与合成盲测真值）',
    },
    {
      id: 'chk-card',
      label: 'P5 report_card_lib.zip（零 CDN + 严格 CSP）',
      status: 'ready',
      detail: '已兼容 compare/private/audit 三场景，9 单测全绿，可上传工作台点亮第 5 灯',
    },
    {
      id: 'chk-web',
      label: '1700px PC 展示站与联调包（uniagent-web-site.zip）',
      status: 'ready',
      detail: '含源码、零 CDN dist/ 与真实沙箱挂载槽，QQ 直发队友即跑',
    },
    {
      id: 'chk-video',
      label: '12/19 24:00 终版锁库：实机录屏 + Gallery 提交',
      status: 'pending-team',
      detail: '由队长（李）归总仓库、AStudio /init 截图与 1–3 分钟无剪辑实机录屏锁定提交',
    },
  ],
};
