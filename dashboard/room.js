// Live map of the restaurant: a square, the robot in the middle, three tables and the kitchen in the corners.
// Room.mount(element, { onGo(key), dark }) then room.update(info from /api/robot)
const Room = (() => {
  const AR = { table1: 'طاولة 1', table2: 'طاولة 2', table3: 'طاولة 3', kitchen: 'المطبخ', reception: 'الاستقبال' };
  const wrap = (a) => ((a + 180) % 360 + 360) % 360 - 180;
  function mount(root, opt = {}) {
    const C = opt.dark ? { floor: '#0f3a41', line: '#1b525a', ink: '#eafcff', table: '#f4e3c8', top: '#fff7e8', chair: '#c98d4e', zone: '#17474f' }
      : { floor: '#d9e7f0', line: '#c3d6e3', ink: '#0f3550', table: '#c98d4e', top: '#fff', chair: '#e7b77d', zone: '#e9f3f9' };
    const chairs = [0, 90, 180, 270].map((a) => `<rect x="-15" y="-60" width="30" height="20" rx="9" fill="${C.chair}" transform="rotate(${a + 45})"/>`).join('');
    const spot = (k) => k === 'kitchen'
      ? `<rect x="-62" y="-48" width="124" height="96" rx="16" fill="#20262d"/><rect x="-52" y="-38" width="104" height="76" rx="9" fill="#39424c"/><g fill="none" stroke="#ff9a3d" stroke-width="5"><circle cx="-26" cy="-12" r="15"/><circle cx="26" cy="-12" r="15"/></g><circle class="fire" cx="-26" cy="-12" r="8" fill="#ffb45a"/><rect x="-40" y="16" width="80" height="12" rx="6" fill="#e8eef2"/>`
      : `${chairs}<circle r="43" fill="${C.table}"/><circle r="36" fill="${C.top}"/><text y="13" text-anchor="middle" font-size="36" font-weight="800" fill="#0f3550">${k.slice(5)}</text>`;
    root.innerHTML = `<svg viewBox="0 0 700 700" role="img" aria-label="خريطة المطعم" style="display:block;width:100%;height:100%;font-family:inherit;touch-action:manipulation">
      <defs><radialGradient id="rb"><stop offset="0" stop-color="#55d6fb" stop-opacity=".75"/><stop offset="1" stop-color="#55d6fb" stop-opacity="0"/></radialGradient></defs>
      <rect x="8" y="8" width="684" height="684" rx="34" fill="${C.floor}"/>
      <path d="${[1, 2, 3, 4, 5, 6].map((i) => `M${8 + i * 97.7} 8V692M8 ${8 + i * 97.7}H692`).join('')}" stroke="${C.line}" stroke-width="2"/>
      <g class="home" data-go="reception" tabindex="0" role="button" aria-label="رجوع للاستقبال" style="cursor:pointer"><circle cx="350" cy="350" r="82" fill="${C.zone}"/><circle cx="350" cy="350" r="82" fill="none" stroke="#1a9ac4" stroke-width="4" stroke-dasharray="4 12" stroke-linecap="round"/><text x="350" y="462" text-anchor="middle" font-size="24" font-weight="700" fill="${C.ink}">الاستقبال</text></g>
      <path class="way" fill="none" stroke="#1a9ac4" stroke-width="7" stroke-linecap="round" stroke-dasharray="2 18"/><path class="trail" fill="none" stroke="#55d6fb" stroke-width="16" stroke-linecap="round" stroke-linejoin="round" opacity=".45"/>
      ${['table1', 'table2', 'table3', 'kitchen'].map((k) => `<g class="spot" data-go="${k}" tabindex="0" role="button" aria-label="${AR[k]}" style="cursor:pointer"><circle r="78" fill="transparent"/><circle class="aim" r="72" fill="none" stroke="#1a9ac4" stroke-width="6" opacity="0"/>${spot(k)}<g class="load"></g></g>`).join('')}
      <g class="bot" style="pointer-events:none"><g class="face"><path class="eye" d="M0 0L-95-150A178 178 0 0 1 95-150Z" fill="url(#rb)"/><g class="wall" opacity="0"><path d="M-30-62Q0-74 30-62" fill="none" stroke="#ff5a4d" stroke-width="9" stroke-linecap="round"/></g><rect x="-31" y="-34" width="62" height="68" rx="20" fill="#0b0e12" stroke="#55d6fb" stroke-width="4"/><g fill="#23303a"><rect x="-41" y="-30" width="11" height="22" rx="4"/><rect x="30" y="-30" width="11" height="22" rx="4"/><rect x="-41" y="9" width="11" height="22" rx="4"/><rect x="30" y="9" width="11" height="22" rx="4"/></g><circle cx="-12" cy="-13" r="7" fill="#7beaff"/><circle cx="12" cy="-13" r="7" fill="#7beaff"/><rect x="-20" y="5" width="40" height="17" rx="7" fill="#17222b"/></g></g></svg>`;
    const q = (s) => root.querySelector(s), bot = q('.bot'), face = q('.face');
    root.querySelectorAll('[data-go]').forEach((g) => { const go = () => opt.onGo && opt.onGo(g.dataset.go, AR[g.dataset.go]); g.onclick = go; g.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } }; });
    let ang = { table1: 45, table2: 135, table3: 225, kitchen: 315 }, base = 45, want = { x: 0, y: 0, h: 0 }, at = { x: 0, y: 0, h: 0 }, info = null, trail = [];
    const xy = (a, r) => [350 + r * Math.sin(a * Math.PI / 180), 350 - r * Math.cos(a * Math.PI / 180)];
    function place() {                                                   // corners in the order the robot really found them
      const m = info?.pose?.map || {}, keys = Object.keys(ang);
      if (m.table1 !== undefined && keys.every((k) => m[k] !== undefined)) { const o = keys.slice().sort((a, b) => ((m[a] - m.table1 + 360) % 360) - ((m[b] - m.table1 + 360) % 360)); o.forEach((k, i) => { ang[k] = (45 + i * 90) % 360; }); }
      root.querySelectorAll('.spot').forEach((g) => { const [x, y] = xy(ang[g.dataset.go], 352); g.setAttribute('transform', `translate(${x} ${y})`); });
    }
    place();
    function heading() {                                                 // robot angles -> map angles, using the nearest marker it knows
      const p = info.pose, m = p.map; let best = null; for (const k in ang) if (m[k] !== undefined) { const d = wrap(p.heading - m[k]); if (!best || Math.abs(d) < Math.abs(best.d)) best = { d, k }; }
      return best ? ang[best.k] + best.d : p.heading + 45;
    }
    let last = performance.now();
    function frame(t) {
      requestAnimationFrame(frame); if (document.hidden) return; const dt = Math.min(.1, (t - last) / 1000), k = 1 - Math.exp(-7 * dt); last = t;
      at.x += (want.x - at.x) * k; at.y += (want.y - at.y) * k; at.h += wrap(want.h - at.h) * k;
      const slide = info?.avoiding ? Math.sin(t / 260) * 5 : 0;
      bot.setAttribute('transform', `translate(${(350 + at.x).toFixed(1)} ${(350 + at.y).toFixed(1)})`); face.setAttribute('transform', `rotate(${(at.h + slide).toFixed(1)}) scale(1.12)`);
      q('.eye').setAttribute('opacity', info?.phase === 'look' ? .6 + .4 * Math.sin(t / 130) : .75); q('.fire')?.setAttribute('r', 7 + Math.sin(t / 120) * 2);
      const tail = trail[trail.length - 1]; if (!tail || Math.hypot(tail[0] - at.x, tail[1] - at.y) > 7) { trail.push([at.x, at.y, t]); } trail = trail.filter((p) => t - p[2] < 5000).slice(-70);
      q('.trail').setAttribute('d', trail.length > 1 ? 'M' + trail.map((p) => `${(350 + p[0]).toFixed(0)} ${(350 + p[1]).toFixed(0)}`).join('L') : '');
      q('.way').setAttribute('stroke-dashoffset', (-t / 22).toFixed(0));
    }
    requestAnimationFrame(frame);
    return {
      update(r) {
        info = r; const p = r.pose || {}; place();
        const key = r.away ? r.at : null, a = key && ang[key] !== undefined ? ang[key] : null, full = Math.max(40, (p.dist?.[key] || 120) - (p.stop_cm || 60));
        const d = a === null ? 0 : Math.min(1, (r.mode === 'idle' && !p.out_cm ? 1 : p.out_cm / full)) * 232; const [x, y] = a === null ? [350, 350] : xy(a, d); want = { x: x - 350, y: y - 350, h: p.heading === undefined ? 0 : heading() };
        const goal = r.mode === 'goto' ? r.target : null; root.querySelectorAll('.spot').forEach((g) => { g.querySelector('.aim').setAttribute('opacity', g.dataset.go === goal || (r.mode === 'idle' && g.dataset.go === key) ? 1 : 0); });
        q('.way').setAttribute('d', goal && ang[goal] !== undefined ? `M350 350L${xy(ang[goal], 270).join(' ')}` : goal === 'reception' && a !== null ? `M${xy(a, 232).join(' ')}L350 350` : '');
        q('.wall').setAttribute('opacity', r.blocked || (r.obstacle_cm !== null && r.obstacle_cm <= 25) ? 1 : 0);
      },
      plates(byTable) { root.querySelectorAll('.spot').forEach((g) => { const o = byTable[g.dataset.go]; g.querySelector('.load').innerHTML = o ? `<g transform="translate(44 -46)"><circle r="21" fill="#ffb45a"/><text y="8" text-anchor="middle" font-size="22" font-weight="800" fill="#2a1400">${o}</text></g>` : ''; }); },
    };
  }
  // the robot's own words -> a sentence for people
  const NAMES = { 'Table 1': 'طاولة 1', 'Table 2': 'طاولة 2', 'Table 3': 'طاولة 3', Kitchen: 'المطبخ' };
  const to = (n) => (n === 'المطبخ' ? 'عالمطبخ' : n === 'الاستقبال' ? 'عالاستقبال' : 'على ' + n);
  function say(r) {
    let s = r.status || ''; const w = r.target ? AR[r.target] || 'الويتر' : ''; let m;
    if (/not answering/.test(s)) return 'انقطع واي فاي السيارة، عم يرجع لحاله';
    if (r.avoiding) return 'في غرض بطريقي، عم لفّ من حواليه';
    if (r.blocked) return `في شي قدامي (${r.obstacle_cm} سم)، عم استنى شوي`;
    if ((m = s.match(/Driving to .*: (\d+) cm/))) return `رايح ${to(w)}، باقي ${m[1]} سم`;
    if ((m = s.match(/Going back to the center: (\d+)/))) return `راجع عالاستقبال، باقي ${m[1]} سم`;
    if (/Lost sight/.test(s)) return `ضيّعت ${w} لحظة، عم شوف وين كان`;
    if (/any marker/.test(s)) return 'عم دوّر على أي ماركر';
    if (/No marker in sight/.test(s)) return 'ما شفت ولا ماركر';
    if (/Learning the room/.test(s)) return 'عم اتعرف عالمكان';
    if (/Looking|Turning to where|Found/.test(s)) return `عم دوّر على ${w}`;
    if (/Going back/.test(s)) return 'راجع عالاستقبال'; if (/Going to/.test(s)) return `رايح ${to(w)}`;
    if ((m = s.match(/Arrived at (.*?) ✓/))) return `وصلت ${to(NAMES[m[1]] || m[1])}`;
    if ((m = s.match(/Could not find (.*?) -/))) return `ما لقيت ${NAMES[m[1]] || m[1]}، رجعت عالنص`;
    if (/Learned the room/.test(s)) return 'حفظت المكان'; if (/Following/.test(s)) return 'عم الحق الويتر'; if (/Manual/.test(s)) return 'عم تسوقوني بإيدكم'; if (/Patrol/.test(s)) return 'عم بعمل جولة';
    return r.away ? 'وقفت هون' : 'بالاستقبال، ناطر الزباين';
  }
  return { mount, say, to, AR };
})();
