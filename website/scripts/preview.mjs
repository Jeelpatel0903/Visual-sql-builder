import http from 'node:http';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const directory = path.resolve(fileURLToPath(new URL('../dist/', import.meta.url)));
const port = Number(process.env.PORT || 4173);
const types = { '.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png', '.woff2': 'font/woff2', '.txt': 'text/plain; charset=utf-8', '.xml': 'application/xml; charset=utf-8' };
const hostingHeaders = {};
try {
  const lines = (await readFile(path.join(directory, '_headers'), 'utf8')).split('\n');
  for (const line of lines) {
    const match = line.match(/^\s+([^:]+):\s*(.+)$/);
    if (match) hostingHeaders[match[1]] = match[2];
  }
} catch { /* Build instructions are returned below if output does not exist. */ }
const server = http.createServer(async (req, res) => {
  try {
    const pathname = decodeURIComponent(new URL(req.url, 'http://localhost').pathname);
    const target = path.resolve(directory, `.${pathname === '/' ? '/index.html' : pathname}`);
    if (!target.startsWith(`${directory}${path.sep}`) && target !== path.join(directory, 'index.html')) { res.writeHead(403).end(); return; }
    const body = await readFile(target);
    res.writeHead(200, { ...hostingHeaders, 'Content-Type': types[path.extname(target)] || 'application/octet-stream' });
    res.end(req.method === 'HEAD' ? undefined : body);
  } catch { res.writeHead(404, { 'Content-Type': 'text/plain' }).end('Not found. Run npm run build first.'); }
});
server.listen(port, '127.0.0.1', () => console.log(`Preview: http://127.0.0.1:${port}`));
