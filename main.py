from __future__ import annotations
import json, os, sys
from pathlib import Path
from PySide6.QtCore import QLockFile, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices,QPixmap
from PySide6.QtWidgets import (QApplication,QDialog,QFileDialog,QFrame,QHBoxLayout,QLabel,QLineEdit,QListWidget,QListWidgetItem,
 QMainWindow,QMenu,QMessageBox,QPushButton,QSystemTrayIcon,QScrollArea,QTabWidget,QVBoxLayout,QWidget,QStackedWidget,QInputDialog)
from agent import AgentWorker
from download import CATALOG,DownloadWorker,target_path
from app_icon import draw as draw_logo,make_icon
from ui import PALETTES,stylesheet
from engine import DATA,MODEL_DIR,WORKSPACE,EngineController,prepare_storage
from tools import delete_item,due_reminders,saved_items,take_due
from task_store import create_task, finish_task, fail_task, recover_tasks, list_tasks, add_goal, list_goals, get_goal, delete_goal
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
  super().__init__(); prepare_storage(); self.setWindowTitle("Local AI Studio Agent"); self.resize(980,760)
  self.engine=EngineController(); self.engine.started.connect(self._engine_started); self.engine.failed.connect(self._show_error)
  self.engine.stopped.connect(self._engine_stopped)
  self.worker=None; self.download=None; self.engine_ready=False; self.selected_model=None; self.pending=None; self.typing=None; self.scheduled=False
  self.notified_reminders=set(); self.active_task_id=None; self.interrupted_tasks=recover_tasks()
  self.history=load_json(HISTORY,[])  # 대화 한 번(턴)마다 메시지 목록 하나
  header=QHBoxLayout(); logo=QLabel(); mark=QPixmap.fromImage(draw_logo(48,PALETTES["light" if QApplication.styleHints().colorScheme()==Qt.ColorScheme.Light else "dark"]["text"])); mark.setDevicePixelRatio(2); logo.setPixmap(mark); header.addWidget(logo); header.addWidget(QLabel("Local AI Studio Agent")); header.addStretch(1)
  self.model_button=self._button("모델 선택",self._pick_model); header.addWidget(self.model_button)
  header.addWidget(self._button("할 일 · 예약 · 기억",lambda:SavedDialog(self).exec()))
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
  self.pages=QStackedWidget(); self.pages.addWidget(chat_page); self.section_lists={}
  self.sidebar=QFrame(); self.sidebar.setObjectName("Sidebar"); self.sidebar.setFixedWidth(190)
  side=QVBoxLayout(self.sidebar); side.setContentsMargins(12,18,12,14); side.setSpacing(7)
  brand=QLabel("✳  Local AI Studio"); brand.setObjectName("Brand"); side.addWidget(brand); side.addSpacing(18)
  for key,label in (("chat","대화"),("goals","목표"),("explore","탐색"),("activity","활동"),("archive","보관함"),("agent","내 에이전트")):
   button=QPushButton(label); button.setObjectName("Nav"); button.setCheckable(True); button.setChecked(key=="chat")
   button.clicked.connect(lambda _=False,k=key:self._show_section(k)); side.addWidget(button)
   if key=="chat": self.nav_chat=button
  side.addStretch(1)
  self.side_status=QLabel("로컬 에이전트"); self.side_status.setObjectName("Muted"); side.addWidget(self.side_status)
  for key,title,subtitle in (
   ("goals","목표","한 번의 요청이 아니라 계속 추적할 결과를 관리합니다."),
   ("explore","탐색","현재 저장된 할 일과 예약에서 이어서 맡길 일을 찾습니다."),
   ("activity","활동","실행 중이거나 완료·중단된 작업 기록입니다."),
   ("archive","보관함","에이전트가 작업 폴더에 만든 파일입니다."),
   ("agent","내 에이전트","모델, 로컬 데이터, 기억을 관리합니다.")
  ):
   self._create_section(key,title,subtitle)
  central=QWidget(); shell=QHBoxLayout(central); shell.setContentsMargins(0,0,0,0); shell.setSpacing(0)
  shell.addWidget(self.sidebar); shell.addWidget(self.pages,1); self.setCentralWidget(central)
  self._load_model(); self._render_history(); self.input.setFocus()
  self.tray=None; self.quitting=False
  if QSystemTrayIcon.isSystemTrayAvailable():  # 창을 닫아도 남아서 예약을 알린다
   self.tray=QSystemTrayIcon(make_icon(),self); tray_menu=QMenu(self)
   tray_menu.addAction("열기",self._show); tray_menu.addAction("종료",self._quit); self.tray.setContextMenu(tray_menu)
   self.tray.activated.connect(lambda reason:reason==QSystemTrayIcon.ActivationReason.Trigger and self._show())
   self.tray.messageClicked.connect(self._show); self.tray.show()
  self.clock=QTimer(self); self.clock.timeout.connect(self._check_reminders); self.clock.start(15000); QTimer.singleShot(1000,self._check_reminders)
  if self.selected_model: QTimer.singleShot(0,self._start_engine)  # 지난 모델은 알아서 켠다
  else: self.status.setText("먼저 오른쪽 위 '모델 선택'에서 모델을 받아 주세요.")
 def _create_section(self,key,title,subtitle):
  page=QWidget(); layout=QVBoxLayout(page); layout.setContentsMargins(28,26,28,24); layout.setSpacing(14)
  heading=QLabel(title); heading.setObjectName("Title"); layout.addWidget(heading)
  description=QLabel(subtitle); description.setObjectName("Muted"); layout.addWidget(description)
  if key=="goals":
   listing=QListWidget(); listing.setObjectName("PanelList"); layout.addWidget(listing,1); self.section_lists[key]=listing
   actions=QHBoxLayout(); add=self._button("새 목표",self._add_goal); add.setObjectName("Primary")
   run=self._button("선택 목표 맡기기",self._run_goal); remove=self._button("삭제",self._delete_goal)
   actions.addWidget(add); actions.addWidget(run); actions.addWidget(remove); actions.addStretch(1); layout.addLayout(actions)
  elif key=="explore":
   listing=QListWidget(); listing.setObjectName("PanelList"); layout.addWidget(listing,1); self.section_lists[key]=listing
   row=QHBoxLayout(); row.addWidget(self._button("할 일 전체 정리 맡기기",lambda:self._submit_text("저장된 미완료 할 일과 예약을 확인하고 우선순위를 정리해줘."))); row.addStretch(1); layout.addLayout(row)
  elif key=="activity":
   listing=QListWidget(); listing.setObjectName("PanelList"); layout.addWidget(listing,1); self.section_lists[key]=listing
   layout.addWidget(self._button("새로고침",lambda:self._refresh_section("activity")))
  elif key=="archive":
   listing=QListWidget(); listing.setObjectName("PanelList"); layout.addWidget(listing,1); self.section_lists[key]=listing
   row=QHBoxLayout(); row.addWidget(self._button("작업 폴더 열기",lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(WORKSPACE))))); row.addStretch(1); layout.addLayout(row)
  elif key=="agent":
   info=QLabel(); info.setObjectName("AgentInfo"); info.setWordWrap(True); layout.addWidget(info); self.agent_info=info
   listing=QListWidget(); listing.setObjectName("PanelList"); layout.addWidget(listing,1); self.section_lists[key]=listing
   layout.addWidget(self._button("기억 새로고침",lambda:self._refresh_section("agent")))
  self.pages.addWidget(page)

 def _show_section(self,key):
  keys=("chat","goals","explore","activity","archive","agent")
  index=keys.index(key)
  self.pages.setCurrentIndex(index)
  for button in self.sidebar.findChildren(QPushButton,"Nav"):
   button.setChecked(button.text()=={"chat":"대화","goals":"목표","explore":"탐색","activity":"활동","archive":"보관함","agent":"내 에이전트"}[key])
  if key!="chat": self._refresh_section(key)

 def _add_goal(self):
  title,ok=QInputDialog.getText(self,"새 목표","달성하고 싶은 결과를 입력하세요.")
  if ok and title.strip():
   details,ok2=QInputDialog.getMultiLineText(self,"목표 설명","완료 조건이나 참고 내용을 적어주세요. (선택)")
   if ok2: add_goal(title.strip(),details.strip()); self._refresh_section("goals")

 def _run_goal(self):
  item=self.section_lists["goals"].currentItem()
  if not item: return
  goal=get_goal(item.data(Qt.ItemDataRole.UserRole))
  if goal: self._show_section("chat"); self._submit_text("이 목표를 장기 작업으로 맡아줘. 먼저 현재 상태를 파악하고, 완료 조건을 구체화한 뒤 실제로 할 수 있는 첫 행동부터 진행해줘. 목표: "+goal["title"]+"\n설명: "+goal["details"])

 def _delete_goal(self):
  item=self.section_lists["goals"].currentItem()
  if item: delete_goal(item.data(Qt.ItemDataRole.UserRole)); self._refresh_section("goals")

 def _submit_text(self,text):
  if self.worker and self.worker.isRunning():
   self.status.setText("현재 모델 요청이 끝난 뒤 새 요청을 보낼 수 있어요."); return
  self.input.setText(text); self._send()

 def _refresh_section(self,key):
  listing=self.section_lists.get(key)
  if not listing: return
  listing.clear()
  if key=="goals":
   for goal in list_goals():
    item=QListWidgetItem(f"{goal['title']}\n{goal['details'] or '설명 없음'} · {goal['status']} · {goal['updated_at']}")
    item.setData(Qt.ItemDataRole.UserRole,goal["id"]); listing.addItem(item)
   if not listing.count(): listing.addItem("아직 등록된 목표가 없습니다. '새 목표'로 원하는 결과를 등록하세요.")
  elif key=="explore":
   todos=saved_items("todos"); reminders=saved_items("reminders")
   pending=[(i,t,d) for i,t,d in todos if not d]
   for item_id,title,done in pending:
    row=QListWidgetItem("할 일  ·  "+title); row.setData(Qt.ItemDataRole.UserRole,("todo",item_id)); listing.addItem(row)
   for item_id,title,done in reminders:
    row=QListWidgetItem("예약  ·  "+title); row.setData(Qt.ItemDataRole.UserRole,("reminder",item_id)); listing.addItem(row)
   if not listing.count(): listing.addItem("지금 바로 이어서 맡길 항목이 없습니다.")
  elif key=="activity":
   for task in list_tasks():
    item=QListWidgetItem(f"{task['status']}  ·  {task['prompt']}\n{task['updated_at']}\n{task['result'] or task['error']}")
    item.setData(Qt.ItemDataRole.UserRole,task["id"]); listing.addItem(item)
   if not listing.count(): listing.addItem("아직 작업 기록이 없습니다.")
  elif key=="archive":
   WORKSPACE.mkdir(parents=True,exist_ok=True)
   for path in sorted(WORKSPACE.rglob("*")):
    if path.is_file(): listing.addItem(f"{path.relative_to(WORKSPACE)}  ·  {path.stat().st_size:,} bytes")
   if not listing.count(): listing.addItem("작업 폴더에 저장된 파일이 없습니다.")
  elif key=="agent":
   model=Path(self.selected_model).name if self.selected_model else "선택되지 않음"
   self.agent_info.setText(f"모델: {model}\n엔진: {'실행 중' if self.engine_ready else '꺼짐'}\n작업 폴더: {WORKSPACE}\n데이터 폴더: {DATA}\n실행 환경: 이 PC에서 앱이 실행 중일 때만 백그라운드 작업 가능")
   for item_id,content,created in saved_items("memories"):
    listing.addItem(f"{content}\n{created}")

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
  if not due: return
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
   if not turn[0]["content"].startswith(("[예약된 일]",'{"type": "reminder"')): self._add_user(turn[0]["content"])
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
  self.active_task_id=task_id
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
  if self.scheduled: self._notify(text)
 def _agent_error(self,message):
  self._hide_typing(); self._add_agent("문제가 생겼어요: "+message)
  if self.active_task_id is not None:
   fail_task(self.active_task_id,message); self.active_task_id=None
 def _finished(self):
  self._busy(False); self._hide_typing(); self.scheduled=False
  QTimer.singleShot(300,self._check_reminders)
 def _approve(self,request):
  """승인은 대화 안의 카드로 묻는다."""
  QApplication.alert(self); self._hide_typing()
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
