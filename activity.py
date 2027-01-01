import ntpath


class TurnActivity:
    """Count completed work locally. Keep paths, commands and outputs off the wire."""
    def __init__(self):
        self.files = set()
        self.commands = set()

    def record(self, item):
        status = item.get("status")
        if item.get("type") == "commandExecution":
            key = item.get("id")
            # A non-zero exit code still means the command ran. Approval alone does not.
            ran = status == "completed" or (status == "failed" and type(item.get("exitCode")) is int)
            if ran and isinstance(key, str) and key:
                self.commands.add(key)
        elif item.get("type") == "fileChange" and status == "completed":
            for change in item.get("changes") or []:
                path = change.get("path") if isinstance(change, dict) else None
                if isinstance(path, str) and path:
                    self.files.add(ntpath.normcase(ntpath.normpath(path)))

    def opencode(self, part, root):
        state = part.get("state") or {}
        if state.get("status") != "completed":
            return
        name = part.get("tool")
        if name in ("bash", "powershell", "shell"):
            key = part.get("id") or part.get("callID")
            if isinstance(key, str) and key:
                self.commands.add(key)
        elif name in ("edit", "write", "multiedit", "apply_patch"):
            meta = state.get("metadata") or {}
            if name == "apply_patch":
                paths = [file.get("filePath") or file.get("relativePath")
                         for file in meta.get("files") or [] if isinstance(file, dict)]
            else:
                paths = [(state.get("input") or {}).get("filePath") or meta.get("filepath")
                         or (meta.get("filediff") or {}).get("file")]
            for path in paths:
                if isinstance(path, str) and path:
                    self.files.add(ntpath.normcase(ntpath.normpath(ntpath.join(root, path))))

    def attach(self, rows, index):
        # Only the last message in a turn changes, so prefix deltas still work.
        if self.files or self.commands:
            rows[index] = dict(rows[index], activity=dict(files=len(self.files), commands=len(self.commands)))
