// Shared types mirroring the FastAPI backend (app/schemas.py + SSE events).

export type Origin = "kb" | "web";
export type Branch = "kb" | "web" | "fallback";

export interface Source {
  marker: number;
  document: string; // KB: relative file path; web: URL
  section: string; // KB: header path; web: page title
  chunk_id: string | null;
  origin: Origin;
}

export interface Meta {
  branch: Branch;
  top_similarity: number;
  threshold: number;
}

export interface UserMessage {
  id: string;
  role: "user";
  text: string;
}

export interface AssistantMessage {
  id: string;
  role: "assistant";
  text: string;
  meta?: Meta;
  sources?: Source[];
  answerFound?: boolean;
  streaming: boolean;
  error?: string;
}

export type Message = UserMessage | AssistantMessage;

export interface Health {
  status: string;
  db: boolean;
  parents: number;
  children: number;
}
