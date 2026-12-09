#!/usr/bin/env python3
"""Minimal Secret Santa (Çekiliş) server: one-time draw, deletes match from SQLite immediately."""
import json
import os
import secrets
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PEOPLE = [
    "doruk",
    "efe",
    "melih erol",
    "erol öz",
    "tuna",
    "yiğit",
    "ömer ata",
    "yalçın",
    "bartu",
    "osman",
]

DB_PATH = Path(__file__).with_name("cekilis.db")
DB_LOCK = threading.Lock()


def make_derangement(names: list[str]) -> list[tuple[str, str]]:
    """Return a random pairing where nobody draws themselves."""
    receivers = names[:]
    while True:
        # Fisher-Yates shuffle using cryptographic randomness
        for i in range(len(receivers) - 1, 0, -1):
            j = secrets.randbelow(i + 1)
            receivers[i], receivers[j] = receivers[j], receivers[i]
        if all(g != r for g, r in zip(names, receivers)):
            return list(zip(names, receivers))


def init_db() -> None:
    if DB_PATH.exists():
        return
    pairs = make_derangement(PEOPLE)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "CREATE TABLE draws (giver TEXT PRIMARY KEY, receiver TEXT NOT NULL)"
        )
        conn.executemany("INSERT INTO draws (giver, receiver) VALUES (?, ?)", pairs)
        conn.commit()


def pop_draw(giver: str) -> str | None:
    with DB_LOCK, sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute("SELECT receiver FROM draws WHERE giver = ?", (giver,))
        row = cur.fetchone()
        if not row:
            return None
        receiver = row[0]
        conn.execute("DELETE FROM draws WHERE giver = ?", (giver,))
        conn.commit()
        return receiver


def remaining_givers() -> list[str]:
    with DB_LOCK, sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute("SELECT giver FROM draws").fetchall()
        return [r[0] for r in rows]


HTML = """<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Yılbaşı Çekilişi</title>
<style>
  *{box-sizing:border-box}
  body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0f1115;color:#eef1f6;font-family:system-ui,-apple-system,sans-serif;padding:20px}
  .card{width:100%;max-width:400px;background:#171a21;border:1px solid #262b36;border-radius:16px;padding:24px;text-align:center}
  h1{margin:0 0 8px;font-size:22px}
  p{margin:0 0 18px;color:#9aa3b2;font-size:14px}
  select,button{width:100%;padding:12px 14px;border-radius:10px;font-size:16px;border:1px solid #2e3442}
  select{background:#0f1115;color:#eef1f6;margin-bottom:12px}
  button{background:#3b82f6;color:#fff;border:none;font-weight:600;cursor:pointer}
  button:disabled{opacity:.5;cursor:not-allowed}
  .result{margin-top:18px;padding:16px;border-radius:12px;background:#111827;border:1px solid #263248;display:none}
  .name{font-size:24px;font-weight:700;color:#60a5fa;margin-top:6px}
  .warn{margin-top:8px;font-size:12px;color:#9aa3b2}
</style>
</head>
<body>
  <div class="card">
    <h1>Hediye Çekilişi</h1>
    <p>Adını seç ve kurayı çek. Sonuç sadece 1 kez gösterilir ve veritabanından silinir.</p>
    <select id="giver">
      <option value="">-- Adını seç --</option>
    </select>
    <button id="btn" onclick="draw()">Kura Çek</button>
    <div id="res" class="result">
      <div>Hediye alacağın kişi:</div>
      <div id="target" class="name"></div>
      <div class="warn">Kaydı sildim, ekranı kapatmadan not al.</div>
    </div>
  </div>
<script>
async function load() {
  const r = await fetch('/api/remaining');
  const data = await r.json();
  const sel = document.getElementById('giver');
  sel.innerHTML = '<option value="">-- Adını seç --</option>';
  for (const name of data.remaining) {
    const o = document.createElement('option');
    o.value = name;
    o.textContent = name;
    sel.appendChild(o);
  }
  if (data.remaining.length === 0) {
    document.getElementById('btn').disabled = true;
    sel.innerHTML = '<option value="">Herkes kurasını çekti</option>';
  }
}
async function draw() {
  const giver = document.getElementById('giver').value;
  if (!giver) return;
  const btn = document.getElementById('btn');
  btn.disabled = true;
  const r = await fetch('/api/draw', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({giver})
  });
  const data = await r.json();
  if (r.ok && data.receiver) {
    document.getElementById('target').textContent = data.receiver;
    document.getElementById('res').style.display = 'block';
    await load();
  } else {
    alert(data.error || 'Bu kişi zaten kurasını çekti.');
  }
  btn.disabled = false;
}
load();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, code: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/" or self.path == "/index.html":
            body = HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/api/remaining":
            self._send_json(200, {"remaining": remaining_givers()})
            return
        self._send_json(404, {"error": "Not found"})

    def do_POST(self):
        if self.path != "/api/draw":
            self._send_json(404, {"error": "Not found"})
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(min(length, 4096))
        try:
            giver = str(json.loads(raw).get("giver", "")).strip()
        except Exception:
            self._send_json(400, {"error": "Geçersiz istek"})
            return
        if giver not in PEOPLE:
            self._send_json(400, {"error": "Geçersiz isim"})
            return
        receiver = pop_draw(giver)
        if not receiver:
            self._send_json(409, {"error": "Bu kişi zaten kurasını çekti."})
            return
        self._send_json(200, {"receiver": receiver})


if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", "8787"))
    print(f"Çekiliş sitesi hazır: http://0.0.0.0:{port}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
