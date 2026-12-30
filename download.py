"""추천 GGUF 모델을 Hugging Face 에서 data/models/ 로 받는다. 목록은 las-desktop 과 같은 모델."""
from __future__ import annotations
import json, os, urllib.request
from PySide6.QtCore import QThread, Signal
from engine import MODEL_DIR

CATALOG = (  # 이름, 저장소, 크기(GB), 설명
    ("Qwen3 1.7B", "unsloth/Qwen3-1.7B-GGUF", 1.1, "가볍게 시험할 때"),
    ("Qwen3 4B", "unsloth/Qwen3-4B-GGUF", 2.5, "추천 · 도구를 더 잘 써요"),
    ("Gemma 3 4B", "ggml-org/gemma-3-4b-it-GGUF", 2.5, "한국어 우수"),
    ("Qwen3 8B", "unsloth/Qwen3-8B-GGUF", 5.0, "여유 있는 PC"),
)
QUANT = "q4_k_m"

def _open(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Local-AI-Studio-Agent"}), timeout=60)

def target_path(repo):
    return MODEL_DIR / (repo.split("/")[-1].removesuffix("-GGUF") + "-Q4_K_M.gguf")

class DownloadWorker(QThread):
    progress = Signal(str)
    completed = Signal(bool, str)  # 성공 여부, 파일 경로 또는 오류 글

    def __init__(self, repo):
        super().__init__()
        self.repo = repo

    def run(self):
        target = target_path(self.repo)
        partial = target.with_suffix(".part")
        try:
            with _open(f"https://huggingface.co/api/models/{self.repo}") as response:
                names = [item["rfilename"] for item in json.load(response).get("siblings", [])]
            name = next((n for n in names if n.lower().endswith(QUANT + ".gguf") and "mmproj" not in n.lower()), None)
            if not name:
                raise RuntimeError("받을 파일을 찾지 못했습니다.")
            with _open(f"https://huggingface.co/{self.repo}/resolve/main/{name}") as response, partial.open("wb") as output:
                total, done, shown = int(response.headers.get("Content-Length") or 0), 0, -1
                while chunk := response.read(1024 * 1024):
                    if self.isInterruptionRequested():
                        raise RuntimeError("다운로드를 멈췄습니다.")
                    output.write(chunk)
                    done += len(chunk)
                    percent = done * 100 // total if total else 0
                    if percent != shown:
                        shown = percent
                        self.progress.emit(f"모델 받는 중… {percent}% ({done / 1024 ** 3:.2f}GB)")
            if total and done < total:
                raise RuntimeError("연결이 끊겨 끝까지 받지 못했습니다.")
            os.replace(partial, target)
            self.completed.emit(True, str(target))
        except Exception as exc:
            partial.unlink(missing_ok=True)
            self.completed.emit(False, f"모델 다운로드 실패: {exc}")
