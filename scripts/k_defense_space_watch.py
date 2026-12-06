#!/usr/bin/env python3
"""Separate Korean military space / force-support acquisition watch.

Conservative alert rules:
- An actual command establishment, budget allocation, or procurement award
  must come from a government primary publication; article headlines alone
  never convert policy plans into executed contracts.
- Industry/media coverage requires two distinct trusted publishers describing
  the same event and is always labelled as coverage, not a government decision.
- No change => no Telegram output. State is persisted only after delivery.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import html
from html.parser import HTMLParser
from decimal import Decimal
import json
import os
import pathlib
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from zoneinfo import ZoneInfo

ROOT=pathlib.Path(__file__).resolve().parents[1]
STATE=ROOT/"data/k_defense_space_watch_state.json"
PENDING=ROOT/"out/k_defense_space_watch_pending_state.json"
ALERT=ROOT/"out/k_defense_space_watch_telegram.txt"
STATUS=ROOT/"out/k_defense_space_watch_status.md"
NOW=dt.datetime.now(dt.timezone.utc)
KST=ZoneInfo("Asia/Seoul")
AGENT="Mozilla/5.0 (compatible; khs-defense-space/1.0)"
MAX_AGE=dt.timedelta(days=12)
RECENT=dt.timedelta(hours=96)

GOV_DOMAINS=(
  "mnd.go.kr","dapa.go.kr","korea.kr","msit.go.kr","nabo.go.kr",
  "law.go.kr","ntis.go.kr","pps.go.kr","g2b.go.kr","kasa.go.kr",
)
COMPANY_DOMAINS=(
  "hanwhasystems.com","kai-web.com","lignex1.com",
  "satreci.com","hanwhaaerospace.com",
)
TRUSTED_PUBLISHERS=(
  "연합뉴스","뉴시스","뉴스1","아시아투데이","한국경제","매일경제",
  "서울경제","전자신문","ZDNet","디지털타임스","국방일보","방위산업",
  "Reuters","SpaceNews","KBS","SBS","MBC","YTN","머니투데이","이데일리",
)

FOCUS=re.compile(
  r"우주전략사령부|우주사령부|국방우주|군\s*정찰위성|425\s*사업|"
  r"초소형\s*위성|초소형위성|군집\s*위성|저궤도\s*위성통신|"
  r"위성\s*지상체|위성\s*지상국|군\s*위성통신|군\s*통신위성|"
  r"우주감시|우주\s*상황인식|우주\s*인증센터|"
  r"국방.{0,12}전력지원|위성.{0,12}전력지원|"
  r"우주.{0,15}지휘통제|위성.{0,12}조달|"
  r"(?:KAI|한화시스템|LIG넥스원|쎄트렉아이|인텔리안테크|AP위성).{0,28}"
  r"(?:군\s*위성|군\s*정찰|국방우주|우주전력)",
  re.I
)
CHANGE=re.compile(
  r"창설|신설|직제|개정|법령|승인|확정|발효|발표|예산|증액|배정|"
  r"공고|입찰|낙찰|선정|수주|계약|양산|구축|전력화|시험|검증|"
  r"발사|착수|전력지원|운용|유지보수|정비|인수|완료|이전|"
  r"협의회|발족|출범|협약|군집|중단|취소|지연",
  re.I
)
NOISE=re.compile(
  r"단순\s*주가|목표주가|정치테마|급등|급락|증권가\s*관심|"
  r"관련주\s*폭등|상한가|코인|가상화폐|연예|야구|축구",
  re.I
)
FORMAL=re.compile(
  r"우주전략사령부|우주사령부|창설|설치|사령관|직제|대통령령|"
  r"국방예산|예산\s*확정|낙찰|계약\s*체결|수주|우선협상",
  re.I
)
KOREAN=re.compile(r"[가-힣]")
# A Korean mixed-unit amount must be consumed as a whole: 3천350억원,
# 3350억, 3,349억7272만원, 3조6641억5056만원.
NUM=r"\d[\d,]*(?:\.\d+)?(?:\s*[천백십]\s*(?:\d[\d,]*(?:\.\d+)?)?)*"
MONEY=re.compile(rf"(?<![\d,.])(?:{NUM}\s*(?:조(?:\s*{NUM}\s*억)?(?:\s*{NUM}\s*만)?|억(?:\s*{NUM}\s*만)?|만)(?:\s*원)?|\d[\d,]*(?:\.\d+)?\s*(?:원|기|회|%))")

def title_numbers(text):
  return list(dict.fromkeys(m.group().strip() for m in MONEY.finditer(text)))

def won_value(value):
  # Return a won amount only for unambiguous KRW units, never a satellite count.
  t=re.sub(r"[\s,]","",value)
  if not re.search(r"[조억만원]$",t):return None
  t=t.removesuffix("원")
  def small(x):
    if not x:return None
    pos=0;total=Decimal(0)
    for m in re.finditer(r"(\d+(?:\.\d+)?)([천백십]?)",x):
      if m.start()!=pos:return None
      total+=Decimal(m[1])*{"천":1000,"백":100,"십":10,"":1}[m[2]]
      pos=m.end()
    return total if pos==len(x) else None
  total=Decimal(0);pos=0
  for m in re.finditer(r"([^조억만]+)([조억만])",t):
    if m.start()!=pos:return None
    n=small(m[1])
    if n is None:return None
    total+=n*{"조":10**12,"억":10**8,"만":10**4}[m[2]]
    pos=m.end()
  if pos<len(t):
    n=small(t[pos:])
    if n is None:return None
    total+=n
  return total

def reported_amounts(title):
  return {v for x in title_numbers(title) if (v:=won_value(x)) is not None and v>0}
WORDFILTER={"국방","우주","우주전략","사령부","우주사령부","2026","추진","계획","사업","정부","올해","위한","관련","강화","사업자","확대","한국","국내","국가","산업","체계","본격","발표","기업","방위","군사","개발"}


@dataclass(frozen=True)
class Topic:
  code:str
  tag:str
  title:str
  queries:tuple[str,...]
  pattern:re.Pattern[str]
  meaning:str
  danger:str
  next_check:str

TOPICS=(
  Topic("command","[조직·정책]","우주전략사령부·국방 조직 개편",(
      '"우주전략사령부" (창설 OR 직제 OR 설치 OR 예산) when:14d',
      'site:mnd.go.kr "우주전략사령부" when:30d',
      'site:korea.kr "우주전략사령부" when:30d',
    ),re.compile(r"우주전략사령부|우주사령부",re.I),
    "조직 개편 자체보다 직제·인력·예산·장비소요 확정이 발주로 연결되는지를 추적합니다.",
    "정책 계획만 존재하고 시행령·예산·소요결정이 늦어지면 실제 매출이 발생하지 않습니다.",
    "국방부 창설 확정 발표·대통령령·예산 세부항목·전력소요"),
  Topic("satellite","[정찰위성]","425사업·초소형위성·지상체",(
      '"425사업" (위성 OR 지상체 OR 전력화 OR 계약) when:14d',
      '"초소형위성체계" (방위사업청 OR SAR OR 지상체 OR 발사) when:14d',
      'site:dapa.go.kr 초소형위성체계 군 정찰위성 when:30d',
      '(초소형위성 OR 군집위성 OR 정찰위성) (공급계약 OR 단일판매 OR 공시 OR 본계약 OR 우선협상) when:14d',
    ),re.compile(r"425\s*사업|정찰위성|초소형\s*위성|군집\s*위성|영상레이더|위성\s*지상체",re.I),
    "위성 제작 수주와 지상 수신·영상처리·연동·운영유지 계약을 나눠 매출 인식을 확인합니다.",
    "발사·인수시험 또는 해상도·영상전송 검증 지연 시 납기와 검수 매출이 밀립니다.",
    "방위사업청 계약 원문·검증위성 발사·지상체 인수시험·데이터링크 성능"),
  Topic("communications","[군 위성통신]","저궤도통신·보안·지휘통제",(
      '"저궤도위성통신산업협의회" (방위사업청 OR 계약 OR 실증) when:30d',
      '"군 위성통신" (사업 OR 수주 OR 조달 OR 지상국) when:14d',
      'site:dapa.go.kr 위성통신 지상국 통신체계 when:30d',
    ),re.compile(r"저궤도\s*위성통신|위성통신|군\s*통신위성|통신\s*지상국|지휘통제",re.I),
    "단말·안테나 납품 이후 보안망 운영·지상국 유지보수·소프트웨어 갱신 여부를 구분합니다.",
    "보안 인증·군 통신망 상호운용성·주파수 허가가 지연되면 실제 전력화가 늦어집니다.",
    "군 전용 조달계약·보안인증·단말 수량·지상국 연동시험"),
  Topic("sustainment","[전력지원]","군수·정비·운용·전력지원체계",(
      '"전력지원체계" (우주 OR 위성 OR 국방) when:14d',
      '"국방우주" (운용 유지보수 OR 정비 OR 성능개량 OR 군수) when:14d',
      'site:dapa.go.kr 위성 체계지원 운용 유지보수 when:30d',
    ),re.compile(r"전력지원체계|전력지원|군수|정비|운용유지|유지보수|성능개량|체계지원",re.I),
    "초기 장비·구축 매출과 후속 소모품·수리·성능개선·장기 유지보수 계약을 분리합니다.",
    "보증·품질·운용 가동률 미달과 예산 전용으로 후속 계약이 지연될 수 있습니다.",
    "군수지원 계약범위·정비주기·보증충당금·연간 운영예산"),
  Topic("surveillance","[우주감시·인증]","우주상황인식·레이더·시험인증",(
      '"국방 우주" (우주감시 OR 우주상황인식 OR 우주 인증센터) when:14d',
      'site:dapa.go.kr 우주감시 인증센터 레이더 when:30d',
      'site:mnd.go.kr 우주감시 상황인식 when:30d',
    ),re.compile(r"우주감시|우주\s*상황인식|우주\s*인증센터|우주\s*레이더|시험인증",re.I),
    "감시센서·분석 소프트웨어·관제시스템과 장기 운용계약으로 이어지는지를 추적합니다.",
    "탐지 성능·표적 식별 정확도·장비 인증 실패가 인수시험과 매출을 지연시킬 수 있습니다.",
    "관제·레이더 발주공고·시험평가 합격·현장 인수·운영유지 계약"),
)
OFFICIAL_BASE=(
  ("국방부 국정과제","https://www.mnd.go.kr/mnd/497/subview.do"),
  ("국방부 2026 국방예산","https://mnd.go.kr/mnd/780/subview.do"),
  ("방위사업청 425사업 5호기 발사","https://www.dapa.go.kr/dapa/doc/selectDoc.do?bbsSeq=326&docSeq=57695&menuSeq=3069"),
  ("방위사업청 저궤도위성통신 협의회","https://www.dapa.go.kr/dapa/doc/selectDoc.do?bbsSeq=326&currentPageNo=1&docSeq=58127&menuSeq=3069&recordCountPerPage=10"),
)

def hostname(url:str)->str:
  return (urllib.parse.urlsplit(url).hostname or "").lower()

def matching(host:str, names:tuple[str,...])->bool:
  return any(host==x or host.endswith("."+x) for x in names)

def request_bytes(url:str, attempts:int=3)->bytes:
  last=None
  for i in range(attempts):
    req=urllib.request.Request(url,headers={"User-Agent":AGENT,"Accept":"application/rss+xml,*/*"})
    try:
      with urllib.request.urlopen(req,timeout=22) as res:
        return res.read()
    except urllib.error.HTTPError as e:
      last=e
      if e.code not in (429,500,502,503,504) or i==attempts-1: raise
    except (urllib.error.URLError,socket.timeout,TimeoutError) as e:
      last=e
      if i==attempts-1: raise
    time.sleep(min(2**i,5))
  raise RuntimeError(str(last))

def google_rss(query:str, request_fn=request_bytes)->list[dict]:
  """Google News first, Bing RSS second; neither feed itself proves government action."""
  google_url="https://news.google.com/rss/search?"+urllib.parse.urlencode(
    {"q":query,"hl":"ko","gl":"KR","ceid":"KR:ko"})
  bing_url="https://www.bing.com/news/search?"+urllib.parse.urlencode(
    {"q":query,"format":"RSS","setlang":"ko-KR"})
  try:
    root=ET.fromstring(request_fn(google_url,attempts=1))
  except (Exception) as first:
    try:
      root=ET.fromstring(request_fn(bing_url,attempts=1))
      print("k_defense_source_fallback=bing_rss")
    except Exception as second:
      raise RuntimeError("뉴스 원천 두 곳 모두 실패: "+type(first).__name__+"; "+type(second).__name__) from second
  items=[]
  for e in root.findall(".//item"):
    name=html.unescape(re.sub(r"<[^>]*>"," ",e.findtext("title") or "")).strip()
    url=html.unescape(e.findtext("link") or "").strip()
    if not name or not url.startswith("https://"):continue
    src=e.find("source")
    publisher=(src.text or "").strip() if src is not None else ""
    pub_link=(src.get("url") or "") if src is not None else ""
    if not publisher:
      trailing=re.search(r"\s+[-|]\s+([^|-]{2,55})$",name)
      if trailing:
        candidate=trailing.group(1).strip()
        if any(candidate.casefold()==x.casefold() for x in TRUSTED_PUBLISHERS):
          publisher=candidate
    try:
      pub_time=email.utils.parsedate_to_datetime(e.findtext("pubDate") or "")
      if pub_time.tzinfo is None:pub_time=pub_time.replace(tzinfo=dt.timezone.utc)
      pub_time=pub_time.astimezone(dt.timezone.utc)
    except Exception:continue
    items.append({"title":name,"url":url,"publisher":publisher,"publisher_url":pub_link,
                 "time":pub_time.isoformat()})
  return items

def official_class(item:dict)->str:
  host=hostname(item.get("publisher_url",""))
  if matching(host,GOV_DOMAINS):return "정부 공식"
  if matching(host,COMPANY_DOMAINS):return "기업 공식"
  return ""

def trusted(item:dict)->bool:
  if official_class(item):return True
  s=item["publisher"].lower()
  return any(x.lower() in s for x in TRUSTED_PUBLISHERS)

def normalize(text:str)->str:
  s=re.sub(r"\s+[-|]\s+[^-|]{1,45}$","",text.strip())
  s=re.sub(r"\([^)]*\)"," ",s)
  return re.sub(r"[^0-9가-힣A-Za-z]+"," ",s).strip().lower()

def fingerprints(title:str)->set[str]:
  s=normalize(title)
  words=[w for w in s.split() if len(w)>=2 and w not in WORDFILTER]
  return set(words)

def event_stage(title):
  t=normalize(title)
  # A correction or later milestone is not the original contract.
  for stage,pattern in (
      ("cancel",r"계약.{0,10}(?:해지|취소)|사업.{0,10}취소"),
      ("amend",r"정정공시|계약.{0,12}(?:변경|증액|감액|연장)|계약금액.{0,6}변경"),
      ("preferred",r"우선\s*협상\s*대상|우선협상대상"),
      ("tender",r"입찰\s*공고|제안요청서|입찰\s*예정"),
      ("signed",r"본\s*계약|(?:개발|공급|판매)\s*계약|계약\s*체결|수주"),
      ("delivery",r"납품|인수시험|검수"),
      ("test",r"시험|검증|실증"),
      ("launch",r"발사|전력화"),
      ("budget",r"예산|증액|배정"),
      ("policy",r"창설|직제|신설|법령|대통령령"),
  ):
    if re.search(pattern,t):
      if stage=="signed" and re.search(r"계약\s*(?:예정|추진|검토|협상)|수주\s*(?:기대|가능성|전망)|미체결",t):return "planned"
      return stage
  return ""

def event_match(a:dict,b:dict)->bool:
  if a["publisher"].lower()==b["publisher"].lower():return False
  sa,sb=event_stage(a["title"]),event_stage(b["title"])
  if sa and sb and sa!=sb:return False
  # Rounded and exact amounts may represent one contract. A materially
  # different amount should never be collapsed by shared words alone.
  aa,bb=reported_amounts(a["title"]),reported_amounts(b["title"])
  if aa and bb and not any(abs(x-y)<=max(x,y)*Decimal("0.002") for x in aa for y in bb):
    return False
  try:
    if abs((dt.datetime.fromisoformat(a["time"])-dt.datetime.fromisoformat(b["time"])).total_seconds())>96*3600:return False
  except (KeyError,ValueError,TypeError):return False
  x=fingerprints(a["title"]);y=fingerprints(b["title"]);common=x&y
  return len(common)>=2 and len(common)/max(1,len(x|y))>=0.28

def key(topic:Topic,item:dict)->str:
  raw=f'{topic.code}|{normalize(item["title"])}'
  return hashlib.sha256(raw.encode()).hexdigest()[:24]

def classify(item:dict,topic:Topic)->bool:
  title=item["title"]
  return (bool(FOCUS.search(title)) and bool(CHANGE.search(title)) and
          bool(topic.pattern.search(title)) and not bool(NOISE.search(title)))

def judge(topic:Topic,item:dict,peers:list[dict])->tuple[bool,str,list[dict]]:
  role=official_class(item)
  if role=="정부 공식":
    return True,"정부 공식 원문",[]
  if role=="기업 공식":
    # Company disclosures cannot certify a government order or grant by themselves.
    if topic.code=="command" or re.search(r"정부.{0,12}창설|직제\s*확정",item["title"]):
      return False,"",[]
    related=[p for p in peers if official_class(p)=="정부 공식" and event_match(item,p)]
    if related:
      return True,"기업 발표·정부 발표 교차",related[:1]
    return False,"",[]
  if topic.code=="command":
    return False,"",[] # Organizational change requires government confirmation.
  if not trusted(item):return False,"",[]
  related=[p for p in peers if trusted(p) and event_match(item,p)]
  # An independent, same-event second publisher is mandatory for news reports.
  if related:
    return True,"독립된 복수 보도(공식 계약 미확정)",related[:1]
  return False,"",[]

def load_state()->dict:
  if not STATE.exists(): return {"version":1,"created_at":NOW.isoformat(),"seen":{}}
  try:
    s=json.loads(STATE.read_text(encoding="utf-8"))
    if isinstance(s,dict) and isinstance(s.get("seen"),dict):return s
  except Exception:pass
  raise RuntimeError("기존 중복방지 상태파일 오류: 자동 초기화 대신 실행 중단")

def report_header()->str:
  return "🛰️ 국내 국방우주·전력지원체계 웹감시\n기준: "+NOW.astimezone(KST).strftime("%Y-%m-%d %H:%M KST")

def bootstrap_report()->str:
  return (report_header()+"\n\n"+
    "[정책 기준선] 국방부는 ‘우주전략사령부’의 중장기 단계적 창설을 정책으로 명시했습니다. "+
    "창설 완료나 신규 수주 확정으로 해석하지 않습니다.\n"+
    "• 원문: "+OFFICIAL_BASE[0][1]+"\n\n"+
    "[예산 기준선] 2026년 국방예산 65조8,642억원 중 방위력개선비는 19조9,653억원입니다. "+
    "전체를 국방우주 예산으로 간주하지 않으며, 분야별 실제 편성·조달액을 별도로 확인합니다.\n"+
    "• 원문: "+OFFICIAL_BASE[1][1]+"\n\n"+
    "[확정 당사자] 방위사업청 발표에 따르면 425 군 정찰위성 5호기 개발에는 "+
    "국방과학연구소, 한국항공우주산업, 한화시스템, 쎄트렉아이 등이 참여했습니다. "+
    "새 우주전략사령부 사업 수주자로 선정됐다는 뜻은 아닙니다.\n"+
    "• 원문: "+OFFICIAL_BASE[2][1]+"\n\n"+
    "[공정 병목] 위성 본체 제작 외에도 지상체·암호 통신망 연동, 품질 인증, "+
    "인수시험과 유지보수 예산이 실제 매출의 선행조건입니다.\n"+
    "• 먼저 볼 지표: 시행령·세부예산·입찰공고·계약상대방·검수 완료·운영계약\n"+
    "• 실패 경로: 조직만 개편되고 발주와 전력화 일정이 늦어지는 경우\n"+
    "• 원문: "+OFFICIAL_BASE[3][1]+"\n\n"+
    "[기사 참고] 아시아투데이 2026년 10월 8일 기사 제목을 감시 촉발 요인으로 포함했습니다. "+
    "해당 기사 본문은 직접 열람에 제한이 있어 공식 출처로 확인된 부분과 구분했습니다.\n"+
    "• 원문: https://m.asiatoday.co.kr/kn/view.php?key=20261008010002539")

# Direct public-source reading is bounded and does not equate a feed label
# or a Google News index with the actual issuer document.
class PublicText(HTMLParser):
  def __init__(self):
    super().__init__();self.parts=[];self.paragraphs=[];self.titles=[];self.hrefs=[]
    self.hidden=0;self.in_p=False;self.in_title=False;self.paragraph=[]
  def handle_starttag(self,tag,attrs):
    d=dict(attrs)
    if tag in ("script","style","noscript","svg","nav","footer"):self.hidden+=1
    if self.hidden:return
    if tag in ("title","h1"):self.in_title=True
    if tag=="meta" and d.get("property")=="og:title":self.titles.append(d.get("content",""))
    if tag=="p":self.in_p=True;self.paragraph=[]
    if tag=="a" and d.get("href"):self.hrefs.append(d["href"])
  def handle_endtag(self,tag):
    if tag in ("script","style","noscript","svg","nav","footer"):
      self.hidden=max(0,self.hidden-1)
    if self.hidden:return
    if tag in ("title","h1"):self.in_title=False
    if tag=="p" and self.in_p:self.paragraphs.append(" ".join(self.paragraph));self.in_p=False
  def handle_data(self,data):
    if self.hidden or not data.strip():return
    self.parts.append(data.strip())
    if self.in_title:self.titles.append(data.strip())
    if self.in_p:self.paragraph.append(data.strip())

def read_public(url,expected=None):
  if urllib.parse.urlsplit(url).scheme!="https":raise ValueError("HTTPS only")
  expected=(expected or hostname(url)).removeprefix("www.")
  req=urllib.request.Request(url,headers={"User-Agent":AGENT,"Accept":"text/html,*/*"})
  with urllib.request.urlopen(req,timeout=9) as res:
    final=res.geturl();p=urllib.parse.urlsplit(final)
    actual=hostname(final).removeprefix("www.")
    if p.scheme!="https" or not matching(actual,(expected,)):raise ValueError("publisher redirect mismatch")
    raw=res.read(2500001)
    if len(raw)>2500000:raise ValueError("oversize source")
    encoding=res.headers.get_content_charset() or "utf-8"
  parser=PublicText();parser.feed(raw.decode(encoding,errors="replace"))
  return {"url":final,"body":" ".join(parser.parts),"titles":parser.titles,
          "paragraphs":parser.paragraphs,"hrefs":parser.hrefs}

def compact(value):
  return re.sub(r"[^0-9a-z가-힣]","",html.unescape(value).casefold())

def has_groups(body,groups):
  v=compact(body)
  return all(any(compact(word) in v for word in alternatives) for alternatives in groups)

def headline_matches(expected,actual):
  a,b=fingerprints(expected),fingerprints(actual)
  return bool(compact(expected)==compact(actual) or (len(a&b)>=2 and len(a&b)/max(1,len(a))>=0.65))

def recover_article(item,read=read_public):
  result=dict(item);result["access"]="검색 색인·본문 직접 확인 전"
  expected=hostname(item.get("publisher_url",""))
  url=item["url"]
  # Do not guess a publisher destination from a feed redirect.
  if not expected:
    host=hostname(url)
    if host in ("news.google.com","bing.com","www.bing.com"):return result
    expected=host
  try:
    data=read(url,expected)
    if len(data["body"])<100 or not any(headline_matches(item["title"],x) for x in data["titles"]):return result
    result["url"]=data["url"];result["access"]="발행처 기사 본문 일부 확인"
    terms=fingerprints(item["title"])
    excerpts=[]
    for paragraph in data.get("paragraphs",[]):
      for sentence in re.split(r"(?<=[.!?。])\s+|[\n]+",paragraph):
        sentence=re.sub(r"\s+"," ",sentence).strip()
        if not 25<=len(sentence)<=180 or len(sentence.split())>22:continue
        if len(terms&fingerprints(sentence))<2:continue
        if not (MONEY.search(sentence) or re.search(r"계약|발주|선정|시험|가동|승인|20\d{2}",sentence)):continue
        excerpts.append(sentence)
    if excerpts:
      result["excerpt"]=max(excerpts,key=lambda x:(bool(MONEY.search(x)),len(terms&fingerprints(x))))
    # Find an explicitly linked disclosure, rather than treating a corporate
    # news feed label or the headline as a verified signed contract.
    for href in data.get("hrefs",[]):
      full=urllib.parse.urljoin(data["url"],href)
      if hostname(full)=="dart.fss.or.kr" and re.search(r"[?&]rcpNo=\d{14}(?:&|$)",full):
        result["disclosure_link"]=full;break
  except Exception:pass
  return result

def sections(title,dated,groups,links):
  lines=[title,dated]
  for heading,entries in groups:
    entries=[x for x in entries if x]
    if entries:lines.extend(["["+heading+"]",*entries])
  lines.extend("• 원문: "+url for url in dict.fromkeys(links) if url)
  return "\n".join(lines)

def render(topic:Topic,item:dict,grade:str,related:list[dict])->str:
  title=re.sub(r"\s+[-|]\s+[^-|]{1,55}$","",item["title"])
  published=dt.datetime.fromisoformat(item["time"]).astimezone(KST).strftime("%Y-%m-%d %H:%M KST")
  numbers=title_numbers(title)
  evidence=[]
  sources=[]
  for p in [item]+related:
    sources.append("■ "+p["publisher"]+": "+p.get("access","검색 색인·본문 직접 확인 전"))
    if p.get("excerpt"):evidence.append("■ "+p["publisher"]+" 본문 근거(짧은 인용): "+p["excerpt"])
  figures=(["■ 제목에 명시된 원문 수치: "+", ".join(numbers)+" — 대상·단위 확인 전 확정 계약액 아님."] if numbers else [])
  figures+=evidence
  if not figures:figures=["■ 공개 본문에서 확인된 세부 수치·계약 일정 없음 또는 원문 미확인."]
  return sections(f'{topic.tag} {topic.title}',"보도: "+published,[
    ("핵심 변화",["■ "+grade,"• 제목: "+title]),
    ("수치·계약 조건·일정",figures),
    ("투자 영향",["■ "+topic.meaning]),
    ("위험 요인",["■ "+topic.danger]),
    ("아직 미확정",["■ 이번 계약 상대·금액·물량·납기 중 근거로 확인되지 않은 조건은 미확인. 기존 공급 이력과 신규 수주를 구분."]),
    ("다음 확인 지표",["■ "+topic.next_check]),
    ("출처",sources+["■ 같은 최초 발표의 재인용은 별도 계약이 아닙니다."])
  ],[p.get("disclosure_link") for p in [item]+related if p.get("disclosure_link")]+[p["url"] for p in [item]+related])

# Known disclosure and its already-delivered title hashes. Keep history,
# correct the false amount/status exactly once, and do not mark it sent
# until the existing Telegram success path saves pending state.
SAR_EVENT_KEY="contract:272210:add:sarcluster:20261203:signed"
SAR_CORRECTION_KEY="correction:20261204800096:amount_status_duplicate"
SAR_LEGACY_KEYS={
  "82355dce81661fcf1d673963","db3d41c031386b76d4ad2044",
  "5d461cea85da91d18685e59a","b647df6a913e59936ba04c76",
  "c248ab873849289e6f2281e9",
}
SAR_DART="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261204800096"
SAR_KIND="https://kind.krx.co.kr/common/disclsviewer.do?method=search&acptno=20261204800096"
SAR_PRIOR_DART="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261030801362"
SAR_DISCLOSURES=(
  (SAR_DART,"DART 공식 원문"),
  (SAR_KIND,"KIND 공식 원문"),
  ("https://samara.kr/disclosure/20261204800096","DART 공시 재게시"),
  ("https://www.bosoop.com/disclosures/20261204800096/","DART 공시 재게시"),
  ("https://www.digitaltoday.co.kr/disclosure/articleView.html?idxno=720574","공시 표 재게시"),
)
SAR_PRESS=(
  ("https://www.hankyung.com/article/2026120494576","한국경제"),
  ("https://www.yna.co.kr/view/AKR20261204061900003","연합뉴스"),
  ("https://nwww.newsis.com/view/NISX20261204_0003895914","뉴시스"),
)
SAR_PRIOR=(
  (SAR_PRIOR_DART,"DART 우선협상 공시"),
  ("https://samara.kr/disclosure/20261030801362","우선협상 공시 재게시"),
  ("https://www.awakeplus.co.kr/data/view/20261030801362","우선협상 공시 재게시"),
)
SAR_TABLE_GROUPS=(
  ("단일판매 공급계약 체결",),("초소형위성체계 SAR 군집위성 개발",),
  ("계약금액(원)",),("334972727272",),("3664150568020",),("9.14",),
  ("국방과학연구소",),("2026-12-03",),("2031-11-30",),
  ("계약금 선급금 유무 유",),("연차별 지급계획",),("VAT 미포함","부가가치세 제외"),
)
SAR_MEDIA_GROUPS=(("한화시스템",),("국방과학연구소",),("SAR",),("군집위성",),
  ("본계약","개발 계약","계약을 맺"),("3349억","3천350억","3350억","3,350억"),
  ("9.14",),("2031년 11월","2031-11-30"))
SAR_PRIOR_GROUPS=(("한화시스템",),("우선협상대상자",),("국방과학연구소",),("SAR",),("군집위성",),
  ("3349.7억",),("2026-10-30","2026.10.30","2026년 10월 30일"))

def known_sar_contract(item):
  t=compact(item["title"])
  if not all(x in t for x in ("한화시스템","sar","군집위성")):return False
  if event_stage(item["title"])!="signed":return False
  if re.search(r"추가계약|별도계약|후속계약|신규사업",t):return False
  try:day=dt.datetime.fromisoformat(item["time"]).astimezone(KST).date()
  except (KeyError,ValueError,TypeError):return False
  if not dt.date(2026,12,3)<=day<=dt.date(2026,12,17):return False
  amounts=reported_amounts(item["title"])
  if amounts and not any(3348*10**8<=v<=3351*10**8 for v in amounts):return False
  return True

def find_verified(choices,groups,read):
  for url,label in choices:
    try:
      result=read(url)
      if has_groups(result["body"],groups):return (result["url"],label,result["body"])
    except Exception:continue
  return None

def sar_verified_notice(seen,initial,read=read_public,today=None):
  if initial or SAR_CORRECTION_KEY in seen or SAR_EVENT_KEY in seen:return "",(),"already_or_initial"
  today=today or NOW.astimezone(KST).date()
  if not dt.date(2026,12,4)<=today<=dt.date(2026,12,31):return "",(),"outside_recovery_window"
  # The user received the five article-level records; do not manufacture
  # a correction without their durable history.
  if not SAR_LEGACY_KEYS.intersection(seen):return "",(),"no_prior_delivery"
  doc=find_verified(SAR_DISCLOSURES,SAR_TABLE_GROUPS,read)
  press=find_verified(SAR_PRESS,SAR_MEDIA_GROUPS,read)
  if not doc or not press:return "",(),"held_source_missing"
  prior=find_verified(SAR_PRIOR,SAR_PRIOR_GROUPS,read)
  background=[]
  press_bodies=[press]
  if not has_groups(press[2],(("4기",),("100기",),("제주",))):
    extra=find_verified(tuple(x for x in SAR_PRESS if x[0]!=press[0]),SAR_MEDIA_GROUPS+(("4기",),("100기",),("제주",)),read)
    if extra:press_bodies.append(extra)
  if any(has_groups(x[2],(("425사업",),("4기",),("100기",),("제주",))) for x in press_bodies):
    background=["■ 425사업 SAR 탑재체 4기 공급 이력.","■ 제주우주센터 연간 최대 100기 위성 생산 인프라(이번 계약 위성 대수 아님)."]
  changes=["■ 10/30 우선협상대상자 선정 → 12/3 국방과학연구소와 초소형 SAR(합성개구레이더) 군집위성 개발 본계약 체결; 12/4 공시."]
  if prior:changes.append("■ 예정 3,349.7억원 → 본계약 3,349.72727272억원(사실상 동일).")
  else:changes.append("■ 우선협상 예정금액 원문 재조회 미충족; 정확한 비교는 미확인.")
  changes.append("■ 정정: 앞선 350억원 표시는 잘못된 금액이며 계약 미확정 보도도 아님. 5개 기사는 동일 계약입니다.")
  source_line="■ "+doc[1]+"의 공시 수치·독립 언론 본문 대조. "
  source_line+=("공식 원문 직접 확인." if doc[1].endswith("공식 원문") else "공식 웹뷰어 직접 확인이 아닌 공시 표 재게시 확인.")
  report=sections("[정찰위성·중요 정정] 한화시스템(272210) 본계약 확정","계약일: 2026.12.03 / 공시일: 2026.12.04",[
    ("핵심 변화",changes),
    ("계약금액·조건",["■ 3,349.72727272억원(334,972,727,272원, 부가세 제외).","■ 2025년 연결매출 3조6,641.5056802억원 대비 9.14%.","■ 상대: 국방과학연구소 / 국내 공급.","■ 2026.12.03~2031.11.30; 계약금·선급금 있음, 연차별 지급계획."]),
    ("기존 사업·생산능력",background),
    ("투자 영향",["■ 개발 수주 확정. 약 5년 단순 연평균 670억원(자체 계산); 실제 연간 매출·현금 회수와 별개."]),
    ("위험·미확정",["■ 위성 대수·부품사·이익률·선급금 수령액·연차별 매출/검수 미공개.","■ 계약액·기간 변경, 개발·발사·인수시험 지연 위험."]),
    ("다음 확인 지표",["■ 선급금·실제 발주·개발/제작·검수·매출 공시."]),
    ("출처",[source_line])
  ],[SAR_DART,doc[0]]+([prior[0]] if prior else [])+[x[0] for x in press_bodies])
  return report,(SAR_EVENT_KEY,SAR_CORRECTION_KEY),"verified_correction"


def self_test()->None:
  p=TOPICS[0]
  item={"title":"우주전략사령부 창설 단계적 추진 - 연합뉴스","publisher":"연합뉴스",
        "publisher_url":"https://www.yna.co.kr","url":"https://example.com/a",
        "time":NOW.isoformat()}
  assert classify(item,p)
  assert not judge(p,item,[])[0], "언론 기사만으로 창설 확정 방지"
  government={**item,"publisher":"국방부","publisher_url":"https://mnd.go.kr"}
  assert judge(p,government,[])[0]
  unrelated={"title":"우주전략사령부 창설 정책 검토 - 뉴시스","publisher":"뉴시스",
        "publisher_url":"https://newsis.com","url":"https://example.com/b",
        "time":NOW.isoformat()}
  assert not judge(p,unrelated,[])[0]
  assert "2026년 국방예산 65조8,642억원" in bootstrap_report()
  assert "우주전략사령부" in bootstrap_report()
  assert STATE!=PENDING
  xml='''<rss><channel><item><title>우주전략사령부 창설 단계적 추진 - 연합뉴스</title><link>https://www.yna.co.kr/example</link><pubDate>Mon, 02 Nov 2026 00:00:00 GMT</pubDate></item></channel></rss>'''
  def fallback_test(url,attempts=1):
    if "google" in url:raise TimeoutError("temporary source outage")
    assert "bing.com" in url and attempts==1
    return xml.encode("utf-8")
  alternate=google_rss("우주전략사령부",request_fn=fallback_test)
  assert len(alternate)==1 and alternate[0]["publisher"]=="연합뉴스"
  assert not official_class(alternate[0]), "News RSS cannot certify government publication"
  def both_fail(url,attempts=1):raise TimeoutError("both sources unavailable")
  try:
    google_rss("우주전략사령부",request_fn=both_fail)
    raise AssertionError("both sources failed but scanner pretended success")
  except RuntimeError as exc:
    assert "두 곳 모두 실패" in str(exc)
  # Real previously misrendered headline forms, not invented equivalent amounts.
  assert title_numbers("한화시스템, 3천350억원 규모 초소형 SAR 군집위성 개발 계약")==["3천350억원"]
  assert title_numbers("한화시스템, 3350억 규모 SAR 군집위성 개발 본계약")==["3350억"]
  assert won_value("3천350억원")==won_value("3,350억")==3350*10**8
  assert won_value("3,349억7272만원")==334972720000
  assert won_value("3조6641억5056만원")==3664150560000
  assert won_value("100기") is None
  stamp="2026-12-04T10:34:00+09:00"
  headlines=[
    "한화시스템, '3350억원 규모' 초소형 SAR 군집위성 개발 본계약 체결",
    "한화시스템, 3350억 규모 SAR 군집위성 개발 본계약",
    "한화시스템, '하늘의 눈' SAR 군집위성 개발 본계약 체결",
    "한화시스템, 초소형 SAR 군집위성 개발 계약…3350억원 규모",
    "한화시스템, 3천350억원 규모 초소형 SAR 군집위성 개발 계약",
  ]
  assert all(known_sar_contract({"title":x,"time":stamp}) for x in headlines)
  assert not known_sar_contract({"title":"한화시스템 SAR 군집위성 계약금액 변경 정정공시","time":stamp})
  assert not known_sar_contract({"title":"한화시스템 SAR 군집위성 4000억원 개발 계약","time":stamp})
  assert not known_sar_contract({"title":"한화시스템 SAR 군집위성 우선협상대상자 선정","time":stamp})
  sample={SAR_DART:" ".join(group[0] for group in SAR_TABLE_GROUPS),
          SAR_PRESS[0][0]:" ".join(group[0] for group in SAR_MEDIA_GROUPS),
          SAR_PRIOR_DART:" ".join(group[0] for group in SAR_PRIOR_GROUPS)}
  def fake_read(url):
    return {"url":url,"body":sample[url]}
  before={k:"old" for k in SAR_LEGACY_KEYS}
  report,keys,status=sar_verified_notice(before,False,fake_read,dt.date(2026,12,6))
  assert status=="verified_correction" and set(keys)=={SAR_EVENT_KEY,SAR_CORRECTION_KEY}
  assert "334,972,727,272원" in report and "9.14%" in report and "2031.11.30" in report
  assert "3,349.7억원 →" in report and "아래 링크 버튼" not in report
  assert set(before)==SAR_LEGACY_KEYS
  assert not sar_verified_notice(dict(before,**{k:"sent" for k in keys}),False,lambda _: {},dt.date(2026,12,6))[0]
  assert sar_verified_notice(before,False,lambda _: {"url":SAR_DART,"body":"공급계약 제목만"},dt.date(2026,12,6))[2]=="held_source_missing"
  assert not sar_verified_notice({},False,fake_read,dt.date(2026,12,6))[0]
  from space_launch_telegram_send import readable_messages,utf16_units
  parts=readable_messages(report_header()+"\n\n"+report+"\n")
  joined="\n".join(x[0] for x in parts)
  assert "334,972,727,272원" in joined and "9.14%" in joined
  assert "아래 링크 버튼" not in joined
  assert all(utf16_units(x[0])<=1000 for x in parts)
  assert any(e.get("url")==SAR_DART for _,ents in parts for e in ents if e.get("type")=="text_link")
  print("k_defense_space_watch_self_test=ok fallback=1 fail_closed=1 mixed_units=1 contract_dedup=1 readable=1")

def main()->int:
  if os.environ.get("K_DEFENSE_WATCH_SELF_TEST")=="1":
    self_test()
    return 0
  force=os.environ.get("FORCE_NOTIFY","").lower() in {"true","1","yes"}
  initial=not STATE.exists()
  state=load_state()
  seen=state["seen"]
  selections=[]
  statuses=[]
  failures=0
  successes=0
  across={}
  for topic in TOPICS:
    candidates={}
    for query in topic.queries:
      try:
        rows=google_rss(query)
        successes+=1
        for item in rows:
          if not classify(item,topic):continue
          date=dt.datetime.fromisoformat(item["time"])
          if NOW-date>MAX_AGE or date>NOW+dt.timedelta(minutes=20):continue
          k=key(topic,item)+"|"+item["publisher"].casefold()
          prev=candidates.get(k)
          if prev is None or official_class(item) and not official_class(prev):
            candidates[k]=item
      except Exception as exc:
        failures+=1
        statuses.append(f"{topic.code} 조회오류: {type(exc).__name__}: {str(exc)[:120]}")
    across[topic.code]=list(candidates.values())
    statuses.append(f"{topic.code}: 키워드 필터 적합 기사 {len(candidates)}건")

  if not successes:
    raise RuntimeError("모든 뉴스 조회 실패: 중복 상태와 알림은 보존")
  sar_report,sar_keys,sar_status=sar_verified_notice(seen,initial)
  if sar_report:
    selections.append(sar_report)
    for eid in sar_keys:seen[eid]=NOW.isoformat()
  held=0;duplicates=0;body_attempts=0
  for topic in TOPICS:
    peers=across[topic.code]
    chosen=[]
    for item in peers:
      # A known contract is handled exclusively by its verified disclosure
      # route, including when source validation is temporarily unavailable.
      if known_sar_contract(item) and (SAR_LEGACY_KEYS.intersection(seen) or SAR_EVENT_KEY in seen):
        duplicates+=1;continue
      confirmed,grade,related=judge(topic,item,peers)
      if not confirmed:continue
      eid=key(topic,item)
      if initial:
        seen[eid]=NOW.isoformat()
        continue
      pub=dt.datetime.fromisoformat(item["time"])
      if pub<NOW-RECENT:continue
      # An already-delivered matching article represents the same event;
      # aliases are not saved on mere discovery or a failed delivery.
      matching_peers=[p for p in peers if event_match(item,p)]
      aliases={eid}|{key(topic,p) for p in matching_peers}
      if aliases.intersection(seen) and not force:
        duplicates+=1;continue
      chosen.append((item,grade,related,aliases))
    chosen.sort(key=lambda t:t[0]["time"],reverse=True)
    emitted=0
    for item,grade,related,aliases in chosen:
      if emitted>=2:break
      if aliases.intersection(seen) and not force:
        duplicates+=1;continue
      # Read only selected sources, bound network load and preserve the
      # original feed discovery gate. Government claims need actual body.
      if body_attempts<10:
        item=recover_article(item);body_attempts+=1
      restored=[]
      for p in related:
        if body_attempts<10:p=recover_article(p);body_attempts+=1
        restored.append(p)
      if official_class(item) and item.get("access")!="발행처 기사 본문 일부 확인":
        held+=1;continue
      if any(official_class(p) and p.get("access")!="발행처 기사 본문 일부 확인" for p in restored):
        held+=1;continue
      if grade=="독립된 복수 보도(공식 계약 미확정)":
        grade="복수 매체 동일 사건 보도·공식 계약 원문 확인 전"
      selections.append(render(topic,item,grade,restored))
      for eid in aliases:seen[eid]=NOW.isoformat()
      emitted+=1

  # A baseline is one-time only. Never send historic news as new on startup.
  if initial:
    text=bootstrap_report()
  elif selections:
    text=report_header()+"\n\n"+"\n\n".join(selections)
  else:
    text=""

  ALERT.parent.mkdir(parents=True,exist_ok=True)
  if text:
    ALERT.write_text(text+"\n",encoding="utf-8")
  else:
    ALERT.unlink(missing_ok=True)

  PENDING.parent.mkdir(parents=True,exist_ok=True)
  state["updated_at"]=NOW.isoformat()
  if len(seen)>2400:
    state["seen"]=dict(sorted(seen.items(),key=lambda kv:kv[1],reverse=True)[:1800])
  PENDING.write_text(json.dumps(state,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
  STATUS.write_text("\n".join([
    "# 국내 국방우주·전력지원체계 감시",
    f"- 점검: {NOW.astimezone(KST).isoformat()}",
    f"- 조회 성공: {successes}, 실패: {failures}",
    f"- 알림: {('최초 기준선' if initial else str(len(selections))+'건')}",
    "- 정부 조직 결정은 정부 원문으로 확인; 기업 본계약은 공시 표·독립 보도로 별도 검증",
    "- 조회 판정: "+("일부 조회·검증 실패; 전체 신규 사건 부재로 단정하지 않음" if failures or held or sar_status=="held_source_missing" else "확인된 범위의 신규 사건 판정 완료"),
    f"- SAR 계약 정정: {sar_status}; 보류 {held}건; 중복 후보 제외 {duplicates}건; 본문 조회 {body_attempts}건",
    "- 기존 발송 기록 보존; 확인된 정정만 별도 사건 키로 관리",
    *("- "+x for x in statuses),
    ""
  ]),encoding="utf-8")
  print(f"k_defense_space_scan=ok news_queries_success={successes} alert={bool(text)} verified_events={len(selections)} sar_correction={sar_status} held={held} duplicates={duplicates}")
  return 0

if __name__=="__main__":
  raise SystemExit(main())
