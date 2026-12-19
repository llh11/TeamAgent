import { useLayoutEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUp, ArrowUpRight, Copy } from 'lucide-react';
import { smoothScrollToSectionId } from '@/components/layout/ScrollManager';
import { useFoundation } from '@/context/FoundationContext';
import { siteData } from '@/data/siteData';
import { EASE_ART, EASE_SMOOTH, gsap, prefersReducedMotion } from '@/lib/gsapSetup';
import { APP_ROUTES } from '@/router/routes';

async function copyWithFallback(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // 降级复制
  }
  try {
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.style.position = 'fixed';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

/**
 * 04 · 暗夜极简策展级整屏收尾页（彻底移除伪表单与突兀纯白切换）
 */
export function ClosingContactSection() {
  const { closing, brand } = siteData;
  const { pushToast } = useFoundation();
  const closingRef = useRef<HTMLElement | null>(null);

  useLayoutEffect(() => {
    const root = closingRef.current;
    if (!root || prefersReducedMotion()) return undefined;

    const ctx = gsap.context(() => {
      const tl = gsap.timeline({
        scrollTrigger: {
          trigger: root,
          start: 'top 86%',
          once: true,
        },
      });

      // 05 REPRODUCE: 电影片尾级慢节奏（巨型大字拉伸收敛 -> 双行宣言遮罩抬升 -> 战队与交付通道慢速交错）
      tl.fromTo(
        '.module-en-display',
        { yPercent: 110, scaleY: 1.3, letterSpacing: '0.1em', opacity: 0.1, transformOrigin: 'left bottom' },
        {
          yPercent: 0,
          scaleY: 1,
          letterSpacing: '-0.02em',
          opacity: 1,
          duration: 1.35,
          ease: EASE_ART,
          clearProps: 'transform,letterSpacing',
        },
        0,
      )
        .from('.module-head-meta', { y: 20, opacity: 0, duration: 0.9, ease: EASE_SMOOTH, clearProps: 'transform' }, 0.2)
        .fromTo(
          '.closing-title-line',
          { yPercent: 120, scaleY: 1.2, opacity: 0.1, transformOrigin: 'left bottom' },
          {
            yPercent: 0,
            scaleY: 1,
            opacity: 1,
            duration: 1.2,
            stagger: 0.16,
            ease: EASE_ART,
            clearProps: 'transform',
          },
          0.34,
        )
        .from('.closing-subtitle', { y: 26, opacity: 0, duration: 0.95, ease: EASE_SMOOTH, clearProps: 'transform' }, 0.56)
        .from(
          '.team-member-pill',
          { y: 28, opacity: 0, duration: 0.85, stagger: 0.08, ease: EASE_SMOOTH, clearProps: 'transform' },
          0.64,
        )
        .from(
          '.closing-col-cell',
          { y: 48, opacity: 0, duration: 1.05, stagger: 0.13, ease: EASE_SMOOTH, clearProps: 'transform' },
          0.78,
        );
    }, closingRef);

    return () => ctx.revert();
  }, []);

  const handleCopy = async (label: string, value: string) => {
    const ok = await copyWithFallback(value);
    pushToast(ok ? `已复制${label}：${value}` : `请手动复制：${value}`);
  };

  const scrollToTop = () => {
    smoothScrollToSectionId('hero');
  };

  const repoChannel = closing.channels[0];
  const mcpChannel = closing.channels[1];

  return (
    <section
      ref={closingRef}
      id="contact"
      className="closing-section"
      data-section="contact"
    >
      <div className="container closing-inner" style={{ position: 'relative' }}>
        <div className="module-mega-head" style={{ borderBottomColor: 'var(--closing-border)', marginBottom: 0 }}>
          <div className="module-en-display" aria-hidden="true">
            REPRODUCE
          </div>
          <div className="module-head-meta">
            <span className="chapter-num-line">05 —— REPRODUCE &amp; TEAM</span>
            <span className="mono" style={{ fontSize: 12, color: 'var(--closing-muted)' }}>
              HACKFLOWS 2026 ROADSHOW · 10 分钟异机复现
            </span>
          </div>
        </div>

        {/* 上半区：大留白左对齐宣言 + 战队铭牌 */}
        <div style={{ position: 'relative', zIndex: 2, maxWidth: 960 }}>
          <h2 className="closing-title" style={{ marginTop: 0 }}>
            <span className="art-mask-clip">
              <span className="closing-title-line hero-gradient-line">想亲手验证零幻觉科研底座？</span>
            </span>
            <span className="art-mask-clip">
              <span className="closing-title-line hero-gradient-line">十分钟即可在你的电脑完整复现。</span>
            </span>
          </h2>

          <p className="closing-subtitle" style={{ maxWidth: '58ch' }}>
            {closing.subtitle}
          </p>

          <div className="team-roster-grid" aria-label="B 组五人协同战队铭牌">
            {closing.teamMembers.map((member) => (
              <div key={member.name} className="team-member-pill" title={member.scope}>
                <strong>{member.name}</strong>
                <span>· {member.role}</span>
              </div>
            ))}
          </div>
        </div>

        {/* 中部：3 列无框直达区（0.5px 顶线与细竖线分割，零伪表单） */}
        <div className="closing-columns-3" style={{ position: 'relative', zIndex: 2 }}>
          <button
            type="button"
            className="closing-col-cell"
            onClick={() => handleCopy(repoChannel.label, repoChannel.value)}
          >
            <div
              className="mono"
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                fontSize: 11,
                color: 'var(--accent-primary)',
              }}
            >
              <span>REPOSITORY // CLICK TO COPY</span>
              <Copy size={12} />
            </div>
            <strong style={{ fontSize: 'var(--text-h3)', marginTop: 4 }}>
              {repoChannel.value}
            </strong>
            <span style={{ fontSize: 12.5, color: 'var(--closing-muted)' }}>
              干净无 GPU 笔记本 4.2 分钟跑通，退出码 0
            </span>
          </button>

          <button
            type="button"
            className="closing-col-cell"
            onClick={() => handleCopy(mcpChannel.label, mcpChannel.value)}
          >
            <div
              className="mono"
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                fontSize: 11,
                color: 'var(--accent-primary)',
              }}
            >
              <span>TEAMAGENT MCP // CLICK TO COPY</span>
              <Copy size={12} />
            </div>
            <strong style={{ fontSize: 'var(--text-h3)', marginTop: 4 }}>
              {mcpChannel.value}
            </strong>
            <span style={{ fontSize: 12.5, color: 'var(--closing-muted)' }}>
              可选协同中台桥接，离线开关 TEAMAGENT_MCP=off 独立运行
            </span>
          </button>

          <Link to="/card" className="closing-col-cell">
            <div
              className="mono"
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                fontSize: 11,
                color: 'var(--accent-primary)',
              }}
            >
              <span>ONE-PAGE CASE CARD // LIVE ARCHIVE</span>
              <ArrowUpRight size={13} />
            </div>
            <strong style={{ fontSize: 'var(--text-h3)', marginTop: 4 }}>
              打开《一页案例卡》与白底印刷版
            </strong>
            <span style={{ fontSize: 12.5, color: 'var(--closing-muted)' }}>
              同构 report_card_lib v1.0.0（零外网 CDN，支持三线表打印）
            </span>
          </Link>
        </div>

        {/* 底部极简状态条与返回顶部 */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="closing-footer-bar">
            <div>{brand.copyright}</div>

            <div className="closing-route-links">
              {APP_ROUTES.filter((r) => !r.path.includes(':')).map((route) => (
                <Link key={route.path} to={route.path}>
                  {route.code} {route.title}
                </Link>
              ))}
            </div>

            <button
              type="button"
              className="btn-skew btn-skew-sm btn-skew-outline"
              onClick={scrollToTop}
            >
              <span>BACK TO TOP</span>
              <ArrowUp size={13} />
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
