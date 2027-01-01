"""Question cards for phone-started Codex and OpenCode turns."""
import json
import re
import secrets
import threading
import time

from link_error import Problem


class OpenCodeQuestion:
    """Map phone indices to the exact labels of one pending OpenCode request."""
    def __init__(self, request, gate):
        self.request = request
        self.tid = request["sessionID"]
        self.gate = gate
        self.key = secrets.token_urlsafe(24)
        self.end = time.monotonic()+600
        if not re.fullmatch(r"que_[A-Za-z0-9_-]{1,128}", request["id"]):
            raise ValueError()
        self.route = "/question/"+request["id"]
        questions = request["questions"]
        if not isinstance(questions,list) or not 1<=len(questions)<=10:
            raise ValueError()
        self.rows = []
        for q in questions:
            if not isinstance(q,dict) or not isinstance(q.get("options"),list) or len(q["options"])>20:
                raise ValueError()
            labels = [o["label"] for o in q["options"]]
            details = [o.get("description","") for o in q["options"]]
            if (not all(isinstance(s,str) and s.strip() for s in [q["question"],*labels])
                    or len(set(labels))!=len(labels) or not all(isinstance(s,str) for s in details)):
                raise ValueError()
            self.rows.append(dict(title=q["question"],options=labels,descriptions=details,
                                  custom=q.get("custom",True) is True,multiple=q.get("multiple") is True))
        if len(json.dumps(self.rows,ensure_ascii=False).encode())>32000:
            raise ValueError()

    def valid(self):
        return not self.gate.cancelled and time.monotonic()<self.end

    def public(self):
        return dict(id=self.key, threadId=self.tid, questions=self.rows)

    def decode(self, answers):
        if not isinstance(answers,list) or len(answers)!=len(self.rows):
            raise Problem(400,"请逐题回答或跳过")
        result = []
        for row, answer in zip(self.rows, answers):
            values = []
            result.append(values)
            if answer is None:
                continue
            choices = answer if row["multiple"] and isinstance(answer,list) else [answer]
            if not 1<=len(choices)<=len(row["options"])+1:
                raise Problem(400,"选项无效")
            custom = row["custom"]
            for choice in choices:
                if type(choice) is int and 0<=choice<len(row["options"]):
                    label = row["options"][choice]
                elif custom and isinstance(choice,str) and 0<len(choice.strip())<=2000 and "\0" not in choice:
                    label = choice.strip()
                    custom = False
                else:
                    raise Problem(400,"选项无效或回复超过 2000 字")
                if label in values:
                    raise Problem(400,"请勿重复选择相同答案")
                values.append(label)
        return result


def replies(item):
    if item.get("type") != "userMessage":
        return []
    start, end = "<send_user_message_question_reply>", "</send_user_message_question_reply>"
    for part in item.get("content") or []:
        text = part.get("text","") if isinstance(part,dict) else ""
        if not isinstance(text,str) or not text.strip().startswith(start) or not text.strip().endswith(end):
            continue
        try:
            rows = json.loads(text.strip()[len(start):-len(end)])
            return [(r["question"],r["answer"]) for r in rows
                    if isinstance(r["question"],str) and isinstance(r["answer"],str)]
        except (ValueError,KeyError,TypeError):
            continue
    return []


class Question:
    def __init__(self, tid, turn, gate, item, questions, rpc=None):
        self.tid, self.turn, self.gate = tid, turn, gate
        self.item, self.rpc = item, rpc
        self.key = secrets.token_urlsafe(24)
        self.end = time.monotonic()+600
        self.sent = False
        self.done = threading.Event()
        self.accepted = False
        self.rows = []
        self.ids = []
        if not isinstance(item,str) or not item or not isinstance(questions,list) or not 1<=len(questions)<=10:
            raise ValueError()
        for q in questions:
            if not isinstance(q,dict) or q.get("isSecret"):
                raise ValueError()
            title = q.get("title" if rpc is None else "question")
            options = q.get("options") or []
            if not isinstance(title,str) or not title.strip() or not isinstance(options,list) or len(options)>20:
                raise ValueError()
            if rpc is not None:
                qid = q.get("id")
                if not isinstance(qid,str) or not qid or qid in self.ids or not all(isinstance(o,dict) for o in options):
                    raise ValueError()
                self.ids.append(qid)
                options = [o.get("label") for o in options]
            if not all(isinstance(s,str) and s.strip() for s in options) or len(set(options))!=len(options):
                raise ValueError()
            self.rows.append(dict(title=title,options=options,custom=rpc is None or not options or bool(q.get("isOther"))))
        if len(json.dumps(self.rows,ensure_ascii=False).encode())>32000:
            raise ValueError()

    def valid(self):
        return not self.gate.cancelled and time.monotonic()<self.end

    def public(self):
        return dict(id=self.key,threadId=self.tid,questions=self.rows)

    def decode(self, answers):
        if not isinstance(answers,list) or len(answers)!=len(self.rows):
            raise Problem(400,"请逐题回答或跳过")
        values = []
        for q,answer in zip(self.rows,answers):
            if answer is None:
                values.append(None)
            elif type(answer) is int and 0<=answer<len(q["options"]):
                values.append(q["options"][answer])
            elif q["custom"] and isinstance(answer,str) and 0<len(answer.strip())<=2000 and "\0" not in answer:
                values.append(answer.strip())
            else:
                raise Problem(400,"选项无效或回复超过 2000 字")
        return values

    def message(self, values):
        rows=[dict(questionItemId=json.dumps(["request_user_input_async",self.item,i],separators=(",",":")),
                   question=q["title"],answer=value if value is not None else "跳过")
              for i,(q,value) in enumerate(zip(self.rows,values))]
        payload=json.dumps(rows,ensure_ascii=False,separators=(",",":")).replace("<",r"\u003c")
        return "<send_user_message_question_reply>\n"+payload+"\n</send_user_message_question_reply>"

    def send(self, writer, values):
        if self.rpc is not None:
            answers={k:{"answers":[] if v is None else [v]} for k,v in zip(self.ids,values)}
            writer.send(dict(id=self.rpc,result={"answers":answers}))
            self.resolve(True)
        else:
            writer.send(dict(id=self.key,method="turn/steer",params=dict(threadId=self.tid,
                        expectedTurnId=self.turn,input=[dict(type="text",text=self.message(values))])))

    def resolve(self, ok):
        self.accepted = ok
        self.done.set()
