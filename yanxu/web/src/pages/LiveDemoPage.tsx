import { Link } from 'react-router-dom';
import { ArrowLeft, Layers } from 'lucide-react';
import { LiveDemoSection } from '@/components/sections/LiveDemoSection';

/**
 * 独立路演全屏实演路由（/demo）
 */
export function LiveDemoPage() {
  return (
    <div className="page-enter" style={{ paddingTop: 'var(--nav-height)' }}>
      <div
        className="container"
        style={{
          paddingTop: 28,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 12,
        }}
      >
        <Link to="/" className="demo-tool-btn">
          <ArrowLeft size={13} />
          <span>返回首页总览</span>
        </Link>

        <Link to="/architecture" className="demo-tool-btn">
          <Layers size={13} />
          <span>看完演示 → 查看 03 端云架构讲解</span>
        </Link>
      </div>

      <LiveDemoSection standalone />
    </div>
  );
}
