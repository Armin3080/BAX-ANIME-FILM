"""TEST-ONLY stand-in for the AniFlow embed host. Serves /embed/anime/ani/<id>/<ep> pages that contain a
real <video> element and report playback time to the parent with the same message shape anime-watch.js
accepts ({channel:'megacloud', event:'time', data:{currentTime, playing}}). The real AniFlow protocol
could not be verified from this sandbox (no network access)."""
from flask import Flask, Response, send_from_directory
app = Flask(__name__)
@app.route("/embed/anime/ani/<int:aid>/<int:ep>")
def embed(aid, ep):
    html = f"""<!doctype html><html><body style="margin:0;background:#000">
<video id="v" controls preload="auto" style="width:100%;height:100vh" src="/test.webm" data-aid="{aid}" data-ep="{ep}"></video>
<script>
const v=document.getElementById('v');
function post(){{ parent.postMessage({{channel:'megacloud', event:'time', data:{{currentTime:v.currentTime, playing:!v.paused}}}}, '*'); }}
['timeupdate','play','pause','seeked'].forEach(function(e){{ v.addEventListener(e, post); }});
setInterval(post, 250);
</script></body></html>"""
    return Response(html, mimetype="text/html")
@app.route("/test.webm")
def video():
    return send_from_directory("/home/claude/embed", "test.webm", conditional=True)
app.run(port=5055, threaded=True)
