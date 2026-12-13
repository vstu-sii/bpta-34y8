const { chromium } = require("playwright-core");
async function test() {
  const browser = await chromium.launch({
    channel: process.env.BROWSER_CHANNEL || "msedge",
  });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(12000);
    page.on("pageerror", console.error);
    page.on("dialog", (dialog) => dialog.accept());
    await page.goto("http://localhost:" + (process.env.WEB_PORT || 18543));
    const click = (a) => page.locator('[data-action="' + a + '"]').click();
    for (const name of ["notes", "questions"])
      await page
        .locator('[name="' + name + '"]')
        .setInputFiles("backend/tests/" + name + ".txt");
    await page.locator("form button").click();
    await click("generate");
    await page.getByText("Готово", { exact: true }).waitFor();
    await page.locator('nav a[href="#review"]').click();
    await click("regenerate");
    await click("accept");
    await page
      .getByText("Нет карточек на проверке", { exact: false })
      .waitFor();
    await page.locator('nav a[href="#home"]').click();
    await click("start");
    await page.locator("#answer").fill("Контекст");
    await click("answer");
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
