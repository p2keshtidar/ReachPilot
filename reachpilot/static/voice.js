// Hearing and speaking with the models on this computer. Used by the assistant (talk.js) and the trainer (train.js).
let sounds, playing = null, can = null, stop = null;
export const audio = () => (sounds ??= new AudioContext());
export const abilities = async (lang, fresh = false) => (can = !fresh && can ? can : await api("GET", `/api/voice?lang=${lang}`).catch(() => ({ hear: false, speak: false, installed: {}, state: "" })));
export const forget = () => { can = null; };
export const hush = () => { try { playing?.stop(); } catch { /* already over */ } playing = null; };
export const listening = () => Boolean(stop);
export const stopListening = (use) => stop?.(use);

// Reads aloud and tells how loud it is right now, for a mouth that moves. pace: above 1 is slower. Resolves when it is over.
export async function speak(text, { lang, pace = 1, level } = {}) {
  if (!text || !(await abilities(lang)).speak) return false;
  try {
    const plain = text.replace(/[„“”"]/g, "").replace(/(\d)\s?km\b/g, lang === "de" ? "$1 Kilometer" : "$1 kilometres").slice(0, 900);
    const r = await fetch("/api/voice/speak", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ text: plain, lang, pace }) });
    if (!r.ok) return false;
    const data = await audio().decodeAudioData(await r.arrayBuffer()), s = audio().createBufferSource(), meter = audio().createAnalyser(), wave = new Uint8Array(512);
    hush();
    s.buffer = data;
    meter.fftSize = 512;
    s.connect(meter).connect(audio().destination);
    playing = s;
    const watch = () => {
      if (playing !== s) { level?.(0); return; }
      meter.getByteTimeDomainData(wave);
      level?.(Math.min(1, Math.sqrt(wave.reduce((n, v) => n + (v - 128) ** 2, 0) / 512) / 34));
      requestAnimationFrame(watch);
    };
    await new Promise((done) => { s.onended = done; s.start(); watch(); setTimeout(done, data.duration * 1000 + 400); });
    if (playing === s) playing = null;
    return true;
  } catch { return false; } // the text is there anyway
}

// Records until somebody stops talking. Returns {text, seconds}, {text: ""} if nothing was understood, or null if it was stopped or not allowed.
export async function listen({ lang, page = 0, level, started, ended, refused, patience = 7, pause = 1.1 }) {
  if (stop) { stop(true); return null; }
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); } catch { refused?.(); return null; }
  const ctx = audio();
  await ctx.resume();
  await ctx.audioWorklet.addModule(new URL("ear.js", import.meta.url));
  const from = ctx.createMediaStreamSource(stream), ear = new AudioWorkletNode(ctx, "ear"), parts = [];
  let heard = 0, silent = 0, floor = 0.006, total = 0;
  started?.();
  const use = await new Promise((done) => {
    stop = done;
    ear.port.onmessage = ({ data }) => {
      parts.push(data);
      const s = data.length / ctx.sampleRate, loud = Math.sqrt(data.reduce((n, x) => n + x * x, 0) / data.length);
      total += s;
      if (loud > Math.max(0.012, floor * 3)) { heard += s; silent = 0; } else { silent += s; floor = floor * 0.995 + loud * 0.005; }
      level?.(Math.min(1, loud * 9));
      if ((heard > 0.25 && silent > pause) || total > 38) done(true); else if (!heard && total > patience) done(false);
    };
    from.connect(ear);
  });
  stop = null;
  ear.port.onmessage = null;
  from.disconnect();
  stream.getTracks().forEach((t) => t.stop());
  level?.(0);
  ended?.();
  if (!use || heard < 0.2) return null;
  const all = new Float32Array(parts.reduce((n, p) => n + p.length, 0));
  parts.reduce((at, p) => { all.set(p, at); return at + p.length; }, 0);
  const off = new OfflineAudioContext(1, Math.ceil((all.length / ctx.sampleRate) * 16000), 16000), b = off.createBuffer(1, all.length, ctx.sampleRate), src = off.createBufferSource();
  b.copyToChannel(all, 0);
  src.buffer = b;
  src.connect(off.destination);
  src.start();
  const low = (await off.startRendering()).getChannelData(0), out = new Int16Array(low.length);
  for (let i = 0; i < low.length; i++) out[i] = Math.max(-1, Math.min(1, low[i])) * 32767;
  const r = await fetch(`/api/voice/hear?lang=${lang}&page=${page}`, { method: "POST", headers: { "content-type": "application/octet-stream" }, body: out });
  return { text: r.ok ? (await r.json()).text : "", seconds: Math.max(0.3, total - silent) };
}
