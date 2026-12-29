from __future__ import annotations
import http.client, json, socket, threading, urllib.parse
from PySide6.QtCore import QThread, Signal
from engine import API_BASE
from tools import TOOL_SPECS, approval_description, execute_tool, requires_approval

MAX_STEPS=8
MAX_TOOL_CALLS=12
def system_prompt():
 lines="\n".join(f'- {t["name"]}: {t["description"]}' for t in TOOL_SPECS)
 return ('응답은 반드시 JSON 객체 하나로 출력하세요.\n'
  '도구 호출 형식: {"type":"tool","tool":"도구 이름","arguments":{...}}\n'
  '최종 답변 형식: {"type":"answer","content":"답변"}\n'
  '도구 호출 뒤 앱이 실행 결과를 전달합니다. 결과를 확인한 뒤 다음 행동 또는 최종 답변을 결정하세요.\n'
  '등록되지 않은 도구나 action을 만들지 말고 JSON 앞뒤에 설명이나 마크다운을 붙이지 마세요.\n\n'
  '도구 목록:\n'+lines)
def parse_response(raw):
 text=raw.strip()
 if not text.startswith("{"): raise ValueError("모델 응답이 JSON 객체로 시작하지 않습니다.")
 try: value,end=json.JSONDecoder().raw_decode(text)
 except json.JSONDecodeError as exc: raise ValueError(f"모델 JSON 응답 해석 실패: {exc}") from exc
 if text[end:].strip(): raise ValueError("JSON 객체 뒤에 추가 텍스트가 있습니다.")
 if not isinstance(value,dict): raise ValueError("모델 응답은 JSON 객체여야 합니다.")
 if value.get("type")=="tool":
  if not isinstance(value.get("tool"),str) or not isinstance(value.get("arguments"),dict): raise ValueError("도구 호출에는 tool 문자열과 arguments 객체가 필요합니다.")
 elif value.get("type")=="answer":
  if not isinstance(value.get("content"),str): raise ValueError("최종 답변 content는 문자열이어야 합니다.")
 else: raise ValueError('type은 "tool" 또는 "answer"여야 합니다.')
 return value
class ApprovalRequest:
 def __init__(self,description): self.description=description; self.event=threading.Event(); self.approved=False
 def decide(self,approved): self.approved=bool(approved); self.event.set()
class AgentWorker(QThread):
 timeline=Signal(str); approval_requested=Signal(object); answer=Signal(str); failed=Signal(str)
 def __init__(self,user_text,history):
  super().__init__(); self.user_text=user_text; self.history=list(history); self.cancel_event=threading.Event()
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
 def run(self):
  messages=[{"role":"system","content":system_prompt()}]+self.history[-16:]+[{"role":"user","content":self.user_text}]
  calls=0; denied=set()
  try:
   for step in range(MAX_STEPS):
    if self.cancel_event.is_set(): self.timeline.emit("중지됨"); return
    self.timeline.emit(f"모델 판단 · {step+1}/{MAX_STEPS}")
    raw=self._completion(messages)
    if self.cancel_event.is_set(): self.timeline.emit("중지됨"); return
    result=parse_response(raw); messages.append({"role":"assistant","content":raw})
    if result["type"]=="answer":
     self.answer.emit(result["content"]); self.timeline.emit("최종 답변 완료"); return
    calls+=1
    if calls>MAX_TOOL_CALLS: raise RuntimeError("도구 호출 한도에 도달했습니다.")
    name,args=result["tool"],result["arguments"]
    self.timeline.emit(f"도구 요청 · {name} · {json.dumps(args,ensure_ascii=False)[:300]}")
    if name not in {"workspace","memory","todo"}: raise ValueError(f"등록되지 않은 도구: {name}")
    signature=name+json.dumps(args,sort_keys=True,ensure_ascii=False)
    if requires_approval(name,args):
     if signature in denied: tool_result={"cancelled":True,"message":"이미 거부된 동일 작업입니다. 다시 요청하지 마세요."}
     else:
      approval=ApprovalRequest(approval_description(name,args)); self.timeline.emit("사용자 승인 대기"); self.approval_requested.emit(approval)
      while not approval.event.wait(.1):
       if self.cancel_event.is_set(): self.timeline.emit("승인 대기 중 중지됨"); return
      if not approval.approved:
       denied.add(signature); tool_result={"cancelled":True,"message":"사용자가 작업을 거부했습니다. 같은 작업을 다시 요청하지 마세요."}
      else: tool_result=self._run_tool(name,args)
    else: tool_result=self._run_tool(name,args)
    self.timeline.emit(f"도구 결과 확인 · {name} · {json.dumps(tool_result,ensure_ascii=False)[:500]}")
    messages.append({"role":"user","content":json.dumps({"type":"tool_result","tool":name,"result":tool_result},ensure_ascii=False)})
   self.answer.emit("최대 작업 단계에 도달했습니다. 남은 작업이 있으면 이어서 요청하세요.")
  except Exception as exc:
   if self.cancel_event.is_set(): self.timeline.emit("중지됨")
   else: self.failed.emit(str(exc))
