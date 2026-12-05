#!/usr/bin/env python3
"""
Local MCP (Model Context Protocol) server for headless Jmol execution.

Uses JmolData.jar (the headless Jmol engine) to execute and syntax-check Jmol
scripts, and Jmol.jar (-n nodisplay) for headless image rendering.

Zero external Python dependencies (compatible with Python 3.8+).
Communicates over stdio using JSON-RPC 2.0.
"""

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_JMOL_DATA_JAR = os.environ.get(
    "JMOL_DATA_JAR",
    r"C:\Users\ktheis\Documents\jmol-16.3.31\jmol-16.3.31\JmolData.jar",
)
DEFAULT_JMOL_JAR = os.environ.get(
    "JMOL_JAR",
    r"C:\Users\ktheis\Documents\jmol-16.3.31\jmol-16.3.31\Jmol.jar",
)
DEFAULT_WORKDIR = os.environ.get(
    "JMOL_WORKDIR",
    os.path.dirname(os.path.abspath(__file__)),
)
JAVA_BIN = os.environ.get("JAVA_BIN", "java")

SUPPORTED_PROTOCOL_VERSIONS = (
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)

ERROR_PATTERNS = [
    re.compile(r"script compiler ERROR:.*", re.IGNORECASE),
    re.compile(r"script ERROR:.*", re.IGNORECASE),
    re.compile(r"^ERROR:.*", re.IGNORECASE | re.MULTILINE),
    re.compile(r"eval ERROR:.*", re.IGNORECASE),
    re.compile(r"vwr handling error condition:.*", re.IGNORECASE),
    re.compile(r"java\.[a-zA-Z0-9_.]+Exception\b.*"),
    re.compile(r"java\.[a-zA-Z0-9_.]+Error\b.*"),
]

JMOL_NOISE_LINE_RE = re.compile(r"^jmolapp\s+evalfilearsgs\b.*$", re.IGNORECASE)


def clean_jmol_stdout(stdout: str) -> str:
    """Strip Jmol's internal startup/evalfilearsgs debug lines from stdout."""
    if not stdout:
        return ""
    lines = [
        ln for ln in stdout.splitlines()
        if not JMOL_NOISE_LINE_RE.match(ln.strip())
    ]
    return "\n".join(lines).strip()


def log_err(msg: str) -> None:
    """Write diagnostic logs strictly to stderr (never stdout)."""
    sys.stderr.write("[jmol-mcp] " + msg + "\n")
    sys.stderr.flush()


def detect_jmol_errors(stdout: str, stderr: str) -> List[str]:
    """Extract Jmol compiler/runtime error messages from output."""
    combined = (stdout or "") + "\n" + (stderr or "")
    lines = combined.splitlines()
    errors: List[str] = []

    for i, line in enumerate(lines):
        matched = any(p.search(line) for p in ERROR_PATTERNS)
        if matched:
            # Include up to 3 lines of context (Jmol prints '----' and '>>>> ... <<<<')
            block = [line]
            for j in range(i + 1, min(i + 4, len(lines))):
                nxt = lines[j]
                if nxt.strip().startswith("----") or ">>>>" in nxt or nxt.strip().startswith("line "):
                    block.append(nxt)
                else:
                    break
            errors.append("\n".join(block))

    return errors


def resolve_workdir(working_dir: Optional[str]) -> str:
    if working_dir:
        path = os.path.abspath(os.path.expanduser(working_dir))
        if os.path.isdir(path):
            return path
    return DEFAULT_WORKDIR


def run_jmol_process(
    jar_path: str,
    args: List[str],
    working_dir: str,
    timeout_seconds: int,
) -> Tuple[int, str, str, float, bool]:
    """Run a Jmol jar subprocess and return (returncode, stdout, stderr, elapsed, timed_out)."""
    if not os.path.isfile(jar_path):
        return (
            1,
            "",
            "Jmol jar not found at: {}".format(jar_path),
            0.0,
            False,
        )

    cmd = [JAVA_BIN, "-jar", jar_path] + args
    t0 = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.run(
            cmd,
            cwd=working_dir,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=max(5, int(timeout_seconds) + 5),
        )
        stdout = proc.stdout.decode("utf-8", errors="replace")
        stderr = proc.stderr.decode("utf-8", errors="replace")
        rc = proc.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = (exc.stdout or b"").decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = (exc.stderr or b"").decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        stderr = (stderr + "\nProcess timed out after {}s.".format(timeout_seconds)).strip()
        rc = -1
    except Exception as exc:
        stdout = ""
        stderr = "Failed to launch Java/Jmol: {}".format(exc)
        rc = -1

    elapsed = round(time.monotonic() - t0, 3)
    return rc, stdout, stderr, elapsed, timed_out


def format_result(
    ok: bool,
    exit_code: int,
    elapsed: float,
    stdout: str,
    stderr: str,
    errors: List[str],
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "ok": ok,
        "exit_code": exit_code,
        "elapsed_seconds": elapsed,
        "errors": errors,
        "stdout": clean_jmol_stdout(stdout),
        "stderr": stderr.strip(),
    }
    if extra:
        payload.update(extra)
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(payload, indent=2, ensure_ascii=False),
            }
        ],
        "isError": not ok,
    }


def tool_run_jmol_script(arguments: Dict[str, Any]) -> Dict[str, Any]:
    script = arguments.get("script", "")
    if not isinstance(script, str) or not script.strip():
        return format_result(
            ok=False,
            exit_code=1,
            elapsed=0.0,
            stdout="",
            stderr="Parameter 'script' must be a non-empty string.",
            errors=["Parameter 'script' must be a non-empty string."],
        )

    working_dir = resolve_workdir(arguments.get("working_dir"))
    print_only = bool(arguments.get("print_only", False))
    timeout_seconds = int(arguments.get("timeout_seconds", 60))

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".spt",
            prefix="jmol_mcp_",
            encoding="utf-8",
            delete=False,
        ) as tf:
            tf.write(script)
            if not script.endswith("\n"):
                tf.write("\n")
            temp_path = tf.name

        jmol_args = ["-ionx", "-T", str(timeout_seconds)]
        if print_only:
            jmol_args.append("-p")
        jmol_args.extend(["-s", temp_path])

        rc, stdout, stderr, elapsed, timed_out = run_jmol_process(
            DEFAULT_JMOL_DATA_JAR, jmol_args, working_dir, timeout_seconds
        )
        errors = detect_jmol_errors(stdout, stderr)
        if timed_out:
            errors.append("Execution timed out after {} seconds.".format(timeout_seconds))
        ok = (rc == 0) and (not timed_out) and (len(errors) == 0)
        return format_result(
            ok=ok,
            exit_code=rc,
            elapsed=elapsed,
            stdout=stdout,
            stderr=stderr,
            errors=errors,
            extra={"working_dir": working_dir},
        )
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass


def tool_run_jmol_file(arguments: Dict[str, Any]) -> Dict[str, Any]:
    file_path = arguments.get("file_path", "")
    if not isinstance(file_path, str) or not file_path.strip():
        return format_result(
            ok=False,
            exit_code=1,
            elapsed=0.0,
            stdout="",
            stderr="Parameter 'file_path' must be a non-empty string.",
            errors=["Parameter 'file_path' must be a non-empty string."],
        )

    working_dir = resolve_workdir(arguments.get("working_dir"))
    resolved_file = file_path
    if not os.path.isabs(resolved_file):
        resolved_file = os.path.abspath(os.path.join(working_dir, resolved_file))

    if not os.path.isfile(resolved_file):
        msg = "Script file not found: {}".format(resolved_file)
        return format_result(
            ok=False,
            exit_code=1,
            elapsed=0.0,
            stdout="",
            stderr=msg,
            errors=[msg],
        )

    print_only = bool(arguments.get("print_only", False))
    timeout_seconds = int(arguments.get("timeout_seconds", 60))
    script_arguments = arguments.get("script_arguments")

    jmol_args = ["-ionx", "-T", str(timeout_seconds)]
    if print_only:
        jmol_args.append("-p")
    if script_arguments:
        jmol_args.extend(["-A", str(script_arguments)])
    jmol_args.extend(["-s", resolved_file])

    rc, stdout, stderr, elapsed, timed_out = run_jmol_process(
        DEFAULT_JMOL_DATA_JAR, jmol_args, working_dir, timeout_seconds
    )
    errors = detect_jmol_errors(stdout, stderr)
    if timed_out:
        errors.append("Execution timed out after {} seconds.".format(timeout_seconds))
    ok = (rc == 0) and (not timed_out) and (len(errors) == 0)
    return format_result(
        ok=ok,
        exit_code=rc,
        elapsed=elapsed,
        stdout=stdout,
        stderr=stderr,
        errors=errors,
        extra={"file_path": resolved_file, "working_dir": working_dir},
    )


def tool_check_jmol_syntax(arguments: Dict[str, Any]) -> Dict[str, Any]:
    script = arguments.get("script", "")
    if not isinstance(script, str) or not script.strip():
        return format_result(
            ok=False,
            exit_code=1,
            elapsed=0.0,
            stdout="",
            stderr="Parameter 'script' must be a non-empty string.",
            errors=["Parameter 'script' must be a non-empty string."],
        )

    working_dir = resolve_workdir(arguments.get("working_dir"))
    timeout_seconds = int(arguments.get("timeout_seconds", 30))

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".spt",
            prefix="jmol_check_",
            encoding="utf-8",
            delete=False,
        ) as tf:
            tf.write(script)
            if not script.endswith("\n"):
                tf.write("\n")
            temp_path = tf.name

        # Use -onx -c (without -i) so Jmol prints syntax check diagnostics
        jmol_args = ["-onx", "-c", "-T", str(timeout_seconds), "-s", temp_path]
        rc, stdout, stderr, elapsed, timed_out = run_jmol_process(
            DEFAULT_JMOL_DATA_JAR, jmol_args, working_dir, timeout_seconds
        )
        errors = detect_jmol_errors(stdout, stderr)
        if timed_out:
            errors.append("Syntax check timed out after {} seconds.".format(timeout_seconds))
        ok = (rc == 0) and (not timed_out) and (len(errors) == 0)
        return format_result(
            ok=ok,
            exit_code=rc,
            elapsed=elapsed,
            stdout=stdout,
            stderr=stderr,
            errors=errors,
            extra={"check_only": True},
        )
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass


MIME_TYPES = {
    "JPG": "image/jpeg",
    "PNG": "image/png",
    "GIF": "image/gif",
    "PPM": "image/x-portable-pixmap",
}


def tool_render_jmol_image(arguments: Dict[str, Any]) -> Dict[str, Any]:
    script = arguments.get("script", "")
    output_path = arguments.get("output_path")
    if not isinstance(script, str) or not script.strip():
        return format_result(
            ok=False,
            exit_code=1,
            elapsed=0.0,
            stdout="",
            stderr="Parameter 'script' must be a non-empty string.",
            errors=["Parameter 'script' must be a non-empty string."],
        )

    working_dir = resolve_workdir(arguments.get("working_dir"))
    width = int(arguments.get("width", 600))
    height = int(arguments.get("height", 600))
    image_format = str(arguments.get("format", "JPG")).upper()
    if image_format not in MIME_TYPES:
        image_format = "JPG"
    timeout_seconds = int(arguments.get("timeout_seconds", 60))

    has_output_path = isinstance(output_path, str) and bool(output_path.strip())
    if "return_image" in arguments and arguments["return_image"] is not None:
        return_image = bool(arguments["return_image"])
    else:
        return_image = not has_output_path

    temp_script_path = None
    temp_image_path = None
    try:
        if has_output_path:
            resolved_out = output_path.strip()
            if not os.path.isabs(resolved_out):
                resolved_out = os.path.abspath(os.path.join(working_dir, resolved_out))
        else:
            ext = "." + image_format.lower()
            with tempfile.NamedTemporaryFile(
                suffix=ext,
                prefix="jmol_img_",
                delete=False,
            ) as img_tf:
                temp_image_path = img_tf.name
            resolved_out = temp_image_path

        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".spt",
            prefix="jmol_render_",
            encoding="utf-8",
            delete=False,
        ) as tf:
            if image_format == "PNG":
                # Disable embedded PNGJ state so output is a standard PNG readable by all viewers
                tf.write("set imageState false;\n")
            tf.write(script)
            if not script.endswith("\n"):
                tf.write("\n")
            temp_script_path = tf.name

        jmol_args = [
            "-ionx",
            "-g{}x{}".format(width, height),
            "-T",
            str(timeout_seconds),
            "-s",
            temp_script_path,
            "-w",
            "{}:{}".format(image_format, resolved_out),
        ]
        rc, stdout, stderr, elapsed, timed_out = run_jmol_process(
            DEFAULT_JMOL_JAR, jmol_args, working_dir, timeout_seconds
        )
        errors = detect_jmol_errors(stdout, stderr)
        if timed_out:
            errors.append("Image render timed out after {} seconds.".format(timeout_seconds))
        image_exists = os.path.isfile(resolved_out) and os.path.getsize(resolved_out) > 0
        if not image_exists:
            errors.append("Expected output image was not created: {}".format(resolved_out))
        ok = (rc == 0) and (not timed_out) and (len(errors) == 0) and image_exists

        extra: Dict[str, Any] = {
            "image_created": image_exists,
            "format": image_format,
            "width": width,
            "height": height,
            "returned_inline": False,
        }
        if has_output_path:
            extra["output_path"] = resolved_out

        image_b64 = None
        if ok and return_image:
            with open(resolved_out, "rb") as img_f:
                raw_bytes = img_f.read()
            image_b64 = base64.b64encode(raw_bytes).decode("ascii")
            extra["returned_inline"] = True
            extra["size_bytes"] = len(raw_bytes)

        result = format_result(
            ok=ok,
            exit_code=rc,
            elapsed=elapsed,
            stdout=stdout,
            stderr=stderr,
            errors=errors,
            extra=extra,
        )
        if image_b64 is not None:
            result["content"].append(
                {
                    "type": "image",
                    "data": image_b64,
                    "mimeType": MIME_TYPES[image_format],
                }
            )
        return result
    finally:
        if temp_script_path and os.path.exists(temp_script_path):
            try:
                os.remove(temp_script_path)
            except OSError:
                pass
        if temp_image_path and os.path.exists(temp_image_path):
            try:
                os.remove(temp_image_path)
            except OSError:
                pass


TOOLS = [
    {
        "name": "run_jmol_script",
        "description": (
            "Execute a Jmol script headlessly using JmolData.jar and return stdout, stderr, "
            "and any detected Jmol compiler or runtime errors. Use 'print' statements in your "
            "script to inspect atom counts, selections, RMSD, or Storymorph validation output. "
            "Note: when using Storymorph.spt, load your PDB structures BEFORE calling "
            "'script \"Storymorph.spt\"' so its built-in demo does not auto-run."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "script": {
                    "type": "string",
                    "description": "Jmol script commands to execute.",
                },
                "working_dir": {
                    "type": "string",
                    "description": (
                        "Optional working directory for relative script/file paths. "
                        "Defaults to the storymorph workspace directory."
                    ),
                },
                "print_only": {
                    "type": "boolean",
                    "description": "If true, pass -p to Jmol so only 'print' output is returned.",
                    "default": False,
                },
                "timeout_seconds": {
                    "type": "integer",
                    "description": "Maximum execution time in seconds (default 60).",
                    "default": 60,
                },
            },
            "required": ["script"],
        },
    },
    {
        "name": "run_jmol_file",
        "description": (
            "Execute an existing .spt Jmol script file headlessly using JmolData.jar and return "
            "its output and any detected Jmol errors."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "Absolute or working-directory-relative path to a .spt file.",
                },
                "working_dir": {
                    "type": "string",
                    "description": "Optional working directory for resolving relative paths.",
                },
                "script_arguments": {
                    "type": "string",
                    "description": "Optional comma-separated arguments exposed to Jmol as _ARGUMENTS (-A).",
                },
                "print_only": {
                    "type": "boolean",
                    "description": "If true, pass -p so only 'print' output is returned.",
                    "default": False,
                },
                "timeout_seconds": {
                    "type": "integer",
                    "description": "Maximum execution time in seconds (default 60).",
                    "default": 60,
                },
            },
            "required": ["file_path"],
        },
    },
    {
        "name": "check_jmol_syntax",
        "description": (
            "Run JmolData.jar in syntax-check-only mode (-c) without loading structures or executing "
            "commands. Note: Jmol's -c mode only catches coarse syntax errors and does NOT detect "
            "unknown commands, invalid atom expressions, or runtime errors. Prefer run_jmol_script "
            "for real validation; use check_jmol_syntax only when you want a quick offline sanity "
            "check of a large script without downloading PDB files."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "script": {
                    "type": "string",
                    "description": "Jmol script text to syntax-check.",
                },
                "working_dir": {
                    "type": "string",
                    "description": "Optional working directory.",
                },
                "timeout_seconds": {
                    "type": "integer",
                    "description": "Maximum time in seconds (default 30).",
                    "default": 30,
                },
            },
            "required": ["script"],
        },
    },
    {
        "name": "render_jmol_image",
        "description": (
            "Run a Jmol script headlessly with Jmol.jar (-n) and render the resulting view. "
            "If output_path is omitted, returns the rendered image inline as a base64 MCP image "
            "block (no filesystem access needed) and cleans up the temporary file. If output_path "
            "is provided, saves the image to disk (and optionally returns it inline when "
            "return_image is true)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "script": {
                    "type": "string",
                    "description": "Jmol script commands to set up the scene before rendering.",
                },
                "output_path": {
                    "type": "string",
                    "description": (
                        "Optional output image file path (absolute or relative to working_dir). "
                        "Omit to return the image inline without leaving a file on disk."
                    ),
                },
                "return_image": {
                    "type": "boolean",
                    "description": (
                        "Whether to return the rendered image inline as an MCP image content block. "
                        "Defaults to true when output_path is omitted, and false when output_path is given."
                    ),
                },
                "width": {
                    "type": "integer",
                    "description": "Image width in pixels (default 600).",
                    "default": 600,
                },
                "height": {
                    "type": "integer",
                    "description": "Image height in pixels (default 600).",
                    "default": 600,
                },
                "format": {
                    "type": "string",
                    "enum": ["JPG", "PNG", "GIF", "PPM"],
                    "description": (
                        "Output image format (default JPG). Prefer JPG over PNG because "
                        "Jmol's headless PNG encoder can emit chunk checksums rejected by "
                        "strict PNG decoders."
                    ),
                    "default": "JPG",
                },
                "working_dir": {
                    "type": "string",
                    "description": "Optional working directory.",
                },
                "timeout_seconds": {
                    "type": "integer",
                    "description": "Maximum execution time in seconds (default 60).",
                    "default": 60,
                },
            },
            "required": ["script"],
        },
    },
]

TOOL_HANDLERS = {
    "run_jmol_script": tool_run_jmol_script,
    "run_jmol_file": tool_run_jmol_file,
    "check_jmol_syntax": tool_check_jmol_syntax,
    "render_jmol_image": tool_render_jmol_image,
}


def make_response(req_id: Any, result: Any) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def make_error(req_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }


def handle_message(msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    # Notifications have no 'id' and must not receive a response
    if req_id is None:
        return None

    if method == "initialize":
        requested_version = params.get("protocolVersion", "2024-11-05")
        protocol_version = (
            requested_version
            if requested_version in SUPPORTED_PROTOCOL_VERSIONS
            else SUPPORTED_PROTOCOL_VERSIONS[0]
        )
        return make_response(
            req_id,
            {
                "protocolVersion": protocol_version,
                "capabilities": {
                    "tools": {"listChanged": False},
                },
                "serverInfo": {
                    "name": "jmol-mcp",
                    "version": "1.0.0",
                },
            },
        )

    if method == "ping":
        return make_response(req_id, {})

    if method == "tools/list":
        return make_response(req_id, {"tools": TOOLS})

    if method == "tools/call":
        tool_name = params.get("name")
        arguments = params.get("arguments") or {}
        handler = TOOL_HANDLERS.get(tool_name)
        if handler is None:
            return make_error(req_id, -32602, "Unknown tool: {}".format(tool_name))
        try:
            result = handler(arguments)
            return make_response(req_id, result)
        except Exception as exc:
            log_err("Unhandled error in tool {}: {}".format(tool_name, exc))
            return make_error(req_id, -32603, "Internal server error: {}".format(exc))

    return make_error(req_id, -32601, "Method not found: {}".format(method))


def main() -> None:
    # Use binary stdin/stdout with explicit UTF-8 encoding for Windows safety
    stdin_buf = sys.stdin.buffer
    stdout_buf = sys.stdout.buffer

    log_err(
        "Started jmol-mcp (JmolData={}, workdir={})".format(
            DEFAULT_JMOL_DATA_JAR, DEFAULT_WORKDIR
        )
    )

    for raw_line in stdin_buf:
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = make_error(None, -32700, "Parse error: {}".format(exc))
            out = (json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8")
            stdout_buf.write(out)
            stdout_buf.flush()
            continue

        resp = handle_message(msg)
        if resp is not None:
            out = (json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8")
            stdout_buf.write(out)
            stdout_buf.flush()


if __name__ == "__main__":
    main()
