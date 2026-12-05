// The browser tests' file server: answers a request with the file under `root`, 404 when there is none.
import fs from "node:fs"; import http from "node:http"; import path from "node:path";
// The pages are served under the policy Caddy sends (ops/Caddyfile; tests/test_caddyfile.py keeps this copy equal to it),
// so a script, style, media or socket the policy forbids fails these tests as it would for a player: CSP violations
// are console errors, which both tests count.
export const policy = fs.readFileSync(new URL("csp.txt", import.meta.url), "utf8").trim();
const types = { ".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm", ".html": "text/html", ".css": "text/css" };

export function serveFile(root, url, res) {
  if (url === "/favicon.ico") { res.writeHead(204); res.end(); return; } // Chrome asks for it; the pages have none
  const file = path.join(root, url.split("?")[0]);
  fs.readFile(file, (err, data) => {
    if (err) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { "content-type": types[path.extname(file)] ?? "application/octet-stream", "content-security-policy": policy });
    res.end(data);
  });
}

// listen(handler): an HTTP server for the tests on 127.0.0.1, on a port the OS picks so runs at once never clash.
// Resolves to the server and its origin ("http://127.0.0.1:<port>").
export async function listen(handler) {
  const srv = http.createServer(handler).listen(0, "127.0.0.1");
  await new Promise((ok) => srv.once("listening", ok));
  return { srv, origin: `http://127.0.0.1:${srv.address().port}` };
}
