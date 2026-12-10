import { describe, expect, it } from "vitest";

import { parseDayFirst } from "./components/DateField";
import { centsToString, formatMoney, monthLabel, parseCents, secretFromOtpauth, shiftMonth, toCents } from "./lib";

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

describe("parseCents", () => {
  it("accepts what people type", () => {
    expect(parseCents("1,234.5")).toBe(123450);
    expect(parseCents("RM 12")).toBe(1200);
    expect(parseCents("-3.10")).toBe(-310);
    expect(parseCents(".5")).toBe(50);
    expect(parseCents("0")).toBe(0);
  });
  it("refuses anything that isn't an amount with at most 2 decimals", () => {
    for (const bad of ["", "abc", "1.234", "1.2.3", "-", "."]) expect(parseCents(bad)).toBeNull();
  });
});

describe("cents round trip", () => {
  it("is exact", () => {
    expect(centsToString(10 + 20)).toBe("0.30");
    expect(centsToString(-12345)).toBe("-123.45");
    expect(toCents("4876.55")).toBe(487655);
    expect(toCents("-0.30")).toBe(-30);
  });
});

describe("parseDayFirst", () => {
  it("reads day first", () => {
    expect(parseDayFirst("9/12/2026")).toBe("2026-12-09");
    expect(parseDayFirst("09-12-26")).toBe("2026-12-09");
    expect(parseDayFirst("1.2.2026")).toBe("2026-02-01");
    expect(parseDayFirst("2026-12-09")).toBe("2026-12-09");
  });
  it("refuses impossible dates", () => {
    expect(parseDayFirst("31/2/2026")).toBeNull();
    expect(parseDayFirst("12/31/2026")).toBeNull(); // US order is not accepted
    expect(parseDayFirst("hello")).toBeNull();
  });
});

describe("months", () => {
  it("moves across year ends", () => {
    expect(shiftMonth("2026-01", -1)).toBe("2025-12");
    expect(shiftMonth("2026-12", 1)).toBe("2027-01");
    expect(shiftMonth("2026-07", -11)).toBe("2025-08");
  });
  it("labels months", () => {
    expect(monthLabel("2026-07")).toBe("July 2026");
    expect(monthLabel("2026-07", true)).toBe("Jul 26");
  });
});
