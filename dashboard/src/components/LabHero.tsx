/** Hero illustration for the dashboard stage: a guarded lab workstation. Original artwork, pure SVG. */
export default function LabHero({ online = 0, total = 0 }: { online?: number; total?: number }) {
  const ratio = total ? online / total : 0;
  return (
    <svg className="sg-hero-art" viewBox="0 0 440 470" role="img" aria-label="Lab workstation protected by SmartLab Guardian">
      <defs>
        <linearGradient id="hx-bezel" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#1f2547" /><stop offset="1" stopColor="#0b1030" />
        </linearGradient>
        <linearGradient id="hx-screen" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#3b1d8f" /><stop offset="0.55" stopColor="#1e2a78" /><stop offset="1" stopColor="#0e1a4f" />
        </linearGradient>
        <linearGradient id="hx-tower" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#ff6b5b" /><stop offset="0.6" stopColor="#ef4444" /><stop offset="1" stopColor="#b91c1c" />
        </linearGradient>
        <linearGradient id="hx-tower-side" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#991b1b" /><stop offset="1" stopColor="#7f1d1d" />
        </linearGradient>
        <linearGradient id="hx-key" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#f8fafc" /><stop offset="1" stopColor="#cbd5e1" />
        </linearGradient>
        <linearGradient id="hx-shield" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#a5b4fc" /><stop offset="1" stopColor="#6366f1" />
        </linearGradient>
        <linearGradient id="hx-badge" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#ffffff" /><stop offset="1" stopColor="#e0e7ff" />
        </linearGradient>
        <radialGradient id="hx-glow" cx="0.5" cy="0.5" r="0.5">
          <stop offset="0" stopColor="#c4b5fd" stopOpacity="0.9" /><stop offset="1" stopColor="#c4b5fd" stopOpacity="0" />
        </radialGradient>
        <filter id="hx-soft" x="-20%" y="-20%" width="140%" height="140%">
          <feDropShadow dx="0" dy="18" stdDeviation="16" floodColor="#1e0b4b" floodOpacity="0.45" />
        </filter>
      </defs>

      {/* floor shadow and ambient glow */}
      <ellipse cx="225" cy="440" rx="190" ry="18" fill="#1e0b4b" opacity="0.35" />
      <circle className="sg-hero-pulse" cx="215" cy="190" r="170" fill="url(#hx-glow)" opacity="0.35" />

      {/* PC tower (behind, left) */}
      <g filter="url(#hx-soft)">
        <path d="M34 150 L54 138 L54 418 L34 430 Z" fill="url(#hx-tower-side)" />
        <rect x="54" y="138" width="104" height="280" rx="14" fill="url(#hx-tower)" />
        <rect x="70" y="160" width="72" height="8" rx="4" fill="#ffffff" opacity="0.28" />
        {Array.from({ length: 7 }, (_, i) => (
          <rect key={i} x="72" y={190 + i * 14} width="68" height="5" rx="2.5" fill="#7f1d1d" opacity="0.45" />
        ))}
        <circle cx="106" cy="380" r="13" fill="#7f1d1d" opacity="0.5" />
        <circle className="sg-hero-led" cx="106" cy="380" r="6" fill="#fde68a" />
      </g>

      {/* monitor */}
      <g filter="url(#hx-soft)">
        <path d="M212 318 h46 l14 70 h-74 z" fill="#1f2547" />
        <ellipse cx="235" cy="392" rx="78" ry="13" fill="#1a1f42" />
        <ellipse cx="235" cy="388" rx="70" ry="9" fill="#2a3160" />
        <rect x="88" y="70" width="320" height="252" rx="20" fill="url(#hx-bezel)" />
        <rect x="102" y="84" width="292" height="214" rx="12" fill="url(#hx-screen)" />
        {/* screen content: header bar, bars, line chart, shield */}
        <rect x="116" y="98" width="86" height="8" rx="4" fill="#ffffff" opacity="0.35" />
        <circle cx="372" cy="102" r="5" fill="#4ade80" />
        {[34, 52, 28, 64, 46, 72, 40].map((h, i) => (
          <rect key={i} x={120 + i * 16} y={280 - h} width="9" height={h} rx="3" fill={i === 5 ? '#f472b6' : '#818cf8'} opacity={i === 5 ? 1 : 0.75} />
        ))}
        <path d="M244 262 C262 240, 276 250, 290 232 S 322 206, 336 220 S 362 196, 378 184" fill="none" stroke="#f472b6" strokeWidth="3" strokeLinecap="round" />
        <path d="M244 262 C262 240, 276 250, 290 232 S 322 206, 336 220 S 362 196, 378 184 L378 282 L244 282 Z" fill="#f472b6" opacity="0.12" />
        <g className="sg-hero-shield">
          <path d="M250 118 l38 14 v26 c0 24 -17 40 -38 48 c-21 -8 -38 -24 -38 -48 v-26 z" fill="url(#hx-shield)" />
          <path d="M235 160 l11 11 l21 -23" fill="none" stroke="#fff" strokeWidth="6" strokeLinecap="round" strokeLinejoin="round" />
        </g>
        {/* online ratio ring on screen */}
        <circle cx="146" cy="150" r="26" fill="none" stroke="#ffffff" strokeOpacity="0.15" strokeWidth="7" />
        <circle cx="146" cy="150" r="26" fill="none" stroke="#4ade80" strokeWidth="7" strokeLinecap="round"
          strokeDasharray={`${Math.max(0.02, ratio) * 163.4} 163.4`} transform="rotate(-90 146 150)" />
        <text x="146" y="155" textAnchor="middle" fontSize="14" fontWeight="700" fill="#fff">{Math.round(ratio * 100)}%</text>
        <rect x="88" y="70" width="320" height="252" rx="20" fill="none" stroke="#ffffff" strokeOpacity="0.12" />
      </g>

      {/* keyboard and mouse */}
      <g filter="url(#hx-soft)">
        <path d="M120 404 L346 404 L362 434 L104 434 Z" fill="url(#hx-key)" />
        {Array.from({ length: 3 }, (_, row) => Array.from({ length: 12 }, (_, col) => (
          <rect key={`${row}-${col}`} x={124 + row * 5 + col * 18.6} y={408 + row * 8.5} width="14" height="5.5" rx="1.5" fill="#94a3b8" opacity="0.55" />
        )))}
        <rect x="380" y="410" width="26" height="34" rx="13" fill="url(#hx-key)" />
        <line x1="393" y1="412" x2="393" y2="424" stroke="#94a3b8" strokeWidth="2" />
      </g>

      {/* floating badge */}
      <g className="sg-hero-float">
        <rect x="318" y="20" width="104" height="44" rx="14" fill="url(#hx-badge)" filter="url(#hx-soft)" />
        <circle cx="340" cy="42" r="10" fill="#22c55e" />
        <path d="M335 42 l4 4 l7 -8" fill="none" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
        <text x="357" y="39" fontSize="10" fontWeight="600" fill="#64748b">Guarded</text>
        <text x="357" y="53" fontSize="12" fontWeight="800" fill="#1e1b4b">{online} online</text>
      </g>
      <circle className="sg-hero-float" cx="40" cy="96" r="6" fill="#fde68a" opacity="0.8" />
      <circle className="sg-hero-float slow" cx="420" cy="250" r="4" fill="#f9a8d4" opacity="0.8" />
      <circle className="sg-hero-float slow" cx="18" cy="300" r="3" fill="#ffffff" opacity="0.7" />
    </svg>
  );
}
