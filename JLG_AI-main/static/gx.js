/* =========================================================
   JLG IA — Personalización estilo GX (se guarda en este navegador)
   ========================================================= */
(() => {
  const CLAVE = 'jlg-gx', CLAVE_IMG = 'jlg-gx-img';
  const TEMAS = [
    { id: 'jlg', n: 'JLG Lima', a1: '#c8ff4d', a2: '#36e0b4' },
    { id: 'carmesi', n: 'Carmesí', a1: '#fa1e4e', a2: '#ff7a1a' },
    { id: 'ultra', n: 'Ultravioleta', a1: '#a855f7', a2: '#ec4899' },
    { id: 'cian', n: 'Neón cian', a1: '#22d3ee', a2: '#3b82f6' },
    { id: 'matrix', n: 'Matrix', a1: '#39ff14', a2: '#00c46a' },
    { id: 'atardecer', n: 'Atardecer', a1: '#ffb347', a2: '#ff3d6e' },
    { id: 'vapor', n: 'Vaporwave', a1: '#ff71ce', a2: '#01cdfe' },
    { id: 'hielo', n: 'Hielo', a1: '#bdf4ff', a2: '#7c9cff' },
    { id: 'oro', n: 'Oro', a1: '#ffd84d', a2: '#ff9f1c' },
  ];
  const FUENTES = {
    inter: { n: 'Inter (por defecto)', body: '"Inter", system-ui, sans-serif', display: '"Sora", system-ui, sans-serif' },
    sora: { n: 'Sora', body: '"Sora", system-ui, sans-serif', display: '"Sora", system-ui, sans-serif' },
    gamer: { n: 'Gamer (Rajdhani + Orbitron)', body: '"Rajdhani", "Inter", sans-serif', display: '"Orbitron", "Sora", sans-serif',
      url: 'https://fonts.googleapis.com/css2?family=Orbitron:wght@500;600;700&family=Rajdhani:wght@500;600;700&display=swap' },
    mono: { n: 'Código (JetBrains Mono)', body: '"JetBrains Mono", ui-monospace, monospace', display: '"JetBrains Mono", ui-monospace, monospace' },
    sistema: { n: 'La del sistema', body: 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif', display: 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif' },
  };
  const FONDOS = [['malla', 'Malla'], ['aurora', 'Aurora'], ['retro', 'Retro'], ['liso', 'Liso'], ['imagen', 'Imagen']];
  const DEF = { tema: 'jlg', a1: '#c8ff4d', a2: '#36e0b4', fondo: 'malla', blur: 8, oscuridad: 55, rgb: false, rgbVel: 20,
    sonidos: false, pack: 'arcade', vol: 40, fuente: 'inter', texto: 15.5, cristal: 85, anim: true };
  let cfg = { ...DEF };
  try { cfg = { ...DEF, ...JSON.parse(localStorage.getItem(CLAVE) || '{}') }; } catch {}
  const raiz = document.documentElement;
  const esHex = (h) => /^#[0-9a-f]{6}$/i.test(h || '');
  const hexRgb = (h) => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));

  // ---------- colores
  function ponerColor(nombre, r, g, b) {
    raiz.style.setProperty(`--${nombre}`, `rgb(${r} ${g} ${b})`);
    raiz.style.setProperty(`--${nombre}-rgb`, `${r} ${g} ${b}`);
  }
  function ponerAcentos(a1, a2) {
    if (esHex(a1)) ponerColor('lime', ...hexRgb(a1));
    if (esHex(a2)) ponerColor('teal', ...hexRgb(a2));
  }
  function rgbAHsl(r, g, b) {
    r /= 255; g /= 255; b /= 255;
    const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2;
    if (max === min) return [0, 0, l];
    const d = max - min, s = l > .5 ? d / (2 - max - min) : d / (max + min);
    const h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
    return [h * 60, s, l];
  }
  function hslARgb(h, s, l) {
    const k = n => (n + h / 30) % 12, a = s * Math.min(l, 1 - l);
    const f = n => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
    return [f(0), f(8), f(4)].map(v => Math.round(v * 255));
  }

  // ---------- modo RGB: los acentos recorren todo el círculo de color
  let rgbTimer = null, giro = 0;
  function arrancarRgb() {
    if (rgbTimer) return;
    const [h1, s1, l1] = rgbAHsl(...hexRgb(cfg.a1));
    const [h2, s2, l2] = rgbAHsl(...hexRgb(cfg.a2));
    rgbTimer = setInterval(() => {
      if (document.hidden) return;
      giro = (giro + 360 / (cfg.rgbVel * 20)) % 360;
      ponerColor('lime', ...hslARgb((h1 + giro) % 360, Math.max(s1, .75), Math.min(Math.max(l1, .5), .65)));
      ponerColor('teal', ...hslARgb((h2 + giro) % 360, Math.max(s2, .7), Math.min(Math.max(l2, .45), .6)));
    }, 50);
  }
  function pararRgb() { clearInterval(rgbTimer); rgbTimer = null; }

  // ---------- sonidos de interfaz (sintetizados, sin archivos)
  let audio = null;
  function nota(frecs, dur, tipo, vol, paso) {
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      if (audio.state === 'suspended') audio.resume();
      const t0 = audio.currentTime;
      frecs.forEach((f, i) => {
        const o = audio.createOscillator(), g = audio.createGain(), t = t0 + i * (paso || dur * .7);
        o.type = tipo; o.frequency.setValueAtTime(f, t);
        g.gain.setValueAtTime(0.0001, t);
        g.gain.exponentialRampToValueAtTime(Math.max(vol, 0.0002), t + 0.008);
        g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
        o.connect(g).connect(audio.destination);
        o.start(t); o.stop(t + dur + 0.02);
      });
    } catch {}
  }
  const PACKS = {
    arcade: { click: [[1250], .035, 'square', .25], enviar: [[520, 880], .07, 'square', .3], respuesta: [[660, 990, 1320], .09, 'triangle', .45], abrir: [[440, 660], .06, 'square', .25] },
    suave: { click: [[900], .05, 'sine', .35], enviar: [[600, 900], .1, 'sine', .4], respuesta: [[523, 659, 784], .16, 'sine', .45], abrir: [[500, 750], .09, 'sine', .3] },
    futuro: { click: [[2100], .025, 'sawtooth', .12], enviar: [[300, 600, 1200], .05, 'sawtooth', .18], respuesta: [[880, 1175, 1760], .1, 'triangle', .35], abrir: [[220, 440, 880], .05, 'sawtooth', .15] },
  };
  window.gxSonido = (que, forzar) => {
    if (!cfg.sonidos && !forzar) return;
    const p = (PACKS[cfg.pack] || PACKS.arcade)[que];
    if (p) nota(p[0], p[1], p[2], p[3] * (cfg.vol / 100) * 0.5);
  };
  document.addEventListener('pointerdown', (e) => {
    if (cfg.sonidos && e.target.closest && e.target.closest('button, .icon-btn, .card, select, .conv-item, .side-item, a.gx-btn')) window.gxSonido('click');
  }, true);

  // ---------- aplicar
  function guardar() { try { localStorage.setItem(CLAVE, JSON.stringify(cfg)); } catch {} }
  function aplicar() {
    pararRgb();
    ponerAcentos(cfg.a1, cfg.a2);
    if (cfg.rgb) arrancarRgb();
    const f = FUENTES[cfg.fuente] || FUENTES.inter;
    if (f.url && !document.querySelector(`link[data-gx-fuente="${cfg.fuente}"]`)) {
      const l = document.createElement('link');
      l.rel = 'stylesheet'; l.href = f.url; l.dataset.gxFuente = cfg.fuente;
      document.head.appendChild(l);
    }
    raiz.style.setProperty('--body', f.body);
    raiz.style.setProperty('--display', f.display);
    raiz.style.setProperty('--fs', `${cfg.texto}px`);
    raiz.style.setProperty('--side-alpha', String(cfg.cristal / 100));
    raiz.style.setProperty('--gx-blur', `${cfg.blur}px`);
    raiz.style.setProperty('--gx-osc', String(cfg.oscuridad / 100));
    const img = localStorage.getItem(CLAVE_IMG);
    raiz.style.setProperty('--gx-img', img ? `url("${img}")` : 'none');
    const fondo = (cfg.fondo === 'imagen' && !img) ? 'malla' : cfg.fondo;
    document.body.dataset.gxFondo = fondo;
    document.body.classList.toggle('gx-quieto', !cfg.anim);
    if (panel) refrescarPanel();
  }

  // ---------- panel
  let panel = null, velo = null;
  const fila = (txt, control, valor) => `<label class="gx-fila"><span>${txt}</span>${control}${valor !== undefined ? `<small data-v="${valor}"></small>` : ''}</label>`;
  const interruptor = (k) => `<span class="gx-sw"><input type="checkbox" data-k="${k}"><b></b></span>`;
  const rango = (k, min, max, paso) => `<input type="range" data-k="${k}" min="${min}" max="${max}" step="${paso || 1}">`;

  function crearPanel() {
    velo = document.createElement('div');
    velo.className = 'gx-scrim'; velo.hidden = true;
    velo.onclick = cerrar;
    panel = document.createElement('aside');
    panel.className = 'gx-panel'; panel.id = 'gxPanel'; panel.hidden = true;
    panel.setAttribute('aria-label', 'Personalizar JLG IA');
    panel.innerHTML = `
      <div class="gx-head"><span class="orb orb-sm"></span>
        <div><h2>Personalizar JLG IA</h2><p>Colores, fondo, modo RGB, fuente y sonidos.</p></div>
        <button class="icon-btn" type="button" data-gx="cerrar" title="Cerrar"><svg><use href="#i-close"/></svg></button></div>
      <div class="gx-body">
        <section class="gx-sec"><h3>Temas</h3><div class="gx-temas">${TEMAS.map(t =>
          `<button type="button" class="gx-tema" data-tema="${t.id}" style="--c1:${t.a1};--c2:${t.a2}"><i></i>${t.n}</button>`).join('')}</div></section>
        <section class="gx-sec"><h3>Color de acento</h3>
          <div class="gx-fila"><span>Colores</span><div class="gx-colores">
            <label>Principal <input type="color" data-k="a1"></label><label>Secundario <input type="color" data-k="a2"></label></div></div>
          ${fila('🌈 Modo RGB (colores en ciclo)', interruptor('rgb'))}
          ${fila('Velocidad del RGB', rango('rgbVel', 4, 60), 'rgbVel')}
        </section>
        <section class="gx-sec"><h3>Fondo</h3>
          <div class="gx-fondos">${FONDOS.map(([id, n]) => `<button type="button" class="gx-fondo" data-fondo="${id}">${n}</button>`).join('')}</div>
          <div class="gx-img-acc"><button type="button" class="gx-btn" data-gx="subir">🖼️ Subir imagen</button>
            <button type="button" class="gx-btn" data-gx="quitar-img">Quitar imagen</button>
            <input type="file" accept="image/*" hidden data-gx="archivo"></div>
          ${fila('Desenfoque de la imagen', rango('blur', 0, 24), 'blur')}
          ${fila('Oscurecer la imagen', rango('oscuridad', 0, 90), 'oscuridad')}
        </section>
        <section class="gx-sec"><h3>Interfaz</h3>
          ${fila('Fuente', `<select data-k="fuente">${Object.entries(FUENTES).map(([k, f]) => `<option value="${k}">${f.n}</option>`).join('')}</select>`)}
          ${fila('Tamaño del texto', rango('texto', 13, 19, .5), 'texto')}
          ${fila('Opacidad del panel lateral', rango('cristal', 30, 100), 'cristal')}
          ${fila('Animaciones (núcleo y fondo)', interruptor('anim'))}
        </section>
        <section class="gx-sec"><h3>Sonidos</h3>
          ${fila('🔊 Sonidos de la interfaz', interruptor('sonidos'))}
          ${fila('Estilo', `<select data-k="pack"><option value="arcade">Arcade</option><option value="suave">Suave</option><option value="futuro">Futurista</option></select>`)}
          ${fila('Volumen', rango('vol', 0, 100), 'vol')}
          <button type="button" class="gx-btn" data-gx="probar">▶ Probar sonido</button>
          <p class="gx-nota">Suenan al pulsar botones, al enviar un mensaje y cuando llega la respuesta.</p>
        </section>
      </div>
      <div class="gx-foot"><button type="button" class="gx-btn" data-gx="reset">Restablecer</button>
        <button type="button" class="btn-primary" data-gx="cerrar">Listo</button></div>`;
    document.body.append(velo, panel);

    panel.addEventListener('input', (e) => {
      const k = e.target.dataset.k;
      if (!k) return;
      let v = e.target.type === 'checkbox' ? e.target.checked : e.target.type === 'range' ? Number(e.target.value) : e.target.value;
      cfg[k] = v;
      if (k === 'a1' || k === 'a2') cfg.tema = 'propio';
      guardar(); aplicar();
    });
    panel.addEventListener('click', (e) => {
      const tema = e.target.closest('[data-tema]');
      if (tema) {
        const t = TEMAS.find(x => x.id === tema.dataset.tema);
        Object.assign(cfg, { tema: t.id, a1: t.a1, a2: t.a2 });
        guardar(); aplicar(); return;
      }
      const fondo = e.target.closest('[data-fondo]');
      if (fondo) {
        if (fondo.dataset.fondo === 'imagen' && !localStorage.getItem(CLAVE_IMG)) { panel.querySelector('[data-gx="archivo"]').click(); return; }
        cfg.fondo = fondo.dataset.fondo; guardar(); aplicar(); return;
      }
      const acc = e.target.closest('[data-gx]')?.dataset.gx;
      if (acc === 'cerrar') cerrar();
      else if (acc === 'subir') panel.querySelector('[data-gx="archivo"]').click();
      else if (acc === 'quitar-img') { localStorage.removeItem(CLAVE_IMG); if (cfg.fondo === 'imagen') cfg.fondo = 'malla'; guardar(); aplicar(); }
      else if (acc === 'probar') { window.gxSonido('enviar', true); setTimeout(() => window.gxSonido('respuesta', true), 260); }
      else if (acc === 'reset') {
        cfg = { ...DEF }; localStorage.removeItem(CLAVE_IMG); guardar(); aplicar();
        window.mostrarToast && window.mostrarToast('Personalización restablecida', null, 2500);
      }
    });
    panel.querySelector('[data-gx="archivo"]').addEventListener('change', async (e) => {
      const f = e.target.files[0];
      e.target.value = '';
      if (!f) return;
      try {
        const url = await reducirImagen(f, 1920, .82);
        localStorage.setItem(CLAVE_IMG, url);
        cfg.fondo = 'imagen'; guardar(); aplicar();
      } catch {
        window.mostrarToast && window.mostrarToast('Esa imagen es demasiado grande para guardarla; prueba con otra.', null, 4000);
      }
    });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !panel.hidden) cerrar(); });
  }

  function reducirImagen(archivo, maxLado, calidad) {
    return new Promise((ok, mal) => {
      const img = new Image();
      img.onload = () => {
        const k = Math.min(1, maxLado / Math.max(img.width, img.height));
        const c = document.createElement('canvas');
        c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
        c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
        URL.revokeObjectURL(img.src);
        let url = c.toDataURL('image/jpeg', calidad);
        if (url.length > 3.5e6) url = c.toDataURL('image/jpeg', .6);
        url.length > 4.5e6 ? mal(new Error('grande')) : ok(url);
      };
      img.onerror = mal;
      img.src = URL.createObjectURL(archivo);
    });
  }

  function refrescarPanel() {
    panel.querySelectorAll('[data-k]').forEach(el => {
      const v = cfg[el.dataset.k];
      if (el.type === 'checkbox') el.checked = !!v; else el.value = v;
    });
    panel.querySelectorAll('[data-v]').forEach(el => {
      const k = el.dataset.v, v = cfg[k];
      el.textContent = k === 'rgbVel' ? `${v}s` : k === 'texto' ? `${v}px` : k === 'blur' ? `${v}px` : `${v}%`;
    });
    panel.querySelectorAll('[data-tema]').forEach(b => b.classList.toggle('on', b.dataset.tema === cfg.tema));
    panel.querySelectorAll('[data-fondo]').forEach(b => b.classList.toggle('on', b.dataset.fondo === document.body.dataset.gxFondo));
  }

  function abrir() {
    if (!panel) crearPanel();
    refrescarPanel();
    panel.hidden = false; velo.hidden = false;
    window.gxSonido('abrir');
  }
  function cerrar() { if (panel) { panel.hidden = true; velo.hidden = true; } }
  window.gxAbrir = abrir;

  const iniciar = () => {
    if (!document.querySelector('.gx-bg')) {
      const bg = document.createElement('div');
      bg.className = 'gx-bg';
      document.body.prepend(bg);
    }
    aplicar();
    document.querySelectorAll('[data-gx-abrir]').forEach(b => b.addEventListener('click', abrir));
  };
  document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', iniciar) : iniciar();
})();
