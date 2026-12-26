// Home page: pixelating "page" demo + real results from /api/summary
(() => {
  const fmt = n => Math.round(n).toLocaleString('en-US');
  const cv = document.getElementById('px'), ctx = cv.getContext('2d');
  const W = cv.width, H = cv.height;

  // draw a stand-in textbook page once
  const page = document.createElement('canvas'); page.width = W; page.height = H;
  const p = page.getContext('2d');
  p.fillStyle = '#fffdf8'; p.fillRect(0, 0, W, H);
  p.strokeStyle = '#e9b8ab'; p.lineWidth = 3; p.beginPath(); p.moveTo(70, 0); p.lineTo(70, H); p.stroke();
  p.strokeStyle = '#d6e0ee'; p.lineWidth = 1;
  for (let y = 120; y < H; y += 34) { p.beginPath(); p.moveTo(0, y); p.lineTo(W, y); p.stroke(); }
  p.fillStyle = '#17150F';
  p.font = '700 40px Georgia, serif'; p.fillText('Chapter 4', 100, 70);
  p.font = 'italic 26px Georgia, serif'; p.fillStyle = '#6A6458'; p.fillText('Quadratic equations', 100, 104);
  p.fillStyle = '#17150F'; p.font = 'italic 30px Georgia, serif';
  p.fillText('ax\u00B2 + bx + c = 0', 100, 170);
  p.fillText('x = (\u2212b \u00B1 \u221A(b\u00B2 \u2212 4ac)) / 2a', 100, 220);
  p.font = '22px Georgia, serif';
  p.fillText('Example: x\u00B2 \u2212 5x + 6 = 0  gives  x = 2, 3', 100, 270);
  p.fillStyle = '#E2431D'; p.font = 'italic 26px Georgia, serif';
  p.fillText('Exercise 4.1:  2x\u00B2 + 3x \u2212 2 = 0', 100, 322);
  // parabola
  p.strokeStyle = '#17150F'; p.lineWidth = 3; p.beginPath();
  for (let x = -3; x <= 3; x += 0.05) { const px = 540 + x * 36, py = 500 - (x * x) * 14; x === -3 ? p.moveTo(px, py) : p.lineTo(px, py); }
  p.stroke();
  p.lineWidth = 1.5; p.beginPath(); p.moveTo(420, 500); p.lineTo(670, 500); p.moveTo(540, 360); p.lineTo(540, 520); p.stroke();
  p.font = '18px Georgia, serif'; p.fillStyle = '#6A6458'; p.fillText('fig. 4.2', 100, 520);

  const small = document.createElement('canvas'), sx = small.getContext('2d');
  function draw(cols, rows) {
    small.width = cols; small.height = rows;
    sx.imageSmoothingEnabled = true; sx.drawImage(page, 0, 0, cols, rows);
    ctx.imageSmoothingEnabled = false; ctx.clearRect(0, 0, W, H);
    ctx.drawImage(small, 0, 0, cols, rows, 0, 0, W, H);
    ctx.strokeStyle = 'rgba(23,21,15,.16)'; ctx.lineWidth = 1; ctx.beginPath();
    for (let i = 1; i < cols; i++) { const x = Math.round(i * W / cols) + .5; ctx.moveTo(x, 0); ctx.lineTo(x, H); }
    for (let j = 1; j < rows; j++) { const y = Math.round(j * H / rows) + .5; ctx.moveTo(0, y); ctx.lineTo(W, y); }
    ctx.stroke();
  }

  const countEl = document.getElementById('count'), headEl = document.getElementById('h-count');
  const bDef = document.getElementById('b-def'), bLow = document.getElementById('b-low');
  let cur = 1102, raf = 0, auto = true, mode = 'def';
  function tween(to) {
    cancelAnimationFrame(raf);
    const from = cur, t0 = performance.now(), dur = 650;
    const step = t => {
      const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      cur = from + (to - from) * e; countEl.textContent = fmt(cur);
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
  }
  function setMode(m) {
    mode = m; bDef.classList.toggle('on', m === 'def'); bLow.classList.toggle('on', m === 'low');
    if (m === 'def') { draw(38, 28); tween(1102); } else { draw(19, 14); tween(266); }
  }
  bDef.onclick = () => { auto = false; setMode('def'); };
  bLow.onclick = () => { auto = false; setMode('low'); };
  draw(38, 28);
  setInterval(() => { if (auto) setMode(mode === 'def' ? 'low' : 'def'); }, 3800);
  headEl.textContent = '1,102';

  // results (computed from the real evaluation run)
  const box = document.getElementById('cmp');
  fetch('/api/summary').then(r => r.json()).then(d => {
    if (!d.ready || !d.versions['v1-naive'] || !d.versions['v5-fallback']) {
      box.innerHTML = '<div class="empty"><b>The evaluation run has not been done yet.</b><br>This table fills itself from <span class="mono">runs/final.json</span> once the same photos and questions have been run through both versions.</div>';
      return;
    }
    const a = d.versions['v1-naive'], b = d.versions['v5-fallback'];
    const pct = (x, y) => { const v = (y - x) / x * 100; return (v > 0 ? '+' : '') + v.toFixed(0) + '%'; };
    const cls = (x, y, lowerIsBetter = true) => ((y < x) === lowerIsBetter ? '' : ' bad');
    const col = (t, tag, o, base, after) => `<div class="col ${after ? 'after' : ''}"><h3>${t}</h3><div class="tag">${tag}</div>
      ${row('Answers correct', (o.accuracy * 100).toFixed(0) + '%', after ? `${((o.accuracy - base.accuracy) * 100 >= 0 ? '+' : '')}${((o.accuracy - base.accuracy) * 100).toFixed(0)} pts` : '', after && o.accuracy < base.accuracy)}
      ${row('Input tokens', fmt(o.input_tokens), after ? pct(base.input_tokens, o.input_tokens) : '', false)}
      ${row('of which image', fmt(o.image_tokens), after ? pct(base.image_tokens, o.image_tokens) : '', false)}
      ${row('Total time', o.seconds + ' s', after ? pct(base.seconds, o.seconds) : '', after && o.seconds > base.seconds)}
      ${row('Model calls', fmt(o.model_calls), after ? pct(base.model_calls, o.model_calls) : '', false)}</div>`;
    const row = (k, v, dlt, bad) => `<div class="metric"><span>${k}</span><b>${v}${dlt ? `<span class="delta${bad ? ' bad' : ''}">${dlt}</span>` : ''}</b></div>`;
    box.innerHTML = `<div class="cmp">${col('V1 naive', `${a.photos} photos, ${a.turns} questions, avg of ${a.runs} runs`, a, a, false)}${col('V5 final', `${b.photos} photos, ${b.turns} questions, avg of ${b.runs} runs`, b, a, true)}</div>`;
  }).catch(() => { box.innerHTML = '<div class="empty">Results unavailable (server not reachable).</div>'; });
})();
