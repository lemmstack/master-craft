"""Model Context Protocol server configuration.

MCP is the cross-vendor protocol for exposing tools and data to a model,
so its configuration files appear in repositories regardless of which
assistant a team uses: ``.mcp.json``, ``.vscode/mcp.json``,
``.cursor/mcp.json``, and plain ``mcp.json``.

The checks here are the ones that turn a broken agent session into a
review comment: a server that declares no way to be started, a transport
that does not match the fields present, and — the one worth the most —
a credential written directly into a file that is about to be committed.
"""
from __future__ import annotations

import json
import re
from pathlib import PurePosixPath
from typing import List, Optional

from aiharness.findings import Finding, sort_findings
from aiharness.jsonutil import DuplicateKeyError, loads_strict

STANDARD = "modelcontextprotocol@2026-07-25"

_CONFIG_NAMES = {"mcp.json", ".mcp.json"}
# Both spellings are in circulation: the original "mcpServers" and the
# VS Code "servers".
_SERVER_COLLECTIONS = ("mcpServers", "servers")
_STDIO_TYPES = {"stdio", None}
_REMOTE_TYPES = {"http", "sse", "streamable-http"}
_SERVER_FIELDS = frozenset(
    {
        "command",
        "args",
        "env",
        "envFile",
        "type",
        "url",
        "headers",
        "cwd",
        "disabled",
        "timeout",
        "description",
        "gallery",
        "version",
    }
)

# Values that look like live credentials rather than references. A
# reference such as "${env:TOKEN}" or "$GITHUB_TOKEN" is the correct
# pattern and must not be flagged.
_SECRET_KEY_RE = re.compile(
    r"(?i)(token|secret|password|passwd|api[-_]?key|credential|private[-_]?key)"
)
_REFERENCE_RE = re.compile(r"^\$\{?[A-Za-z_][\w:.]*\}?$")


class McpAdapter:
    provider = "mcp"
    standard = STANDARD

    def detect(self, path: str, text: str) -> Optional[str]:
        name = PurePosixPath(path.replace("\\", "/")).name.lower()
        if name in _CONFIG_NAMES:
            return "servers"
        return None

    def _finding(
        self,
        rule_id,
        severity,
        message,
        path,
        line=None,
        remediation=None,
        confidence=1.0,
    ) -> Finding:
        return Finding(
            rule_id=rule_id,
            severity=severity,
            message=message,
            analysis_type="schema",
            confidence=confidence,
            path=path,
            line=line,
            standard=self.standard,
            remediation=remediation,
            suppressible=severity != "error",
        )

    def _check_secrets(self, name, mapping, path) -> List[Finding]:
        out: List[Finding] = []
        for key, value in sorted(mapping.items()):
            if not isinstance(value, str) or not value:
                continue
            if not _SECRET_KEY_RE.search(key):
                continue
            if _REFERENCE_RE.match(value.strip()):
                continue
            out.append(
                self._finding(
                    "mcp.server.inline-secret",
                    "warning",
                    f"server {name!r} appears to inline a credential in {key!r}; "
                    "a committed configuration file is not a secret store",
                    path,
                    remediation=(
                        "Reference an environment variable instead, e.g. "
                        '"${env:MY_TOKEN}"'
                    ),
                    confidence=0.7,
                )
            )
        return out

    def _validate_server(self, name, server, path) -> List[Finding]:
        if not isinstance(server, dict):
            return [
                self._finding(
                    "mcp.config.servers-type",
                    "error",
                    f"server {name!r} must be an object",
                    path,
                )
            ]
        out: List[Finding] = []
        for field in sorted(set(server) - _SERVER_FIELDS):
            out.append(
                self._finding(
                    "mcp.server.unknown-field",
                    "warning",
                    f"server {name!r}: field {field!r} is not a defined MCP "
                    "server option",
                    path,
                    confidence=0.85,
                )
            )

        transport = server.get("type")
        if transport is not None and (
            not isinstance(transport, str)
            or transport not in (_REMOTE_TYPES | {"stdio"})
        ):
            out.append(
                self._finding(
                    "mcp.server.type-invalid",
                    "error",
                    f"server {name!r}: type {transport!r} is not a known "
                    f"transport ({sorted(_REMOTE_TYPES | {'stdio'})})",
                    path,
                )
            )
            return sort_findings(out)

        remote = isinstance(transport, str) and transport in _REMOTE_TYPES
        if remote:
            if not isinstance(server.get("url"), str) or not server["url"].strip():
                out.append(
                    self._finding(
                        "mcp.server.url-required",
                        "error",
                        f"server {name!r} declares a {transport!r} transport but "
                        "no url, so it can never be reached",
                        path,
                        remediation="Add the server's endpoint url",
                    )
                )
        elif transport in _STDIO_TYPES:
            has_command = (
                isinstance(server.get("command"), str)
                and bool(server["command"].strip())
            )
            if not has_command and not isinstance(server.get("url"), str):
                out.append(
                    self._finding(
                        "mcp.server.command-required",
                        "error",
                        f"server {name!r} declares neither a command to launch "
                        "nor a url to connect to, so it can never start",
                        path,
                        remediation="Add a command (stdio) or a url with type http",
                    )
                )

        args = server.get("args")
        if args is not None and (
            not isinstance(args, list)
            or not all(isinstance(item, str) for item in args)
        ):
            out.append(
                self._finding(
                    "mcp.server.args-type",
                    "error",
                    f"server {name!r}: 'args' must be a list of strings",
                    path,
                )
            )
        env = server.get("env")
        if env is not None:
            if not isinstance(env, dict) or not all(
                isinstance(key, str) for key in env
            ):
                out.append(
                    self._finding(
                        "mcp.server.env-type",
                        "error",
                        f"server {name!r}: 'env' must be a mapping of "
                        "environment variable names to values",
                        path,
                    )
                )
            else:
                out.extend(self._check_secrets(name, env, path))
        headers = server.get("headers")
        if isinstance(headers, dict):
            out.extend(self._check_secrets(name, headers, path))
        return sort_findings(out)

    def validate(self, path: str, text: str, kind: str) -> List[Finding]:
        if kind != "servers":
            raise ValueError(f"unsupported MCP kind {kind!r}")
        try:
            data = loads_strict(text)
        except DuplicateKeyError as exc:
            return [
                self._finding(
                    "mcp.config.invalid-json",
                    "error",
                    f"duplicate key would silently override a server definition: {exc}",
                    path,
                    line=1,
                )
            ]
        except json.JSONDecodeError as exc:
            return [
                self._finding(
                    "mcp.config.invalid-json",
                    "error",
                    f"file is not valid JSON: {exc}",
                    path,
                    line=max(1, getattr(exc, "lineno", 1)),
                )
            ]
        if not isinstance(data, dict):
            return [
                self._finding(
                    "mcp.config.root-type",
                    "error",
                    "MCP configuration root must be an object",
                    path,
                    line=1,
                )
            ]

        out: List[Finding] = []
        found_collection = False
        for collection in _SERVER_COLLECTIONS:
            if collection not in data:
                continue
            found_collection = True
            servers = data[collection]
            if not isinstance(servers, dict):
                out.append(
                    self._finding(
                        "mcp.config.servers-type",
                        "error",
                        f"{collection!r} must be an object mapping server names "
                        "to definitions",
                        path,
                        line=1,
                    )
                )
                continue
            for name in sorted(servers):
                out.extend(self._validate_server(name, servers[name], path))
        if not found_collection:
            out.append(
                self._finding(
                    "mcp.config.servers-type",
                    "error",
                    "no server collection found; declare servers under "
                    f"one of {list(_SERVER_COLLECTIONS)}",
                    path,
                    line=1,
                )
            )
        return sort_findings(out)
