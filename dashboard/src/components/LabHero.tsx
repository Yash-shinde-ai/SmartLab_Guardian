/** Hero illustration for the dashboard stage: a guarded lab workstation. Original artwork, pure SVG. */
export default function LabHero({ online = 0, total = 0 }: { online?: number; total?: number }) {
  const ratio = total ? online / total : 0;
  return (
    <svg className="sg-hero-art" viewBox="0 0 440 470" role="img" aria-label="Lab workstation protected by SmartLab Guardian">
      <defs>
        <linearGradient id="hx-bezel" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#172744" /><stop offset="1" stopColor="#101D38" />
        </linearGradient>
        <linearGradient id="hx-screen" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#1E3A5F" /><stop offset="0.55" stopColor="#172744" /><stop offset="1" stopColor="#101D38" />
        </linearGradient>
        <linearGradient id="hx-tower" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#6366F1" /><stop offset="0.6" stopColor="#4338E8" /><stop offset="1" stopColor="#3730A3" />
        </linearGradient>
        <linearGradient id="hx-tower-side" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#312E81" /><stop offset="1" stopColor="#3730A3" />
        </linearGradient>
        <linearGradient id="hx-key" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#FFFFFF" /><stop offset="1" stopColor="#E2E8F0" />
        </linearGradient>
        <linearGradient id="hx-shield" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#0D9488" /><stop offset="1" stopColor="#4338E8" />
        </linearGradient>
        <linearGradient id="hx-badge" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#FFFFFF" /><stop offset="1" stopColor="#F3F6FC" />
        </linearGradient>
        <radialGradient id="hx-glow" cx="0.5" cy="0.5" r="0.5">
          <stop offset="0" stopColor="#0D9488" stopOpacity="0.22" /><stop offset="1" stopColor="#4338E8" stopOpacity="0" />
        </radialGradient>
        <filter id="hx-soft" x="-20%" y="-20%" width="140%" height="140%">
          <feDropShadow dx="0" dy="14" stdDeviation="12" floodColor="#172033" floodOpacity="0.16" />
        </filter>
      </defs>

      {/* floor shadow and ambient glow */}
      <ellipse cx="225" cy="440" rx="190" ry="18" fill="#172033" opacity="0.10" />
      <circle className="sg-hero-pulse" cx="215" cy="190" r="170" fill="url(#hx-glow)" opacity="0.55" />

      {/* PC tower (behind, left) */}
      <g filter="url(#hx-soft)">
        <path d="M34 150 L54 138 L54 418 L34 430 Z" fill="url(#hx-tower-side)" />
        <rect x="54" y="138" width="104" height="280" rx="14" fill="url(#hx-tower)" />
        <rect x="70" y="160" width="72" height="8" rx="4" fill="#ffffff" opacity="0.28" />
        {Array.from({ length: 7 }, (_, i) => (
          <rect key={i} x="72" y={190 + i * 14} width="68" height="5" rx="2.5" fill="#1E1B4B" opacity="0.35" />
        ))}
        <circle cx="106" cy="380" r="13" fill="#1E1B4B" opacity="0.4" />
        <circle className="sg-hero-led" cx="106" cy="380" r="6" fill="#2DD4BF" />
      </g>

      {/* monitor */}
      <g filter="url(#hx-soft)">
        <path d="M212 318 h46 l14 70 h-74 z" fill="#CBD5E1" />
        <ellipse cx="235" cy="392" rx="78" ry="13" fill="#94A3B8" />
        <ellipse cx="235" cy="388" rx="70" ry="9" fill="#CBD5E1" />
        <rect x="88" y="70" width="320" height="252" rx="20" fill="url(#hx-bezel)" />
        <rect x="102" y="84" width="292" height="214" rx="12" fill="url(#hx-screen)" />
        {/* screen content: header bar, bars, line chart, shield */}
        <rect x="116" y="98" width="86" height="8" rx="4" fill="#E8EAFE" opacity="0.45" />
        <circle cx="372" cy="102" r="5" fill="#16A34A" />
        {[34, 52, 28, 64, 46, 72, 40].map((h, i) => (
          <rect key={i} x={120 + i * 16} y={280 - h} width="9" height={h} rx="3" fill={i === 5 ? '#0D9488' : '#6366F1'} opacity={i === 5 ? 1 : 0.85} />
        ))}
        <path d="M244 262 C262 240, 276 250, 290 232 S 322 206, 336 220 S 362 196, 378 184" fill="none" stroke="#2DD4BF" strokeWidth="3" strokeLinecap="round" />
        <path d="M244 262 C262 240, 276 250, 290 232 S 322 206, 336 220 S 362 196, 378 184 L378 282 L244 282 Z" fill="#0D9488" opacity="0.22" />
        <g className="sg-hero-shield">
          <path d="M250 118 l38 14 v26 c0 24 -17 40 -38 48 c-21 -8 -38 -24 -38 -48 v-26 z" fill="url(#hx-shield)" />
          <path d="M235 160 l11 11 l21 -23" fill="none" stroke="#fff" strokeWidth="6" strokeLinecap="round" strokeLinejoin="round" />
        </g>
        {/* online ratio ring on screen */}
        <circle cx="146" cy="150" r="26" fill="none" stroke="#ffffff" strokeOpacity="0.18" strokeWidth="7" />
        <circle cx="146" cy="150" r="26" fill="none" stroke="#16A34A" strokeWidth="7" strokeLinecap="round"
          strokeDasharray={`${Math.max(0.02, ratio) * 163.4} 163.4`} transform="rotate(-90 146 150)" />
        <text x="146" y="155" textAnchor="middle" fontSize="14" fontWeight="700" fill="#fff">{Math.round(ratio * 100)}%</text>
        <rect x="88" y="70" width="320" height="252" rx="20" fill="none" stroke="#ffffff" strokeOpacity="0.14" />
      </g>

      {/* keyboard and mouse */}
      <g filter="url(#hx-soft)">
        <path d="M120 404 L346 404 L362 434 L104 434 Z" fill="url(#hx-key)" stroke="#E2E8F0" />
        {Array.from({ length: 3 }, (_, row) => Array.from({ length: 12 }, (_, col) => (
          <rect key={`${row}-${col}`} x={124 + row * 5 + col * 18.6} y={408 + row * 8.5} width="14" height="5.5" rx="1.5" fill="#CBD5E1" opacity="0.85" />
        )))}
        <rect x="380" y="410" width="26" height="34" rx="13" fill="url(#hx-key)" stroke="#E2E8F0" />
        <line x1="393" y1="412" x2="393" y2="424" stroke="#94A3B8" strokeWidth="2" />
      </g>

      {/* floating badge */}
      <g className="sg-hero-float">
        <rect x="318" y="20" width="104" height="44" rx="14" fill="url(#hx-badge)" stroke="#E2E8F0" filter="url(#hx-soft)" />
        <circle cx="340" cy="42" r="10" fill="#16A34A" />
        <path d="M335 42 l4 4 l7 -8" fill="none" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
        <text x="357" y="39" fontSize="10" fontWeight="600" fill="#64748B">Guarded</text>
        <text x="357" y="53" fontSize="12" fontWeight="800" fill="#172033">{online} online</text>
      </g>
      <circle className="sg-hero-float" cx="40" cy="96" r="6" fill="#D97706" opacity="0.7" />
      <circle className="sg-hero-float slow" cx="420" cy="250" r="4" fill="#0D9488" opacity="0.75" />
      <circle className="sg-hero-float slow" cx="18" cy="300" r="3" fill="#4338E8" opacity="0.55" />
    </svg>
  );
}
