import type { ComponentType } from 'react';
import type { DemoPresetSlot } from '@/types/site';

/**
 * 后期真实 DEMO 无缝融合插槽配置：
 * - 若团队科研工作台（https://research.teamagents.top/research-b）在线或本地服务启动，
 *   修改 `defaultUrl` 或在 Stage 3 一键切换预设即可全屏融合演示。
 */
export interface DemoMountConfig {
  defaultUrl: string;
  defaultTitle: string;
  presetSlots: DemoPresetSlot[];
  integrationSteps: {
    step: string;
    title: string;
    detail: string;
    code: string;
  }[];
}

export const DEMO_MOUNT_CONFIG: DemoMountConfig = {
  defaultUrl: '',
  defaultTitle: 'TeamAgent × AStudio 真实科研底座交互工作台',
  presetSlots: [
    {
      id: 'slot-team-sandbox',
      label: '团队科研工作台 (18270/research-b)',
      url: 'https://research.teamagents.top/research-b',
      badge: 'TEAM LIVE SANDBOX',
      description: '队长部署的物理隔离科研沙箱：含 B02/B03/B04 真机接口与插件热插拔上传口',
    },
    {
      id: 'slot-card',
      label: '本地离线案例卡 (/card)',
      url: '/card',
      badge: 'BUILT-IN OFFLINE',
      description: '与 report_card_lib v1.0.0 同构的离线一页案例卡，支持一键验证内嵌演示效果',
    },
    {
      id: 'slot-backend',
      label: '本地后端联调 (localhost:8000)',
      url: 'http://localhost:8000',
      badge: 'LOCAL DEV',
      description: '挂载本地科研底座 FastAPI / web_shell 服务端口',
    },
  ],
  integrationSteps: [
    {
      step: '01',
      title: '一键挂载团队沙箱',
      detail: '点击上方「团队科研工作台 (18270/research-b)」或修改 defaultUrl，立即全屏呈现真机工作台。',
      code: "defaultUrl: 'https://research.teamagents.top/research-b'",
    },
    {
      step: '02',
      title: '上传 report_card_lib.zip 点亮绿灯',
      detail: '工作台已兼容严格 CSP 与后端 compare/private/audit 场景数据结构，上传根目录 report_card_lib.zip 即刻合龙 P5。',
      code: 'POST /api/research-b/plugins/upload',
    },
    {
      step: '03',
      title: '现场路演一键全屏',
      detail: '点击「全屏演播室」铺满 1700px 宽屏（Esc 随时退出），或切换 /card 展示纯离线学术印刷版。',
      code: 'Shift + D（影时间主题） · 1 / 2 / 3（切演练模式）',
    },
  ],
};

/**
 * 可选的 React 组件直插槽位：
 * 后期如需把另一个 React Demo 组件直接融合进舞台，在此导出该组件即可替代 iframe。
 */
export const CustomMountedDemo: ComponentType | null = null;
