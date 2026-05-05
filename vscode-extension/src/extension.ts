import * as vscode from "vscode";
import * as http from "http";
import * as child_process from "child_process";

const IDLE_TIMEOUT = 900; // seconds — daemon auto-exits after 15 min of no searches

export function activate(context: vscode.ExtensionContext) {
  const cmd = vscode.commands.registerCommand("prebrief.ask", async () => {
    const config = vscode.workspace.getConfiguration("prebrief");
    const daemonUrl = config.get<string>(
      "daemonUrl",
      "http://127.0.0.1:19384/search"
    );
    const maxCtx = config.get<number>("maxContextChars", 4000);
    const parsed = new URL(daemonUrl);
    const pingUrl = `http://${parsed.hostname}:${parsed.port}/ping`;

    // Ensure daemon is ready before accepting input
    if (!(await pingDaemon(pingUrl))) {
      const started = await vscode.window.withProgress(
        {
          location: vscode.ProgressLocation.Notification,
          title: "PreBrief: starting daemon…",
          cancellable: false,
        },
        () => tryStartDaemon(config)
      );
      if (!started) {
        vscode.window.showErrorMessage(
          "PreBrief daemon could not be started."
        );
        return;
      }
    }

    // Daemon is ready — now accept the prompt
    const prompt = await vscode.window.showInputBox({
      prompt: "PreBrief will enhance this prompt and copy it to your clipboard",
      placeHolder: "Type your prompt…",
      ignoreFocusOut: true,
    });
    if (!prompt) return;

    // Search PreBrief for relevant context
    let prebriefContext = "";
    try {
      prebriefContext = await searchDaemon(daemonUrl, prompt, maxCtx);
    } catch {
      vscode.window.showWarningMessage(
        "PreBrief search failed. Copying prompt without enhancement."
      );
    }

    // Build enhanced prompt — context first, then user's question
    const enhanced = prebriefContext
      ? `${prebriefContext}\n\n${prompt}`
      : prompt;

    // Copy to clipboard and focus Claude Code input (stays in current session)
    await vscode.env.clipboard.writeText(enhanced);
    await vscode.commands.executeCommand("claude-vscode.focus");
    vscode.window.showInformationMessage(
      prebriefContext
        ? "Enhanced prompt copied — paste (Ctrl+V) and submit"
        : "Prompt copied (no PreBrief context found) — paste and submit"
    );
  });

  context.subscriptions.push(cmd);
}

/**
 * Start the daemon as a detached background process with idle timeout.
 * The daemon auto-exits after IDLE_TIMEOUT seconds of no searches.
 * Returns true if the daemon becomes responsive within ~15 seconds.
 */
async function tryStartDaemon(
  config: vscode.WorkspaceConfiguration
): Promise<boolean> {
  const projectPath = config.get<string>("projectPath", "");
  if (!projectPath) {
    vscode.window.showErrorMessage(
      "PreBrief: configure `prebrief.projectPath` in VSCode settings to point at your PreBrief checkout."
    );
    return false;
  }
  const daemonUrl = config.get<string>(
    "daemonUrl",
    "http://127.0.0.1:19384/search"
  );
  const parsed = new URL(daemonUrl);
  const pingUrl = `http://${parsed.hostname}:${parsed.port}/ping`;

  // Create a .lnk shortcut with the PreBrief icon and launch it minimized
  const venvPython = `${projectPath}\\.venv\\Scripts\\python.exe`;
  const icoPath = `${projectPath}\\vscode-extension\\icon.ico`;
  const lnkPath = `${projectPath}\\.prebrief-daemon.lnk`;

  const ps = [
    `$ws = New-Object -ComObject WScript.Shell`,
    `$s = $ws.CreateShortcut('${lnkPath}')`,
    `$s.TargetPath = '${venvPython}'`,
    `$s.Arguments = '-m prebrief.daemon --idle-timeout ${IDLE_TIMEOUT}'`,
    `$s.IconLocation = '${icoPath}'`,
    `$s.WindowStyle = 7`,
    `$s.Description = 'PreBrief Search Daemon'`,
    `$s.Save()`,
    `Start-Process '${lnkPath}'`,
  ].join("; ");

  child_process.exec(`powershell -Command "${ps}"`, { windowsHide: true });

  vscode.window.showInformationMessage(
    `Starting PreBrief daemon in a new window (auto-stops after ${IDLE_TIMEOUT / 60} min idle)…`
  );

  // Wait for daemon to become responsive
  for (let i = 0; i < 30; i++) {
    await sleep(500);
    if (await pingDaemon(pingUrl)) {
      return true;
    }
  }
  return false;
}

/**
 * Ping the daemon's health endpoint.
 */
function pingDaemon(pingUrl: string): Promise<boolean> {
  return new Promise((resolve) => {
    const parsed = new URL(pingUrl);
    const req = http.request(
      {
        hostname: parsed.hostname,
        port: parsed.port,
        path: parsed.pathname,
        method: "GET",
        timeout: 2000,
      },
      (res) => {
        let data = "";
        res.on("data", (chunk) => (data += chunk));
        res.on("end", () => {
          try {
            resolve(JSON.parse(data)?.status === "ok");
          } catch {
            resolve(false);
          }
        });
      }
    );
    req.on("error", () => resolve(false));
    req.on("timeout", () => {
      req.destroy();
      resolve(false);
    });
    req.end();
  });
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Call the PreBrief daemon's /search endpoint and return the
 * context string (empty string if nothing relevant).
 */
function searchDaemon(
  url: string,
  prompt: string,
  maxChars: number
): Promise<string> {
  return new Promise((resolve, reject) => {
    const body = JSON.stringify({ prompt });
    const parsed = new URL(url);

    const req = http.request(
      {
        hostname: parsed.hostname,
        port: parsed.port,
        path: parsed.pathname,
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Content-Length": Buffer.byteLength(body),
        },
        timeout: 5000,
      },
      (res) => {
        let data = "";
        res.on("data", (chunk) => (data += chunk));
        res.on("end", () => {
          try {
            const json = JSON.parse(data);
            let ctx: string = json?.context || "";
            if (ctx.length > maxChars) {
              ctx = ctx.slice(0, maxChars) + "\n[…truncated]";
            }
            resolve(ctx);
          } catch {
            resolve("");
          }
        });
      }
    );

    req.on("error", reject);
    req.on("timeout", () => {
      req.destroy();
      reject(new Error("PreBrief daemon timeout"));
    });
    req.write(body);
    req.end();
  });
}

export function deactivate() {}
