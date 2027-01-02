"""Windows-side project management. No browser or management listener."""
import json
import logging
import os
import sys
import tempfile
from pathlib import Path
from bridge import Problem

log = logging.getLogger("lightlink")


def project_file():
    # One-file builds extract __file__ into a temporary directory.
    launch = sys.executable if getattr(sys, "frozen", False) else __file__
    return Path(launch).resolve().parent / "data" / "projects.json"


def paths(values):
    if not isinstance(values, list):
        return []
    return list(dict.fromkeys(p for p in values if isinstance(p, str)
                              and "\x00" not in p and Path(p).is_absolute()))


class Dashboard:
    def __init__(self, host, *, history=None, initial=()):
        self.host = host
        self.history = history or project_file()
        self.recent = []
        self.unavailable = {}
        self.missing_open = {}
        self.warning = ""
        saved = {}
        source = self.history
        if history is None and not source.exists() and os.getenv("LOCALAPPDATA"):
            legacy = Path(os.environ["LOCALAPPDATA"])/"LightLink"/"projects.json"
            if legacy.is_file():
                source = legacy
        try:
            data = json.loads(source.read_text("utf-8-sig"))
            # Older releases remembered even removed folders. Never share that list automatically.
            if isinstance(data, list):
                saved = {"recent": data}
            elif isinstance(data, dict) and source == self.history:
                saved = data
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            log.warning("无法读取项目记录，请检查 %s",source)
        self.recent = paths(saved.get("recent"))[:12]
        if initial:
            # Explicit arguments replace the selection, rather than expanding it.
            for path in initial:
                self.host.projects.add(path)
        else:
            shared = paths(saved.get("shared"))
            hidden = paths(saved.get("hidden"))
            order = paths(saved.get("order"))
            known = set(shared + hidden)
            for path in dict.fromkeys(order + shared + hidden):
                if path not in known:
                    continue
                try:
                    self.host.projects.add(path, visible=path not in hidden)
                except (OSError, ValueError, RuntimeError, Problem):
                    self.unavailable[path] = path not in hidden
                    log.warning("项目目录暂不可用，已跳过 · %s",path)
            entries = saved.get("opencode", [])
            for entry in entries if isinstance(entries, list) else []:
                if not isinstance(entry, dict) or not paths([entry.get("path")]):
                    continue
                path, visible = entry["path"], entry.get("visible") is True
                try:
                    self.host.projects.add(path, engine="opencode", visible=visible)
                except (OSError, ValueError, RuntimeError, Problem):
                    self.missing_open[path] = visible
                    log.warning("OpenCode 目录暂不可用，已跳过 · %s", path)
            # IDs bind a grant to the same machine pairing, directory and tool.
            enabled = saved.get("writeEnabled", [])
            # Before 0.19, enabling Codex writes also explicitly allowed uploads.
            uploads = saved.get("uploadEnabled", enabled)
            for row in self.host.projects.describe():
                grants = uploads if row["followsCodex"] else enabled
                if isinstance(grants, list) and row["id"] in grants:
                    self.host.projects.set_writable(row["id"], True)
            downloads = saved.get("downloadEnabled", [])
            if isinstance(downloads,list):
                for row in self.host.projects.describe():
                    if row["id"] in downloads:
                        self.host.projects.set_downloads(row["id"],True)
        count = len(self.host.projects.describe())
        if count:
            log.info("已载入 %d 个共享项目",count)
        if initial or (source != self.history and self.recent):
            self.save()

    def save(self):
        projects = self.host.projects.describe(local=True)
        enabled = [p["id"] for p in projects if p["visible"] and not p["followsCodex"] and p["writable"]]
        uploads = [p["id"] for p in projects if p["visible"] and p["followsCodex"] and p["uploads"]]
        downloads = [p["id"] for p in projects if p["visible"] and p["downloads"]]
        # Keep the legacy keys Codex-only, including when both tools share a folder.
        opened = [{"path":p["path"], "visible":p["visible"]} for p in projects if p["engine"]=="opencode"]
        opened.extend({"path":p,"visible":v} for p,v in self.missing_open.items())
        projects = [p for p in projects if p["engine"]=="codex"]
        # A temporarily disconnected drive must not be forgotten when another row changes.
        projects.extend({"path":p,"visible":visible} for p,visible in self.unavailable.items())
        content = json.dumps({"shared": [p["path"] for p in projects if p["visible"]],
                              "hidden": [p["path"] for p in projects if not p["visible"]],
                              "order": [p["path"] for p in projects],
                              "recent": self.recent, "opencode": opened, "writeEnabled": enabled,
                              "uploadEnabled": uploads, "downloadEnabled": downloads}, ensure_ascii=False, indent=2)
        tmp = None
        try:
            self.history.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False,
                                             dir=self.history.parent, prefix="projects-") as f:
                tmp = Path(f.name)
                f.write(content)
            tmp.replace(self.history)
            self.warning = ""
        except OSError:
            self.warning = "项目变化仅本次有效。请将轻连放在可写目录中，重启前核对共享列表。"
            log.warning("%s · %s",self.warning,self.history)
            if tmp:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def state(self):
        result = self.host.dashboard_state()
        shared = {p["path"] for p in result["projects"]}
        result["unavailable"] = [(p,"codex") for p in self.unavailable] + [(p,"opencode") for p in self.missing_open]
        result["recent"] = [p for p in self.recent if p not in shared and p not in self.unavailable]
        return result

    def add(self, path, *, engine="codex"):
        value = str(Path(path).resolve(strict=True))
        key = self.host.projects.add(value, engine=engine)
        self.host.projects.set_visible(key, True)
        if engine=="opencode":
            self.missing_open.pop(value,None)
        else:
            self.unavailable.pop(value,None)
            self.recent = [value] + [p for p in self.recent if p != value][:11]
        self.save()
        log.info("已共享项目 · %s", Path(value).name)

    def retry(self,path,engine="codex"):
        missing = self.missing_open if engine=="opencode" else self.unavailable
        if path not in missing:
            return
        if Path(path).resolve(strict=True) != Path(path):
            raise Problem(409,"文件夹位置已变化，请移除记录后重新选择。")
        self.host.projects.add(path,visible=missing[path],engine=engine)
        del missing[path]
        self.save()
        log.info("已恢复项目 · %s",Path(path).name)

    def forget_unavailable(self,path,engine="codex"):
        if engine=="opencode":
            self.missing_open.pop(path,None)
        else:
            self.unavailable.pop(path,None)
            self.recent = [p for p in self.recent if p != path]
        self.save()
        log.info("已移除不可用项目的记录")

    def set_downloads(self, key, enabled):
        self.host.projects.set_downloads(key,enabled)
        self.save()
        log.info("已%s项目文件下载", "开启" if enabled else "关闭")

    def set_writable(self, key, enabled):
        self.host.projects.set_writable(key, enabled)
        self.save()
        if self.host.projects.items[key].gate.follows_codex:
            log.info("已%s项目文件上传", "开启" if enabled else "关闭")
        else:
            log.info("项目权限已改为%s", "读写，手机审批" if enabled else "只读")

    def set_visible(self, key, visible):
        self.host.projects.set_visible(key, visible)
        self.save()
        log.info("项目已%s", "在手机端显示" if visible else "从手机端隐藏")

    def remove(self, key, *, forget=False):
        path = next((p["path"] for p in self.host.projects.describe(local=True) if p["id"] == key and p["engine"]=="codex"), None)
        self.host.projects.remove(key)
        if forget:
            self.recent = [p for p in self.recent if p != path]
        self.save()
        log.info("已移除共享项目，电脑文件保留")

    def renew(self):
        self.host.renew()
        self.save()
        log.info("已刷新配对码，五分钟内有效")
