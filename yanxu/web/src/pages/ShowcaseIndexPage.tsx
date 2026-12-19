import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowLeft, ArrowUpRight, Play, Search } from 'lucide-react';
import { SpotlightCard } from '@/components/primitives/SpotlightCard';
import { useFoundation } from '@/context/FoundationContext';
import { getPluginGuide } from '@/data/pluginGuides';
import { siteData } from '@/data/siteData';
import type { DemoTabId, ShowcaseCategory } from '@/types/site';

export function ShowcaseIndexPage() {
  const { showcase } = siteData;
  const { setActiveDemoTab } = useFoundation();
  const navigate = useNavigate();
  const [category, setCategory] = useState<ShowcaseCategory>('全部');
  const [keyword, setKeyword] = useState('');

  const filtered = useMemo(() => {
    const q = keyword.trim().toLowerCase();
    return showcase.items.filter((item) => {
      const matchCat = category === '全部' || item.category === category;
      if (!matchCat) return false;
      if (!q) return true;
      const guide = getPluginGuide(item.slug);
      return (
        item.title.toLowerCase().includes(q) ||
        guide.plainTitle.toLowerCase().includes(q) ||
        guide.whatItDoes.toLowerCase().includes(q) ||
        item.summary.toLowerCase().includes(q) ||
        item.tags.some((tag) => tag.toLowerCase().includes(q))
      );
    });
  }, [showcase.items, category, keyword]);

  const handleTryInWorkbench = (tabId: DemoTabId) => {
    setActiveDemoTab(tabId);
    navigate('/#demo');
  };

  return (
    <div className="page-enter">
      <section className="page-hero-compact">
        <div className="container">
          <Link to="/" className="btn btn-ghost btn-sm" style={{ marginBottom: 20 }}>
            <ArrowLeft size={14} />
            <span>返回首页</span>
          </Link>

          <div>
            <span className="eyebrow-tag">
              <span className="eyebrow-dot" />
              科研插件总览目录
            </span>
          </div>
          <h1 className="section-title">按研究场景选择插件，一键试玩</h1>
          <p className="section-lead" style={{ marginTop: 12 }}>
            面向首次使用的科研同学与评审老师：用大白话查看每个插件解决什么问题，支持关键词筛选、3 步使用说明或一键跳转工作台实测。
          </p>
        </div>
      </section>

      <section className="section-block">
        <div className="container">
          <div className="search-filter-bar">
            <div className="filter-pills" role="tablist" aria-label="插件分类筛选">
              {showcase.categories.map((cat) => (
                <button
                  key={cat}
                  type="button"
                  role="tab"
                  aria-selected={category === cat}
                  className={`filter-pill ${category === cat ? 'is-active' : ''}`}
                  onClick={() => setCategory(cat)}
                >
                  {cat}
                </button>
              ))}
            </div>

            <div className="search-input-wrap">
              <Search size={15} className="search-icon" />
              <input
                type="search"
                className="search-input"
                placeholder="搜场景或关键词（如：隐私、排雷、文献、复现）..."
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                aria-label="搜索科研插件"
              />
            </div>
          </div>

          {filtered.length === 0 ? (
            <SpotlightCard className="lab-panel">
              <strong>未找到符合当前筛选条件的插件</strong>
              <p style={{ color: 'var(--text-secondary)', fontSize: 'var(--text-sm)' }}>
                您可以清空搜索词或切回「全部」查看所有 6 个插件。
              </p>
              <div>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    setCategory('全部');
                    setKeyword('');
                  }}
                >
                  重置全部筛选条件
                </button>
              </div>
            </SpotlightCard>
          ) : (
            <div className="grid-12">
              {filtered.map((item) => {
                const guide = getPluginGuide(item.slug);
                return (
                  <div key={item.slug} className="col-span-4">
                    <SpotlightCard className="bento-card">
                      <div>
                        <div className="bento-card-top">
                          <span className="bento-index">{item.index} · {guide.plainTitle}</span>
                          <span className="badge badge-accent">{item.category}</span>
                        </div>
                        <h2 className="bento-title" style={{ marginTop: 14 }}>
                          {item.title}
                        </h2>
                        <p className="bento-summary" style={{ marginTop: 8 }}>
                          {guide.whatItDoes}
                        </p>
                      </div>

                      <div>
                        <div className="bento-tags">
                          {item.tags.slice(0, 3).map((tag) => (
                            <span key={tag} className="bento-tag">
                              {tag}
                            </span>
                          ))}
                        </div>
                        <div className="bento-actions" style={{ marginTop: 14 }}>
                          <button
                            type="button"
                            className="btn-skew btn-skew-sm btn-skew-cyan"
                            onClick={() => handleTryInWorkbench(guide.targetTab)}
                          >
                            <Play size={13} />
                            <span>去工作台试用</span>
                          </button>
                          <Link to={`/showcase/${item.slug}`} className="btn btn-ghost btn-sm">
                            <span>使用指南</span>
                            <ArrowUpRight size={14} />
                          </Link>
                        </div>
                      </div>
                    </SpotlightCard>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
