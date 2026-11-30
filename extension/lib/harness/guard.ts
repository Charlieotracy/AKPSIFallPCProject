// Hard rules enforced in code before any click (team plan, "Hard rules"):
// - a commit (create/change/cancel/pay) needs backend authorization from a confirm token;
// - never type into a password field;
// - a step budget per run.
// isCommitElement is deliberately biased toward true: extra confirmations are fine, misses aren't.

const COMMIT_WORDS =
  /\b(reserve|book|confirm|submit|enroll|register|cancel|drop|pay|purchase|buy|checkout|schedule|save)\b/i;

export function isCommitElement(el: Element): boolean {
  const tag = el.tagName.toLowerCase();
  const type = (el.getAttribute("type") || "").toLowerCase();
  if (tag === "input" && type === "submit") return true;
  if (tag === "button" && (type === "" || type === "submit") && el.closest("form")) return true;
  const text = `${el.textContent ?? ""} ${el.getAttribute("aria-label") ?? ""} ${
    (el as HTMLInputElement).value ?? ""
  }`;
  return COMMIT_WORDS.test(text);
}

export class GuardError extends Error {
  constructor(
    public readonly code: "password_field" | "step_budget" | "commit_unauthorized",
    message: string,
  ) {
    super(message);
    this.name = "GuardError";
  }
}

export function assertNotPasswordField(el: Element): void {
  if (el.tagName === "INPUT" && (el as HTMLInputElement).type === "password") {
    throw new GuardError("password_field", "Jev never types into password fields.");
  }
}

export class StepBudget {
  private used = 0;
  constructor(public readonly limit = 25) {}
  step(): void {
    this.used += 1;
    if (this.used > this.limit) {
      throw new GuardError("step_budget", `Stopped after ${this.limit} actions.`);
    }
  }
  get remaining(): number {
    return this.limit - this.used;
  }
}

/**
 * Click `el`. If it is (or might be) a commit, `authorize` must resolve true first; it asks
 * the backend to consume the confirm token. Without authorization nothing is clicked.
 */
export async function guardedClick(
  el: HTMLElement,
  budget: StepBudget,
  authorize: () => Promise<boolean>,
): Promise<void> {
  assertNotPasswordField(el);
  budget.step();
  if (isCommitElement(el) && !(await authorize())) {
    throw new GuardError("commit_unauthorized", "The backend did not authorize this commit.");
  }
  el.click();
}
