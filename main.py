from __future__ import annotations
import json, os, sys
from datetime import date
from pathlib import Path
from PySide6.QtCore import QLockFile, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices,QPixmap
from PySide6.QtWidgets import (QApplication,QDialog,QFileDialog,QFrame,QHBoxLayout,QLabel,QLineEdit,QListWidget,QListWidgetItem,
 QCheckBox,QMainWindow,QMenu,QMessageBox,QPushButton,QSystemTrayIcon,QScrollArea,QTabWidget,QVBoxLayout,QWidget,QInputDialog)
from agent import AgentWorker
from download import CATALOG,DownloadWorker,target_path
from app_icon import draw as draw_logo,make_icon
from ui import PALETTES,stylesheet
from engine import DATA,MODEL_DIR,WORKSPACE,EngineController,prepare_storage
from tools import delete_item,due_reminders,saved_items,take_due
from task_store import add_goal,create_task,fail_task,finish_goal,finish_task,get_goal,list_goals,list_tasks,mark_goal_run,next_goal,note_goal,recover_tasks
from updater import UpdateCheckWorker,UpdateDownloadWorker,can_update,current_build,launch_apply

SETTINGS,HISTORY=DATA/"settings.json",DATA/"history.json"
AUTO=DATA/"auto.json"

def load_json(path,default):
 try: return json.loads(path.read_text(encoding="utf-8"))
 except (OSError,ValueError): return default
def save_json(path,value):
 temp=path.with_suffix(".tmp"); temp.write_text(json.dumps(value,ensure_ascii=False),encoding="utf-8"); os.replace(temp,path)

class SavedDialog(QDialog):
 """모델이 저장한 기억과 할 일을 보고 지운다."""
 def __init__(self,parent):
  super().__init__(parent); self.setWindowTitle("할 일 · 예약 · 기억"); self.resize(560,420)
  tabs=QTabWidget(); box=QVBoxLayout(self); box.addWidget(tabs)
  for table,title in (("memories","기억"),("todos","할 일"),("reminders","예약")):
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
  super().__init__(); prepare_storage(); self.setWindowTitle("Local AI Studio Agent"); self.resize(1120,760)
  self.engine=EngineController(); self.engine.started.connect(self._engine_started); self.engine.failed.connect(self._show_error)
  self.engine.stopped.connect(self._engine_stopped)
  self.worker=None; self.download=None; self.engine_ready=False; self.selected_model=None; self.pending=None; self.typing=None; self.scheduled=False
  self.notified_reminders=set(); self.active_task_id=None; self.interrupted_tasks=recover_tasks()
  self.history=load_json(HISTORY,[])  # 대화 한 번(턴)마다 메시지 목록 하나
  header=QHBoxLayout(); logo=QLabel(); mark=QPixmap.fromImage(draw_logo(48,PALETTES["light" if QApplication.styleHints().colorScheme()==Qt.ColorScheme.Light else "dark"]["text"])); mark.setDevicePixelRatio(2); logo.setPixmap(mark); header.addWidget(logo); header.addWidget(QLabel("Local AI Studio Agent")); self.state_label=QLabel(""); self.state_label.setObjectName("Muted"); header.addWidget(self.state_label); header.addStretch(1)
  self.model_button=self._button("모델 선택",self._pick_model); header.addWidget(self.model_button)
  header.addWidget(self._button("할 일 · 예약 · 기억",lambda:(SavedDialog(self).exec(),self._refresh_panel())))
  more=QPushButton("⋯"); menu=QMenu(self); more.setMenu(menu); header.addWidget(more)
  menu.addAction("대화 지우기",self._clear_chat)
  menu.addAction("작업 폴더 열기",lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(WORKSPACE))))
  menu.addAction("모델 끄기",self.engine.stop)
  menu.addSeparator()
  build=current_build(); action=menu.addAction(f"업데이트 확인 ({f'빌드 {build}' if build else '개발 버전'})",lambda:self.check_update(True)); action.setEnabled(can_update())
  self.scroll=QScrollArea(); self.scroll.setWidgetResizable(True)
  self.scroll.verticalScrollBar().rangeChanged.connect(lambda _,maximum:self.scroll.verticalScrollBar().setValue(maximum))
  self.input=QLineEdit(); self.input.setPlaceholderText("메시지 보내기"); self.input.returnPressed.connect(self._send)
  self.send_button=self._button("↑",self._send_or_stop); self.send_button.setObjectName("Send")
  composer=QFrame(); composer.setObjectName("Composer"); line=QHBoxLayout(composer); line.setContentsMargins(14,8,8,8)
  line.addWidget(self.input,1); line.addWidget(self.send_button)
  self.status=QLabel(""); self.status.setObjectName("Muted"); self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
  bottom=QWidget(); bottom.setMaximumWidth(780); box=QVBoxLayout(bottom); box.setContentsMargins(0,0,0,0); box.addWidget(composer); box.addWidget(self.status)
  low=QHBoxLayout(); low.addStretch(1); low.addWidget(bottom,100); low.addStretch(1)
  chat_page=QWidget(); root=QVBoxLayout(chat_page); root.setContentsMargins(18,12,18,10); root.addLayout(header); root.addWidget(self.scroll,1); root.addLayout(low)
  self.goal_id=None; self.auto=load_json(AUTO,{})
  central=QWidget(); shell=QHBoxLayout(central); shell.setContentsMargins(0,0,0,0); shell.setSpacing(0)
  shell.addWidget(chat_page,1); shell.addWidget(self._panel()); self.setCentralWidget(central)
  self._load_model(); self._render_history(); self.input.setFocus()
  self.tray=None; self.quitting=False
  if QSystemTrayIcon.isSystemTrayAvailable():  # 창을 닫아도 남아서 예약을 알린다
   self.tray=QSystemTrayIcon(make_icon(),self); tray_menu=QMenu(self)
   tray_menu.addAction("열기",self._show); tray_menu.addAction("종료",self._quit); self.tray.setContextMenu(tray_menu)
   self.tray.activated.connect(lambda reason:reason==QSystemTrayIcon.ActivationReason.Trigger and self._show())
   self.tray.messageClicked.connect(self._show); self.tray.show()
  self._refresh_panel()
  self.clock=QTimer(self); self.clock.timeout.connect(self._check_reminders); self.clock.start(15000); QTimer.singleShot(1000,self._check_reminders)
  if self.selected_model: QTimer.singleShot(0,self._start_engine)  # 지난 모델은 알아서 켠다
  else: self.status.setText("먼저 오른쪽 위 '모델 선택'에서 모델을 받아 주세요.")
 def _panel(self):
  """오른쪽: 에이전트가 맡은 일과 다음에 할 일이 항상 보인다."""
  panel=QFrame(); panel.setObjectName("Sidebar"); panel.setFixedWidth(280)
  box=QVBoxLayout(panel); box.setContentsMargins(14,16,14,14); box.setSpacing(8)
  def head(text): label=QLabel(text); label.setObjectName("Brand"); box.addWidget(label)
  head("맡은 목표")
  self.goal_list=QListWidget(); self.goal_list.setWordWrap(True); box.addWidget(self.goal_list,1)
  row=QHBoxLayout(); box.addLayout(row)
  add=self._button("맡기기",self._add_goal); add.setObjectName("Primary"); row.addWidget(add)
  row.addWidget(self._button("지금 진행",self._run_goal)); row.addWidget(self._button("완료",self._finish_goal))
  self.auto_check=QCheckBox("알아서 진행 (3시간마다, 아침 브리핑)"); self.auto_check.setChecked(self.auto.get("on",True))
  self.auto_check.toggled.connect(lambda on:self._save_auto(on=on)); box.addWidget(self.auto_check)
  head("다음 예약"); self.next_label=QLabel(); box.addWidget(self.next_label)
  head("최근에 한 일"); self.recent_label=QLabel(); box.addWidget(self.recent_label)
  for label in (self.next_label,self.recent_label): label.setObjectName("Muted"); label.setWordWrap(True); label.setTextFormat(Qt.TextFormat.PlainText)
  return panel
 def _save_auto(self,**values): self.auto.update(values); save_json(AUTO,self.auto)
 def _refresh_panel(self):
  self.goal_list.clear()
  for goal in list_goals():
   if goal["status"]!="active": continue
   item=QListWidgetItem(goal["title"]+(("\n↳ "+goal["progress"][:60]) if goal["progress"] else "\n↳ 아직 시작 전"))
   item.setData(Qt.ItemDataRole.UserRole,goal["id"]); self.goal_list.addItem(item)
  waiting=[text for _,text,done in saved_items("reminders") if not done]
  self.next_label.setText("\n".join(sorted(waiting)[:3]) or "없음 · \"내일 9시에 …\" 라고 말해 보세요")
  done=[t for t in list_tasks(10) if t["status"]=="completed"][:3]
  self.recent_label.setText("\n".join("✓ "+" ".join(t["result"].split())[:34] for t in done) or "아직 없어요")
 def _add_goal(self):
  title,ok=QInputDialog.getText(self,"목표 맡기기","에이전트에게 맡길 목표를 적어 주세요.")
  if ok and title.strip(): add_goal(title.strip()[:300]); self._refresh_panel(); self._check_reminders()
 def _selected_goal(self):
  item=self.goal_list.currentItem() or self.goal_list.item(0)
  return get_goal(item.data(Qt.ItemDataRole.UserRole)) if item else None
 def _run_goal(self):
  goal=self._selected_goal()
  if not goal or self.pending or (self.worker and self.worker.isRunning()): return
  if not self.engine_ready: self.status.setText("모델이 켜진 뒤에 진행할 수 있어요."); return
  self._work_on(goal)
 def _work_on(self,goal):
  mark_goal_run(goal["id"]); self.goal_id=goal["id"]; self.scheduled=True
  self._add_agent("🎯 목표를 이어서 할게요: "+goal["title"])
  self._run("[자동] 맡은 목표의 다음 한 단계를 직접 진행하고, 한 일과 다음 할 일을 짧게 알려줘. 목표: "+goal["title"]+"\n지난 진행: "+(goal["progress"] or "없음"))
 def _finish_goal(self):
  goal=self._selected_goal()
  if goal: finish_goal(goal["id"]); self._refresh_panel()
 def _autonomy(self):
  """시키지 않아도 하는 일: 하루 첫 브리핑, 맡은 목표 진행."""
  if not self.engine_ready or not self.auto_check.isChecked() or self.input.text(): return
  today=date.today().isoformat()
  if self.auto.get("briefed")!=today:
   self._save_auto(briefed=today)
   if list_goals() or saved_items("todos") or saved_items("reminders"):
    self.scheduled=True; self._run("[자동] 할 일, 예약, 목표를 확인해서 오늘 브리핑을 짧게 해줘."); return
  goal=next_goal()
  if goal: self._work_on(goal)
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
  self._quit()
 def _button(self,text,action):
  button=QPushButton(text); button.clicked.connect(lambda _=False:action()); return button
 def _reset_view(self):
  page=QWidget(); outer=QHBoxLayout(page); column=QWidget(); column.setMaximumWidth(760)
  self.column=QVBoxLayout(column); self.column.setSpacing(14); outer.addStretch(1); outer.addWidget(column,100); outer.addStretch(1)
  self.welcome=None; self.scroll.setWidget(page)
 def _show(self): self.showNormal(); self.raise_(); self.activateWindow()
 def _quit(self): self.quitting=True; self.close(); QApplication.quit()
 def _check_reminders(self):
  """예약 시각이 지나면 모델이 준비된 경우에만 실행 대상으로 가져온다."""
  if self.pending or (self.worker and self.worker.isRunning()): return
  due=due_reminders()
  if not due: self._autonomy(); return
  if not self.engine_ready:
   for item in due:
    if item["id"] not in self.notified_reminders:
     self.notified_reminders.add(item["id"])
     self._notify("예약한 일이 대기 중이에요. 모델을 켜면 실행합니다: "+item["content"])
   return
  content=take_due()
  if not content: return
  self.notified_reminders.discard(due[0]["id"])
  self._add_agent("⏰ 예약 작업을 시작합니다: "+content); QApplication.alert(self)
  self.scheduled=True
  self._run("[예약된 일] "+content)
 def _notify(self,text):
  if self.tray: self.tray.showMessage("Local AI Studio Agent",text[:200],make_icon(),15000)
  else: self.status.setText(text[:200])
 def _render_history(self):
  self._reset_view(); self.column.addStretch(1)
  if not self.history: self._add_agent("안녕하세요! 할 일이나 기억할 것, 파일 작업을 편하게 말해 주세요.")
  for turn in self.history:
   if not turn[0]["content"].startswith(("[예약된 일]","[자동]",'{"type": "reminder"')): self._add_user(turn[0]["content"])
   self._add_agent(json.loads(turn[-1]["content"])["content"])
 def _append(self,widget): self.column.addWidget(widget)
 def _bubble(self,name,widget,right=False):
  row=QWidget(); line=QHBoxLayout(row); line.setContentsMargins(0,0,0,0)
  bubble=QFrame(); bubble.setObjectName(name); box=QVBoxLayout(bubble); box.setContentsMargins(16,10,16,10); box.addWidget(widget)
  if right: line.addStretch(1); line.addWidget(bubble)
  else: line.addWidget(bubble); line.addStretch(1)
  self._append(row); return row
 def _label(self,text,markdown):
  label=QLabel(text); label.setTextFormat(Qt.TextFormat.MarkdownText if markdown else Qt.TextFormat.PlainText); label.setWordWrap(True)
  label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
  label.setMinimumWidth(min(480,max(label.fontMetrics().horizontalAdvance(l) for l in (text.split("\n") or [""]))+24)); label.setMaximumWidth(540)
  return label
 def _add_user(self,text): self._bubble("BubbleUser",self._label(text,False),True)
 def _add_agent(self,text): return self._bubble("BubbleAgent",self._label(text,True))
 def _clear_chat(self):
  if self.worker and self.worker.isRunning(): return
  if QMessageBox.question(self,"대화 지우기","대화를 지울까요? 할 일과 기억은 남아요.")!=QMessageBox.StandardButton.Yes: return
  self.history=[]; save_json(HISTORY,self.history); self._render_history()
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
  else:
   if self.interrupted_tasks:
    self.status.setText(f"중단된 작업 {len(self.interrupted_tasks)}개가 저장되어 있어요. 중복 실행을 막기 위해 자동 재실행하지 않았습니다.")
   else: QTimer.singleShot(0,self._check_reminders)
 def _engine_stopped(self):
  self.engine_ready=False; self.status.setText("모델이 꺼져 있어요.")
 def _show_error(self,message):
  self.engine_ready=False; self.status.setText("모델을 켜지 못했어요."); self.pending=None
  QMessageBox.critical(self,"Local AI Studio Agent",message)
 def _busy(self,busy): self.send_button.setText("■" if busy else "↑")
 def _send_or_stop(self):
  if self.worker and self.worker.isRunning(): self.worker.stop()
  else: self._send()
 def _send(self):
  text=self.input.text().strip()
  if not text or self.pending or (self.worker and self.worker.isRunning()): return
  if not self.selected_model: self._pick_model()
  if not self.selected_model: return
  self.input.clear(); self._add_user(text)
  if self.engine_ready: self._run(text); return
  self.pending=text; self.status.setText("모델이 켜지면 바로 시작할게요…")
  if not (self.engine.process and self.engine.process.poll() is None): self._start_engine()
 def _run(self,text,task_id=None):
  if task_id is None: task_id=create_task(text,self.history)
  self.active_task_id=task_id; self.state_label.setText("· 일하는 중")
  self._show_typing(); self._busy(True)
  self.worker=AgentWorker(text,self.history)
  self.worker.turn.connect(self._turn); self.worker.answer.connect(self._answer)
  self.worker.failed.connect(self._agent_error); self.worker.approval_requested.connect(self._approve)
  self.worker.finished.connect(self._finished); self.worker.start()
 def _show_typing(self): self._hide_typing(); self.typing=self._add_agent("입력 중…")
 def _hide_typing(self):
  if self.typing: self.typing.hide(); self.typing.deleteLater(); self.typing=None
 def _turn(self,turn):
  self.history=(self.history+[turn])[-50:]; save_json(HISTORY,self.history)
 def _answer(self,text):
  self._hide_typing(); self._add_agent(text)
  if self.active_task_id is not None:
   finish_task(self.active_task_id,text); self.active_task_id=None
  if self.goal_id is not None: note_goal(self.goal_id,text)
  if self.scheduled: self._notify(text)
 def _agent_error(self,message):
  self._hide_typing(); self._add_agent("문제가 생겼어요: "+message)
  if self.active_task_id is not None:
   fail_task(self.active_task_id,message); self.active_task_id=None
 def _finished(self):
  self._busy(False); self._hide_typing(); self.scheduled=False; self.goal_id=None; self.state_label.setText(""); self._refresh_panel()
  QTimer.singleShot(300,self._check_reminders)
 def _approve(self,request):
  """승인은 대화 안의 카드로 묻는다."""
  QApplication.alert(self); self._hide_typing(); self.state_label.setText("· 허락을 기다리는 중")
  if self.scheduled: self._notify("예약한 일을 하려면 허락이 필요해요.")
  card=QWidget(); box=QVBoxLayout(card); box.setContentsMargins(0,0,0,0)
  box.addWidget(self._label("이 작업을 해도 될까요?\n\n"+request.description,False))
  row=QHBoxLayout(); box.addLayout(row)
  def decide(ok):
   if request.event.is_set(): return
   request.decide(ok)
   for button in (allow,deny): button.hide()
   box.addWidget(QLabel("✓ 허용함" if ok else "✕ 거절함")); self._show_typing()
  allow=self._button("허용",lambda:decide(True)); allow.setObjectName("Primary"); deny=self._button("거절",lambda:decide(False))
  row.addWidget(allow); row.addWidget(deny); row.addStretch(1)
  self._bubble("BubbleAgent",card)
 def _stop_agent(self):
  if self.worker and self.worker.isRunning(): self.worker.stop()
 def closeEvent(self,event):
  if self.tray and not self.quitting: event.ignore(); self.hide(); return
  if self.download and self.download.isRunning(): self.download.requestInterruption(); self.download.wait(3000)
  if self.worker and self.worker.isRunning(): self.worker.stop(); self.worker.wait(1500)
  self.engine.stop(); event.accept()

def main():
 if sys.platform=="win32":  # 창을 만들기 전에 앱 ID 를 정해야 작업 표시줄이 이 앱의 아이콘을 쓴다
  import ctypes; ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ukbgotdyhoibtuito.LocalAIStudioAgent")
 app=QApplication(sys.argv); app.setApplicationName("Local AI Studio Agent")
 dark=app.styleHints().colorScheme()!=Qt.ColorScheme.Light; app.setStyleSheet(stylesheet(dark))
 app.setWindowIcon(make_icon())
 prepare_storage(); lock=QLockFile(str(DATA/"app.lock"))
 if not lock.tryLock(100):
  QMessageBox.information(None,"Local AI Studio Agent","이미 실행 중이에요. 작업 표시줄 오른쪽 아이콘에서 열어 주세요."); return 0
 window=MainWindow(); window.setWindowIcon(make_icon()); window.show()
 if window.tray: app.setQuitOnLastWindowClosed(False)
 if can_update(): QTimer.singleShot(2000,window.check_update)
 return app.exec()
if __name__=="__main__": raise SystemExit(main())
