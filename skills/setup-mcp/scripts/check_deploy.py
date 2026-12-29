#!/usr/bin/env python3
"""Check the sign-in endpoints of a deployed MCP server, without a token.

Usage: python3 check_deploy.py https://app.example.com/mcp

It follows the steps a client takes before the browser opens. It also tries to
register a client with a redirect URL that the server must refuse. A server that
accepts it keeps that test client. Exits 1 when a check fails.
"""
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

TIME_LIMIT = 10  # seconds Claude waits for discovery and registration
UNKNOWN_REDIRECT = "https://unknown-client.example/callback"
problems = []


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Show a redirect as the answer: a client may not follow it either."""

    def redirect_request(self, *args):
        return None


opener = urllib.request.build_opener(NoRedirect)


def check(passed, label):
    print(f"{'ok  ' if passed else 'FAIL'} {label}")
    if not passed:
        problems.append(label)


def send(label, url, body=None):
    """The status, headers and JSON of one request. Also checks how long it took."""
    headers = {
        "Accept": "application/json, text/event-stream",
        "User-Agent": "setup-mcp-check/1.0",  # firewalls block urllib's default
    }
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()

    start = time.monotonic()
    try:
        response = opener.open(urllib.request.Request(url, data, headers), timeout=60)
    except urllib.error.HTTPError as error:
        response = error
    except OSError as error:  # URLError and timeouts
        sys.exit(f"Can't reach {url}: {error}")
    with response:
        text = response.read()
    seconds = time.monotonic() - start
    check(seconds < TIME_LIMIT, f"{label} answers within {TIME_LIMIT} seconds ({seconds:.1f})")

    try:
        content = json.loads(text)
    except ValueError:
        content = None
    return response.code, response.headers, content if isinstance(content, dict) else {}


def well_known(name, url):
    """The metadata URL for an address: the well-known part goes before its path."""
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}/.well-known/{name}{parts.path.rstrip('/')}"


def urls_in(value):
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [url for item in value for url in urls_in(item)]
    return [value] if isinstance(value, str) and re.match(r"https?://", value) else []


def check_https(label, metadata):
    insecure = [url for url in urls_in(metadata) if not url.startswith("https://")]
    check(not insecure, f"{label} has only https URLs" + (f": {', '.join(insecure)}" if insecure else ""))


def finish():
    print(f"\n{len(problems)} failed" if problems else "\nNo problems")
    sys.exit(1 if problems else 0)


def main():
    if len(sys.argv) != 2 or not re.match(r"https?://", sys.argv[1]):
        sys.exit(__doc__)
    server = sys.argv[1]
    check(server.startswith("https://"), "the server URL is https")

    status, headers, _ = send("a call without a token", server, {
        "jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "setup-mcp-check", "version": "1.0"},
        },
    })
    check(status == 401, f"a call without a token gets 401 (got {status})")
    named = re.search(r'resource_metadata="?([^",\s]+)', headers.get("WWW-Authenticate") or "")
    check(named is not None, "the 401 names the resource metadata")

    if named:
        check_https("the WWW-Authenticate header", named.group(1))
    resource_url = named.group(1) if named else well_known("oauth-protected-resource", server)
    status, _, resource = send("the resource metadata", resource_url)
    check(status == 200, f"the resource metadata exists (got {status})")
    check_https("the resource metadata", resource)
    check(resource.get("resource") == server, f"the metadata is for this server (got {resource.get('resource')})")
    issuers = resource.get("authorization_servers") or []
    check(bool(issuers), "the metadata names an authorization server")
    if not issuers:
        finish()

    for name in ("oauth-authorization-server", "openid-configuration"):
        status, _, oauth = send(name, well_known(name, issuers[0]))
        if status == 200 and oauth:
            break
    check(status == 200 and bool(oauth), f"the sign-in metadata exists (got {status})")
    check_https("the sign-in metadata", oauth)
    check("S256" in (oauth.get("code_challenge_methods_supported") or []), "sign-in supports PKCE with S256")
    endpoint = oauth.get("registration_endpoint")
    check(bool(endpoint), "the metadata names a registration endpoint")
    if not endpoint:
        finish()

    status, _, client = send("registration", endpoint, {
        "client_name": "setup-mcp check",
        "redirect_uris": [UNKNOWN_REDIRECT],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    })
    # Only 400 and 422 say the input was refused. A 403, 429 or 500 proves nothing.
    check(status in (400, 422), f"registration refuses an unknown redirect URL (got {status})")
    if client.get("client_id"):
        print(f"     Delete the test client {client['client_id']}")
    finish()


if __name__ == "__main__":
    main()
