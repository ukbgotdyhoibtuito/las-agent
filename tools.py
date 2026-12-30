from __future__ import annotations
import datetime, os, sqlite3
import task_store
import web
from pathlib import Path, PureWindowsPath
from engine import DATA, WORKSPACE

MAX_BYTES=512*1024
EXTENSIONS={".txt",".md",".rst",".py",".js",".ts",".tsx",".jsx",".html",".css",".json",".yaml",".yml",".toml",".ini",".cfg",".csv",".xml",".sql",".bat",".cmd",".ps1",".sh",".log"}
TOOL_SPECS=[
 {"name":"workspace","description":"작업 폴더 UTF-8 텍스트 파일 목록/읽기/쓰기. action=list, read 또는 write. 인수: action, path(read·write일 때), content(write일 때)."},
 {"name":"memory","description":"기억 저장/조회. action=save 또는 search. 인수: action, content(save일 때), query(search일 때)."},
 {"name":"todo","description":"할 일 조회/추가/완료. action=list, add 또는 complete. 인수: action, title(add일 때), task_id(complete일 때)."},
 {"name":"time","description":"지금 날짜와 시각 확인. 인수 없음."},
 {"name":"reminder","description":"정한 시각에 스스로 할 일 예약. 그 시각이 되면 content 를 네가 직접 수행해 결과를 알린다. action=add, list 또는 cancel. 인수: action, when('YYYY-MM-DD HH:MM', add일 때), content(add일 때), repeat('daily' 면 매일), reminder_id(cancel일 때). 날짜를 모르면 먼저 time 도구를 쓴다."},
 {"name":"goal","description":"네가 알아서 계속 진행할 장기 목표. action=add, list 또는 complete. 인수: action, title(add일 때), goal_id(complete일 때)."},
 {"name":"web","description":"인터넷 검색과 페이지 읽기. action=search 또는 open. 인수: action, query(search일 때), url(open일 때)."},
]
TOOL_NAMES={t["name"] for t in TOOL_SPECS}
def _db():
 DATA.mkdir(parents=True,exist_ok=True); db=sqlite3.connect(DATA/"agent.sqlite3",timeout=10)
 db.execute("CREATE TABLE IF NOT EXISTS memories(id INTEGER PRIMARY KEY,content TEXT NOT NULL,created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
 db.execute("CREATE TABLE IF NOT EXISTS todos(id INTEGER PRIMARY KEY,title TEXT NOT NULL,done INTEGER DEFAULT 0,created_at TEXT DEFAULT CURRENT_TIMESTAMP,completed_at TEXT)")
 db.execute("CREATE TABLE IF NOT EXISTS reminders(id INTEGER PRIMARY KEY,content TEXT NOT NULL,due TEXT NOT NULL,done INTEGER DEFAULT 0)")
 if "repeat" not in [c[1] for c in db.execute("PRAGMA table_info(reminders)")]:
  db.execute("ALTER TABLE reminders ADD COLUMN repeat TEXT NOT NULL DEFAULT ''")
 db.commit(); return db
def _safe_path(raw):
 WORKSPACE.mkdir(parents=True,exist_ok=True); value=str(raw or "").strip(); win=PureWindowsPath(value); rel=Path(value)
 if not value or rel.is_absolute() or win.is_absolute() or win.drive or any(p in ("..","") for p in rel.parts):
  raise ValueError("작업 폴더 안의 상대 경로만 사용할 수 있습니다.")
 root=WORKSPACE.resolve(); cur=root
 for part in rel.parts:
  cur=cur/part
  if cur.is_symlink(): raise ValueError("심볼릭 링크 경로는 허용되지 않습니다.")
 target=(root/rel).resolve()
 if target!=root and root not in target.parents: raise ValueError("작업 폴더 밖 경로는 사용할 수 없습니다.")
 if target.suffix.lower() not in EXTENSIONS: raise ValueError("지원되는 텍스트 파일 확장자만 사용할 수 있습니다.")
 return target
def execute_tool(name,args):
 if name=="time": return {"now":datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M (%A) %z")}
 if name not in TOOL_NAMES or not isinstance(args,dict): raise ValueError("알 수 없는 도구 또는 잘못된 인수입니다.")
 action=str(args.get("action",""))
 if name=="goal":
  if action=="add": return {"added":True,"id":task_store.add_goal(str(args.get("title","")))}
  if action=="list": return {"items":[{"id":g["id"],"title":g["title"],"status":g["status"],"progress":g["progress"]} for g in task_store.list_goals()]}
  if action=="complete": task_store.finish_goal(int(args.get("goal_id"))); return {"completed":True}
  raise ValueError("goal action은 add, list 또는 complete입니다.")
 if name=="web":
  if action=="search": return web.search(str(args.get("query","")).strip())
  if action=="open": return web.read(str(args.get("url","")).strip())
  raise ValueError("web action은 search 또는 open입니다.")
 if name=="workspace" and action=="list":
  WORKSPACE.mkdir(parents=True,exist_ok=True)
  files=sorted(p.relative_to(WORKSPACE).as_posix() for p in WORKSPACE.rglob("*") if p.is_file())
  return {"files":files[:200],"total":len(files)}
 if name=="workspace":
  path=_safe_path(args.get("path",""))
  if action=="read":
   if not path.is_file(): raise ValueError("읽을 파일이 없습니다.")
   if path.stat().st_size>MAX_BYTES: raise ValueError("512KB 이하 파일만 읽을 수 있습니다.")
   return {"path":path.relative_to(WORKSPACE.resolve()).as_posix(),"content":path.read_text(encoding="utf-8")}
  if action=="write":
   content=args.get("content")
   if not isinstance(content,str) or len(content.encode("utf-8"))>MAX_BYTES: raise ValueError("파일 내용은 UTF-8 기준 512KB 이하여야 합니다.")
   if path.exists() and not path.is_file(): raise ValueError("파일이 아닌 경로에는 쓸 수 없습니다.")
   path.parent.mkdir(parents=True,exist_ok=True); temp=path.with_name(path.name+".agent-tmp")
   temp.write_text(content,encoding="utf-8",newline="\n"); os.replace(temp,path)
   return {"written":path.relative_to(WORKSPACE.resolve()).as_posix(),"bytes":path.stat().st_size}
  raise ValueError("workspace action은 list, read 또는 write입니다.")
 db=_db()
 try:
  if name=="reminder":
   if action=="add":
    content=str(args.get("content","")).strip()
    try: due=datetime.datetime.strptime(str(args.get("when","")).strip(),"%Y-%m-%d %H:%M")
    except ValueError: raise ValueError("when 은 'YYYY-MM-DD HH:MM' 형식이어야 합니다.")
    if not content or len(content)>300: raise ValueError("예약 내용은 1~300자여야 합니다.")
    if due<=datetime.datetime.now(): raise ValueError("지난 시각입니다. time 도구로 지금 시각을 확인하세요.")
    repeat="daily" if args.get("repeat")=="daily" else ""
    cur=db.execute("INSERT INTO reminders(content,due,repeat) VALUES(?,?,?)",(content,due.strftime("%Y-%m-%d %H:%M"),repeat)); db.commit()
    return {"added":True,"id":cur.lastrowid,"when":due.strftime("%Y-%m-%d %H:%M")}
   if action=="list":
    rows=db.execute("SELECT id,content,due FROM reminders WHERE done=0 ORDER BY due").fetchall()
    return {"items":[{"id":r[0],"content":r[1],"when":r[2]} for r in rows]}
   if action=="cancel":
    cur=db.execute("DELETE FROM reminders WHERE id=? AND done=0",(int(args.get("reminder_id")),)); db.commit()
    if not cur.rowcount: raise ValueError("남은 예약에서 찾지 못했습니다.")
    return {"cancelled_reminder":True}
   raise ValueError("reminder action은 add, list 또는 cancel입니다.")
  if name=="memory":
   if action=="save":
    value=str(args.get("content","")).strip()
    if not value or len(value)>4000: raise ValueError("기억 내용은 1~4000자여야 합니다.")
    cur=db.execute("INSERT INTO memories(content) VALUES(?)",(value,)); db.commit(); return {"saved":True,"id":cur.lastrowid}
   if action=="search":
    q=str(args.get("query","")).strip()
    rows=db.execute("SELECT id,content,created_at FROM memories WHERE content LIKE ? ORDER BY id DESC LIMIT 30",(f"%{q}%",)).fetchall() if q else db.execute("SELECT id,content,created_at FROM memories ORDER BY id DESC LIMIT 30").fetchall()
    return {"items":[{"id":r[0],"content":r[1],"created_at":r[2]} for r in rows]}
   raise ValueError("memory action은 save 또는 search입니다.")
  if action=="list":
   rows=db.execute("SELECT id,title,done,created_at FROM todos ORDER BY done,id DESC LIMIT 100").fetchall()
   return {"items":[{"id":r[0],"title":r[1],"done":bool(r[2]),"created_at":r[3]} for r in rows]}
  if action=="add":
   title=str(args.get("title","")).strip()
   if not title or len(title)>300: raise ValueError("할 일 제목은 1~300자여야 합니다.")
   cur=db.execute("INSERT INTO todos(title) VALUES(?)",(title,)); db.commit(); return {"added":True,"id":cur.lastrowid,"title":title}
  if action=="complete":
   task_id=int(args.get("task_id")); cur=db.execute("UPDATE todos SET done=1,completed_at=CURRENT_TIMESTAMP WHERE id=? AND done=0",(task_id,)); db.commit()
   if not cur.rowcount: raise ValueError("미완료 할 일을 찾지 못했습니다.")
   return {"completed":True,"id":task_id}
  raise ValueError("todo action은 list, add 또는 complete입니다.")
 finally: db.close()
def requires_approval(name,args):
 action=str(args.get("action",""))
 return name=="web" or (name=="goal" and action in {"add","complete"}) or (name=="workspace" and action=="write") or (name=="memory" and action=="save") or (name=="todo" and action in {"add","complete"}) or (name=="reminder" and action in {"add","cancel"})
def approval_description(name,args):
 action=str(args.get("action",""))
 if name=="workspace": return f"작업 폴더 파일 쓰기\n대상: {args.get('path','')}\n내용:\n{str(args.get('content',''))}"
 if name=="memory": return f"기억 저장\n내용:\n{args.get('content','')}"
 if name=="goal": return f"목표 맡기\n{args.get('title','')}" if action=="add" else f"목표 완료\nID: {args.get('goal_id','')}"
 if name=="web": return f"웹 검색\n{args.get('query','')}" if action=="search" else f"웹 페이지 열기\n{args.get('url','')}"
 if name=="reminder": return f"예약 추가{' (매일)' if args.get('repeat')=='daily' else ''}\n{args.get('when','')} · {args.get('content','')}" if action=="add" else f"예약 취소\nID: {args.get('reminder_id','')}"
 if action=="add": return f"할 일 추가\n제목: {args.get('title','')}"
 return f"할 일 완료 처리\nID: {args.get('task_id','')}"

def saved_items(table):
 column={"memories":"content","todos":"title","reminders":"due||' · '||content"}[table]; extra="0" if table=="memories" else "done"
 db=_db()
 try: return db.execute(f"SELECT id,{column},{extra} FROM {table} ORDER BY id DESC").fetchall()
 finally: db.close()
def delete_item(table,item_id):
 assert table in ("memories","todos","reminders"); db=_db()
 try: db.execute(f"DELETE FROM {table} WHERE id=?",(item_id,)); db.commit()
 finally: db.close()
def due_reminders():
 """실행 시각이 지난 예약을 조회만 한다. 모델이 준비되지 않았으면 소비하지 않는다."""
 db=_db()
 try:
  now=datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
  rows=db.execute("SELECT id,content,due,repeat FROM reminders WHERE done=0 AND due<=? ORDER BY due,id",(now,)).fetchall()
  return [{"id":r[0],"content":r[1],"when":r[2],"repeat":r[3]} for r in rows]
 finally: db.close()

def take_due():
 """시각이 된 예약 하나를 꺼낸다. 매일 반복은 다음 날로 넘긴다."""
 db=_db()
 try:
  now=datetime.datetime.now()
  row=db.execute("SELECT id,content,due,repeat FROM reminders WHERE done=0 AND due<=? ORDER BY due LIMIT 1",(now.strftime("%Y-%m-%d %H:%M"),)).fetchone()
  if not row: return None
  if row[3]=="daily":
   due=datetime.datetime.strptime(row[2],"%Y-%m-%d %H:%M")
   while due<=now: due+=datetime.timedelta(days=1)
   db.execute("UPDATE reminders SET due=? WHERE id=?",(due.strftime("%Y-%m-%d %H:%M"),row[0]))
  else: db.execute("UPDATE reminders SET done=1 WHERE id=?",(row[0],))
  db.commit(); return row[1]
 finally: db.close()
