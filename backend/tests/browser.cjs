const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
async function test() {
  const phase = process.argv[2];
  assert(["cycle", "dispute", "resume"].includes(phase));
  assert.match(process.env.BPTA_TEST_RUN || "", /^[a-f0-9]{32}$/);
  const browser = await chromium.launch({
    channel:
      process.env.BROWSER_CHANNEL ||
      (process.platform === "win32" ? "msedge" : undefined),
  });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(12000);
    page.on("pageerror", console.error);
    page.on("dialog", (dialog) => dialog.accept());
    const url = "http://localhost:" + process.env.BPTA_TEST_PORT;
    const state = async () =>
      (await page.request.get(url + "/api/state")).json();
    assert.equal((await state()).fixture, process.env.BPTA_TEST_RUN);
    await page.goto(url + (phase === "resume" ? "#study" : ""));
    const click = (a) => page.locator('[data-action="' + a + '"]').click();
    if (phase === "resume") {
      await page.locator("#feedback").waitFor();
      assert.equal(await page.locator("#grade").count(), 0);
      assert.equal((await state()).session.attempt.answer, "dispute-test");
      await click("next");
      await page.getByText(/Оспорено · назначен повтор/).waitFor();
      const { progress } = await state();
      assert.equal(progress.history.length, 1);
      assert.equal(progress.percent, 0);
      assert.equal(progress.north_star, null);
      console.log("PASS dispute persisted across full stack restart");
      return;
    }
    for (const name of ["notes", "questions"])
      await page
        .locator('[name="' + name + '"]')
        .setInputFiles("backend/tests/" + name + ".txt");
    await page.locator("form button").click();
    await click("generate");
    await page.getByText("Готово", { exact: true }).waitFor();
    await page.locator('nav a[href="#review"]').click();
    if (phase === "cycle") {
      const sample = await state();
      const marker = '<b data-qa="fixture">Отрывок</b>';
      sample.pending[0].source_quote = marker;
      sample.pending[0].question = marker;
      await page.route("**/api/state", (route) => route.fulfill({ json: sample }));
      await page.reload();
      await page.locator("h2").filter({ hasText: marker }).waitFor();
      assert.ok((await page.locator("aside").last().innerText()).includes(marker));
      assert.equal(await page.locator('[data-qa="fixture"]').count(), 0);
      await page.unroute("**/api/state");
      await page.reload();
      console.log("PASS question and quote rendered as text");
    }
    await click("regenerate");
    await click("accept");
    await page
      .getByText("Нет карточек на проверке", { exact: false })
      .waitFor();
    await page.locator('nav a[href="#home"]').click();
    await click("start");
    await page
      .locator("#answer")
      .fill(phase === "dispute" ? "dispute-test" : "Контекст");
    await click("answer");
    if (phase === "dispute") {
      await click("dispute");
      await page.locator("#feedback").waitFor();
      assert.equal((await state()).session.attempt.disputed, true);
      console.log("PASS dispute stored");
      return;
    }
    await page.locator("#grade").waitFor();
    await page.reload();
    await page.locator("#grade").selectOption("correct");
    await click("next");
    await page.getByText("100%", { exact: true }).waitFor();
    console.log("PASS browser UC-01–06 (HTTP fixture)");
  } finally {
    await browser.close();
  }
}
test().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
