import { spawn } from "node:child_process";
import { appendFileSync, mkdirSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { createRequire } from "node:module";
import { createInterface } from "node:readline";
import { stripVTControlCharacters } from "node:util";

const require = createRequire(import.meta.url);
const [mode, port, errorLog] = process.argv.slice(2);
mkdirSync(dirname(errorLog), { recursive: true });
writeFileSync(errorLog, "");

function next(args, options) {
  return spawn(process.execPath, [require.resolve("next/dist/bin/next"), ...args], options);
}

if (mode === "start") {
  const build = next(["build"], { stdio: "inherit" });
  const status = await new Promise((resolve, reject) => {
    build.once("error", reject);
    build.once("exit", resolve);
  });
  if (status !== 0) process.exit(status ?? 1);
}

// Next can report prerender errors on stdout even when the HTTP request succeeds.
const server = next([mode, "--hostname", "0.0.0.0", "--port", port], {
  stdio: ["ignore", "pipe", "pipe"],
});
const errorLine =
  /\b(?:[A-Za-z]*Error|Unhandled rejection):|\bblocking-prerender-[\w-]+\b|Next\.js encountered the unstable value|^\s*(?:error\b|⨯|✖)/i;
for (const [input, output] of [
  [server.stdout, process.stdout],
  [server.stderr, process.stderr],
]) {
  const lines = createInterface({ input });
  lines.on("line", (line) => {
    const clean = stripVTControlCharacters(line);
    if (errorLine.test(clean)) appendFileSync(errorLog, `${clean}\n`);
    output.write(`${line}\n`);
  });
}
server.once("exit", (code) => {
  process.exitCode = code ?? 1;
});
for (const signal of ["SIGTERM", "SIGINT"]) {
  process.once(signal, () => server.kill(signal));
}
