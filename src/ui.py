"""
Giao dien web chay tren may: dien form -> luu config/du-an/<ten>.yaml -> goi
`cli.py run`. Khong them thu vien, chi nghe tren 127.0.0.1.

Tier (targets, priority...) lay nguyen tu config/checkbacklink.yaml. Giao dien
chi doi thong tin du an va tu khoa 'match'.

Chay:  python src/ui.py          (hoac bam dup giao-dien.bat)
"""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yaml

sys.path.insert(0, str(Path(__file__).parent))
import bl_config
import ingest as ingest_mod
import urlutil as U

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "config" / "checkbacklink.yaml"
DU_AN = ROOT / "config" / "du-an"
PORT = 8765
CHE_DO_CHAY = {"thu": ["-n", "20"], "that": [], "tay": ["--chi-check-tay"]}

_tab_cache = {}                        # url -> groups da tai tu Google
_run = {"proc": None, "log": [], "name": ""}


def slug(ten):
    s = re.sub(r"[^a-z0-9]+", "-", bl_config.fold(str(ten))).strip("-")
    if not s:
        raise ValueError("Chưa nhập tên dự án")
    return s[:60]


def doc_yaml(name=""):
    p = DU_AN / (slug(name) + ".yaml") if name else BASE
    with open(p, encoding="utf-8") as f:
        return yaml.safe_load(f)


def form_tu_yaml(raw):
    site = raw.get("site") or {}
    return {
        "name": site.get("name", ""),
        "money": site.get("money_domain", ""),
        "targets": site.get("target_urls") or [],
        "url": (raw.get("source") or {}).get("url", ""),
        "mode": raw.get("mode", "loose"),
        "tiers": [{"n": int(n), "label": t.get("label", "Tier %s" % n),
                   "targets": t.get("targets", "money"),
                   "match": t.get("match") or []}
                  for n, t in sorted(raw["tiers"].items(), key=lambda x: int(x[0]))],
    }


def yaml_tu_form(form):
    """Config goc + nhung o nguoi dung sua. Tier chi thay 'match'."""
    raw = doc_yaml()
    name = slug(form.get("name"))
    money = str(form.get("money", "")).strip()
    url = str(form.get("url", "")).strip()
    if not money:
        raise ValueError("Chưa nhập money site")
    if not url.startswith("https://docs.google.com/"):
        raise ValueError("Link nguồn phải là link Google Sheet / Docs "
                         "(https://docs.google.com/...)")
    raw["site"] = {"name": name, "money_domain": money,
                   "target_urls": [t.strip() for t in form.get("targets", [])
                                   if t.strip()],
                   "extra_domains": []}
    raw["source"] = {"type": "auto", "url": url, "file": "",
                     "master_csv": "data/%s_master.csv" % name}
    raw["mode"] = form.get("mode", "loose")
    raw.setdefault("output", {})["dir"] = "results/%s" % name
    match = {int(t["n"]): t.get("match", []) for t in form.get("tiers", [])}
    for n, t in raw["tiers"].items():
        if int(n) in match:
            t["match"] = [m.strip() for m in match[int(n)] if m.strip()]
    return name, raw


def luu(form):
    name, raw = yaml_tu_form(form)
    bl_config.Config(raw, DU_AN / (name + ".yaml"))     # sai thi nem loi o day
    DU_AN.mkdir(parents=True, exist_ok=True)
    with open(DU_AN / (name + ".yaml"), "w", encoding="utf-8") as f:
        f.write("# Tao boi giao dien (src/ui.py). Sua tren giao dien.\n")
        yaml.safe_dump(raw, f, allow_unicode=True, sort_keys=False)
    return name


def doc_tab(form):
    """Liet ke tab cua Sheet va tab nao roi vao tier nao voi 'match' hien tai."""
    raw = doc_yaml()
    for t in form.get("tiers", []):
        for n, goc in raw["tiers"].items():
            if int(n) == int(t["n"]):
                goc["match"] = [m for m in t.get("match", []) if m.strip()]
    url = str(form.get("url", "")).strip()
    if not url.startswith("https://docs.google.com/"):
        raise ValueError("Dán link Google Sheet trước đã")
    raw["source"] = {"type": "auto", "url": url}
    cfg = bl_config.Config(raw, BASE)
    if form.get("refresh") or url not in _tab_cache:
        _tab_cache[url] = ingest_mod.doc_nguon(cfg)
    bo = [s.lower() for s in cfg.ingest["drop_sheets"]]

    out = []
    for ten, rows in _tab_cache[url]:
        so = 0
        for r in rows:
            urls = [u for c in r for u in U.extract_urls(c)]
            so += len(urls) - len(ingest_mod.trang_chu_thua(urls))
        tier = cfg.tier_for_sheet(ten)
        if tier is None:
            m = ingest_mod.TIER_HEADING_RE.search(ten)
            if m and int(m.group(1)) in cfg.tiers:
                tier = int(m.group(1))
        m = bl_config.TIER_TOKEN_RE.search(bl_config.fold(ten))
        out.append({"name": ten, "links": so, "tier": tier,
                    "skipped": any(d in ten.lower() for d in bo),
                    # ten tab ghi thang so tang thi 'match' khong doi duoc
                    "locked": bool(m and int(m.group(1)) in cfg.tiers)})
    return out


def dang_chay():
    p = _run["proc"]
    return p is not None and p.poll() is None


def them_dong(log, line):
    """Rich ve lai thanh tien trinh thanh hang nghin dong -> chi giu dong moi nhat."""
    line = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|[\u2800-\u28ff]", "", line).rstrip()
    if not line.strip():
        return
    m = re.match(r"\s*(.+?)\s+[-\u2500-\u257f ]{10,}\s*\d+/\d+", line)
    if m:
        # Chi tim o vai dong cuoi: tier sau cung co dong "render JS" trung ten.
        for i in range(len(log) - 1, max(-1, len(log) - 5), -1):
            if log[i][0] == m.group(1):
                log[i] = (m.group(1), line)
                return
    log.append((m.group(1) if m else None, line))


def doc_dong(stream, log):
    for line in stream:
        them_dong(log, line)


def chay(name, che_do):
    if dang_chay():
        raise ValueError("Đang có một lượt chạy, chờ xong hoặc bấm Dừng")
    path = DU_AN / (slug(name) + ".yaml")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
               PYTHONUNBUFFERED="1", COLUMNS="100")
    cmd = [sys.executable, str(ROOT / "src" / "cli.py"), "run",
           "-c", path.relative_to(ROOT).as_posix()] + CHE_DO_CHAY[che_do]
    p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         encoding="utf-8", errors="replace",
                         start_new_session=os.name != "nt")
    log = []
    _run.update(proc=p, log=log, name=slug(name))
    threading.Thread(target=doc_dong, args=(p.stdout, log), daemon=True).start()


def dung():
    if not dang_chay():
        return
    p = _run["proc"]
    # Giet ca cay tien trinh: Chromium la tien trinh con cua lenh run.
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)],
                       capture_output=True)
    else:
        os.killpg(p.pid, signal.SIGTERM)


def don_du_lieu():
    """Xoa ket qua va du lieu da nap cua MOI du an. Cau hinh giu nguyen."""
    if dang_chay():
        raise ValueError("Đang chạy, bấm Dừng trước khi xoá")
    res = ROOT / "results"
    fs = [p for p in res.rglob("*") if p.suffix in (".csv", ".xlsx")]
    fs += (ROOT / "data").glob("*_master.csv")
    ket = []
    for p in fs:
        try:
            p.unlink()
        except PermissionError:
            ket.append(p.name)
    for d in res.glob("*"):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    _run["log"] = []
    if ket:
        raise ValueError("Chưa xoá được %s - đóng file trong Excel rồi bấm lại"
                         % ", ".join(ket))
    return len(fs)


def mo_file(name, file=""):
    """Mo file ket qua (hoac ca thu muc) bang ung dung mac dinh cua may."""
    d = ROOT / "results" / slug(name)
    if file and file not in [x["name"] for x in ds_file(name)]:
        raise ValueError("Không tìm thấy file")
    path = d / file if file else d
    if not path.exists():
        raise ValueError("Chưa có kết quả nào")
    if os.name == "nt":
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def ds_file(name):
    d = ROOT / "results" / slug(name)
    fs = sorted(d.glob("*.xlsx"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [{"name": p.name, "kb": p.stat().st_size // 1024} for p in fs]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, ctype="application/json", code=200, extra=()):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _hop_le(self):
        # Chan DNS rebinding: chi nhan yeu cau goi dung ten may nay.
        port = self.server.server_address[1]
        ok = ("127.0.0.1:%d" % port, "localhost:%d" % port)
        origin = self.headers.get("Origin")
        return (self.headers.get("Host") in ok
                and (not origin or urlparse(origin).netloc in ok))

    def do_GET(self):
        if not self._hop_le():
            return self._send({"error": "forbidden"}, code=403)
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/":
                return self._send((ROOT / "src" / "ui.html").read_bytes(),
                                  "text/html; charset=utf-8")
            if u.path == "/api/state":
                return self._send({
                    "projects": sorted(p.stem for p in DU_AN.glob("*.yaml")),
                    "form": form_tu_yaml(doc_yaml(q.get("name", ""))),
                    "running": _run["name"] if dang_chay() else ""})
            if u.path == "/api/log":
                return self._send({
                    "lines": [d for _, d in _run["log"][-300:]],
                    "running": dang_chay(),
                    "code": _run["proc"].poll() if _run["proc"] else None})
            if u.path == "/api/files":
                return self._send(ds_file(q["name"]))
            self._send({"error": "not found"}, code=404)
        except Exception as e:
            self._send({"error": str(e)}, code=400)

    def do_POST(self):
        # Content-Type json buoc trinh duyet preflight neu trang khac goi toi.
        if not self._hop_le() or self.headers.get("Content-Type") != "application/json":
            return self._send({"error": "forbidden"}, code=403)
        try:
            body = json.loads(self.rfile.read(
                int(self.headers.get("Content-Length", 0))) or b"{}")
            if self.path == "/api/tabs":
                return self._send(doc_tab(body))
            if self.path == "/api/save":
                return self._send({"name": luu(body)})
            if self.path == "/api/run":
                chay(body["name"], body["che_do"])
                return self._send({"ok": True})
            if self.path == "/api/open":
                mo_file(body.get("name"), body.get("file", ""))
                return self._send({"ok": True})
            if self.path == "/api/reset":
                return self._send({"deleted": don_du_lieu()})
            if self.path == "/api/stop":
                dung()
                return self._send({"ok": True})
            self._send({"error": "not found"}, code=404)
        except Exception as e:
            self._send({"error": str(e)}, code=400)


def tu_kiem_tra():
    log = []
    for l in ["  Tier 1   ------------ 1/20 a", "  render JS ------------ 1/6",
              "  Tier 1   ------------ 2/20 b", "Xong", "  render JS ------------ 6/6"]:
        them_dong(log, l)
    assert [d.split()[-1] for _, d in log] == ["b", "6/6", "Xong"], log
    assert slug("../../Dự Án 1") == "du-an-1"
    global ROOT
    that = ROOT
    with tempfile.TemporaryDirectory() as tam:
        ROOT = Path(tam)
        xoa = ["results/a.xlsx", "results/du-an/b.csv", "data/x_master.csv"]
        giu = ["results/.gitkeep", "data/ghi-chu.csv", "config/du-an/x.yaml"]
        for f in xoa + giu:
            (ROOT / f).parent.mkdir(parents=True, exist_ok=True)
            (ROOT / f).touch()
        assert don_du_lieu() == 3
        assert not any((ROOT / f).exists() for f in xoa + ["results/du-an"])
        assert all((ROOT / f).exists() for f in giu)
    ROOT = that
    print("OK")


def main():
    port = PORT
    url = "http://127.0.0.1:%d" % port
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        print("Cổng %d đang bận - có thể giao diện đã mở sẵn: %s" % (port, url))
        webbrowser.open(url)
        return
    print("Giao diện đang chạy tại %s  (đóng cửa sổ này để tắt)" % url)
    if "--no-browser" not in sys.argv:
        threading.Timer(0.6, webbrowser.open, [url]).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        dung()


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(errors="replace")
    tu_kiem_tra() if "--test" in sys.argv else main()
