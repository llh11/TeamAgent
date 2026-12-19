import type { DemoTabId } from '@/types/site';

export interface PluginSimpleGuide {
  plainTitle: string;
  whatItDoes: string;
  targetTab: DemoTabId;
  tryLabel: string;
  steps: {
    step: string;
    title: string;
    desc: string;
  }[];
}

export const PLUGIN_GUIDES: Record<string, PluginSimpleGuide> = {
  'b04-forensic-audit': {
    plainTitle: '论文数值与统计排雷助手',
    whatItDoes: '自动核对论文样本数加总、百分比和 GRIM 均值，并清理审稿草稿里的主观攻击词。',
    targetTab: 'audit',
    tryLabel: '去「03 论文数值排雷」试一试',
    steps: [
      { step: '01 准备输入', title: '粘贴论文统计段落或直接用示例', desc: '系统支持识别分组样本量、占比%、GRIM 均值以及 p 值区间。' },
      { step: '02 自动排雷', title: '纯公式计算异常并拦截主观禁词', desc: '不让大模型乱猜数字，只输出客观差值与中性学术修改意见。' },
      { step: '03 获取成果', title: '导出带原文位置的核查报告与案例卡', desc: '一键同步生成可打印的三线表病例与《一页案例卡》。' },
    ],
  },
  'b03-edge-cloud-privacy': {
    plainTitle: '本地病历脱敏与改参对比',
    whatItDoes: '先把姓名、电话、医院名称在自己电脑替换成占位符，再安全发给云端分析并做对比实验。',
    targetTab: 'private',
    tryLabel: '去「02 隐私脱敏防泄露」试一试',
    steps: [
      { step: '01 本地拦截', title: '选择病历或输入含电话/医院的文本', desc: '支持自定义保密课题词，在本地电脑先把真实信息锁进 Vault 映射表。' },
      { step: '02 安全对比', title: '只让代号上云并对比 Run A / Run B', desc: '确认泄露数 leaked_count=0 后，孤立对比学习率等参数变化带来的效果提升。' },
      { step: '03 无损还原', title: '结果回到本地一键变回完整原文', desc: '全程真实病历不出本机，最后点击“本地无损还原”即可还原查看。' },
    ],
  },
  'b02-literature-matrix': {
    plainTitle: '多文献对比与假引文拦截',
    whatItDoes: '帮您把多篇文献的核心结论拉成对比表格，同时实时检查每条 DOI，坚决拦掉 AI 编造的假文献。',
    targetTab: 'compare',
    tryLabel: '去「01 文献对比防假引」试一试',
    steps: [
      { step: '01 导入文本', title: '放入要对比的两段或两篇科研文献', desc: '也可以什么都不填，直接用系统内置的文献样例体验一次。' },
      { step: '02 核验 DOI', title: '自动查证每条文献真伪并提取锚点', desc: '真文献生成纯净 BibTeX，可疑假编号（如 10.9999/...）会被当场拦截标红。' },
      { step: '03 一键复制', title: '复制 0 假引文 BibTeX 与对比矩阵', desc: '直接可用于论文开题综述与答辩《一页案例卡》展示。' },
    ],
  },
  'b01-research-workflow': {
    plainTitle: '一键接入与 10 分钟复现底座',
    whatItDoes: '把零散科研工具打包成即插即用的模块包，换新电脑也能在 10 分钟内把全套科研流程跑通。',
    targetTab: 'b01',
    tryLabel: '去「04 插件与复现状态」查看',
    steps: [
      { step: '01 初始化底座', title: '点击生成 AStudio /init 配置文件', desc: '零数据库依赖，自动挂载已安装好的科研技能包清单。' },
      { step: '02 模块热更新', title: '拖入或上传 .zip 即可扩展新能力', desc: '不用修改通用底座代码，就能立即点亮对应模块绿灯。' },
      { step: '03 打包带走', title: '一键导出《一页案例卡》离线包', desc: '断网环境下双击生成的 HTML 文件即可完整演示与打印。' },
    ],
  },
  'b05-curve-extractor': {
    plainTitle: '图表曲线关键点提取工具',
    whatItDoes: '自动扫描并读取科研论文图表里的折线走势与峰值坐标，辅助核对正文数值是否与图一致。',
    targetTab: 'audit',
    tryLabel: '去「03 论文数值排雷」试一试',
    steps: [
      { step: '01 锁定图表', title: '选取包含趋势折线或峰值数据的段落', desc: '定位论文内需要复核的关键数据区间与坐标参照。' },
      { step: '02 数值比对', title: '核对正文数值与统计检验区间', desc: '辅助发现图与表不一致、百分比未闭合或峰值误写的问题。' },
      { step: '03 输出证据', title: '将核查位置标进证据抽屉', desc: '审稿人与答辩评委点开就能直接对照核实。' },
    ],
  },
  'b06-ignobel-lab': {
    plainTitle: '趣味科普与临界点统计实验',
    whatItDoes: '把高门槛的科研统计检验变成好玩的展位互动：用生活趣味小数据就能现场跑出像模像样的论文案例卡。',
    targetTab: 'b01',
    tryLabel: '去「04 插件与复现状态」看看',
    steps: [
      { step: '01 选趣味命题', title: '放入贴近日常的观察记录数据', desc: '非常适合游园会、路演摊位现场让观众上手试玩互动。' },
      { step: '02 严肃检验', title: '套用标准临界点统计规则跑出结论', desc: '保持 0 假引文与客观计算底线，不搞胡编乱造的假结果。' },
      { step: '03 现场出卡', title: '秒出幽默短评与双模《一页案例卡》', desc: '既专业严谨又有趣吸睛，帮团队在游园会快速圈粉。' },
    ],
  },
};

export function getPluginGuide(slug: string): PluginSimpleGuide {
  return (
    PLUGIN_GUIDES[slug] ?? {
      plainTitle: '模块化科研辅助工具',
      whatItDoes: '开箱即用的科研核验能力，点击即可在上方工作台直接试玩。',
      targetTab: 'compare',
      tryLabel: '去工作台试一试',
      steps: [
        { step: '01 准备', title: '打开上方工作台选择样例', desc: '支持直接使用预设示例文本体验。' },
        { step: '02 运行', title: '点击青色运行按钮', desc: '系统将在浏览器或后端自动完成确定性校验。' },
        { step: '03 查看', title: '阅读结果并一键导出案例卡', desc: '可切换深空/学术白底并打印成 PDF。' },
      ],
    }
  );
}
