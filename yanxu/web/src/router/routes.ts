import type { HomeSectionMeta, RouteMeta } from '@/types/site';

export const APP_ROUTES: RouteMeta[] = [
  {
    path: '/',
    title: '首页',
    code: '01',
    description: '全屏深空 Hero、实时实演 DEMO 舞台、四层原理解析、B01–B06 插件与战队收尾',
    showInNav: true,
  },
  {
    path: '/demo',
    title: '实演 DEMO',
    code: '02',
    description: '先展示后讲解：端侧 4B 隐私脱敏、B04 论文法医排雷与后期真实 DEMO 全屏融合舞台',
    showInNav: true,
  },
  {
    path: '/architecture',
    title: '端云架构',
    code: '03',
    description: '端侧 4B 脱敏护栏 × 云端 Spark-X2.6 × TeamAgent 5 人协同四层矢量交互图解',
    showInNav: true,
  },
  {
    path: '/card',
    title: '一页案例卡',
    code: '04',
    description: '与 report_card_lib 同构的在线案例卡：深空/印刷双模切换、三线表与原文锚点抽屉',
    showInNav: true,
  },
  {
    path: '/showcase',
    title: '插件库',
    code: '05',
    description: 'B01–B06 全量科研技能包归档列表，支持按核心 P0 / 隐私端侧 / 精算分类搜索',
    showInNav: true,
  },
  {
    path: '/showcase/:slug',
    title: '插件详情页',
    code: '05-D',
    description: '单个科研插件包的 1700px 宽屏能力拆解、指标矩阵与上下篇切换',
    showInNav: false,
  },
  {
    path: '/lab',
    title: '实验室',
    code: '06',
    description: '路由拓扑地图、深空星轨 Design Tokens、1700px 标尺与 React Bits 原语实时沙盒',
    showInNav: true,
  },
];

export const HOME_SECTIONS: HomeSectionMeta[] = [
  { id: 'hero', code: '00', label: '00 首页' },
  { id: 'demo', code: '01', label: '01 实演 DEMO' },
  { id: 'overview', code: '02', label: '02 端云架构' },
  { id: 'case-card', code: '03', label: '03 一页案例卡' },
  { id: 'showcase', code: '04', label: '04 插件库' },
  { id: 'contact', code: '05', label: '05 战队' },
];
