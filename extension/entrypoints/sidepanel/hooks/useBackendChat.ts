import { useState } from "react";
import type { Module, Task } from "../../../shared/types";
import type { CourseTerm } from "../../../lib/terms";
import { sendChat, getTask, ApiError } from "../apiClient";
import type { ChatRequest } from "../apiClient";

export function useBackendChat() {
  const [task, setTask] = useState<Task | null>(null);
  const [choices, setChoices] = useState<Module[]>([]);
  const [pendingMessage, setPendingMessage] = useState("");

  async function submit(message: string, module?: Module, courseTerm?: CourseTerm) {
    const body: ChatRequest = { message, ...(courseTerm ? { course_term: courseTerm } : {}) };

    if (task?.status === "needs_info") {
      body.task_id = task.id;
      body.expected_version = task.version;
    } else if (module) {
      body.module = module;
    }

    try {
      const response = await sendChat(body);

      setTask(response.task);
      setChoices(response.choices);

      if (response.outcome === "clarify_module") {
        setPendingMessage(message);
      } else {
        setPendingMessage("");
      }

      return response;
    } catch (error) {
      if (error instanceof ApiError && error.status === 409 && task) {
        try {
          setTask(await getTask(task.id));
        } catch {
          setTask(null);
        }
      }

      throw error;
    }
  }

  async function chooseModule(module: Module, courseTerm?: CourseTerm) {
    if (!pendingMessage) {
      throw new Error("No pending request.");
    }

    return submit(pendingMessage, module, courseTerm);
  }

  function reset() {
    setTask(null);
    setChoices([]);
    setPendingMessage("");
  }

  return {
    task,
    setTask,
    choices,
    submit,
    chooseModule,
    reset,
  };
}
