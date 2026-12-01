// The browser tests' file server: answers a request with the file under `root`, 404 when there is none.
import fs from "node:fs"; import path from "node:path";
const types = { ".js": "text/javascript", ".html": "text/html", ".css": "text/css" };

export function serveFile(root, url, res) {
  if (url === "/favicon.ico") { res.writeHead(204); res.end(); return; } // Chrome asks for it; the pages have none
  const file = path.join(root, url.split("?")[0]);
  fs.readFile(file, (err, data) => {
    if (err) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { "content-type": types[path.extname(file)] ?? "application/octet-stream" });
    res.end(data);
  });
}
