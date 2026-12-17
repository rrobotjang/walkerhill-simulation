(function () {
  "use strict";

  const MAP_W = 1000;
  const MAP_H = 643;
  const DAY_START = 7 * 60;
  const DAY_END = 23 * 60;
  const TICK_MS = 120;
  const TICK_MINUTES = 5;

  const LOC = {
    HOTEL_GATE: [231, 537], VALET_DESK: [476, 441], PARKING_TOWER_B1: [457, 320], PARKING_TOWER_4F: [471, 306],
    GRAND_LOBBY: [451, 435], GRAND_FRONT_DESK: [458, 428], GRAND_ROOM: [486, 377], GRAND_CLUB_LOUNGE: [490, 358],
    GRAND_LIBRARY: [464, 421], THE_PAVILION: [455, 416], GEUMRYONG: [513, 416], LE_PASSAGE: [474, 442],
    LUX_BAR: [519, 399], GRAND_POOL: [492, 402], FITNESS: [474, 394], WELLNESS_SAUNA: [505, 386],
    ONDAL: [503, 409], THEATRE_OF_LIGHT: [494, 464], THEATRE_ART_SHOP: [474, 475], CU_THEATRE: [515, 477],
    CONVENTION: [448, 430], RIVERPARK: [694, 489], VISTA_LOBBY: [426, 496], VISTA_ROOM: [409, 441],
    VISTA_POOL: [377, 486], VISTA_FITNESS: [387, 500], SKYARD: [417, 458], THE_BUFFET: [442, 505],
    MOEGI: [455, 492], ANNEX: [448, 395], PIZZA_HILL: [225, 257], MYONGWOLGWAN: [142, 400],
    DOUGLAS_LOBBY: [513, 270], DOUGLAS_ROOM: [538, 256], DOUGLAS_LOUNGE: [492, 276], DOUGLAS_LIBRARY: [557, 279],
    FOREST_PARK: [716, 244], GOLF_CLUB: [902, 359], TENNEZ_PARK: [633, 462], GWANGNARU_STN: [231, 537],
    GANGBYEON_STN: [231, 537], ICN_T1: [231, 537], ICN_T2: [231, 537],
  };

  const MAP_LABELS = [
    ["Grand Walkerhill", 490, 338, "middle"],
    ["Vista Walkerhill", 384, 527, "middle"],
    ["Douglas House", 526, 223, "middle"],
    ["Forest Park", 716, 211, "middle"],
    ["Pizza Hill", 225, 212, "middle"],
    ["Theatre", 579, 519, "middle"],
    ["Myeongwolgan", 142, 356, "middle"],
  ];

  const DOMAIN_COLORS = {
    "식사": "#c8332f",
    "식음": "#c8332f",
    "웰니스": "#3a7ea0",
    "산책": "#5f9455",
    "카페": "#b0773a",
    "문화": "#7a5aa6",
    "객실 휴식": "#c9bcaa",
    "행사": "#d39a12",
    "바": "#5b4a8a",
    "체류": "#8a7c6c",
    "휴식": "#d8cdbd",
    "대기": "#e7dfd2",
    "이동": "#b9ad9a",
  };

  const BUILDING_COLORS = {
    GRAND: "#b5452f",
    VISTA: "#3a7ea0",
    DOUGLAS: "#5f9455",
  };

  const reducedMotion = window.matchMedia
    ? window.matchMedia("(prefers-reduced-motion: reduce)")
    : { matches: false };

  function esc(value) {
    return String(value == null ? "" : value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function clamp(value, low, high) {
    return Math.max(low, Math.min(high, value));
  }

  function parseClock(value) {
    if (typeof value === "number" && Number.isFinite(value)) return value;
    if (typeof value !== "string") return null;
    const match = value.trim().match(/^(\d{1,2}):(\d{2})$/);
    if (!match) return null;
    return Number(match[1]) * 60 + Number(match[2]);
  }

  function formatClock(minutes) {
    const value = Math.round(minutes);
    return `${String(Math.floor(value / 60)).padStart(2, "0")}:${String(value % 60).padStart(2, "0")}`;
  }

  function point(location) {
    return LOC[location] || [MAP_W / 2, MAP_H / 2];
  }

  function domainColor(domain) {
    return DOMAIN_COLORS[domain] || "#b68b4c";
  }

  function buildingColor(building) {
    return BUILDING_COLORS[building] || "#173b30";
  }

  function actionCharge(charge) {
    if (charge == null || charge === "") return "";
    if (typeof charge === "number") return `${new Intl.NumberFormat("ko-KR").format(charge)}원`;
    if (typeof charge === "string") return charge;
    if (typeof charge === "object") {
      const amount = charge.krw ?? charge.amount_krw ?? charge.paid_krw;
      const status = charge.status ? String(charge.status) : "";
      if (typeof amount === "number") return `${status ? `${status} · ` : ""}${new Intl.NumberFormat("ko-KR").format(amount)}원`;
      return status;
    }
    return "";
  }

  function normalizeActions(source, kind) {
    const rows = Array.isArray(source) ? source : [];
    const actions = rows
      .map((row) => {
        if (!row || typeof row !== "object") return null;
        const start = kind === "visit" ? parseClock(row.t0 ?? row.time) : parseClock(row.t ?? row.start);
        const end = kind === "visit" ? parseClock(row.t1 ?? row.end) : parseClock(row.e ?? row.end);
        if (start == null) return null;
        return {
          start: clamp(start, DAY_START, DAY_END),
          end: end == null ? null : clamp(end, DAY_START, DAY_END),
          loc: row.loc || row.venue_id || row.location || "",
          locFrom: row.loc_from || "",
          act: row.act || row.kind || "",
          label: row.label || row.act || "—",
          why: row.why || "",
          domain: row.domain || "체류",
          charge: actionCharge(row.charge),
          raw: row,
        };
      })
      .filter(Boolean)
      .sort((a, b) => a.start - b.start);

    return actions.map((action, index) => {
      const next = actions[index + 1];
      let end = action.end;
      if (end == null || end <= action.start) end = next ? next.start : action.start + 30;
      return Object.assign({}, action, { end: clamp(end, action.start + 1, DAY_END) });
    });
  }

  function normalizeAutonomy(result) {
    const personas = result && result.personas && typeof result.personas === "object" ? result.personas : {};
    const baseline = result && result.baseline && typeof result.baseline === "object" ? result.baseline : {};
    return Object.entries(personas)
      .map(([id, row]) => {
        if (!row || typeof row !== "object") return null;
        const actions = normalizeActions(row.log, "autonomy");
        if (!actions.length) return null;
        const baseRow = baseline[id];
        return {
          id,
          actions,
          baseline: baseRow ? normalizeActions(baseRow.log, "autonomy") : [],
          visit: row.visit || {},
          summary: row.summary || {},
        };
      })
      .filter(Boolean);
  }

  function normalizeVisit(record) {
    const response = record && record.hillink_response && typeof record.hillink_response === "object" ? record.hillink_response : {};
    const plans = response.plans && typeof response.plans === "object" ? response.plans : {};
    const visits = response.visits && typeof response.visits === "object" ? response.visits : {};
    return Object.entries(plans)
      .map(([id, plan]) => {
        if (!plan || typeof plan !== "object") return null;
        const actions = normalizeActions(plan.scenes, "visit");
        if (!actions.length) return null;
        return {
          id,
          actions,
          baseline: [],
          visit: visits[id] || {},
          summary: plan.summary || {},
        };
      })
      .filter(Boolean);
  }

  function firstAction(dataset) {
    return dataset.actions[0] || null;
  }

  function actionAt(dataset, minutes) {
    for (const action of dataset.actions) {
      if (minutes >= action.start && minutes < action.end) return action;
      if (action.start > minutes) break;
    }
    return null;
  }

  function positionFor(dataset, minutes) {
    if (!dataset.actions.length) return [MAP_W / 2, MAP_H / 2];
    let previous = null;
    let next = null;
    for (const action of dataset.actions) {
      if (minutes >= action.start && minutes < action.end) return point(action.loc);
      if (action.end <= minutes) previous = action;
      if (action.start > minutes && next == null) next = action;
    }
    if (!previous) return point(dataset.actions[0].loc);
    if (!next) {
      const last = dataset.actions[dataset.actions.length - 1];
      return point(last.loc);
    }
    if (previous.loc === next.loc) return point(previous.loc);
    const from = point(previous.loc);
    const to = point(next.loc);
    const span = Math.max(1, next.start - previous.end);
    const fraction = clamp((minutes - previous.end) / span, 0, 1);
    return [from[0] + (to[0] - from[0]) * fraction, from[1] + (to[1] - from[1]) * fraction];
  }

  function routePoints(dataset) {
    const points = [];
    const seen = new Set();
    for (const action of dataset.actions) {
      if (!action.loc || seen.has(action.loc)) continue;
      seen.add(action.loc);
      points.push(point(action.loc));
    }
    return points;
  }

  function barMarkup(actions, baseline) {
    const span = DAY_END - DAY_START;
    const segments = actions
      .map((action) => {
        const left = ((action.start - DAY_START) / span) * 100;
        const width = Math.max(0.7, ((action.end - action.start) / span) * 100);
        return `<i class="motion-seg" style="left:${left.toFixed(2)}%;width:${width.toFixed(2)}%;background:${domainColor(action.domain)}" title="${esc(formatClock(action.start))} ${esc(action.label)}"></i>`;
      })
      .join("");
    const baseSegments = baseline && baseline.length
      ? baseline
          .map((action) => {
            const left = ((action.start - DAY_START) / span) * 100;
            const width = Math.max(0.7, ((action.end - action.start) / span) * 100);
            return `<i class="motion-seg" style="left:${left.toFixed(2)}%;width:${width.toFixed(2)}%;background:${domainColor(action.domain)}" title="before ${esc(formatClock(action.start))} ${esc(action.label)}"></i>`;
          })
          .join("")
      : "";
    return `
      <div class="motion-bar-wrap">
        ${baseline && baseline.length ? `<div class="motion-bar is-baseline">${baseSegments}</div>` : ""}
        <div class="motion-bar">${segments}<i class="motion-cursor" data-cursor></i></div>
      </div>`;
  }

  function visitLine(visit) {
    if (!visit || typeof visit !== "object") return "";
    const bits = [];
    if (visit.building) bits.push(visit.building);
    if (visit.stay) bits.push(`${visit.nights || 1}박`);
    if (visit.party_size) bits.push(`${visit.party_size}인`);
    if (visit.phase) bits.push(visit.phase);
    return bits.join(" · ");
  }

  function summaryLine(dataset) {
    const bits = [visitLine(dataset.visit)].filter(Boolean);
    if (dataset.summary && typeof dataset.summary.n_actions === "number") bits.push(`${dataset.summary.n_actions} actions`);
    if (dataset.summary && typeof dataset.summary.spent_krw === "number") {
      bits.push(`${new Intl.NumberFormat("ko-KR").format(dataset.summary.spent_krw)}원`);
    }
    return bits.join(" · ");
  }

  function personaLabel(id) {
    const display = window.scenarioPersonaDisplay;
    return typeof display === "function" ? display(id) : id;
  }

  function renderMarkers(datasets) {
    return datasets
      .map((dataset, index) => {
        const color = buildingColor(dataset.visit && dataset.visit.building);
        const [x, y] = point((firstAction(dataset) || {}).loc);
        const markerLabel = String(personaLabel(dataset.id)).replace(/^No\./, "");
        return `<g class="motion-marker" data-marker="${index}" style="transform:translate(${x}px,${y}px)">
          <circle r="13" fill="${color}"></circle><circle r="16" fill="none" stroke="${color}" stroke-opacity=".28"></circle>
          <text text-anchor="middle" dy=".34em">${esc(markerLabel)}</text>
        </g>`;
      })
      .join("");
  }

  function renderRoute(dataset) {
    const points = routePoints(dataset);
    if (points.length < 2) return "";
    return `<polyline class="motion-route" points="${points.map((p) => p.join(",")).join(" ")}"></polyline>
      ${points.map((p) => `<circle class="motion-stop" cx="${p[0]}" cy="${p[1]}" r="3.5"></circle>`).join("")}`;
  }

  function renderMapLabels() {
    return MAP_LABELS.map(
      ([label, x, y, anchor]) => `<text class="motion-map-label" x="${x}" y="${y}" text-anchor="${anchor}">${esc(label)}</text>`
    ).join("");
  }

  function renderTimeline(dataset) {
    if (!dataset.actions.length) return '<p class="muted small">No recorded actions.</p>';
    return dataset.actions
      .map(
        (action, index) => `<li class="motion-action" data-action="${index}" style="--domain:${domainColor(action.domain)}">
          <span class="motion-action-time">${esc(formatClock(action.start))}</span>
          <span class="motion-action-copy">
            <strong>${esc(action.label)}</strong>
            ${action.loc ? `<span>${esc(action.loc)}</span>` : ""}
            ${action.why ? `<em>${esc(action.why)}</em>` : ""}
          </span>
          <span class="motion-action-side">${action.charge ? `<span>${esc(action.charge)}</span>` : ""}<span>${esc(action.domain)}</span></span>
        </li>`
      )
      .join("");
  }

  function renderLegend(datasets) {
    const domains = [];
    datasets.forEach((dataset) => dataset.actions.forEach((action) => {
      if (!domains.includes(action.domain)) domains.push(action.domain);
    }));
    return domains
      .map((domain) => `<span><i style="background:${domainColor(domain)}"></i>${esc(domain)}</span>`)
      .join("");
  }

  function renderShell(state) {
    const el = state.el;
    const datasets = state.datasets;
    const focus = datasets[state.focus];
    const route = renderRoute(focus);
    el.innerHTML = `<div class="motion-shell" data-mode="${esc(state.mode)}">
      <div class="motion-head">
        <div>
          <p class="eyebrow">HILLINK motion</p>
          <h4>${state.mode === "visit" ? "Visit motion playback" : "Autonomy motion playback"}</h4>
          <p class="motion-sub">${state.mode === "visit" ? "Saved scenes from this run; not HILLINK stored-judgment replay." : "Saved action logs; rule-only days are recomputed, not stored replay."}</p>
        </div>
        <div class="motion-clock"><b data-role="clock">12:00</b><span data-role="at"></span></div>
        <button class="motion-play" type="button" data-role="play" aria-label="Play or pause the recorded day">▶ 재생</button>
      </div>
      <div class="motion-personas">
        ${datasets
          .map(
            (dataset, index) => `<button class="motion-persona${index === state.focus ? " is-focused" : ""}" type="button" data-focus="${index}">
              <span class="motion-persona-head"><b title="${esc(dataset.id)}">${esc(personaLabel(dataset.id))}</b><span>${esc(summaryLine(dataset))}</span></span>
              ${barMarkup(dataset.actions, dataset.baseline)}
            </button>`
          )
          .join("")}
      </div>
      <div class="motion-main">
        <div class="motion-map-card">
          <div class="motion-map-head"><span>Walkerhill map</span><span data-role="map-note"></span></div>
          <div class="motion-map-wrap">
            <svg class="motion-map" viewBox="0 0 ${MAP_W} ${MAP_H}" role="img" aria-label="Walkerhill recorded movement map">
              <image href="/static/map_base.png" x="0" y="0" width="${MAP_W}" height="${MAP_H}" preserveAspectRatio="none"></image>
              ${renderMapLabels()}
              ${route}
              ${renderMarkers(datasets)}
            </svg>
          </div>
          <input class="motion-range" data-role="range" type="range" min="${DAY_START}" max="${DAY_END}" step="5" value="${state.time}" aria-label="Replay time">
          <div class="motion-map-foot"><span>07:00</span><span>Dashed line = focused route · drag to scrub</span><span>23:00</span></div>
        </div>
        <aside class="motion-side">
          <div class="motion-focus"><b>${esc(focus.id)}</b><span>${esc(visitLine(focus.visit) || "recorded actions")}</span></div>
          <ol class="motion-timeline">${renderTimeline(focus)}</ol>
        </aside>
      </div>
      <div class="motion-legend">${renderLegend(datasets)}</div>
    </div>`;
    wire(state);
    update(state);
  }

  function wire(state) {
    const el = state.el;
    el.querySelectorAll("[data-focus]").forEach((button) => {
      button.addEventListener("click", () => {
        state.focus = Number(button.dataset.focus);
        renderShell(state);
      });
    });
    el.querySelectorAll("[data-marker]").forEach((marker) => {
      marker.addEventListener("click", () => {
        state.focus = Number(marker.dataset.marker);
        renderShell(state);
      });
    });
    el.querySelectorAll("[data-action]").forEach((item) => {
      item.addEventListener("click", () => {
        const focus = state.datasets[state.focus];
        const action = focus.actions[Number(item.dataset.action)];
        if (!action) return;
        stopPlay(state);
        state.time = clamp(action.start + 1, DAY_START, DAY_END);
        update(state);
      });
    });
    const range = el.querySelector("[data-role=range]");
    if (range) {
      range.addEventListener("input", () => {
        stopPlay(state);
        state.time = clamp(Number(range.value), DAY_START, DAY_END);
        update(state);
      });
    }
    const play = el.querySelector("[data-role=play]");
    if (play) play.addEventListener("click", () => togglePlay(state));
  }

  function update(state) {
    const el = state.el;
    const datasets = state.datasets;
    const focus = datasets[state.focus];
    const clock = el.querySelector("[data-role=clock]");
    const at = el.querySelector("[data-role=at]");
    const note = el.querySelector("[data-role=map-note]");
    const range = el.querySelector("[data-role=range]");
    if (clock) clock.textContent = formatClock(state.time);
    if (range) range.value = String(state.time);

    const active = actionAt(focus, state.time);
    if (at) at.textContent = active ? `${focus.id} · ${active.label}` : `${focus.id} · ${visitLine(focus.visit) || "—"}`;
    if (note) {
      const positions = datasets.map((dataset) => positionFor(dataset, state.time));
      const visible = positions.filter((_, index) => {
        const dataset = datasets[index];
        return state.time >= dataset.actions[0].start && state.time <= dataset.actions[dataset.actions.length - 1].end;
      }).length;
      note.textContent = `${visible}/${datasets.length} on site`;
    }

    el.querySelectorAll("[data-marker]").forEach((marker) => {
      const index = Number(marker.dataset.marker);
      const dataset = datasets[index];
      const [x, y] = positionFor(dataset, state.time);
      marker.style.transform = `translate(${x}px,${y}px)`;
      marker.classList.toggle("is-focused", index === state.focus);
    });

    const span = DAY_END - DAY_START;
    const left = ((state.time - DAY_START) / span) * 100;
    el.querySelectorAll("[data-cursor]").forEach((cursor) => {
      cursor.style.left = `${left.toFixed(2)}%`;
    });

    el.querySelectorAll("[data-action]").forEach((item) => {
      const action = focus.actions[Number(item.dataset.action)];
      item.classList.toggle("is-now", !!active && action === active);
    });
  }

  function stopPlay(state) {
    if (state.timer) {
      clearInterval(state.timer);
      state.timer = null;
    }
    const button = state.el.querySelector("[data-role=play]");
    if (button) button.textContent = "▶ 재생";
  }

  function togglePlay(state) {
    if (state.timer) {
      stopPlay(state);
      return;
    }
    const first = firstAction(state.datasets[state.focus]);
    if (state.time >= DAY_END) state.time = first ? first.start : DAY_START;
    const button = state.el.querySelector("[data-role=play]");
    if (button) button.textContent = "❚❚ 멈춤";
    state.timer = setInterval(() => {
      state.time = Math.min(DAY_END, state.time + TICK_MINUTES);
      update(state);
      if (state.time >= DAY_END) stopPlay(state);
    }, reducedMotion.matches ? TICK_MS * 4 : TICK_MS);
  }

  function destroy(el) {
    if (!el) return;
    if (el.__scenarioMotion) {
      stopPlay(el.__scenarioMotion);
      delete el.__scenarioMotion;
    }
    el.innerHTML = "";
    el.hidden = true;
  }

  function mount(el, datasets, mode) {
    if (!el) return false;
    destroy(el);
    if (!Array.isArray(datasets) || !datasets.length) return false;
    const first = firstAction(datasets[0]);
    const initial = first ? clamp(first.start, DAY_START, DAY_END) : 12 * 60;
    const state = { el, datasets, mode, focus: 0, time: initial, timer: null };
    el.__scenarioMotion = state;
    el.hidden = false;
    renderShell(state);
    return true;
  }

  window.ScenarioMotion = {
    mountAutonomy(el, result) {
      return mount(el, normalizeAutonomy(result), "autonomy");
    },
    mountVisit(el, record) {
      return mount(el, normalizeVisit(record), "visit");
    },
    destroy,
  };
})();
