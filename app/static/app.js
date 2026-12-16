// Vista previa del cálculo de la remesa y confirmaciones.
document.addEventListener("submit", (e) => {
  const texto = e.submitter && e.submitter.dataset.confirmar;
  if (texto && !window.confirm(texto)) e.preventDefault();
});

const form = document.getElementById("form-remesa");
if (form) {
  const salida = document.getElementById("vista-previa");
  let turno = 0;
  const calcular = async () => {
    const q = new URLSearchParams({
      destinatario: form.destinatario_id.value, origen: form.origen_id.value,
      destino: form.destino_id.value, monto: form.monto.value,
    });
    if (!form.destinatario_id.value || !form.monto.value) return;
    const actual = ++turno;
    const r = await fetch(`${form.dataset.url}?${q}`);
    const d = await r.json();
    if (actual !== turno) return;
    const n = (v) => v.toLocaleString("en-US", { minimumFractionDigits: 2 }).replace(/,/g, " ");
    const origen = form.origen_id.selectedOptions[0].textContent;
    const destino = form.destino_id.selectedOptions[0].textContent;
    document.getElementById("vista-llega").textContent = d.error ? "—" : `${n(d.destino)} ${destino}`;
    salida.textContent = d.error ? d.error : `Comisión: ${n(d.comision)} ${origen}. Tasa aplicada: ${d.tasa}.`;
    salida.className = d.error ? "msg warn" : "nota";
  };
  form.addEventListener("input", calcular);
  calcular();
}

// Asistente de ayuda: envía la pregunta y dibuja la respuesta (solo texto).
const chat = document.getElementById("chat");
if (chat) {
  const abrir = document.getElementById("chat-abrir");
  const lista = document.getElementById("chat-lista");
  const sugerencias = document.getElementById("chat-sugerencias");
  const entrada = document.getElementById("chat-texto");
  const llave = "sigeri-chat:" + chat.dataset.usuario;
  let historial = [];
  try { historial = JSON.parse(sessionStorage.getItem(llave)) || []; } catch (e) { historial = []; }

  const guardar = () => {
    try { sessionStorage.setItem(llave, JSON.stringify(historial.slice(-30))); } catch (e) { /* sin almacenamiento */ }
  };
  const dibujar = (m) => {
    const b = document.createElement("div");
    b.className = "burbuja " + (m.yo ? "yo" : "bot");
    b.textContent = m.texto;
    if (m.enlaces && m.enlaces.length) {
      b.appendChild(document.createElement("br"));
      m.enlaces.forEach((e) => {
        const a = document.createElement("a");
        a.href = e.url;
        a.textContent = e.texto;
        b.appendChild(a);
      });
    }
    lista.appendChild(b);
    lista.scrollTop = m.yo ? lista.scrollHeight : b.offsetTop - lista.offsetTop - 8;
  };
  const chips = (opciones) => {
    sugerencias.textContent = "";
    (opciones || []).forEach((t) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = t;
      b.addEventListener("click", () => preguntar(t));
      sugerencias.appendChild(b);
    });
  };
  const preguntar = async (texto, silencioso) => {
    if (!silencioso) {
      const mio = { yo: true, texto };
      historial.push(mio);
      dibujar(mio);
    }
    const datos = new URLSearchParams({ csrf: chat.dataset.csrf, mensaje: texto });
    let d;
    try {
      const r = await fetch(chat.dataset.url, { method: "POST", body: datos });
      d = await r.json();
    } catch (e) {
      d = { texto: "No pude responder. Recarga la página e inténtalo otra vez." };
    }
    historial.push(d);
    guardar();
    dibujar(d);
    chips(d.sugerencias);
  };
  const mostrar = (si) => {
    chat.hidden = !si;
    abrir.setAttribute("aria-expanded", String(si));
    if (!si) return;
    if (!lista.childElementCount) {
      if (historial.length) {
        historial.forEach(dibujar);
        chips(historial[historial.length - 1].sugerencias);
      } else {
        preguntar("hola", true);
      }
    }
    entrada.focus();
  };
  abrir.addEventListener("click", () => mostrar(chat.hidden));
  document.getElementById("chat-cerrar").addEventListener("click", () => mostrar(false));
  document.getElementById("chat-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const t = entrada.value.trim();
    if (!t) return;
    entrada.value = "";
    preguntar(t);
  });
}

// Calculadora del panel: muestra cuánto llega mientras se escribe.
const calculadora = document.getElementById("calculadora");
if (calculadora) {
  const llega = document.getElementById("calc-llega");
  const detalle = document.getElementById("calc-detalle");
  let turno = 0;
  const calcular = async () => {
    const actual = ++turno;
    const origen = calculadora.origen_id.selectedOptions[0].textContent;
    const destino = calculadora.destino_id.selectedOptions[0].textContent;
    if (!calculadora.monto.value.trim()) {
      llega.textContent = "…";
      detalle.textContent = "Escribe el monto.";
      return;
    }
    const q = new URLSearchParams({
      origen: calculadora.origen_id.value, destino: calculadora.destino_id.value,
      monto: calculadora.monto.value,
    });
    let d;
    try {
      d = await (await fetch(`${calculadora.dataset.url}?${q}`)).json();
    } catch (e) {
      d = { error: "No se pudo calcular. Recarga la página." };
    }
    if (actual !== turno) return;
    const n = (v) => v.toLocaleString("en-US", { minimumFractionDigits: 2 }).replace(/,/g, " ");
    llega.textContent = d.error ? "—" : `${n(d.destino)} ${destino}`;
    detalle.textContent = d.error ? d.error : `Comisión ${n(d.comision)} ${origen}, tasa ${d.tasa}`;
  };
  calculadora.addEventListener("input", calcular);
  calcular();
}

// Los menús desplegables se cierran al tocar fuera o con Escape.
const cerrarMenus = (menos) => document.querySelectorAll(".cabecera details[open]").forEach((d) => {
  if (d !== menos) d.open = false;
});
document.addEventListener("click", (e) => cerrarMenus(e.target.closest("details")));
document.addEventListener("keydown", (e) => { if (e.key === "Escape") cerrarMenus(null); });

// Página pública de seguimiento: si el estado cambió, se vuelve a cargar sola.
const seguimiento = document.getElementById("seguimiento");
if (seguimiento) {
  setInterval(async () => {
    try {
      const d = await (await fetch(seguimiento.dataset.url, { cache: "no-store" })).json();
      if (d.estado !== seguimiento.dataset.estado) location.reload();
    } catch (e) { /* sin conexión: se intenta de nuevo */ }
  }, 3000);
}
