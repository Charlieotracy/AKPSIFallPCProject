import { describe, expect, it, vi } from "vitest";
import {
  assertNotPasswordField,
  guardedClick,
  isCommitElement,
  StepBudget,
} from "../lib/harness/guard";
import { redact } from "../lib/harness/redact";

function el(html: string): HTMLElement {
  const wrapper = document.createElement("div");
  wrapper.innerHTML = html;
  return wrapper.querySelector("[data-t]") as HTMLElement;
}

describe("guards", () => {
  it("treats submits and commit words as commits", () => {
    expect(isCommitElement(el('<form><button data-t type="submit">Go</button></form>'))).toBe(true);
    expect(isCommitElement(el('<button data-t type="button">Reserve</button>'))).toBe(true);
    expect(isCommitElement(el('<a data-t href="#">Cancel reservation</a>'))).toBe(true);
    expect(isCommitElement(el('<a data-t href="#">Next page</a>'))).toBe(false);
  });

  it("refuses password fields", () => {
    expect(() => assertNotPasswordField(el('<input data-t type="password">'))).toThrow(
      /password/,
    );
  });

  it("enforces the step budget", () => {
    const budget = new StepBudget(2);
    budget.step();
    budget.step();
    expect(() => budget.step()).toThrow(/Stopped after 2/);
  });

  it("clicks a non-commit without asking, and a commit only when authorized", async () => {
    const link = el('<a data-t href="#">More</a>');
    const click = vi.spyOn(link, "click");
    const authorize = vi.fn().mockResolvedValue(false);
    await guardedClick(link, new StepBudget(), authorize);
    expect(click).toHaveBeenCalled();
    expect(authorize).not.toHaveBeenCalled();

    const reserve = el('<button data-t type="button">Reserve</button>');
    const reserveClick = vi.spyOn(reserve, "click");
    await expect(guardedClick(reserve, new StepBudget(), authorize)).rejects.toThrow();
    expect(reserveClick).not.toHaveBeenCalled();
  });

  it("redacts identifiers but keeps slot times", () => {
    expect(redact("Signed in as Jane Doe (jd@wisc.edu) · ID 9081234567 · DOB 01/02/2004")).toBe(
      "Signed in as [name]([email]) · ID [id] · DOB [date]",
    );
    expect(redact("Thu, Dec 3, 2:30 PM")).toBe("Thu, Dec 3, 2:30 PM");
  });
});
