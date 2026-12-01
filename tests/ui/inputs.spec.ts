// A field you are in is never replaced by a poll: on every page and view, and in the forms that open on them, click into a
// field of each form or card and wait for the next polls; the same field must still be there, with the focus
// (2026-12-01: Energy → Settings rebuilt its form every 5 s, so what you typed after clicking into a field went nowhere).
import { test, expect, setUp, open, settled, SCREENS } from "./support";

const POLL_WAIT_MS = 6_500;      // longer than the fastest page poll (5 s for the page shown)
// views with fields that SCREENS does not reach: [name, hash, buttons to click in turn]
const FORMS: [string, string, string[]][] = [
  ["anchor-settings", "#anchor", ["#aViews [data-aview=settings]"]],
  ["enginelog-settings", "#enginelog", ["#lViews [data-lview=settings]"]],
  ["enginelog-new-fuel", "#enginelog", ["#lViews [data-lview=fuel]", "[data-new=fuel]"]],
  ["enginelog-new-maintenance", "#enginelog", ["#lViews [data-lview=maintenance]", "[data-new=maintenance]"]],
];
const CASES: [string, string, string[]][] = [...SCREENS.map(([n, h, v]): [string, string, string[]] => [n, h, v ? [v] : []]), ...FORMS];

for (const [name, hash, clicks] of CASES) {
  test(`${name}: a field you are in stays through the polls`, async ({ page }) => {
    test.setTimeout(150_000);
    const errors = await setUp(page);
    await open(page, hash, null);
    for (const c of clicks) { await page.locator(c).first().click(); await settled(page); }
    // one field per form or card: text, number and selects that are shown and enabled. Marked just before its check: a
    // form nobody is in may be rebuilt by a poll, and a mark made earlier would go with it.
    const mark = (i: number) => page.evaluate(i => {
      const sec = document.querySelector("#pages section:not([hidden])"); if (!sec) return 0;
      const seen = new Set<Element>(); let n = 0;
      document.querySelectorAll("[data-probe]").forEach(e => e.removeAttribute("data-probe"));
      for (const f of sec.querySelectorAll<HTMLElement>("input:not([type=checkbox]):not([type=radio]):not([type=hidden]):not([type=range]), select, textarea")) {
        const box = f.closest("form, .card") || sec;
        if (seen.has(box) || (f as HTMLInputElement).disabled || !f.offsetParent) continue;
        seen.add(box); if (n++ === i) { f.dataset.probe = "1"; f.scrollIntoView({block: "center"}); f.focus(); }   // in one go: no poll in between
      }
      return n;
    }, i);
    const n = await mark(-1);
    test.skip(n === 0, "no fields on this view");
    for (let i = 0; i < n; i++) {
      await mark(i);
      const f = page.locator(`[data-probe="1"]`);
      await expect(f).toBeFocused();
      await page.waitForTimeout(POLL_WAIT_MS);
      await expect(f, `field ${i} (${await f.getAttribute("id")}) was rebuilt by a poll`).toHaveCount(1);
      await expect(f).toBeFocused();
      await f.blur();
    }
    expect(errors).toEqual([]);
  });
}
