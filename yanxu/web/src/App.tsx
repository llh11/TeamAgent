import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { AppShell } from '@/components/layout/AppShell';
import { FoundationProvider } from '@/context/FoundationContext';
import { ArchitecturePage } from '@/pages/ArchitecturePage';
import { CaseCardPage } from '@/pages/CaseCardPage';
import { HomePage } from '@/pages/HomePage';
import { LiveDemoPage } from '@/pages/LiveDemoPage';
import { NotFoundPage } from '@/pages/NotFoundPage';
import { ProjectDetailPage } from '@/pages/ProjectDetailPage';
import { RouteLabPage } from '@/pages/RouteLabPage';
import { ShowcaseIndexPage } from '@/pages/ShowcaseIndexPage';

/**
 * 研序 · 通用科研工作台 —— 完整多路由宣传与实演站。
 * 路由与 `src/router/routes.ts`、执行方案（docs/EXECUTION_PLAN_HACKFLOWS.md）保持一致：
 * / 首页总览 · /demo 实演 DEMO · /architecture 端云架构 · /card 一页案例卡
 * /showcase 插件库 · /showcase/:slug 插件详情 · /lab 交互原语实验室
 */
export function App() {
  return (
    <FoundationProvider>
      <BrowserRouter>
        <Routes>
          <Route element={<AppShell />}>
            <Route path="/" element={<HomePage />} />
            <Route path="/demo" element={<LiveDemoPage />} />
            <Route path="/architecture" element={<ArchitecturePage />} />
            <Route path="/card" element={<CaseCardPage />} />
            <Route path="/showcase" element={<ShowcaseIndexPage />} />
            <Route path="/showcase/:slug" element={<ProjectDetailPage />} />
            <Route path="/lab" element={<RouteLabPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </FoundationProvider>
  );
}

export default App;
