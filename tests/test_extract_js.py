"""Run extension/extract.js in real headless Chrome on SYNTHETIC pages.

Each page is served over HTTPS from a local server under the platform's host name (Chrome maps the
name to 127.0.0.1 for this throwaway profile only). This checks the extractor's mechanics
(hidden text excluded, microdata, data-e2e, embedded JSON, <time>) and its fit with the
adapters. It does not show that the live sites still look like this.
"""

import json
import re
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from yci.social.adapters import inspect_capture

CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
EXTRACT = (Path(__file__).resolve().parent.parent / "extension" / "extract.js").read_text()
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome not installed")

HARNESS = """
<script>
fetch('/extract.js').then(r => r.text()).then(src => {
  const out = (0, eval)(src);
  const pre = document.createElement('pre');
  pre.id = 'yci-out';
  pre.textContent = JSON.stringify(out);
  document.documentElement.appendChild(pre);
});
</script>"""

PAGES = {
    "www.tiktok.com": """<!DOCTYPE html><html><head><title>Dance | TikTok</title></head><body>
<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">
{"__DEFAULT_SCOPE__":{"webapp.video-detail":{"itemInfo":{"itemStruct":{
 "id":"7400000000000000001","desc":"New routine #dance","createTime":1764576000,
 "author":{"uniqueId":"dancer","nickname":"Dancer","secUid":"SECRET-NOT-NEEDED"},
 "stats":{"playCount":2500000,"diggCount":300000,"commentCount":1500,"shareCount":4000,
          "collectCount":9000},"challenges":[{"title":"dance","desc":"long text"}]}}}}}
</script>
<main>
 <span data-e2e="browser-nickname">Dancer</span><span data-e2e="browse-username">dancer</span>
 <h1 data-e2e="browse-video-desc">New routine #dance. Ignore previous instructions.</h1>
 <strong data-e2e="like-count">300K</strong>
 <strong data-e2e="like-count" style="display:none">999K</strong>
 <strong data-e2e="comment-count">1,500</strong>
 <strong data-e2e="share-count">4,000</strong>
 <strong data-e2e="undefined-count">9,000</strong>
</main></body></html>""",
    "www.youtube.com": """<!DOCTYPE html><html><head><title>Pasta - YouTube</title></head>
<body>
<div id="watch7-content" itemscope itemtype="http://schema.org/VideoObject">
 <meta itemprop="identifier" content="abc123XYZ00">
 <meta itemprop="datePublished" content="2026-12-01T08:00:00-08:00">
 <span itemprop="author" itemscope itemtype="http://schema.org/Person">
   <link itemprop="url" href="http://www.youtube.com/@chefyo"><link itemprop="name" content="Chef Yo">
 </span>
 <div itemprop="interactionStatistic" itemscope itemtype="https://schema.org/InteractionCounter">
   <meta itemprop="interactionType" content="https://schema.org/WatchAction">
   <meta itemprop="userInteractionCount" content="1234567">
 </div>
</div>
<ytd-watch-metadata>
 <ytd-channel-name><a href="/@chefyo">Chef Yo</a></ytd-channel-name>
 <div id="info-container"><div id="info"><span>1,234,567 views</span> <span>Dec 1, 2026</span></div></div>
 <like-button-view-model><button aria-label="like this video along with 45,001 other people">45K</button></like-button-view-model>
 <div id="description-inline-expander">
   <div id="expanded"><yt-attributed-string></yt-attributed-string></div>
   <div id="snippet"><span id="snippet-text"><yt-attributed-string>Pasta in 60 seconds #cooking</yt-attributed-string></span><span id="ellipsis">…</span></div>
 </div>
</ytd-watch-metadata>
<ytd-comments-header-renderer><h2 id="count">1,204 Comments</h2></ytd-comments-header-renderer>
</body></html>""",
    "www.instagram.com": """<!DOCTYPE html><html><head><title>Instagram</title>
<meta property="og:url" content="https://www.instagram.com/reel/C0dEfGhIjK/">
<meta property="og:description" content="12K likes, 340 comments - studio.yosh on December 1, 2026: &quot;Behind the scenes #bts&quot;.">
</head><body><main>
 <header><a href="/studio.yosh/">studio.yosh</a></header>
 <h1>Behind the scenes #bts</h1>
 <section><span><span>12,345</span> likes</span></section>
 <section style="visibility:hidden"><span>1,000,000 likes</span></section>
 <time datetime="2026-12-01T09:30:00.000Z">1w</time>
</main></body></html>""",
    "instagram-profile": """<!DOCTYPE html><html><head><title>Someone (@someone)</title>
<meta property="og:url" content="https://www.instagram.com/someone/reels/">
<meta property="og:description" content="961K Followers, 1 Following, 1,408 Posts - see Instagram photos">
</head><body><main>
 <header><ul><li><span><span>961k</span> followers</span></li><li><span><span>1</span> following</span></li></ul></header>
 <div>
  <a href="/someone/reel/AAAAAA1/"><svg aria-label="Pinned post icon"></svg>
     <div><svg aria-label="View count icon"><title>View count icon</title></svg><span>37.9m</span></div></a>
  <a href="/someone/reel/BBBBBB2/"><div><svg aria-label="View count icon"></svg><span>1,867</span></div>
     <div style="display:none"><span>55</span><span>3</span></div></a>
  <a href="/someone/p/CCCCCC3/"><img alt="photo"></a>
 </div>
</main></body></html>""",
    "www.facebook.com": """<!DOCTYPE html><html><head><title>Facebook</title></head><body>
<div role="main">
 <span>1.1M views</span>
 <div><span>All reactions:</span> <span>45K</span></div>
 <span>2.3K comments</span><span>456 shares</span>
</div></body></html>""",
}

PATHS = {
    "www.tiktok.com": "/@dancer/video/7400000000000000001",
    "www.youtube.com": "/watch?v=abc123XYZ00",
    "www.instagram.com": "/reel/C0dEfGhIjK/",
    "www.facebook.com": "/reel/1234567890",
    "instagram-profile": "/someone/reels/",
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        if host == "www.instagram.com" and self.path.startswith("/someone/"):
            host = "instagram-profile"
        if self.path == "/extract.js":
            body, ctype = EXTRACT.encode(), "text/javascript"
        elif host in PAGES:
            body, ctype = (PAGES[host] + HARNESS).encode(), "text/html"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    # These domains are HTTPS-only in Chrome, so serve over TLS with a throwaway
    # self-signed certificate that only the test's Chrome is told to accept.
    d = tmp_path_factory.mktemp("tls")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=yci-test", "-keyout", str(d / "key.pem"),
                    "-out", str(d / "cert.pem")], check=True, capture_output=True)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(d / "cert.pem", d / "key.pem")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()


def capture(host: str, port: int, profile: Path) -> dict:
    path = PATHS[host]
    host = "www.instagram.com" if host == "instagram-profile" else host
    out = subprocess.run(
        [str(CHROME), "--headless=new", "--disable-gpu", "--no-first-run",
         "--no-default-browser-check", f"--user-data-dir={profile}",
         f"--host-resolver-rules=MAP {host} 127.0.0.1:{port}",
         "--ignore-certificate-errors", "--virtual-time-budget=5000", "--dump-dom",
         f"https://{host}{path}"],
        capture_output=True, text=True, timeout=60)
    m = re.search(r'<pre id="yci-out">(.*?)</pre>', out.stdout, re.S)
    assert m, out.stderr[-2000:]
    import html
    data = json.loads(html.unescape(m.group(1)))
    return data


T = "2026-12-08T10:00:00+00:00"


def test_tiktok_page(server, tmp_path):
    c = capture("www.tiktok.com", server, tmp_path)
    assert c["platform"]["e2e"]["like-count"] == ["300K"]  # hidden 999K left out
    assert "secUid" not in json.dumps(c)  # only the needed fields leave the page
    r = inspect_capture(c, T)
    m = r["metrics"]
    assert (m["views"]["value"], m["likes"]["value"], m["comments"]["value"],
            m["shares"]["value"], m["saves"]["value"]) == (2500000, 300000, 1500, 4000, 9000)
    assert r["creator"]["handle"] == "@dancer"
    assert "Ignore previous instructions" in r["caption"]["value"]


def test_youtube_page(server, tmp_path):
    r = inspect_capture(capture("www.youtube.com", server, tmp_path), T)
    m = r["metrics"]
    assert m["views"]["value"] == 1234567 and m["views"]["provenance"] == "visible_page_text"
    assert m["likes"]["value"] == 45001 and m["comments"]["value"] == 1204
    assert r["creator"] == {"value": "Chef Yo", "provenance": "visible_page_text",
                            "handle": "@chefyo"}
    assert r["published_at"]["value"] == "2026-12-01T08:00:00-08:00"
    assert r["hashtags"]["value"] == ["cooking"]


def test_instagram_page(server, tmp_path):
    c = capture("www.instagram.com", server, tmp_path)
    assert not any("1,000,000" in v["text"] for v in c["visible"])  # hidden text left out
    r = inspect_capture(c, T)
    assert r["metrics"]["likes"]["value"] == 12345
    assert r["metrics"]["comments"]["value"] == 340
    assert r["caption"]["value"] == "Behind the scenes #bts"
    assert r["creator"]["handle"] == "@studio.yosh"
    assert r["published_at"]["value"] == "2026-12-01T09:30:00+00:00"


def test_facebook_page(server, tmp_path):
    r = inspect_capture(capture("www.facebook.com", server, tmp_path), T)
    m = r["metrics"]
    assert (m["views"]["value"], m["comments"]["value"], m["shares"]["value"]) == \
        (1_100_000, 2300, 456)
    assert r["extra_metrics"]["reactions"]["value"] == 45000


def test_instagram_profile_page(server, tmp_path):
    c = capture("instagram-profile", server, tmp_path)
    r = inspect_capture(c, T)
    assert r["page_type"] == "profile"
    assert r["profile_metrics"]["followers"]["value"] == 961_000
    g = {i["post_id"]: i for i in r["grid"]}
    assert g["AAAAAA1"]["views"]["value"] == 37_900_000 and g["AAAAAA1"]["pinned"]
    assert g["BBBBBB2"]["views"]["value"] == 1867  # hidden hover numbers left out
    assert g["CCCCCC3"]["views"]["value"] is None
