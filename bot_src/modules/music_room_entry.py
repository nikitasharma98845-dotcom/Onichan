"""Route this bot's Main Mini App music links without changing its normal home."""

import re

ROOM_REFERENCE = re.compile(r"music_([A-Za-z0-9_-]{1,58})")
EXCLUDED_PATHS = ("/api/", "/static/", "/music-room/", "/health", "/ping")
ENTRY_SCRIPT = """<script data-onichan-music-entry>
(() => {
  const hash = new URLSearchParams(location.hash.slice(1));
  const query = new URLSearchParams(location.search);
  const signed = new URLSearchParams(hash.get('tgWebAppData') || '');
  const parameter = query.get('tgWebAppStartParam') || hash.get('tgWebAppStartParam') || signed.get('start_param');
  const match = parameter && /^music_([A-Za-z0-9_-]{1,58})$/.exec(parameter);
  if (match && !location.pathname.startsWith('/music-room/')) {
    location.replace('/music-room/room?room=' + encodeURIComponent(match[1]) + location.hash);
  }
})();
</script>"""


def register_music_entry_redirect(app):
    from flask import redirect, request

    @app.before_request
    def music_entry():
        reference = request.args.get("tgWebAppStartParam", "")
        match = ROOM_REFERENCE.fullmatch(reference)
        if (request.method == "GET" and not request.path.startswith(EXCLUDED_PATHS)
                and match):
            # Relative Location deliberately inherits Telegram's original hash,
            # keeping initData out of HTTP logs and preserving server-side auth.
            response = redirect("/music-room/room?room=" + match.group(1), code=302)
            response.headers["Cache-Control"] = "no-store"
            return response

    @app.after_request
    def music_hash_entry(response):
        if (request.method == "GET" and response.mimetype == "text/html"
                and not response.is_streamed and not response.direct_passthrough
                and not request.path.startswith(EXCLUDED_PATHS)
                and not response.headers.get("Content-Encoding")):
            # Some Telegram clients provide start_param only in the fragment.
            # A missing query parameter must not leave them at the bot homepage.
            html = response.get_data(as_text=True)
            if "</head>" in html:
                response.set_data(html.replace("</head>", ENTRY_SCRIPT + "</head>", 1))
        return response
