import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";
import { CopilotBackendClient } from "./backendClient";
import { BEFORE_SCHEME, BeforeContentProvider } from "./beforeContentProvider";
import { CopilotViewProvider } from "./copilotViewProvider";

function findBackendDir(configuredDir: string, workspaceRoot: string): string | undefined {
  const candidates = [
    configuredDir.trim(),
    workspaceRoot ? path.join(workspaceRoot, "orchestrator") : "",
    path.resolve(__dirname, "..", "..", "orchestrator"),
  ].filter(Boolean);
  return candidates.find((dir) => fs.existsSync(path.join(dir, "main.py")));
}

function findVenvBinDir(backendDir: string): string | undefined {
  const candidates = [
    path.join(backendDir, ".venv", "Scripts"),
    path.join(backendDir, "venv", "Scripts"),
    path.join(backendDir, ".venv", "bin"),
    path.join(backendDir, "venv", "bin"),
  ];
  return candidates.find((dir) =>
    fs.existsSync(path.join(dir, process.platform === "win32" ? "python.exe" : "python"))
  );
}

export function activate(context: vscode.ExtensionContext): void {
  const outputChannel = vscode.window.createOutputChannel("AI Engineering Copilot");
  const beforeProvider = new BeforeContentProvider();

  const backendClient = new CopilotBackendClient(() => {
    const config = vscode.workspace.getConfiguration("aiCopilot");
    return config.get<string>("backendUrl", "http://127.0.0.1:8000");
  });

  const viewProvider = new CopilotViewProvider(
    context.extensionUri,
    backendClient,
    beforeProvider,
    outputChannel
  );

  context.subscriptions.push(
    outputChannel,
    viewProvider,
    vscode.workspace.registerTextDocumentContentProvider(BEFORE_SCHEME, beforeProvider),
    vscode.window.registerWebviewViewProvider(CopilotViewProvider.viewType, viewProvider, {
      webviewOptions: { retainContextWhenHidden: true },
    }),
    vscode.commands.registerCommand("aiCopilot.openPanel", async () => {
      await vscode.commands.executeCommand("workbench.view.extension.aiCopilot");
    }),
    vscode.commands.registerCommand("aiCopilot.fixError", async () => {
      const editor = vscode.window.activeTextEditor;
      const selection = editor && !editor.selection.isEmpty ? editor.document.getText(editor.selection) : "";
      const errorText =
        selection ||
        (await vscode.window.showInputBox({
          prompt: "Paste the error message, stack trace, or failing test output",
          placeHolder: "Traceback / SyntaxError / npm ERR! / failed test output...",
        })) ||
        "";

      await vscode.commands.executeCommand("workbench.view.extension.aiCopilot");
      if (errorText.trim()) {
        viewProvider.prefillError(errorText.trim());
      }
    }),
    vscode.commands.registerCommand("aiCopilot.startBackend", async () => {
      const config = vscode.workspace.getConfiguration("aiCopilot");
      const folders = vscode.workspace.workspaceFolders;
      const rootDir = folders?.[0]?.uri.fsPath || "";
      const backendDir = findBackendDir(config.get<string>("backendDir", ""), rootDir);

      if (!backendDir) {
        void vscode.window.showErrorMessage(
          "Could not locate orchestrator/main.py. Set 'aiCopilot.backendDir' in VS Code Settings."
        );
        return;
      }

      const venvBinDir = findVenvBinDir(backendDir);
      const terminal = vscode.window.createTerminal({
        name: "AI Copilot Backend",
        cwd: backendDir,
        env: venvBinDir
          ? { PATH: `${venvBinDir}${path.delimiter}${process.env.PATH || ""}` }
          : undefined,
      });
      terminal.show(true);
      terminal.sendText("python -m uvicorn main:app --reload --port 8000");
    })
  );
}

export function deactivate(): void {}
