// Shared robot panel for the Admin and Kitchen dashboards:
//   live camera · status · 3 modes (Manual 10-arrow pad / Voice / Auto) · big STOP
// Usage:  RobotPanel.mount(document.getElementById('robotPanel'), { theme: 'dark' | 'light' })
// Needs common.js ($, esc, api, toast).

const RobotPanel = (() => {
  const PAD = [
    ['FL', '↖', 'Forward-left'], ['F', '↑', 'Forward'], ['FR', '↗', 'Forward-right'],
    ['L', '←', 'Slide left'], ['H', '🔔', 'Horn'], ['R', '→', 'Slide right'],
    ['BL', '↙', 'Back-left'], ['B', '↓', 'Back'], ['BR', '↘', 'Back-right'],
  ];
  // keyboard: arrows / WASD, Q E Z C for diagonals, J K to turn, space = stop
  const KEYS = {
    ArrowUp: 'F', ArrowDown: 'B', ArrowLeft: 'L', ArrowRight: 'R',
    w: 'F', s: 'B', a: 'L', d: 'R', q: 'FL', e: 'FR', z: 'BL', c: 'BR', j: 'CCW', k: 'CW',
  };

  function html() {
    return `
    <div class="rp-head">
      <h3>🤖 Robot</h3>
      <span class="rp-link" data-rp="link">…</span>
      <button class="rp-stop" data-rp-stop>■ STOP</button>
    </div>
    <div class="rp-jobs">
      <span class="rp-now" data-rp="now">–</span>
      <span class="rp-queue" data-rp="queue"></span>
      <span class="rp-load" data-rp="load"></span>
      <button class="rp-call" data-call>📣 Call robot to kitchen</button>
    </div>
    <div class="rp-body">
      <div class="rp-left">
        <div class="rp-cam">
          <span class="rp-cammsg" data-rp="cammsg">📷 Robot camera offline</span>
          <img data-rp="img" alt="Robot camera" class="hidden">
          <span class="rp-live hidden" data-rp="live">● LIVE</span>
          <span class="rp-fps" data-rp="fps"></span>
        </div>
        <div class="rp-lines">
          <div>🧭 <span data-rp="status">–</span></div>
          <div>📍 <span data-rp="loc">–</span></div>
          <div>📏 <span data-rp="obs">–</span></div>
          <div>💡 <span data-rp="light">–</span></div>
          <div>🗣️ <span data-rp="voice">–</span></div>
        </div>
      </div>
      <div class="rp-right">
        <div class="rp-tabs">
          <button data-rp-tab="manual" class="on">🕹️ Manual</button>
          <button data-rp-tab="voice">🎤 Voice</button>
          <button data-rp-tab="auto">🤖 Auto</button>
        </div>

        <div class="rp-pane" data-rp-pane="manual">
          <div class="rp-pad">
            ${PAD.map(([m, icon, t]) => `<button data-move="${m}" title="${t}" class="${m === 'H' ? 'horn' : ''}">${icon}</button>`).join('')}
          </div>
          <div class="rp-turn">
            <button data-move="CCW" title="Turn left on the spot">⟲<small>Turn</small></button>
            <button class="rp-stop2" data-rp-stop>■ STOP</button>
            <button data-move="CW" title="Turn right on the spot">⟳<small>Turn</small></button>
          </div>
          <label class="rp-speed">Speed <input type="range" min="80" max="255" step="5" value="170" data-rp="speed"><b data-rp="speedv">170</b></label>
          <div class="rp-hint">Hold an arrow to drive – let go and it stops. Keyboard: arrows / W A S D, Q E Z C diagonals, J K turn, Space stop.</div>
        </div>

        <div class="rp-pane hidden" data-rp-pane="voice">
          <div class="rp-vstate"><b data-rp="vstate">–</b><span data-rp="vmic"></span></div>
          <div class="rp-btns rp-lang">
            <span>Language:</span>
            <button data-vlang="ar">عربي</button><button data-vlang="en">English</button>
            <span class="rp-tts" data-rp="tts"></span>
          </div>
          <div class="rp-btns">
            <button data-voice="reception" class="primary">▶ Start service</button>
            <button data-voice="new_guest">👋 New guest</button>
            <button data-voice="skip" title="Pretend the robot arrived (if it can't find a marker)">⏭ Skip step</button>
            <button data-voice="off">⏹ Voice off</button>
          </div>
          <div class="rp-chat" data-rp="chat"></div>
          <form class="rp-say" data-rp="sayform">
            <input data-rp="say" placeholder="Type what the guest says (test without a mic)…" autocomplete="off">
            <button>Send</button>
          </form>
        </div>

        <div class="rp-pane hidden" data-rp-pane="auto">
          <div class="rp-auto" data-rp="targets"></div>
          <div class="rp-btns">
            <button data-center="go">⟲ Back to center</button>
            <button data-center="here">📍 It's on the center now</button>
            <button data-patrol>🛡️ Patrol</button>
          </div>
          <div class="rp-seen" data-rp="seen"></div>
        </div>
      </div>
    </div>`;
  }

  function mount(root, opts = {}) {
    root.classList.add('rp', opts.theme === 'dark' ? 'rp-dark' : 'rp-light');
    root.innerHTML = html();
    const q = (k) => root.querySelector(`[data-rp="${k}"]`);
    let targetsKey = '';
    let held = null;
    let holdTimer = null;

    // ---------------- tabs
    root.querySelectorAll('[data-rp-tab]').forEach((b) => b.onclick = () => {
      root.querySelectorAll('[data-rp-tab]').forEach((x) => x.classList.toggle('on', x === b));
      root.querySelectorAll('[data-rp-pane]').forEach((p) => p.classList.toggle('hidden', p.dataset.rpPane !== b.dataset.rpTab));
    });

    // ---------------- STOP
    const stop = async () => {
      release();
      try { await api('/api/robot/stop', {}); toast('🛑 Robot stopped'); } catch (_) { toast('Robot not reachable'); }
      refresh();
    };
    root.querySelectorAll('[data-rp-stop]').forEach((b) => b.onclick = stop);

    // ---------------- hold-to-drive pad
    const speed = () => +q('speed').value;
    q('speed').oninput = () => { q('speedv').textContent = q('speed').value; };
    const send = (m) => fetch('/api/robot/hold', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ move: m, speed: speed() }) }).catch(() => {});
    function press(m, btn) {
      if (m === 'H') { api('/api/robot/horn', {}).catch(() => {}); return; }
      if (held === m) return;
      release(false);
      held = m;
      if (btn) btn.classList.add('down');
      send(m);
      holdTimer = setInterval(() => send(m), 250);
    }
    function release(sendStop = true) {
      if (!held) return;
      clearInterval(holdTimer);
      root.querySelectorAll('[data-move].down').forEach((b) => b.classList.remove('down'));
      held = null;
      if (sendStop) send('S');
    }
    root.querySelectorAll('[data-move]').forEach((b) => {
      const m = b.dataset.move;
      b.addEventListener('pointerdown', (e) => { e.preventDefault(); b.setPointerCapture?.(e.pointerId); press(m, b); });
      b.addEventListener('pointerup', () => release());
      b.addEventListener('pointercancel', () => release());
      b.addEventListener('lostpointercapture', () => release());
      b.addEventListener('contextmenu', (e) => e.preventDefault());
    });
    window.addEventListener('blur', () => release());
    document.addEventListener('visibilitychange', () => { if (document.hidden) release(); });
    const typing = (e) => /INPUT|TEXTAREA|SELECT/.test(e.target.tagName);
    document.addEventListener('keydown', (e) => {
      if (typing(e) || e.repeat) return;
      if (e.key === ' ') { e.preventDefault(); stop(); return; }
      const m = KEYS[e.key] || KEYS[e.key.toLowerCase()];
      if (m) { e.preventDefault(); press(m, root.querySelector(`[data-move="${m}"]`)); }
    });
    document.addEventListener('keyup', (e) => {
      const m = KEYS[e.key] || KEYS[e.key.toLowerCase()];
      if (m && m === held) release();
    });

    // ---------------- voice
    root.querySelectorAll('[data-voice]').forEach((b) => b.onclick = async () => {
      const a = b.dataset.voice;
      try {
        if (a === 'reception') await api('/api/voice/reception', { on: true });
        else if (a === 'off') await api('/api/voice/reception', { on: false });
        else await api('/api/voice/' + a, {});
      } catch (_) { toast('Voice command failed'); }
      refresh();
    });
    q('sayform').onsubmit = async (e) => {
      e.preventDefault();
      const t = q('say').value.trim();
      if (!t) return;
      q('say').value = '';
      try { await api('/api/voice/text', { text: t }); } catch (_) { toast('Could not send'); }
      refresh();
    };

    // ---------------- jobs (kitchen calls, delivery)
    root.addEventListener('click', async (e) => {
      const call = e.target.closest('[data-call]');
      const load = e.target.closest('[data-load]');
      const cancel = e.target.closest('[data-cancel]');
      const lang = e.target.closest('[data-vlang]');
      try {
        if (call) { await api('/api/robot/job', { action: 'call' }); toast('📣 Robot is coming to the kitchen'); }
        if (load) { await api('/api/robot/job', { action: 'loaded', table: +load.dataset.load }); toast('🤖 Taking the food to Table ' + load.dataset.load); }
        if (cancel) await api('/api/robot/job', { action: 'cancel', id: +cancel.dataset.cancel });
        if (lang) await api('/api/voice/lang', { lang: lang.dataset.vlang });
      } catch (_) { toast('Robot command failed'); }
      if (call || load || cancel || lang) refresh();
    });

    // ---------------- auto
    root.addEventListener('click', async (e) => {
      const g = e.target.closest('[data-go]');
      const c = e.target.closest('[data-center]');
      const p = e.target.closest('[data-patrol]');
      try {
        if (g) { await api('/api/robot/goto', { target: g.dataset.go }); toast('🤖 On the way to ' + g.textContent.trim()); }
        if (c) { await api('/api/robot/center', { action: c.dataset.center }); if (c.dataset.center === 'here') toast('📍 Robot is on the center point'); }
        if (p) await api('/api/robot/patrol', {});
      } catch (_) { toast('Robot command failed'); }
      if (g || c || p) refresh();
    });

    // ---------------- camera
    const img = q('img');
    img.onload = () => { delete img.dataset.loading; img.classList.remove('hidden'); q('live').classList.remove('hidden'); q('cammsg').classList.add('hidden'); };
    img.onerror = () => { delete img.dataset.loading; img.classList.add('hidden'); q('live').classList.add('hidden'); q('cammsg').classList.remove('hidden'); };

    // ---------------- refresh
    async function refresh() {
      let r, c, v;
      try { [r, c, v] = await Promise.all([api('/api/robot'), api('/api/camera'), api('/api/voice')]); }
      catch (_) { q('link').textContent = '⚠️ server offline'; return; }

      q('link').textContent = !r.robot_url ? 'simulation (no ESP32)'
        : r.link_ok === false ? '⚠️ robot not found – is it on, and on the same Wi-Fi?' : (r.link_ok ? '✅ connected ' + r.robot_url.replace('http://', '') : '…');
      q('link').className = 'rp-link ' + (r.link_ok ? 'ok' : r.link_ok === false ? 'bad' : '');
      q('status').textContent = r.status + (r.search && (r.phase === 'look' || r.phase === 'turn') ? ` · circle ${r.search.circle}/${r.search.circles}` : '');
      q('loc').textContent = r.location || '–';
      q('obs').textContent = r.obstacle_cm == null ? 'obstacle sensor: –' : (r.obstacle_cm <= 20 ? `⛔ obstacle ${r.obstacle_cm} cm` : `free ahead ${r.obstacle_cm} cm`);
      q('light').textContent = c.light == null ? 'light: –' : `light ${c.light}` + (c.senses && c.senses.lamp ? ' · dark, robot lamp ON' : c.light < 45 ? ' · dim' : ' · ok');
      q('voice').textContent = (v.state_label || v.state) + (v.table ? ` · Table ${v.table}` : '');

      // camera
      q('fps').textContent = c.online && c.fps ? `${Math.round(c.fps)} fps` : '';
      if (c.online && img.classList.contains('hidden') && !img.dataset.loading) { img.dataset.loading = '1'; img.src = '/video_feed?t=' + Date.now(); }
      if (!c.online) { img.classList.add('hidden'); q('live').classList.add('hidden'); q('cammsg').classList.remove('hidden'); q('cammsg').textContent = '📷 ' + (c.status || 'Robot camera offline'); }

      // jobs
      const job = v.job;
      const where = (v.where || '').replace(/^table(\d+)$/, 'Table $1');
      q('now').innerHTML = `<b>${esc(v.state_label || v.state)}</b>` + (where ? ` <small>· at ${esc(where)}</small>` : '');
      q('queue').innerHTML = (v.queue || []).map((j) => `<span class="chip ${j.kind}">${j.kind === 'kitchen' ? '🍳 Kitchen' + (j.table ? ' → T' + j.table : '') : '🚪 Guest'}`
        + ` <small>${j.wait_s}s</small><button data-cancel="${j.id}" title="Remove">×</button></span>`).join('') || '<span class="muted small">no jobs waiting</span>';
      if (v.state === 'at_kitchen') {
        const tabs = job && job.table ? [job.table] : (v.tables || []);
        q('load').innerHTML = tabs.map((t) => `<button class="go" data-load="${t}">✅ Food is on → Table ${t}</button>`).join('');
      } else q('load').innerHTML = '';

      // voice
      root.querySelectorAll('[data-vlang]').forEach((b) => b.classList.toggle('on', b.dataset.vlang === v.lang));
      const tts = v.tts || {};
      q('tts').textContent = tts.ar && /ready/.test(tts.ar) ? '🔊 laptop voice ready' : '🔊 laptop voice not installed (phone voice)';
      q('vstate').textContent = (v.state_label || v.state) + (v.table ? ` · Table ${v.table}` : '') + (v.thinking ? ' · 🤔 thinking…' : '');
      const mic = v.mic || {};
      q('vmic').textContent = mic.mode === 'off' ? '🎤 mic off' : mic.listening ? '🎤 listening' : '🎤 ' + (mic.status || 'not ready');
      const log = (v.log || []).slice(-8);
      const chatKey = JSON.stringify(log);
      if (q('chat').dataset.k !== chatKey) {
        q('chat').dataset.k = chatKey;
        q('chat').innerHTML = log.length
          ? log.map((l) => `<div class="${l.who === 'guest' ? 'g' : 'r'}"><small>${esc(l.at)}</small>${l.who === 'guest' ? '🙂' : '🤖'} ${esc(l.text)}</div>`).join('')
          : '<div class="muted">No conversation yet.</div>';
        q('chat').scrollTop = q('chat').scrollHeight;
      }

      // auto targets
      const key = JSON.stringify(r.targets);
      if (key !== targetsKey) {
        targetsKey = key;
        q('targets').innerHTML = r.targets.map((t) => {
          const icon = t.key === 'kitchen' ? '🍳' : t.key === 'reception' ? '🚪' : t.key === 'follow' ? '🚶' : '🍽️';
          return `<button data-go="${esc(t.key)}" class="${t.key === 'follow' ? 'follow' : ''}">${icon} ${esc(t.name)}<small>marker ${t.id}</small></button>`;
        }).join('');
      }
      root.querySelectorAll('[data-go]').forEach((b) => b.classList.toggle('on', (r.mode === 'goto' || r.mode === 'follow') && r.target === b.dataset.go));
      q('seen').innerHTML = r.visible.length
        ? r.visible.map((m) => `<span>🎯 ${esc(m.name)} · ${m.distance_cm ?? '?'} cm · ${m.angle_deg > 0 ? '+' : ''}${m.angle_deg}°</span>`).join('')
        : '<span class="muted">No markers in view</span>';
    }

    refresh();
    setInterval(refresh, 1000);
    return { refresh };
  }

  return { mount };
})();
