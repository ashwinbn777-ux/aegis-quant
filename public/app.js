const state = {
  view: "command",
  runs: [],
  config: null,
  universe: [],
  universeQuery: "",
  universeSector: "",
  scoutScope: "quick",
  scout: null,
  warRoom: null,
  phoneStatus: null,
  emailReport: null,
  emailRecipient: "marketaigodson@gmail.com",
  emailLoading: false,
  voiceStudio: null,
  vsTab: "agent",
  vsInCall: false,
  vsStage: "IDLE", // IDLE | LISTEN | THINK | SPEAK
  vsTurns: [],
  vsLatencies: [],
  vsCallStartMs: 0,
  vsRec: null,
  selectedTeam: "all",
  chatSending: false,
  nextDay: null,
  selectedReplayDate: null,
  scoutBacktest: null,
  scheduler: null,
  newsCache: {},
  newsLoading: false,
  selectedScoutTicker: null,
  selectedRunId: null,
  gateTab: "brief",
  gateFilter: "all",
  backtestSplit: "test",
  reconFilter: "ALL",
  attestChecked: false,
  overrideQty: null,
  decisionNotes: "",
};

function fmtMoney(val, currency = "INR") {
  const locale = currency === "INR" ? "en-IN" : "en-US";
  return new Intl.NumberFormat(locale, {
    style: "currency",
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Number(val || 0));
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg, isError = false) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = `toast show${isError ? " error" : ""}`;
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => (el.className = "toast"), 3500);
}

function stanceBadge(stance) {
  const s = String(stance || "").toLowerCase();
  if (s === "bullish" || s === "pass" || s === "approved" || s === "approve") return "emerald";
  if (s === "bearish" || s === "block" || s === "rejected" || s === "reject") return "crimson";
  if (s === "warn" || s === "trim" || s === "pending_human_gate") return "amber";
  return "slate";
}

function getSelectedRun() {
  return state.runs.find((r) => r.run_id === state.selectedRunId) || state.runs[0] || null;
}

function getBaseNav() {
  return Number(state.config?.ips?.mandate?.starting_cash || 1000000);
}

async function apiGet(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

async function apiPost(url, payload) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Request failed");
  return data;
}

function updateChrome() {
  const pending = state.runs.filter((r) => r.human_release?.decision?.status === "PENDING_HUMAN_GATE").length;
  const openBreaks = state.runs.reduce((acc, r) => acc + (r.recon_breaks?.length || 0), 0);
  document.getElementById("nav-pending-count").textContent = pending;
  document.getElementById("nav-breaks-count").textContent = openBreaks;
  const uEl = document.getElementById("nav-universe-count");
  if (uEl && state.config?.nifty500_count) uEl.textContent = state.config.nifty500_count;

  const run = getSelectedRun();
  if (run) {
    document.getElementById("top-asof").textContent = `${run.snapshot.data_source || "REAL"} · as_of ${run.as_of}`;
    document.getElementById("top-run-id").textContent = `${run.ticker} · ${run.human_release.decision.status}`;
  }

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === state.view);
  });
}

function renderCommandCenter(run) {
  const nav = getBaseNav();
  const ccy = run.snapshot.currency || "INR";
  const cashUsed =
    run.human_release.decision.status === "APPROVED" && run.human_release.decision.final_side === "BUY"
      ? run.human_release.decision.estimated_notional_usd
      : 0;
  const iborCash = nav - cashUsed;
  const pendingCount = state.runs.filter((r) => r.human_release.decision.status === "PENDING_HUMAN_GATE").length;
  const totalBreaks = state.runs.reduce((acc, r) => acc + (r.recon_breaks?.length || 0), 0);
  const prop = run.trade_proposal;
  const risk = run.risk_deliberation;
  const comp = run.compliance_check;
  const dec = run.human_release.decision;
  const mcpServers = state.config?.nse_mcp?.mcpServers || {};

  return `
    <div class="page-header">
      <div>
        <div class="page-title">Orchestrator Command Center</div>
        <div class="page-subtitle">Real Indian equity data — NSE NIFTY 50 CSVs (2024–2026) &amp; live Yahoo Finance API. Zero demo fixtures.</div>
      </div>
      <div class="chip mono">${escapeHtml(run.ticker)} · <strong>${fmtMoney(run.snapshot.price, ccy)}</strong></div>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Paper Portfolio NAV (IBOR)</div>
        <div class="kpi-value">${fmtMoney(nav, "INR")}</div>
        <div class="kpi-meta text-emerald">INR Mandate · Real Prices</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Available Cash Buffer</div>
        <div class="kpi-value">${fmtMoney(iborCash, "INR")}</div>
        <div class="kpi-meta">${((iborCash / nav) * 100).toFixed(1)}% · Min 5.0% IPS Floor</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Pending Human Approvals</div>
        <div class="kpi-value ${pendingCount ? "text-crimson" : "text-emerald"}">${pendingCount}</div>
        <div class="kpi-meta">Non-delegable Fiduciary Gate</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Open T+1 Recon Breaks</div>
        <div class="kpi-value ${totalBreaks ? "text-amber" : "text-emerald"}">${totalBreaks}</div>
        <div class="kpi-meta">Across ${state.runs.length} real audit run(s)</div>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Live Multi-Agent Execution Pipeline — <span class="mono">${escapeHtml(run.run_id)}</span></div>
          <div class="card-sub">Source: <span class="mono">${escapeHtml(run.snapshot.data_source)}</span> · Click any stage to inspect details.</div>
        </div>
        <span class="badge ${stanceBadge(comp.status)}">Compliance ${escapeHtml(comp.status)}</span>
      </div>
      <div class="dag-scroll">
        <div class="dag-row">
          <div class="dag-node cobalt" data-goto="research">
            <div class="dag-step">Stage 1 · Real Data</div>
            <div class="dag-title">Market Ingestion</div>
            <div class="dag-body mono">${escapeHtml(run.ticker)} @ ${fmtMoney(run.snapshot.price, ccy)}<br/>as_of ${escapeHtml(run.as_of)}</div>
            <span class="badge emerald">Locked</span>
          </div>
          <div class="dag-arrow">→</div>
          <div class="dag-node cobalt" data-goto="research">
            <div class="dag-step">Stage 2 · Parallel</div>
            <div class="dag-title">4 Analyst Agents</div>
            <div class="dag-body">
              ${run.analyst_reports.map((a) => `<div style="display:flex;justify-content:space-between;gap:8px;font-size:10.5px;"><span>${escapeHtml(a.domain)}</span><span class="mono ${a.stance === "bullish" ? "text-emerald" : a.stance === "bearish" ? "text-crimson" : "secondary"}">${a.stance.toUpperCase()}</span></div>`).join("")}
            </div>
          </div>
          <div class="dag-arrow">→</div>
          <div class="dag-node violet" data-goto="research">
            <div class="dag-step">Stage 3 · Debate</div>
            <div class="dag-title">Bull vs Bear &amp; Mgr</div>
            <div class="dag-body">${run.research_brief.debate_turns.length / 2} bounded rounds<br/>Conviction: <strong class="mono">${run.research_brief.conviction.toFixed(2)}</strong></div>
            <span class="badge ${stanceBadge(run.research_brief.bias)}">${escapeHtml(run.research_brief.bias)}</span>
          </div>
          <div class="dag-arrow">→</div>
          <div class="dag-node cobalt" data-goto="risk">
            <div class="dag-step">Stage 4 · Sizing</div>
            <div class="dag-title">Trader Agent</div>
            <div class="dag-body mono">${escapeHtml(prop.side)} ${prop.quantity} sh<br/>${fmtMoney(prop.notional_usd, ccy)}</div>
            <span class="badge cobalt">${prop.horizon_days}d Horizon</span>
          </div>

          <div class="firewall-divider" title="Mandatory Segregation Firewall">
            <div class="firewall-line"></div>
            <div class="firewall-label">FIREWALL</div>
            <div class="firewall-line"></div>
          </div>

          <div class="dag-node emerald" data-goto="risk">
            <div class="dag-step">Stage 5 · Controls</div>
            <div class="dag-title">3-Persona Risk</div>
            <div class="dag-body mono">${risk.opinions.map((o) => `${o.persona.slice(0,3).toUpperCase()}: ${o.suggested_max_qty}`).join(" · ")}<br/>Cap: <strong>${risk.consensus_max_qty}</strong></div>
            <span class="badge ${stanceBadge(comp.status)}">${escapeHtml(comp.status)}</span>
          </div>
          <div class="dag-arrow">→</div>
          <div class="dag-node cobalt" data-goto="gate">
            <div class="dag-step">Stage 6 · AI End</div>
            <div class="dag-title">Fund Manager</div>
            <div class="dag-body mono">${escapeHtml(run.allocation_decision.final_side)} ${run.allocation_decision.final_quantity}<br/>${fmtMoney(run.allocation_decision.estimated_notional_usd, ccy)}</div>
            <span class="badge violet">Terminal AI</span>
          </div>
          <div class="dag-arrow">→</div>
          <div class="dag-node crimson" data-goto="gate">
            <div class="dag-step">Stage 7 · Human</div>
            <div class="dag-title">Fiduciary Gate</div>
            <div class="dag-body">${escapeHtml(run.human_release.approved_by)}<br/>Live orders locked</div>
            <span class="badge ${stanceBadge(dec.status)}">${dec.status === "PENDING_HUMAN_GATE" ? "Review & Sign" : dec.status}</span>
          </div>
        </div>
      </div>
    </div>

    <div class="grid-60-40">
      <div class="card">
        <div class="card-header">
          <div class="card-title">Real-Data Orchestrator Runs</div>
          <span class="card-sub">${state.runs.length} audit packets in <span class="mono">runs/</span></span>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Ticker</th>
                <th>As-Of</th>
                <th>Source</th>
                <th>Bias</th>
                <th>Proposal</th>
                <th>Compliance</th>
                <th>Gate</th>
              </tr>
            </thead>
            <tbody>
              ${state.runs.slice(0, 10).map((r) => `
                <tr class="${r.run_id === run.run_id ? "selected" : ""}" data-select-run="${escapeHtml(r.run_id)}" style="cursor:pointer;">
                  <td class="mono"><strong>${escapeHtml(r.ticker)}</strong></td>
                  <td class="mono secondary">${escapeHtml(r.as_of)}</td>
                  <td><span class="badge slate">${escapeHtml(r.snapshot.data_source === "YAHOO_FINANCE_LIVE" ? "YAHOO" : "NSE CSV")}</span></td>
                  <td><span class="badge ${stanceBadge(r.research_brief.bias)}">${escapeHtml(r.research_brief.bias)}</span></td>
                  <td class="mono">${escapeHtml(r.trade_proposal.side)} ${r.trade_proposal.quantity}</td>
                  <td><span class="badge ${stanceBadge(r.compliance_check.status)}">${escapeHtml(r.compliance_check.status)}</span></td>
                  <td><span class="badge ${stanceBadge(r.human_release.decision.status)}">${r.human_release.decision.status === "PENDING_HUMAN_GATE" ? "PENDING" : r.human_release.decision.status}</span></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title">Official NSE India MCP Servers</div>
          <span class="badge emerald">Config Saved</span>
        </div>
        <div style="display:flex;flex-direction:column;gap:9px;">
          ${Object.entries(mcpServers).map(([name, info]) => `
            <div class="queue-item" style="margin:0;cursor:default;border-left:3px solid var(--cobalt);">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <strong class="mono">${escapeHtml(name)}</strong>
                <span class="badge slate">No Auth</span>
              </div>
              <div class="card-sub mono" style="margin-top:3px;word-break:break-all;">${escapeHtml(info.url)}</div>
              <div class="card-sub" style="margin-top:3px;">${escapeHtml(info.description)}</div>
            </div>
          `).join("")}
          <div class="callout amber" style="font-size:11.5px;">
            <span>NSE MCP terms permit <strong>informational/educational use only</strong> (not for model training). Calibration runs strictly on your local NIFTY 50 CSVs.</span>
          </div>
        </div>
      </div>
    </div>
  `;
}

function buildFiveDayTapeSvg(days) {
  if (!days || !days.length) return "";
  const lows = days.map((d) => d.low);
  const highs = days.map((d) => d.high);
  const minP = Math.min(...lows) * 0.996;
  const maxP = Math.max(...highs) * 1.004;
  const w = 520;
  const h = 185;
  const padY = 22;
  const span = Math.max(0.01, maxP - minP);
  const toY = (p) => h - padY - ((p - minP) / span) * (h - padY * 2);
  const step = (w - 80) / days.length;

  const candles = days.map((d, i) => {
    const cx = 60 + i * step + step / 2;
    const yH = toY(d.high);
    const yL = toY(d.low);
    const yO = toY(d.open);
    const yC = toY(d.close);
    const top = Math.min(yO, yC);
    const bodyH = Math.max(4, Math.abs(yC - yO));
    const isUp = d.close >= d.open;
    const color = isUp ? "#059669" : "#dc2626";
    return `
      <line x1="${cx}" y1="${yH.toFixed(1)}" x2="${cx}" y2="${yL.toFixed(1)}" stroke="${color}" stroke-width="2" />
      <rect x="${cx - 14}" y="${top.toFixed(1)}" width="28" height="${bodyH.toFixed(1)}" rx="2" fill="${color}" />
      <text x="${cx}" y="${h - 4}" fill="#475569" font-size="10" text-anchor="middle" font-family="JetBrains Mono">D${d.day_num} ${d.date.slice(5)}</text>
      <text x="${cx}" y="${Math.max(12, yH - 5).toFixed(1)}" fill="${color}" font-size="9.5" font-weight="700" text-anchor="middle" font-family="JetBrains Mono">${d.change_pct >= 0 ? "+" : ""}${d.change_pct}%</text>
    `;
  }).join("");

  return `<svg style="width:100%;height:190px;display:block;" viewBox="0 0 ${w} ${h}">
    <text x="46" y="${padY + 4}" fill="#64748b" font-size="9.5" text-anchor="end" font-family="JetBrains Mono">${maxP.toFixed(0)}</text>
    <text x="46" y="${h - padY}" fill="#64748b" font-size="9.5" text-anchor="end" font-family="JetBrains Mono">${minP.toFixed(0)}</text>
    <line x1="52" y1="${h - padY}" x2="${w - 16}" y2="${h - padY}" stroke="#cbd5e1" />
    ${candles}
  </svg>`;
}

function renderLiveNewsBlock(ticker) {
  const cached = state.newsCache[ticker];
  if (state.newsLoading && !cached) {
    return `<div class="muted">Fetching live Google News India RSS headlines for <span class="mono">${escapeHtml(ticker)}</span>...</div>`;
  }
  if (!cached) {
    return `<div class="card-sub">Click <strong>Fetch Live News</strong> to pull real recent headlines for <span class="mono">${escapeHtml(ticker)}</span> + ${state.config?.llm_status?.configured ? "Gemini LLM" : "deterministic"} synthesis.</div>`;
  }
  const articles = cached.news?.articles || [];
  const memo = cached.llm_memo || {};
  return `
    <div class="queue-item" style="margin-bottom:10px;cursor:default;border-left:3px solid var(--violet);background:var(--violet-soft);">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
        <strong>AI Research Synthesis</strong>
        <span class="badge ${memo.mode === "GEMINI_LIVE" ? "emerald" : "slate"}">${escapeHtml(memo.mode || "FALLBACK")}</span>
      </div>
      <div class="secondary" style="font-size:12px;">${escapeHtml(memo.memo || "")}</div>
    </div>
    ${articles.length === 0 ? `<div class="card-sub">No catalyst headlines returned in the latest RSS window.</div>` : `
      <div class="grid-2" style="gap:8px;">
        ${articles.map((a) => `
          <div class="queue-item" style="margin:0;cursor:default;padding:9px 11px;">
            <a href="${escapeHtml(a.link)}" target="_blank" rel="noopener noreferrer" style="color:var(--cobalt);text-decoration:none;font-weight:600;">${escapeHtml(a.title)}</a>
            <div class="card-sub mono" style="margin-top:2px;">${escapeHtml(a.publisher)} · ${escapeHtml(a.published_at)}</div>
          </div>
        `).join("")}
      </div>
    `}
  `;
}

function renderSchedulerAlerts() {
  const alerts = state.scheduler?.alerts || [];
  if (!alerts.length) {
    return `<div class="chip" style="color:var(--emerald);border-color:#a7f3d0;background:var(--emerald-soft);white-space:normal;line-height:1.4;">✓ Scheduler active (Mon–Fri 16:00 IST). Click Run Post-Market Refresh to log your first diff &amp; alert snapshot.</div>`;
  }
  return `
    <div style="display:flex;flex-direction:column;gap:6px;max-height:220px;overflow:auto;">
      ${alerts.slice(0, 8).map((a) => `
        <div class="queue-item" style="margin:0;cursor:default;padding:8px 11px;border-left:3px solid ${a.severity === "HIGH" ? "var(--crimson)" : a.severity === "WARN" ? "var(--amber)" : "var(--cobalt)"};">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="badge ${a.severity === "HIGH" ? "crimson" : a.severity === "WARN" ? "amber" : "cobalt"}">${escapeHtml(a.type)}</span>
            <span class="card-sub mono">${escapeHtml(a.time_ist)}</span>
          </div>
          <div style="font-size:12px;margin-top:3px;">${escapeHtml(a.message)}</div>
        </div>
      `).join("")}
    </div>
  `;
}

function renderScoutTeam() {
  const scout = state.scout;
  if (!scout || !scout.leaderboard || !scout.leaderboard.length) {
    return `<div class="card">No 5-day scout scan yet. Click <strong>Scan NSE Universe</strong> to launch the AI team.</div>`;
  }
  const board = scout.leaderboard;
  const active = board.find((r) => r.ticker === state.selectedScoutTicker) || scout.top_pick || board[0];
  const ccy = active.currency || "INR";
  const actColor = active.action === "BUY" ? "emerald" : (active.action === "SELL" ? "crimson" : "amber");
  const scorePct = Math.round(((active.score + 100) / 200) * 100);

  return `
    <div class="page-header">
      <div>
        <div class="page-title">5-Day AI Scout &amp; Watchlist Research Team</div>
        <div class="page-subtitle">Discovers stocks across NSE, watches 5 actual trading days of OHLCV &amp; volume, tests all key factors, and delivers a BUY / SELL / HOLD verdict.</div>
      </div>
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
        <input id="scout-custom-ticker" class="input mono" style="width:170px;" list="nse500-list" placeholder="e.g. TRENT.NS" />
        <button class="btn btn-sm" id="btn-scout-watch">Watch Ticker</button>
        <select id="scout-scope-select" class="ticker-select" title="Scan scope">
          <option value="quick" ${state.scoutScope === "quick" ? "selected" : ""}>Quick (11)</option>
          <option value="50" ${state.scoutScope === "50" ? "selected" : ""}>Top 50</option>
          <option value="100" ${state.scoutScope === "100" ? "selected" : ""}>Top 100</option>
          <option value="250" ${state.scoutScope === "250" ? "selected" : ""}>Top 250</option>
          <option value="all" ${state.scoutScope === "all" ? "selected" : ""}>All 500 NSE</option>
        </select>
        <button class="btn btn-sm btn-primary" id="btn-scout-scan">↻ Scan Universe</button>
      </div>
    </div>

    <div class="card" style="border-left:4px solid var(--${actColor});">
      <div class="card-header" style="align-items:flex-start;">
        <div>
          <div class="card-sub mono">ACTIVE 5-DAY WATCH · ${escapeHtml(active.data_source)} · AS_OF ${escapeHtml(active.as_of)}</div>
          <div style="font-size:22px;font-weight:800;margin-top:2px;">
            ${escapeHtml(active.ticker)} <span class="secondary" style="font-weight:500;font-size:15px;">· ${escapeHtml(active.name)}</span>
          </div>
          <div class="mono" style="font-size:14px;margin-top:4px;">${fmtMoney(active.price, ccy)} · 5D Return: <strong class="${active.tape.five_day_return_pct >= 0 ? "text-emerald" : "text-crimson"}">${active.tape.five_day_return_pct >= 0 ? "+" : ""}${active.tape.five_day_return_pct}%</strong></div>
        </div>
        <div style="text-align:right;">
          <div style="display:flex;gap:8px;justify-content:flex-end;align-items:center;">
            <span class="badge ${actColor}" style="font-size:12.5px;padding:4px 12px;">${escapeHtml(active.outlook)}</span>
            <span class="badge ${actColor}" style="font-size:13.5px;padding:5px 14px;">${escapeHtml(active.action)}</span>
          </div>
          <div class="mono card-sub" style="margin-top:6px;">Factor Score: <strong>${active.score >= 0 ? "+" : ""}${active.score}/100</strong> · Confidence ${(active.confidence * 100).toFixed(0)}%</div>
        </div>
      </div>
      <div class="bar-track" style="height:8px;margin-bottom:12px;">
        <div class="bar-fill ${actColor}" style="width:${scorePct}%;"></div>
      </div>
      <div class="grid-4" style="margin-bottom:10px;">
        <div><div class="card-sub">5D Support (Low)</div><div class="mono" style="font-size:16px;font-weight:700;">${fmtMoney(active.support_5d, ccy)}</div></div>
        <div><div class="card-sub">5D Resistance (High)</div><div class="mono" style="font-size:16px;font-weight:700;">${fmtMoney(active.resistance_5d, ccy)}</div></div>
        <div><div class="card-sub">Suggested Stop-Loss</div><div class="mono text-crimson" style="font-size:16px;font-weight:700;">${fmtMoney(active.suggested_stop_loss, ccy)}</div></div>
        <div><div class="card-sub">Suggested Target</div><div class="mono text-emerald" style="font-size:16px;font-weight:700;">${fmtMoney(active.suggested_target, ccy)}</div></div>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
        <span class="card-sub">${escapeHtml(active.disclaimer)}</span>
        <button class="btn btn-primary btn-sm" id="btn-scout-handoff" data-handoff-ticker="${escapeHtml(active.ticker)}">Send to Orchestrator &amp; Human Gate →</button>
      </div>
    </div>

    <div class="grid-4" style="grid-template-columns:repeat(5, 1fr);">
      ${active.team_reports.map((m) => `
        <div class="card" style="padding:12px;">
          <div style="margin-bottom:6px;"><span class="badge violet">${escapeHtml(m.badge)}</span></div>
          <div class="card-title" style="font-size:12px;margin-bottom:4px;">${escapeHtml(m.role)}</div>
          <div class="secondary" style="font-size:11.5px;line-height:1.4;">${escapeHtml(m.summary)}</div>
        </div>
      `).join("")}
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Actual 5-Day Candlestick Tape</div>
            <div class="card-sub mono">${escapeHtml(active.tape.start_date)} → ${escapeHtml(active.tape.end_date)} · ${escapeHtml(active.tape.volume_bias)} volume</div>
          </div>
        </div>
        ${buildFiveDayTapeSvg(active.tape.days)}
        <div class="table-wrap" style="margin-top:8px;">
          <table>
            <thead><tr><th>Day</th><th>Date</th><th>Open</th><th>High</th><th>Low</th><th>Close</th><th>Chg %</th><th>Vol</th></tr></thead>
            <tbody>
              ${active.tape.days.map((d) => `
                <tr>
                  <td class="mono">D${d.day_num}</td>
                  <td class="mono secondary">${escapeHtml(d.date)}</td>
                  <td class="mono">${d.open.toFixed(1)}</td>
                  <td class="mono">${d.high.toFixed(1)}</td>
                  <td class="mono">${d.low.toFixed(1)}</td>
                  <td class="mono"><strong>${d.close.toFixed(1)}</strong></td>
                  <td class="mono ${d.change_pct >= 0 ? "text-emerald" : "text-crimson"}">${d.change_pct >= 0 ? "+" : ""}${d.change_pct}%</td>
                  <td class="mono secondary">${d.vol_ratio}x</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title">6-Factor Quantitative Scorecard</div>
          <span class="badge ${actColor} mono">Total ${active.score >= 0 ? "+" : ""}${active.score}</span>
        </div>
        <div class="table-wrap" style="margin-bottom:12px;">
          <table>
            <thead><tr><th>Key Factor</th><th>Actual Value</th><th>Signal</th><th>Score</th></tr></thead>
            <tbody>
              ${active.factors.map((f) => `
                <tr>
                  <td><strong>${escapeHtml(f.name)}</strong></td>
                  <td class="mono secondary">${escapeHtml(f.value)}</td>
                  <td><span class="badge ${stanceBadge(f.signal)}">${escapeHtml(f.signal)}</span></td>
                  <td class="mono ${f.score > 0 ? "text-emerald" : f.score < 0 ? "text-crimson" : "secondary"}"><strong>${f.score >= 0 ? "+" : ""}${f.score}</strong></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
        <div class="callout amber" style="flex-direction:column;align-items:flex-start;gap:4px;">
          <strong>Devil's Advocate Risk Checks</strong>
          <ul class="signal-list" style="margin-top:2px;">
            ${active.objections.map((o) => `<li>${escapeHtml(o)}</li>`).join("")}
          </ul>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <div class="card-title">Live News &amp; AI Catalyst Memo</div>
        <div style="display:flex;gap:8px;align-items:center;">
          <span class="badge ${state.config?.llm_status?.configured ? "emerald" : "slate"}">${escapeHtml(state.config?.llm_status?.mode || "DETERMINISTIC")}</span>
          <button class="btn btn-sm" id="btn-fetch-news">↻ Fetch Live News</button>
        </div>
      </div>
      ${renderLiveNewsBlock(active.ticker)}
    </div>

    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Post-Market Auto-Scan (Mon–Fri 16:00 IST)</div>
          <div class="card-sub mono">Next: ${escapeHtml(state.scheduler?.next_run_ist || "—")} · Last: ${escapeHtml(state.scheduler?.last_run_at || "Never")}</div>
        </div>
        <button class="btn btn-sm btn-primary" id="btn-run-postmarket">▶ Run Post-Market Refresh</button>
      </div>
      ${renderSchedulerAlerts()}
    </div>

    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Live NSE Discovery Leaderboard (${board.length} Stocks Watched)</div>
          <div class="card-sub">Ranked by absolute factor conviction. Click any row to inspect its 5-day tape &amp; AI team debate.</div>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Ticker</th><th>Price</th><th>5D Return</th><th>Win Days</th><th>Vol Flow</th><th>RSI(14)</th><th>Score</th><th>Outlook</th><th>Verdict</th></tr></thead>
          <tbody>
            ${board.map((r) => `
              <tr class="${r.ticker === active.ticker ? "selected" : ""}" data-select-scout="${escapeHtml(r.ticker)}" style="cursor:pointer;">
                <td class="mono"><strong>${escapeHtml(r.ticker)}</strong></td>
                <td class="mono">${fmtMoney(r.price, r.currency || "INR")}</td>
                <td class="mono ${r.tape.five_day_return_pct >= 0 ? "text-emerald" : "text-crimson"}">${r.tape.five_day_return_pct >= 0 ? "+" : ""}${r.tape.five_day_return_pct}%</td>
                <td class="mono">${r.tape.green_days}/5</td>
                <td><span class="badge ${r.tape.volume_bias === "ACCUMULATION" ? "emerald" : r.tape.volume_bias === "DISTRIBUTION" ? "crimson" : "slate"}">${escapeHtml(r.tape.volume_bias)}</span></td>
                <td class="mono">${r.indicators.rsi_14.toFixed(1)}</td>
                <td class="mono"><strong>${r.score >= 0 ? "+" : ""}${r.score}</strong></td>
                <td><span class="badge ${r.action === "BUY" ? "emerald" : r.action === "SELL" ? "crimson" : "amber"}">${escapeHtml(r.outlook)}</span></td>
                <td><span class="badge ${r.action === "BUY" ? "emerald" : r.action === "SELL" ? "crimson" : "amber"}">${escapeHtml(r.action)}</span></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderScoutBacktestLab() {
  const bt = state.scoutBacktest;
  if (!bt) return `<div class="card">No 5-day scout backtest loaded. Click <strong>Re-Run Hit-Rate Test</strong>.</div>`;
  const ov = bt.overall;
  const bo = bt.buy_only;
  const so = bt.sell_only;
  return `
    <div class="page-header">
      <div>
        <div class="page-title">5-Day Scout Hit-Rate Backtest Lab</div>
        <div class="page-subtitle">Out-of-sample test of the exact 6-factor scorecard across <strong>${bt.tickers_tested} NSE stocks</strong> (net of ${bt.round_trip_cost_bps} bps Indian STT/brokerage/slippage).</div>
      </div>
      <button class="btn btn-sm btn-primary" id="btn-run-scout-bt">↻ Re-Run Hit-Rate Test</button>
    </div>

    <div class="callout ${ov.avg_net_pct >= 0 ? "emerald" : "amber"}">
      <span><strong>Reality Check:</strong> ${escapeHtml(bt.note)} Use the Factor Edge table below to see which signals actually work vs. drag performance down.</span>
      <span class="badge ${ov.avg_net_pct >= 0 ? "emerald" : "amber"}">${ov.signals} Non-Overlapping Signals</span>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Overall Win Rate (5D Net)</div>
        <div class="kpi-value ${ov.win_rate_pct >= 52 ? "text-emerald" : "text-amber"}">${ov.win_rate_pct}%</div>
        <div class="kpi-meta mono">${ov.signals} trades · PF ${ov.profit_factor}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Overall Avg Net 5D Return</div>
        <div class="kpi-value ${ov.avg_net_pct >= 0 ? "text-emerald" : "text-crimson"}">${ov.avg_net_pct >= 0 ? "+" : ""}${ov.avg_net_pct}%</div>
        <div class="kpi-meta mono">Win ${ov.avg_win_pct >= 0 ? "+" : ""}${ov.avg_win_pct}% / Loss ${ov.avg_loss_pct}%</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">BUY Signal Accuracy</div>
        <div class="kpi-value ${bo.win_rate_pct >= 52 ? "text-emerald" : "text-amber"}">${bo.win_rate_pct}%</div>
        <div class="kpi-meta mono">${bo.signals} BUY · Avg ${bo.avg_net_pct >= 0 ? "+" : ""}${bo.avg_net_pct}%</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">SELL / Avoid Accuracy</div>
        <div class="kpi-value ${so.win_rate_pct >= 52 ? "text-emerald" : "text-amber"}">${so.win_rate_pct}%</div>
        <div class="kpi-meta mono">${so.signals} SELL · Avg ${so.avg_net_pct >= 0 ? "+" : ""}${so.avg_net_pct}%</div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header">
          <div class="card-title">Per-Factor Directional Edge</div>
          <span class="badge violet">All 5D Windows</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Factor</th><th>Samples</th><th>Hit Rate %</th><th>Avg Dir 5D %</th><th>Verdict</th></tr></thead>
            <tbody>
              ${bt.factor_edge.map((f) => `
                <tr>
                  <td><strong>${escapeHtml(f.factor)}</strong></td>
                  <td class="mono secondary">${f.samples}</td>
                  <td class="mono"><strong>${f.hit_rate_pct}%</strong></td>
                  <td class="mono ${f.avg_dir_ret_5d_pct >= 0 ? "text-emerald" : "text-crimson"}">${f.avg_dir_ret_5d_pct >= 0 ? "+" : ""}${f.avg_dir_ret_5d_pct}%</td>
                  <td><span class="badge ${f.avg_dir_ret_5d_pct > 0.08 ? "emerald" : f.avg_dir_ret_5d_pct < -0.05 ? "crimson" : "slate"}">${f.avg_dir_ret_5d_pct > 0.08 ? "EDGE" : f.avg_dir_ret_5d_pct < -0.05 ? "DRAG" : "FLAT"}</span></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title">Per-Stock 5-Day Performance</div>
          <span class="badge cobalt">Net of ${bt.round_trip_cost_bps} bps</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Ticker</th><th>Signals</th><th>BUY / SELL</th><th>Win %</th><th>Avg Net 5D</th></tr></thead>
            <tbody>
              ${bt.per_ticker.map((t) => `
                <tr>
                  <td class="mono"><strong>${escapeHtml(t.ticker)}</strong></td>
                  <td class="mono">${t.signals}</td>
                  <td class="mono secondary">${t.buy_signals} / ${t.sell_signals}</td>
                  <td class="mono">${t.win_rate_pct}%</td>
                  <td class="mono ${t.avg_net_5d_pct >= 0 ? "text-emerald" : "text-crimson"}">${t.avg_net_5d_pct >= 0 ? "+" : ""}${t.avg_net_5d_pct}%</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <div class="card-title">Most Recent Tested 5-Day Signals</div>
        <span class="card-sub">Point-in-time historical verification</span>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Ticker</th><th>Entry → Exit</th><th>Action</th><th>Score</th><th>Raw 5D %</th><th>Net 5D %</th><th>Result</th></tr></thead>
          <tbody>
            ${bt.recent_signals.map((s) => `
              <tr>
                <td class="mono"><strong>${escapeHtml(s.ticker)}</strong></td>
                <td class="mono secondary">${escapeHtml(s.entry_date)} → ${escapeHtml(s.exit_date)}</td>
                <td><span class="badge ${s.action === "BUY" ? "emerald" : "crimson"}">${escapeHtml(s.action)}</span></td>
                <td class="mono">${s.score >= 0 ? "+" : ""}${s.score}</td>
                <td class="mono">${s.raw_fwd_5d_pct >= 0 ? "+" : ""}${s.raw_fwd_5d_pct}%</td>
                <td class="mono ${s.net_return_pct >= 0 ? "text-emerald" : "text-crimson"}">${s.net_return_pct >= 0 ? "+" : ""}${s.net_return_pct}%</td>
                <td><span class="badge ${s.win ? "emerald" : "crimson"}">${s.win ? "WIN" : "LOSS"}</span></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderResearchStudio(run) {
  const b = run.research_brief;
  const ccy = run.snapshot.currency || "INR";
  const rounds = [...new Set(b.debate_turns.map((t) => t.round_num))];

  return `
    <div class="page-header">
      <div>
        <div class="page-title">Research &amp; Dialectical Debate Studio</div>
        <div class="page-subtitle">${escapeHtml(run.ticker)} · ${fmtMoney(run.snapshot.price, ccy)} · <span class="mono">${escapeHtml(run.snapshot.data_source)}</span> as_of <span class="mono">${escapeHtml(run.as_of)}</span></div>
      </div>
      <div style="display:flex;gap:8px;align-items:center;">
        <span class="badge violet">${rounds.length} / ${rounds.length} Rounds</span>
        <span class="badge ${stanceBadge(b.bias)}">${escapeHtml(b.bias)} · ${b.conviction.toFixed(2)}</span>
      </div>
    </div>

    <div class="grid-4">
      ${run.analyst_reports.map((a) => `
        <div class="card">
          <div class="card-header" style="margin-bottom:8px;">
            <div class="card-title" style="text-transform:capitalize;">${escapeHtml(a.domain)} Analyst</div>
            <span class="badge ${stanceBadge(a.stance)}">${escapeHtml(a.stance)}</span>
          </div>
          <div class="card-sub mono">Confidence: ${(a.confidence * 100).toFixed(0)}%</div>
          <div class="bar-track"><div class="bar-fill ${stanceBadge(a.stance) === "emerald" ? "emerald" : stanceBadge(a.stance) === "crimson" ? "crimson" : ""}" style="width:${(a.confidence * 100).toFixed(0)}%;"></div></div>
          <p style="font-size:12px;color:var(--text-secondary);margin-top:10px;">${escapeHtml(a.summary)}</p>
          <ul class="signal-list">
            ${a.key_signals.map((s) => `<li class="mono">${escapeHtml(s)}</li>`).join("")}
          </ul>
        </div>
      `).join("")}
    </div>

    <div class="grid-65-35">
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Bounded Bull vs. Bear Adversarial Debate</div>
            <div class="card-sub">Structured handoff driven by real computed technical &amp; momentum indicators.</div>
          </div>
          <span class="badge cobalt">Structured Protocol</span>
        </div>
        ${rounds.map((rNum) => `
          <div class="debate-round-label">Round ${rNum}</div>
          ${b.debate_turns.filter((t) => t.round_num === rNum).map((t) => `
            <div class="debate-bubble ${t.side}">
              <div class="debate-meta">
                <strong class="${t.side === "bull" ? "text-emerald" : "text-crimson"}">${t.side === "bull" ? "BULLISH RESEARCHER" : "BEARISH RESEARCHER"}</strong>
                <span class="mono">${t.rebuttal_to ? "Rebuttal to prior turn" : "Opening thesis"}</span>
              </div>
              <div>${escapeHtml(t.argument)}</div>
            </div>
          `).join("")}
        `).join("")}
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title">Research Manager Brief</div>
          <span class="badge ${stanceBadge(b.bias)}">${escapeHtml(b.bias)}</span>
        </div>
        <div class="kpi-value mono" style="margin-bottom:4px;">${b.conviction.toFixed(2)}</div>
        <div class="card-sub">Synthesis Conviction Score (0.00 – 1.00)</div>
        <div class="bar-track" style="margin-bottom:14px;"><div class="bar-fill violet" style="width:${(b.conviction * 100).toFixed(0)}%;"></div></div>
        <p style="color:var(--text-secondary);font-size:12.5px;margin-bottom:14px;">${escapeHtml(b.synthesis)}</p>
        <div class="card-sub" style="margin-bottom:4px;">UPSIDE CATALYSTS</div>
        <div class="chip-list" style="margin-bottom:12px;">
          ${b.upside_catalysts.map((c) => `<span class="badge emerald">${escapeHtml(c)}</span>`).join("")}
        </div>
        <div class="card-sub" style="margin-bottom:4px;">DOWNSIDE RISKS</div>
        <div class="chip-list" style="margin-bottom:16px;">
          ${b.downside_risks.map((c) => `<span class="badge amber">${escapeHtml(c)}</span>`).join("")}
        </div>
        <button class="btn btn-primary" style="width:100%;" data-goto="risk">Inspect Trader Sizing &amp; Risk →</button>
      </div>
    </div>
  `;
}

function renderRiskDesk(run) {
  const prop = run.trade_proposal;
  const risk = run.risk_deliberation;
  const comp = run.compliance_check;
  const ccy = run.snapshot.currency || "INR";
  const nav = getBaseNav();
  const orderPct = nav > 0 ? (prop.notional_usd / nav) * 100 : 0;

  return `
    <div class="page-header">
      <div>
        <div class="page-title">Risk Firewall &amp; Pre-Trade Compliance Desk</div>
        <div class="page-subtitle">Independent challenge layer separating alpha generation from capital protection.</div>
      </div>
      <span class="badge ${stanceBadge(comp.status)}">Firewall Status: ${escapeHtml(comp.status)}</span>
    </div>

    <div class="callout">
      <span><strong>MANDATORY SEGREGATION FIREWALL ACTIVE</strong> — Proposing agents cannot modify risk ceilings, override compliance blocks, or release orders.</span>
      <span class="badge crimson">Deterministic Gate</span>
    </div>

    <div class="card">
      <div class="card-header" style="margin-bottom:8px;">
        <div class="card-title">Trader Agent Proposal</div>
        <span class="badge cobalt mono">${escapeHtml(prop.side)} ${prop.quantity} ${escapeHtml(prop.ticker)}</span>
      </div>
      <div class="grid-4">
        <div><div class="card-sub">Estimated Notional</div><div class="mono" style="font-size:17px;font-weight:700;">${fmtMoney(prop.notional_usd, ccy)}</div><div class="card-sub mono">${orderPct.toFixed(1)}% of NAV</div></div>
        <div><div class="card-sub">Entry Reference</div><div class="mono" style="font-size:17px;font-weight:700;">${fmtMoney(prop.estimated_price, ccy)}</div><div class="card-sub">Horizon ${prop.horizon_days} days</div></div>
        <div><div class="card-sub">Target Price</div><div class="mono text-emerald" style="font-size:17px;font-weight:700;">${prop.target_price ? fmtMoney(prop.target_price, ccy) : "—"}</div><div class="card-sub">+12% upside target</div></div>
        <div><div class="card-sub">Stop Loss</div><div class="mono text-crimson" style="font-size:17px;font-weight:700;">${prop.stop_loss ? fmtMoney(prop.stop_loss, ccy) : "—"}</div><div class="card-sub">-6% downside stop</div></div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header">
          <div class="card-title">Three-Persona Risk Deliberation Team</div>
          <span class="badge violet mono">Consensus Cap: ${risk.consensus_max_qty}</span>
        </div>
        <div style="display:flex;flex-direction:column;gap:10px;">
          ${risk.opinions.map((o) => {
            const pct = prop.quantity > 0 ? Math.min(100, (o.suggested_max_qty / prop.quantity) * 100) : 100;
            return `
              <div class="queue-item" style="margin:0;cursor:default;">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
                  <strong style="text-transform:capitalize;">${escapeHtml(o.persona)} Risk Agent</strong>
                  <div style="display:flex;gap:6px;align-items:center;">
                    <span class="mono">${o.suggested_max_qty} max</span>
                    <span class="badge ${stanceBadge(o.recommendation)}">${escapeHtml(o.recommendation)}</span>
                  </div>
                </div>
                <div class="card-sub">${escapeHtml(o.rationale)}</div>
                <div class="bar-track"><div class="bar-fill ${o.recommendation === "TRIM" ? "amber" : "emerald"}" style="width:${pct}%;"></div></div>
              </div>
            `;
          }).join("")}
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title">Deterministic Pre-Trade Compliance Engine</div>
          <span class="badge ${stanceBadge(comp.status)}">${escapeHtml(comp.status)}</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Rule ID</th><th>Type</th><th>Result</th></tr></thead>
            <tbody>
              ${comp.rules_checked.map((rule) => {
                const hit = comp.breaches.find((b) => b.toLowerCase().includes(rule.toLowerCase().split("_")[1] || ""));
                return `<tr><td class="mono"><strong>${escapeHtml(rule)}</strong></td><td class="secondary">Deterministic Python</td><td><span class="badge ${hit ? "crimson" : "emerald"}">${hit ? "BLOCK" : "PASS"}</span></td></tr>`;
              }).join("")}
            </tbody>
          </table>
        </div>
        <div style="margin-top:14px;display:flex;justify-content:flex-end;">
          <button class="btn btn-primary" data-goto="gate">Open Human Fiduciary Gate →</button>
        </div>
      </div>
    </div>
  `;
}

function renderHumanGate(selectedRun) {
  const filtered = state.runs.filter((r) => {
    if (state.gateFilter === "pending") return r.human_release.decision.status === "PENDING_HUMAN_GATE";
    if (state.gateFilter === "decided") return r.human_release.decision.status !== "PENDING_HUMAN_GATE";
    return true;
  });
  const active = filtered.find((r) => r.run_id === selectedRun.run_id) || filtered[0] || selectedRun;
  const ccy = active.snapshot.currency || "INR";
  const dec = active.human_release.decision;
  const isPending = dec.status === "PENDING_HUMAN_GATE";
  const qtyVal = state.overrideQty !== null ? state.overrideQty : active.allocation_decision.final_quantity;

  let tabBody = "";
  if (state.gateTab === "brief") {
    tabBody = `<p class="secondary" style="margin-bottom:8px;">${escapeHtml(active.research_brief.synthesis)}</p>
      <div class="chip-list">${active.research_brief.upside_catalysts.map((c) => `<span class="badge emerald">${escapeHtml(c)}</span>`).join("")}
      ${active.research_brief.downside_risks.map((c) => `<span class="badge amber">${escapeHtml(c)}</span>`).join("")}</div>`;
  } else if (state.gateTab === "risk") {
    tabBody = active.risk_deliberation.opinions.map((o) => `
      <div class="queue-item" style="margin-bottom:6px;cursor:default;">
        <strong style="text-transform:capitalize;">${escapeHtml(o.persona)}</strong> —
        <span class="badge ${stanceBadge(o.recommendation)}">${escapeHtml(o.recommendation)}</span>
        <span class="mono"> (${o.suggested_max_qty})</span>
        <div class="card-sub">${escapeHtml(o.rationale)}</div>
      </div>`).join("");
  } else if (state.gateTab === "compliance") {
    tabBody = `<div class="chip-list">${active.compliance_check.rules_checked.map((r) => `<span class="badge emerald">✓ ${escapeHtml(r)}</span>`).join("")}</div>`;
  } else {
    tabBody = `<div class="json-box">${escapeHtml(JSON.stringify(active, null, 2))}</div>`;
  }

  return `
    <div class="page-header">
      <div>
        <div class="page-title">Human Fiduciary Gate</div>
        <div class="page-subtitle">Non-delegable approval queue before any paper order hits IBOR.</div>
      </div>
      <span class="badge crimson">AI Terminal Node Reached</span>
    </div>

    <div class="gate-layout">
      <div class="card">
        <div class="tabs" style="margin-bottom:10px;">
          <button class="tab-btn ${state.gateFilter === "all" ? "active" : ""}" data-gate-filter="all">All (${state.runs.length})</button>
          <button class="tab-btn ${state.gateFilter === "pending" ? "active" : ""}" data-gate-filter="pending">Pending (${state.runs.filter((r) => r.human_release.decision.status === "PENDING_HUMAN_GATE").length})</button>
          <button class="tab-btn ${state.gateFilter === "decided" ? "active" : ""}" data-gate-filter="decided">Signed</button>
        </div>
        ${filtered.map((r) => `
          <div class="queue-item ${r.run_id === active.run_id ? "active" : ""}" data-select-run="${escapeHtml(r.run_id)}">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong class="mono">${escapeHtml(r.allocation_decision.final_side)} ${r.allocation_decision.final_quantity} ${escapeHtml(r.ticker)}</strong>
              <span class="badge ${stanceBadge(r.human_release.decision.status)}">${r.human_release.decision.status === "PENDING_HUMAN_GATE" ? "PENDING" : r.human_release.decision.status}</span>
            </div>
            <div class="card-sub mono" style="margin-top:4px;">${escapeHtml(r.snapshot.data_source)} · ${fmtMoney(r.allocation_decision.estimated_notional_usd, r.snapshot.currency || "INR")}</div>
          </div>
        `).join("")}
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Fiduciary Decision Console — <span class="mono">${escapeHtml(active.run_id)}</span></div>
            <div class="card-sub">Paper execution mode · Live brokerage routing disabled.</div>
          </div>
          <span class="badge ${stanceBadge(dec.status)}">${escapeHtml(dec.status)}</span>
        </div>

        <div class="table-wrap" style="margin-bottom:14px;">
          <table>
            <thead><tr><th>Trader Proposal</th><th>Risk Consensus</th><th>Fund Manager Rec.</th><th>Override Qty</th></tr></thead>
            <tbody>
              <tr>
                <td class="mono">${escapeHtml(active.trade_proposal.side)} ${active.trade_proposal.quantity}</td>
                <td class="mono">${active.risk_deliberation.consensus_max_qty} max</td>
                <td class="mono"><strong>${escapeHtml(active.allocation_decision.final_side)} ${active.allocation_decision.final_quantity}</strong> (${fmtMoney(active.allocation_decision.estimated_notional_usd, ccy)})</td>
                <td style="width:120px;"><input id="gate-qty-input" class="input mono" type="number" min="0" value="${qtyVal}" ${isPending ? "" : "disabled"} /></td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="tabs">
          <button class="tab-btn ${state.gateTab === "brief" ? "active" : ""}" data-gate-tab="brief">Research Brief</button>
          <button class="tab-btn ${state.gateTab === "risk" ? "active" : ""}" data-gate-tab="risk">Risk Opinions</button>
          <button class="tab-btn ${state.gateTab === "compliance" ? "active" : ""}" data-gate-tab="compliance">Compliance Trace</button>
          <button class="tab-btn ${state.gateTab === "json" ? "active" : ""}" data-gate-tab="json">Raw Audit JSON</button>
        </div>
        <div>${tabBody}</div>

        <div class="signoff-footer">
          <label class="checkbox-row">
            <input type="checkbox" id="gate-attest" ${state.attestChecked ? "checked" : ""} ${isPending ? "" : "disabled"} />
            <span>I have reviewed the real-data thesis, risk deliberation, and IPS compliance checks as Designated Portfolio Officer.</span>
          </label>
          <textarea id="gate-notes" class="textarea" placeholder="Optional fiduciary decision notes..." ${isPending ? "" : "disabled"}>${escapeHtml(state.decisionNotes || (isPending ? "" : active.human_release.notes))}</textarea>
          <div class="actions-row">
            <span class="chip mono">Officer: ${escapeHtml(active.human_release.approved_by)}</span>
            <div style="display:flex;gap:8px;">
              <button class="btn btn-danger-ghost" id="btn-gate-reject" ${isPending ? "" : "disabled"}>Reject Order</button>
              <button class="btn btn-emerald" id="btn-gate-approve" ${isPending && state.attestChecked ? "" : "disabled"}>Approve Paper Execution</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;
}

function renderBooksRecon(run) {
  const breaks = run.recon_breaks || [];
  const nav = getBaseNav();
  const ccy = run.snapshot.currency || "INR";
  const dec = run.human_release.decision;
  const approvedBuy = dec.status === "APPROVED" && dec.final_side === "BUY";
  const notional = approvedBuy ? dec.estimated_notional_usd : 0;
  const iborCash = nav - notional;
  const settled = breaks.length === 0;
  const aborCash = settled ? iborCash : nav;
  const iborQty = approvedBuy ? dec.final_quantity : 0;
  const aborQty = settled ? iborQty : 0;

  const cats = [
    ["SETTLEMENT_FAIL", "1. Settlement Fails"],
    ["BOOKING_ERROR", "2. Booking Errors"],
    ["CORPORATE_ACTION_GAP", "3. Corporate Action Gaps"],
    ["PRICING_FX_DIFFERENCE", "4. Pricing & FX Diffs"],
  ];
  const visibleBreaks = state.reconFilter === "ALL" ? breaks : breaks.filter((b) => b.category === state.reconFilter);

  return `
    <div class="page-header">
      <div>
        <div class="page-title">Three-Book Ledger &amp; Intraday T+1 Recon</div>
        <div class="page-subtitle">Run <span class="mono">${escapeHtml(run.run_id)}</span> · INR base accounting across IBOR, ABOR, and PBOR.</div>
      </div>
      <div style="display:flex;gap:8px;">
        <button class="btn" id="btn-recon-unsettled">Simulate T+0 Unsettled</button>
        <button class="btn btn-primary" id="btn-recon-settle">✓ Simulate T+1 Settlement</button>
      </div>
    </div>

    <div class="grid-3">
      <div class="book-card ibor">
        <div class="card-header" style="margin-bottom:6px;"><div class="card-title">IBOR — Investment Book</div><span class="badge cobalt">Live</span></div>
        <div class="kpi-value mono">${fmtMoney(iborCash, ccy)}</div>
        <div class="card-sub mono">Cash · ${iborQty} ${escapeHtml(run.ticker)} @ ${fmtMoney(run.snapshot.price, ccy)}</div>
      </div>
      <div class="book-card abor">
        <div class="card-header" style="margin-bottom:6px;"><div class="card-title">ABOR — Accounting Book</div><span class="badge ${settled ? "emerald" : "amber"}">${settled ? "Settled" : "Pending T+1"}</span></div>
        <div class="kpi-value mono">${fmtMoney(aborCash, ccy)}</div>
        <div class="card-sub mono">Cash · ${aborQty} ${escapeHtml(run.ticker)} confirmed</div>
      </div>
      <div class="book-card pbor">
        <div class="card-header" style="margin-bottom:6px;"><div class="card-title">PBOR — Performance Book</div><span class="badge emerald">Real Data</span></div>
        <div class="kpi-value mono text-emerald">${(run.snapshot.revenue_growth_yoy * 100).toFixed(2)}%</div>
        <div class="card-sub mono">Trailing 1Y underlying return</div>
      </div>
    </div>

    <div class="grid-4">
      ${cats.map(([key, label]) => {
        const count = breaks.filter((b) => b.category === key).length;
        return `
          <div class="card" data-recon-filter="${state.reconFilter === key ? "ALL" : key}" style="cursor:pointer;border-color:${state.reconFilter === key ? "var(--cobalt)" : "var(--border)"};">
            <div class="card-sub">${label}</div>
            <div class="kpi-value ${count ? "text-amber" : "text-emerald"}" style="margin-top:4px;">${count}</div>
          </div>
        `;
      }).join("")}
    </div>

    <div class="card">
      <div class="card-header">
        <div class="card-title">Exception Break Queue (${visibleBreaks.length})</div>
        ${state.reconFilter !== "ALL" ? `<button class="btn btn-sm" data-recon-filter="ALL">Clear Filter</button>` : ""}
      </div>
      ${visibleBreaks.length === 0 ? `<div class="chip" style="color:var(--emerald);border-color:#a7f3d0;background:var(--emerald-soft);">✓ Zero reconciliation breaks. IBOR and ABOR are synchronized.</div>` : `
        <div class="table-wrap">
          <table>
            <thead><tr><th>Category</th><th>Ticker</th><th>Difference</th><th>Description</th><th>Aging</th></tr></thead>
            <tbody>
              ${visibleBreaks.map((b) => `
                <tr>
                  <td><span class="badge amber">${escapeHtml(b.category)}</span></td>
                  <td class="mono"><strong>${escapeHtml(b.ticker)}</strong></td>
                  <td class="mono text-amber">${b.difference.toLocaleString("en-IN")}</td>
                  <td>${escapeHtml(b.description)}</td>
                  <td class="mono secondary">T+0 Intraday</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      `}
    </div>
  `;
}

function buildBarChartSvg(labels, values, unit) {
  const maxVal = Math.max(1, ...values.map((v) => Math.abs(v || 0)));
  const w = 420;
  const h = 210;
  const baseY = 104;
  const scale = 60 / maxVal;
  const barW = 48;
  const gap = 30;

  const bars = labels.map((lbl, i) => {
    const x = 24 + i * (barW + gap);
    const val = Number(values[i] || 0);
    const bh = Math.max(3, Math.abs(val) * scale);
    const y = val >= 0 ? baseY - bh : baseY;
    const fill = i === 0 ? "#2563eb" : "#cbd5e1";
    const textY = val >= 0 ? y - 6 : y + bh + 13;
    return `
      <rect x="${x}" y="${y}" width="${barW}" height="${bh}" rx="4" fill="${fill}" />
      <text x="${x + barW / 2}" y="${textY}" fill="${i === 0 ? "#2563eb" : "#334155"}" font-size="10" font-weight="${i === 0 ? "700" : "600"}" text-anchor="middle" font-family="JetBrains Mono">${val}${unit}</text>
      <text x="${x + barW / 2}" y="${h - 8}" fill="${i === 0 ? "#0f172a" : "#64748b"}" font-size="10" font-weight="${i === 0 ? "700" : "500"}" text-anchor="middle">${escapeHtml(lbl)}</text>
    `;
  }).join("");

  return `<svg class="chart-svg" viewBox="0 0 ${w} ${h}">
    <line x1="12" y1="${baseY}" x2="${w - 12}" y2="${baseY}" stroke="#cbd5e1" stroke-width="1" />
    ${bars}
  </svg>`;
}

function buildEquityCurveSvg(curves) {
  const ma = curves["Multi-Agent"] || [];
  const bh = curves["Buy & Hold"] || [];
  const allVals = [...ma.map((p) => p.equity), ...bh.map((p) => p.equity)];
  if (allVals.length < 2) return `<div class="muted">Insufficient curve points.</div>`;
  const minV = Math.min(...allVals) * 0.99;
  const maxV = Math.max(...allVals) * 1.01;
  const w = 900;
  const h = 210;
  const padX = 48;
  const padY = 20;

  const toPoints = (arr) =>
    arr
      .map((pt, i) => {
        const x = padX + (i / Math.max(1, arr.length - 1)) * (w - padX * 2);
        const y = h - padY - ((pt.equity - minV) / Math.max(0.01, maxV - minV)) * (h - padY * 2);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");

  return `<svg style="width:100%;height:220px;display:block;" viewBox="0 0 ${w} ${h}">
    <line x1="${padX}" y1="${padY}" x2="${padX}" y2="${h - padY}" stroke="#cbd5e1" />
    <line x1="${padX}" y1="${h - padY}" x2="${w - padX}" y2="${h - padY}" stroke="#cbd5e1" />
    <polyline fill="none" stroke="#94a3b8" stroke-width="2" stroke-dasharray="4 3" points="${toPoints(bh)}" />
    <polyline fill="none" stroke="#2563eb" stroke-width="2.5" points="${toPoints(ma)}" />
    <text x="${padX - 6}" y="${padY + 6}" fill="#475569" font-size="10" text-anchor="end" font-family="JetBrains Mono">${maxV.toFixed(0)}</text>
    <text x="${padX - 6}" y="${h - padY}" fill="#475569" font-size="10" text-anchor="end" font-family="JetBrains Mono">${minV.toFixed(0)}</text>
    <text x="${padX}" y="${h - 4}" fill="#64748b" font-size="10" font-family="JetBrains Mono">${escapeHtml(ma[0]?.date || "")}</text>
    <text x="${w - padX}" y="${h - 4}" fill="#64748b" font-size="10" text-anchor="end" font-family="JetBrains Mono">${escapeHtml(ma[ma.length - 1]?.date || "")}</text>
    <text x="${w - padX}" y="${padY + 10}" fill="#2563eb" font-size="11" text-anchor="end" font-weight="700">― Multi-Agent</text>
    <text x="${w - padX - 96}" y="${padY + 10}" fill="#64748b" font-size="11" text-anchor="end">┄ Buy &amp; Hold</text>
  </svg>`;
}

function renderBacktestLab() {
  const bt = state.config.backtest;
  const d = bt.datasets[state.backtestSplit];
  const p = bt.best_params;
  return `
    <div class="page-header">
      <div>
        <div class="page-title">NIFTY 50 Walk-Forward Training &amp; Backtest Lab</div>
        <div class="page-subtitle">Real NSE CSVs · Trained on <strong>${escapeHtml(bt.train_period)}</strong> · Tested out-of-sample on <strong>${escapeHtml(bt.test_period)}</strong></div>
      </div>
      <div style="display:flex;gap:8px;align-items:center;">
        <button class="btn btn-sm ${state.backtestSplit === "train" ? "btn-primary" : ""}" data-bt-split="train">Train (2024–25)</button>
        <button class="btn btn-sm ${state.backtestSplit === "test" ? "btn-primary" : ""}" data-bt-split="test">Test (2025–26 OOS)</button>
        <button class="btn btn-sm" id="btn-retrain">↻ Re-Train</button>
      </div>
    </div>

    <div class="chip mono" style="width:fit-content;">
      Calibrated Params (5 bps cost/switch): <strong>RSI Entry ${p.rsi_entry}</strong> · <strong>RSI Exit ${p.rsi_exit}</strong> · <strong>Vol Cap ${(p.vol_cap * 100).toFixed(0)}%</strong>
    </div>

    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Equity Curve (Base = 100) — ${escapeHtml(d.label)}</div>
          <div class="card-sub mono">${escapeHtml(d.period)} · Strict point-in-time decisions (zero look-ahead)</div>
        </div>
      </div>
      ${buildEquityCurveSvg(d.equity_curve)}
    </div>

    <div class="grid-3">
      <div class="card">
        <div class="card-header"><div class="card-title">Annualized Return (ARR %)</div><span class="badge emerald">Real CSV</span></div>
        ${buildBarChartSvg(bt.strategies, d.arr, "%")}
      </div>
      <div class="card">
        <div class="card-header"><div class="card-title">Sharpe Ratio</div><span class="badge emerald">Risk-adjusted</span></div>
        ${buildBarChartSvg(bt.strategies, d.sharpe, "")}
      </div>
      <div class="card">
        <div class="card-header"><div class="card-title">Max Drawdown (MDD %)</div><span class="badge cobalt">Lower better</span></div>
        ${buildBarChartSvg(bt.strategies, d.mdd, "%")}
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <div class="card-title">Real NIFTY 50 Episodic Memory Lessons</div>
        <span class="badge violet">Extracted from CSV History</span>
      </div>
      <div style="display:flex;flex-direction:column;gap:8px;">
        ${bt.memory_log.map((m) => `
          <div class="queue-item" style="margin:0;cursor:default;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
              <div><strong class="mono">${escapeHtml(m.ticker)}</strong> <span class="badge cobalt" style="margin-left:6px;">${escapeHtml(m.tag)}</span> <span class="card-sub mono">${escapeHtml(m.date)}</span></div>
              <span class="mono ${String(m.delta).startsWith("-") ? "text-crimson" : "text-emerald"}">${escapeHtml(m.delta)}</span>
            </div>
            <div class="secondary">${escapeHtml(m.lesson)}</div>
          </div>
        `).join("")}
      </div>
    </div>
  `;
}

function renderUniverseDirectory() {
  const q = state.universeQuery.trim().toLowerCase();
  const sec = state.universeSector.trim().toLowerCase();
  const sectors = state.config?.sectors || [];
  const all = state.universe || [];
  const filtered = all.filter((s) => {
    if (sec && s.sector.toLowerCase() !== sec) return false;
    if (q && !s.ticker.toLowerCase().includes(q) && !s.name.toLowerCase().includes(q) && !s.sector.toLowerCase().includes(q)) return false;
    return true;
  });

  return `
    <div class="page-header">
      <div>
        <div class="page-title">NSE 500 Directory (${all.length} Loaded)</div>
        <div class="page-subtitle">Official NIFTY 500 constituents from NSE / Nifty Indices (<span class="mono">data/ind_nifty500list.csv</span>) + live Yahoo Finance data.</div>
      </div>
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
        <input id="univ-search" class="input mono" style="width:220px;" value="${escapeHtml(state.universeQuery)}" placeholder="Search symbol, name, sector..." />
        <select id="univ-sector" class="ticker-select" style="max-width:210px;">
          <option value="">All Sectors (${sectors.length})</option>
          ${sectors.map((name) => `<option value="${escapeHtml(name)}" ${state.universeSector === name ? "selected" : ""}>${escapeHtml(name)}</option>`).join("")}
        </select>
        ${state.universeSector ? `<button class="btn btn-sm btn-primary" id="btn-scan-sector">↻ Scan Sector</button>` : ""}
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <div class="card-title">Showing ${Math.min(filtered.length, 150)} of ${filtered.length} matching stock(s)</div>
        <span class="badge cobalt mono">Total Universe: ${all.length}</span>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Ticker</th><th>Company Name</th><th>Sector / Industry</th><th>Exchange</th><th>Actions</th></tr></thead>
          <tbody>
            ${filtered.slice(0, 150).map((s) => `
              <tr>
                <td class="mono"><strong>${escapeHtml(s.ticker)}</strong></td>
                <td>${escapeHtml(s.name)}</td>
                <td><span class="badge slate">${escapeHtml(s.sector)}</span></td>
                <td class="mono secondary">${escapeHtml(s.exchange)} · ${escapeHtml(s.currency)}</td>
                <td style="white-space:nowrap;">
                  <button class="btn btn-sm" data-univ-watch="${escapeHtml(s.ticker)}">5D Watch</button>
                  <button class="btn btn-sm btn-primary" data-univ-run="${escapeHtml(s.ticker)}" style="margin-left:4px;">Run Pipeline</button>
                </td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderNextDayTeam() {
  const nd = state.nextDay;
  if (!nd) return `<div class="card">No Next-Day Top 5 replay loaded yet. Click <strong>Re-Run 2Y Harness² Replay</strong>.</div>`;
  const s = nd.summary;
  const h2 = nd.harness2 || {};
  const days = nd.recent_days || [];
  const activeDay = days.find((d) => d.signal_date === state.selectedReplayDate) || days[0];
  const weights = nd.weights?.learned || {};

  return `
    <div class="page-header">
      <div>
        <div class="page-title">Next-Day Top 5 Movers Team (Harness² Self-Learning)</div>
        <div class="page-subtitle">Real 5-year training (${escapeHtml(nd.replay_period)} · ${nd.total_rows_trained ? `${nd.total_rows_trained.toLocaleString("en-IN")} rows · ` : ""}${nd.trading_days} days · ${nd.tickers_tested} stocks · ${nd.cost_bps} bps fee).</div>
      </div>
      <button class="btn btn-sm btn-primary" id="btn-rerun-nextday">↻ Re-Train 5Y (500 Stocks)</button>
    </div>

    <div class="callout amber">
      <span><strong>Honest Note:</strong> ${escapeHtml(nd.disclaimer)}</span>
      <span class="badge violet">Harness² Active</span>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Overall Win Rate (${s.total_picks.toLocaleString("en-IN")} Picks)</div>
        <div class="kpi-value ${s.win_rate_pct >= 52 ? "text-emerald" : "text-amber"}">${s.win_rate_pct}%</div>
        <div class="kpi-meta mono">Avg Net 1D: ${s.avg_net_1d_pct >= 0 ? "+" : ""}${s.avg_net_1d_pct}%</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">BUY / SELL Accuracy</div>
        <div class="kpi-value">${s.buy_win_rate_pct}% / ${s.sell_win_rate_pct}%</div>
        <div class="kpi-meta mono">Top 5 BUY + Top 5 SELL daily</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">2021–24 Train → 2025–26 Test</div>
        <div class="kpi-value">${s.first_half_win_pct}% → ${s.second_half_win_pct}%</div>
        <div class="kpi-meta">${nd.dataset_source ? "IITKGP HF 5-Year Dataset" : "Vs naive unguarded 46.1% 2nd half"}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Harness² Recursion Cycles</div>
        <div class="kpi-value text-emerald">${h2.edits_composed || 0} / ${h2.cycles_run || 0}</div>
        <div class="kpi-meta mono">Composed · ${h2.edits_rejected || 0} noisy edits rejected</div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card" style="border-top:3px solid var(--emerald);">
        <div class="card-header">
          <div>
            <div class="card-title">Tomorrow's Top 5 BUY Picks (Expected UP)</div>
            <div class="card-sub mono">Signal date: ${escapeHtml(nd.latest_signal_date)} · Using learned weights + live news</div>
          </div>
          <span class="badge emerald">5 BUY</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Ticker</th><th>Price</th><th>Est. Pts</th><th>Conf.</th><th>News</th></tr></thead>
            <tbody>
              ${(nd.tomorrow_picks?.buy || []).map((p) => `
                <tr>
                  <td><strong class="mono">${escapeHtml(p.ticker)}</strong><div class="card-sub" style="max-width:220px;white-space:normal;font-size:10.5px;">${escapeHtml(p.news_headline)}</div></td>
                  <td class="mono">${fmtMoney(p.price, "INR")}</td>
                  <td class="mono text-emerald">+${p.est_move_pts.toFixed(1)}<div class="card-sub">(+${p.est_move_pct}%)</div></td>
                  <td class="mono">${p.confidence_pct}%</td>
                  <td><span class="badge ${p.news_sentiment === "POSITIVE" ? "emerald" : p.news_sentiment === "NEGATIVE" ? "crimson" : "slate"}">${escapeHtml(p.news_sentiment)}</span></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card" style="border-top:3px solid var(--crimson);">
        <div class="card-header">
          <div>
            <div class="card-title">Tomorrow's Top 5 SELL / Avoid Picks (Expected DOWN)</div>
            <div class="card-sub mono">Signal date: ${escapeHtml(nd.latest_signal_date)} · Using learned weights + live news</div>
          </div>
          <span class="badge crimson">5 SELL</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Ticker</th><th>Price</th><th>Est. Pts</th><th>Conf.</th><th>News</th></tr></thead>
            <tbody>
              ${(nd.tomorrow_picks?.sell || []).map((p) => `
                <tr>
                  <td><strong class="mono">${escapeHtml(p.ticker)}</strong><div class="card-sub" style="max-width:220px;white-space:normal;font-size:10.5px;">${escapeHtml(p.news_headline)}</div></td>
                  <td class="mono">${fmtMoney(p.price, "INR")}</td>
                  <td class="mono text-crimson">${p.est_move_pts.toFixed(1)}<div class="card-sub">(${p.est_move_pct}%)</div></td>
                  <td class="mono">${p.confidence_pct}%</td>
                  <td><span class="badge ${p.news_sentiment === "POSITIVE" ? "emerald" : p.news_sentiment === "NEGATIVE" ? "crimson" : "slate"}">${escapeHtml(p.news_sentiment)}</span></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Harness² Learned Factor Weights</div>
            <div class="card-sub">Propose → Probe (25d rolling window) → Compose only improvements</div>
          </div>
          <span class="badge violet">Start 1.00</span>
        </div>
        ${Object.entries(weights).map(([fname, val]) => {
          const pct = Math.min(100, (Number(val) / 2.2) * 100);
          const up = Number(val) >= 1.05;
          const down = Number(val) <= 0.85;
          return `
            <div style="margin-bottom:10px;">
              <div style="display:flex;justify-content:space-between;font-size:12px;">
                <strong class="mono">${escapeHtml(fname)}</strong>
                <span class="mono ${up ? "text-emerald" : down ? "text-amber" : "secondary"}">${Number(val).toFixed(3)}x</span>
              </div>
              <div class="bar-track"><div class="bar-fill ${up ? "emerald" : down ? "amber" : ""}" style="width:${pct}%;"></div></div>
            </div>
          `;
        }).join("")}
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title">Post-Mortem Fault Diagnosis (Why Picks Missed)</div>
          <span class="badge amber">Auto-Detected</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Fault Type</th><th>Count</th><th>Share of Misses</th></tr></thead>
            <tbody>
              ${(nd.fault_breakdown || []).map((f) => `
                <tr>
                  <td class="mono"><strong>${escapeHtml(f.fault)}</strong></td>
                  <td class="mono">${f.count.toLocaleString("en-IN")}</td>
                  <td class="mono">${f.pct}%</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Harness² Experience Library (Propose → Probe → Compose Log)</div>
          <div class="card-sub">Every candidate rule tested on the rolling 25-day probe window before adopting. Source: <span class="mono">google-research/harness2</span> pattern.</div>
        </div>
      </div>
      <div class="table-wrap" style="max-height:240px;overflow:auto;">
        <table>
          <thead><tr><th>Date</th><th>Dominant Fault</th><th>Proposed Edit</th><th>Probe WR</th><th>Net Δ</th><th>Decision</th></tr></thead>
          <tbody>
            ${(h2.experience_library || []).slice(0, 15).map((e) => `
              <tr>
                <td class="mono secondary">${escapeHtml(e.date)}</td>
                <td class="mono">${escapeHtml(e.dominant_fault)}</td>
                <td>${escapeHtml(e.proposal)}</td>
                <td class="mono">${e.base_probe_wr}% → ${e.new_probe_wr}%</td>
                <td class="mono ${e.delta_net_pct > 0 ? "text-emerald" : "secondary"}">${e.delta_net_pct >= 0 ? "+" : ""}${e.delta_net_pct}%</td>
                <td><span class="badge ${e.status === "COMPOSED" ? "emerald" : "slate"}">${escapeHtml(e.status)}</span></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Day-by-Day Grading &amp; Fault Replay</div>
          <div class="card-sub">Pick any recent trading day to inspect all 10 picks, actual points moved (₹), and exact fault lesson.</div>
        </div>
        <select id="nd-date-select" class="ticker-select">
          ${days.map((d) => `<option value="${escapeHtml(d.signal_date)}" ${activeDay && d.signal_date === activeDay.signal_date ? "selected" : ""}>${escapeHtml(d.signal_date)} → ${escapeHtml(d.result_date)} (${d.hits}/${d.total} right)</option>`).join("")}
        </select>
      </div>
      ${activeDay ? `
        <div class="table-wrap">
          <table>
            <thead><tr><th>Ticker</th><th>Side</th><th>Entry</th><th>Next Close</th><th>Points (₹)</th><th>Actual %</th><th>Result</th><th>Fault / Lesson</th></tr></thead>
            <tbody>
              ${activeDay.picks.map((p) => `
                <tr>
                  <td class="mono"><strong>${escapeHtml(p.ticker)}</strong></td>
                  <td><span class="badge ${p.side === "BUY" ? "emerald" : "crimson"}">${escapeHtml(p.side)}</span></td>
                  <td class="mono">${p.entry.toFixed(1)}</td>
                  <td class="mono">${p.next_close.toFixed(1)}</td>
                  <td class="mono ${p.points >= 0 ? "text-emerald" : "text-crimson"}">${p.points >= 0 ? "+" : ""}${p.points.toFixed(2)}</td>
                  <td class="mono ${p.actual_pct >= 0 ? "text-emerald" : "text-crimson"}">${p.actual_pct >= 0 ? "+" : ""}${p.actual_pct}%</td>
                  <td><span class="badge ${p.hit ? "emerald" : "crimson"}">${p.hit ? "RIGHT ✓" : "WRONG ✕"}</span></td>
                  <td class="secondary" style="font-size:11.5px;"><strong>${escapeHtml(p.fault)}</strong> — ${escapeHtml(p.lesson)}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      ` : ""}
    </div>
  `;
}

function formatChatMd(raw) {
  let s = escapeHtml(raw);
  s = s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/`([^`]+)`/g, '<code class="mono" style="background:#f1f5f9;padding:1px 5px;border-radius:4px;font-size:11.5px;">$1</code>');
  s = s.replace(/\*(.+?)\*/g, "<em>$1</em>");
  s = s.replace(/\n/g, "<br/>");
  return s;
}

function renderWarRoom() {
  const wr = state.warRoom || { teams: [], messages: [], llm_status: {} };
  const teams = wr.teams || [];
  const msgs = wr.messages || [];
  const activeProf = teams.find((t) => t.id === state.selectedTeam) || teams[0];
  const quickPrompts = [
    "@all analyze RELIANCE",
    "@nextday tomorrow's top 5 picks",
    "@scout check TRENT 5-day tape",
    "@risk position size for SBIN",
    "@advisor SIP 10000 for 10 years at 12%",
    "@advisor explain STCG vs LTCG tax in India",
  ];

  return `
    <div class="page-header">
      <div>
        <div class="page-title">AI War Room — Talk to All Teams</div>
        <div class="page-subtitle">Call <strong>@all</strong> for a full roundtable or mention any team directly (<strong>@scout</strong>, <strong>@nextday</strong>, <strong>@research</strong>, <strong>@risk</strong>, <strong>@advisor</strong>) for stocks or any finance question.</div>
      </div>
      <div style="display:flex;gap:8px;align-items:center;">
        <span class="badge ${wr.llm_status?.configured ? "emerald" : "cobalt"}">${escapeHtml(wr.llm_status?.mode || "DATA_GROUNDED")}</span>
        <button class="btn btn-sm" id="btn-chat-clear">Clear Chat</button>
      </div>
    </div>

    <div class="card" style="padding:12px;">
      <div style="display:flex;flex-wrap:wrap;gap:8px;">
        ${teams.map((t) => `
          <button class="btn btn-sm ${state.selectedTeam === t.id ? "btn-primary" : ""}" data-chat-team="${escapeHtml(t.id)}" title="${escapeHtml(t.role)}">
            ${escapeHtml(t.handle)} · ${escapeHtml(t.name.split(" ")[0])}
          </button>
        `).join("")}
      </div>
      ${activeProf ? `<div class="card-sub" style="margin-top:8px;">Calling <strong>${escapeHtml(activeProf.name)}</strong> — ${escapeHtml(activeProf.role)}</div>` : ""}
    </div>

    <div class="card" style="display:flex;flex-direction:column;gap:12px;">
      <div id="warroom-messages" style="display:flex;flex-direction:column;gap:10px;max-height:460px;overflow-y:auto;padding-right:4px;">
        ${msgs.map((m) => {
          if (m.sender === "user") {
            return `
              <div style="align-self:flex-end;max-width:78%;background:var(--cobalt);color:#fff;padding:10px 14px;border-radius:12px 12px 2px 12px;box-shadow:var(--shadow-sm);">
                <div style="font-size:10px;opacity:0.85;margin-bottom:2px;font-weight:600;">You · ${escapeHtml(m.timestamp_ist || "")}</div>
                <div style="font-size:13px;">${formatChatMd(m.text)}</div>
              </div>
            `;
          }
          const bCol = m.color || "cobalt";
          return `
            <div style="align-self:flex-start;max-width:88%;background:var(--bg-elevated);border:1px solid var(--border);border-left:3.5px solid var(--${bCol});padding:11px 14px;border-radius:4px 12px 12px 12px;">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:4px;flex-wrap:wrap;">
                <div style="display:flex;align-items:center;gap:6px;">
                  <strong style="font-size:12.5px;">${escapeHtml(m.speaker)}</strong>
                  <span class="badge ${escapeHtml(bCol)}">${escapeHtml(m.badge || "AI")}</span>
                  ${m.ticker_context ? `<span class="badge slate mono">${escapeHtml(m.ticker_context)}</span>` : ""}
                </div>
                <div style="display:flex;align-items:center;gap:6px;">
                  <span class="card-sub mono" style="font-size:10.5px;">${escapeHtml(m.timestamp_ist || "")}</span>
                  <button class="btn btn-sm" style="padding:2px 7px;font-size:10.5px;" data-speak-text="${escapeHtml(m.text)}" title="Read aloud">🔊</button>
                </div>
              </div>
              <div style="font-size:13px;color:var(--text-primary);line-height:1.5;">${formatChatMd(m.text)}</div>
            </div>
          `;
        }).join("")}
      </div>

      <div style="display:flex;flex-wrap:wrap;gap:6px;">
        ${quickPrompts.map((p) => `<button class="btn btn-sm" style="font-size:11px;font-weight:500;" data-quick-prompt="${escapeHtml(p)}">${escapeHtml(p)}</button>`).join("")}
      </div>

      <div style="display:flex;gap:8px;align-items:center;">
        <button class="btn" id="btn-voice-mic" title="Talk to the teams using your microphone">🎤 Speak</button>
        <input id="warroom-input" class="input" style="flex:1;padding:10px 12px;font-size:13px;" placeholder="Ask anything about stocks, SIP, taxes, P/E, or type @scout RELIANCE..." ${state.chatSending ? "disabled" : ""} />
        <button class="btn btn-primary" id="btn-chat-send" ${state.chatSending ? "disabled" : ""}>${state.chatSending ? "Thinking..." : "Send →"}</button>
      </div>
      ${wr.llm_status?.configured ? "" : `<div class="card-sub">Works immediately with live NSE data, 551k-row Harness² model &amp; built-in finance knowledge. Set <code class="mono">GEMINI_API_KEY</code> anytime for free-form Gemini 2.5 Flash conversations!</div>`}
    </div>

    <div class="card" style="border-left:3.5px solid ${state.phoneStatus?.ready ? "var(--emerald)" : "var(--amber)"};">
      <div class="card-header" style="margin-bottom:6px;">
        <div>
          <div class="card-title">📞 Real Phone Call Bridge (Two-Way +91 India via Twilio)</div>
          <div class="card-sub mono">Your number: ${escapeHtml(state.phoneStatus?.to_number_masked || "Not set")} · From: ${escapeHtml(state.phoneStatus?.from_number_masked || "Not set")} · Webhook: /api/voice/incoming</div>
        </div>
        <div style="display:flex;gap:8px;align-items:center;">
          <span class="badge ${state.phoneStatus?.ready ? "emerald" : "amber"}">${state.phoneStatus?.ready ? "READY" : "NEEDS SETUP"}</span>
          <button class="btn btn-sm btn-emerald" id="btn-call-me" ${state.phoneStatus?.ready ? "" : "disabled"}>📞 Call Me Now</button>
        </div>
      </div>
      <div class="card-sub">${escapeHtml(state.phoneStatus?.note || "")}</div>
    </div>
  `;
}

function renderVoiceStudio() {
  const vs = state.voiceStudio;
  if (!vs) return `<div class="card">Loading Voice AI Studio...</div>`;
  const cfg = vs.config;
  const logs = vs.call_logs || [];
  const tabs = [
    ["agent", "1. Agent"],
    ["intelligence", "2. Intelligence"],
    ["languages", "3. Languages"],
    ["engine", "4. Engine"],
    ["calling", "5. Calling"],
    ["tools", "6. Tools"],
    ["extractions", "7. Extractions"],
  ];

  const avgThink = state.vsLatencies.length
    ? Math.round(state.vsLatencies.reduce((a, b) => a + b, 0) / state.vsLatencies.length)
    : 0;
  let tabContent = `<div class="card-sub">Select a tab above to configure your voice agent.</div>`;
  if (state.vsTab === "agent") {
    tabContent = `<div class="grid-2"><div><label class="card-sub">Agent Name</label><input id="vs-agent-name" class="input" value="${escapeHtml(cfg.agent.name)}" style="margin:4px 0 10px;" /><label class="card-sub">Default AI Team</label><select id="vs-agent-team" class="ticker-select" style="width:100%;margin-top:4px;">${["all", "scout", "nextday", "research", "risk", "advisor"].map((t) => `<option value="${t}" ${cfg.agent.default_team === t ? "selected" : ""}>@${t}</option>`).join("")}</select></div><div><label class="card-sub">Call Greeting</label><textarea id="vs-agent-greeting" class="textarea" style="margin-top:4px;min-height:84px;">${escapeHtml(cfg.agent.greeting)}</textarea></div></div><div style="margin-top:10px;"><label class="card-sub">System Prompt</label><textarea id="vs-agent-prompt" class="textarea" style="margin-top:4px;min-height:76px;">${escapeHtml(cfg.agent.system_prompt)}</textarea></div>`;
  } else if (state.vsTab === "languages") {
    tabContent = `<div class="grid-3"><div><label class="card-sub">Speech Language</label><select id="vs-lang-code" class="ticker-select" style="width:100%;margin-top:4px;">${[["kn-IN", "ಕನ್ನಡ — Kannada (India)"], ["en-IN", "English (India)"], ["hi-IN", "हिन्दी — Hindi (India)"], ["en-US", "English (US)"]].map(([c, l]) => `<option value="${c}" ${cfg.languages.language === c ? "selected" : ""}>${l} (${c})</option>`).join("")}</select></div><div><label class="card-sub">Rate</label><input id="vs-lang-rate" class="input mono" type="number" step="0.05" min="0.7" max="1.6" value="${cfg.languages.rate}" style="margin-top:4px;" /></div><div><label class="card-sub">Pitch</label><input id="vs-lang-pitch" class="input mono" type="number" step="0.05" min="0.6" max="1.5" value="${cfg.languages.pitch}" style="margin-top:4px;" /></div></div>`;
  } else if (state.vsTab === "engine") {
    tabContent = `<div class="grid-2"><label class="checkbox-row"><input type="checkbox" id="vs-eng-autolisten" ${cfg.engine.auto_listen ? "checked" : ""} /> <span>Auto-Listen Loop</span></label><label class="checkbox-row"><input type="checkbox" id="vs-eng-bargein" ${cfg.engine.barge_in_interrupt ? "checked" : ""} /> <span>Barge-in / Interrupt</span></label><div><label class="card-sub">Silence Timeout (ms)</label><input id="vs-eng-silence" class="input mono" type="number" value="${cfg.engine.silence_timeout_ms}" /></div><div><label class="card-sub">Target Latency (ms)</label><input id="vs-eng-target" class="input mono" type="number" value="${cfg.engine.target_latency_ms}" /></div></div>`;
  } else if (state.vsTab === "intelligence") {
    tabContent = `<div class="grid-3"><div><label class="card-sub">Provider</label><input class="input mono" value="${escapeHtml(cfg.intelligence.provider)} (${escapeHtml(vs.llm_status?.mode || "FALLBACK")})" disabled /></div><div><label class="card-sub">Model</label><select id="vs-intel-model" class="ticker-select" style="width:100%;">${["gemini-2.5-flash", "gemini-2.5-pro"].map((m) => `<option value="${m}" ${cfg.intelligence.model === m ? "selected" : ""}>${m}</option>`).join("")}</select></div><div><label class="card-sub">Temperature</label><input id="vs-intel-temp" class="input mono" type="number" step="0.05" value="${cfg.intelligence.temperature}" /></div></div>`;
  } else if (state.vsTab === "calling") {
    tabContent = `<div class="card-sub">Personal Browser WebCall: <strong>FREE ₹0</strong> · PSTN Bridge: ${escapeHtml(vs.phone_status?.to_number_masked || "Not set")} (${escapeHtml(vs.phone_status?.note || "")})</div>`;
  } else if (state.vsTab === "tools") {
    tabContent = `<div class="grid-2">${[["scout_5d", "5-Day AI Scout"], ["next_day_top5", "Next-Day Top 5 (H²)"], ["live_news", "Live Google News"], ["risk_calculator", "1% Risk Sizing"], ["sip_calculator", "SIP Math"]].map(([k, l]) => `<label class="checkbox-row"><input type="checkbox" data-vs-tool="${k}" ${cfg.tools[k] ? "checked" : ""} /> <span>${l}</span></label>`).join("")}</div>`;
  } else if (state.vsTab === "extractions") {
    tabContent = `<div class="grid-3" style="margin-bottom:8px;"><label class="checkbox-row"><input type="checkbox" id="vs-ext-intent" ${cfg.extractions.extract_intent ? "checked" : ""} /> <span>Intent</span></label><label class="checkbox-row"><input type="checkbox" id="vs-ext-sent" ${cfg.extractions.extract_sentiment ? "checked" : ""} /> <span>Sentiment</span></label><label class="checkbox-row"><input type="checkbox" id="vs-ext-tick" ${cfg.extractions.extract_tickers ? "checked" : ""} /> <span>Tickers</span></label></div><input id="vs-ext-webhook" class="input mono" placeholder="Optional webhook URL" value="${escapeHtml(cfg.extractions.webhook_url || "")}" />`;
  }

  const orbClass = state.vsStage === "LISTEN" ? "listen" : state.vsStage === "THINK" ? "think" : state.vsStage === "SPEAK" ? "speak" : "";
  const orbIcon = state.vsStage === "LISTEN" ? "🎙️" : state.vsStage === "THINK" ? "🧠" : state.vsStage === "SPEAK" ? "🔊" : "✨";
  const stageText = state.vsStage === "LISTEN"
    ? "Listening... speak now"
    : state.vsStage === "THINK"
    ? "Thinking with live NSE data..."
    : state.vsStage === "SPEAK"
    ? "Speaking reply..."
    : "Tap Start Voice Call or ask anything below";

  const quickVoiceChips = [
    "ನಾಳೆಯ ಟಾಪ್ 5 ಪಿಕ್ಸ್",
    "RELIANCE ಚೆಕ್ ಮಾಡಿ",
    "SBIN ರಿಸ್ಕ್ ಸೈಜ್",
    "SIP 10000 for 10 years at 12%",
  ];

  return `
    <div class="page-header">
      <div>
        <div class="page-title">Voice AI Studio — ${escapeHtml(cfg.agent.name)}</div>
        <div class="page-subtitle">Conversational Gemini / ChatGPT-style voice assistant (<strong>${escapeHtml(cfg.languages.language)}</strong>) · ₹0 personal WebCall.</div>
      </div>
      <span class="badge emerald">CONVERSATIONAL · FREE</span>
    </div>

    <div class="card">
      <div class="voice-orb-wrap">
        <div class="voice-orb ${orbClass}">${orbIcon}</div>
        <div style="font-weight:700;font-size:15px;">${stageText}</div>
        <div class="card-sub mono" style="margin-top:3px;">${escapeHtml(cfg.languages.language)} · Avg Think: <strong>${avgThink} ms</strong></div>
        <div style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap;justify-content:center;">
          ${state.vsInCall ? `
            <button class="btn btn-sm" id="btn-vs-interrupt">✋ Interrupt</button>
            <button class="btn btn-sm btn-danger-ghost" id="btn-vs-end">■ End Call</button>
          ` : `
            <button class="btn btn-emerald" id="btn-vs-start">📞 Start Voice Call</button>
          `}
        </div>
      </div>

      <div id="vs-transcript" class="chat-stream">
        ${state.vsTurns.length === 0 ? `
          <div class="bubble-ai">
            <strong>${escapeHtml(cfg.agent.name)}</strong>
            <div style="margin-top:3px;">${escapeHtml(cfg.agent.greeting)}</div>
          </div>
        ` : state.vsTurns.map((t) => {
          if (t.speaker === "user") {
            return `<div class="bubble-user"><div>${escapeHtml(t.text)}</div><div style="font-size:10px;opacity:0.8;margin-top:3px;">${escapeHtml(t.time || "")}</div></div>`;
          }
          return `
            <div class="bubble-ai">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:3px;">
                <strong style="font-size:12px;color:var(--cobalt);">${escapeHtml(cfg.agent.name)}</strong>
                <span class="card-sub mono" style="font-size:10.5px;">${escapeHtml(t.time || "")}${t.think_ms ? ` · ${t.think_ms}ms` : ""}</span>
              </div>
              <div>${escapeHtml(t.text)}</div>
            </div>
          `;
        }).join("")}
      </div>

      <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px;">
        ${quickVoiceChips.map((q) => `<button class="btn btn-sm" style="font-size:11.5px;font-weight:500;" data-vs-chip="${escapeHtml(q)}">${escapeHtml(q)}</button>`).join("")}
      </div>

      <div style="display:flex;gap:8px;">
        <input id="vs-test-input" class="input" placeholder="Type or speak in Kannada / English..." />
        <button class="btn btn-primary" id="btn-vs-send-turn">Send</button>
      </div>
    </div>

    <details class="advanced">
      <summary>⚙️ Agent Configuration (7 Tabs)</summary>
      <div class="card" style="margin-top:12px;">
        <div class="card-header" style="margin-bottom:6px;">
          <div class="card-title">Agent Configuration (7 Tabs)</div>
          <button class="btn btn-primary btn-sm" id="btn-vs-save">Save Config</button>
        </div>
        <div class="tabs" style="overflow-x:auto;">
          ${tabs.map(([id, label]) => `<button class="tab-btn ${state.vsTab === id ? "active" : ""}" data-vs-tab="${id}">${label}</button>`).join("")}
        </div>
        <div>${tabContent}</div>
      </div>
    </details>
  `;
}

function renderEmailReports() {
  const rep = state.emailReport?.report;
  const md = state.emailReport?.markdown || "";
  const gmailUrl = rep
    ? `https://mail.google.com/mail/?view=cm&fs=1&to=${encodeURIComponent(state.emailRecipient)}&su=${encodeURIComponent("Aegis Quant Next-Day Top 5 Report (" + rep.generated_at_ist + ")")}&body=${encodeURIComponent(md.slice(0, 1800))}`
    : "#";

  return `
    <div class="page-header">
      <div>
        <div class="page-title">Daily Top 5 Email Reports</div>
        <div class="page-subtitle">Mon–Fri 8:00 AM &amp; 8:00 PM IST schedule (skips Saturday &amp; Sunday) · Top 5 BUY/SELL + post-close Indian market news.</div>
      </div>
      <span class="badge emerald">AUTOMATION ACTIVE (MON–FRI)</span>
    </div>

    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Send or Preview Report Now</div>
          <div class="card-sub">Generates live NSE quotes, 5Y Harness² picks, and major post-close news headlines.</div>
        </div>
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;">
        <input id="email-recipient" class="input mono" style="flex:1;min-width:220px;" value="${escapeHtml(state.emailRecipient)}" placeholder="Recipient email..." />
        <button class="btn btn-primary" id="btn-gen-email" ${state.emailLoading ? "disabled" : ""}>${state.emailLoading ? "Generating..." : "📧 Generate & Send Report"}</button>
        ${rep ? `<a class="btn btn-emerald" href="${gmailUrl}" target="_blank" rel="noopener noreferrer">✉️ Open in Gmail</a>` : ""}
      </div>
      ${rep ? `
        <div class="callout emerald" style="margin-top:12px;">
          <span><strong>Generated:</strong> ${escapeHtml(rep.generated_at_ist)} · ${rep.buy_count} BUY + ${rep.sell_count} SELL + ${rep.macro_news_count} news items · Status: <span class="mono">${escapeHtml(rep.email_status)}</span></span>
        </div>
      ` : ""}
    </div>

    ${md ? `
      <div class="card">
        <div class="card-header">
          <div class="card-title">Report Preview</div>
          <span class="badge cobalt mono">${escapeHtml(rep?.signal_date || "")}</span>
        </div>
        <div class="json-box" style="white-space:pre-wrap;font-family:var(--font-ui);font-size:13px;line-height:1.55;max-height:460px;">${escapeHtml(md)}</div>
      </div>
    ` : ""}
  `;
}

function render() {
  updateChrome();
  const root = document.getElementById("view-root");
  const run = getSelectedRun();
  if (!state.config) {
    root.innerHTML = `<div class="card">Loading configuration...</div>`;
    return;
  }
  if (!run && !["backtest", "scout", "scout_bt", "universe", "nextday", "warroom", "voicestudio", "email"].includes(state.view)) {
    root.innerHTML = `<div class="card">No runs yet. Click <strong>Run Real-Data Workflow</strong> above.</div>`;
    return;
  }

  if (state.view === "command") root.innerHTML = renderCommandCenter(run);
  else if (state.view === "warroom") root.innerHTML = renderWarRoom();
  else if (state.view === "voicestudio") root.innerHTML = renderVoiceStudio();
  else if (state.view === "email") root.innerHTML = renderEmailReports();
  else if (state.view === "scout") root.innerHTML = renderScoutTeam();
  else if (state.view === "nextday") root.innerHTML = renderNextDayTeam();
  else if (state.view === "universe") root.innerHTML = renderUniverseDirectory();
  else if (state.view === "scout_bt") root.innerHTML = renderScoutBacktestLab();
  else if (state.view === "research") root.innerHTML = renderResearchStudio(run);
  else if (state.view === "risk") root.innerHTML = renderRiskDesk(run);
  else if (state.view === "gate") root.innerHTML = renderHumanGate(run);
  else if (state.view === "books") root.innerHTML = renderBooksRecon(run);
  else if (state.view === "backtest") root.innerHTML = renderBacktestLab();

  bindViewEvents();
}

function bindViewEvents() {
  document.querySelectorAll("[data-goto]").forEach((el) => {
    el.addEventListener("click", () => { state.view = el.dataset.goto; render(); });
  });
  document.querySelectorAll("[data-select-run]").forEach((el) => {
    el.addEventListener("click", () => {
      state.selectedRunId = el.dataset.selectRun;
      state.attestChecked = false;
      state.overrideQty = null;
      state.decisionNotes = "";
      render();
    });
  });
  document.querySelectorAll("[data-gate-tab]").forEach((el) => {
    el.addEventListener("click", () => { state.gateTab = el.dataset.gateTab; render(); });
  });
  document.querySelectorAll("[data-gate-filter]").forEach((el) => {
    el.addEventListener("click", () => { state.gateFilter = el.dataset.gateFilter; render(); });
  });
  document.querySelectorAll("[data-recon-filter]").forEach((el) => {
    el.addEventListener("click", () => { state.reconFilter = el.dataset.reconFilter; render(); });
  });
  document.querySelectorAll("[data-bt-split]").forEach((el) => {
    el.addEventListener("click", () => { state.backtestSplit = el.dataset.btSplit; render(); });
  });
  document.querySelectorAll("[data-select-scout]").forEach((el) => {
    el.addEventListener("click", () => { state.selectedScoutTicker = el.dataset.selectScout; render(); });
  });

  const emailInp = document.getElementById("email-recipient");
  if (emailInp) emailInp.addEventListener("input", () => { state.emailRecipient = emailInp.value; });
  const genEmailBtn = document.getElementById("btn-gen-email");
  if (genEmailBtn) {
    genEmailBtn.addEventListener("click", async () => {
      try {
        state.emailLoading = true;
        render();
        const data = await apiPost("/api/email/report", { recipient: state.emailRecipient });
        state.emailReport = data;
        showToast("Daily Top 5 report generated!");
      } catch (err) {
        showToast(err.message, true);
      } finally {
        state.emailLoading = false;
        render();
      }
    });
  }

  const vsBox = document.getElementById("vs-transcript");
  if (vsBox) vsBox.scrollTop = vsBox.scrollHeight;

  document.querySelectorAll("[data-vs-tab]").forEach((btn) => {
    btn.addEventListener("click", () => { state.vsTab = btn.dataset.vsTab; render(); });
  });

  const vsSave = document.getElementById("btn-vs-save");
  if (vsSave) {
    vsSave.addEventListener("click", async () => {
      const cfg = state.voiceStudio.config;
      const patch = {};
      if (state.vsTab === "agent") {
        patch.agent = {
          ...cfg.agent,
          name: document.getElementById("vs-agent-name").value,
          default_team: document.getElementById("vs-agent-team").value,
          greeting: document.getElementById("vs-agent-greeting").value,
          system_prompt: document.getElementById("vs-agent-prompt").value,
        };
      } else if (state.vsTab === "intelligence") {
        patch.intelligence = {
          ...cfg.intelligence,
          model: document.getElementById("vs-intel-model").value,
          temperature: Number(document.getElementById("vs-intel-temp").value),
        };
      } else if (state.vsTab === "languages") {
        patch.languages = {
          ...cfg.languages,
          language: document.getElementById("vs-lang-code").value,
          rate: Number(document.getElementById("vs-lang-rate").value),
          pitch: Number(document.getElementById("vs-lang-pitch").value),
        };
      } else if (state.vsTab === "engine") {
        patch.engine = {
          ...cfg.engine,
          auto_listen: document.getElementById("vs-eng-autolisten").checked,
          barge_in_interrupt: document.getElementById("vs-eng-bargein").checked,
          silence_timeout_ms: Number(document.getElementById("vs-eng-silence").value),
          target_latency_ms: Number(document.getElementById("vs-eng-target").value),
        };
      } else if (state.vsTab === "tools") {
        const nextTools = { ...cfg.tools };
        document.querySelectorAll("[data-vs-tool]").forEach((cb) => { nextTools[cb.dataset.vsTool] = cb.checked; });
        patch.tools = nextTools;
      } else if (state.vsTab === "extractions") {
        patch.extractions = {
          ...cfg.extractions,
          extract_intent: document.getElementById("vs-ext-intent").checked,
          extract_sentiment: document.getElementById("vs-ext-sent").checked,
          extract_tickers: document.getElementById("vs-ext-tick").checked,
          webhook_url: document.getElementById("vs-ext-webhook").value,
        };
      }
      try {
        const res = await apiPost("/api/voice-studio/config", { config: patch });
        state.voiceStudio.config = res.config;
        showToast("Voice agent configuration saved!");
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }

  const vsStart = document.getElementById("btn-vs-start");
  if (vsStart) vsStart.addEventListener("click", startVoiceCall);

  const vsEnd = document.getElementById("btn-vs-end");
  if (vsEnd) vsEnd.addEventListener("click", endVoiceCall);

  const vsInterrupt = document.getElementById("btn-vs-interrupt");
  if (vsInterrupt) {
    vsInterrupt.addEventListener("click", () => {
      if ("speechSynthesis" in window) window.speechSynthesis.cancel();
      if (state.vsInCall) {
        state.vsStage = "LISTEN";
        listenVoiceTurn();
        render();
      }
    });
  }

  document.querySelectorAll("[data-vs-chip]").forEach((btn) => {
    btn.addEventListener("click", () => runVoiceTurn(btn.dataset.vsChip));
  });

  const vsSend = document.getElementById("btn-vs-send-turn");
  const vsInp = document.getElementById("vs-test-input");
  if (vsSend && vsInp) {
    vsSend.addEventListener("click", () => runVoiceTurn(vsInp.value));
    vsInp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); runVoiceTurn(vsInp.value); }
    });
  }

  const msgBox = document.getElementById("warroom-messages");
  if (msgBox) msgBox.scrollTop = msgBox.scrollHeight;

  document.querySelectorAll("[data-chat-team]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedTeam = btn.dataset.chatTeam;
      render();
    });
  });

  document.querySelectorAll("[data-quick-prompt]").forEach((btn) => {
    btn.addEventListener("click", () => {
      sendChat(btn.dataset.quickPrompt);
    });
  });

  document.querySelectorAll("[data-speak-text]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (!("speechSynthesis" in window)) return showToast("Speech playback not supported in this browser.", true);
      window.speechSynthesis.cancel();
      const plain = btn.dataset.speakText.replace(/[*_`]/g, "");
      const utter = new SpeechSynthesisUtterance(plain);
      const lang = state.voiceStudio?.config?.languages?.language || "kn-IN";
      utter.lang = lang;
      const voices = window.speechSynthesis.getVoices ? window.speechSynthesis.getVoices() : [];
      const match = voices.find((v) => v.lang && v.lang.toLowerCase().startsWith(lang.split("-")[0].toLowerCase()));
      if (match) utter.voice = match;
      utter.rate = 1.0;
      window.speechSynthesis.speak(utter);
    });
  });

  const micBtn = document.getElementById("btn-voice-mic");
  if (micBtn) {
    micBtn.addEventListener("click", () => {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) return showToast("Voice mic requires Chrome/Edge speech support.", true);
      const rec = new SR();
      rec.lang = state.voiceStudio?.config?.languages?.language || "kn-IN";
      micBtn.textContent = "🔴 Listening...";
      rec.onresult = (e) => {
        const transcript = e.results[0][0].transcript;
        const inp = document.getElementById("warroom-input");
        if (inp) inp.value = transcript;
        micBtn.textContent = "🎤 Speak";
        sendChat(transcript);
      };
      rec.onerror = () => { micBtn.textContent = "🎤 Speak"; showToast("Could not hear audio — try again.", true); };
      rec.onend = () => { micBtn.textContent = "🎤 Speak"; };
      rec.start();
    });
  }

  const chatInput = document.getElementById("warroom-input");
  const chatSend = document.getElementById("btn-chat-send");
  if (chatSend && chatInput) {
    chatSend.addEventListener("click", () => sendChat(chatInput.value));
    chatInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendChat(chatInput.value);
      }
    });
  }

  const callMeBtn = document.getElementById("btn-call-me");
  if (callMeBtn) {
    callMeBtn.addEventListener("click", async () => {
      try {
        callMeBtn.disabled = true;
        callMeBtn.textContent = "Calling...";
        const res = await apiPost("/api/voice/call", {});
        showToast(`Calling ${res.to_masked} (SID: ${res.call_sid})!`);
      } catch (err) {
        showToast(err.message, true);
      } finally {
        callMeBtn.disabled = false;
        callMeBtn.textContent = "📞 Call Me Now";
      }
    });
  }

  const chatClear = document.getElementById("btn-chat-clear");
  if (chatClear) {
    chatClear.addEventListener("click", async () => {
      try {
        const d = await apiPost("/api/chat/clear", {});
        state.warRoom = d;
        showToast("War Room chat cleared.");
        render();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }

  const ndDate = document.getElementById("nd-date-select");
  if (ndDate) ndDate.addEventListener("change", () => { state.selectedReplayDate = ndDate.value; render(); });

  const ndRerun = document.getElementById("btn-rerun-nextday");
  if (ndRerun) {
    ndRerun.addEventListener("click", async () => {
      try {
        ndRerun.disabled = true;
        ndRerun.textContent = "Running 2Y Replay...";
        const data = await apiPost("/api/next-day/run", { cost_bps: 10 });
        state.nextDay = data.next_day;
        showToast(`2Y Harness² replay complete (${data.next_day.trading_days} days tested).`);
        render();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }

  const scopeSel = document.getElementById("scout-scope-select");
  if (scopeSel) scopeSel.addEventListener("change", () => { state.scoutScope = scopeSel.value; });

  const scoutScanBtn = document.getElementById("btn-scout-scan");
  if (scoutScanBtn) {
    scoutScanBtn.addEventListener("click", async () => {
      try {
        scoutScanBtn.disabled = true;
        const label = state.scoutScope === "all" ? "Scanning 500 NSE..." : `Scanning (${state.scoutScope})...`;
        scoutScanBtn.textContent = label;
        const data = await apiPost("/api/scout/scan", { scope: state.scoutScope });
        state.scout = data.scout;
        state.selectedScoutTicker = data.scout.top_pick?.ticker || null;
        showToast(`Scanned ${data.scout.leaderboard.length} NSE stocks! Top pick: ${state.selectedScoutTicker}.`);
        render();
      } catch (err) {
        showToast(err.message, true);
        scoutScanBtn.disabled = false;
        scoutScanBtn.textContent = "↻ Scan Universe";
      }
    });
  }

  const uSearch = document.getElementById("univ-search");
  if (uSearch) {
    uSearch.addEventListener("input", () => {
      state.universeQuery = uSearch.value;
      const pos = uSearch.selectionStart;
      render();
      const next = document.getElementById("univ-search");
      if (next) { next.focus(); next.setSelectionRange(pos, pos); }
    });
  }
  const uSector = document.getElementById("univ-sector");
  if (uSector) {
    uSector.addEventListener("change", () => { state.universeSector = uSector.value; render(); });
  }
  const scanSecBtn = document.getElementById("btn-scan-sector");
  if (scanSecBtn) {
    scanSecBtn.addEventListener("click", async () => {
      try {
        scanSecBtn.disabled = true;
        scanSecBtn.textContent = "Scanning Sector...";
        const data = await apiPost("/api/scout/scan", { sector: state.universeSector });
        state.scout = data.scout;
        state.selectedScoutTicker = data.scout.top_pick?.ticker || null;
        state.view = "scout";
        showToast(`Scanned ${data.scout.leaderboard.length} stocks in ${state.universeSector}!`);
        render();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }
  document.querySelectorAll("[data-univ-watch]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const ticker = btn.dataset.univWatch;
      try {
        btn.disabled = true;
        btn.textContent = "...";
        const data = await apiPost("/api/scout/watch", { ticker });
        state.scout = data.scout;
        state.selectedScoutTicker = ticker;
        state.view = "scout";
        showToast(`5-day team analyzed ${ticker}.`);
        render();
      } catch (err) {
        showToast(err.message, true);
        btn.disabled = false;
        btn.textContent = "5D Watch";
      }
    });
  });
  document.querySelectorAll("[data-univ-run]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const ticker = btn.dataset.univRun;
      try {
        btn.disabled = true;
        btn.textContent = "...";
        const data = await apiPost("/api/runs", { ticker, auto_approve_paper: false, settle_t1: false });
        state.runs.unshift(data.run);
        state.selectedRunId = data.run.run_id;
        state.view = "command";
        showToast(`Created live orchestrator run for ${ticker}.`);
        render();
      } catch (err) {
        showToast(err.message, true);
        btn.disabled = false;
        btn.textContent = "Run Pipeline";
      }
    });
  });

  const scoutWatchBtn = document.getElementById("btn-scout-watch");
  if (scoutWatchBtn) {
    scoutWatchBtn.addEventListener("click", async () => {
      const inp = document.getElementById("scout-custom-ticker");
      const ticker = (inp?.value || "").trim().toUpperCase();
      if (!ticker) return showToast("Enter an NSE ticker (e.g. TATAMOTORS.NS)", true);
      try {
        scoutWatchBtn.disabled = true;
        scoutWatchBtn.textContent = "Watching...";
        const data = await apiPost("/api/scout/watch", { ticker });
        state.scout = data.scout;
        state.selectedScoutTicker = ticker;
        showToast(`5-day team analyzed ${ticker}.`);
        render();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }

  const handoffBtn = document.getElementById("btn-scout-handoff");
  if (handoffBtn) {
    handoffBtn.addEventListener("click", async () => {
      const ticker = handoffBtn.dataset.handoffTicker;
      try {
        handoffBtn.disabled = true;
        handoffBtn.textContent = "Sending...";
        const data = await apiPost("/api/runs", { ticker, auto_approve_paper: false, settle_t1: false });
        state.runs.unshift(data.run);
        state.selectedRunId = data.run.run_id;
        state.view = "gate";
        showToast(`Sent ${ticker} to Orchestrator & Human Fiduciary Gate.`);
        render();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }

  const newsBtn = document.getElementById("btn-fetch-news");
  if (newsBtn) {
    newsBtn.addEventListener("click", async () => {
      const scout = state.scout;
      const active = scout?.leaderboard?.find((r) => r.ticker === state.selectedScoutTicker) || scout?.top_pick;
      if (!active) return;
      try {
        state.newsLoading = true;
        newsBtn.disabled = true;
        newsBtn.textContent = "Loading...";
        const data = await apiGet(`/api/scout/news?ticker=${encodeURIComponent(active.ticker)}`);
        state.newsCache[active.ticker] = data;
        state.newsLoading = false;
        showToast(`Loaded ${(data.news?.articles || []).length} live headlines for ${active.ticker}.`);
        render();
      } catch (err) {
        state.newsLoading = false;
        showToast(err.message, true);
      }
    });
  }

  const postMarketBtn = document.getElementById("btn-run-postmarket");
  if (postMarketBtn) {
    postMarketBtn.addEventListener("click", async () => {
      try {
        postMarketBtn.disabled = true;
        postMarketBtn.textContent = "Refreshing...";
        const data = await apiPost("/api/scheduler/run", {});
        state.scout = data.scout;
        state.scheduler = data.scheduler;
        showToast(`Post-market refresh done — ${(data.scheduler?.alerts || []).length} alert(s) logged.`);
        render();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }

  const runScoutBtBtn = document.getElementById("btn-run-scout-bt");
  if (runScoutBtBtn) {
    runScoutBtBtn.addEventListener("click", async () => {
      try {
        runScoutBtBtn.disabled = true;
        runScoutBtBtn.textContent = "Testing...";
        const data = await apiPost("/api/scout/backtest", { round_trip_cost_bps: 10 });
        state.scoutBacktest = data.scout_backtest;
        showToast(`Hit-rate test complete: ${data.scout_backtest.overall.signals} real 5-day signals checked.`);
        render();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }

  const retrainBtn = document.getElementById("btn-retrain");
  if (retrainBtn) {
    retrainBtn.addEventListener("click", async () => {
      try {
        retrainBtn.disabled = true;
        retrainBtn.textContent = "Training...";
        const data = await apiPost("/api/train", {});
        state.config.backtest = data.backtest;
        showToast("Re-trained on NIFTY 50 CSVs (2024–2025 → tested on 2025–2026).");
        render();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }

  const attest = document.getElementById("gate-attest");
  if (attest) {
    attest.addEventListener("change", () => {
      state.attestChecked = attest.checked;
      const btn = document.getElementById("btn-gate-approve");
      if (btn) btn.disabled = !state.attestChecked;
    });
  }
  const qtyInput = document.getElementById("gate-qty-input");
  if (qtyInput) qtyInput.addEventListener("input", () => { state.overrideQty = Number(qtyInput.value); });
  const notesInput = document.getElementById("gate-notes");
  if (notesInput) notesInput.addEventListener("input", () => { state.decisionNotes = notesInput.value; });
  const approveBtn = document.getElementById("btn-gate-approve");
  if (approveBtn) approveBtn.addEventListener("click", () => submitGateDecision("APPROVE"));
  const rejectBtn = document.getElementById("btn-gate-reject");
  if (rejectBtn) rejectBtn.addEventListener("click", () => submitGateDecision("REJECT"));
  const settleBtn = document.getElementById("btn-recon-settle");
  if (settleBtn) settleBtn.addEventListener("click", () => runReconcile(true));
  const unsettleBtn = document.getElementById("btn-recon-unsettled");
  if (unsettleBtn) unsettleBtn.addEventListener("click", () => runReconcile(false));
}

if ("speechSynthesis" in window) {
  window.speechSynthesis.getVoices();
  window.speechSynthesis.onvoiceschanged = () => window.speechSynthesis.getVoices();
}

function pickMaleVoice(voices, lang) {
  const maleHints = ["male", "rishi", "prabhat", "ravi", "hemant", "gagan", "daniel", "david", "alex", "mark", "guy", "george", "ryan", "james"];
  const femaleHints = ["female", "sapna", "heera", "veena", "zira", "susan", "hazel", "samantha", "karen", "fiona", "lekha", "aditi", "raveena", "aria", "jenny"];
  const isMale = (v) => maleHints.some((h) => v.name.toLowerCase().includes(h));
  const isFemale = (v) => femaleHints.some((h) => v.name.toLowerCase().includes(h));

  const prefix = (lang || "kn-IN").split("-")[0].toLowerCase();
  const byLang = voices.filter((v) => v.lang && v.lang.toLowerCase().startsWith(prefix));
  const byEnIn = voices.filter((v) => v.lang && v.lang.toLowerCase().startsWith("en-in"));
  const byEn = voices.filter((v) => v.lang && v.lang.toLowerCase().startsWith("en"));

  for (const pool of [byLang, byEnIn, byEn, voices]) {
    const m = pool.find(isMale);
    if (m) return m;
  }
  for (const pool of [byLang, byEnIn, byEn, voices]) {
    const nonF = pool.find((v) => !isFemale(v));
    if (nonF) return nonF;
  }
  return voices[0] || null;
}

function speakVoiceText(text, onDone) {
  const cfg = state.voiceStudio?.config;
  if (!("speechSynthesis" in window)) {
    if (onDone) onDone();
    return;
  }
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  const lang = cfg?.languages?.language || "kn-IN";
  const voices = window.speechSynthesis.getVoices ? window.speechSynthesis.getVoices() : [];
  const chosen = pickMaleVoice(voices, lang);
  if (chosen) {
    u.voice = chosen;
    u.lang = chosen.lang || lang;
  } else {
    u.lang = lang;
  }
  u.rate = Number(cfg?.languages?.rate || 1.0);
  u.pitch = 0.78;
  u.onend = () => { if (onDone) onDone(); };
  u.onerror = () => { if (onDone) onDone(); };
  window.speechSynthesis.speak(u);
}

function listenVoiceTurn() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    showToast("Voice mic requires Chrome or Edge browser.", true);
    return;
  }
  if (!state.vsInCall) return;
  try {
    if (state.vsRec) state.vsRec.stop();
  } catch {}
  const rec = new SR();
  // en-IN recognizes Indian accents + English NSE stock names (SBIN, RELIANCE, TCS) cleanly
  rec.lang = "en-IN";
  rec.interimResults = true;
  rec.continuous = false;
  state.vsRec = rec;
  state.vsStage = "LISTEN";
  render();
  let lastHeard = "";
  let sent = false;
  rec.onresult = (e) => {
    const res = e.results?.[e.results.length - 1];
    const heard = res?.[0]?.transcript || "";
    if (heard.trim()) lastHeard = heard.trim();
    const inp = document.getElementById("vs-test-input");
    if (inp && lastHeard) inp.value = lastHeard;
    if (res?.isFinal && lastHeard && !sent) {
      sent = true;
      runVoiceTurn(lastHeard);
    }
  };
  rec.onend = () => {
    if (!sent && lastHeard && state.vsInCall) {
      sent = true;
      runVoiceTurn(lastHeard);
    } else if (!sent && state.vsInCall) {
      state.vsStage = "IDLE";
      render();
    }
  };
  rec.onerror = (ev) => {
    showToast(`Mic error: ${ev?.error || "check mic permission"}`, true);
    if (state.vsInCall) state.vsStage = "IDLE";
    render();
  };
  rec.start();
}

async function startVoiceCall() {
  state.vsInCall = true;
  state.vsTurns = [];
  state.vsLatencies = [];
  state.vsCallStartMs = Date.now();
  const greet = state.voiceStudio?.config?.agent?.greeting || "Hello! Ask me about Indian stocks.";
  state.vsTurns.push({ speaker: "agent", text: greet, time: new Date().toLocaleTimeString("en-IN", { hour12: false }) });
  state.vsStage = "SPEAK";
  render();
  speakVoiceText(greet, () => {
    if (state.vsInCall && state.voiceStudio?.config?.engine?.auto_listen) {
      listenVoiceTurn();
    } else {
      state.vsStage = "IDLE";
      render();
    }
  });
}

async function runVoiceTurn(rawText) {
  const text = String(rawText || "").trim();
  if (!text) return;
  if (!state.vsInCall) {
    state.vsInCall = true;
    state.vsCallStartMs = Date.now();
  }
  state.vsTurns.push({ speaker: "user", text, time: new Date().toLocaleTimeString("en-IN", { hour12: false }) });
  state.vsStage = "THINK";
  render();
  try {
    const res = await apiPost("/api/voice-studio/turn", { text });
    state.vsLatencies.push(res.think_ms || 0);
    state.vsTurns.push({
      speaker: "agent",
      text: res.spoken_text,
      think_ms: res.think_ms,
      time: new Date().toLocaleTimeString("en-IN", { hour12: false }),
    });
    state.vsStage = "SPEAK";
    render();
    speakVoiceText(res.spoken_text, () => {
      if (state.vsInCall && state.voiceStudio?.config?.engine?.auto_listen) {
        listenVoiceTurn();
      } else {
        state.vsStage = "IDLE";
        render();
      }
    });
  } catch (err) {
    showToast(err.message, true);
    state.vsStage = "IDLE";
    render();
  }
}

async function endVoiceCall() {
  state.vsInCall = false;
  state.vsStage = "IDLE";
  try { if (state.vsRec) state.vsRec.stop(); } catch {}
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  showToast("Voice call ended (not recorded).");
  render();
}

async function sendChat(rawText) {
  const text = String(rawText || "").trim();
  if (!text || state.chatSending) return;
  try {
    state.chatSending = true;
    render();
    const res = await apiPost("/api/chat/send", { message: text, team: state.selectedTeam });
    state.warRoom = { ...state.warRoom, messages: res.messages, llm_status: res.llm_status };
  } catch (err) {
    showToast(err.message, true);
  } finally {
    state.chatSending = false;
    render();
    const inp = document.getElementById("warroom-input");
    if (inp) inp.focus();
  }
}

async function submitGateDecision(action) {
  const run = getSelectedRun();
  if (!run) return;
  try {
    const data = await apiPost("/api/gate/decision", {
      run_id: run.run_id,
      action,
      final_qty: state.overrideQty !== null ? state.overrideQty : run.allocation_decision.final_quantity,
      notes: state.decisionNotes,
    });
    state.runs = state.runs.map((r) => (r.run_id === run.run_id ? data.run : r));
    state.attestChecked = false;
    state.overrideQty = null;
    state.decisionNotes = "";
    showToast(`${action === "APPROVE" ? "Approved" : "Rejected"} paper order for ${run.ticker}.`);
    render();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function runReconcile(settleT1) {
  const run = getSelectedRun();
  if (!run) return;
  try {
    const data = await apiPost("/api/reconcile", { run_id: run.run_id, settle_t1: settleT1 });
    state.runs = state.runs.map((r) => (r.run_id === run.run_id ? data.packet : r));
    showToast(settleT1 ? "T+1 settlement simulated — IBOR & ABOR reconciled." : "Reset to T+0 unsettled view.");
    render();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function boot() {
  const closeMobileMenu = () => {
    document.getElementById("sidebar")?.classList.remove("open");
    document.getElementById("sidebar-backdrop")?.classList.remove("open");
  };
  document.getElementById("btn-mobile-menu")?.addEventListener("click", () => {
    document.getElementById("sidebar")?.classList.toggle("open");
    document.getElementById("sidebar-backdrop")?.classList.toggle("open");
  });
  document.getElementById("sidebar-backdrop")?.addEventListener("click", closeMobileMenu);

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => { state.view = btn.dataset.view; closeMobileMenu(); render(); });
  });

  document.getElementById("btn-run-workflow").addEventListener("click", async () => {
    const ticker = document.getElementById("ticker-select").value;
    const btn = document.getElementById("btn-run-workflow");
    try {
      btn.disabled = true;
      btn.textContent = "Fetching Real Data...";
      const data = await apiPost("/api/runs", { ticker, auto_approve_paper: false, settle_t1: false });
      state.runs.unshift(data.run);
      state.selectedRunId = data.run.run_id;
      showToast(`Real-data run created for ${ticker} (${data.run.snapshot.data_source}).`);
      render();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "▶ Run Real-Data Workflow";
    }
  });

  try {
    const [cfg, runsData, scoutData, btData, univData, ndData, chatData, phoneData, vsData] = await Promise.all([
      apiGet("/api/config"),
      apiGet("/api/runs"),
      apiGet("/api/scout"),
      apiGet("/api/scout/backtest"),
      apiGet("/api/universe?limit=550"),
      apiGet("/api/next-day"),
      apiGet("/api/chat"),
      apiGet("/api/voice/status"),
      apiGet("/api/voice-studio"),
    ]);
    state.config = cfg;
    state.scheduler = cfg.scheduler || null;
    state.runs = runsData.runs || [];
    state.scout = scoutData.scout || null;
    state.warRoom = chatData || null;
    state.phoneStatus = phoneData.phone || null;
    state.voiceStudio = vsData || null;
    state.nextDay = ndData.next_day || null;
    state.selectedReplayDate = state.nextDay?.recent_days?.[0]?.signal_date || null;
    state.scoutBacktest = btData.scout_backtest || null;
    state.universe = univData.stocks || [];
    state.selectedScoutTicker = state.scout?.top_pick?.ticker || null;
    state.selectedRunId = state.runs[0]?.run_id || null;

    const dl = document.getElementById("nse500-list");
    if (dl && state.universe.length) {
      dl.innerHTML = state.universe
        .map((s) => `<option value="${escapeHtml(s.ticker)}">${escapeHtml(s.name)} (${escapeHtml(s.sector)})</option>`)
        .join("");
    }
    render();
  } catch (err) {
    document.getElementById("view-root").innerHTML = `<div class="callout">Failed to load backend API: ${escapeHtml(err.message)}</div>`;
  }
}

boot();
