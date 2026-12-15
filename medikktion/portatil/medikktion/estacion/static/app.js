// Medikktion · estación de lectura. Sin librerías: el portátil puede no tener internet.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// 9876.5 → "9.876,5"
function num(v, d = 1) {
  if (v === null || v === undefined || isNaN(v)) return "—";
  return Number(v).toLocaleString("es-ES", { minimumFractionDigits: d, maximumFractionDigits: d, useGrouping: "always" });
}
const eur = (a, b) => `${num(a, 0)} – ${num(b, 0)} €`;

// Unidades de taller y rangos (los mismos que la app del móvil).
// [etiqueta, unidad, factor, decimales, mín, máx, normal desde, normal hasta, ¿lo bajo es alarma?]
const MEASURES = {
  rpm: ["Régimen motor", "rpm", 1, 0, 0, 2500, 650, 2250],
  oil_pressure_kpa: ["Presión de aceite", "bar", 0.01, 2, 0, 7, 2.5, 6.5],
  coolant_c: ["Refrigerante", "°C", 1, 2, 20, 120, 70, 100, false],
  oil_temp_c: ["Aceite motor", "°C", 1, 2, 20, 130, 60, 115, false],
  hyd_oil_temp_c: ["Aceite hidráulico", "°C", 1, 2, 10, 110, 30, 85, false],
  trans_oil_temp_c: ["Aceite transmisión", "°C", 1, 2, 10, 130, 40, 105, false],
  boost_kpa: ["Sobrealimentación", "bar", 0.01, 2, 0, 3, null, null],
  fuel_rate_lh: ["Consumo", "L/h", 1, 1, 0, 70, null, null],
  battery_v: ["Tensión batería", "V", 1, 2, 18, 32, 24.5, 29.5],
  fuel_level_pct: ["Combustible", "%", 1, 1, 0, 100, 12, null],
  def_level_pct: ["AdBlue", "%", 1, 1, 0, 100, 12, null],
  torque_pct: ["Par motor", "%", 1, 0, 0, 100, null, null],
  pump1_bar: ["Presión bomba 1", "bar", 1, 0, 0, 420, null, null],
  pump2_bar: ["Presión bomba 2", "bar", 1, 0, 0, 420, null, null],
  pilot_bar: ["Presión de pilotaje", "bar", 1, 1, 0, 60, null, null],
};

const KIND = { active: "activa", emissions: "activa · emisiones", pending: "pendiente", permanent: "permanente",
  emissions_prev: "emisiones anterior", history: "histórica", prueba: "prueba de bombas" };
let S = null;               // último estado del servidor
let mode = "maquina";
let firstLoad = true;
const shown = {};           // valores mostrados (para que se deslicen, no salten)
const target = {};

// ─────────────────────────────────────────── comunicación
async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  return r.json();
}

async function poll() {
  try {
    S = await api("/api/estado");
    render();
  } catch (e) {
    $("#status-line").textContent = "Sin respuesta del programa. ¿Se ha cerrado?";
  }
  setTimeout(poll, 1000);
}

// ─────────────────────────────────────────── formulario
let readersSig = "";
function fillReaders() {
  const sigNow = JSON.stringify([S.readers, S.adapters]);
  if (sigNow === readersSig) return;
  readersSig = sigNow;
  const lec = $("#f-lector");
  const cur = lec.value;
  const simple = (S.readers || []).map((r) => `<option value="${esc(r.id)}" data-simple="1">${esc(r.nombre)}</option>`).join("");
  const rp = S.adapters.flatMap((a) => (a.devices.length ? a.devices : [{ id: 1, description: "" }]).map((d) =>
    `<option value="rp1210:${esc(a.api)}" data-dev="${d.id}">${esc(a.vendor)}${d.description ? " · " + esc(d.description) : ""}</option>`)).join("");
  lec.innerHTML = (simple ? `<optgroup label="Lectores USB">${simple}</optgroup>` : "") +
    (rp ? `<optgroup label="Lectores RP1210">${rp}</optgroup>` : "");
  if (cur && [...lec.options].some((o) => o.value === cur)) lec.value = cur;
  $("#no-lector").hidden = lec.options.length > 0;
  readerChanged();
}

function readerChanged() {
  const opt = $("#f-lector").selectedOptions[0];
  const simple = !!(opt && opt.dataset.simple);
  $("#simple-opts").hidden = !simple;
  $("#rp-opts").hidden = simple;
  $("#probe").hidden = true;
}

function fillSelects() {
  fillReaders();
  $("#f-clase").innerHTML = Object.entries(S.classes).map(([k, v]) =>
    `<option value="${k}"${k === "generica" ? " selected" : ""}>${esc(v)}</option>`).join("");
  $("#f-escenario").innerHTML = Object.entries(S.scenarios).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
  fillRecordings();
  if (!S.adapters.length && !(S.readers || []).length && firstLoad) setMode("demo");
}

function fillRecordings() {
  const sel = $("#f-archivo");
  const cur = sel.value;
  sel.innerHTML = S.recordings.map((r) => `<option value="${esc(r.name)}">${esc(r.name)} · ${num(r.mb, 1)} MB</option>`).join("");
  if (cur) sel.value = cur;
  $("#no-rec").hidden = S.recordings.length > 0;
}

function setMode(m) {
  mode = m;
  $$("#modes button").forEach((b) => b.classList.toggle("on", b.dataset.mode === m));
  $$("fieldset[data-for]").forEach((f) => (f.hidden = !f.dataset.for.split(" ").includes(m)));
  $$("[data-hide]").forEach((el) => (el.hidden = el.dataset.hide.split(" ").includes(m)));
}

function segValue(name) {
  const b = $(`.seg[data-name="${name}"] button.on`);
  return b ? b.dataset.v : null;
}

function formData() {
  const f = $("#form");
  const opt = $("#f-lector").selectedOptions[0];
  return {
    modo: mode,
    lector: f.lector.value, dispositivo: opt ? opt.dataset.dev : 1,
    bitrate: parseInt(segValue("bitrate")) || 0,
    solo_escuchar: $("#f-escuchar").getAttribute("aria-pressed") === "true",
    visita: f.visita.value.trim(),
    protocolo: segValue("protocolo"), sin_uds: segValue("uds") === "0",
    puerto: f.puerto.value.trim(),
    marca: f.marca.value.trim(), modelo: f.modelo.value.trim(), serie_placa: f.serie_placa.value.trim(),
    anio: parseInt(f.anio.value) || null, horas_cuadro: parseFloat(f.horas_cuadro.value.replace(",", ".")) || null,
    km_cuadro: parseFloat(f.km_cuadro.value.replace(",", ".")) || null,
    km_viaje: parseFloat(f.km_viaje.value.replace(",", ".")) || 0,
    precio: parseFloat(f.precio.value.replace(/\./g, "").replace(",", ".")) || null,
    escenario: f.escenario.value, archivo: f.archivo.value, velocidad: segValue("velocidad"),
    clase: f.clase.value, ubicacion: f.ubicacion.value.trim(),
    grabar: $("#f-grabar").getAttribute("aria-pressed") === "true",
    precios: $("#f-precios").getAttribute("aria-pressed") === "true",
  };
}

async function go() {
  if (S && S.running) {
    $("#go").disabled = true;
    await api("/api/parar", {});
    return;
  }
  const d = formData();
  if (d.modo === "maquina" && !d.lector) return note("Elija un lector.");
  if (d.modo === "reproducir" && !d.archivo) return note("No hay grabaciones para reproducir.");
  $("#go").disabled = true;
  const r = await api("/api/iniciar", d);
  if (!r.ok) note(r.error);
}

function note(t) {
  $("#status-line").textContent = t;
}

// ─────────────────────────────────────────── pintar
function render() {
  if (firstLoad) {
    fillSelects();
    $("#f-precios").setAttribute("aria-pressed", S.show_prices_default === false ? "false" : "true");
    firstLoad = false;
  } else if (!S.running) {
    fillRecordings();
    fillReaders();
  }
  $("#operator").textContent = S.operator ? `Puesto de ${S.operator}` : "";
  const t = new Date();
  $("#clock").textContent = t.toLocaleTimeString("es-ES");

  // Lámparas
  const snap = S.snapshot;
  const frames = snap ? snap.summary.frames : 0;
  lamp("#l-lector", S.running ? "on" : (S.adapters.length ? "" : ""));
  lamp("#l-bus", S.running && frames > 0 ? "ok" : (S.running ? "warn" : ""));
  const c = S.connection;
  lamp("#l-nube", !S.firebase ? "" : (S.running ? (c && c.online ? "ok" : "warn") : "ok"));
  lamp("#l-rec", snap && snap.recording && snap.recording.active ? "rec" : "");

  // Botón
  const g = $("#go");
  g.disabled = false;
  g.classList.toggle("stop", S.running);
  g.querySelector("span").textContent = S.running ? "Parar lectura" : "Empezar lectura";
  $("#form").querySelectorAll("input, select, button").forEach((el) => (el.disabled = S.running));
  $$("#modes button").forEach((b) => (b.disabled = S.running));

  // Sistema
  const d = S.disk;
  $("#sys").innerHTML = `
    <dt>Nube (Firebase)</dt><dd class="${S.firebase ? "yes" : "no"}">${S.firebase ? "configurada" : "sin configurar"}</dd>
    <dt>Correo (Hostinger)</dt><dd class="${S.gmail ? "yes" : "no"}">${S.gmail ? "configurado" : "sin configurar"}</dd>
    <dt>Empresa en los informes</dt><dd><a id="emp-edit" title="Cambiar">${esc((S.empresa && S.empresa.nombre) || "Medikktion")}${S.empresa && S.empresa.telefono ? " · " + esc(S.empresa.telefono) : ""}</a></dd>
    <dt>Pendientes de subir</dt><dd class="${d.pending ? "no" : ""}">${d.pending}</dd>
    <dt>Espacio usado</dt><dd>${num(d.mb, 1)} MB</dd>`;

  const ee = $("#emp-edit");
  if (ee) ee.onclick = async () => {
    const e = S.empresa || {};
    const nombre = prompt("Nombre de tu empresa (sale en la cabecera de los informes):", e.nombre || "Medikktion");
    if (nombre === null) return;
    const telefono = prompt("Teléfono para los informes (vacío = ninguno):", e.telefono || "");
    if (telefono === null) return;
    const r = await api("/api/empresa", { nombre, telefono });
    note(r.ok ? "Guardado. Los próximos informes saldrán con estos datos." : r.error);
  };

  // Registro
  $("#status-line").textContent = S.running ? S.status_line : (S.error ? "ERROR: " + S.error : "");
  const log = $("#log");
  const atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 4;
  log.innerHTML = S.log.map((l) => `<li class="${/ERROR|No se pudo/.test(l.text) ? "err" : ""}"><span>${l.t}</span>${esc(l.text)}</li>`).join("");
  if (atBottom) log.scrollTop = log.scrollHeight;

  S.running && snap ? renderReading(snap) : renderIdle();
}

function lamp(sel, cls) {
  const el = $(sel);
  el.className = "lamp" + (cls ? " " + cls : "");
}

function verdictTag(v) {
  return { ok: ["Íntegro", "t-ok"], sospechoso: ["Dudoso", "t-warn"], manipulado: ["Alterado", "t-bad"] }[v] || ["Sin datos", "t-dim"];
}
const healthCls = (h) => (h == null ? "t-dim" : h >= 85 ? "t-ok" : h >= 40 ? "t-warn" : "t-bad");

function renderIdle() {
  const main = $("#main");
  if (main.dataset.view === "idle" && main.dataset.sig === sig()) return;
  main.dataset.view = "idle";
  main.dataset.sig = sig();
  const last = S.last;
  const book = S.logbook;
  main.innerHTML = `
    <div class="idle-head">
      <div><p>${new Date().toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "long" })}</p>
        <h1>Libro de lecturas</h1></div>
      <p>${book.length ? `${book.length} lecturas guardadas en este portátil` : ""}
        ${book.some((r) => r.simulated) ? `<br><a class="del-all" data-delsim>Borrar todas las pruebas</a>` : ""}</p>
    </div>
    ${last ? `<div class="banner"><b>ÚLTIMA LECTURA</b><span>${esc(last.machine.brand_name?.split(" (")[0] || "")} ${esc(last.machine.model || "")}
       · ${last.summary.active_dtcs} averías activas · índice ${last.health?.score ?? "—"} · ${esc(last.tamper.label || "")}</span></div>` : ""}
    ${book.length ? `
    <div class="sendbar">
      <span id="pick-n">Marque las lecturas que quiere enviar</span>
      ${visits(book).length ? `<select id="pick-visit"><option value="">Elegir una visita…</option>
        ${visits(book).map((v) => `<option>${esc(v)}</option>`).join("")}</select>` : ""}
      <input id="send-to" placeholder="Email del cliente">
      <select id="send-lang" style="width:70px"><option value="es">ES</option><option value="en">EN</option></select>
      <button class="pump-go" id="send-go">Enviar</button>
    </div>
    <table class="book">
      <thead><tr><th></th><th>Fecha</th><th>Máquina</th><th>Nº de serie</th><th>Lugar</th><th>Averías</th><th>Índice</th><th>Horómetro</th><th></th><th></th></tr></thead>
      <tbody>${book.map((r) => {
        const [vt, vc] = verdictTag(r.tamper);
        return `<tr>
          <td><input type="checkbox" class="pick" data-id="${esc(r.id)}" aria-label="Elegir"></td>
          <td class="num">${esc(r.when)}</td>
          <td class="m"><b>${esc(r.brand)} ${esc(r.model)}</b><span>${[r.simulated ? "prueba" : "", r.visit].filter(Boolean).map(esc).join(" · ")}</span></td>
          <td class="num">${esc(r.serial)}</td>
          <td>${esc(r.location)}</td>
          <td class="num ${r.active ? "t-warn" : "t-ok"}">${r.active}</td>
          <td class="num ${healthCls(r.health)}">${r.health ?? "—"}</td>
          <td><span class="tag ${vc}">${vt}</span></td>
          <td>${r.pdf ? `<a data-pdf="${esc(r.id)}.pdf">Informe PDF</a>` : ""}</td>
          <td><a class="del" data-rm="${esc(r.id)}" title="Borrar esta lectura">Borrar</a></td></tr>`;
      }).join("")}</tbody>
    </table>` : `<p class="empty">Todavía no hay lecturas en este portátil. Conecte el lector a la máquina, elija el lector y pulse
      <b>Empezar lectura</b>. Para ver cómo funciona sin máquina, use el modo <b>Prueba</b>.</p>`}`;
  $$("[data-pdf]", main).forEach((a) => (a.onclick = () => api("/api/abrir", { que: "pdf", nombre: a.dataset.pdf })));
  const remove = async (ids, what) => {
    if (!confirm(`¿Borrar ${what}?\n\nSe borra del portátil (datos e informe PDF) y de la app. No se puede deshacer.`)) return;
    const r = await api("/api/borrar", { ids });
    note(r && r.ok ? (r.deleted > 1 ? `Borradas ${r.deleted} lecturas.` : "Lectura borrada.") : (r && r.error) || "No se pudo borrar.");
    main.dataset.sig = "";
  };
  $$("[data-rm]", main).forEach((a) => (a.onclick = () => {
    const r = book.find((x) => x.id === a.dataset.rm);
    remove([a.dataset.rm], r ? `la lectura de ${(r.brand + " " + r.model).trim()} del ${r.when}` : "esta lectura");
  }));
  const picked = () => $$(".pick", main).filter((c) => c.checked).map((c) => c.dataset.id);
  const count = () => {
    const n = picked().length;
    $("#pick-n").textContent = n === 0 ? "Marque las lecturas que quiere enviar"
      : n === 1 ? "1 lectura: se envía su informe" : `${n} lecturas: resumen de la visita + un informe por máquina`;
  };
  $$(".pick", main).forEach((c) => (c.onchange = count));
  const pv = $("#pick-visit", main);
  if (pv) pv.onchange = () => {
    $$(".pick", main).forEach((c) => (c.checked = !!pv.value && book.find((r) => r.id === c.dataset.id)?.visit === pv.value));
    count();
  };
  const sendGo = $("#send-go", main);
  if (sendGo) sendGo.onclick = async () => {
    const ids = picked();
    if (!ids.length) return note("Marque al menos una lectura.");
    const to = $("#send-to").value.split(/[,; ]+/).filter((x) => x.includes("@"));
    if (!to.length) return note("Escriba el email del cliente.");
    const r = await api("/api/enviar", { ids, destinatarios: to, idioma: $("#send-lang").value });
    note(r.ok ? "Preparando y enviando…" : r.error);
  };
  const all = $("[data-delsim]", main);
  if (all) all.onclick = () => {
    const ids = book.filter((r) => r.simulated).map((r) => r.id);
    remove(ids, `las ${ids.length} lecturas de prueba`);
  };
}

const visits = (book) => [...new Set(book.map((r) => r.visit).filter(Boolean))];

function sig() {
  return JSON.stringify([S.logbook.map((r) => r.id), S.last && S.last.session_id]);
}

function renderReading(s) {
  const main = $("#main");
  if (main.dataset.view !== "reading" || main.dataset.sid !== s.session_id) {
    main.dataset.view = "reading";
    main.dataset.sid = s.session_id;
    main.innerHTML = readingSkeleton(s);
    $("#prices-sw").onclick = () => {
      const on = $("#prices-sw").getAttribute("aria-pressed") !== "true";
      $("#prices-sw").setAttribute("aria-pressed", on ? "true" : "false");
      api("/api/precios", { mostrar: on });
    };
    $("#rec-sw").onclick = () => {
      const on = $("#rec-sw").getAttribute("aria-pressed") !== "true";
      api("/api/grabar", { activo: on });
    };
    $("#mail-go").onclick = async () => {
      const to = $("#mail-to").value.split(/[,; ]+/).filter((x) => x.includes("@"));
      if (!to.length) return note("Escriba el email del cliente.");
      await api("/api/informe", { destinatarios: to, idioma: $("#mail-lang").value });
      note("Preparando el informe…");
    };
  }
  const m = s.machine;
  $("#m-brand").textContent = (m.brand_name || "").split(" (")[0] || "Máquina";
  $("#m-model").textContent = m.model || "sin identificar";
  $("#m-meta").innerHTML = `${esc(m.machine_class_label || "")} · nº <span class="mono-num">${esc(m.serial || "—")}</span>
    ${s.protocols.length ? " · " + esc(s.protocols.join(" + ")) : ""}`;
  const secs = Math.floor((Date.now() / 1000) - S.started);
  const online = !S.connection || S.connection.online;
  const r = $("#m-reading");
  r.classList.toggle("off", !online);
  r.lastElementChild.textContent = `${online ? "LEYENDO" : "SIN CONEXIÓN · GUARDANDO EN EL PORTÁTIL"} · ${hms(secs)}`;
  const h = s.health || {};
  $("#m-index").className = "v " + healthCls(h.score);
  $("#m-index").textContent = h.score ?? "—";
  $("#m-index-l").className = "l " + healthCls(h.score);
  $("#m-index-l").textContent = (h.label || "").toUpperCase();

  const [vt, vc] = verdictTag(s.tamper.verdict);
  $("#counters").innerHTML = `
    <div><span>TRAMAS</span><b class="mono-num">${num(s.summary.frames, 0)}</b></div>
    <div><span>CENTRALITAS</span><b>${s.summary.ecus}</b></div>
    <div><span>ACTIVAS</span><b class="${s.summary.active_dtcs ? "t-warn" : "t-ok"}">${s.summary.active_dtcs}</b></div>
    <div><span>HISTÓRICAS</span><b>${s.summary.history_dtcs}</b></div>
    <div><span>HORÓMETRO</span><b>${num(s.tamper.reported_hours, 0)}<small style="font-size:13px;color:var(--text3)"> h</small></b>
      <span class="tag ${vc}" style="margin:4px 0 0">${vt}${s.tamper.estimated_real_hours ? " · real ≈ " + num(s.tamper.estimated_real_hours, 0) + " h" : ""}</span></div>`;

  // Valores en vivo (las filas se crean una vez; los números se deslizan)
  const box = $("#live");
  for (const [k, p] of Object.entries(s.live)) {
    const M = MEASURES[k];
    if (!M) continue;
    let row = box.querySelector(`[data-k="${k}"]`);
    if (!row) {
      row = document.createElement("div");
      row.className = "live-row";
      row.dataset.k = k;
      const lo = M[6] != null ? pct(M, M[6]) : null, hi = M[7] != null ? pct(M, M[7]) : null;
      row.innerHTML = `<span class="lbl">${M[0]}</span><span class="val"><em></em><small>${M[1]}</small></span>
        <div class="bar"><i></i>${lo != null ? `<s style="left:${lo}%"></s>` : ""}${hi != null ? `<s style="left:${hi}%"></s>` : ""}</div>`;
      box.appendChild(row);
      shown[k] = p.value * M[2];
    }
    target[k] = p.value * M[2];
  }

  const u = s.usage || {};
  const idBy = m.identified_by === "placa" ? "por la placa" : m.identified_by === "centralita" ? "por la centralita" : "sin identificar";
  $("#usage").innerHTML = `
    <div><span>VIN</span><b>${esc(m.vin || "—")}</b></div>
    <div><span>IDENTIFICADA</span><b>${idBy}</b></div>
    <div><span>RALENTÍ</span><b>${u.idle_pct != null ? num(u.idle_pct, 0) + " % de su vida" : "—"}</b></div>
    <div><span>CONSUMO MEDIO</span><b>${u.fuel_per_hour != null ? num(u.fuel_per_hour, 1) + " L/h" : "—"}${u.hours_per_year ? " · " + num(u.hours_per_year, 0) + " h/año" : ""}</b></div>
    <div><span>ÚLTIMO BORRADO</span><b>${u.cleared_min != null ? "hace " + num(u.cleared_min / 60, u.cleared_min < 600 ? 1 : 0) + " h" : "—"}</b></div>`;
  $("#evid").innerHTML = [...(s.tamper.evidence || []), ...(s.mods || [])].map((e) => `
    <div class="evid-row"><i style="background:${e.level === "ok" ? "var(--green)" : e.level === "alta" ? "var(--red)" : "var(--amber)"}"></i>
      <div><b>${esc(e.title)}</b><p>${esc(e.detail)}</p></div></div>`).join("");

  const money = s.show_prices !== false;
  const b = s.purchase || {};
  if (b.verdict && !money) {
    $("#buy").innerHTML = `
      <div class="buy-v" style="color:${{ comprar: "var(--green)", negociar: "var(--amber)", no_comprar: "var(--red)" }[b.verdict]}">${esc(b.label)}</div>
      <div><span>HORAS OCULTAS</span><b>${b.hidden_hours ? num(b.hidden_hours, 0) + " h" : "ninguna"}</b></div>
      <div><span>PRECIOS</span><b class="t-dim">ocultos para este cliente</b></div>`;
  } else if (b.verdict) {
    const col = { comprar: "var(--green)", negociar: "var(--amber)", no_comprar: "var(--red)" }[b.verdict];
    $("#buy").innerHTML = `
      <div class="buy-v" style="color:${col}">${esc(b.label)}</div>
      <div><span>DEJARLA A PUNTO</span><b>${eur(b.ready_min_eur, b.ready_max_eur)}</b></div>
      <div><span>HORAS OCULTAS</span><b>${b.hidden_hours ? num(b.hidden_hours, 0) + " h · " + num(b.hidden_hours_value_eur, 0) + " €" : "ninguna"}</b></div>
      <div><span>REBAJA RECOMENDADA</span><b style="color:var(--yellow)">${num(b.recommended_discount_eur, 0)} €</b></div>
      <div><span>${b.asking_price_eur ? "OFERTA MÁXIMA" : "TARIFA"}</span><b>${b.asking_price_eur ? num(b.max_offer_eur, 0) + " €"
        : num(s.pricing?.rate, 0) + " €/h · " + esc(s.pricing?.country_name || "")}</b></div>`;
  }

  renderCompra(s);

  const faults = s.dtcs;
  $("#faults").innerHTML = faults.length ? faults.map((d) => `
    <div class="fault ${d.active || d.kind === "permanent" || d.kind === "pending" ? "" : "hist"}">
      <div class="s" style="background:${sevColor(d.severity, d.active)}"></div>
      <div><div class="c">${esc(d.code)} · ${KIND[d.kind] || (d.active ? "activa" : "histórica")} · ${esc(d.source_name)}</div>
        <div class="n">${esc(d.name)}</div><div class="f">${esc(d.fmi_text)}</div></div>
      <div class="e">${money ? `alt. ${num(d.cost_min_eur, 0)} €<br>orig. ${num(d.cost_max_eur, 0)} €<br>` : ""}<span style="color:var(--text3)">dif. ${d.difficulty}/5</span></div>
    </div>`).join("") : `<p class="empty" style="padding:10px 0">Sin averías.</p>`;

  $("#ecus").innerHTML = s.ecus.map((e) => `<div class="ecu"><span class="a">${esc(e.address_hex)}</span>
    <span>${esc(e.name)}</span><span class="h">${e.engine_hours != null ? num(e.engine_hours) + " h" : ""}</span></div>`).join("");

  $("#prices-sw").setAttribute("aria-pressed", money ? "true" : "false");
  $("#prices-d").textContent = money ? "El informe y la app muestran los importes" : "Informe y app SIN importes (este cliente)";
  const rec = s.recording || {};
  $("#rec-sw").setAttribute("aria-pressed", rec.active ? "true" : "false");
  $("#rec-d").textContent = rec.active ? `${rec.file} · ${num(rec.frames, 0)} tramas · ${num(rec.mb, 2)} MB`
    : (rec.file ? `Última: ${rec.file}` : "Guarda todo lo que circula por el bus (BLF)");
  renderPump(s);
}

// Modo compra: veredicto, pasos de la prueba y trampas comprobadas
function renderCompra(s) {
  const c = s.compra;
  const box = $("#compra");
  if (!box) return;
  if (!c || !c.veredicto) { box.innerHTML = ""; return; }
  const v = c.veredicto;
  const col = { comprar: "var(--green)", negociar: "var(--amber)", no_comprar: "var(--red)" }[v.verdict];
  const PASO = { ok: ["✔", "hecho", "var(--green)"], fallo: ["✖", "no se pudo", "var(--red)"],
                 pendiente: ["…", "falta", "var(--text3)"], manual: ["◉", "con la app", "var(--text2)"] };
  const CK = { alerta: ["✖", "OJO", "var(--red)"], ok: ["✔", "BIEN", "var(--green)"], sin_dato: ["?", "SIN DATO", "var(--text3)"] };
  const ord = { alerta: 0, ok: 1, sin_dato: 2 };
  const cks = [...c.checks].sort((a, b) => (ord[a.estado] - ord[b.estado]) || (b.grave - a.grave));
  box.innerHTML = `
    <div class="cv" style="border-color:${col}">
      <span>Veredicto</span><b style="color:${col}">${esc(v.titulo)}</b>
      <ul>${v.motivos.map((m) => `<li>${esc(m)}</li>`).join("")}</ul></div>
    <div class="cp"><span>Prueba de compra, paso a paso</span>
      ${c.pasos.map((p, i) => { const [ic, w, cl] = PASO[p.estado] || PASO.pendiente; return `
        <div class="row"><em style="color:${cl}">${ic}</em><div><b>${i + 1}. ${esc(p.titulo)}</b>
          <small style="color:${cl}">${w}</small><p>${esc(p.texto)}</p></div></div>`; }).join("")}</div>
    <div class="cp"><span>Trampas comprobadas</span>
      ${cks.map((k) => { const [ic, w, cl] = CK[k.estado]; return `
        <div class="row"><em style="color:${cl}">${ic}</em><div><b>${esc(k.titulo)}</b>
          <small style="color:${cl}">${w}</small><p>${esc(k.texto)}</p></div></div>`; }).join("")}</div>`;
}

function readingSkeleton() {
  return `
    <div class="mhead">
      <div>
        <div class="b" id="m-brand"></div>
        <h1 id="m-model"></h1>
        <div class="meta" id="m-meta"></div>
        <div class="reading" id="m-reading"><i></i><span></span></div>
      </div>
      <div class="index"><div class="k">ÍNDICE DE ESTADO</div><div class="v" id="m-index">—</div><div class="l" id="m-index-l"></div></div>
    </div>
    <div class="counters" id="counters"></div>
    <div class="usage" id="usage"></div>
    <div class="buy" id="buy"></div>
    <div class="compra" id="compra"></div>
    <div class="cols">
      <div><div class="sec-title">VALORES EN VIVO</div><div id="live"></div>
        <div class="sec-title" style="margin-top:22px">CENTRALITAS</div><div id="ecus"></div></div>
      <div><div class="sec-title">AVERÍAS</div><div id="faults"></div>
        <div class="sec-title evid">HORÓMETRO Y PROCEDENCIA</div><div id="evid"></div></div>
    </div>
    <div class="sec-title" style="margin-top:28px">PRUEBA DE BOMBAS</div><div id="pump" class="pump"></div>
    <div class="actions">
      <div class="act-rec"><div><div class="t">Precios</div><div class="d" id="prices-d"></div></div>
        <button type="button" class="sw gold" id="prices-sw" aria-pressed="true"><i></i></button></div>
      <div class="act-rec"><div><div class="t">Grabación de tramas</div><div class="d" id="rec-d"></div></div>
        <button type="button" class="sw" id="rec-sw" aria-pressed="false"><i></i></button></div>
      <div><div class="act-mail"><input id="mail-to" placeholder="Email del cliente (varios: separados por comas)">
        <select id="mail-lang" style="width:86px"><option value="es">ES</option><option value="en">EN</option></select>
        <button id="mail-go">Enviar informe</button></div></div>
    </div>`;
}

const pct = (M, v) => Math.max(0, Math.min(100, ((v - M[4]) / (M[5] - M[4])) * 100));
const sevColor = (s, active) => (!active ? "var(--line2)" : s >= 5 ? "var(--red)" : s === 4 ? "#e07a3e" : s === 3 ? "var(--amber)" : "var(--text3)");
const hms = (s) => [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60].map((x) => String(x).padStart(2, "0")).join(":");

// Animación: cada valor recorre el camino hasta la nueva lectura (como una aguja)
function tick() {
  for (const k of Object.keys(target)) {
    const M = MEASURES[k];
    const row = document.querySelector(`.live-row[data-k="${k}"]`);
    if (!M || !row) continue;
    shown[k] += (target[k] - shown[k]) * 0.08;
    const v = shown[k];
    row.querySelector("em").textContent = num(v, M[3]);
    row.querySelector(".bar i").style.width = pct(M, v) + "%";
    row.classList.toggle("alert", (M[6] != null && M[8] !== false && v < M[6]) || (M[7] != null && v > M[7]));
  }
  requestAnimationFrame(tick);
}

// ─────────────────────────────────────────── eventos
$$("#modes button").forEach((b) => (b.onclick = () => setMode(b.dataset.mode)));
$$(".seg").forEach((seg) => seg.querySelectorAll("button").forEach((b) => (b.onclick = () => {
  seg.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
})));
$("#f-precios").onclick = (e) => {
  const el = e.currentTarget;
  el.setAttribute("aria-pressed", el.getAttribute("aria-pressed") === "true" ? "false" : "true");
};
$("#f-grabar").onclick = (e) => {
  const el = e.currentTarget;
  el.setAttribute("aria-pressed", el.getAttribute("aria-pressed") === "true" ? "false" : "true");
};
$("#go").onclick = go;
$("#f-lector").onchange = readerChanged;
$("#f-escuchar").onclick = (e) => {
  const el = e.currentTarget;
  el.setAttribute("aria-pressed", el.getAttribute("aria-pressed") === "true" ? "false" : "true");
};
$("#btn-probe").onclick = async () => {
  const box = $("#probe");
  const btn = $("#btn-probe");
  box.hidden = false;
  box.innerHTML = `<p class="probe-wait">Escuchando a la máquina… (no se envía nada)</p>`;
  btn.disabled = true;
  let r;
  try {
    r = await api("/api/probar", { lector: $("#f-lector").value, bitrate: parseInt(segValue("bitrate")) || 0 });
  } finally {
    btn.disabled = false;
  }
  if (!r.ok && !r.pasos) { box.innerHTML = `<p class="probe-wait">${esc(r.error)}</p>`; return; }
  const ICON = { ok: ["✔", "Bien"], fallo: ["✖", "Falla"], pendiente: ["…", "Espera"] };
  box.innerHTML = r.pasos.map((p) => `<div class="pstep ${p.estado}"><span class="pi" title="${ICON[p.estado][1]}">${ICON[p.estado][0]}</span>
      <div><b>${esc(p.titulo)}: ${ICON[p.estado][1]}</b><p>${esc(p.texto)}</p></div></div>`).join("") +
    (r.consejos && r.consejos.length ? `<div class="ptips"><b>Revise, por orden:</b><ol>${r.consejos.map((c) => `<li>${esc(c)}</li>`).join("")}</ol></div>` : "") +
    (r.ok ? `<p class="probe-ok">Todo listo. Ya puede pulsar <b>Empezar lectura</b>.</p>` : "");
};
document.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !["INPUT", "SELECT"].includes(document.activeElement.tagName)) go();
});
$("#btn-check").onclick = async () => {
  const box = $("#check");
  box.hidden = false;
  box.textContent = "Comprobando…";
  const r = await api("/api/comprobar", {});
  box.textContent = r.lines ? r.lines.join("\n") : r.error;
};
$("#btn-folder").onclick = () => api("/api/abrir", { que: "sesiones" });

poll();
requestAnimationFrame(tick);

// ─────────────────────────────────────────── prueba de bombas
const CH = { pump1_bar: "Bomba 1", pump2_bar: "Bomba 2", pilot_bar: "Pilotaje" };
const ST = { ok: ["Bien", "t-ok"], justa: ["Justa", "t-warn"], baja: ["Baja", "t-bad"], alta: ["Alta", "t-bad"] };
const SRC = { centralita: "centralita", manometro: "manómetro" };

function pumpSig(s) {
  const t = s.pump_test;
  return JSON.stringify([!!t, t && t.index, t && t.finished, t && t.steps.map((x) => x.readings), s.pressures?.available, s.show_prices]);
}

function renderPump(s) {
  const box = $("#pump");
  const t = s.pump_test;
  const avail = !!(s.pressures && s.pressures.available);
  if (box.dataset.sig !== pumpSig(s)) {
    box.dataset.sig = pumpSig(s);
    box.innerHTML = !t ? pumpStart(s, avail) : t.finished ? pumpResult({ ...t, money: s.show_prices !== false }) : pumpStep(t, avail);
    wirePump(s);
  }
  // valores en vivo dentro del paso
  $$("[data-pv]", box).forEach((el) => {
    const p = s.live[el.dataset.pv];
    el.textContent = p ? num(p.value, el.dataset.pv === "pilot_bar" ? 1 : 0) : "—";
  });
}

function pumpStart(s, avail) {
  const spec = (s.pump_specs || {})[s.machine_class] || { alivio: 300, pilotaje: 35, nota: "Sin clase de máquina: escriba los valores del manual" };
  return `
    <p class="pump-intro">Prueba guiada: presión de reposo, alivio de cada bomba y pilotaje. Compara cada lectura con el
      valor del manual y da un veredicto por bomba con su coste.</p>
    <p class="pump-src ${avail ? "t-ok" : "t-warn"}">${avail
      ? "Esta máquina envía las presiones de bomba por la centralita: se leen solas."
      : "Esta máquina no envía las presiones de bomba (o aún no tenemos su perfil): pinche el manómetro en la toma de prueba y escriba lo que marca. Mientras tanto se graba el bus por si la centralita las emite."}</p>
    <div class="pump-spec">
      <label>Alivio según manual (bar)<input id="p-alivio" inputmode="decimal" placeholder="${spec.alivio} (orientativo)"></label>
      <label>Pilotaje según manual (bar)<input id="p-pilot" inputmode="decimal" placeholder="${spec.pilotaje} (orientativo)"></label>
      <button class="pump-go" id="p-start">Empezar prueba de bombas</button>
    </div>
    <p class="pump-note">${esc(spec.nota)}. Sin valor del manual se usa el orientativo y el informe lo indica.</p>`;
}

function pumpStep(t, avail) {
  const st = t.steps[t.index];
  const last = t.index === t.steps.length - 1;
  return `
    <ol class="pump-steps">${t.steps.map((x, i) => {
      const done = Object.keys(x.readings || {}).length;
      return `<li class="${i === t.index ? "on" : done ? "done" : ""}"><span>${i + 1}</span>${esc(x.title)}</li>`;
    }).join("")}</ol>
    ${t.index === 0 ? `<details class="pump-safety" open><summary>Seguridad antes de empezar</summary><ul>${t.safety.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></details>` : ""}
    <div class="pump-card">
      <div class="pump-title">${t.index + 1}. ${esc(st.title)}</div>
      <p class="pump-instr">${esc(st.instruction)}</p>
      <p class="pump-ref">Referencia: ${st.range ? `${st.range[0]}-${st.range[1]} bar` : `${num(st.nominal, 0)} bar`}
        ${t.spec_source === "manual" ? "(manual)" : "(orientativo)"}</p>
      <div class="pump-ch">${st.channels.map((ch) => {
        const r = (st.readings || {})[ch];
        return `<div class="pch">
          <span class="k">${CH[ch]}</span>
          <span class="live"><em data-pv="${ch}">—</em><small>bar en vivo</small></span>
          <span class="got">${r ? `<b>${num(r.value, ch === "pilot_bar" ? 1 : 0)} bar</b> · ${SRC[r.source]}` : "sin lectura"}</span>
          <input data-man="${ch}" inputmode="decimal" placeholder="manómetro (bar)">
        </div>`;
      }).join("")}</div>
      <div class="pump-btns">
        <button class="ghost" id="p-prev" ${t.index === 0 ? "disabled" : ""}>Anterior</button>
        ${avail ? `<button class="ghost" id="p-cap">Capturar de la centralita</button>` : ""}
        <button class="ghost" id="p-man">Guardar manómetro</button>
        <button class="pump-go" id="p-next">${last ? "Terminar prueba" : "Siguiente paso"}</button>
      </div>
      <a class="pump-cancel" id="p-cancel">Cancelar prueba</a>
    </div>`;
}

function pumpResult(t) {
  const r = t.result;
  const col = { ok: "var(--green)", justa: "var(--amber)", mal: "var(--red)" }[r.verdict] || "var(--text3)";
  return `
    <div class="pump-verdict" style="color:${col}">${esc(r.label)}</div>
    <table class="book pump-table"><thead><tr><th>Paso</th><th>Canal</th><th>Lectura</th><th>Referencia</th><th>Estado</th><th>Fuente</th></tr></thead>
    <tbody>${r.checks.map((c) => {
      const [txt, cls] = ST[c.status] || ["—", "t-dim"];
      return `<tr><td>${esc(c.title)}</td><td>${esc(c.label)}</td><td class="num">${num(c.value, c.channel === "pilot_bar" ? 1 : 0)} bar</td>
        <td class="num">${c.range ? c.range.join("-") : num(c.nominal, 0)} bar${c.deviation_pct != null ? ` <span class="t-dim">(${c.deviation_pct > 0 ? "+" : ""}${num(c.deviation_pct, 0)} %)</span>` : ""}</td>
        <td class="${cls}">${txt}</td><td class="t-dim">${SRC[c.source] || c.source}</td></tr>`;
    }).join("")}</tbody></table>
    ${r.comparison ? `<p class="pump-note">${esc(r.comparison.text)}</p>` : ""}
    ${r.faults.map((f) => `<div class="fault"><div class="s" style="background:${sevColor(f.severity, true)}"></div>
      <div><div class="c">${esc(f.code)} · prueba de bombas</div><div class="n">${esc(f.name)}</div><div class="f">${esc(f.fmi_text)}</div>
      <div class="f" style="margin-top:6px">${f.steps.map((x, i) => `${i + 1}. ${esc(x)}`).join("<br>")}</div></div>
      <div class="e">${t.money ? `alt. ${num(f.cost_min_eur, 0)} €<br>orig. ${num(f.cost_max_eur, 0)} €<br>` : ""}<span style="color:var(--text3)">dif. ${f.difficulty}/5</span></div></div>`).join("")}
    <p class="pump-note">${esc(r.note)} ${t.spec_source === "manual" ? "" : "Referencias orientativas: confirmar con el manual de la máquina."}</p>
    <div class="pump-btns"><button class="ghost" id="p-again">Repetir prueba</button></div>`;
}

function wirePump(s) {
  const act = async (accion, extra = {}) => {
    const r = await api("/api/bombas", { accion, ...extra });
    if (!r.ok) note(r.error || "No se pudo.");
    else if (accion === "capturar" && r.captured && !Object.keys(r.captured).length)
      note("La centralita no ha enviado presiones en los últimos segundos: escriba el valor del manómetro.");
  };
  const n = (v) => parseFloat(String(v || "").replace(",", ".")) || null;
  const on = (id, fn) => { const el = $(id); if (el) el.onclick = fn; };
  on("#p-start", () => act("iniciar", { alivio: n($("#p-alivio").value), pilotaje: n($("#p-pilot").value) }));
  on("#p-again", () => act("iniciar", {}));
  on("#p-prev", () => act("anterior"));
  on("#p-cap", () => act("capturar"));
  const saveManual = async () => {
    const valores = {};
    $$("[data-man]").forEach((el) => { if (n(el.value) != null) valores[el.dataset.man] = n(el.value); });
    if (Object.keys(valores).length) await act("manual", { valores });
    return Object.keys(valores).length;
  };
  on("#p-man", saveManual);
  on("#p-next", async () => {
    await saveManual();
    const last = s.pump_test && s.pump_test.index === s.pump_test.steps.length - 1;
    act(last ? "terminar" : "siguiente");
  });
  on("#p-cancel", () => act("cancelar"));
}

// ─────────────────────────────────────────── enchufe de diagnosis
function plugSvg(tipo, pines) {
  const used = Object.fromEntries((pines || []).map(([k, v]) => [k, v]));
  const mark = (k) => used[k] && !/no se usa/.test(used[k]);
  if (tipo === "obd2") {
    let cells = "";
    for (let i = 1; i <= 16; i++) {
      const row = i <= 8 ? 0 : 1, col = (i - 1) % 8;
      const x = 38 + col * 30 + (row ? 15 : 0) - (row ? 15 : 0), y = 52 + row * 40;
      const k = String(i);
      const on = mark(k) || (i === 4 || i === 5);
      cells += `<g><rect x="${x - 10}" y="${y - 10}" width="20" height="20" rx="3" class="${on ? "pin on" : "pin"}"/>
        <text x="${x}" y="${y + 4}" class="pl">${i}</text></g>`;
    }
    return `<svg viewBox="0 0 300 130" class="plug-svg"><path d="M14 30 H286 L268 118 H32 Z" class="shell"/>${cells}</svg>`;
  }
  if (tipo === "cat14") {
    let d = "";
    for (let i = 0; i < 14; i++) {
      const a = (i / (i < 10 ? 10 : 4)) * Math.PI * 2, r = i < 10 ? 52 : 22;
      d += `<circle cx="${90 + Math.cos(a) * r}" cy="${90 + Math.sin(a) * r}" r="7" class="pin"/>`;
    }
    return `<svg viewBox="0 0 180 180" class="plug-svg"><circle cx="90" cy="90" r="78" class="shell"/>${d}</svg>`;
  }
  const pos = { E: [0, -50], D: [-40, -30], F: [40, -30], C: [-52, 8], A: [0, 0], G: [52, 8], B: [-36, 42], H: [36, 42], J: [0, 56] };
  const d = Object.entries(pos).map(([k, [x, y]]) => `<g><circle cx="${90 + x}" cy="${86 + y}" r="13" class="${mark(k) ? "pin on" : "pin"}"/>
    <text x="${90 + x}" y="${91 + y}" class="pl">${k}</text></g>`).join("");
  return `<svg viewBox="0 0 180 180" class="plug-svg"><circle cx="90" cy="88" r="80" class="shell"/>${d}</svg>`;
}

async function openPlug() {
  const f = $("#form");
  const box = $("#plug-body");
  $("#plug").hidden = false;
  box.innerHTML = "<p>Buscando…</p>";
  const r = await api("/api/enchufe", { marca: f.marca.value.trim(), modelo: f.modelo.value.trim(), clase: f.clase.value });
  const who = [f.marca.value.trim(), f.modelo.value.trim()].filter(Boolean).join(" ");
  box.innerHTML = `
    <div class="plug-head"><span>${who ? esc(who) : "Máquina sin marca escrita"}</span>
      <h2>${esc(r.nombre)}</h2>
      <p>${r.confirmado ? "Confirmado con tu foto de este modelo." : who ? "Lo más probable para esta marca. Confírmalo con la foto la primera vez."
        : "Escribe la marca y el modelo en «Datos de la placa» para afinar."}</p></div>
    <div class="plug-cols">
      <div>${r.foto ? `<img class="plug-photo" src="${esc(r.foto)}?t=${Date.now()}" alt="Foto del enchufe">` : plugSvg(r.tipo, r.pines)}
        ${r.pines && r.pines.length ? `<table class="plug-pins"><tr><th>Pin</th><th>Qué es</th></tr>
          ${r.pines.map(([k, v]) => `<tr><td><b>${esc(k)}</b></td><td>${esc(v)}</td></tr>`).join("")}</table>
          <p class="plug-small">Las letras o números vienen grabados junto a cada agujero del enchufe. Fíate de lo grabado.</p>` : ""}</div>
      <div>
        <h3>Dónde está</h3><p>${esc(r.donde)}</p>
        <h3>Forma</h3><p>${esc(r.forma)}</p>
        <h3>Cable que llevas</h3><p><b>${esc(r.cable)}</b></p>
        <h3>Antes de enchufar el lector (1 minuto, con el medidor)</h3>
        <ol class="plug-steps">
          <li>Cable puesto en la máquina, <b>sin</b> el lector. Llave en ON.</li>
          <li>Medidor en <b>voltios (V⎓)</b>. Punta negra en el tornillo <b>3</b> del enchufe DB9.</li>
          <li>Punta roja en el tornillo <b>7</b>: debe marcar entre <b>1 y 4 V</b>. Igual en el tornillo <b>2</b>.</li>
          <li>Si alguno marca <b>12 o 24 V</b>: <b>para</b>, el cable no es el de esta máquina.</li>
          <li>Todo bien: conecta el lector y pulsa <b>Probar conexión</b>.</li>
        </ol>
        <p class="plug-small">Un cable que no entra suave no es el suyo: no lo fuerces. En una Caterpillar, solo el cable CAT.</p>
        ${who ? `<p class="plug-small"><a href="https://www.google.com/search?tbm=isch&q=${encodeURIComponent(who + " diagnostic connector")}"
          target="_blank" rel="noopener">Ver fotos del enchufe de ${esc(who)} en internet</a></p>` : ""}
      </div>
    </div>
    <div class="plug-save">
      <h3>${r.foto ? "Cambiar la foto de este modelo" : "Guardar la foto del enchufe de este modelo"}</h3>
      <p class="plug-small">La próxima vez que leas un ${who ? esc(who) : "modelo igual"} saldrá tu foto con la nota.</p>
      <div class="row2"><input type="file" id="plug-file" accept="image/*">
        <select id="plug-tipo">${Object.entries({ j1939: "J1939 9 pines", cat9: "Caterpillar 9 pines", cat14: "Caterpillar 14 pines", obd2: "OBD2 16 pines" })
          .map(([k, v]) => `<option value="${k}"${k === r.tipo ? " selected" : ""}>${v}</option>`).join("")}</select></div>
      <input id="plug-nota" placeholder="Dónde está exactamente (p. ej. «debajo del asiento, tapa negra a la derecha»)" value="${esc(r.nota || "")}">
      <button class="pump-go" id="plug-save">Guardar foto</button>
    </div>
    <details class="plug-others"><summary>Los otros enchufes</summary>
      ${r.otros.map((o) => `<div class="plug-other">${plugSvg(o.tipo, [])}<div><b>${esc(o.nombre)}</b><p>${esc(o.forma)}</p><p>Cable: ${esc(o.cable)}</p></div></div>`).join("")}
    </details>`;
  $("#plug-save").onclick = async () => {
    const file = $("#plug-file").files[0];
    if (!file) return alert("Elige primero la foto.");
    if (!who) return alert("Escribe la marca y el modelo en «Datos de la placa».");
    const img = await new Promise((ok) => { const fr = new FileReader(); fr.onload = () => ok(fr.result); fr.readAsDataURL(file); });
    const res = await api("/api/enchufe/foto", { marca: f.marca.value.trim(), modelo: f.modelo.value.trim(), imagen: img,
      nota: $("#plug-nota").value, tipo: $("#plug-tipo").value });
    if (!res.ok) return alert(res.error || "No se pudo guardar.");
    openPlug();
  };
}
$("#btn-plug").onclick = openPlug;
$("#plug-x").onclick = () => ($("#plug").hidden = true);
$("#plug").onclick = (e) => { if (e.target.id === "plug") $("#plug").hidden = true; };
