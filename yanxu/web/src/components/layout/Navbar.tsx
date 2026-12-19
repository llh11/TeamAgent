import { NavLink } from 'react-router-dom';

const NAV_ITEMS = [
  { to: '/', label: '首页', end: true },
  { to: '/demo', label: '实演 DEMO' },
  { to: '/architecture', label: '端云架构' },
  { to: '/card', label: '一页案例卡' },
  { to: '/showcase', label: '插件库' },
  { to: '/lab', label: '实验室' },
];

export function Navbar() {
  return (
    <header className="navbar-root is-scrolled">
      <div className="container navbar-inner">
        <NavLink to="/" className="brand-mark" aria-label="研序首页" end>
          <span className="brand-square">TA</span>
          <span className="brand-text-group">
            <span className="brand-title">研序</span>
            <span className="brand-sub">研究工作台</span>
          </span>
        </NavLink>
        <nav className="nav-pill-group" aria-label="主导航">
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => `nav-pill-link${isActive ? ' is-active' : ''}`}
            >
              {item.label}
            </NavLink>
          ))}
          <a className="nav-pill-link" href="/research-b">
            科研工具
          </a>
          <a className="nav-pill-link" href="/app">
            项目空间
          </a>
        </nav>
      </div>
    </header>
  );
}
