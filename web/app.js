/* Frontend for the demo app. Every value shown comes from the backend, which
   gets it from Open Food Facts or the local category datasets. Nothing here
   invents a number, and missing data is rendered as "not available" rather
   than as zero -- a zero is a claim, and we often don't have one. */

const $ = (sel) => document.querySelector(sel);
const state = { product: null, goal: null, goals: [], categories: [], avoid: "" };

const NUTRIENT_LABELS = {
  "energy-kcal_100g": ["Energy", "kcal"],
  "sugars_100g": ["Sugar", "g"],
  "saturated-fat_100g": ["Saturated fat", "g"],
  "salt_100g": ["Salt", "g"],
  "sodium_100g": ["Sodium", "g"],
  "proteins_100g": ["Protein", "g"],
};

const QUALITY_NOTE = {
  energy_without_macros:
    "Reports real energy but every macronutrient is zero — those zeros look like placeholders, not measurements.",
  macros_exceed_stated_energy:
    "The nutrients listed add up to more energy than the product claims to contain.",
  all_reported_values_zero:
    "Every nutrient value is zero, which usually means the nutrition panel was never filled in.",
  salt_sodium_disagree:
    "Salt and sodium disagree (salt should be about 2.5× sodium), so at least one is wrong.",
};

const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function setStatus(el, msg, kind = "") {
  el.className = "status" + (kind ? " " + kind : "");
  el.innerHTML = kind === "busy" ? `<span class="spinner"></span>${esc(msg)}` : esc(msg);
}

async function api(path, options) {
  const res = await fetch(path, options);
  let body = null;
  try { body = await res.json(); } catch { /* non-JSON error page */ }
  if (!res.ok) throw new Error(body?.detail || `Request failed (HTTP ${res.status})`);
  return body;
}

/* ---------- step 1: lookup ---------- */

async function lookup(code) {
  const status = $("#lookup-status");
  $("#lookup-btn").disabled = true;
  setStatus(status, "Looking up Open Food Facts…", "busy");
  try {
    const p = await api(`/api/product/${encodeURIComponent(code)}`);
    state.product = p;
    setStatus(status, `Found in ${p.lookup_seconds}s.`);
    renderProduct(p);
    renderOptions(p);
    $("#step-product").classList.remove("hidden");
    $("#step-options").classList.remove("hidden");
    $("#step-results").classList.add("hidden");
    $("#step-product").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) {
    setStatus(status, e.message, "error");
    $("#step-product").classList.add("hidden");
    $("#step-options").classList.add("hidden");
    $("#step-results").classList.add("hidden");
  } finally {
    $("#lookup-btn").disabled = false;
  }
}

/* ---------- step 2: product ---------- */

function nutrientTiles(nutriments, quality) {
  return Object.entries(NUTRIENT_LABELS).map(([field, [label, unit]]) => {
    const v = nutriments[field];
    const suspect = quality?.fields?.[field] &&
                    quality.fields[field] !== "ok" && quality.fields[field] !== "missing";
    if (v === null || v === undefined) {
      return `<div><b>${label}</b><span class="na">not available</span></div>`;
    }
    return `<div><b>${label}</b>${v}${unit}${suspect ? " ⚠" : ""}</div>`;
  }).join("");
}

function qualityWarnings(quality) {
  if (!quality?.flags?.length) return "";
  const items = quality.flags
    .map((f) => `<li>${esc(QUALITY_NOTE[f] || f)}</li>`).join("");
  return `<div class="warn"><strong>Data quality warning.</strong>
    <ul style="margin:6px 0 0;padding-left:18px">${items}</ul>
    <div style="margin-top:6px">Values marked ⚠ are not trusted for ranking.</div></div>`;
}

function renderProduct(p) {
  const img = p.image_url
    ? `<img src="${esc(p.image_url)}" alt="${esc(p.product_name || "Product")}">`
    : `<img src="data:image/svg+xml;utf8,${encodeURIComponent(
        '<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128"><rect width="128" height="128" fill="%23f1f5f2"/><text x="64" y="68" font-size="11" fill="%235c6b62" text-anchor="middle" font-family="sans-serif">no image</text></svg>')}" alt="No image available">`;

  const tags = (p.ingredients_tags || []).slice(0, 14)
    .map((t) => `<span class="tag">${esc(String(t).replace(/^en:/, ""))}</span>`).join("");
  const allergens = (p.allergens_tags || [])
    .map((t) => `<span class="tag">${esc(String(t).replace(/^en:/, ""))}</span>`).join("");

  $("#product").innerHTML = `
    <div class="product">
      ${img}
      <div class="info">
        <h3>${esc(p.product_name || "(no product name recorded)")}</h3>
        <p class="brand">${esc(p.brands || "Brand not recorded")} · ${esc(p.code)}${
          p.quantity ? " · " + esc(p.quantity) : ""}</p>
        <div class="nutri">${nutrientTiles(p.nutriments, p.quality)}</div>
        ${qualityWarnings(p.quality)}
        ${p.ingredients_text
          ? `<div class="ingredients"><strong>Ingredients (${esc(p.lang || "?")}):</strong>\n${esc(p.ingredients_text)}</div>`
          : `<div class="warn">No ingredient text recorded for this product, so an
             ingredient cannot be confirmed absent from the text.</div>`}
        ${tags ? `<div class="tags"><span class="label">Ingredient tags</span>${tags}</div>` : ""}
        ${allergens ? `<div class="tags"><span class="label">Declared allergens</span>${allergens}</div>` : ""}
        <a class="srclink" href="${esc(p.source_url)}" target="_blank" rel="noopener">View on Open Food Facts ↗</a>
      </div>
    </div>`;
}

/* ---------- step 3: options ---------- */

function renderOptions(p) {
  // Ingredient suggestions come from the product's own tags, so the user
  // picks something actually present rather than typing a guess.
  const suggestions = [...new Set((p.ingredients_tags || [])
    .map((t) => String(t).replace(/^en:/, "").replace(/-/g, " "))
    .filter((t) => t.length > 2).slice(0, 10))];
  $("#ingredient-chips").innerHTML = suggestions
    .map((s) => `<button type="button" class="chip" aria-pressed="false" data-ing="${esc(s)}">${esc(s)}</button>`)
    .join("") || `<span class="hint">No ingredient tags — type one below.</span>`;

  $("#goals").innerHTML = state.goals.map((g) => `
    <button type="button" class="goal" role="radio" aria-checked="${state.goal === g.id}" data-goal="${esc(g.id)}">
      ${esc(g.label)}<small>Ranked by ${esc(g.driver_label)} · ${esc(g.source)} (${g.daily_budget_g}g/day)</small>
    </button>`).join("");

  const matched = p.matched_categories || [];
  const options = matched.length ? matched : state.categories;
  $("#category").innerHTML = options
    .map((c) => `<option value="${esc(c.id)}">${esc(c.label)} (${c.products.toLocaleString()} products)</option>`)
    .join("");
  $("#category-hint").textContent = matched.length
    ? `Matched to ${matched.length === 1 ? "this category" : "these categories"} from the product's own tags.`
    : `This product's category isn't among the ${state.categories.length} built locally, so alternatives would come from an unrelated set. Pick the closest, or build its category first.`;
}

function updateVerdict() {
  const el = $("#ingredient-verdict");
  const avoid = state.avoid.trim();
  if (!avoid || !state.product) { el.innerHTML = ""; return; }
  el.innerHTML = `<span class="spinner"></span>Checking…`;
  api(`/api/ingredient-check?code=${encodeURIComponent(state.product.code)}&avoid=${encodeURIComponent(avoid)}`)
    .then((r) => {
      const words = { present: "Detected in this product", absent: "Not detected",
                      unknown: "Cannot determine" };
      el.innerHTML = `<span class="pill ${r.status}">${words[r.status]}</span>${esc(r.detail)}`;
    })
    .catch((e) => { el.innerHTML = `<span class="pill unknown">Check failed</span>${esc(e.message)}`; });
}

/* ---------- step 4: results ---------- */

async function getRecommendations() {
  const status = $("#recommend-status");
  if (!state.goal) { setStatus(status, "Choose a health goal first.", "error"); return; }
  $("#recommend-btn").disabled = true;
  setStatus(status, "Searching local category data…", "busy");
  try {
    const data = await api("/api/recommend", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        code: state.product.code, category: $("#category").value,
        goal: state.goal, avoid_ingredient: state.avoid.trim(), top_n: 5,
      }),
    });
    setStatus(status, "");
    renderResults(data);
    $("#step-results").classList.remove("hidden");
    $("#step-results").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) {
    setStatus(status, e.message, "error");
    $("#step-results").classList.add("hidden");
  } finally {
    $("#recommend-btn").disabled = false;
  }
}

function renderResults(data) {
  const o = data.original;
  const origVal = o.driver_value === null ? "not available" : `${o.driver_value}g`;
  $("#results-meta").innerHTML =
    `Ranked by <strong>${esc(data.driver_label)}</strong> per 100g, lowest first, among
     <code>${data.category.searched.toLocaleString()}</code> products in
     ${esc(data.category.label)}. Your product: <strong>${origVal}</strong>
     <span class="band ${o.driver_band}">${o.driver_band}</span>.
     Target used: ${esc(data.daily_budget_source)} (${data.daily_budget_g}g/day).`;

  if (!data.results.length) {
    $("#results").innerHTML = `<div class="empty"><strong>No alternative met the criteria.</strong><br>
      Nothing in this category both excludes that ingredient and has a
      trustworthy ${esc(data.driver_label)} value. Nothing is shown rather than
      offering a weaker match.</div>`;
    return;
  }

  $("#results").innerHTML = data.results.map(resultCard).join("")
    + demotedPanel(data);
}

/* Candidates good for the chosen goal but risky on another nutrient sort
   below every clean one, so with thousands of candidates they never reach
   the visible list. Summarising them here is the only way a user learns
   they exist -- and the count is often the most informative thing on the
   screen: for butter scanned against blood pressure, 2,428 alternatives
   are held back for saturated fat. */
function demotedPanel(data) {
  const d = data.demoted;
  if (!d || !d.total) return "";
  const reasons = Object.entries(d.reasons)
    .map(([why, n]) => `<li>${esc(why)} — <strong>${n.toLocaleString()}</strong></li>`)
    .join("");
  const examples = d.examples.length
    ? `<div class="demoted-examples">
         <p class="hint">The closest of them, shown only so you can see what was held back:</p>
         ${d.examples.map(resultCard).join("")}
       </div>`
    : "";
  return `
    <details class="demoted">
      <summary><strong>${d.total.toLocaleString()}</strong> other
        ${d.total === 1 ? "alternative was" : "alternatives were"} ranked lower
        because of a nutrient your goal does not cover</summary>
      <div class="demoted-body">
        <ul class="demoted-reasons">${reasons}</ul>
        <p class="hint">These are still valid answers for
          <strong>${esc(data.goal)}</strong>. They are placed last, not removed,
          because the problem lies outside the goal you selected.</p>
        ${examples}
      </div>
    </details>`;
}

/* Thresholds are per 100 g because that is where the guideline conversions
   are defined, but nobody eats 100 g of oil. Showing the labelled serving
   beside it costs nothing and stops the headline number being read as a
   portion. Absent for most products -- OFF often records no serving. */
function servingLine(r, driverField) {
  const s = r.serving;
  if (!s) return "";
  const v = s.nutriments[driverField];
  if (v === null || v === undefined) return "";
  const label = s.label ? esc(s.label) : `${s.grams}g`;
  return `<div class="per serving" title="Shown for scale only. Ranking and the health bands use the per-100g figure.">${v}g per serving (${label})</div>`;
}

function resultCard(r) {
  {
    const reasons = r.reasons.map((x) => {
      // WARNING lines flag a nutrient outside the selected goal; CAVEAT
      // lines flag uncertainty in the goal's own evidence. Different
      // problems, so they are styled differently.
      const kind = /^WARNING/.test(x) ? "offgoal" : /^CAVEAT/.test(x) ? "caveat" : "";
      return `<li class="${kind}">${esc(x)}</li>`;
    }).join("");
    const delta = r.improvement_pct === null ? ""
      : `<div class="delta">${r.improvement_pct >= 0 ? "↓" : "↑"} ${Math.abs(r.improvement_pct).toFixed(0)}% vs yours</div>`;
    const evidence = r.verified_by === "tags"
      ? "Checked against language-independent ingredient tags."
      : "Checked against raw ingredient text only (English match).";
    const taste = r.taste_similarity === null || r.taste_similarity === undefined ? ""
      : `<span class="taste" title="Ingredient overlap with your product. Only used to choose between equally healthy options — it never overrides the health ranking.">
           ${Math.round(r.taste_similarity * 100)}% ingredient match</span>`;
    // These candidates are good for the stated goal but risky on another
    // nutrient, so they are ranked last and labelled rather than hidden.
    const offGoal = r.has_off_goal_risk
      ? `<div class="offgoal-badge" title="Good for your goal, but there is a problem on a nutrient your goal does not cover. Shown after the alternatives without this problem.">
           ⚠ ${r.off_goal_risks.map((w) => esc(
                w.kind === "high" ? `high in ${w.label}` : `${w.label} unverifiable`)).join(" · ")}
         </div>`
      : "";
    return `
      <article class="result${r.has_off_goal_risk ? " has-offgoal" : ""}">
        <header>
          <div>
            <h4>${esc(r.product_name || "(no name recorded)")}
              <span class="band ${r.driver_band}">${r.driver_band}</span></h4>
            <div class="brand">${esc(r.brands || "Brand not recorded")} · ${esc(r.code)}</div>
            ${offGoal}
            ${taste}
          </div>
          <div class="value">
            <div class="num">${r.driver_value === null ? "n/a" : r.driver_value + "g"}</div>
            <div class="per">per 100g</div>
            ${servingLine(r, data.driver_field)}
            ${delta}
          </div>
        </header>
        <ul class="reasons">${reasons}</ul>
        ${qualityWarnings(r.quality)}
        <p class="hint">${esc(evidence)}</p>
        <a class="srclink" href="${esc(r.source_url)}" target="_blank" rel="noopener">View on Open Food Facts ↗</a>
      </article>`;
  }
}

/* ---------- wiring ---------- */

document.addEventListener("DOMContentLoaded", async () => {
  $("#lookup-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const code = $("#barcode").value.trim();
    if (code) lookup(code);
  });

  document.querySelectorAll("[data-sample]").forEach((b) =>
    b.addEventListener("click", () => {
      $("#barcode").value = b.dataset.sample;
      lookup(b.dataset.sample);
    }));

  $("#ingredient-chips").addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip) return;
    const on = chip.getAttribute("aria-pressed") === "true";
    document.querySelectorAll(".chip").forEach((c) => c.setAttribute("aria-pressed", "false"));
    chip.setAttribute("aria-pressed", String(!on));
    state.avoid = on ? "" : chip.dataset.ing;
    $("#avoid").value = state.avoid;
    updateVerdict();
  });

  let typingTimer;
  $("#avoid").addEventListener("input", (e) => {
    state.avoid = e.target.value;
    document.querySelectorAll(".chip").forEach((c) => c.setAttribute("aria-pressed", "false"));
    clearTimeout(typingTimer);
    typingTimer = setTimeout(updateVerdict, 450);
  });

  $("#goals").addEventListener("click", (e) => {
    const btn = e.target.closest(".goal");
    if (!btn) return;
    state.goal = btn.dataset.goal;
    document.querySelectorAll(".goal").forEach((g) =>
      g.setAttribute("aria-checked", String(g.dataset.goal === state.goal)));
  });

  $("#recommend-btn").addEventListener("click", getRecommendations);

  try {
    const [g, c] = await Promise.all([api("/api/goals"), api("/api/categories")]);
    state.goals = g.goals;
    state.categories = c.categories;
  } catch {
    setStatus($("#lookup-status"), "Could not reach the backend. Is the server running?", "error");
  }
});
