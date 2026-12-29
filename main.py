from __future__ import annotations
import sys
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication,QFileDialog,QHBoxLayout,QLabel,QLineEdit,QMainWindow,
 QMessageBox,QPushButton,QPlainTextEdit,QSplitter,QVBoxLayout,QWidget)
from agent import AgentWorker
from engine import DATA,MODEL_DIR,EngineController,prepare_storage

class MainWindow(QMainWindow):
 def __init__(self):
  super().__init__(); prepare_storage(); self.setWindowTitle("Local AI Studio Agent"); self.resize(1080,760)
  self.engine=EngineController(); self.engine.started.connect(self._engine_started); self.engine.failed.connect(self._show_error)
  self.worker=None; self.history=[]; self.selected_model=None; self.current_user_text=""
  row=QHBoxLayout(); self.model_label=QLabel("GGUF 모델을 선택하세요")
  self.pick_button=QPushButton("모델 선택"); self.start_button=QPushButton("모델 실행"); self.engine_stop=QPushButton("엔진 종료")
  self.pick_button.clicked.connect(self._pick_model); self.start_button.clicked.connect(self._start_engine); self.engine_stop.clicked.connect(self.engine.stop)
  row.addWidget(self.model_label,1); row.addWidget(self.pick_button); row.addWidget(self.start_button); row.addWidget(self.engine_stop)
  splitter=QSplitter(Qt.Orientation.Vertical); self.chat=QPlainTextEdit(); self.chat.setReadOnly(True); self.chat.setPlaceholderText("대화")
  self.timeline=QPlainTextEdit(); self.timeline.setReadOnly(True); self.timeline.setMaximumBlockCount(500); self.timeline.setPlaceholderText("진행 타임라인")
  splitter.addWidget(self.chat); splitter.addWidget(self.timeline); splitter.setSizes([500,220])
  self.input=QLineEdit(); self.input.setPlaceholderText("메시지를 입력하세요"); self.input.returnPressed.connect(self._send)
  self.send_button=QPushButton("보내기"); self.stop_button=QPushButton("중지")
  self.send_button.clicked.connect(self._send); self.stop_button.clicked.connect(self._stop_agent)
  input_row=QHBoxLayout(); input_row.addWidget(self.input,1); input_row.addWidget(self.send_button); input_row.addWidget(self.stop_button)
  self.status=QLabel("모델을 선택하고 실행하세요.")
  root=QVBoxLayout(); root.addLayout(row); root.addWidget(splitter,1); root.addLayout(input_row); root.addWidget(self.status)
  central=QWidget(); central.setLayout(root); self.setCentralWidget(central)
  self._load_model()
 def _load_model(self):
  models=sorted(MODEL_DIR.glob("*.gguf"),key=lambda p:p.name.casefold())
  if models: self.selected_model=str(models[0]); self.model_label.setText(models[0].name)
 def _pick_model(self):
  path,_=QFileDialog.getOpenFileName(self,"GGUF 모델 선택",str(MODEL_DIR),"GGUF 모델 (*.gguf)")
  if path: self.selected_model=path; self.model_label.setText(Path(path).name)
 def _start_engine(self):
  if not self.selected_model: self._pick_model()
  if not self.selected_model: return
  self.status.setText("llama-server 시작 중…"); self.start_button.setEnabled(False); self.engine.start(self.selected_model)
 def _engine_started(self):
  self.start_button.setEnabled(True); self.status.setText("모델 실행 중 · 127.0.0.1:11437"); self._timeline("llama-server 준비 완료")
 def _show_error(self,message):
  self.start_button.setEnabled(True); self.status.setText("오류"); QMessageBox.critical(self,"Local AI Studio Agent",message)
 def _timeline(self,message): self.timeline.appendPlainText(message)
 def _send(self):
  text=self.input.text().strip()
  if not text or (self.worker and self.worker.isRunning()): return
  if not self.engine.process or self.engine.process.poll() is not None:
   QMessageBox.information(self,"모델 필요","먼저 GGUF 모델을 선택하고 실행하세요."); return
  self.input.clear(); self.current_user_text=text; self.chat.appendPlainText("나: "+text); self._timeline("새 태스크 시작")
  self.send_button.setEnabled(False); self.history.append({"role":"user","content":text})
  self.worker=AgentWorker(text,self.history[:-1])
  self.worker.timeline.connect(self._timeline); self.worker.answer.connect(self._answer); self.worker.failed.connect(self._agent_error)
  self.worker.approval_requested.connect(self._approve); self.worker.finished.connect(lambda:self.send_button.setEnabled(True))
  self.worker.start()
 def _answer(self,text):
  self.chat.appendPlainText("Agent: "+text); self.history.append({"role":"assistant","content":text}); self.history=self.history[-24:]
 def _agent_error(self,message):
  self._timeline("오류 · "+message); self.chat.appendPlainText("Agent 오류: "+message)
 def _approve(self,request):
  box=QMessageBox(self); box.setWindowTitle("작업 승인"); box.setIcon(QMessageBox.Icon.Warning)
  box.setText("모델이 변경 작업을 요청했습니다."); box.setInformativeText(request.description+"\n\n실행할까요?")
  allow=box.addButton("허용",QMessageBox.ButtonRole.AcceptRole); box.addButton("거부",QMessageBox.ButtonRole.RejectRole)
  box.exec(); request.decide(box.clickedButton() is allow)
 def _stop_agent(self):
  if self.worker and self.worker.isRunning(): self.worker.stop(); self._timeline("중지 요청됨")
 def closeEvent(self,event):
  if self.worker and self.worker.isRunning(): self.worker.stop(); self.worker.wait(1500)
  self.engine.stop(); event.accept()

def main():
 app=QApplication(sys.argv); app.setApplicationName("Local AI Studio Agent")
 window=MainWindow(); window.show(); return app.exec()
if __name__=="__main__": raise SystemExit(main())
