const DEFAULT_PERSONAS = ["A02", "A04", "A05"];
const DEFAULT_PACKAGE = "SANTA_PKG_2026_GRAND_HYVAA_JOULUA";

const state = {
  personas: [],
  products: [],
  graph: null,
  running: false,
  interpreting: false,
  autonomyRunning: false,
  autonomyMeta: null,
  autonomySelected: new Set(),
  currentRecord: null,
};

const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function personaDisplay(id) {
  const persona = state.personas.find((row) => row.id === id);
  return persona?.display_id || id;
}

window.scenarioPersonaDisplay = personaDisplay;

function inlineMarkdown(value) {
  return value
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
}

function renderMarkdown(markdown) {
  if (!markdown) {
    return '<div class="empty-state"><span class="empty-mark">02</span><p>No report was returned.</p></div>';
  }
  const lines = escapeHtml(markdown).split(/\r?\n/);
  const out = [];
  let index = 0;

  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) {
      index += 1;
      continue;
    }

    const heading = line.match(/^(#{1,3})\s+(.+)$/);
    if (heading) {
      const level = heading[1].length;
      out.push(`<h${level}>${inlineMarkdown(heading[2])}</h${level}>`);
      index += 1;
      continue;
    }

    if (/^\|/.test(line) && index + 1 < lines.length && /^\|?[\s:|-]+\|?$/.test(lines[index + 1])) {
      const headers = splitTableRow(line);
      const rows = [];
      index += 2;
      while (index < lines.length && /^\|/.test(lines[index])) {
        rows.push(splitTableRow(lines[index]));
        index += 1;
      }
      out.push(
        `<table><thead><tr>${headers.map((cell) => `<th>${inlineMarkdown(cell)}</th>`).join("")}</tr></thead><tbody>${rows
          .map((row) => `<tr>${row.map((cell) => `<td>${inlineMarkdown(cell)}</td>`).join("")}</tr>`)
          .join("")}</tbody></table>`
      );
      continue;
    }

    if (/^[-*]\s+/.test(line)) {
      const items = [];
      while (index < lines.length && /^[-*]\s+/.test(lines[index])) {
        items.push(`<li>${inlineMarkdown(lines[index].replace(/^[-*]\s+/, ""))}</li>`);
        index += 1;
      }
      out.push(`<ul>${items.join("")}</ul>`);
      continue;
    }

    if (/^>\s?/.test(line)) {
      out.push(`<blockquote>${inlineMarkdown(line.replace(/^>\s?/, ""))}</blockquote>`);
      index += 1;
      continue;
    }

    out.push(`<p>${inlineMarkdown(line)}</p>`);
    index += 1;
  }

  return out.join("");
}

function splitTableRow(line) {
  return line
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell) => cell.trim());
}

async function fetchJson(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      Accept: "application/json",
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(options.headers || {}),
    },
  });
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const detail = payload?.detail ?? payload?.error ?? `HTTP ${response.status}`;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return payload;
}

function setHealthPill(text, mode) {
  const pill = $("health-pill");
  pill.textContent = text;
  pill.className = `pill pill-${mode}`;
}

function setRunStatus(mode, text) {
  const status = $("run-status");
  status.className = `run-status${mode ? ` is-${mode}` : ""}`;
  $("run-status-text").textContent = text;
}

function setFormError(message) {
  const error = $("form-error");
  error.textContent = message || "";
  error.hidden = !message;
}

function formatNumber(value) {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  return new Intl.NumberFormat("ko-KR").format(value);
}

function renderStats(stats) {
  $("stat-nodes").textContent = formatNumber(stats?.nodes);
  $("stat-edges").textContent = formatNumber(stats?.edges);
  $("stat-personas").textContent = formatNumber(stats?.personas);
  $("stat-products").textContent = formatNumber(stats?.products);
  $("stat-ontology").textContent = formatNumber(stats?.ontology_types);
}

function renderProducts(products) {
  const select = $("package");
  const runnable = products.filter((product) => product.runnable);
  select.innerHTML = runnable
    .map(
      (product) =>
        `<option value="${escapeHtml(product.id)}">${escapeHtml(product.label)} · ${formatNumber(product.price_krw)}원</option>`
    )
    .join("");
  if (runnable.some((product) => product.id === DEFAULT_PACKAGE)) {
    select.value = DEFAULT_PACKAGE;
  }
  updatePackageHint();
  select.addEventListener("change", updatePackageHint);
}

function updatePackageHint() {
  const product = state.products.find((item) => item.id === $("package").value);
  if (!product) {
    $("package-hint").textContent = "Select a runnable package.";
    return;
  }
  $("package-hint").textContent = `${product.building} · ${formatNumber(product.price_krw)}원 시작가 · confirmed sale price is not implied.`;
}

function renderPersonas(personas) {
  const list = $("persona-list");
  const runnable = personas
    .filter((persona) => persona.demo)
    .sort((a, b) => a.id.localeCompare(b.id));
  state.personas = runnable;

  if (!runnable.length) {
    list.innerHTML = '<p class="muted small">No runnable approved personas are available.</p>';
    updatePersonaCount();
    return;
  }

  list.innerHTML = runnable
    .map((persona) => {
      const checked = DEFAULT_PERSONAS.includes(persona.id);
      return `
        <label class="persona-option">
          <input type="checkbox" value="${escapeHtml(persona.id)}" ${checked ? "checked" : ""}>
          <span class="persona-copy">
            <span class="persona-id" title="${escapeHtml(persona.id)}">${escapeHtml(persona.display_id || persona.id)}</span>
            <span class="persona-type">${escapeHtml(persona.type_group)}</span>
          </span>
          <span class="persona-ontology">${escapeHtml(persona.ontology_type)}</span>
        </label>`;
    })
    .join("");

  list.querySelectorAll('input[type="checkbox"]').forEach((input) => {
    input.addEventListener("change", syncPersonaSelection);
  });
  syncPersonaSelection();
}

function selectedPersonaIds() {
  return Array.from(document.querySelectorAll('#persona-list input[type="checkbox"]:checked')).map(
    (input) => input.value
  );
}

function syncPersonaSelection() {
  const inputs = Array.from(document.querySelectorAll('#persona-list input[type="checkbox"]'));
  const checked = inputs.filter((input) => input.checked);
  const limitReached = checked.length >= 11;
  inputs.forEach((input) => {
    input.disabled = limitReached && !input.checked;
  });
  updatePersonaCount(checked.length);
}

function updatePersonaCount(count = selectedPersonaIds().length) {
  $("persona-count").textContent = `${count} / 11`;
}

function renderGraph(graph) {
  const nodes = graph?.nodes || [];
  const edges = graph?.edges || [];
  const typeCounts = new Map();

  edges
    .filter((edge) => edge.kind === "HAS_TYPE" && edge.src.startsWith("persona:"))
    .forEach((edge) => {
      const typeId = edge.dst.replace(/^type_group:/, "");
      typeCounts.set(typeId, (typeCounts.get(typeId) || 0) + 1);
    });

  const bars = [...typeCounts.entries()].sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...bars.map(([, count]) => count));
  const products = nodes
    .filter((node) => node.kind === "product" && node.attrs?.runnable)
    .sort((a, b) => (a.attrs?.price_krw || 0) - (b.attrs?.price_krw || 0));

  const barHtml = bars.length
    ? bars
        .map(
          ([label, count]) => `
            <div class="graph-bar-row">
              <span class="graph-bar-label" title="${escapeHtml(label)}">${escapeHtml(label)}</span>
              <span class="graph-bar-track"><span class="graph-bar-fill" style="width:${Math.max(6, (count / max) * 100)}%"></span></span>
              <span class="graph-bar-value">${count}</span>
            </div>`
        )
        .join("")
    : '<div class="empty-state"><span class="empty-mark">03</span><p>No persona-type edges are available.</p></div>';

  const productHtml = products.length
    ? products
        .map(
          (product) => `
            <div class="product-row">
              <div>
                <strong>${escapeHtml(product.label)}</strong>
                <span>${escapeHtml(product.attrs?.building || "—")} · ${escapeHtml(product.id)}</span>
              </div>
              <span class="product-price">${formatNumber(product.attrs?.price_krw)}원</span>
            </div>`
        )
        .join("")
    : '<div class="empty-state"><span class="empty-mark">03</span><p>No runnable products are available.</p></div>';

  $("graph-summary").innerHTML = `
    <div>
      <p class="eyebrow">Persona type coverage</p>
      <div class="graph-bars">${barHtml}</div>
    </div>
    <div>
      <p class="eyebrow">Runnable Christmas products</p>
      <div class="product-list">${productHtml}</div>
    </div>`;
}

function renderMeta(record) {
  const response = record.hillink_response || {};
  const engine = response.engine || {};
  const judgment = response.judgment || {};
  const reportMode = record.report_source
    ? `${record.report_source}${record.report_model ? ` · ${record.report_model}` : ""}`
    : "—";
  const items = [
    ["Simulation", record.id || "—"],
    ["HILLINK visit", response.visit_id || "—"],
    ["Engine", engine.backend || engine.name || "—"],
    ["Judgment", judgment.actual || record.request?.judgment_mode || "—"],
    ["Report", reportMode],
  ];
  $("result-meta").innerHTML = items
    .map(
      ([label, value]) => `
        <div class="meta-item">
          <span>${escapeHtml(label)}</span>
          <strong title="${escapeHtml(value)}">${escapeHtml(value)}</strong>
        </div>`
    )
    .join("");
}

function renderPersonaTable(record) {
  const response = record.hillink_response || {};
  const plans = response.plans || {};
  const visits = response.visits || {};
  const rows = Object.entries(plans);

  if (!rows.length) {
    $("persona-table-wrap").innerHTML =
      '<div class="empty-state"><span class="empty-mark">01</span><p>No persona plan was returned.</p></div>';
    return;
  }

  const body = rows
    .map(([pid, plan]) => {
      const summary = plan.summary || {};
      const visit = visits[pid] || {};
      const completed = summary.completed === true;
      return `
        <tr>
          <td class="persona-cell" title="${escapeHtml(pid)}">${escapeHtml(personaDisplay(pid))}</td>
          <td>${escapeHtml(visit.building || "—")}</td>
          <td class="numeric">${formatNumber(visit.party_size)}</td>
          <td class="numeric">${formatNumber(summary.n_actions)}</td>
          <td class="numeric">${formatNumber(summary.room_price_krw)}</td>
          <td class="numeric">${formatNumber(summary.additional_spend_krw)}</td>
          <td class="numeric">${formatNumber(summary.spent_krw)}</td>
          <td><span class="status-chip ${completed ? "completed" : "failed"}">${completed ? "Complete" : "Hold"}</span></td>
        </tr>`;
    })
    .join("");

  $("persona-table-wrap").innerHTML = `
    <table>
      <thead>
        <tr>
          <th>Persona</th>
          <th>Building</th>
          <th class="numeric">Party</th>
          <th class="numeric">Actions</th>
          <th class="numeric">Room package ref. (KRW)</th>
          <th class="numeric">Additional spend (KRW)</th>
          <th class="numeric">Total incl. room (KRW)</th>
          <th>State</th>
        </tr>
      </thead>
      <tbody>${body}</tbody>
    </table>`;
}

function setAutonomyError(message) {
  const error = $("autonomy-error");
  error.textContent = message || "";
  error.hidden = !message;
}

function selectedAutonomyPersonaIds() {
  return Array.from(
    document.querySelectorAll('#autonomy-personas input[type="checkbox"]:checked')
  ).map((input) => input.value);
}

function syncAutonomySelection() {
  const inputs = Array.from(
    document.querySelectorAll('#autonomy-personas input[type="checkbox"]')
  );
  const checked = inputs.filter((input) => input.checked);
  const limitReached = checked.length >= 11;
  inputs.forEach((input) => {
    input.disabled = limitReached && !input.checked;
  });
  $("autonomy-count").textContent = `${checked.length} / 11`;
  $("autonomy-run").disabled =
    state.autonomyRunning || !state.autonomyMeta || checked.length < 1;
}

function syncAutonomyIntervention() {
  const none = $("autonomy-intervention").value === "none";
  $("autonomy-compare").disabled = none || !state.autonomyMeta;
  $("autonomy-compare-hint").textContent = none
    ? "Select an intervention to enable before/after comparison."
    : "Comparison uses the no-intervention baseline and the selected intervention.";
  if (none) $("autonomy-compare").checked = false;
}

function renderAutonomyMeta(meta) {
  const personaIds = Array.isArray(meta?.personas) ? meta.personas : [];
  const details = new Map(state.personas.map((persona) => [persona.id, persona]));
  const preferred = ["A02", "A04", "A05"].filter((id) => personaIds.includes(id));
  const selected = new Set(preferred.length ? preferred : personaIds.slice(0, 3));
  state.autonomySelected = selected;

  $("autonomy-intervention").innerHTML = Object.entries(meta?.interventions || {})
    .map(
      ([id, label]) =>
        `<option value="${escapeHtml(id)}">${escapeHtml(label)}</option>`
    )
    .join("");
  $("autonomy-intervention").disabled = false;

  $("autonomy-personas").innerHTML = personaIds.length
    ? personaIds
        .map((pid) => {
          const persona = details.get(pid);
          const type = persona?.type_group || "demo persona";
          return `
            <label class="autonomy-persona-option">
              <input type="checkbox" value="${escapeHtml(pid)}" ${selected.has(pid) ? "checked" : ""}>
              <span class="autonomy-persona-copy">
                <strong title="${escapeHtml(pid)}">${escapeHtml(persona?.display_id || pid)}</strong>
                <span>${escapeHtml(type)}</span>
              </span>
            </label>`;
        })
        .join("")
    : '<p class="muted small">No approved HILLINK personas are available.</p>';

  $("autonomy-personas")
    .querySelectorAll('input[type="checkbox"]')
    .forEach((input) => input.addEventListener("change", syncAutonomySelection));

  syncAutonomyIntervention();
  syncAutonomySelection();
  $("autonomy-status").textContent = `HILLINK ${meta?.version || "autonomy"} ready`;
  $("autonomy-status").dataset.mode = "ready";
}

async function loadAutonomyMeta() {
  const status = $("autonomy-status");
  status.textContent = "Loading HILLINK autonomy meta…";
  status.dataset.mode = "loading";
  try {
    const meta = await fetchJson("/v1/autonomy/meta");
    state.autonomyMeta = meta;
    renderAutonomyMeta(meta);
  } catch (error) {
    state.autonomyMeta = null;
    $("autonomy-intervention").innerHTML =
      '<option value="none">HILLINK offline</option>';
    $("autonomy-personas").innerHTML =
      '<p class="muted small">HILLINK autonomy meta is unavailable.</p>';
    $("autonomy-run").disabled = true;
    status.textContent = `HILLINK offline · ${error.message}`;
    status.dataset.mode = "error";
  }
}

function autonomyCharge(value) {
  if (value === null || value === undefined || value === "") return "";
  if (typeof value === "number") return `${formatNumber(value)}원`;
  if (typeof value === "string") return value;
  if (typeof value === "object") {
    const amount = value.krw ?? value.amount_krw ?? value.paid_krw;
    const status = value.status ? String(value.status) : "";
    if (typeof amount === "number") {
      return `${status ? `${status} · ` : ""}${formatNumber(amount)}원`;
    }
    return status;
  }
  return "";
}

function compareKey(item) {
  if (Array.isArray(item)) return `${item[0]}|${item[1]}`;
  return `${item?.act || ""}|${item?.loc || ""}`;
}

function forecastItemSummary(items) {
  return (Array.isArray(items) ? items : [])
    .map((item) => {
      const quantity = Number.isFinite(item?.estimated_quantity)
        ? ` ×${item.estimated_quantity}`
        : "";
      const unit = item?.billing_unit ? ` ${item.billing_unit}` : "";
      return `${item?.item_label || item?.sku_id || "—"}${quantity}${unit}`;
    })
    .join(", ");
}

function renderAutonomyAction(action, newKeys, cancelKeys) {
  const key = `${action.act || ""}|${action.loc || ""}`;
  const tag = newKeys.has(key)
    ? '<span class="autonomy-tag is-new">new</span>'
    : cancelKeys.has(key)
      ? '<span class="autonomy-tag is-cancelled">cancelled</span>'
      : "";
  const time = [action.t, action.e].filter(Boolean).join("–");
  const charge = autonomyCharge(action.charge);
  const priceUnavailable = action.charge_status === "price_unavailable";
  const forecastText = forecastItemSummary(action.forecast_items);
  const reconciled =
    action.reconciliation?.status === "forecast_replaced_conflicting_narrative";
  return `
    <li class="autonomy-action">
      <span class="autonomy-action-time">${escapeHtml(time || "—")}</span>
      <span class="autonomy-action-copy">
        <strong>${escapeHtml(action.label || action.act || "—")}</strong>
        <span>${escapeHtml(action.loc || "")}</span>
        ${
          forecastText
            ? `<span class="autonomy-action-forecast">메뉴 추정: ${escapeHtml(forecastText)}</span>`
            : ""
        }
        ${action.why ? `<em>${escapeHtml(action.why)}</em>` : ""}
      </span>
      <span class="autonomy-action-side">
        ${
          charge
            ? `<span>${escapeHtml(charge)}</span>`
            : priceUnavailable
              ? '<span class="autonomy-price-unavailable">가격 미제공</span>'
              : ""
        }
        ${reconciled ? '<span class="autonomy-tag is-reconciled">forecast</span>' : ""}
        ${tag}
      </span>
    </li>`;
}

function renderAutonomyPersona(pid, row, compare, stories) {
  if (!row || typeof row !== "object") return "";
  const display = personaDisplay(pid);
  if (row.error) {
    return `
      <article class="autonomy-card is-error">
        <div class="autonomy-card-head">
          <strong title="${escapeHtml(pid)}">${escapeHtml(display)}</strong>
          <span class="status-chip failed">Error</span>
        </div>
        <p>${escapeHtml(row.error)}</p>
      </article>`;
  }

  const visit = row.visit || {};
  const summary = row.summary || {};
  const compareRow = compare[pid] || null;
  const story = stories[pid] || {};
  const actions = Array.isArray(row.log) ? row.log : [];
  const visible = actions.filter(
    (action) => !["move", "wait", "idle"].includes(action.act)
  );
  const timeline = visible.length ? visible : actions;
  const newKeys = new Set((compareRow?.new || []).map(compareKey));
  const cancelKeys = new Set((compareRow?.cancelled || []).map(compareKey));
  const stateLabel = visit.stay === true ? "숙박" : visit.stay === false ? "당일" : "미지정";
  const compareClass = compareRow?.cls || compareRow?.class || "";
  const spend = summary.spent_krw;
  const spendQualifier =
    summary.spend_basis === "llm_estimate_unverified" ? " · LLM 추정" : "";
  const spendLabel =
    typeof spend === "number"
      ? `${formatNumber(spend)}원${spendQualifier}`
      : summary.spend_basis === "price_unavailable"
        ? "가격 미제공"
        : "—";

  return `
    <article class="autonomy-card">
      <div class="autonomy-card-head">
        <div>
          <strong title="${escapeHtml(pid)}">${escapeHtml(display)}</strong>
          <span>${escapeHtml(stateLabel)} · ${escapeHtml(visit.building || "—")} · party ${formatNumber(visit.party_size)}</span>
        </div>
        <span class="status-chip ${summary.completed === false ? "failed" : "completed"}">
          ${summary.completed === false ? "Hold" : "Complete"}
        </span>
      </div>
      <div class="autonomy-card-meta">
        <span>${formatNumber(summary.n_actions ?? actions.length)} actions</span>
        <span>${escapeHtml(spendLabel)}</span>
      </div>
      ${
        compareClass
          ? `<div class="autonomy-compare">
              <strong>${escapeHtml(compareClass)}</strong>
              <span>새 ${formatNumber((compareRow?.new || []).length)} · 취소 ${formatNumber((compareRow?.cancelled || []).length)}</span>
              ${compareRow?.reason ? `<p>${escapeHtml(compareRow.reason)}</p>` : ""}
            </div>`
          : ""
      }
      ${story.keep_reason ? `<p class="autonomy-keep">${escapeHtml(story.keep_reason)}</p>` : ""}
      ${
        timeline.length
          ? `<details class="autonomy-timeline" open>
              <summary>Action timeline · ${formatNumber(timeline.length)}</summary>
              <ol>${timeline.map((action) => renderAutonomyAction(action, newKeys, cancelKeys)).join("")}</ol>
            </details>`
          : '<p class="muted small">No action log was returned.</p>'
      }
    </article>`;
}

function renderAutonomyForecastCase(label, forecast) {
  if (!forecast || typeof forecast !== "object") return "";
  const statuses = {
    estimated: "Estimate generated",
    no_supported_visits: "No visited venue has a structured handover menu.",
    llm_disabled: "LLM is disabled; menu quantities were not estimated.",
    failed: `Estimate failed: ${forecast.error || "unknown error"}`,
    missing_baseline: forecast.error || "Baseline action logs are missing.",
  };
  const totals = Array.isArray(forecast.sku_totals) ? forecast.sku_totals : [];
  const rows = totals
    .map(
      (row) => `
        <tr>
          <td>${escapeHtml(row.venue_label || row.venue_id || "—")}</td>
          <td>${escapeHtml(row.item_label || "—")}</td>
          <td class="numeric">${formatNumber(row.estimated_quantity)}</td>
          <td>${escapeHtml(row.billing_unit || "—")}</td>
        </tr>`
    )
    .join("");
  const uncovered = (Array.isArray(forecast.uncovered_visits) ? forecast.uncovered_visits : [])
    .map((row) => `${row.venue_id || "—"} ${row.time || ""}`.trim())
    .filter(Boolean);
  return `
    <div class="autonomy-forecast-case">
      <h4>${escapeHtml(label)} <span>${escapeHtml(statuses[forecast.status] || forecast.status || "unknown")}</span></h4>
      ${
        rows
          ? `<div class="table-wrap"><table>
              <thead><tr><th>Venue</th><th>Menu</th><th class="numeric">Estimated qty</th><th>Unit</th></tr></thead>
              <tbody>${rows}</tbody>
            </table></div>`
          : ""
      }
      ${uncovered.length ? `<p class="muted small">No menu source: ${escapeHtml(uncovered.join(", "))}</p>` : ""}
      ${forecast.error && forecast.status === "failed" ? `<p class="result-error">${escapeHtml(forecast.error)}</p>` : ""}
    </div>`;
}

function renderAutonomyForecast(forecast) {
  if (!forecast || typeof forecast !== "object") return "";
  const deltas = Array.isArray(forecast.sku_delta) ? forecast.sku_delta : [];
  const deltaRows = deltas
    .map(
      (row) => `
        <tr>
          <td>${escapeHtml(row.venue_label || row.venue_id || "—")}</td>
          <td>${escapeHtml(row.item_label || "—")}</td>
          <td class="numeric">${formatNumber(row.baseline_quantity)}</td>
          <td class="numeric">${formatNumber(row.current_quantity)}</td>
          <td class="numeric">${formatNumber(row.delta)}</td>
          <td>${escapeHtml(row.billing_unit || "—")}</td>
        </tr>`
    )
    .join("");
  return `
    <section class="autonomy-forecast">
      <p class="eyebrow">Menu consumption</p>
      <h3>Visited-venue quantity estimates</h3>
      <p class="muted small">Persona-based estimates, not POS sales. Only visited venues with matched handover menu items are estimated.</p>
      ${renderAutonomyForecastCase("Current run", forecast.current)}
      ${renderAutonomyForecastCase("No-intervention baseline", forecast.baseline)}
      ${
        deltaRows
          ? `<div class="autonomy-forecast-delta">
              <h4>Estimated quantity change · baseline → current</h4>
              <div class="table-wrap"><table>
                <thead><tr><th>Venue</th><th>Menu</th><th class="numeric">Baseline</th><th class="numeric">Current</th><th class="numeric">Δ</th><th>Unit</th></tr></thead>
                <tbody>${deltaRows}</tbody>
              </table></div>
            </div>`
          : ""
      }
    </section>`;
}

function renderAutonomyResult(result) {
  const personas = result.personas || {};
  const compare = result.compare || {};
  const stories = result.stories || {};
  const entries = Object.entries(personas);
  const intervention = result.intervention || {};
  const compareOn = Object.keys(compare).length > 0;
  const quality = result.data_quality || {};
  const conflicts = Array.isArray(quality.conflicts) ? quality.conflicts : [];
  const conflictList = conflicts
    .map((row) => `${row.persona_id ? personaDisplay(row.persona_id) : "—"}${row.venue_id ? ` · ${row.venue_id}` : ""}`)
    .join(", ");

  if (!entries.length) {
    $("autonomy-result").innerHTML =
      '<div class="empty-state"><span class="empty-mark">04</span><p>No persona result was returned.</p></div>';
    if (window.ScenarioMotion) window.ScenarioMotion.destroy($("autonomy-motion"));
    return;
  }

  const summary = [
    ["Mode", result.mode || "—"],
    ["Intervention", intervention.label || intervention.id || "—"],
    ["Compare", compareOn ? "on" : "off"],
    ["Engine", result.engine?.version || "—"],
    ["Backend", result.engine?.llm_backend || "—"],
    ["Inputs", result.inputs_sha ? String(result.inputs_sha).slice(0, 12) : "—"],
  ];

  $("autonomy-result").innerHTML = `
    <div class="autonomy-summary">
      ${summary
        .map(
          ([label, value]) => `
            <div>
              <span>${escapeHtml(label)}</span>
              <strong title="${escapeHtml(value)}">${escapeHtml(value)}</strong>
            </div>`
        )
        .join("")}
    </div>
    ${
      conflicts.length
        ? `<div class="autonomy-conflict" role="status">
            <strong>데이터 충돌 보정</strong>
            <span>${escapeHtml(
              `${conflicts.length}건의 LLM narrative를 공식 메뉴 forecast 기준으로 교체했습니다: ${conflictList}`
            )}</span>
          </div>`
        : ""
    }
    <div class="autonomy-cards">
      ${entries
        .map(([pid, row]) => renderAutonomyPersona(pid, row, compare, stories))
        .join("")}
    </div>`;
  $("autonomy-result").insertAdjacentHTML(
    "beforeend",
    renderAutonomyForecast(result.sales_forecast)
  );

  if (window.ScenarioMotion) window.ScenarioMotion.mountAutonomy($("autonomy-motion"), result);
}

async function runAutonomy(event) {
  event.preventDefault();
  if (state.autonomyRunning) return;

  setAutonomyError("");
  const personaIds = selectedAutonomyPersonaIds();
  if (personaIds.length < 1) {
    setAutonomyError("Select at least one persona.");
    return;
  }
  if (personaIds.length > 11) {
    setAutonomyError("Select at most eleven personas.");
    return;
  }

  const intervention = $("autonomy-intervention").value;
  const engine = $("autonomy-engine").value;
  const prompt = $("autonomy-prompt").value.trim();
  const seed = Number($("autonomy-seed").value);
  if (!prompt) {
    setAutonomyError("Enter a scenario prompt.");
    return;
  }
  if (!Number.isInteger(seed) || seed < 0 || seed > 9999) {
    setAutonomyError("Seed must be an integer from 0 to 9999.");
    return;
  }

  state.autonomyRunning = true;
  const button = $("autonomy-run");
  button.textContent = engine === "llm_react" ? "Running LLM ReAct…" : "Running autonomy day…";
  syncAutonomySelection();
  $("autonomy-status").textContent =
    engine === "llm_react" ? "Running Scenario World LLM ReAct…" : "Running HILLINK autonomy_v1…";
  $("autonomy-status").dataset.mode = "running";
  if (window.ScenarioMotion) window.ScenarioMotion.destroy($("autonomy-motion"));
  $("autonomy-result").innerHTML =
    `<div class="empty-state"><span class="empty-mark">04</span><p>Running the ${engine === "llm_react" ? "Scenario World LLM ReAct" : "HILLINK day"} engine…</p></div>`;

  try {
    const result = await fetchJson("/v1/autonomy", {
      method: "POST",
      body: JSON.stringify({
        persona_ids: personaIds,
        mode: personaIds.length === 1 ? "one" : "many",
        engine,
        prompt,
        intervention,
        compare: $("autonomy-compare").checked,
        seed,
      }),
    });
    renderAutonomyResult(result);
    $("autonomy-status").textContent = `Completed · ${result.mode || "one"} · ${result.intervention?.label || intervention}`;
    $("autonomy-status").dataset.mode = "ready";
  } catch (error) {
    setAutonomyError(error.message);
    $("autonomy-status").textContent = "Failed";
    $("autonomy-status").dataset.mode = "error";
    $("autonomy-result").innerHTML = `<div class="result-error">${escapeHtml(error.message)}</div>`;
  } finally {
    state.autonomyRunning = false;
    button.textContent = "Run autonomy day";
    syncAutonomySelection();
  }
}

function renderList(items) {
  if (!items?.length) return "<li>—</li>";
  return items.map((item) => `<li>${escapeHtml(item)}</li>`).join("");
}

function renderInterpretation(result) {
  const model = result.model ? ` · ${result.model}` : "";
  const readings = (result.persona_readings || [])
    .map(
      (reading) => `
        <div class="reading-item">
          <div class="reading-label">
            <strong title="${escapeHtml(reading.persona_id)}">${escapeHtml(personaDisplay(reading.persona_id))}</strong>
            <span>${escapeHtml(reading.ontology_label || reading.ontology_type || "—")}</span>
          </div>
          <p>${escapeHtml(reading.interpretation)}</p>
        </div>`
    )
    .join("");

  $("interpretation").innerHTML = `
    <div class="interpretation-head">
      <p class="eyebrow">Interpretation / ${escapeHtml(result.source)}${escapeHtml(model)}</p>
      <strong>${escapeHtml(result.language)} · ontology ${result.ontology_translation ? "translated" : "raw"}</strong>
    </div>
    <p class="interpretation-summary">${escapeHtml(result.summary)}</p>
    <div class="interpretation-grid">
      <div><h4>Signals</h4><ul>${renderList(result.signals)}</ul></div>
      <div><h4>Next validation</h4><ul>${renderList(result.next_validation)}</ul></div>
      <div><h4>Caveats</h4><ul>${renderList(result.caveats)}</ul></div>
    </div>
    <div class="reading-list">${readings}</div>`;
  $("interpretation").hidden = false;
}

async function interpretSimulation() {
  const record = state.currentRecord;
  if (!record || state.interpreting) return;

  const button = $("interpret-button");
  const panel = $("interpretation");
  state.interpreting = true;
  button.disabled = true;
  button.textContent = "Interpreting…";
  panel.hidden = false;
  panel.innerHTML =
    '<div class="empty-state"><span class="empty-mark">AI</span><p>Generating interpretation…</p></div>';

  try {
    const result = await fetchJson(
      `/v1/simulations/${encodeURIComponent(record.id)}/interpretation`,
      {
        method: "POST",
        body: JSON.stringify({
          language: "ko",
          translate_ontology: $("translate-ontology").checked,
        }),
      }
    );
    renderInterpretation(result);
  } catch (error) {
    panel.innerHTML = `<div class="result-error">${escapeHtml(error.message)}</div>`;
  } finally {
    state.interpreting = false;
    button.disabled = !state.currentRecord || state.currentRecord.status !== "completed";
    button.textContent = "Generate interpretation";
  }
}

function renderResult(record) {
  state.currentRecord = record;
  $("result-title").textContent = record.request?.name || "Simulation";
  renderMeta(record);
  renderPersonaTable(record);

  const interpretButton = $("interpret-button");
  interpretButton.disabled = record.status !== "completed";
  interpretButton.textContent = "Generate interpretation";
  $("interpretation").hidden = true;
  $("interpretation").innerHTML = "";

  const error = $("result-error");
  if (record.error) {
    error.textContent = record.error;
    error.hidden = false;
  } else {
    error.hidden = true;
    error.textContent = "";
  }

  $("report").innerHTML = renderMarkdown(record.report_markdown || "");

  if (window.ScenarioMotion) window.ScenarioMotion.mountVisit($("visit-motion"), record);
}

async function runSimulation(event) {
  event.preventDefault();
  if (state.running) return;

  setFormError("");
  const prompt = $("prompt").value.trim();
  const personaIds = selectedPersonaIds();
  const packageId = $("package").value;
  const product = state.products.find((item) => item.id === packageId);

  if (!prompt) {
    setFormError("Enter a scenario prompt before running.");
    $("prompt").focus();
    return;
  }
  if (personaIds.length < 1 || personaIds.length > 11) {
    setFormError("Select one to eleven personas.");
    return;
  }
  if (!product) {
    setFormError("Select a runnable package.");
    return;
  }

  state.running = true;
  const button = $("run-button");
  button.disabled = true;
  button.querySelector(".button-label").textContent = "Running simulation…";
  setRunStatus("running", "Running");
  $("result-title").textContent = "Simulation in progress";
  $("result-error").hidden = true;
  if (window.ScenarioMotion) window.ScenarioMotion.destroy($("visit-motion"));

  try {
    const record = await fetchJson("/v1/simulations", {
      method: "POST",
      body: JSON.stringify({
        name: "2026 Christmas package simulation",
        prompt,
        persona_ids: personaIds,
        package_id: packageId,
        start_date: $("start-date").value,
        building: product.building,
        seed: Number($("seed").value) || 0,
        judgment_mode: $("judgment-mode").value,
        include_ledger: $("include-ledger").checked,
      }),
    });
    renderResult(record);
    if (record.status === "completed") {
      setRunStatus("completed", "Completed");
    } else {
      setRunStatus("failed", "Failed");
    }
  } catch (error) {
    setRunStatus("failed", "Failed");
    setFormError(error.message);
    $("result-title").textContent = "Run failed";
    $("result-error").textContent = error.message;
    $("result-error").hidden = false;
  } finally {
    state.running = false;
    button.disabled = false;
    button.querySelector(".button-label").textContent = "Run simulation";
  }
}

async function loadDashboard() {
  setHealthPill("Connecting", "muted");
  try {
    const [health, personas, products, graph] = await Promise.all([
      fetchJson("/health"),
      fetchJson("/v1/personas"),
      fetchJson("/v1/products"),
      fetchJson("/v1/graph?limit=200"),
    ]);
    state.graph = graph;
    state.products = products;
    setHealthPill("API online", "online");
    renderStats(health.graph || graph.stats);
    renderProducts(products);
    renderPersonas(personas);
    renderGraph(graph);
    void loadAutonomyMeta();
  } catch (error) {
    setHealthPill("API offline", "offline");
    $("persona-list").innerHTML = '<p class="muted small">Persona data is unavailable.</p>';
    $("graph-summary").innerHTML = `<div class="empty-state"><span class="empty-mark">03</span><p>${escapeHtml(error.message)}</p></div>`;
    setFormError(`Dashboard load failed: ${error.message}`);
  }
}

$("simulation-form").addEventListener("submit", runSimulation);
$("interpret-button").addEventListener("click", interpretSimulation);
$("autonomy-form").addEventListener("submit", runAutonomy);
$("autonomy-intervention").addEventListener("change", syncAutonomyIntervention);
loadDashboard();
