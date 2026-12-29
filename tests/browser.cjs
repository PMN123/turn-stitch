// Offline integration tests. Requires Node, Playwright with Chromium, and Python 3.10+.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const root = path.resolve(__dirname, "..");
const example = ["examples/whisper.json", "examples/speakers.json"];
// Allow for cold browser startup and scheduling delays on shared runners.
const actionTimeout = 15_000;

function cli(...args) {
  return execFileSync(process.env.PYTHON || "python3", ["-B", "turn_stitch.py", ...args],
    { cwd: root, encoding: "utf8" });
}

async function download(page, selector, target) {
  const [file] = await Promise.all([page.waitForEvent("download"), page.click(selector)]);
  await file.saveAs(target);
  return fs.readFileSync(target, "utf8");
}

async function check(browser, dir) {
  const context = await browser.newContext({ offline: true });
  const page = await context.newPage();
  page.setDefaultTimeout(actionTimeout);
  const failures = [];
  page.on("pageerror", error => failures.push(error.message));
  page.on("request", request => {
    if (!/^(file|blob|data):/.test(request.url())) failures.push(request.url());
  });
  const at = name => path.join(dir, name);
  const word = () => page.textContent("#word-text");
  const pending = () => page.textContent("#pending-count");
  cli(...example, "--review", at("review.html"));
  await page.goto(pathToFileURL(at("review.html")).href);
  assert.equal(await word(), "Blue?");
  assert.equal(await pending(), "2");
  for (const label of ["A", "B"]) {
    assert.match(await page.textContent(`button[data-speaker="${label}"]`), /300\s*ms/);
  }
  await page.click('button[data-speaker="B"]');
  assert.equal(await word(), "Maybe.");
  assert.equal(await pending(), "1");
  await page.click("#undo");
  assert.equal(await pending(), "2");
  assert.equal(await word(), "Blue?");
  await page.keyboard.press("1");
  await page.keyboard.press("0");
  assert.equal(await pending(), "0");
  const edits = at("edits.json");
  const saved = JSON.parse(await download(page, "#save", edits));
  assert.deepEqual(saved.edits, [{ index: 7, speaker: "A" }, { index: 8, speaker: null }]);

  const repeated = JSON.stringify(saved).replace('"speaker":"A"', '"speaker":"A","speaker":"B"');
  await page.setInputFiles("#load-file", {
    name: "duplicate.json", mimeType: "application/json", buffer: Buffer.from(repeated)
  });
  await page.waitForFunction(() => document.querySelector("#notice").textContent.includes("Duplicate"));
  assert.equal(await pending(), "0");
  const after = await download(page, "#save", at("after.json"));
  assert.deepEqual(JSON.parse(after), saved);
  // A browser can cancel a requested download. Don't silently discard work.
  let warned = false;
  page.once("dialog", async d => { warned = d.type() === "beforeunload"; await d.accept(); });
  await page.reload();
  assert.ok(warned);
  assert.equal(await pending(), "2");
  const wrong = { ...saved, source: "0".repeat(64) };
  await page.setInputFiles("#load-file", {
    name: "wrong.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(wrong))
  });
  await page.waitForFunction(() => document.querySelector("#notice").textContent.trim() !== "");
  assert.equal(await pending(), "2");
  await page.setInputFiles("#load-file", edits);
  await page.waitForFunction(() => document.querySelector("#pending-count").textContent === "0");
  await page.click("#export");
  const json = await download(page, "#export-json", at("words.json"));
  assert.deepEqual(JSON.parse(json), JSON.parse(cli(...example, "--apply-review", edits, "--words", "--json")));
  await page.click("#export");
  const text = await download(page, "#export-text", at("turns.txt"));
  assert.equal(text, cli(...example, "--apply-review", edits));
  await page.click('button[data-word="0"]');
  assert.equal(await word(), "Paint");

  // A zero-duration segment without speaker activity must remain reviewable on a phone.
  const literal = "</script><script>window.injected=true</script>🌊";
  fs.writeFileSync(at("input.json"), JSON.stringify({
    transcription: [{ text: literal, offsets: { from: 0, to: 0 } }]
  }));
  fs.writeFileSync(at("empty.json"), "[]");
  cli(at("input.json"), at("empty.json"), "--review", at("mobile.html"));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(pathToFileURL(at("mobile.html")).href);
  assert.equal(await word(), literal);
  assert.equal(await page.evaluate(() => window.injected), undefined);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  assert.equal(await pending(), "1");
  await page.click("#unknown");
  assert.equal(await pending(), "0");
  assert.deepEqual(failures, []);
  await context.close();
}

async function studio(browser, dir) {
  const page = await browser.newPage({offline: true, viewport: {width: 1440, height: 940}});
  page.setDefaultTimeout(actionTimeout);
  const target = path.join(dir, "studio.html");
  const built = execFileSync(path.join(root, "demo.command"), ["--build-only", target],
    {encoding:"utf8", cwd:dir});
  assert.equal(built.trim(), target);
  const demo = process.argv.includes("--check-demo") ? path.join(root, "studio-demo.html") : target;
  if (demo !== target) assert.ok(fs.readFileSync(target).equals(fs.readFileSync(demo)), "Rebuild studio-demo.html");
  await page.goto(pathToFileURL(demo).href);
  const word = () => page.textContent("#word-text");
  assert.equal(await word(), "Amber?");
  assert.equal(await page.textContent("#pending-count"), "8");
  for (const [width, height] of [[1440, 940], [320, 700], [390, 844], [820, 1000], [1280, 800]]) {
    await page.setViewportSize({width, height});
    await page.waitForFunction(() => document.documentElement.scrollWidth <= innerWidth);
    assert.ok(await page.locator("#undo").isVisible());
    await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
    if (process.argv.includes("--screens")) {
      fs.mkdirSync(path.join(root, "preview"), {recursive:true});
      await page.screenshot({path: path.join(root, "preview", "studio-" + width + ".png"), fullPage:true});
    }
  }
  await page.click("#in");
  assert.equal(await page.textContent("#zoom-level"), "2×");
  await page.click("#zoom-level");
  assert.equal(await page.textContent("#zoom-level"), "1×");
  const plot = page.locator("#plot");
  await plot.click({position:{x:6, y:40}});
  assert.equal(await word(), "Which");
  await plot.locator(".marker").first().click();
  assert.equal(await word(), "Amber?");
  await page.keyboard.press("j");
  assert.equal(await word(), "Two");
  assert.equal(await page.textContent("#badge"), "Low coverage");
  await page.click("#next");
  await page.click("#next");
  assert.equal(await word(), "And");
  assert.equal(await page.textContent("#badge"), "Close call");
  await page.click("#flagged");
  assert.equal(await page.locator("[data-word]").count(), 8);
  await page.click("#advance");
  await page.keyboard.press("3");
  assert.equal(await word(), "And");
  assert.equal(await page.textContent("#pending-count"), "7");
  await page.click("#edited");
  assert.equal(await page.locator("[data-word]").count(), 1);
  await page.click("#restore");
  assert.equal(await page.textContent("#pending-count"), "8");
  await page.click("#all");
  await page.keyboard.press("/");
  await page.keyboard.type("postcard");
  assert.equal(await page.locator("[data-word]").count(), 1);
  await page.locator("[data-word]").click();
  assert.equal(await word(), "postcard");
  await page.keyboard.press("Escape");
  assert.equal(await page.locator("[data-word]").count(), 107);
  await page.close();
}

async function longTranscript(browser, dir) {
  const page = await browser.newPage({offline:true});
  page.setDefaultTimeout(actionTimeout);
  const at = name => path.join(dir, name);
  const tokens = Array.from({length:25000}, (_, i) =>
    ({text: " word" + i, offsets:{from:i*400, to:i*400 + 350}}));
  fs.writeFileSync(at("long.json"), JSON.stringify({transcription:[{tokens}]}));
  fs.writeFileSync(at("spans.json"), JSON.stringify([{speaker:"A", start_ms:0, end_ms:10000000}]));
  cli(at("long.json"), at("spans.json"), "--review", at("long.html"));
  await page.goto(pathToFileURL(at("long.html")).href);
  assert.equal(await page.locator("[data-word]").count(), 300);
  await page.getByText("Later words", {exact:true}).click();
  await page.click('[data-word="302"]');
  assert.equal(await page.textContent("#word-text"), "word302");
  assert.ok(await page.locator('[data-word="302"]').evaluate(el => {
    const {top, bottom} = document.querySelector("#turns").getBoundingClientRect();
    const box = el.getBoundingClientRect();
    return box.top >= top && box.bottom <= bottom;
  }));
  await page.keyboard.press("/");
  await page.fill("#search", "word24999");
  await page.locator("[data-word]").click();
  await page.keyboard.press("Escape");
  assert.equal(await page.textContent("#word-text"), "word24999");
  assert.match(await page.textContent("#timing"), /^02:46:39\.600/);
  await page.keyboard.press("0");
  const output = JSON.parse(await download(page, "#save", at("long-edits.json")));
  assert.deepEqual(output.edits, [{index:24999,speaker:null}]);
  await page.close();
}

async function main() {
  const browser = await chromium.launch({ headless: true });
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "turn-stitch-"));
  try {
    await check(browser, dir);
    await studio(browser, dir);
    await longTranscript(browser, dir);
    console.log("Offline Chromium checks passed: CLI round trip, studio demo, five widths, 25,000 words.");
  } finally {
    await browser.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
