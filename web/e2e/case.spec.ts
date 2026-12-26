import { expect, test } from "@playwright/test";

test("open a case, approve, advance time, resolved", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Synthetic data, no real messages are sent")).toBeVisible();
  await page.getByRole("button", { name: "Load demo data" }).click();

  // Loading reads the PDFs with OCR.
  await page.getByRole("link", { name: "FR-1001" }).click({ timeout: 120_000 });
  await expect(page.getByTestId("expected-total")).toHaveText("$900.00");
  await expect(page.getByTestId("disputed")).toHaveText("$180.00");
  await expect(page.getByRole("main").getByText("AWAITING APPROVAL").first()).toBeVisible();

  // A finding's citation opens the cited document.
  await page.getByRole("button", { name: /^POD, page 1/ }).click();
  await expect(page.locator("iframe")).toHaveAttribute("src", /\/api\/documents\/\d+\/file#page=1/);
  await page.getByRole("button", { name: "Approve and send" }).click();
  await expect(page.getByRole("main").getByText("AWAITING CARRIER").first()).toBeVisible();

  await page.getByRole("button", { name: "+7 days" }).click();
  await expect(page.getByRole("main").getByText("RESOLVED").first()).toBeVisible();
  await expect(page.getByTestId("case-recovered")).toHaveText("$180.00");
});
