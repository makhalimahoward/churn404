"""Run once, with internet, inside the churn404 folder:  python make_offline.py
Downloads the icons and fonts into ./static and points index.html and server.py at them.
After that the dashboard needs no internet. Safe to run twice."""
import io, json, re, tarfile, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ST = HERE / "static"; ST.mkdir(exist_ok=True)

def tar(pkg, ver):
    meta = json.load(urllib.request.urlopen(f"https://registry.npmjs.org/{pkg}/{ver}"))
    data = urllib.request.urlopen(meta["dist"]["tarball"]).read()
    return tarfile.open(fileobj=io.BytesIO(data))

def grab(t, member, dest):
    (ST / dest).write_bytes(t.extractfile("package/" + member).read())

t = tar("remixicon", "4.2.0")
grab(t, "fonts/remixicon.css", "remixicon.css"); grab(t, "fonts/remixicon.woff2", "remixicon.woff2")
css = ""
for pkg, name, fam, weights in (("@fontsource/varela-round", "varela-round", "Varela Round", [400]),
                                ("@fontsource/manrope", "manrope", "Manrope", [600, 800])):
    t = tar(pkg, "5.3.0")
    for w in weights:
        f = f"{name}-latin-{w}-normal.woff2"; grab(t, "files/" + f, f)
        css += (f'@font-face{{font-family:"{fam}";font-weight:{w};font-style:normal;font-display:swap;'
                f'src:url("/static/{f}") format("woff2")}}\n')
(ST / "fonts.css").write_text(css)

h = HERE / "index.html"; s = h.read_text()
s = re.sub(r'\s*<link[^>]+fonts\.(googleapis|gstatic)\.com[^>]*>', "", s)
s = re.sub(r'<link[^>]+fonts\.googleapis\.com/css2[^>]*>\s*', "", s)
s = re.sub(r'<link[^>]+cdn\.jsdelivr\.net[^>]*>', '<link href="/static/fonts.css" rel="stylesheet">\n    '
           '<link href="/static/remixicon.css" rel="stylesheet">', s)
h.write_text(s)

v = HERE / "server.py"; s = v.read_text()
if "/static/" not in s:
    s = s.replace('            if p.startswith("/charts/"):',
'''            if p.startswith("/static/"):
                f = HERE / "static" / p.rsplit("/", 1)[-1]
                if f.is_file():
                    ct = {"css": "text/css", "woff2": "font/woff2"}.get(f.suffix[1:], "application/octet-stream")
                    return self.send(200, f.read_bytes(), ct)
                return self.send(404, {"error": "not found"})
            if p.startswith("/charts/"):''', 1)
    v.write_text(s)
print("Done. Restart server.py and hard-refresh (Ctrl+Shift+R).")