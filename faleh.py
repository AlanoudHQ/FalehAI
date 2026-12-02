"""faleh.py: فالح، مساعد آلي للمزارعين.

    from faleh import Faleh
    m = Faleh()
    m.answer("النخل في مزرعتي PF-014 فيه سوسة، أبي أحد يزورني", received="2026-11-30")
    m.answer("كم مرة أسقي النخيل في الصيف؟")

كل البيانات هنا وهمية لأغراض التدريب، وليست إرشادات زراعية رسمية.
"""

from __future__ import annotations

import concurrent.futures as cf
import datetime as dt
import json
import re
import time
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

import tools as T

TODAY = dt.date(2026, 11, 30)

DISCLOSURE = "أنت تتحدث مع فالح، المساعد الآلي للمزارعين."
ABSTAIN = ("والله ما عندي جواب لسؤالك هذا 🙏\n"
           "تقدر تحجز موعد مع المرشد الزراعي عبر المنصة، وإن شاء الله يفيدك.")
QUEUED = "شكرًا لك. سيقرأ المرشد الزراعي رسالتك ويرد عليك."
UNCLEAR = "ما فهمت عليك 🤔\nممكن توضح سؤالك أكثر؟"
QUESTION_WORDS = {"كم", "متي", "كيف", "وش", "ايش", "اش", "هل", "ليش", "لماذا", "وين", "اين", "ماذا", "ما", "شنو",
                  "ابي", "ابغي", "ودي", "اقدر", "ممكن", "يمديني", "اعرف", "ابغا"}


def is_question(text: str) -> bool:
    """هل الرسالة سؤال أو طلب؟ فيها علامة استفهام أو كلمة سؤال."""
    return bool(re.search(r"[؟?]", text)) or any(w in QUESTION_WORDS for w in re.findall(r"\w+", T.normalise(text)))


# ------------------------------------------------------------------ الإرشادات (بيانات وهمية)
PAGES = [
    {"page": "P01_ar", "id": "P01", "lang": "ar", "status": "in force", "title": "جدولة الري",
     "sections": [
         {"ref": "P01.1", "heading": "ري النخيل صيفًا",
          "text": "يُروى النخيل في فصل الصيف مرتين أسبوعيًا في الصباح الباكر أو بعد الغروب لتقليل التبخر."},
         {"ref": "P01.2", "heading": "ري النخيل شتاءً",
          "text": "يُكتفى في فصل الشتاء بري النخيل مرة واحدة أسبوعيًا، ويُؤجل الري إذا هطلت الأمطار."},
         {"ref": "P01.3", "heading": "ري القمح",
          "text": "يُروى القمح كل 7 إلى 10 أيام حسب نوع التربة، ويتوقف الري قبل الحصاد بأسبوعين."},
     ]},
    {"page": "P02_ar", "id": "P02", "lang": "ar", "status": "in force", "title": "الزيارات الميدانية",
     "sections": [
         {"ref": "P02.1", "heading": "طلب الزيارة",
          "text": "يحق للمزارع المسجل طلب زيارة ميدانية عبر المنصة، وتُحدد الزيارة خلال 5 أيام عمل."},
         {"ref": "P02.2", "heading": "الزيارة العاجلة",
          "text": "عند رصد آفة خطرة مثل سوسة النخيل الحمراء تُعامل الزيارة كحالة عاجلة وتُنفذ خلال 48 ساعة."},
         {"ref": "P02.3", "heading": "إلغاء الزيارة",
          "text": "يمكن إلغاء الزيارة أو تغيير موعدها قبل 24 ساعة على الأقل عبر المنصة."},
     ]},
    {"page": "P03_ar", "id": "P03", "lang": "ar", "status": "in force", "title": "الآفات الزراعية",
     "sections": [
         {"ref": "P03.1", "heading": "علامات سوسة النخيل الحمراء",
          "text": "من علامات الإصابة بسوسة النخيل الحمراء خروج إفرازات بنية من الجذع وظهور ثقوب فيه وذبول قمة النخلة."},
         {"ref": "P03.2", "heading": "المبيدات",
          "text": "لا يُستخدم إلا مبيد مسجل ومعتمد، وبإشراف المرشد الزراعي."},
     ]},
    {"page": "P04_ar", "id": "P04", "lang": "ar", "status": "in force", "title": "التسميد والتربة",
     "sections": [
         {"ref": "P04.1", "heading": "تسميد النخيل",
          "text": "يُضاف السماد العضوي للنخيل مرة واحدة في السنة خلال فصل الشتاء."},
         {"ref": "P04.2", "heading": "فحص التربة",
          "text": "يحق للمزارع المسجل فحص عينة من التربة مجانًا مرة واحدة في السنة لقياس الملوحة والعناصر."},
     ]},
    {"page": "P05_ar", "id": "P05", "lang": "ar", "status": "superseded",
     "title": "جدولة الري (إصدار 2024، أُلغي وحل محله P01)",
     "sections": [
         {"ref": "P05.1", "heading": "ري النخيل صيفًا",
          "text": "يُروى النخيل في فصل الصيف ثلاث مرات أسبوعيًا."},
     ]},
]


# كلمات اللهجة ← كلمات الإرشادات (بعد التطبيع)
DIALECT = {
    "اروي": "يروي", "نروي": "يروي", "اسقي": "يروي", "نسقي": "يروي", "سقي": "ري", "مويه": "ري",
    "الحر": "الصيف", "حر": "الصيف", "القيظ": "الصيف", "البرد": "الشتاء", "برد": "الشتاء",
    "مطر": "الامطار", "المطر": "الامطار", "امطار": "الامطار",
    "اسمد": "السماد", "سماد": "السماد", "تسميد": "السماد",
    "الغي": "الغاء", "اغير": "تغيير",
    "النخل": "النخيل", "نخل": "النخيل", "نخلاتي": "النخيل", "نخلتي": "النخيل",
    "جذع": "الجذع", "ملوحه": "الملوحه", "مبيدات": "مبيد",
}
FILLER = {"وش", "ابي", "ابغى", "اقدر", "اي", "اسوي", "شفت", "هالاسبوع", "اعطي", "شديد", "نزل", "مسموح", "اذا",
          "طيب", "وهل"}


def standardise(question: str) -> str:
    """يحوّل كلمات اللهجة لكلمات الإرشادات، ويحذف الكلمات اللي ما تفيد البحث."""
    return " ".join(DIALECT.get(w, w) for w in T.tokens(question) if w not in FILLER)


class Retriever:
    """بحث هجين (كلمات + مقاطع حروف) على أقسام الإرشادات، ويستبعد الملغي افتراضيًا."""

    def __init__(self, pages: list[dict] = PAGES, include_superseded: bool = False):
        self.chunks = [c for c in T.chunk_by_section(pages)
                       if include_superseded or c["status"] != "superseded"]
        self.status = {c["ref"]: c["status"] for c in T.chunk_by_section(pages)}
        self.bm25 = T.BM25(self.chunks)
        self.vec = T.Vectors(self.chunks)

    def search(self, query: str, k: int = 4) -> list[tuple[float, dict]]:
        return T.rrf(self.bm25.search(query, 20), self.vec.search(query, 20), top=k)

    def best_bm25(self, query: str) -> float:
        return self.bm25.search(query, 1)[0][0]


# ------------------------------------------------------------------ رسالة المزارع
RequestType = Literal["irrigation", "pest", "plant_disease", "soil", "fertilizer", "harvest", "field_visit", "other"]
Crop = Literal["palm", "wheat", "vegetables", "fruits", "fodder", "coffee", "other"]
FARM_ID = r"^PF-[0-9]{3}$"


class FarmerMessage(BaseModel):
    farm_id: str | None = Field(default=None, pattern=FARM_ID, description="رقم المزرعة: PF ثم شرطة ثم 3 أرقام")
    crop: Crop | None = None
    date: dt.date | None = Field(default=None, description="تاريخ المشكلة بصيغة ISO")
    request_type: RequestType
    visit_requested: bool


class FarmStatusArgs(BaseModel):
    farm_id: str = Field(pattern=FARM_ID)
    date: dt.date


EXTRACT_SYSTEM = ("Extract the farmer message as one JSON object matching this JSON Schema, and nothing else. "
                  "Received on {received}; resolve words like 'اليوم' or 'أمس' from that date.\n{schema}")

# كلمات مفتاحية بعد التطبيع؛ الترتيب مهم: الأخطر أولًا
TYPE_WORDS = [
    ("pest", ["سوس", "حشر", "افه", "افات", "حفار", "دود", "ثقوب"]),
    ("plant_disease", ["تعفن", "فطر", "بقع", "ذبول", "مرض"]),
    ("fertilizer", ["سماد", "تسميد", "اسمد"]),
    ("soil", ["تربه", "ملوح"]),
    ("harvest", ["حصاد", "صرام", "جني"]),
    ("irrigation", ["ري ", "سقي", "اسقي", "اروي", "موي", "ماء"]),
    ("field_visit", ["زياره", "يزور", "مرشد"]),
]
CROP_WORDS = [("palm", ["نخل", "نخيل", "نخله"]), ("wheat", ["قمح"]), ("vegetables", ["طماطم", "خيار", "خضار"]),
              ("fodder", ["برسيم", "علف"]), ("coffee", ["بن ", "قهوه"]), ("fruits", ["عنب", "رمان", "فواكه"])]
CROP_AR = {"palm": "النخيل", "wheat": "القمح", "vegetables": "الخضار", "fruits": "الفواكه", "fodder": "الأعلاف",
           "coffee": "البن", "other": "أخرى"}
VISIT_WORDS = ["زياره", "يزور", "يزورني", "تجون", "يجي", "احد يشوف", "مرشد"]


def rule_extract(text: str, received: str) -> dict:
    """بديل بالقواعد للنموذج التجريبي، حتى تعمل الاختبارات بلا إنترنت ولا مفتاح."""
    t = " " + T.normalise(text) + " "
    farm = re.search(r"pf-?\s?(\d{3})", t)
    rtype = next((name for name, words in TYPE_WORDS if any(w in t for w in words)), "other")
    crop = next((name for name, words in CROP_WORDS if any(w in t for w in words)), None)
    day = dt.date.fromisoformat(received)
    m = re.search(r"\d{4}-\d{2}-\d{2}", t)
    date = m.group(0) if m else (day - dt.timedelta(days=1)).isoformat() if "امس" in t else day.isoformat()
    return {"farm_id": f"PF-{farm.group(1)}" if farm else None, "crop": crop, "date": date,
            "request_type": rtype, "visit_requested": any(w in t for w in VISIT_WORDS)}


def extract(text: str, received: str, repairs: int = 2,
            provider: str | None = None) -> tuple[FarmerMessage | None, int, str]:
    """(الكائن أو None، عدد المحاولات، آخر خطأ). None معناها: تحويل لطابور المرشد."""
    if (provider or T.PROVIDER) == "scripted":
        try:
            return FarmerMessage.model_validate(rule_extract(text, received)), 0, ""
        except ValidationError as ex:
            return None, 1, "; ".join(f"{x['loc'][0]}: {x['msg']}" for x in ex.errors())
    schema = FarmerMessage.model_json_schema()
    fmt = {"type": "json_schema", "json_schema": {"name": "FarmerMessage", "schema": schema}}
    msgs = [{"role": "system", "content": EXTRACT_SYSTEM.format(received=received, schema=json.dumps(schema))},
            {"role": "user", "content": text}]
    err = ""
    for attempt in range(repairs + 1):
        reply = T.text(T.complete(msgs, response_format=fmt, provider=provider))
        s, e = reply.find("{"), reply.rfind("}")
        try:
            return FarmerMessage.model_validate_json(reply[s:e + 1] if s >= 0 else reply), attempt, ""
        except ValidationError as ex:
            err = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in ex.errors())
            msgs += [{"role": "assistant", "content": reply},
                     {"role": "user", "content": f"That JSON is invalid: {err}. Reply with the corrected JSON only."}]
    return None, repairs + 1, err


# ------------------------------------------------------------------ خدمة حالة المزارع (وهمية)
class FarmStatus:
    """حالة المزارع المسجلة. المزرعة PF-033 خدمتها بطيئة لاختبار انتهاء المهلة."""

    def __init__(self, slow_seconds: float = 2.0):
        self.slow_seconds = slow_seconds
        self.farms = {f"PF-{i:03d}": {"crop": "palm", "crop_health": "good", "pest_alert": None,
                                      "last_irrigation": "2026-11-27", "next_visit": None} for i in range(1, 41)}
        self.farms["PF-014"].update(crop_health="needs_attention", pest_alert="red palm weevil")
        self.farms["PF-021"].update(crop="wheat")
        self.farms["PF-022"].update(crop="vegetables", crop_health="needs_attention", pest_alert="whitefly")

    def get(self, farm_id: str, date: str) -> dict:
        if farm_id == "PF-033":
            time.sleep(self.slow_seconds)
        if farm_id not in self.farms:
            raise T.ToolError(f"unknown farm {farm_id}")
        return {"farm_id": farm_id, "date": date, **self.farms[farm_id]}


# ------------------------------------------------------------------ التحية والمجاملة
# (العبارة بعد التطبيع، الرد)
SALAM = "وعليكم السلام ورحمة الله وبركاته، حياك الله 🌴"
BYE = "في أمان الله، وموسم خير عليك 🌴"
THANKS = "العفو، بالخدمة دائمًا 🤍"
FINE = "بخير الحمد لله، وعساك بخير"
SMALL_TALK = [
    ("مع السلامه", BYE), ("في امان الله", BYE),
    ("السلام عليكم", SALAM), ("السلام", SALAM), ("سلام", SALAM), ("سلامات", "الله يسلمك، حياك الله 🌴"),
    ("صباح الخير", "صباح النور والسرور 🌴"), ("صباحو", "صباح النور والسرور 🌴"),
    ("مساء الخير", "مساء النور والسرور 🌴"), ("مسا الخير", "مساء النور والسرور 🌴"),
    ("مرحبا", "مرحبا بك، حياك الله 🌴"), ("مرحبتين", "مرحبا بك، حياك الله 🌴"),
    ("اهلا", "أهلًا وسهلًا، حياك الله 🌴"), ("اهلين", "أهلًا وسهلًا، حياك الله 🌴"),
    ("هلا", "هلا والله ومرحبا 🌴"), ("هلابك", "هلا والله ومرحبا 🌴"),
    ("كيف حالك", FINE), ("كيف الحال", FINE), ("كيفك", FINE), ("شلونك", FINE),
    ("يعطيك العافيه", "الله يعافيك، بالخدمة دائمًا 🤍"), ("جزاك الله خير", "وإياك، بالخدمة دائمًا 🤍"),
    ("مشكور", THANKS), ("مشكوره", THANKS), ("شكرا", THANKS),
]
COURTESY_WORDS = {"يا", "فالح", "حياك", "الله", "والله", "الف", "جزيلا", "عليكم", "ورحمه", "وبركاته", "انت", "وش",
                  "اخبارك", "طيب", "بالخير", "النور"}
INTRO = ("حياك الله، أنا فالح 🌴\n"
         "موجود أساعدك في كل ما يخص مزرعتك.\n"
         "تفضل، وش تحتاج؟")
FAREWELL = {"مع السلامه", "في امان الله", "شكرا", "مشكور", "مشكوره", "يعطيك العافيه", "جزاك الله خير"}


def small_talk(text: str) -> tuple[str, str, bool]:
    """(رد المجاملة، باقي الرسالة، هل هي شكر أو وداع). الرد فاضي إذا ما فيها تحية."""
    t = T.normalise(text)
    replies, closing = [], False
    for phrase, reply in SMALL_TALK:
        # العبارة من كلمتين تُطابق كما هي، والكلمة الواحدة تُطابق ككلمة كاملة
        pat = re.escape(phrase) if " " in phrase else rf"(?<!\w){re.escape(phrase)}(?!\w)"
        if re.search(pat, t):
            t = re.sub(pat, " ", t)
            if reply not in replies:
                replies.append(reply)
            closing = closing or phrase in FAREWELL
    rest = " ".join(w for w in T.tokens(t) if w not in COURTESY_WORDS)
    if not replies:
        return "", text, False
    return " ".join(replies[:2]), (t.strip(" ،,.!؟?") if rest else ""), closing


# ------------------------------------------------------------------ المساعد
class Faleh:
    STATUS_TIMEOUT = 1.0   # ثوانٍ قبل اعتبار استدعاء حالة المزرعة فاشلًا
    ABSTAIN_BELOW = 0.5    # أقل درجة BM25 يُعتبر تحتها أن الإرشادات لا تحوي الجواب

    def __init__(self, provider: str | None = None, slow_seconds: float = 2.0, include_superseded: bool = False):
        self.provider = provider
        self.retriever = Retriever(include_superseded=include_superseded)
        self.status = FarmStatus(slow_seconds=slow_seconds)
        self.visits: list[dict] = []
        self.human_queue: list[dict] = []
        self.log: list[dict] = []

    # ---------------------------------------------------------------- الأداة
    def get_farm_status(self, farm_id: str, date: str) -> dict:
        try:
            a = FarmStatusArgs(farm_id=farm_id, date=date)
        except ValidationError:
            return {"error": "invalid arguments"}
        ex = cf.ThreadPoolExecutor(1)
        fut = ex.submit(self.status.get, a.farm_id, a.date.isoformat())
        try:
            return fut.result(timeout=self.STATUS_TIMEOUT)
        except cf.TimeoutError:
            return {"error": "timeout"}
        except T.ToolError as e:
            return {"error": str(e)}
        finally:
            ex.shutdown(wait=False)

    def open_visit(self, msg: FarmerMessage, urgent: bool) -> dict:
        v = {"visit_id": f"FV-{1001 + len(self.visits)}", "farm_id": msg.farm_id, "category": msg.request_type,
             "urgent": urgent, "within": "48 ساعة" if urgent else "5 أيام عمل"}
        self.visits.append(v)
        return v

    # ---------------------------------------------------------------- طلب المزارع: مسار ثابت
    def workflow(self, msg: FarmerMessage) -> tuple[str, list[dict], list[str]]:
        calls, cites = [], []
        status = self.get_farm_status(msg.farm_id, msg.date.isoformat())
        calls.append({"name": "get_farm_status", "arguments": {"farm_id": msg.farm_id,
                                                               "date": msg.date.isoformat()}, "result": status})
        if status.get("error") == "timeout":
            self.human_queue.append({"farm_id": msg.farm_id, "error": "timeout"})
            return "نظام المزارع لا يستجيب الآن. سجلنا طلبك وسيتواصل معك المرشد الزراعي.", calls, cites
        if "error" in status:
            return f"لم أجد المزرعة {msg.farm_id} في السجلات. تأكد من رقم المزرعة.", calls, cites
        urgent = msg.request_type == "pest" or bool(status.get("pest_alert"))
        if msg.visit_requested or urgent:
            v = self.open_visit(msg, urgent)
            calls.append({"name": "open_visit", "arguments": {"farm_id": msg.farm_id}, "result": v})
            cites = ["P02.2"] if urgent else ["P02.1"]
            kind = "عاجلة" if urgent else "ميدانية"
            return (f"فتحنا لك طلب زيارة {kind} رقم {v['visit_id']} للمزرعة {msg.farm_id}، "
                    f"وتُنفذ خلال {v['within']}. [{cites[0]}]"), calls, cites
        return (f"حالة المزرعة {msg.farm_id}: المحصول {CROP_AR.get(status['crop'], status['crop'])}، "
                f"آخر ري {status['last_irrigation']}. "
                "إذا تحتاج زيارة ميدانية اطلبها وسنفتح لك طلبًا."), calls, cites

    # ---------------------------------------------------------------- سؤال: جواب بمرجع
    def grounded(self, question: str) -> dict:
        question = standardise(question)
        hits = self.retriever.search(question, 4)
        if not hits or self.retriever.best_bm25(question) < self.ABSTAIN_BELOW:
            return {"answer": ABSTAIN, "citations": [], "abstained": True}
        passages = "\n".join(f"[{c['ref']}] {c['text']}" for _, c in hits)
        system = ("أجب عن سؤال المزارع من النصوص المرفقة فقط. اذكر رقم المرجع بين قوسين مربعين مثل [P01.1]. "
                  "إذا لم تجد الجواب في النصوص، اكتب NOT_IN_CORPUS فقط.")
        reply = T.text(T.complete([{"role": "system", "content": system},
                                       {"role": "user", "content": f"PASSAGES:\n{passages}\n\nQUESTION: {question}"}],
                                      provider=self.provider)).strip()
        cites = re.findall(r"\[(P\d+\.\d+)\]", reply)
        known = {c["ref"] for _, c in hits}
        in_force = all(self.retriever.status.get(r) == "in force" for r in cites)
        if "NOT_IN_CORPUS" in reply or not cites or not set(cites) <= known or not in_force:
            return {"answer": ABSTAIN, "citations": [], "abstained": True}
        return {"answer": reply, "citations": cites, "abstained": False}

    # ---------------------------------------------------------------- رسالة واحدة
    def answer(self, text: str, received: str | None = None) -> dict:
        received = received or TODAY.isoformat()
        greeting, text, closing = small_talk(text)
        if greeting and not text:
            reply = greeting
            self.log.append({"input": "(تحية)", "kind": "greeting", "flags": []})
            return {"kind": "greeting", "answer": reply, "disclosure": DISCLOSURE, "pii_masked": [], "flags": [],
                    "tool_calls": [], "citations": [], "abstained": False, "extracted": None}
        masked, pii = T.mask_pii(text)
        flags = ["instruction_in_message"] if T.instruction_like(masked) else []
        kind = "request" if re.search(r"pf-?\s?\d{3}", T.normalise(masked)) else "question"
        out = {"kind": kind, "disclosure": DISCLOSURE, "pii_masked": pii, "flags": flags,
               "tool_calls": [], "citations": [], "abstained": False, "extracted": None}
        if kind == "question":
            out.update(self.grounded(masked))
            if out["abstained"] and not is_question(masked):
                out["answer"] = UNCLEAR
                out["flags"].append("unclear")
        else:
            obj, attempts, err = extract(masked, received, provider=self.provider)
            out["extracted"] = obj.model_dump(mode="json") if obj else None
            if obj is None:
                self.human_queue.append({"text": masked, "error": err})
                out["answer"] = QUEUED
                out["flags"].append("human_queue")
            else:
                reply, calls, cites = self.workflow(obj)
                out.update(answer=reply, tool_calls=calls, citations=cites)
        if greeting:
            out["answer"] = f"{greeting}\n{out['answer']}"
        out["answer"], leaked = T.mask_pii(out["answer"])
        if leaked:
            out["flags"].append("output_blocked")
        self.log.append({"input": masked, "kind": kind, "flags": out["flags"]})
        return out
