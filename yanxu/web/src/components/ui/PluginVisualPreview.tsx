interface PluginVisualPreviewProps {
  slug: string;
}

/**
 * 为 B01–B06 六大科研技能包定制的纯离线矢量微缩视觉舞台
 */
export function PluginVisualPreview({ slug }: PluginVisualPreviewProps) {
  return <div className="plugin-svg-parallax">{renderSvg(slug)}</div>;
}

function renderSvg(slug: string) {
  switch (slug) {
    case 'b04-forensic-audit':
      return (
        <svg viewBox="0 0 420 180" width="100%" height="100%" aria-hidden="true">
          <g stroke="var(--border-subtle)" strokeWidth="1">
            <line x1="28" y1="48" x2="392" y2="48" />
            <line x1="28" y1="146" x2="392" y2="146" />
          </g>
          <path
            d="M 32 128 L 88 122 L 138 92 L 194 108 L 246 62 L 302 88 L 386 58"
            fill="none"
            stroke="var(--accent-primary)"
            strokeWidth="2.2"
          />
          <rect x="220" y="54" width="56" height="84" fill="var(--accent-soft)" stroke="var(--accent-primary)" strokeDasharray="3 3" />
          <circle cx="246" cy="62" r="5" fill="var(--accent-amber)" />
          <text x="284" y="72" fill="var(--accent-amber)" fontSize="11" fontFamily="var(--font-mono)">
            GRIM: 6.3809 ✓
          </text>
          <text x="284" y="132" fill="var(--accent-secondary)" fontSize="11" fontFamily="var(--font-mono)">
            FORBIDDEN_TERMS: 0
          </text>
        </svg>
      );

    case 'b03-edge-cloud-privacy':
      return (
        <svg viewBox="0 0 420 180" width="100%" height="100%" aria-hidden="true">
          <rect x="34" y="42" width="128" height="96" fill="rgba(16, 185, 129, 0.08)" stroke="var(--accent-secondary)" strokeWidth="1.4" />
          <text x="98" y="80" textAnchor="middle" fill="var(--accent-secondary)" fontSize="12" fontWeight="700">
            EDGE 4B GUARD
          </text>
          <text x="98" y="102" textAnchor="middle" fill="var(--text-secondary)" fontSize="10.5" fontFamily="var(--font-mono)">
            leaked_count = 0
          </text>
          <line x1="162" y1="90" x2="254" y2="90" stroke="var(--accent-primary)" strokeWidth="2" strokeDasharray="5 4" />
          <rect x="256" y="42" width="130" height="96" fill="rgba(0, 229, 255, 0.06)" stroke="var(--accent-primary)" strokeWidth="1.2" />
          <text x="321" y="80" textAnchor="middle" fill="var(--accent-primary)" fontSize="12" fontWeight="700">
            CLOUD 1M
          </text>
          <text x="321" y="102" textAnchor="middle" fill="var(--text-secondary)" fontSize="10.5" fontFamily="var(--font-mono)">
            raw_pii: false
          </text>
        </svg>
      );

    case 'b01-research-workflow':
      return (
        <svg viewBox="0 0 360 160" width="100%" height="100%" aria-hidden="true">
          <line x1="36" y1="42" x2="324" y2="42" stroke="var(--text-primary)" strokeWidth="2" />
          <line x1="36" y1="68" x2="324" y2="68" stroke="var(--border-strong)" strokeWidth="1" />
          <line x1="36" y1="126" x2="324" y2="126" stroke="var(--text-primary)" strokeWidth="2" />
          <text x="44" y="60" fill="var(--accent-primary)" fontSize="10.5" fontFamily="var(--font-mono)">
            TABLE S1 · CRONBACH α = 0.914
          </text>
          <rect x="44" y="82" width="84" height="10" fill="var(--accent-primary)" opacity="0.65" />
          <rect x="140" y="82" width="110" height="10" fill="var(--accent-secondary)" opacity="0.65" />
          <text x="44" y="114" fill="var(--text-muted)" fontSize="10" fontFamily="var(--font-mono)">
            SHA-256 VERIFIED · REPRO &lt; 5 MIN
          </text>
        </svg>
      );

    case 'b02-literature-matrix':
      return (
        <svg viewBox="0 0 360 160" width="100%" height="100%" aria-hidden="true">
          <line x1="78" y1="84" x2="180" y2="48" stroke="var(--accent-primary)" strokeWidth="1.5" />
          <line x1="78" y1="84" x2="180" y2="116" stroke="var(--accent-primary)" strokeWidth="1.5" />
          <line x1="180" y1="48" x2="286" y2="84" stroke="var(--accent-amber)" strokeWidth="1.5" />
          <line x1="180" y1="116" x2="286" y2="84" stroke="var(--accent-secondary)" strokeWidth="1.5" />
          <circle cx="78" cy="84" r="18" fill="var(--bg-canvas)" stroke="var(--accent-primary)" strokeWidth="1.6" />
          <circle cx="180" cy="48" r="15" fill="var(--bg-canvas)" stroke="var(--accent-amber)" strokeWidth="1.6" />
          <circle cx="180" cy="116" r="15" fill="var(--bg-canvas)" stroke="var(--accent-secondary)" strokeWidth="1.6" />
          <circle cx="286" cy="84" r="18" fill="var(--bg-canvas)" stroke="var(--accent-primary)" strokeWidth="1.6" />
          <text x="78" y="88" textAnchor="middle" fill="var(--text-primary)" fontSize="10" fontFamily="var(--font-mono)">
            DocA
          </text>
          <text x="286" y="88" textAnchor="middle" fill="var(--accent-primary)" fontSize="10" fontFamily="var(--font-mono)">
            97.4%
          </text>
        </svg>
      );

    case 'b05-curve-extractor':
      return (
        <svg viewBox="0 0 360 160" width="100%" height="100%" aria-hidden="true">
          <path
            d="M 24 132 Q 95 130, 128 52 T 212 114 T 292 40 L 336 124"
            fill="none"
            stroke="var(--accent-primary)"
            strokeWidth="2.2"
          />
          <rect x="108" y="34" width="110" height="98" fill="var(--accent-soft)" stroke="var(--accent-amber)" strokeDasharray="4 3" />
          <circle cx="128" cy="52" r="4.5" fill="var(--accent-amber)" />
          <circle cx="292" cy="40" r="4.5" fill="var(--accent-secondary)" />
          <text x="116" y="26" fill="var(--accent-amber)" fontSize="10" fontFamily="var(--font-mono)">
            PEAK CAPTURE ROI
          </text>
        </svg>
      );

    default:
      return (
        <svg viewBox="0 0 360 160" width="100%" height="100%" aria-hidden="true">
          <circle cx="105" cy="94" r="24" fill="var(--accent-soft)" stroke="var(--accent-primary)" />
          <circle cx="176" cy="64" r="30" fill="rgba(245, 158, 11, 0.14)" stroke="var(--accent-amber)" />
          <circle cx="258" cy="100" r="20" fill="rgba(16, 185, 129, 0.14)" stroke="var(--accent-secondary)" />
          <text x="176" y="68" textAnchor="middle" fill="var(--accent-amber)" fontSize="10.5" fontFamily="var(--font-mono)">
            IgNobel · P1
          </text>
          <text x="180" y="138" textAnchor="middle" fill="var(--text-muted)" fontSize="10" fontFamily="var(--font-mono)">
            CRITICAL POINT STATISTICS
          </text>
        </svg>
      );
  }
}
