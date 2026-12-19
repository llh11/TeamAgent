import { Link } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';

export function NotFoundPage() {
  return (
    <div className="not-found-wrap page-enter">
      <span className="badge badge-accent">404 // ROUTE NOT FOUND</span>
      <h1 className="section-title">页面路径尚未配置</h1>
      <p style={{ color: 'var(--text-secondary)', maxWidth: '46ch' }}>
        当前路由地址不存在。你可以在 <code>src/router/routes.ts</code> 与{' '}
        <code>src/App.tsx</code> 中新增此页面，或返回首页继续浏览。
      </p>
      <div style={{ display: 'flex', gap: 12 }}>
        <Link to="/" className="btn btn-primary">
          <ArrowLeft size={16} />
          <span>回到首页</span>
        </Link>
        <Link to="/lab" className="btn btn-secondary">
          <span>查看路由地图</span>
        </Link>
      </div>
    </div>
  );
}
