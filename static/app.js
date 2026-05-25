const form = document.querySelector("#reviewForm");
const text = document.querySelector("#text");
const wordBadge = document.querySelector("#wordBadge");
const corpus = document.querySelector("#corpus");
const corpusList = document.querySelector("#corpusList");
const loading = document.querySelector("#loading");
const results = document.querySelector("#results");
const webLimit = document.querySelector("#webLimit");
const webLimitText = document.querySelector("#webLimitText");

const sample = `La inteligencia artificial ha transformado de manera significativa los procesos educativos contemporaneos. En la actualidad, los estudiantes pueden acceder a herramientas que generan textos, resumenes y analisis en pocos segundos, lo cual plantea nuevos desafios para la evaluacion academica. Es importante mencionar que estas tecnologias no deben entenderse unicamente como amenazas, sino como instrumentos que requieren criterios eticos y pedagogicos claros.

Por otro lado, el plagio sigue siendo una preocupacion central en universidades e institutos, debido a que afecta la originalidad del aprendizaje y la confianza en los procesos de investigacion. Una revision responsable debe comparar el texto con fuentes previas, identificar coincidencias extensas y diferenciar entre una cita legitima, una parafrasis adecuada y una copia sin atribucion.

En conclusion, la deteccion de similitud y el analisis de posibles senales de inteligencia artificial deben utilizarse como apoyo para mejorar la escritura academica. Ningun sistema automatizado reemplaza la lectura critica del docente o del investigador, pero puede ayudar a ubicar fragmentos que necesitan revision, cita o mayor elaboracion personal.`;

function countWords(value) {
  return (value.toLowerCase().match(/[a-z\u00e1\u00e9\u00ed\u00f3\u00fa\u00fc\u00f10-9]+/gi) || []).length;
}

function updateWordCount() {
  wordBadge.textContent = `${countWords(text.value)} palabras`;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;"
  }[char]));
}

function pct(value) {
  const number = Number(value || 0);
  return `${number.toFixed(number % 1 ? 1 : 0)}%`;
}

function render(data) {
  document.querySelector("#riskScore").textContent = pct(data.risk);
  document.querySelector("#localScore").textContent = pct(data.local.overall);
  document.querySelector("#webScore").textContent = pct(data.web.score);
  document.querySelector("#aiScore").textContent = pct(data.ai.score);
  document.querySelector("#blockCount").textContent = data.blockCount || data.local.analyzedBlocks || 0;

  document.querySelector("#recommendations").innerHTML = data.recommendations
    .map(item => `<li>${escapeHtml(item)}</li>`).join("");

  document.querySelector("#downloads").innerHTML = data.downloads ? `
    <a href="${escapeHtml(data.downloads.markedDocx)}">Documento señalado</a>
    <a href="${escapeHtml(data.downloads.certificateDocx)}">Certificado antiplagio</a>
    <a href="${escapeHtml(data.downloads.json)}">Reporte JSON</a>
  ` : "";

  document.querySelector("#aiSignals").innerHTML = data.ai.signals.map(signal => `
    <div class="signal">
      <strong>${escapeHtml(signal.label)}</strong>
      <b>${escapeHtml(signal.value)}</b>
      <small>${escapeHtml(signal.note)}</small>
    </div>
  `).join("");

  const sourceTable = document.querySelector("#sourceTable");
  sourceTable.innerHTML = data.local.sources.length
    ? data.local.sources.map(source => `
      <div class="row">
        <strong>${escapeHtml(source.name)}</strong>
        <span>${pct(source.score)} similitud</span>
        <span>${escapeHtml(source.sharedPhrases)} coincidencias</span>
      </div>
    `).join("")
    : `<p class="fine">No subiste documentos propios para comparar.</p>`;

  document.querySelector("#matches").innerHTML = data.local.matches.length
    ? data.local.matches.map(match => `
      <article class="match ${match.similarity >= 75 ? "high" : ""}">
        <div class="meta">
          <span>${escapeHtml(match.source)}</span>
          <span>${pct(match.similarity)}</span>
          <span>Nivel ${escapeHtml(match.level)}</span>
        </div>
        <p>${escapeHtml(match.sentence)}</p>
      </article>
    `).join("")
    : `<p class="fine">No se encontraron coincidencias locales relevantes.</p>`;

  document.querySelector("#blockMatches").innerHTML = data.local.blockMatches.length
    ? data.local.blockMatches.map(match => `
      <article class="match ${match.similarity >= 55 ? "high" : ""}">
        <div class="meta">
          <span>Bloque ${escapeHtml(match.block)}</span>
          <span>Palabras ${escapeHtml(match.range)}</span>
          <span>${escapeHtml(match.source)}</span>
          <span>${pct(match.similarity)}</span>
          <span>Nivel ${escapeHtml(match.level)}</span>
        </div>
        <p>${escapeHtml(match.excerpt)}${match.excerpt.length >= 520 ? "..." : ""}</p>
      </article>
    `).join("")
    : `<p class="fine">No se encontraron secciones completas con coincidencias relevantes.</p>`;

  document.querySelector("#webResults").innerHTML = data.web.enabled
    ? data.web.results.map(item => `
      <article class="web-item">
        <div class="meta">
          <span>${pct(item.similarity)} coincidencia</span>
          <span>${escapeHtml(item.title || "Sin resultado fuerte")}</span>
        </div>
        <p>${escapeHtml(item.query)}</p>
        <p>${escapeHtml(item.snippet)}</p>
        ${item.url ? `<a href="${escapeHtml(item.url)}" target="_blank" rel="noreferrer">${escapeHtml(item.url)}</a>` : ""}
      </article>
    `).join("")
    : `<p class="fine">${escapeHtml(data.web.note)}</p>`;

  results.classList.remove("hidden");
}

text.addEventListener("input", updateWordCount);
webLimit.addEventListener("input", () => webLimitText.textContent = webLimit.value);
corpus.addEventListener("change", () => {
  const files = [...corpus.files].map(file => `${file.name} (${Math.round(file.size / 1024)} KB)`);
  corpusList.textContent = files.length ? files.join("\n") : "Sin documentos fuente.";
});

document.querySelector("#sampleBtn").addEventListener("click", () => {
  text.value = sample;
  updateWordCount();
});

async function runAnalysis(event) {
  event.preventDefault();
  results.classList.add("hidden");
  loading.classList.remove("hidden");

  const formData = new FormData();
  formData.append("text", text.value);
  formData.append("web", document.querySelector("#web").checked ? "true" : "false");
  formData.append("webLimit", webLimit.value);
  if (document.querySelector("#target").files[0]) {
    formData.append("target", document.querySelector("#target").files[0]);
  }
  [...corpus.files].forEach(file => formData.append("corpus", file));

  try {
    const response = await fetch("/api/analyze", { method: "POST", body: formData });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "No se pudo analizar.");
    render(data);
  } catch (error) {
    alert(error.message);
  } finally {
    loading.classList.add("hidden");
  }
}

form.addEventListener("submit", runAnalysis);
document.querySelector(".primary").addEventListener("click", runAnalysis);

updateWordCount();
