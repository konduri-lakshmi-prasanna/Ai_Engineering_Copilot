import * as http from "http";
import * as https from "https";
import { URL } from "url";
import {
  AutonomousFixResult,
  DetectedRuntime,
  GitStatusInfo,
  GitSyncResult,
  StreamEvent,
} from "./types";

function requestJson<T>(method: string, urlStr: string, body?: unknown): Promise<T> {
  return new Promise((resolve, reject) => {
    const parsed = new URL(urlStr);
    const transport = parsed.protocol === "https:" ? https : http;
    const payload = body !== undefined ? JSON.stringify(body) : undefined;

    const req = transport.request(
      {
        hostname: parsed.hostname,
        port: parsed.port || (parsed.protocol === "https:" ? 443 : 80),
        path: parsed.pathname + parsed.search,
        method,
        headers: {
          Accept: "application/json",
          ...(payload
            ? {
                "Content-Type": "application/json",
                "Content-Length": Buffer.byteLength(payload),
              }
            : {}),
        },
        timeout: 120_000,
      },
      (res) => {
        const chunks: Buffer[] = [];
        res.on("data", (chunk: Buffer) => chunks.push(chunk));
        res.on("end", () => {
          const text = Buffer.concat(chunks).toString("utf-8");
          try {
            const json = text ? JSON.parse(text) : {};
            if (res.statusCode && res.statusCode >= 400) {
              reject(new Error(json.detail || `HTTP ${res.statusCode}: ${text}`));
              return;
            }
            resolve(json as T);
          } catch (err) {
            reject(new Error(`Invalid JSON from backend (${res.statusCode}): ${text.slice(0, 300)}`));
          }
        });
      }
    );

    req.on("timeout", () => {
      req.destroy(new Error("Request to Copilot backend timed out."));
    });
    req.on("error", (err) => reject(err));
    if (payload) {
      req.write(payload);
    }
    req.end();
  });
}

export class CopilotBackendClient {
  constructor(private readonly getBaseUrl: () => string) {}

  private url(path: string): string {
    return `${this.getBaseUrl().replace(/\/+$/, "")}${path}`;
  }

  public checkHealth(): Promise<{ status: string; version?: string }> {
    return requestJson("GET", this.url("/health"));
  }

  public detectRuntime(workspacePath: string): Promise<DetectedRuntime> {
    return requestJson(
      "GET",
      this.url(`/agent/detect-runtime?workspace_path=${encodeURIComponent(workspacePath)}`)
    );
  }

  public getGitStatus(workspacePath: string): Promise<GitStatusInfo> {
    return requestJson(
      "GET",
      this.url(`/agent/git/status?workspace_path=${encodeURIComponent(workspacePath)}`)
    );
  }

  public revertFile(
    workspacePath: string,
    filePath: string,
    originalContent: string | null
  ): Promise<{ file_path: string; reverted: boolean; action: string }> {
    return requestJson("POST", this.url("/agent/revert"), {
      workspace_path: workspacePath,
      file_path: filePath,
      original_content: originalContent,
    });
  }

  public syncToGitHub(payload: {
    workspace_path: string;
    commit_message?: string;
    branch_name?: string;
    create_pr?: boolean;
    pr_title?: string;
    github_token?: string;
    require_verified?: boolean;
    verified?: boolean;
  }): Promise<GitSyncResult> {
    return requestJson("POST", this.url("/agent/git/sync"), payload);
  }

  public streamAutonomousFix(
    payload: {
      workspace_path: string;
      error_text: string;
      run_command?: string;
      test_command?: string;
      max_iterations?: number;
      auto_apply?: boolean;
      open_in_vscode?: boolean;
    },
    onEvent: (event: StreamEvent) => void
  ): Promise<AutonomousFixResult> {
    return new Promise((resolve, reject) => {
      const parsed = new URL(this.url("/agent/run/stream"));
      const transport = parsed.protocol === "https:" ? https : http;
      const bodyStr = JSON.stringify(payload);

      let finalResult: AutonomousFixResult | null = null;
      let buffer = "";

      const req = transport.request(
        {
          hostname: parsed.hostname,
          port: parsed.port || (parsed.protocol === "https:" ? 443 : 80),
          path: parsed.pathname + parsed.search,
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Accept: "text/event-stream",
            "Content-Length": Buffer.byteLength(bodyStr),
          },
          timeout: 300_000,
        },
        (res) => {
          if (res.statusCode && res.statusCode >= 400) {
            const errChunks: Buffer[] = [];
            res.on("data", (c: Buffer) => errChunks.push(c));
            res.on("end", () => {
              const raw = Buffer.concat(errChunks).toString("utf-8");
              try {
                const parsedErr = JSON.parse(raw);
                reject(new Error(parsedErr.detail || raw));
              } catch {
                reject(new Error(`HTTP ${res.statusCode}: ${raw}`));
              }
            });
            return;
          }

          res.setEncoding("utf-8");
          res.on("data", (chunk: string) => {
            buffer += chunk;
            const frames = buffer.split("\n\n");
            buffer = frames.pop() ?? "";

            for (const frame of frames) {
              for (const line of frame.split("\n")) {
                if (!line.startsWith("data: ")) {
                  continue;
                }
                const jsonStr = line.slice(6).trim();
                if (!jsonStr) {
                  continue;
                }
                try {
                  const evt = JSON.parse(jsonStr) as StreamEvent;
                  onEvent(evt);
                  if (evt.type === "completed") {
                    finalResult = evt.result;
                  } else if (evt.type === "error") {
                    reject(new Error(evt.detail));
                    return;
                  }
                } catch {
                  // Ignore malformed SSE frame
                }
              }
            }
          });

          res.on("end", () => {
            if (finalResult) {
              resolve(finalResult);
            } else {
              reject(new Error("Agent stream ended without a completed result."));
            }
          });
        }
      );

      req.on("timeout", () => {
        req.destroy(new Error("Autonomous agent stream timed out."));
      });
      req.on("error", (err) => reject(err));
      req.write(bodyStr);
      req.end();
    });
  }
}
