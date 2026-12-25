import * as vscode from "vscode";

export const BEFORE_SCHEME = "copilot-before";

/**
 * Provides original file contents under the virtual `copilot-before:` URI scheme
 * so VS Code can open a live side-by-side Before vs After diff without temp files.
 */
export class BeforeContentProvider implements vscode.TextDocumentContentProvider {
  private readonly contents = new Map<string, string>();
  private readonly _onDidChange = new vscode.EventEmitter<vscode.Uri>();
  public readonly onDidChange: vscode.Event<vscode.Uri> = this._onDidChange.event;

  public makeUri(relativePath: string): vscode.Uri {
    const clean = relativePath.replace(/^\/+/, "");
    return vscode.Uri.parse(`${BEFORE_SCHEME}:/${clean}`);
  }

  public setContent(relativePath: string, content: string): vscode.Uri {
    const uri = this.makeUri(relativePath);
    this.contents.set(uri.path, content);
    this._onDidChange.fire(uri);
    return uri;
  }

  public provideTextDocumentContent(uri: vscode.Uri): string {
    return this.contents.get(uri.path) ?? "";
  }
}
