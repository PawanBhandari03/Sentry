// SnapSensei dashboard
const $ = s => document.querySelector(s);
const fmt = n => Math.round(n).toLocaleString('en-US');
const ORG = 'https://pawan-bhandari.sentry.io';
const st = { session: null, turns: [], busy: false, cfg: { public: false } };

// ---- hosted demo: free trial or the visitor's own Gemini key (kept in sessionStorage only) ----
const keyInput = document.getElementById('gkey');
const keyHeaders = () => { const k = (keyInput && keyInput.value.trim()) || ''; return k ? { 'X-Gemini-Key': k } : {}; };
async function loadConfig() {
  try { st.cfg = await (await fetch('/api/config')).json(); } catch (e) { return; }
  if (!st.cfg.public) return;
  $('#keybox').hidden = false;
  const sl = $('#sentry-link'); if (sl) sl.hidden = true;  // the Sentry org is private
  keyInput.value = sessionStorage.getItem('gkey') || '';
  keyInput.oninput = () => { sessionStorage.setItem('gkey', keyInput.value.trim()); trialNote(); };
  trialNote();
}
function trialNote() {
  const c = st.cfg, n = $('#trialnote'); if (!c.public) return;
  if (keyInput.value.trim()) { n.innerHTML = '<b>Using your own key.</b> No limits from this site.'; return; }
  n.innerHTML = c.trial_open && c.trial_photos_left > 0
    ? `<b>Free trial:</b> ${c.trial_photos_left} photo${c.trial_photos_left === 1 ? '' : 's'} left today, ${c.trial_turns} questions each, on my key.`
    : '<b>Free trial used up for today.</b> Paste your own free key below to keep going.';
}
loadConfig();

const msgs = $('#msgs'), q = $('#q'), send = $('#send'), form = $('#form');
const version = () => document.querySelector('input[name=v]:checked').value;

function setEnabled(on) {
  q.disabled = send.disabled = !on || st.busy;
  document.querySelectorAll('.chip').forEach(c => c.disabled = !on || st.busy);
  q.placeholder = on ? 'Ask about the page, then press Enter' : 'Upload a photo first, then ask a question';
}

function resetPanels() {
  st.turns = [];
  $('#last').innerHTML = '<div class="placeholder">Nothing yet. Ask a question to see what the model received.</div>';
  $('#chart').innerHTML = '<div class="placeholder">The chart grows with every turn.</div>';
  $('#wf').innerHTML = '<div class="placeholder">Model calls and tool calls will appear here.</div>';
  $('#conv-link').hidden = true;
  msgs.innerHTML = '';
  msgs.appendChild($('#empty') || makeEmpty());
}
function makeEmpty() {
  const d = document.createElement('div'); d.className = 'empty-chat'; d.id = 'empty';
  d.innerHTML = '<h2>Ready.</h2><div>Ask anything about the page.</div><div class="chips">' +
    [['Explain this page in simple words.', 'Explain this page'], ['Solve the first exercise on the page step by step.', 'Solve the first exercise'], ['Quiz me with 3 questions about this page.', 'Quiz me']]
      .map(([t, l]) => `<button class="chip" data-q="${t}">${l}</button>`).join('') + '</div>';
  d.querySelectorAll('.chip').forEach(c => c.onclick = () => ask(c.dataset.q));
  return d;
}

// ---- photo upload ----
let currentFile = null;
async function newSession() {
  if (!currentFile) return;
  setEnabled(false);
  const fd = new FormData(); fd.append('file', currentFile); fd.append('version', version());
  try {
    const r = await fetch('/api/session', { method: 'POST', body: fd, headers: keyHeaders() });
    if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
    const d = await r.json();
    st.session = d.session; resetPanels(); setEnabled(true); q.focus();
    if (st.cfg.public) loadConfig();
  } catch (e) { addMsg('bot err', 'Could not start: ' + e.message); }
}
function pickFile(f) {
  if (!f || !f.type.startsWith('image/')) return;
  currentFile = f;
  const url = URL.createObjectURL(f), img = $('#preview');
  img.onload = () => { $('#meta').textContent = `${(f.size / 1048576).toFixed(1)} MB \u00b7 ${img.naturalWidth}\u00d7${img.naturalHeight}px`; };
  img.src = url; img.hidden = false; $('#hint').hidden = true;
  newSession();
}
$('#file').onchange = e => pickFile(e.target.files[0]);
const drop = $('#drop');
['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', e => pickFile(e.dataTransfer.files[0]));
document.querySelectorAll('input[name=v]').forEach(r => r.onchange = () => { if (currentFile) newSession(); });

// ---- chat ----
function render(text) {
  const safe = text.replace(/</g, '&lt;');
  return window.marked ? marked.parse(safe, { breaks: true }) : safe.replace(/\n/g, '<br>');
}
function addMsg(cls, text, html) {
  const e = $('#empty'); if (e) e.remove();
  const d = document.createElement('div'); d.className = 'msg ' + cls;
  if (html) { d.innerHTML = html; if (window.renderMathInElement) renderMathInElement(d, { delimiters: [{ left: '$$', right: '$$', display: true }, { left: '$', right: '$', display: false }, { left: '\\(', right: '\\)', display: false }, { left: '\\[', right: '\\]', display: true }], throwOnError: false }); }
  else d.textContent = text;
  msgs.appendChild(d); msgs.scrollTop = msgs.scrollHeight; return d;
}
async function ask(text) {
  if (!st.session || st.busy || !text.trim()) return;
  st.busy = true; setEnabled(true);
  addMsg('user', text);
  const wait = addMsg('bot wait', 'thinking\u2026');
  const t0 = performance.now();
  const tick = setInterval(() => wait.textContent = `thinking\u2026 ${((performance.now() - t0) / 1000).toFixed(0)}s`, 500);
  try {
    const r = await fetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json', ...keyHeaders() }, body: JSON.stringify({ session: st.session, message: text }) });
    const d = await r.json();
    clearInterval(tick); wait.remove();
    if (!r.ok) { addMsg('bot err', d.detail || 'Something went wrong. Try again.'); }
    else { addMsg('bot', '', render(d.answer)); st.turns.push(d.turn); drawLast(d.turn, d.totals); drawChart(); drawWaterfall(d.turn); if (d.conversation) { const l = $('#conv-link'); l.href = `${ORG}/explore/agents/conversations/${d.conversation}/`; l.hidden = false; } }
  } catch (e) { clearInterval(tick); wait.remove(); addMsg('bot err', 'Network error: ' + e.message); }
  st.busy = false; setEnabled(true); q.focus();
}
form.onsubmit = e => { e.preventDefault(); const t = q.value; q.value = ''; ask(t); };
document.querySelectorAll('.chip').forEach(c => c.onclick = () => ask(c.dataset.q));

// ---- right-hand trace panels ----
function drawLast(t, totals) {
  const pp = t.input ? (t.image / t.input * 100) : 0;
  $('#last').innerHTML = `
    <div class="big">${fmt(t.input)}<small>input tokens</small></div>
    <div class="split"><div class="p" style="width:${pp}%"></div><div class="t" style="width:${100 - pp}%"></div></div>
    <div class="legend"><span><i style="background:var(--photo)"></i>photo ${fmt(t.image)} (${pp.toFixed(0)}%)</span><span><i style="background:var(--text-tok)"></i>text ${fmt(t.text)}</span></div>
    <div class="kv"><div><b>${t.seconds.toFixed(1)}s</b><span>time</span></div><div><b>${t.model_calls}</b><span>model calls</span></div><div><b>${t.tool_calls}</b><span>tool calls</span></div></div>
    <div class="photometa" style="margin-top:12px">conversation so far: ${fmt(totals.input)} input tokens, ${fmt(totals.image)} of them photo (${(totals.image / Math.max(totals.input, 1) * 100).toFixed(0)}%)${t.retries ? ` \u00b7 ${t.retries} retries` : ''}</div>`;
}
function drawChart() {
  const T = st.turns, max = Math.max(...T.map(t => t.input), 1), W = 330, H = 150, pad = 22, bw = Math.min(40, (W - pad) / T.length - 8);
  const bars = T.map((t, i) => {
    const x = pad + i * ((W - pad) / T.length) + 4, hp = t.image / max * (H - 30), ht = t.text / max * (H - 30), y0 = H - 18;
    return `<rect x="${x}" y="${y0 - hp - ht}" width="${bw}" height="${ht}" fill="var(--text-tok)" rx="2"/>
      <rect x="${x}" y="${y0 - hp}" width="${bw}" height="${hp}" fill="var(--photo)" rx="2"/>
      <text x="${x + bw / 2}" y="${H - 4}" text-anchor="middle" font-size="10" fill="var(--muted)" font-family="var(--mono)">${t.index}</text>
      <text x="${x + bw / 2}" y="${y0 - hp - ht - 4}" text-anchor="middle" font-size="9" fill="var(--ink)" font-family="var(--mono)">${fmt(t.input)}</text>`;
  }).join('');
  $('#chart').innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Input tokens per turn, photo vs text">${bars}</svg>
    <div class="legend"><span><i style="background:var(--photo)"></i>photo</span><span><i style="background:var(--text-tok)"></i>text</span><span>x = turn</span></div>`;
}
function drawWaterfall(t) {
  const total = Math.max(t.seconds * 1000, ...t.steps.map(s => s.t + s.ms), 1);
  const rows = t.steps.map(s => {
    const left = s.t / total * 100, w = Math.max(s.ms / total * 100, 1.2);
    const cls = s.kind === 'tool' ? (s.error ? 'seg2 tool err' : 'seg2 tool') : (s.image > 0 ? 'seg2 hasimg' : 'seg2');
    const label = (s.depth ? '\u21b3 ' : '') + (s.kind === 'model' ? `model \u00b7 ${fmt(s.input)} in` : s.label);
    const tip = s.kind === 'model' ? `${fmt(s.input)} input (${fmt(s.image)} photo), ${fmt(s.output)} output` : s.label;
    return `<div class="wfrow" title="${tip}"><div class="lab">${label}</div><div class="track"><div class="${cls}" style="left:${left}%;width:${w}%"></div></div><div class="ms">${s.ms >= 1000 ? (s.ms / 1000).toFixed(1) + 's' : s.ms + 'ms'}</div></div>`;
  }).join('');
  $('#wf').innerHTML = `<div class="wf">${rows}</div>
    <div class="legend" style="margin-top:12px"><span><i style="background:var(--photo)"></i>model call with photo</span><span><i style="background:var(--text-tok)"></i>model call</span><span><i style="background:#8d8571"></i>tool</span></div>`;
}
