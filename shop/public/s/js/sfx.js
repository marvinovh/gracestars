// звук рулетки — тот же синтезатор, что в мини-аппе (webapp/js/core.js, Sfx): чистый WebAudio, без файлов.
// при правке звука менять в обоих местах.
const Sfx = {
  ctx: null, out: null, wet: null, last: 0, step: 0,
  SCALE: [523.25, 587.33, 659.25, 783.99, 880.0, 1046.5, 1174.66, 1318.5],   // до-мажорная пентатоника
  init() {
    try {
      if (!this.ctx) {
        const c = this.ctx = new (window.AudioContext || window.webkitAudioContext)();
        // мастер: мягкий компрессор + срез верхов
        const comp = c.createDynamicsCompressor(); comp.threshold.value = -20; comp.ratio.value = 3; comp.attack.value = 0.01; comp.release.value = 0.25;
        const lp = c.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 5200; lp.Q.value = 0.4;
        const master = c.createGain(); master.gain.value = 1.7;
        lp.connect(comp); comp.connect(master); master.connect(c.destination);
        this.out = lp;
        // реверб: синтетический затухающий шум
        const len = Math.floor(c.sampleRate * 1.6), buf = c.createBuffer(2, len, c.sampleRate);
        for (let ch = 0; ch < 2; ch++) { const d = buf.getChannelData(ch); for (let k = 0; k < len; k++) d[k] = (Math.random() * 2 - 1) * Math.pow(1 - k / len, 2.6); }
        const conv = c.createConvolver(); conv.buffer = buf;
        const wet = c.createGain(); wet.gain.value = 0.38;
        conv.connect(wet); wet.connect(lp);
        this.wet = conv;
      }
      if (this.ctx.state === 'suspended') this.ctx.resume();
    } catch (e) { this.ctx = null; }
  },
  /* одна мягкая нота-«колокольчик»: синус + тихая октава, плавная атака, длинный спад, отправка в реверб */
  bell(freq, t, vol, dur, wetAmt) {
    const c = this.ctx;
    const g = c.createGain(), o = c.createOscillator(), o2 = c.createOscillator(), g2 = c.createGain();
    o.type = 'sine'; o2.type = 'sine'; o.frequency.value = freq; o2.frequency.value = freq * 2.003;
    g2.gain.value = 0.22;
    g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(vol, t + 0.012); g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    o.connect(g); o2.connect(g2); g2.connect(g);
    g.connect(this.out);
    if (wetAmt) { const s = c.createGain(); s.gain.value = wetAmt; g.connect(s); s.connect(this.wet); }
    o.start(t); o2.start(t); o.stop(t + dur + 0.05); o2.stop(t + dur + 0.05);
  },
  /* щелчок ячейки: нота пентатоники (идет по кругу), тише и короче при быстром вращении */
  tick(speed, idx) {
    const c = this.ctx; if (!c) return;
    const t = c.currentTime;
    if (t - this.last < 0.045) return;             // на пике скорости не превращаем звук в трещотку
    this.last = t;
    const n = idx != null ? Math.abs(idx) : this.step++;
    const f = this.SCALE[(n * 3) % this.SCALE.length] * (speed > 0.8 ? 1 : 0.5 + 0.5 * Math.min(1, speed + 0.4));
    this.bell(f, t, 0.05 + 0.05 * (1 - speed), 0.16 + 0.22 * (1 - speed), 0.35);
  },
  /* запуск: теплый вздох — фильтрованный шум, который плавно поднимается, + низкая нота и первая «капля» */
  whoosh() {
    const c = this.ctx; if (!c) return;
    const t = c.currentTime, len = Math.floor(c.sampleRate * 1.1), buf = c.createBuffer(1, len, c.sampleRate), ch = buf.getChannelData(0);
    for (let i = 0; i < len; i++) ch[i] = Math.random() * 2 - 1;
    const s = c.createBufferSource(), f = c.createBiquadFilter(), g = c.createGain();
    s.buffer = buf; f.type = 'bandpass'; f.Q.value = 0.7;
    f.frequency.setValueAtTime(220, t); f.frequency.exponentialRampToValueAtTime(1800, t + 0.9);
    g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.11, t + 0.35); g.gain.exponentialRampToValueAtTime(0.0001, t + 1.05);
    s.connect(f); f.connect(g); g.connect(this.out);
    const sw = c.createGain(); sw.gain.value = 0.4; g.connect(sw); sw.connect(this.wet);
    s.start(t);
    // низкий «вдох» и восходящее арпеджио-приглашение
    const lo = c.createOscillator(), lg = c.createGain();
    lo.type = 'sine'; lo.frequency.setValueAtTime(110, t); lo.frequency.exponentialRampToValueAtTime(196, t + 0.7);
    lg.gain.setValueAtTime(0.0001, t); lg.gain.exponentialRampToValueAtTime(0.09, t + 0.3); lg.gain.exponentialRampToValueAtTime(0.0001, t + 0.9);
    lo.connect(lg); lg.connect(this.out); lo.start(t); lo.stop(t + 1);
    [0, 2, 4].forEach((k, i) => this.bell(this.SCALE[k], t + 0.08 + i * 0.09, 0.045, 0.5, 0.5));
    this.step = 0;
  },
  /* победа: мягкий восходящий аккорд-перелив, у крупного приза — выше и дольше */
  win(big) {
    const c = this.ctx; if (!c) return;
    const t = c.currentTime + 0.05;
    const notes = big ? [0, 2, 4, 5, 7] : [2, 4, 5];
    notes.forEach((k, i) => this.bell(this.SCALE[k], t + i * 0.1, big ? 0.075 : 0.065, big ? 1.5 : 1.0, 0.55));
    this.bell(this.SCALE[0] / 2, t, 0.06, big ? 1.6 : 1.1, 0.4);   // теплый бас под аккордом
  },
  /* пусто: две нисходящие мягкие ноты, без «ошибки» */
  lose() {
    const c = this.ctx; if (!c) return;
    const t = c.currentTime + 0.03;
    this.bell(this.SCALE[3], t, 0.05, 0.6, 0.45); this.bell(this.SCALE[1], t + 0.18, 0.045, 0.8, 0.5);
  },
};
export default Sfx;
