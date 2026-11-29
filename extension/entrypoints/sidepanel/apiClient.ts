import type { Module, Task, TaskList } from "../../shared/types";

const BASE_URL = "http://127.0.0.1:8000";

export interface ChatRequest {
  message: string;
  module?: Module;
  task_id?: string;
  expected_version?: number;
}

export interface ChatResponse {
  outcome: "task" | "clarify_module" | "out_of_scope" | "rephrase";
  reply: string;
  task: Task | null;
  missing: string[];
  choices: Module[];
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(
  path: string,
  options?: RequestInit
): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, {
    ...options,
    signal: AbortSignal.timeout(30000),
    headers: {
      "Content-Type": "application/json",
      ...options?.headers,
    },
  });

  if (!response.ok) {
    const messages: Record<number, string> = {
      401: "Backend authentication is required.",
      404: "This task could not be found.",
      409: "This task has changed. Start a new chat or reload the task.",
      422: "The request was invalid. Please rephrase.",
      503: "The scheduling assistant is temporarily unavailable.",
    };

    throw new ApiError(
      response.status,
      messages[response.status] || "The backend request failed."
    );
  }

  return response.json() as Promise<T>;
}

export async function checkHealth(): Promise<boolean> {
  try {
    const result = await request<{ status: string }>("/health");
    return result.status === "ok";
  } catch {
    return false;
  }
}

export function sendChat(body: ChatRequest): Promise<ChatResponse> {
  return request<ChatResponse>("/chat", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getTasks(): Promise<TaskList> {
  return request<TaskList>("/tasks");
}

export function getTask(id: string): Promise<Task> {
  return request<Task>(`/tasks/${encodeURIComponent(id)}`);
}
