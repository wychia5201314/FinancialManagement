import { describe, expect, it } from "vitest";

import { formatMoney, secretFromOtpauth } from "./lib";

describe("formatMoney", () => {
  it("formats ringgit with two decimals and grouping", () => {
    expect(formatMoney("1234.5")).toBe("RM 1,234.50");
    expect(formatMoney(0)).toBe("RM 0.00");
  });
  it("puts the minus sign before the symbol", () => {
    expect(formatMoney("-45.2")).toBe("-RM 45.20");
  });
});

describe("secretFromOtpauth", () => {
  it("returns the secret in groups of four", () => {
    const uri = "otpauth://totp/FinancialManagement:owner?secret=JBSWY3DPEHPK3PXP&issuer=FinancialManagement";
    expect(secretFromOtpauth(uri)).toBe("JBSW Y3DP EHPK 3PXP");
  });
});
