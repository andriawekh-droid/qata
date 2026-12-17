// Render promo/index.html menjadi MP4 (1080x1920, 30fps, 17 detik, tanpa audio).
// Pakai: node render.mjs [--still=7.5]   (opsional: simpan satu frame PNG)
import puppeteer from "puppeteer-core";
import ffmpegPath from "ffmpeg-static";
import { spawn } from "node:child_process";
import { existsSync, mkdirSync } from "node:fs";
import { pathToFileURL } from "node:url";
import path from "node:path";

const FPS = 30, DUR = 17;
const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\//, ""));
const chrome = [
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
].find(existsSync);

const browser = await puppeteer.launch({ executablePath: chrome, headless: true, args: ["--allow-file-access-from-files"] });
const page = await browser.newPage();
await page.setViewport({ width: 1080, height: 1920, deviceScaleFactor: 1 });
await page.goto(pathToFileURL(path.join(here, "index.html")).href);
await page.waitForFunction("window.fontsReady===true");

const still = process.argv.find(a => a.startsWith("--still="));
if (still) {
  mkdirSync(path.join(here, "frames"), { recursive: true });
  for (const t of still.split("=")[1].split(",")) {
    await page.evaluate(t => render(t), Number(t));
    await page.screenshot({ path: path.join(here, "frames", `t${t}.png`) });
  }
  await browser.close();
  process.exit(0);
}

const out = path.join(here, "video-tanpa-audio.mp4");
const ff = spawn(ffmpegPath, ["-y", "-f", "image2pipe", "-framerate", String(FPS), "-c:v", "mjpeg", "-i", "-",
  "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", "-movflags", "+faststart", out], { stdio: ["pipe", "inherit", "inherit"] });
const total = FPS * DUR;
for (let f = 0; f < total; f++) {
  await page.evaluate(t => render(t), f / FPS);
  const buf = await page.screenshot({ type: "jpeg", quality: 95 });
  if (!ff.stdin.write(buf)) await new Promise(r => ff.stdin.once("drain", r));
}
ff.stdin.end();
await new Promise(r => ff.on("close", r));
await browser.close();
const wav = path.join(here, "audio.wav"), final = path.join(here, "qata-iklan-9x16.mp4");\nif (existsSync(wav)) {\n  await new Promise(r => spawn(ffmpegPath, ["-y", "-i", out, "-i", wav, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", final], { stdio: "inherit" }).on("close", r));\n  console.log("Selesai (dengan audio):", final);\n} else console.log("Selesai:", out);
