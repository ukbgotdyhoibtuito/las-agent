from __future__ import annotations
import os, socket, subprocess, sys, time, urllib.request
from pathlib import Path
from PySide6.QtCore import QObject, QThread, Signal

APP_ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
DATA = APP_ROOT / "data"
MODEL_DIR = DATA / "models"
WORKSPACE = DATA / "workspace"
HOST, PORT = "127.0.0.1", 11437
API_BASE = f"http://{HOST}:{PORT}"

def prepare_storage():
    for folder in (MODEL_DIR, WORKSPACE, DATA / "logs", DATA / "cache", DATA / "tmp", DATA / "runtime_home"):
        folder.mkdir(parents=True, exist_ok=True)
    probe = DATA / ".write-check"; probe.write_text("ok", encoding="utf-8"); probe.unlink()

def runtime_environment():
    env = os.environ.copy(); home = DATA / "runtime_home"; temp = DATA / "tmp"
    for folder in (home, home/"AppData"/"Roaming", home/"AppData"/"Local", temp, DATA/"cache"):
        folder.mkdir(parents=True,exist_ok=True)
    env.update({"HOME":str(home),"USERPROFILE":str(home),"APPDATA":str(home/"AppData"/"Roaming"),
                "LOCALAPPDATA":str(home/"AppData"/"Local"),"TEMP":str(temp),"TMP":str(temp),
                "TMPDIR":str(temp),"XDG_CACHE_HOME":str(DATA/"cache"),"HF_HOME":str(DATA/"cache"/"huggingface")})
    return env

def bundled_server():
    root = APP_ROOT / "runtime" / "llama"
    for path in (root / "llama-server.exe", root / "cpu" / "llama-server.exe"):
        if path.is_file(): return path
    for path in root.glob("**/llama-server.exe"): return path
    raise FileNotFoundError("llama-server.exe가 없습니다. setup.bat을 실행하세요.")

class ReadyWorker(QThread):
    ready = Signal(); failed = Signal(str)
    def __init__(self, process):
        super().__init__(); self.process = process
    def run(self):
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and not self.isInterruptionRequested():
            if self.process.poll() is not None:
                if not self.isInterruptionRequested():
                    self.failed.emit("llama-server가 바로 종료됐습니다. 모델 파일이나 메모리를 확인하세요 (data/logs/engine.log).")
                return
            try:
                with urllib.request.urlopen(API_BASE + "/health", timeout=1) as r:
                    if r.status == 200: self.ready.emit(); return
            except Exception: self.msleep(250)
        if not self.isInterruptionRequested():
            self.failed.emit("llama-server가 90초 안에 준비되지 않았습니다. data/logs/engine.log를 확인하세요.")

class EngineController(QObject):
    started = Signal(); failed = Signal(str); stopped = Signal()
    def __init__(self):
        super().__init__(); self.process = None; self.ready_worker = None; self.log_handle = None
    def start(self, model_path):
        self.stop()  # 다른 모델로 바꿔 실행할 수 있게 먼저 끈다
        try:
            prepare_storage(); model = Path(model_path).resolve()
            if not model.is_file() or model.suffix.lower() != ".gguf": raise ValueError("유효한 GGUF 파일을 선택하세요.")
            server = bundled_server()
            with socket.socket() as probe:
                if probe.connect_ex((HOST, PORT)) == 0:
                    raise RuntimeError(f"{PORT} 포트를 다른 프로그램이 쓰고 있습니다. 그 프로그램을 끄고 다시 실행하세요.")
            if self.log_handle: self.log_handle.close()
            self.log_handle = (DATA/"logs"/"engine.log").open("a",encoding="utf-8")
            self.process = subprocess.Popen([str(server),"--model",str(model),"--host",HOST,"--port",str(PORT),
                "--ctx-size","8192","--n-predict","2048"], cwd=str(APP_ROOT), env=runtime_environment(),
                stdin=subprocess.DEVNULL, stdout=self.log_handle, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            self.ready_worker = ReadyWorker(self.process); self.ready_worker.ready.connect(self.started.emit)
            self.ready_worker.failed.connect(self.failed.emit); self.ready_worker.start()
        except Exception as exc: self.failed.emit(str(exc))
    def stop(self):
        if self.ready_worker and self.ready_worker.isRunning():
            self.ready_worker.requestInterruption(); self.ready_worker.wait(1500)
        process, self.process = self.process, None
        if process and process.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill","/PID",str(process.pid),"/T","/F"],capture_output=True,timeout=10,
                                   creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                else: process.terminate(); process.wait(timeout=5)
            except Exception:
                try: process.kill()
                except Exception: pass
        if self.log_handle: self.log_handle.close(); self.log_handle = None
        self.stopped.emit()
