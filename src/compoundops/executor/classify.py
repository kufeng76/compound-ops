"""READ-mode command classification (docs/security-model.md section 3).

Lexical, deliberately coarse: an allowlist of read-only programs with
argument screens, and an absolute rejection of shell operators (detected
only where they take effect — outside quotes, or as command substitution
inside double quotes) so an allowed program cannot be turned into an
arbitrary command. Since v0.18.2 bare unquoted `&` and `<<` are rejected
too; nothing previously rejected became allowed. Scripts execute in READ
mode only when the manifest allowlists them via read_only_commands.
"""

from __future__ import annotations

import shlex

# Programs that cannot change system state with normal arguments. Programs
# with dangerous subcommands are governed by _SUBCOMMAND_RULES.
_READ_ONLY_PROGRAMS = {
    "cat", "head", "tail", "ls", "ps", "pgrep", "ss", "lsof", "netstat",
    "df", "du", "free", "uptime", "uname", "hostname", "id", "whoami",
    "printenv", "date", "curl", "wget", "ping", "nc", "grep", "wc",
    "find", "test", "echo", "sleep", "true", "false", "vm_stat", "sw_vers",
    "nvidia-smi",
}

# program -> allowed first subcommand(s); anything else is mutating.
_SUBCOMMAND_RULES: dict[str, set[str]] = {
    "docker": {"ps", "images", "inspect", "logs", "stats", "version", "top"},
    "systemctl": {"status", "show", "list-units", "is-active", "is-enabled", "--version"},
    "git": {"status", "log", "diff", "show", "rev-parse", "describe", "branch", "remote"},
    "journalctl": set(),  # flag checks below
    "npu-smi": {"info"},  # Ascend query verb; set/-upg/reset are mutating
}

# Arguments that make otherwise-read programs write or execute.
_FORBIDDEN_FLAGS = {
    "curl": {"-X", "--request", "-d", "--data", "--data-binary", "--data-raw",
             "-T", "--upload-file", "-F", "--form", "--form-string",
             "-o", "--output", "--remote-name", "--remote-name-all", "--config",
             "--dump-header", "--cookie-jar", "--trace", "--trace-ascii", "--libcurl",
             "--data-urlencode", "--json", "--create-dirs",
             "--output-dir", "--etag-save", "--hsts", "--alt-svc", "--log-file"},
    "git": {"--output", "--ext-diff", "--textconv", "--exec", "--open-files-in-pager"},
    "journalctl": {"--rotate", "--flush", "--sync", "--relinquish-var",
                   "--setup-keys", "--update-catalog", "--vacuum-size",
                   "--vacuum-time", "--vacuum-files", "--cursor-file"},
    "find": {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint",
             "-fprintf", "-fprint0", "-fls"},
    "ss": {"--kill", "--diag"},
    "nvidia-smi": {"-f", "--filename", "-r", "--gpu-reset", "-pl", "--power-limit",
                   "-ac", "--applications-clocks", "-acp",
                   "--application-clock-defaults", "-lgc", "--lock-gpu-clocks",
                   "-lmc", "--lock-memory-clocks", "-rgc", "--reset-gpu-clocks",
                   "-rmc", "--reset-memory-clocks", "-c", "--compute-mode",
                   "-e", "-pm", "--persistence-mode", "-am", "-ar", "-ca"},
}

_INTERPRETERS = {"sh", "bash"}


def _normalize_path(token: str) -> str:
    """Strip one leading './' from relative path-like tokens (containing
    '/') so spelling variants of the same script entry match. Bare names
    and absolute remainders ('.//x' -> '/x') are left alone: './name' is a
    cwd file, 'name' a PATH lookup, './/x' an absolute path — different
    executables, never conflated."""
    if (token.startswith("./") and "/" in token[2:]
            and not token[2:].startswith("/")):
        return token[2:]
    return token


def _effective_operators(command: str) -> list[str]:
    """Shell operators that take effect at parse time: those outside quotes,
    plus command substitution (`$(`, backtick), which the shell expands even
    inside double quotes. Operators inside single quotes are literal data —
    a quoted regex may contain ';'. Outside quotes a backslash
    escapes the next character."""
    found: list[str] = []
    i, n = 0, len(command)
    quoted: str | None = None  # None | "'" | '"'
    while i < n:
        ch = command[i]
        if quoted == "'":
            if ch == "'":
                quoted = None
        elif quoted == '"':
            if ch == '"':
                quoted = None
            elif ch == "`":
                found.append("`")  # substitution runs inside ""
            elif command.startswith("$(", i):
                found.append("$(")
                i += 1
        elif ch == "\\":
            i += 1  # skip escaped character
        elif ch == "'":
            quoted = "'"
        elif ch == '"':
            quoted = '"'
        elif ch in ";|<>&\n":
            found.append(ch)
        elif ch == "`":
            found.append("`")
        elif command.startswith("$(", i):
            found.append("$(")
            i += 1
        i += 1
    return found


def classify_readonly(command: str, extra_allowed: list[str] | None = None) -> tuple[bool, str]:
    """Decide whether `command` may run in READ mode. Returns (ok, reason)."""
    ops = _effective_operators(command)
    if ops:
        return False, (f"shell operator {ops[0]!r} present; "
                       f"READ mode runs plain commands only")
    try:
        argv = shlex.split(command)
    except ValueError as exc:
        return False, f"cannot parse command: {exc}"
    if not argv:
        return False, "empty command"
    program = argv[0]
    extra = {_normalize_path(p) for p in (extra_allowed or [])}
    if program in _INTERPRETERS:
        # `sh <script>` is equivalent to executing the script directly, so
        # it is READ-safe exactly when the script itself is allowlisted.
        script = (_normalize_path(argv[1])
                  if len(argv) > 1 and not argv[1].startswith("-") else None)
        if script is not None and script in extra:
            return True, ("manifest read_only_commands entry "
                          "(interpreter-invoked)")
        return False, ("interpreting scripts is not classified read-only; "
                       "allowlist the script itself")
    if _normalize_path(program) in extra:
        return True, "manifest read_only_commands entry"
    if program.startswith("./") or program.startswith("/"):
        return False, "path-executed program not in read_only_commands"
    if program in _SUBCOMMAND_RULES:
        allowed_subs = _SUBCOMMAND_RULES[program]
        if allowed_subs and len(argv) > 1 and argv[1] not in allowed_subs:
            return False, f"{program} {argv[1]!r} is not a read-only subcommand"
    if program in _READ_ONLY_PROGRAMS or program in _SUBCOMMAND_RULES:
        args = argv[1:]
        # Several system utilities accept a new value as a positional
        # argument. Only admit query forms before approval.
        if program == "hostname" and any(a not in {
                "-a", "-d", "-f", "-i", "-I", "-s", "-A", "--alias", "--domain",
                "--fqdn", "--ip-address", "--all-ip-addresses", "--short",
                "--all-fqdns"} for a in args):
            return False, "hostname is restricted to queries"
        if program == "date" and any(
                a not in {"-u", "--utc", "--universal", "-R", "--rfc-email", "-I"}
                and not a.startswith(("+", "--iso-8601=", "--rfc-3339=", "--date="))
                for a in args):
            return False, "date is restricted to displaying a time"
        if program == "nc":
            flags = [a[1:] for a in args if a.startswith("-")]
            if not any("z" in f for f in flags) or any(
                    c not in "zvnw46u0123456789" for f in flags for c in f):
                return False, "nc requires a zero-I/O probe"
        if program == "git" and args:
            if args[0] == "branch" and any(arg not in {
                    "--show-current", "--list", "--all", "--remotes", "-a", "-r",
                    "-v", "-vv", "--verbose", "--no-color"} for arg in args[1:]):
                return False, "git branch is restricted to listing branches"
            if args[0] == "remote" and args[1:] not in ([], ["-v"], ["--verbose"]):
                return False, "git remote is restricted to listing remotes"
        if program == "wget":
            # An ordinary GET saves a file. Only allow explicit probes.
            if not any(a in {"--spider", "-qO-"} for a in args) or any(
                    a.startswith("-") and a not in {"--spider", "-qO-", "-q", "--quiet"}
                    for a in args):
                return False, "wget must be a read-only probe"
        forbidden = _FORBIDDEN_FLAGS.get(program, set())
        for arg in args:
            option = arg.partition("=")[0]
            # curl and ss combine short flags and accept attached values.
            short_write = (arg.startswith("-") and not arg.startswith("--") and (
                (program == "curl" and any(c in "XdoOTFDcK" for c in arg[1:]))
                or (program == "ss" and any(c in "KD" for c in arg[1:]))))
            if option in forbidden or short_write:
                return False, f"{program} argument {arg} can write or execute"
        return True, ""
    return False, f"program {program!r} is not in the READ allowlist"
