// node scripts/screenshots.cjs [base-url] [out-dir]   (needs the playwright package)
const { chromium } = require("playwright");

const base = process.argv[2] ?? "http://127.0.0.1:24601";
const out = process.argv[3] ?? "docs/assets";

(async () => {
const browser = await chromium.launch();
for (const [theme, width, height, name] of [
  ["dark", 800, 900, "hero-dark"],
  ["sepia", 800, 900, "hero-light"],
]) {
  const page = await browser.newPage({ viewport: { width, height } });
  await page.addInitScript((t) => localStorage.setItem("praison-theme", t), theme);
  await page.goto(`${base}/demo-login`);
  await page.waitForSelector(".stats");
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  if (overflow > 0) console.error(`${name}: horizontal overflow ${overflow}px`);
  await page.screenshot({ path: `${out}/${name}.png`, fullPage: width < 600 });
  await page.close();
}
await browser.close();
})();
