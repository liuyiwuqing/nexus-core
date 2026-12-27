#!/usr/bin/env python3
"""NEXUS Mac Bridge: authenticated loopback HTTP, fixed tools, durable execution IDs."""
import argparse
from contextlib import contextmanager
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import re
import sqlite3
import subprocess
import time
import uuid

APPLICATIONS = {
    "codex": Path("/Applications/Codex.app"),
    "idea": Path("/Applications/IntelliJ IDEA.app"),
    "clion": Path("/Applications/CLion.app"),
    "webstorm": Path("/Applications/WebStorm.app"),
}
FIELDS = {"system.info": None, "project.status": "projectId", "app.open": "applicationId"}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class Denied(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


class Bridge:
    def __init__(self, configuration, database):
        self.key = configuration.get("token", "")
        if len(self.key) < 32 or any(char.isspace() for char in self.key):
            raise ValueError("bridge_token_requires_32_nonspace_characters")
        self.projects = {}
        for name, value in configuration.get("projects", {}).items():
            path = Path(value)
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", name) or not path.is_absolute() or not path.is_dir():
                raise ValueError("invalid_project_whitelist")
            self.projects[name] = path.resolve()
        self.applications = configuration.get("applications", [])
        if not isinstance(self.applications, list) or any(name not in APPLICATIONS for name in self.applications):
            raise ValueError("invalid_application_whitelist")
        self.database = str(database)
        Path(database).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS executions(
                request_id TEXT PRIMARY KEY, digest TEXT NOT NULL, state TEXT NOT NULL,
                response TEXT NOT NULL, created_at INTEGER NOT NULL)""")
            # A process may have stopped after launching an action but before recording its result.
            for (request_id,) in db.execute("SELECT request_id FROM executions WHERE state='executing'").fetchall():
                result = self.result(request_id, "unknown", error="bridge_restarted_during_execution")
                db.execute("UPDATE executions SET state='unknown',response=? WHERE request_id=?", (canonical(result), request_id))
        Path(database).chmod(0o600)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.database, timeout=3)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def result(request_id, state, result=None, error=""):
        return {"requestId": request_id, "state": state, "result": result or {}, "error": error}

    def catalog(self):
        return {"tools": [
            {"id": "system.info", "risk": "read_only", "available": True},
            {"id": "project.status", "risk": "read_only", "available": bool(self.projects), "projectIds": sorted(self.projects)},
            {"id": "app.open", "risk": "confirmation", "available": platform.system() == "Darwin" and any(APPLICATIONS[name].is_dir() for name in self.applications),
             "applicationIds": [name for name in self.applications if APPLICATIONS[name].is_dir()]},
        ]}

    def lookup(self, request_id):
        with self.connect() as db:
            row = db.execute("SELECT response FROM executions WHERE request_id=?", (request_id,)).fetchone()
        if row is None:
            raise Denied(404, "execution_not_found")
        return json.loads(row[0])

    def approve(self, request_id, tool, arguments, approval):
        if not isinstance(approval, dict) or set(approval) != {"actor", "expiresAt", "signature"}:
            raise Denied(403, "confirmation_required")
        actor, expires = approval["actor"], approval["expiresAt"]
        if not isinstance(actor, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", actor):
            raise Denied(403, "invalid_confirmation")
        if type(expires) is not int or not time.time() < expires <= time.time() + 301:
            raise Denied(403, "confirmation_expired")
        digest = hashlib.sha256(canonical(arguments).encode()).hexdigest()
        text = f"{request_id}\n{actor}\n{tool}\n{digest}\n{expires}"
        expected = hmac.new(self.key.encode(), text.encode(), hashlib.sha256).hexdigest()
        if not isinstance(approval["signature"], str) or not hmac.compare_digest(expected, approval["signature"]):
            raise Denied(403, "invalid_confirmation")

    def execute(self, body):
        if not isinstance(body, dict) or not {"requestId", "toolId", "arguments"} <= set(body) or set(body) - {"requestId", "toolId", "arguments", "approval"}:
            raise Denied(400, "invalid_request")
        request_id, tool, arguments = body["requestId"], body["toolId"], body["arguments"]
        try:
            if not isinstance(request_id, str) or str(uuid.UUID(request_id)) != request_id:
                raise ValueError()
        except ValueError:
            raise Denied(400, "invalid_request_id") from None
        if tool not in FIELDS:
            raise Denied(403, "tool_not_allowed")
        field = FIELDS[tool]
        if not isinstance(arguments, dict) or set(arguments) != ({field} if field else set()):
            raise Denied(400, "invalid_arguments")
        if field and (not isinstance(arguments[field], str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", arguments[field])):
            raise Denied(400, "invalid_arguments")
        digest = hashlib.sha256(canonical({"toolId": tool, "arguments": arguments}).encode()).hexdigest()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT digest,response FROM executions WHERE request_id=?", (request_id,)).fetchone()
            if row:
                if row[0] != digest:
                    raise Denied(409, "idempotency_conflict")
                return json.loads(row[1])
            if tool == "app.open":
                self.approve(request_id, tool, arguments, body.get("approval"))
            result = self.result(request_id, "executing")
            db.execute("INSERT INTO executions VALUES(?,?,?,?,?)", (request_id, digest, "executing", canonical(result), int(time.time())))
        try:
            output = self.run(tool, arguments)
            result = self.result(request_id, "succeeded", output)
        except Denied as error:
            result = self.result(request_id, "failed", error=error.code)
        except subprocess.TimeoutExpired:
            result = self.result(request_id, "unknown", error="tool_timed_out")
        except Exception:
            result = self.result(request_id, "unknown", error="tool_result_unknown")
        with self.connect() as db:
            db.execute("UPDATE executions SET state=?,response=? WHERE request_id=?", (result["state"], canonical(result), request_id))
        return result

    def run(self, tool, arguments):
        if tool == "system.info":
            return {"system": platform.system(), "release": platform.release(), "machine": platform.machine(), "cpuCount": os.cpu_count()}
        if tool == "project.status":
            root = self.projects.get(arguments["projectId"])
            if root is None or not root.is_dir() or root.resolve() != root:
                raise Denied(403, "project_not_allowed")
            base = ["/usr/bin/git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", "-C", str(root)]
            branch = subprocess.run(base + ["rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, timeout=5, check=False)
            status = subprocess.run(base + ["status", "--porcelain=v1", "--untracked-files=no"], capture_output=True, timeout=5, check=False)
            if branch.returncode or status.returncode:
                raise Denied(409, "project_status_failed")
            return {"projectId": arguments["projectId"], "branch": branch.stdout.decode(errors="replace").strip()[:160], "changedFiles": len(status.stdout.splitlines())}
        application_id = arguments["applicationId"]
        if application_id not in self.applications or platform.system() != "Darwin" or not APPLICATIONS[application_id].is_dir():
            raise Denied(403, "application_not_allowed")
        outcome = subprocess.run(["/usr/bin/open", "-a", str(APPLICATIONS[application_id])], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8, check=False)
        if outcome.returncode:
            raise Denied(409, "application_launch_failed")
        return {"applicationId": application_id, "launchRequested": True}


def create_server(configuration, database, port):
    bridge = Bridge(configuration, database)

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *_):
            pass

        def send_json(self, status, result):
            body = canonical(result).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def dispatch(self, method):
            try:
                host = self.headers.get("Host", "")
                if host not in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}") or self.headers.get("Origin"):
                    raise Denied(403, "origin_not_allowed")
                if not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + bridge.key):
                    raise Denied(401, "unauthorized")
                if method == "GET" and self.path == "/health":
                    return self.send_json(200, {"state": "ready"})
                if method == "GET" and self.path == "/tools":
                    return self.send_json(200, bridge.catalog())
                if method == "GET" and re.fullmatch(r"/executions/[a-f0-9-]{36}", self.path):
                    return self.send_json(200, bridge.lookup(self.path.rsplit("/", 1)[1]))
                if method == "POST" and self.path == "/execute":
                    length = self.headers.get("Content-Length", "")
                    if not length.isdigit() or not 0 < int(length) <= 16384 or self.headers.get("Transfer-Encoding"):
                        raise Denied(413, "invalid_body_size")
                    body = json.loads(self.rfile.read(int(length)))
                    return self.send_json(200, bridge.execute(body))
                raise Denied(404, "not_found")
            except Denied as error:
                self.send_json(error.status, {"error": error.code})
            except (ValueError, TypeError, UnicodeError):
                self.send_json(400, {"error": "invalid_request"})
            except Exception:
                self.send_json(500, {"error": "bridge_unavailable"})

        def do_GET(self):
            self.dispatch("GET")

        def do_POST(self):
            self.dispatch("POST")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--database", type=Path, default=Path(__file__).resolve().parent / "data/executions.sqlite")
    parser.add_argument("--port", type=int, default=8091)
    args = parser.parse_args()
    os.umask(0o077)
    if args.config.stat().st_mode & 0o077:
        parser.error("配置包含凭据，请先设置文件权限为 600。")
    try:
        configuration = json.loads(args.config.read_text())
        with create_server(configuration, args.database, args.port) as server:
            print(f"NEXUS_BRIDGE_READY {server.server_port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError):
        parser.exit(1, "Bridge 启动失败，请检查本机配置和端口。\n")


if __name__ == "__main__":
    main()
