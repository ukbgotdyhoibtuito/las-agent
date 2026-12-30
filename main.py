from __future__ import annotations
import json, os, subprocess, sys
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication,QDialog,QFileDialog,QHBoxLayout,QLabel,QLineEdit,QListWidget,QListWidgetItem,
 QMainWindow,QMessageBox,QPushButton,QPlainTextEdit,QSplitter,QTabWidget,QVBoxLayout,QWidget)
from agent import AgentWorker
from engine import DATA,MODEL_DIR,WORKSPACE,EngineController,prepare_storage
from tools import delete_item,saved_items
from updater import UpdateCheckWorker,UpdateDownloadWorker,can_update,current_build,launch_apply

SETTINGS,HISTORY=DATA/"settings.json",DATA/"history.json"

def load_json(path,default):
 try: return json.loads(path.read_text(encoding="utf-8"))
 except (OSError,ValueError): return default
def save_json(path,value):
 temp=path.with_suffix(".tmp"); temp.write_text(json.dumps(value,ensure_ascii=False),encoding="utf-8"); os.replace(temp,path)

class SavedDialog(QDialog):
 """모델이 저장한 기억과 할 일을 보고 지운다."""
 def __init__(self,parent):
  super().__init__(parent); self.setWindowTitle("기억 · 할 일"); self.resize(560,420)
  tabs=QTabWidget(); box=QVBoxLayout(self); box.addWidget(tabs)
  for table,title in (("memories","기억"),("todos","할 일")):
   page=QWidget(); layout=QVBoxLayout(page); items=QListWidget(); items.setWordWrap(True)
   for item_id,text,done in saved_items(table):
    item=QListWidgetItem(("✓ " if done else "")+text); item.setData(Qt.ItemDataRole.UserRole,item_id); items.addItem(item)
   button=QPushButton("선택 항목 삭제")
   button.clicked.connect(lambda _=False,t=table,w=items:self._delete(t,w))
   layout.addWidget(items); layout.addWidget(button); tabs.addTab(page,title)
 def _delete(self,table,items):
  item=items.currentItem()
  if item: delete_item(table,item.data(Qt.ItemDataRole.UserRole)); items.takeItem(items.row(item))

class MainWindow(QMainWindow):
 def __init__(self):
  super().__init__(); prepare_storage(); self.setWindowTitle("Local AI Studio Agent"); self.resize(1080,760)
  self.engine=EngineController(); self.engine.started.connect(self._engine_started); self.engine.failed.connect(self._show_error)
  self.engine.stopped.connect(self._engine_stopped)
  self.worker=None; self.engine_ready=False; self.selected_model=None
  self.history=load_json(HISTORY,[])  # 대화 한 번(턴)마다 메시지 목록 하나
  row=QHBoxLayout(); self.model_label=QLabel("GGUF 모델을 선택하세요")
  self.pick_button=self._button("모델 선택",self._pick_model); self.start_button=self._button("모델 실행",self._start_engine)
  row.addWidget(self.model_label,1)
  for widget in (self.pick_button,self.start_button,self._button("엔진 종료",self.engine.stop)): row.addWidget(widget)
  tools_row=QHBoxLayout(); self.new_button=self._button("새 대화",self._new_chat); tools_row.addWidget(self.new_button)
  tools_row.addWidget(self._button("기억 · 할 일",lambda:SavedDialog(self).exec()))
  tools_row.addWidget(self._button("작업 폴더 열기",lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(WORKSPACE)))))
  tools_row.addStretch(1)
  build=current_build(); tools_row.addWidget(QLabel(f"빌드 {build}" if build else "개발 버전"))
  self.update_button=self._button("업데이트 확인",lambda:self.check_update(True)); self.update_button.setEnabled(can_update()); tools_row.addWidget(self.update_button)
  splitter=QSplitter(Qt.Orientation.Vertical); self.chat=QPlainTextEdit(); self.chat.setReadOnly(True)
  self.chat.setPlaceholderText("예: 할 일에 '우유 사기' 추가해줘 / 내 이름은 민수야, 기억해 / 작업 폴더에 memo.txt 만들어줘")
  self.timeline=QPlainTextEdit(); self.timeline.setReadOnly(True); self.timeline.setMaximumBlockCount(500); self.timeline.setPlaceholderText("진행 타임라인")
  splitter.addWidget(self.chat); splitter.addWidget(self.timeline); splitter.setSizes([520,180])
  self.input=QLineEdit(); self.input.setPlaceholderText("메시지를 입력하세요"); self.input.returnPressed.connect(self._send)
  self.send_button=self._button("보내기",self._send); self.stop_button=self._button("중지",self._stop_agent); self.stop_button.setEnabled(False)
  input_row=QHBoxLayout(); input_row.addWidget(self.input,1); input_row.addWidget(self.send_button); input_row.addWidget(self.stop_button)
  self.status=QLabel("모델을 선택하고 실행하세요.")
  root=QVBoxLayout(); root.addLayout(row); root.addLayout(tools_row); root.addWidget(splitter,1); root.addLayout(input_row); root.addWidget(self.status)
  self.root=root; central=QWidget(); central.setLayout(root); self.setCentralWidget(central)
  self._load_model(); self._render_history()
 def check_update(self,manual=False):
  """manual 이 아니면(실행 시) 새 빌드가 있을 때만 알린다."""
  self.update_button.setEnabled(False); self.update_check=UpdateCheckWorker()
  self.update_check.completed.connect(lambda ok,message,release:self._update_checked(manual,ok,message,release))
  self.update_check.start()
 def _update_checked(self,manual,ok,message,release):
  self.update_button.setEnabled(True)
  if not ok:
   if manual: self.status.setText(message)
   return
  if release["build"]<=current_build():
   if manual: self.status.setText("이미 최신 버전이에요.")
   return
  box=QMessageBox(QMessageBox.Icon.Question,"업데이트",f"새 빌드 {release['build']} ({release['size']/1024**2:.0f}MB)가 있어요. 대화와 데이터는 유지됩니다.",parent=self)
  now=box.addButton("지금 업데이트",QMessageBox.ButtonRole.AcceptRole); box.addButton("나중에",QMessageBox.ButtonRole.RejectRole); box.exec()
  if box.clickedButton() is not now: return
  self.update_button.setEnabled(False); self.update_download=UpdateDownloadWorker(release)
  self.update_download.progress.connect(lambda percent:self.status.setText(f"업데이트 받는 중… {percent}%"))
  self.update_download.completed.connect(self._update_downloaded); self.update_download.start()
 def _update_downloaded(self,ok,message):
  self.update_button.setEnabled(True)
  if not ok: self.status.setText(message); return
  try: launch_apply()
  except OSError as exc: self.status.setText(f"업데이트를 시작하지 못했습니다: {exc}"); return
  self.update_download.wait(3000)
  if self.close(): QApplication.quit()
 def _button(self,text,action):
  button=QPushButton(text); button.clicked.connect(lambda _=False:action()); return button
 def _render_history(self):
  for turn in self.history:
   self.chat.appendPlainText("나: "+turn[0]["content"])
   self.chat.appendPlainText("Agent: "+json.loads(turn[-1]["content"])["content"]+"\n")
 def _new_chat(self):
  if self.history and QMessageBox.question(self,"새 대화","지금 대화를 지우고 새로 시작할까요?")!=QMessageBox.StandardButton.Yes: return
  self.history=[]; save_json(HISTORY,self.history); self.chat.clear(); self.timeline.clear()
 def _load_model(self):
  saved=Path(load_json(SETTINGS,{}).get("model") or "")
  models=[saved] if saved.is_file() else sorted(MODEL_DIR.glob("*.gguf"),key=lambda p:p.name.casefold())
  if models: self.selected_model=str(models[0]); self.model_label.setText(models[0].name)
 def _pick_model(self):
  path,_=QFileDialog.getOpenFileName(self,"GGUF 모델 선택",str(MODEL_DIR),"GGUF 모델 (*.gguf)")
  if path: self.selected_model=path; self.model_label.setText(Path(path).name); save_json(SETTINGS,{"model":path})
 def _start_engine(self):
  if not self.selected_model: self._pick_model()
  if not self.selected_model: return
  save_json(SETTINGS,{"model":self.selected_model}); self.engine.start(self.selected_model)
  if self.engine.process: self.status.setText("llama-server 시작 중… (모델이 크면 시간이 걸려요)"); self.start_button.setEnabled(False)
 def _engine_started(self):
  self.engine_ready=True; self.start_button.setEnabled(True); self.status.setText("모델 실행 중"); self._timeline("llama-server 준비 완료")
 def _engine_stopped(self):
  self.engine_ready=False; self.start_button.setEnabled(True); self.status.setText("엔진이 꺼져 있어요.")
 def _show_error(self,message):
  self.engine_ready=False; self.start_button.setEnabled(True); self.status.setText("오류"); QMessageBox.critical(self,"Local AI Studio Agent",message)
 def _timeline(self,message): self.timeline.appendPlainText(message)
 def _busy(self,busy):
  self.send_button.setEnabled(not busy); self.new_button.setEnabled(not busy); self.stop_button.setEnabled(busy)
 def _send(self):
  text=self.input.text().strip()
  if not text or (self.worker and self.worker.isRunning()): return
  if not self.engine_ready:
   QMessageBox.information(self,"모델 필요","먼저 GGUF 모델을 선택하고 실행하세요."); return
  self.input.clear(); self.chat.appendPlainText("나: "+text); self._timeline("새 태스크 시작"); self._busy(True)
  self.worker=AgentWorker(text,self.history)
  self.worker.timeline.connect(self._timeline); self.worker.turn.connect(self._turn); self.worker.answer.connect(self._answer)
  self.worker.failed.connect(self._agent_error); self.worker.approval_requested.connect(self._approve)
  self.worker.finished.connect(lambda:self._busy(False)); self.worker.start()
 def _turn(self,turn):
  self.history=(self.history+[turn])[-50:]; save_json(HISTORY,self.history)
 def _answer(self,text): self.chat.appendPlainText("Agent: "+text+"\n")
 def _agent_error(self,message):
  self._timeline("오류 · "+message); self.chat.appendPlainText("Agent 오류: "+message+"\n")
 def _approve(self,request):
  QApplication.alert(self)
  dialog=QDialog(self); dialog.setWindowTitle("작업 승인"); dialog.resize(520,360); box=QVBoxLayout(dialog)
  box.addWidget(QLabel("모델이 변경 작업을 요청했습니다. 실행할까요?"))
  detail=QPlainTextEdit(request.description); detail.setReadOnly(True); box.addWidget(detail)
  row=QHBoxLayout(); row.addStretch(1)
  deny=self._button("거부",dialog.reject); allow=self._button("허용",dialog.accept); deny.setDefault(True); allow.setAutoDefault(False)
  row.addWidget(deny); row.addWidget(allow); box.addLayout(row)
  request.decide(dialog.exec()==QDialog.DialogCode.Accepted)
 def _stop_agent(self):
  if self.worker and self.worker.isRunning(): self.worker.stop(); self._timeline("중지 요청됨")
 def closeEvent(self,event):
  if self.worker and self.worker.isRunning(): self.worker.stop(); self.worker.wait(1500)
  self.engine.stop(); event.accept()

def main():
 app=QApplication(sys.argv); app.setApplicationName("Local AI Studio Agent")
 window=MainWindow(); window.show()
 if can_update(): QTimer.singleShot(2000,window.check_update)
 return app.exec()
if __name__=="__main__": raise SystemExit(main())
