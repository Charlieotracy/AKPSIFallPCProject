import { describe, expect, it, vi } from "vitest";
import { book, detectPageState, extractSlots, search } from "../lib/adapters/prairietestFixture";
import { GuardError } from "../lib/harness/guard";
import { buildSnapshot } from "../lib/harness/snapshot";
import { loadFixture } from "./fixturePage";

describe("CBTF fixture adapter", () => {
  it("recognizes the saved exam page and the signed-out page", () => {
    expect(detectPageState(loadFixture("exam-slots.html"))).toBe("expected_page");
    expect(detectPageState(loadFixture("signed-out.html"))).toBe("login_required");
    expect(search(loadFixture("signed-out.html")).candidates).toEqual([]);
  });

  it("extracts every slot with times, location and seats", () => {
    const slots = extractSlots(loadFixture("exam-slots.html"));
    expect(slots).toHaveLength(7);
    expect(slots.find((s) => s.external_id === "cs354-m1-20261203-1430")).toEqual({
      external_id: "cs354-m1-20261203-1430",
      label: "Thu, Dec 3, 2:30 PM – 4:20 PM",
      course: "CS 354",
      exam: "Midterm 1",
      starts_at: "2026-12-03T14:30:00-06:00",
      ends_at: "2026-12-03T16:20:00-06:00",
      location: "CBTF Room 1240 CS",
      seats_left: 12,
    });
    expect(slots.filter((s) => s.seats_left === 0).map((s) => s.external_id)).toEqual([
      "cs354-m1-20261203-1900",
    ]);
  });

  it("does not click Reserve when the backend refuses the commit", async () => {
    const doc = loadFixture("exam-slots.html");
    const authorize = vi.fn().mockResolvedValue(false);
    await expect(book(doc, "cs354-m1-20261203-1430", authorize)).rejects.toMatchObject({
      code: "commit_unauthorized",
    });
    expect(authorize).toHaveBeenCalledTimes(1);
    expect(doc.getElementById("reservation-confirmed")!.hidden).toBe(true);
  });

  it("reserves after authorization and reads the confirmation", async () => {
    const doc = loadFixture("exam-slots.html");
    const authorize = vi.fn().mockResolvedValue(true);
    const result = await book(doc, "cs354-m1-20261203-1430", authorize);
    expect(authorize).toHaveBeenCalledTimes(1);
    expect(result.outcome).toBe("confirmed");
    expect(result.confirmation).toEqual({
      confirmation_code: "PTF-12031430",
      course: "CS 354",
      exam: "Midterm 1",
      starts_at: "2026-12-03T14:30:00-06:00",
      ends_at: "2026-12-03T16:20:00-06:00",
      location: "CBTF Room 1240 CS",
    });
    expect(result.page_text).toContain("Reservation confirmed");
  });

  it("never asks to commit a full slot or a missing one", async () => {
    const doc = loadFixture("exam-slots.html");
    const authorize = vi.fn().mockResolvedValue(true);
    expect((await book(doc, "cs354-m1-20261203-1900", authorize)).error).toBe("slot_full");
    expect((await book(doc, "nope", authorize)).error).toBe("slot_not_found");
    expect(authorize).not.toHaveBeenCalled();
  });

  it("redacts the student's name, email and ID from page text", () => {
    const snapshot = buildSnapshot(loadFixture("exam-slots.html"));
    expect(snapshot.text).not.toMatch(/Bucky|bbadger|9081234567/);
    expect(snapshot.text).toContain("Signed in as [name]");
    expect(snapshot.elements.some((e) => e.text === "Reserve")).toBe(true);
  });

  it("names but never reads password fields", () => {
    const doc = loadFixture("signed-out.html");
    (doc.querySelector("input[type=password]") as HTMLInputElement).value = "hunter2";
    const snapshot = buildSnapshot(doc);
    expect(JSON.stringify(snapshot)).not.toContain("hunter2");
    expect(snapshot.elements.some((e) => e.text === "[password field]")).toBe(true);
  });

  it("is a GuardError type", () => {
    expect(new GuardError("step_budget", "x")).toBeInstanceOf(Error);
  });
});
