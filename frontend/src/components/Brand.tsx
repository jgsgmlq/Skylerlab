export function Brand() {
  return (
    <a className="brand" href="#/" aria-label="Intelligence Hub，回到概览">
      <svg className="brand-mark" viewBox="0 0 32 32" aria-hidden="true">
        <circle className="bm-ring" cx="16" cy="16" r="12.5" />
        <g className="bm-sat a">
          <circle cx="16" cy="3.5" r="2" />
        </g>
        <g className="bm-sat b">
          <circle cx="16" cy="9.5" r="1.3" />
        </g>
        <circle className="bm-dot" cx="16" cy="16" r="2.6" />
      </svg>
      <span className="brand-text">
        <span className="brand-name">Intelligence Hub</span>
        <span className="brand-sub mono">个人 AI 研究工作台</span>
      </span>
    </a>
  );
}
