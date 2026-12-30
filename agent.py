from __future__ import annotations
import http.client, json, re, socket, threading, urllib.parse
from PySide6.QtCore import QThread, Signal
from engine import API_BASE
from tools import TOOL_NAMES, TOOL_SPECS, approval_description, execute_tool, requires_approval

MAX_STEPS=8
MAX_TOOL_CALLS=12
BUDGET=8000  # 8192 토큰 컨텍스트에서 답변 몫(2048)을 뺀 대략의 글자 수
RESULT_LIMIT=3000
def friendly(name,args):
 action=str(args.get("action","")) if isinstance(args,dict) else ""
 return {("workspace","list"):"작업 폴더 살펴보기",("workspace","read"):"파일 읽기",("workspace","write"):"파일 저장",
  ("memory","save"):"기억해 두기",("memory","search"):"기억 찾아보기",("todo","list"):"할 일 확인",("todo","add"):"할 일 추가",
  ("todo","complete"):"할 일 완료 처리",("reminder","add"):"예약 등록",("reminder","list"):"예약 확인",
  ("reminder","cancel"):"예약 취소",("web","search"):"웹 검색",("web","open"):"웹 페이지 읽기"}.get((name,action),"시각 확인" if name=="time" else name)
def detail(args):
 if not isinstance(args,dict): return ""
 return " · ".join(str(args[k]) for k in ("path","title","content","query","url","when","repeat","reminder_id") if args.get(k))[:180]
def system_prompt():
 lines="\n".join(f'- {t["name"]}: {t["description"]}' for t in TOOL_SPECS)
 return ('도구를 쓰려면 JSON 객체 하나만 출력하세요.\n'
  '{"type":"tool","tool":"도구 이름","arguments":{...}}\n'
  '답변할 때는 아래 형식으로 출력하세요.\n'
  '{"type":"answer","content":"답변"}\n\n'
  '도구 목록:\n'+lines)
def parse_reply(content):
 """(도구 호출, 답변 글). 모든 모델에 같은 방식: 도구 JSON 을 찾고, 없으면 글이 답변이다."""
 text=re.sub(r"<think>.*?</think>","",content,flags=re.S).strip(); decoder=json.JSONDecoder(strict=False)
 for match in re.finditer(r"\{",text):
  try: value,_=decoder.raw_decode(text[match.start():])
  except ValueError: continue
  if not isinstance(value,dict): continue
  if value.get("type")=="tool": return value,""
  if value.get("type")=="answer" and isinstance(value.get("content"),str): return None,value["content"]
 return None,text
def fit(system,turns,current):
 """예산을 넘으면 오래된 대화부터 빼고, 그래도 넘으면 이번 턴의 옛 도구 결과를 줄인다."""
 size=lambda items:sum(len(m["content"]) for m in items)
 current=[dict(m) for m in current]
 for message in current[1:-1]:
  if len(system)+size(current)<=BUDGET: break
  if message["role"]=="user" and len(message["content"])>300: message["content"]=message["content"][:300]+"…(생략)"
 kept=[]; used=len(system)+size(current)
 for turn in reversed(turns):
  used+=size(turn)
  if used>BUDGET: break
  kept=turn+kept
 return [{"role":"system","content":system}]+kept+current
class ApprovalRequest:
 def __init__(self,description): self.description=description; self.event=threading.Event(); self.approved=False
 def decide(self,approved): self.approved=bool(approved); self.event.set()
class AgentWorker(QThread):
 timeline=Signal(dict); approval_requested=Signal(object); answer=Signal(str); failed=Signal(str); turn=Signal(list)
 def __init__(self,user_text,history):
  super().__init__(); self.user_text=user_text; self.turns=list(history); self.cancel_event=threading.Event()
 def stop(self): self.cancel_event.set()
 def _completion(self,messages):
  parsed=urllib.parse.urlsplit(API_BASE); conn=http.client.HTTPConnection(parsed.hostname,parsed.port,timeout=240)
  outcome={}; finished=threading.Event()
  def request():
   try:
    payload={"model":"local-agent","messages":messages,"temperature":0.2,"stream":False}
    conn.request("POST","/v1/chat/completions",body=json.dumps(payload).encode("utf-8"),headers={"Content-Type":"application/json"})
    response=conn.getresponse(); outcome["status"]=response.status; outcome["body"]=response.read()
   except Exception as exc: outcome["error"]=exc
   finally: finished.set()
  threading.Thread(target=request,daemon=True).start()
  while not finished.wait(.1):
   if self.cancel_event.is_set():
    if conn.sock:
     try: conn.sock.shutdown(socket.SHUT_RDWR)
     except OSError: pass
    conn.close(); return ""
  conn.close()
  if "error" in outcome: raise outcome["error"]
  body=outcome["body"].decode("utf-8","replace")
  if outcome["status"]>=400: raise RuntimeError(f"로컬 모델 오류 ({outcome['status']}): {body[:1000]}")
  data=json.loads(body); choices=data.get("choices") or []
  if not choices: raise RuntimeError("모델이 응답을 반환하지 않았습니다.")
  return str((choices[0].get("message") or {}).get("content") or "")
 def _run_tool(self,name,args):
  try: return execute_tool(name,args)
  except Exception as exc: return {"error":str(exc)}
 def _finish(self,current,text):
  self.timeline.emit({"key":"final","text":"최종 답변 생성","state":"done","kind":"final"})
  current.append({"role":"assistant","content":json.dumps({"type":"answer","content":text},ensure_ascii=False)})
  self.turn.emit(current); self.answer.emit(text)

 def _cancelled(self):
  self.timeline.emit({"key":"task-status","text":"작업이 중지되었습니다.","state":"cancelled"})
 def run(self):
  system=system_prompt(); current=[{"role":"user","content":self.user_text}]
  calls=0; denied=set()
  try:
   for step in range(MAX_STEPS):
    if self.cancel_event.is_set(): self._cancelled(); return
    think_key=f"think{step}"
    self.timeline.emit({"key":think_key,"text":"작업 결과를 확인하는 중" if step else "요청을 살펴보는 중","state":"running","kind":"thinking"})
    raw=self._completion(fit(system,self.turns,current))
    if self.cancel_event.is_set(): self._cancelled(); return
    self.timeline.emit({"key":think_key,"text":"모델 판단 완료","state":"done","kind":"thinking"})
    call,text=parse_reply(raw)
    if not call:
     self._finish(current,text or "모델이 빈 응답을 반환했습니다."); return
    calls+=1
    if calls>MAX_TOOL_CALLS: break
    current.append({"role":"assistant","content":json.dumps(call,ensure_ascii=False)})
    name,args=str(call.get("tool","")),call.get("arguments") or {}
    event={"key":f"tool{calls}","icon":name if name in TOOL_NAMES else "fail","kind":"tool"}
    self.timeline.emit({**event,"text":friendly(name,args),"detail":detail(args),"state":"running"})
    if name not in TOOL_NAMES or not isinstance(args,dict): tool_result={"error":"없는 도구이거나 arguments 가 객체가 아닙니다."}
    elif requires_approval(name,args):
     signature=name+json.dumps(args,sort_keys=True,ensure_ascii=False)
     if signature in denied: tool_result={"cancelled":True,"message":"이미 거부된 동일 작업입니다. 다시 요청하지 마세요."}
     else:
      approval=ApprovalRequest(approval_description(name,args))
      self.timeline.emit({**event,"text":friendly(name,args)+" · 승인 대기","detail":detail(args),"state":"waiting"})
      self.approval_requested.emit(approval)
      while not approval.event.wait(.1):
       if self.cancel_event.is_set(): self._cancelled(); return
      if not approval.approved:
       denied.add(signature); tool_result={"cancelled":True,"message":"사용자가 작업을 거부했습니다. 같은 작업을 다시 요청하지 마세요."}
      else:
       self.timeline.emit({**event,"text":friendly(name,args)+" · 승인됨","detail":detail(args),"state":"running"})
       tool_result=self._run_tool(name,args)
    else: tool_result=self._run_tool(name,args)
    packed=json.dumps(tool_result,ensure_ascii=False)
    state="error" if isinstance(tool_result,dict) and "error" in tool_result else "denied" if isinstance(tool_result,dict) and tool_result.get("cancelled") else "done"
    suffix=" · 오류" if state=="error" else " · 거절됨" if state=="denied" else ""
    self.timeline.emit({**event,"text":friendly(name,args)+suffix,"detail":detail(args),"state":state})
    if len(packed)>RESULT_LIMIT: tool_result=packed[:RESULT_LIMIT]+"…(길어서 잘림)"
    current.append({"role":"user","content":json.dumps({"type":"tool_result","tool":name,"result":tool_result},ensure_ascii=False)})
   self._finish(current,"작업 단계 한도에 도달했습니다. 남은 작업이 있으면 이어서 요청하세요.")
  except Exception as exc:
   if not self.cancel_event.is_set():
    self.timeline.emit({"key":"error","text":"작업 중 오류","detail":str(exc)[:500],"state":"error"})
    self.failed.emit(str(exc))
   else: self._cancelled()
