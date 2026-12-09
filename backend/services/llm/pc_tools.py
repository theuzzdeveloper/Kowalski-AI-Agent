from __future__ import annotations

import os
import platform
import shutil
import signal
import subprocess
import tempfile
import time
import urllib.request
import webbrowser
from pathlib import Path

from .tools import Risk, ai_tool

def param(name, kind="string", description="", *, required=True, **constraints):
    return dict(name=name, type=kind, description=description, required=required, **constraints)

def path(value):
    return Path(value).expanduser().absolute()

def desktop():
    try: import pyautogui
    except ImportError as exc:
        raise RuntimeError("Install requirements-desktop.txt to control the desktop") from exc

    pyautogui.FAILSAFE = True
    return pyautogui

@ai_tool(name="system_info", description="Read OS, Python, home and current directory.", parameters=[], risk=Risk.NONE, category="system")
def system_info():
    return {"os": platform.system(), "release": platform.release(), "machine": platform.machine(),
            "python": platform.python_version(), "home": str(Path.home()), "cwd": os.getcwd()}


@ai_tool(name="list_directory", description="List immediate directory entries, including hidden files.", parameters=[param("directory"), param("limit", "integer", required=False, minimum=1, maximum=10000)], risk=Risk.LOW, category="files")
def list_directory(directory, limit=1000):
    import itertools
    entries = list(itertools.islice(path(directory).iterdir(), limit + 1))
    return {"entries": [{"name": p.name, "path": str(p), "directory": p.is_dir(), "symlink": p.is_symlink()} for p in entries[:limit]], "truncated": len(entries) > limit}


@ai_tool(name="file_info", description="Read file size, timestamps and symlink information.", parameters=[param("filename")], risk=Risk.LOW, category="files")
def file_info(filename):
    p = path(filename)
    s = p.lstat()
    return {"path": str(p), "size": s.st_size, "modified": s.st_mtime,
            "directory": p.is_dir(), "symlink": p.is_symlink(), "mode": oct(s.st_mode)}


@ai_tool(name="read_file", description="Read a bounded portion of a UTF-8 text file by line.", parameters=[param("filename"), param("start_line", "integer", required=False, minimum=1), param("max_lines", "integer", required=False, minimum=1, maximum=10000)], risk=Risk.LOW, category="files")
def read_file(filename, start_line=1, max_lines=500):
    with path(filename).open(encoding="utf-8") as stream:
        # Bound both bytes and lines, including files containing a single huge line.
        content = stream.read(1_000_001)
    lines = content[:1_000_000].splitlines(keepends=True)
    selected = lines[start_line - 1:start_line - 1 + max_lines]
    return {"content": "".join(selected), "start_line": start_line,
            "truncated": len(content) > 1_000_000 or len(lines) > start_line - 1 + max_lines}


@ai_tool(name="write_file", description="Create a UTF-8 file; replacement requires overwrite=true.", parameters=[param("filename"), param("content"), param("overwrite", "boolean", required=False)], risk=Risk.HIGH, category="files")
def write_file(filename, content, overwrite=False):
    p = path(filename)
    with p.open("w" if overwrite else "x", encoding="utf-8") as stream:
        stream.write(content)
    return {"path": str(p), "bytes": len(content.encode("utf-8"))}


@ai_tool(name="replace_text", description="Replace an exact text occurrence; abort when count differs from expected.", parameters=[param("filename"), param("old", minLength=1), param("new"), param("expected_count", "integer", required=False, minimum=1)], risk=Risk.HIGH, category="files")
def replace_text(filename, old, new, expected_count=1):
    p = path(filename)
    text = p.read_text(encoding="utf-8")
    count = text.count(old)
    if count != expected_count:
        raise ValueError(f"Expected {expected_count} occurrences, found {count}")
    p.write_text(text.replace(old, new), encoding="utf-8")
    return {"path": str(p), "replacements": count}


@ai_tool(name="create_directory", description="Create a directory and missing parents.", parameters=[param("directory")], risk=Risk.MEDIUM, category="files")
def create_directory(directory):
    p = path(directory)
    p.mkdir(parents=True, exist_ok=True)
    return str(p)


@ai_tool(name="copy_file", description="Copy a regular file to a new destination, preserving metadata.", parameters=[param("source"), param("destination")], risk=Risk.MEDIUM, category="files")
def copy_file(source, destination):
    dest = path(destination)
    with path(source).open("rb") as src, dest.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    shutil.copystat(path(source), dest)
    return str(dest)


@ai_tool(name="move_path", description="Move or rename a file or directory to an unused destination.", parameters=[param("source"), param("destination")], risk=Risk.HIGH, category="files")
def move_path(source, destination):
    dest = path(destination)
    if os.path.lexists(dest):
        raise FileExistsError(str(dest))
    return shutil.move(str(path(source)), str(dest))


@ai_tool(name="delete_path", description="Permanently delete a file or empty directory; recursive=true deletes a directory tree.", parameters=[param("target"), param("recursive", "boolean", required=False)], risk=Risk.DANGER, category="files")
def delete_path(target, recursive=False):
    p = path(target)
    if p.resolve() in {Path(p.anchor), Path.home().resolve(), Path.cwd().resolve()}:
        raise ValueError("Refusing to delete root, home or current working directory")
    if p.is_symlink() or not p.is_dir():
        p.unlink()
    elif recursive:
        shutil.rmtree(p)
    else:
        p.rmdir()
    return {"deleted": str(p)}


@ai_tool(name="search_files", description="Find paths with a glob pattern within a directory (bounded traversal).", parameters=[param("directory"), param("pattern"), param("limit", "integer", required=False, minimum=1, maximum=10000)], risk=Risk.LOW, category="files")
def search_files(directory, pattern, limit=200):
    import fnmatch
    base = path(directory)
    results = []
    visited = 0
    for root, dirs, files in os.walk(base, followlinks=False):
        for name in dirs + files:
            visited += 1
            p = Path(root) / name
            if fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch(str(p.relative_to(base)), pattern):
                results.append(str(p))
            if len(results) >= limit or visited >= 100000:
                return {"paths": results, "truncated": True}
    return {"paths": results, "truncated": False}


@ai_tool(name="run_command", description="Run an executable with an argument array, without shell expansion. Can execute arbitrary code.", parameters=[param("command", "array", items={"type": "string"}, minItems=1), param("cwd", required=False), param("timeout", "integer", required=False, minimum=1, maximum=300)], risk=Risk.DANGER, category="process")
def run_command(command, cwd=".", timeout=30):
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = subprocess.Popen(command, cwd=path(cwd), stdout=out, stderr=err,
                                   stdin=subprocess.DEVNULL, start_new_session=os.name != "nt")
        timed_out = False
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            if os.name != "nt":
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
            process.wait()
        out.seek(0)
        err.seek(0)
        stdout, stderr = out.read(100001), err.read(100001)
    return {"returncode": process.returncode, "timed_out": timed_out,
            "stdout": stdout[:100000].decode(errors="replace"),
            "stderr": stderr[:100000].decode(errors="replace"),
            "truncated": len(stdout) > 100000 or len(stderr) > 100000}


@ai_tool(name="run_shell", description="Execute a shell script with pipelines and redirections. Arbitrary system access.", parameters=[param("script"), param("cwd", required=False), param("timeout", "integer", required=False, minimum=1, maximum=300)], risk=Risk.DANGER, category="process")
def run_shell(script, cwd=".", timeout=30):
    command = [os.environ.get("COMSPEC", "cmd.exe"), "/c", script] if os.name == "nt" else ["/bin/sh", "-c", script]
    return run_command(command, cwd, timeout)


@ai_tool(name="list_processes", description="List running process IDs and names.", parameters=[], risk=Risk.LOW, category="process")
def list_processes():
    import psutil
    return [p.info for p in psutil.process_iter(["pid", "name"], ad_value=None)]


@ai_tool(name="terminate_process", description="Request termination of a process by PID.", parameters=[param("pid", "integer", minimum=1)], risk=Risk.HIGH, category="process")
def terminate_process(pid):
    import psutil
    if pid == os.getpid():
        raise ValueError("Cannot terminate the tool host")
    psutil.Process(pid).terminate()
    return {"termination_requested": pid}


@ai_tool(name="disk_usage", description="Read total, used and free disk space in bytes.", parameters=[param("directory", required=False)], risk=Risk.NONE, category="system")
def disk_usage(directory="."):
    return dict(zip(("total", "used", "free"), shutil.disk_usage(path(directory))))


@ai_tool(name="open_url", description="Open an HTTP or HTTPS URL in the default browser.", parameters=[param("url")], risk=Risk.MEDIUM, category="network")
def open_url(url):
    from urllib.parse import urlsplit
    if urlsplit(url).scheme not in {"http", "https"}:
        raise ValueError("Only HTTP and HTTPS URLs are allowed")
    return {"opened": webbrowser.open(url)}


@ai_tool(name="fetch_url", description="Fetch HTTP/HTTPS text with a 1 MB response limit; can access local network services.", parameters=[param("url"), param("timeout", "integer", required=False, minimum=1, maximum=60)], risk=Risk.MEDIUM, category="network")
def fetch_url(url, timeout=15):
    from urllib.parse import urlsplit
    if urlsplit(url).scheme not in {"http", "https"}:
        raise ValueError("Only HTTP and HTTPS URLs are allowed")
    with urllib.request.urlopen(url, timeout=timeout) as response:
        data = response.read(1_000_001)
        return {"url": response.url, "status": response.status,
                "content": data[:1_000_000].decode(response.headers.get_content_charset() or "utf-8", errors="replace"),
                "truncated": len(data) > 1_000_000}


@ai_tool(name="screen_info", description="Read screen dimensions and mouse coordinates.", parameters=[], risk=Risk.LOW, category="desktop")
def screen_info():
    pg = desktop()
    return {"size": list(pg.size()), "cursor": list(pg.position())}


@ai_tool(name="screenshot", description="Save a screenshot to a new PNG path. May capture private information.", parameters=[param("filename")], risk=Risk.MEDIUM, category="desktop")
def screenshot(filename):
    p = path(filename)
    with p.open("xb") as stream:
        desktop().screenshot().save(stream, format="PNG")
    return {"path": str(p), "mime_type": "image/png"}


@ai_tool(name="mouse_move", description="Move the mouse to absolute screen coordinates.", parameters=[param("x", "integer", minimum=0), param("y", "integer", minimum=0)], risk=Risk.MEDIUM, category="desktop")
def mouse_move(x, y):
    desktop().moveTo(x, y, duration=0.2)
    return {"x": x, "y": y}


@ai_tool(name="mouse_click", description="Click a screen location; may activate purchases or destructive controls.", parameters=[param("x", "integer", minimum=0), param("y", "integer", minimum=0), param("button", required=False, enum=["left", "right", "middle"]), param("clicks", "integer", required=False, minimum=1, maximum=3)], risk=Risk.HIGH, category="desktop")
def mouse_click(x, y, button="left", clicks=1):
    desktop().click(x, y, clicks=clicks, interval=0.1, button=button)
    return {"clicked": True}


@ai_tool(name="mouse_scroll", description="Scroll the active window by a signed number of steps.", parameters=[param("steps", "integer", minimum=-100, maximum=100)], risk=Risk.MEDIUM, category="desktop")
def mouse_scroll(steps):
    desktop().scroll(steps)
    return {"scrolled": steps}


@ai_tool(name="mouse_drag", description="Drag from one screen location to another.", parameters=[param("start_x", "integer", minimum=0), param("start_y", "integer", minimum=0), param("end_x", "integer", minimum=0), param("end_y", "integer", minimum=0)], risk=Risk.HIGH, category="desktop")
def mouse_drag(start_x, start_y, end_x, end_y):
    pg = desktop()
    pg.moveTo(start_x, start_y)
    pg.dragTo(end_x, end_y, duration=0.5)
    return {"dragged": True}


@ai_tool(name="type_text", description="Type ASCII characters into the focused application. Use clipboard_write for Unicode.", parameters=[param("text", maxLength=10000, pattern="^[\\x00-\\x7f]*$")], risk=Risk.HIGH, category="desktop")
def type_text(text):
    desktop().write(text, interval=0.01)
    return {"characters": len(text)}


@ai_tool(name="press_keys", description="Press a key or shortcut in the focused application, e.g. ['ctrl', 's'].", parameters=[param("keys", "array", items={"type": "string"}, minItems=1, maxItems=5)], risk=Risk.HIGH, category="desktop")
def press_keys(keys):
    pg = desktop()
    if any(key not in pg.KEYBOARD_KEYS for key in keys):
        raise ValueError("Unsupported keyboard key")
    pg.hotkey(*keys)
    return {"pressed": keys}


@ai_tool(name="clipboard_read", description="Read text from the system clipboard; may contain sensitive data.", parameters=[], risk=Risk.MEDIUM, category="desktop")
def clipboard_read():
    import pyperclip
    return {"text": pyperclip.paste()[:100000]}


@ai_tool(name="clipboard_write", description="Replace the system clipboard text (Unicode supported).", parameters=[param("text", maxLength=100000)], risk=Risk.MEDIUM, category="desktop")
def clipboard_write(text):
    import pyperclip
    pyperclip.copy(text)
    return {"characters": len(text)}


@ai_tool(name="wait", description="Wait briefly for an application or screen to update.", parameters=[param("seconds", "number", minimum=0, maximum=10)], risk=Risk.NONE, category="system")
def wait(seconds):
    time.sleep(seconds)
    return {"waited": seconds}
