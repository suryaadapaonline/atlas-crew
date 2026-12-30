"""Response headers and a bounded request body for trip creation."""

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}


class SecurityMiddleware:
    def __init__(
        self, app: ASGIApp, *, max_request_bytes: int, development: bool, allowed_origins: list[str]
    ) -> None:
        self.app = app
        self.max_request_bytes = max_request_bytes
        self.development = development
        self.allowed_origins = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def secured_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers[name] = value
                if self.development and scope["path"] in {"/docs", "/redoc"}:
                    headers["Content-Security-Policy"] = (
                        "default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net; "
                        "style-src 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
                        "font-src https://fonts.gstatic.com; img-src https://fastapi.tiangolo.com data:; "
                        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
                    )
            await send(message)

        if scope["method"] == "POST" and scope["path"].rstrip("/") == "/api/trips":
            headers = Headers(scope=scope)
            body = bytearray()
            oversized = False
            length = headers.get("content-length", "")
            if length.isascii() and length.isdigit() and (
                len(length) > 18 or int(length) > self.max_request_bytes
            ):
                oversized = True
            while not oversized:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                oversized = len(body) + len(chunk) > self.max_request_bytes
                if not oversized:
                    body.extend(chunk)
                if not message.get("more_body", False):
                    break
            if oversized:
                origin = headers.get("origin")
                cors_headers = {}
                if origin is not None and origin in self.allowed_origins:
                    cors_headers = {
                        "Access-Control-Allow-Origin": origin,
                        "Access-Control-Allow-Credentials": "true",
                        "Vary": "Origin",
                    }
                response = JSONResponse(
                    status_code=413,
                    headers=cors_headers,
                    content={"error": {
                        "code": "request_too_large", "message": "Trip request is too large.", "details": [],
                    }},
                )
                await response(scope, receive, secured_send)
                return

            original_receive = receive
            replayed = False

            async def replay() -> Message:
                nonlocal replayed
                if replayed:
                    return await original_receive()
                replayed = True
                return {"type": "http.request", "body": bytes(body)}

            receive = replay
        await self.app(scope, receive, secured_send)
