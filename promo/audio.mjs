// Sintesis audio iklan Qata (tanpa aset eksternal, bebas lisensi) -> promo/audio.wav
// Linimasa mengikuti promo/index.html (S1_EXTRA = 2 detik). Total 17 detik.
import { writeFileSync } from "node:fs";
import path from "node:path";

const SR = 44100, DUR = 17, N = SR * DUR;
const dry = new Float32Array(N);   // tanpa gema (klik, ketikan)
const wet = new Float32Array(N);   // dengan gema (pad, denting)
let seed = 12345;
const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296) * 2 - 1;
const env = (x, a, d) => (x < a ? x / a : Math.exp(-(x - a) / d));

function add(buf, t0, dur, fn) {
  const i0 = Math.floor(t0 * SR), n = Math.floor(dur * SR);
  for (let i = 0; i < n && i0 + i < N; i++) buf[i0 + i] += fn(i / SR, i);
}
// nada berdenting (pluck/bell) dengan harmonik
function pluck(buf, t0, f, g = .2, decay = .35, harm = [1, .35, .12]) {
  add(buf, t0, decay * 6, (t) => {
    let s = 0;
    harm.forEach((h, k) => (s += h * Math.sin(2 * Math.PI * f * (k + 1) * t) * Math.exp(-t * k * 2.2)));
    return s * g * env(t, .004, decay);
  });
}
// ping notifikasi (jernih & sedikit mengganggu)
function ping(t0, f, g = .13) {
  add(dry, t0, .6, (t) => g * env(t, .002, .12) * (Math.sin(2 * Math.PI * f * t) + .4 * Math.sin(2 * Math.PI * f * 2.01 * t)));
}
// whoosh: noise lowpass dengan cutoff menyapu
function whoosh(t0, dur, g = .16) {
  let lp = 0;
  add(dry, t0, dur, (t) => {
    const k = Math.sin(Math.PI * t / dur);
    const a = .02 + .35 * k * k;
    lp += a * (rnd() - lp);
    return lp * g * 3 * k;
  });
}
// ketikan keyboard lembut
function tick(t0, g = .09, f = 1800) {
  let hp = 0, prev = 0;
  add(dry, t0, .05, (t) => {
    const x = rnd(); hp = .9 * (hp + x - prev); prev = x;
    return (hp * env(t, .0005, .006) * g) + Math.sin(2 * Math.PI * (f / 10) * t) * env(t, .001, .012) * g * .8;
  });
}
// pad hangat: kord dengan fade masuk/keluar
function pad(t0, t1, freqs, g = .05) {
  const fi = .9, fo = .9;
  add(wet, t0, t1 - t0, (t) => {
    const a = Math.min(1, t / fi), b = Math.min(1, (t1 - t0 - t) / fo);
    let s = 0;
    freqs.forEach((f, k) => {
      s += Math.sin(2 * Math.PI * f * t + k) + .5 * Math.sin(2 * Math.PI * f * 1.004 * t) + .2 * Math.sin(2 * Math.PI * f * 2 * t);
    });
    return s / freqs.length * g * a * b * (.85 + .15 * Math.sin(2 * Math.PI * .25 * t));
  });
}

// ---- Adegan 1: bising (0–5 dtk) ----
[1760, 1397, 2093, 1568, 1865, 1245].forEach((f, k) => ping(.1 + k * .2, f));
add(dry, 0, 5, (t) => {
  const fade = Math.min(1, t / .5) * (t < 3.3 ? 1 : Math.max(0, 1 - (t - 3.3) / 1.6));
  return fade * .05 * (Math.sin(2 * Math.PI * 110 * t) + Math.sin(2 * Math.PI * 116.5 * t) + .6 * Math.sin(2 * Math.PI * 164.8 * t * (1 + .01 * Math.sin(t * 3)))) * (.7 + .3 * Math.sin(2 * Math.PI * 7 * t));
});
[3.3, 3.5, 3.7, 3.9, 4.1, 4.3].forEach((t) => whoosh(t, .5));
// dentuman lembut tanda "tenang" saat kartu halaman muncul
add(wet, 5.0, 1.5, (t) => .22 * Math.sin(2 * Math.PI * 65 * t) * env(t, .02, .35));

// ---- Pad musik (5–17 dtk) ----
pad(5.0, 9.4, [130.81, 196.0, 329.63, 493.88, 587.33], .06);   // Cmaj9
pad(8.6, 12.9, [110.0, 164.81, 261.63, 392.0, 493.88], .06);   // Am9
pad(12.1, 15.4, [87.31, 130.81, 261.63, 349.23, 440.0], .06);  // Fmaj7
pad(14.6, 17.0, [130.81, 196.0, 329.63, 493.88, 587.33], .07); // Cmaj9 (akhir)

// ---- Adegan 2: mengetik (5.7–7.5) ----
const MD = "# Hari ini aku belajar\n\nMenulis itu menenangkan.";
for (let i = 0; i < MD.length; i++) {
  const t = 5.7 + 1.8 * i / MD.length;
  const c = MD[i];
  if (c === " ") tick(t, .06, 1300);
  else if (c === "\n") tick(t, .1, 900);
  else tick(t, .07 + .03 * Math.abs(rnd()), 1500 + 500 * Math.abs(rnd()));
}
// ---- Transformasi ke tampilan baca (8.0–8.8) ----
pluck(wet, 8.0, 659.25, .13, .5); pluck(wet, 8.12, 987.77, .1, .6); pluck(wet, 8.25, 1318.5, .07, .7);
pluck(wet, 8.5, 784.0, .08, .3);
// ---- Pergantian tema ----
pluck(wet, 9.2, 783.99, .14, .4);   // gelap
pluck(wet, 10.05, 880.0, .14, .4);  // sepia
pluck(wet, 10.9, 1046.5, .14, .4);  // hutan
pluck(wet, 12.3, 1318.5, .12, .5);  // kembali terang
// ---- Kartu fitur (marimba) ----
[523.25, 659.25, 783.99, 1046.5].forEach((f, k) => pluck(wet, 12.9 + k * .35, f, .2, .25, [1, .5, .08]));
// ---- Penutup ----
[523.25, 783.99, 1318.5].forEach((f, k) => pluck(wet, 15.3 + k * .06, f, .17, 1.2, [1, .25, .08]));
pluck(wet, 15.9, 1568.0, .1, .5);
pluck(wet, 16.1, 2093.0, .07, .6);

// ---- Gema sederhana (4 comb filter) pada bus wet ----
const rev = new Float32Array(N);
[[.0297, .6], [.0371, .58], [.0411, .56], [.0437, .54]].forEach(([d, fb]) => {
  const L = Math.floor(d * SR), b = new Float32Array(N);
  for (let i = 0; i < N; i++) { b[i] = wet[i] + (i >= L ? b[i - L] * fb : 0); rev[i] += b[i] * .22; }
});

// ---- Mix, fade-out akhir, normalisasi, tulis WAV 16-bit mono ----
const out = new Float32Array(N);
let peak = 0;
for (let i = 0; i < N; i++) {
  const t = i / SR;
  const fo = t > 16.2 ? Math.max(0, (17 - t) / .8) : 1;
  const fi = Math.min(1, t / .05);
  out[i] = (dry[i] + wet[i] * .8 + rev[i]) * fo * fi;
  peak = Math.max(peak, Math.abs(out[i]));
}
const gain = .85 / peak;
const pcm = Buffer.alloc(N * 2);
for (let i = 0; i < N; i++) pcm.writeInt16LE(Math.round(out[i] * gain * 32767), i * 2);
const hdr = Buffer.alloc(44);
hdr.write("RIFF", 0); hdr.writeUInt32LE(36 + pcm.length, 4); hdr.write("WAVEfmt ", 8);
hdr.writeUInt32LE(16, 16); hdr.writeUInt16LE(1, 20); hdr.writeUInt16LE(1, 22);
hdr.writeUInt32LE(SR, 24); hdr.writeUInt32LE(SR * 2, 28); hdr.writeUInt16LE(2, 32); hdr.writeUInt16LE(16, 34);
hdr.write("data", 36); hdr.writeUInt32LE(pcm.length, 40);
const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\//, ""));
writeFileSync(path.join(here, "audio.wav"), Buffer.concat([hdr, pcm]));
console.log("audio.wav selesai, puncak awal:", peak.toFixed(3));
