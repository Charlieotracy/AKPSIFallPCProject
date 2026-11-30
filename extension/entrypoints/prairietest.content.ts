// CBTF adapter content script. Matches ONLY the saved local fixture page; never a live site.
import { book, search } from "../lib/adapters/prairietestFixture";
import { GuardError } from "../lib/harness/guard";
import type { AuthorizeRequest, ContentRequest } from "../lib/messages";

export default defineContentScript({
  matches: [
    "http://127.0.0.1:8000/fixtures/prairietest/*",
    "http://localhost:8000/fixtures/prairietest/*",
  ],
  runAt: "document_idle",
  main() {
    browser.runtime.onMessage.addListener((message: ContentRequest, sender, sendResponse) => {
      if (sender.id !== browser.runtime.id) return;
      if (message?.type === "cbtf:search") {
        sendResponse(search(document));
        return;
      }
      if (message?.type === "cbtf:book") {
        const authorize = async () => {
          const request: AuthorizeRequest = {
            type: "cbtf:authorize",
            taskId: message.taskId,
            candidateId: message.candidateId,
            confirmToken: message.confirmToken,
          };
          const reply = (await browser.runtime.sendMessage(request)) as { ok?: boolean };
          return reply?.ok === true;
        };
        book(document, message.slotId, authorize).then(sendResponse, (error: unknown) =>
          sendResponse({
            outcome: "error",
            confirmation: null,
            page_text: "",
            error: error instanceof GuardError ? error.code : "adapter_error",
          }),
        );
        return true; // async response
      }
    });
  },
});
