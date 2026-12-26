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

  // results: read from the saved evaluation runs (the same data as the replay site)
  const box = document.getElementById('cmp');
  fetch('/replay/data.json').then(r => r.json()).then(D => {
    const fin = D.final || 'v5-fallback', a = D.summary['v1-naive'], b = D.summary[fin];
    if (!a || !b) throw new Error('no data');
    const less = (x, y) => Math.round(100 - 100 * y / x);
    const speed = Math.round(a.followup_median_s / b.followup_median_s);
    const h = D.holdout_summary || {}, h1 = h['v1-naive'], h4 = h['v4-final'], h5 = h[fin];
    const win = (v, cls, t, s2) => `<div class="win"><b class="${cls}" data-to="${v}">${v}</b><span>${t}</span><small>${s2}</small></div>`;
    const bar = (k, sub, x, y, fmtv, good) => {
      const mx = Math.max(x, y);
      return `<div class="brow"><div class="k">${k}<small>${sub}</small></div><div class="pair">
        <div class="pr"><span class="lab">V1</span><div class="track"><div class="fill v1" data-w="${100 * x / mx}">${fmtv(x)}</div></div></div>
        <div class="pr"><span class="lab">V5</span><div class="track"><div class="fill v5${good ? ' good' : ''}" data-w="${100 * y / mx}">${fmtv(y)}</div></div></div></div></div>`;
    };
    box.innerHTML = `<div class="wins">
        ${win('−' + less(a.input_tokens, b.input_tokens) + '%', 'acc', 'input tokens per run', `${fmt(a.input_tokens)} → ${fmt(b.input_tokens)}`)}
        ${win('−' + less(a.image_tokens, b.image_tokens) + '%', 'acc', 'photo tokens per run', `${fmt(a.image_tokens)} → ${fmt(b.image_tokens)}`)}
        ${win(speed + '×', 'acc', 'faster follow-ups', `median ${a.followup_median_s.toFixed(1)} s → ${b.followup_median_s.toFixed(1)} s`)}
        ${win(b.correct + '/' + b.questions, 'ok', 'answers correct', `same as V1 (${a.correct}/${a.questions})`)}
      </div>
      <div class="bars"><div class="head"><h3>V1 naive vs V5 final</h3><span class="tag">per run · ${b.photos} photos × 2 questions · averaged over ${b.runs} runs</span></div>
        ${bar('Input tokens', 'everything sent to Gemini', a.input_tokens, b.input_tokens, fmt)}
        ${bar('Photo tokens', 'the photo’s share of it', a.image_tokens, b.image_tokens, fmt)}
        ${bar('Follow-up time', 'median, 2nd question', a.followup_median_s, b.followup_median_s, v => v.toFixed(1) + ' s')}
        ${bar('Model calls', 'per run of 34 questions', a.model_calls, b.model_calls, fmt)}
        ${bar('Answers correct', 'string-checked against the page', a.correct, b.correct, v => v + '/' + a.questions, true)}
      </div>
      ${h1 && h5 ? `<div class="holdout">
        <div><h4>10 photos it had never seen</h4><p>Answer keys written before the run. Caught a failure 68/68 had hidden.</p></div>
        <div><div class="v">V1 naive</div><div class="s good">${h1.correct}/${h1.questions}</div><div class="why">photo on every call</div></div>
        ${h4 ? `<div><div class="v">V4</div><div class="s bad">${h4.correct}/${h4.questions}</div><div class="why">Gemini refused to transcribe (RECITATION)</div></div>` : ''}
        <div><div class="v">V5 final</div><div class="s good">${h5.correct}/${h5.questions}</div><div class="why">re-reads in its own words · −${less(h1.input_tokens, h5.input_tokens)}% tokens</div></div>
      </div>` : ''}`;
    const go = () => box.querySelectorAll('.fill').forEach(f => f.style.width = f.dataset.w + '%');
    const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { go(); io.disconnect(); } }, { threshold: .25 });
    io.observe(box);
  }).catch(() => { box.innerHTML = '<div class="empty">Results unavailable.</div>'; });
})();
