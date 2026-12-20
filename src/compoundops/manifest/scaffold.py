"""Plan init by filename only. The preview and writer share this plan."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import stat

import yaml

from compoundops.manifest.detect import detect_with_reason
from compoundops.manifest.template import TEMPLATE_WRAPPERS, template_path, wrapper_path

MANIFEST = ".ops/project-ops.yaml"


def _linked_directory(path: Path) -> bool:
    # Windows directory junctions are not symlinks.
    return path.is_symlink() or (os.name == "nt" and path.resolve() != path.absolute())


@contextmanager
def _open_output(dest: Path, *, replace: bool):
    """Do not open a replacement with O_TRUNC before checking the actual file."""
    if _linked_directory(dest.parent) or dest.is_symlink():
        raise FileExistsError(dest)
    flags = os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    if not replace:
        flags |= os.O_CREAT | os.O_EXCL
    else:
        flags |= getattr(os, "O_NONBLOCK", 0)
    if os.open in os.supports_dir_fd and hasattr(os, "O_DIRECTORY"):
        parent = os.open(dest.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(dest.name, flags, 0o666, dir_fd=parent)
        finally:
            os.close(parent)
    else:
        fd = os.open(dest, flags, 0o666)
    with os.fdopen(fd, "wb") as stream:
        if replace:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise FileExistsError(dest)
            stream.truncate(0)
        yield stream


@dataclass
class Scaffold:
    template: str
    reason: str
    files: dict[str, str]

    @property
    def conflict(self) -> str | None:
        return next((p for p, action in self.files.items() if action == "conflict"), None)

    def preview(self) -> dict:
        # Review hints come only from the packaged template.
        example = yaml.safe_load(template_path(self.template).read_text(encoding="utf-8"))
        review = ["project.name", "environments (targets and protection)"]
        review += [field for field in ("services", "dependencies", "tasks", "secrets")
                   if field in example]
        commands = {task: example[task]["command"] for task in ("test", "deploy", "rollback")
                    if task in example}
        review += [f"{task}.command" for task in commands]
        if self.conflict:
            step = "Keep existing files. Review conflicts in a copy before compoundops validate."
        else:
            step = ("In a disposable copy only, review the proposed files, scaffold and edit "
                    "the template, then run compoundops validate.")
        return {"ok": True, "command": "init", "dry_run": True, "template": self.template,
                "reason": self.reason, "files": self.files, "template_commands": commands,
                "review": review, "next_step": step}

    def write(self, root: Path) -> dict[str, list[str]] | None:
        if self.conflict:
            raise FileExistsError(self.conflict)
        created, skipped = [], []
        for relative, action in self.files.items():
            dest = root / relative
            if action == "skip":
                skipped.append(str(dest))
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            source = template_path(self.template) if relative == MANIFEST else wrapper_path(dest.stem)
            # A file appearing between planning and creation must survive.
            with source.open("rb") as src, _open_output(dest, replace=action == "replace") as out:
                shutil.copyfileobj(src, out)
                if relative != MANIFEST:
                    if hasattr(os, "fchmod"):
                        os.fchmod(out.fileno(), 0o755)
                    else:
                        dest.chmod(0o755)
                    created.append(str(dest))
        if self.template in TEMPLATE_WRAPPERS:
            return {"created": created, "skipped": skipped}
        return None


def plan_scaffold(root: Path, template: str, detect: bool, force: bool) -> Scaffold:
    reason = "selected template"
    if detect:
        template, reason = detect_with_reason(root)
    files = {MANIFEST: "create"}
    for name in TEMPLATE_WRAPPERS.get(template, ()):
        files[f"scripts/{name}.sh"] = "create"
    for relative in files:
        dest = root / relative
        if (_linked_directory(dest.parent) or (dest.parent.exists() and not dest.parent.is_dir())
                or (relative == MANIFEST and dest.is_symlink())):
            files[relative] = "conflict"
        elif dest.exists() or dest.is_symlink():
            if relative != MANIFEST:
                files[relative] = "skip"
            else:
                can_replace = force and dest.is_file() and dest.stat().st_nlink == 1
                files[relative] = "replace" if can_replace else "conflict"
    if "conflict" in files.values():
        files = {p: "skip" if action != "conflict" else action for p, action in files.items()}
    return Scaffold(template, reason, files)
