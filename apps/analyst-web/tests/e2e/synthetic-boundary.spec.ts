import { expect, test } from "@playwright/test";

const apiUrl = "http://127.0.0.1:8000";
const allowedPayload = {
  matter_id: "SYN-MATTER-001",
  record_id: "SYN-RECORD-001",
  source_id: "SYN-SOURCE-001",
  requested_fields: ["title", "content"],
  purpose_code: "SYNTHETIC_PROCUREMENT_INTEGRITY_REVIEW",
  legal_basis_reference: "SYNTHETIC_AUTHORITY_REFERENCE_ONLY",
};

test("analyst shell clearly identifies the synthetic-only boundary", async ({ page }) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Authorization before analysis." }),
  ).toBeVisible();
  await expect(page.getByText("SYNTHETIC ONLY · NOT OPERATIONAL")).toBeVisible();
  await expect(
    page.getByText(
      "No live government, commercial, personal, or restricted source is connected.",
    ),
  ).toBeVisible();
});

test("a fully scoped synthetic request is allowed", async ({ request }) => {
  const response = await request.post(`${apiUrl}/api/v1/synthetic/records/access`, {
    headers: { "X-Synthetic-Actor": "synthetic-analyst-001" },
    data: allowedPayload,
  });
  expect(response.status()).toBe(200);
  const body = await response.json();
  expect(Object.keys(body.fields).sort()).toEqual(["content", "title"]);
  expect(body.fields.title).toBe("Synthetic procurement record A");
  expect(body.fields.content).toContain("FICTIONAL TEST MATERIAL ONLY");
  expect(body.is_synthetic).toBe(true);
});

test("an unidentified actor is denied without disclosing record content", async ({ request }) => {
  const response = await request.post(`${apiUrl}/api/v1/synthetic/records/access`, {
    data: allowedPayload,
  });
  expect(response.status()).toBe(403);
  const body = await response.json();
  expect(body.detail.code).toBe("authorization_denied");
  expect(JSON.stringify(body)).not.toContain("FICTIONAL TEST MATERIAL ONLY");
  expect(JSON.stringify(body)).not.toContain('"content"');
});

test("an out-of-scope synthetic record is denied", async ({ request }) => {
  const response = await request.post(`${apiUrl}/api/v1/synthetic/records/access`, {
    headers: { "X-Synthetic-Actor": "synthetic-analyst-001" },
    data: { ...allowedPayload, record_id: "SYN-RECORD-002" },
  });
  expect(response.status()).toBe(403);
});

test(
  "mixed allowed and disallowed fields are denied without returning record content",
  async ({ request }) => {
    const response = await request.post(`${apiUrl}/api/v1/synthetic/records/access`, {
      headers: { "X-Synthetic-Actor": "synthetic-analyst-001" },
      data: { ...allowedPayload, requested_fields: ["title", "administrative_notes"] },
    });
    expect(response.status()).toBe(403);
    expect(await response.text()).not.toContain("FICTIONAL TEST MATERIAL ONLY");
  },
);

test("a disabled synthetic source is denied", async ({ request }) => {
  const response = await request.post(`${apiUrl}/api/v1/synthetic/records/access`, {
    headers: { "X-Synthetic-Actor": "synthetic-analyst-001" },
    data: { ...allowedPayload, source_id: "SYN-SOURCE-002" },
  });
  expect(response.status()).toBe(403);
});
