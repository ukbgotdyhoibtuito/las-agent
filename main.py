from __future__ import annotations
import json, os, sys
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices,QPixmap
from PySide6.QtWidgets import (QApplication,QDialog,QFileDialog,QFrame,QGridLayout,QHBoxLayout,QLabel,QLineEdit,QListWidget,QListWidgetItem,
 QMainWindow,QMenu,QMessageBox,QPushButton,QPlainTextEdit,QScrollArea,QTabWidget,QVBoxLayout,QWidget)
from agent import AgentWorker
from download import CATALOG,DownloadWorker,target_path
from app_icon import draw as draw_logo,make_icon
from ui import PALETTES,TaskTimeline,stylesheet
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

SUGGESTIONS=("오늘 할 일 정리해줘","내 이름은 민수야. 기억해줘","할 일에 '우유 사기' 추가해줘","작업 폴더에 memo.txt 만들어줘")

class MainWindow(QMainWindow):
 def __init__(self):
  super().__init__(); prepare_storage(); self.setWindowTitle("Local AI Studio Agent"); self.resize(980,760)
  self.engine=EngineController(); self.engine.started.connect(self._engine_started); self.engine.failed.connect(self._show_error)
  self.engine.stopped.connect(self._engine_stopped)
  self.worker=None; self.download=None; self.engine_ready=False; self.selected_model=None; self.pending=None; self.timeline=None; self.used_tool=False
  self.history=load_json(HISTORY,[])  # 대화 한 번(턴)마다 메시지 목록 하나
  header=QHBoxLayout(); logo=QLabel(); mark=QPixmap.fromImage(draw_logo(48,PALETTES["light" if QApplication.styleHints().colorScheme()==Qt.ColorScheme.Light else "dark"]["text"])); mark.setDevicePixelRatio(2); logo.setPixmap(mark); header.addWidget(logo); header.addWidget(QLabel("Local AI Studio Agent")); header.addStretch(1)
  self.model_button=self._button("모델 선택",self._pick_model); header.addWidget(self.model_button)
  self.new_button=self._button("새 대화",self._new_chat); header.addWidget(self.new_button)
  more=QPushButton("⋯"); menu=QMenu(self); more.setMenu(menu); header.addWidget(more)
  menu.addAction("기억 · 할 일",lambda:SavedDialog(self).exec())
  menu.addAction("작업 폴더 열기",lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(WORKSPACE))))
  menu.addAction("모델 끄기",self.engine.stop)
  menu.addSeparator()
  build=current_build(); action=menu.addAction(f"업데이트 확인 ({f'빌드 {build}' if build else '개발 버전'})",lambda:self.check_update(True)); action.setEnabled(can_update())
  self.scroll=QScrollArea(); self.scroll.setWidgetResizable(True)
  self.scroll.verticalScrollBar().rangeChanged.connect(lambda _,maximum:self.scroll.verticalScrollBar().setValue(maximum))
  self.input=QLineEdit(); self.input.setPlaceholderText("무엇이든 맡겨 보세요"); self.input.returnPressed.connect(self._send)
  self.send_button=self._button("↑",self._send_or_stop); self.send_button.setObjectName("Send")
  composer=QFrame(); composer.setObjectName("Composer"); line=QHBoxLayout(composer); line.setContentsMargins(14,8,8,8)
  line.addWidget(self.input,1); line.addWidget(self.send_button)
  self.status=QLabel(""); self.status.setObjectName("Muted"); self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
  bottom=QWidget(); bottom.setMaximumWidth(780); box=QVBoxLayout(bottom); box.setContentsMargins(0,0,0,0); box.addWidget(composer); box.addWidget(self.status)
  low=QHBoxLayout(); low.addStretch(1); low.addWidget(bottom,100); low.addStretch(1)
  root=QVBoxLayout(); root.setContentsMargins(18,12,18,10); root.addLayout(header); root.addWidget(self.scroll,1); root.addLayout(low)
  central=QWidget(); central.setLayout(root); self.setCentralWidget(central)
  self._load_model(); self._render_history(); self.input.setFocus()
  if self.selected_model: QTimer.singleShot(0,self._start_engine)  # 지난 모델은 알아서 켠다
  else: self.status.setText("먼저 오른쪽 위 '모델 선택'에서 모델을 받아 주세요.")
 def check_update(self,manual=False):
  """manual 이 아니면(실행 시) 새 빌드가 있을 때만 알린다."""
  self.update_check=UpdateCheckWorker()
  self.update_check.completed.connect(lambda ok,message,release:self._update_checked(manual,ok,message,release))
  self.update_check.start()
 def _update_checked(self,manual,ok,message,release):
  if not ok:
   if manual: self.status.setText(message)
   return
  if release["build"]<=current_build():
   if manual: self.status.setText("이미 최신 버전이에요.")
   return
  box=QMessageBox(QMessageBox.Icon.Question,"업데이트",f"새 빌드 {release['build']} ({release['size']/1024**2:.0f}MB)가 있어요. 대화와 데이터는 유지됩니다.",parent=self)
  now=box.addButton("지금 업데이트",QMessageBox.ButtonRole.AcceptRole); box.addButton("나중에",QMessageBox.ButtonRole.RejectRole); box.exec()
  if box.clickedButton() is not now: return
  self.update_download=UpdateDownloadWorker(release)
  self.update_download.progress.connect(lambda percent:self.status.setText(f"업데이트 받는 중… {percent}%"))
  self.update_download.completed.connect(self._update_downloaded); self.update_download.start()
 def _update_downloaded(self,ok,message):
  if not ok: self.status.setText(message); return
  try: launch_apply()
  except OSError as exc: self.status.setText(f"업데이트를 시작하지 못했습니다: {exc}"); return
  self.update_download.wait(3000)
  if self.close(): QApplication.quit()
 def _button(self,text,action):
  button=QPushButton(text); button.clicked.connect(lambda _=False:action()); return button
 def _reset_view(self):
  page=QWidget(); outer=QHBoxLayout(page); column=QWidget(); column.setMaximumWidth(760)
  self.column=QVBoxLayout(column); self.column.setSpacing(14); outer.addStretch(1); outer.addWidget(column,100); outer.addStretch(1)
  self.welcome=None; self.scroll.setWidget(page)
 def _render_history(self):
  self._reset_view()
  if not self.history:
   self.welcome=QWidget(); box=QVBoxLayout(self.welcome); box.setSpacing(10)
   title=QLabel("무엇을 도와드릴까요?"); title.setObjectName("Title"); title.setAlignment(Qt.AlignmentFlag.AlignCenter)
   note=QLabel("할 일과 기억을 챙기고, 작업 폴더의 파일을 다룹니다. 바꾸기 전에는 항상 물어봐요."); note.setObjectName("Muted"); note.setAlignment(Qt.AlignmentFlag.AlignCenter); note.setWordWrap(True)
   grid=QGridLayout(); grid.setSpacing(10)
   for i,text in enumerate(SUGGESTIONS):
    button=self._button(text,lambda t=text:self._suggest(t)); button.setObjectName("Suggest"); grid.addWidget(button,i//2,i%2)
   box.addWidget(title); box.addWidget(note); box.addSpacing(12); box.addLayout(grid)
   self.column.addStretch(1); self.column.addWidget(self.welcome); self.column.addStretch(2); return
  for turn in self.history:
   self._add_user(turn[0]["content"]); self._add_text(json.loads(turn[-1]["content"])["content"])
  self.column.addStretch(1)
 def _append(self,widget):
  self.column.insertWidget(self.column.count()-1,widget)
 def _add_user(self,text):
  row=QWidget(); line=QHBoxLayout(row); line.setContentsMargins(0,0,0,0); line.addStretch(1)
  bubble=QFrame(); bubble.setObjectName("BubbleUser"); box=QVBoxLayout(bubble); box.setContentsMargins(16,10,16,10)
  label=QLabel(text); label.setTextFormat(Qt.TextFormat.PlainText); label.setWordWrap(True)
  label.setMinimumWidth(min(480,max(label.fontMetrics().horizontalAdvance(l) for l in text.split("\n"))+24)); label.setMaximumWidth(520)
  box.addWidget(label); line.addWidget(bubble)
  self._append(row) if self._has_tail() else self.column.addWidget(row)
 def _add_text(self,text):
  label=QLabel(text); label.setTextFormat(Qt.TextFormat.MarkdownText); label.setWordWrap(True)
  label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse); self.column.addWidget(label) if not self._has_tail() else self._append(label)
 def _has_tail(self):
  count=self.column.count(); return bool(count) and self.column.itemAt(count-1).spacerItem() is not None
 def _new_chat(self):
  if self.worker and self.worker.isRunning(): return
  if self.history and QMessageBox.question(self,"새 대화","지금 대화를 지우고 새로 시작할까요?")!=QMessageBox.StandardButton.Yes: return
  self.history=[]; save_json(HISTORY,self.history); self._render_history()
 def _suggest(self,text): self.input.setText(text); self._send()
 def _load_model(self):
  saved=Path(load_json(SETTINGS,{}).get("model") or "")
  models=[saved] if saved.is_file() else sorted(MODEL_DIR.glob("*.gguf"),key=lambda p:p.name.casefold())
  if models: self.selected_model=str(models[0]); self.model_button.setText(models[0].name)
 def _pick_model(self):
  """받은 모델 고르기, 추천 모델 받기, 내 파일 열기를 한 창에서."""
  if self.download and self.download.isRunning(): return
  dialog=QDialog(self); dialog.setWindowTitle("모델"); dialog.resize(460,320); box=QVBoxLayout(dialog)
  items=QListWidget(); box.addWidget(items)
  def add(text,value): item=QListWidgetItem(text); item.setData(Qt.ItemDataRole.UserRole,value); items.addItem(item)
  for path in sorted(MODEL_DIR.glob("*.gguf")): add(f"✓ {path.stem}  (받음)",("file",str(path)))
  for name,repo,size,note in CATALOG:
   if not target_path(repo).is_file(): add(f"⬇ {name}  ·  {size}GB  ·  {note}",("repo",repo))
  items.setCurrentRow(0); items.itemDoubleClicked.connect(lambda _:dialog.accept())
  row=QHBoxLayout(); box.addLayout(row); other=[]
  row.addWidget(self._button("내 파일 선택…",lambda:(other.append(True),dialog.accept()))); row.addStretch(1)
  use=self._button("사용 / 받기",dialog.accept); use.setObjectName("Primary"); row.addWidget(use)
  if dialog.exec()!=QDialog.DialogCode.Accepted: return
  if other: self._pick_file(); return
  if not items.currentItem(): return
  kind,value=items.currentItem().data(Qt.ItemDataRole.UserRole)
  if kind=="file": self._use_model(value); return
  self.download=DownloadWorker(value); self.download.progress.connect(self.status.setText)
  self.download.completed.connect(self._downloaded); self.model_button.setText("받는 중…"); self.download.start()
 def _downloaded(self,ok,value):
  if ok: self._use_model(value); return
  self.model_button.setText("모델 선택"); self.status.setText(value)
 def _use_model(self,path):
  self.selected_model=path; self.model_button.setText(Path(path).name); self._start_engine()
 def _pick_file(self):
  path,_=QFileDialog.getOpenFileName(self,"GGUF 모델 선택",str(MODEL_DIR),"GGUF 모델 (*.gguf)")
  if path: self._use_model(path)
 def _start_engine(self):
  if not self.selected_model: return
  save_json(SETTINGS,{"model":self.selected_model}); self.engine.start(self.selected_model)
  if self.engine.process: self.status.setText("모델을 켜는 중… 크면 시간이 조금 걸려요.")
 def _engine_started(self):
  self.engine_ready=True; self.status.setText("")
  if self.pending: text,self.pending=self.pending,None; self._run(text)
 def _engine_stopped(self):
  self.engine_ready=False; self.status.setText("모델이 꺼져 있어요.")
 def _show_error(self,message):
  self.engine_ready=False; self.status.setText("모델을 켜지 못했어요."); self.pending=None
  QMessageBox.critical(self,"Local AI Studio Agent",message)
 def _busy(self,busy):
  self.send_button.setText("■" if busy else "↑"); self.new_button.setEnabled(not busy)
 def _send_or_stop(self):
  if self.worker and self.worker.isRunning(): self.worker.stop()
  else: self._send()
 def _send(self):
  text=self.input.text().strip()
  if not text or self.pending or (self.worker and self.worker.isRunning()): return
  if not self.selected_model: self._pick_model()
  if not self.selected_model: return
  self.input.clear()
  if self.engine_ready: self._run(text); return
  self.pending=text; self.status.setText("모델이 켜지면 바로 시작할게요…")
  if not (self.engine.process and self.engine.process.poll() is None): self._start_engine()
 def _run(self,text):
  if self.welcome: self._reset_view(); self.column.addStretch(1)
  self._add_user(text); self.timeline=TaskTimeline(); self.used_tool=False; self._append(self.timeline); self._busy(True)
  self.worker=AgentWorker(text,self.history)
  self.worker.timeline.connect(self._step); self.worker.turn.connect(self._turn); self.worker.answer.connect(self._answer)
  self.worker.failed.connect(self._agent_error); self.worker.approval_requested.connect(self._approve)
  self.worker.finished.connect(self._finished); self.worker.start()
 def _step(self,step):
  self.used_tool=self.used_tool or "icon" in step; self.timeline.add(step)
 def _close_timeline(self,failed=""):
  if not self.timeline: return
  if self.used_tool or failed: self.timeline.finish("작업 과정 보기",failed)
  else: self.timeline.hide()
  self.timeline=None
 def _turn(self,turn):
  self.history=(self.history+[turn])[-50:]; save_json(HISTORY,self.history)
 def _answer(self,text): self._close_timeline(); self._add_text(text)
 def _agent_error(self,message): self._close_timeline("오류가 났어요"); self._add_text("오류: "+message)
 def _finished(self):
  self._busy(False)
  if self.timeline: self._close_timeline("중지했어요")
 def _approve(self,request):
  QApplication.alert(self)
  dialog=QDialog(self); dialog.setWindowTitle("작업 승인"); dialog.resize(520,360); box=QVBoxLayout(dialog)
  box.addWidget(QLabel("모델이 변경 작업을 요청했습니다. 실행할까요?"))
  detail=QPlainTextEdit(request.description); detail.setReadOnly(True); box.addWidget(detail)
  row=QHBoxLayout(); row.addStretch(1)
  deny=self._button("거부",dialog.reject); allow=self._button("허용",dialog.accept); deny.setDefault(True); allow.setAutoDefault(False)
  row.addWidget(deny); row.addWidget(allow); box.addLayout(row)
  request.decide(dialog.exec()==QDialog.DialogCode.Accepted)
 def closeEvent(self,event):
  if self.download and self.download.isRunning(): self.download.requestInterruption(); self.download.wait(3000)
  if self.worker and self.worker.isRunning(): self.worker.stop(); self.worker.wait(1500)
  self.engine.stop(); event.accept()

def main():
 app=QApplication(sys.argv); app.setApplicationName("Local AI Studio Agent")
 dark=app.styleHints().colorScheme()!=Qt.ColorScheme.Light; app.setStyleSheet(stylesheet(dark))
 app.setWindowIcon(make_icon())
 window=MainWindow(); window.show()
 if can_update(): QTimer.singleShot(2000,window.check_update)
 return app.exec()
if __name__=="__main__": raise SystemExit(main())
