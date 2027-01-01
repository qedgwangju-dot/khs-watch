"""Energy-mix-specific chart renderer: quantitative axes only for verified numbers."""
from __future__ import annotations
import html, re, json, math, os
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

W=1080
INK="#142B3D"; SUB="#50687B"; BG="#F4F7FA"; BLUE="#27669C"; TEAL="#168A84"; RED="#B94A45"; GRAY="#E0E8EE"; WHITE="#FFFFFF"
FONT="/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
BOLD="/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"

def font(n,bold=False):
    p=BOLD if bold else FONT
    if Path(p).exists():return ImageFont.truetype(p,n,index=1)
    p="/usr/share/fonts/truetype/nanum/NanumGothic"+("Bold" if bold else "")+".ttf"
    if Path(p).exists():return ImageFont.truetype(p,n)
    raise RuntimeError("Korean chart font not installed")

def plain(t):
    return html.unescape(re.sub(r"<[^>]+>","",str(t))).strip()

class Canvas:
    def __init__(self):
        self.im=Image.new("RGB",(W,5000),BG);self.d=ImageDraw.Draw(self.im);self.y=48;self.bars=0;self.flows=0
    def txt(self,t,size=34,color=INK,bold=False,x=56,width=968,after=14):
        f=font(size,bold)
        for para in str(t).splitlines():
            line=""
            for c in para:
                if line and self.d.textlength(line+c,font=f)>width:
                    self.d.text((x,self.y),line,font=f,fill=color); self.y+=size+13;line=c
                else:line+=c
            if line:self.d.text((x,self.y),line,font=f,fill=color);self.y+=size+13
        self.y+=after
        if self.y>4800:raise ValueError("chart text overflows page")
    def gap(self,n=16):self.y+=n
    def title(self,t,tag="한국 전기본·전원믹스"):
        self.txt(tag,29,BLUE,True);self.txt(t,49,INK,True)
    def rule(self):
        self.d.line((56,self.y,1024,self.y),fill=GRAY,width=3);self.y+=24
    def bar(self,title,labels,vals,unit,colors=None,fmt=None):
        if len(vals)<2 or len(labels)!=len(vals) or not all(isinstance(x,(int,float)) and math.isfinite(x) and x>=0 for x in vals) or max(vals)<=0:
            raise ValueError("invalid comparable chart values")
        self.txt(title,34,INK,True)
        maximum=max(vals); fmt=fmt or (lambda x:f"{x:,.3f}".rstrip("0").rstrip("."))
        f=font(30); nfont=font(31,True)
        for i,(label,v) in enumerate(zip(labels,vals)):
            self.txt(label,28,SUB,False,after=3)
            y=self.y; self.d.rounded_rectangle((56,y,838,y+31),radius=11,fill=GRAY)
            if v>0:self.d.rounded_rectangle((56,y,56+max(2,round(782*v/maximum)),y+31),radius=10,fill=(colors or [BLUE]*len(vals))[i])
            s=fmt(v); self.d.text((1018-self.d.textlength(s,font=nfont),y-7),s,font=nfont,fill=INK)
            self.y+=48
        self.txt("단위: "+unit+" | 막대는 0부터 비교",25,SUB,after=8)
        self.bars+=1
    def ratio(self,title,value):
        if not 0<=value<=100:raise ValueError("ratio outside 0..100")
        self.txt(title,34,INK,True)
        y=self.y
        self.d.rounded_rectangle((56,y,1024,y+48),radius=14,fill=GRAY)
        self.d.rounded_rectangle((56,y,56+round(968*value/100),y+48),radius=14,fill=TEAL)
        self.y+=66;self.txt(f"약 {value:.1f}% 선정 기준 / {100-value:.1f}% 비선정 기준",33,INK,True)
        self.txt("적격 응찰용량 기준 계산 | 실제 낙찰 결과 아님",25,SUB)
        self.bars+=1
    def flow(self,title,steps):
        self.txt(title,34,INK,True)
        for i,s in enumerate(steps):
            self.txt(("↓  " if i else "현재  ")+str(s),31,TEAL if not i else SUB,bold=not i,after=4)
        self.flows+=1
    def save(self,path,required=False):
        self.gap(30);self.txt("공식자료와 원문에서 확인한 값만 표시 · 수치 미확인은 별도 표기",24,SUB,width=968)
        if required and not self.bars:raise ValueError("comparable data without a numerical chart")
        if not (self.bars or self.flows):raise ValueError("text-only image forbidden")
        if self.y>4800:raise ValueError("image clipping")
        self.im.crop((0,0,W,self.y+20)).save(path,format="PNG",optimize=True)
        with Image.open(path) as im:
            im.verify()
        print(f"energy_visual_quality=pass numeric_charts={self.bars} flow_charts={self.flows} path={path}")
        return {"path":str(path),"bars":self.bars,"flows":self.flows}

def solar_pages(row,prefix):
    f=row["_solar_facts"];out=[]
    if "vintage" not in f:return []
    c=Canvas();c.title("태양광 장기계약 마지막 RPS 입찰");c.txt("공고 확정 · 낙찰 및 공급계약은 아직",30,TEAL,True)
    pr=f.get("prior");p=f["price"]
    if pr:
        delta=p-pr["price"]
        c.txt(f"{pr['price']:.3f} → {p:.3f}원/kWh",46,INK,True)
        c.txt(f"↓ {abs(delta):.3f}원 ({delta/pr['price']*100:+.2f}%)" if delta<0 else f"변화 {delta:+.3f}원 ({delta/pr['price']*100:+.2f}%)",37,RED if delta<0 else TEAL,True)
        c.bar("신규 설비 입찰 상한가격",["2026년 1차","2026년 2차"],[pr["price"],p],"원/kWh",[BLUE,TEAL],lambda x:f"{x:.3f}")
        c.txt(f"공고용량 약 {pr['capacity']:,.0f}MW → 상한 없음",37,TEAL,True)
    else:c.txt(f"{p:.3f}원/kWh | 1차 비교 원문 재확인 전",43,INK,True)
    c.rule();c.ratio(f"적격 응찰 경쟁률 {f['ratio']:g} : 1",100/f["ratio"])
    c.bar("제출서류 간소화",["기존","신규"],[f["old_docs"],f["new_docs"]],"종",[BLUE,TEAL])
    c.txt(f"{(f['new_docs']/f['old_docs']-1)*100:+.1f}% 감소",35,TEAL,True)
    c.txt("선정사업자는 장기 가격 안정성을 확보할 수 있지만 전력망 연결·실제 계약·발전 실적은 아직 별도 확인.",30,SUB)
    c.txt("출처: 기후에너지환경부 2026.12.9 공고 / 2026.7.16 1차 공고(조회 성공 시)",24,SUB)
    out.append(c.save(str(prefix)+"_1.png",True))
    c=Canvas();c.title("준공연도별 상한가와 모듈 우대")
    c.bar("기존 설비 준공연도별 상한가격",["2017년 및 이전","2018년","2019년","2020년","2021~2026년"],f["vintage"],"원/kWh",fmt=lambda x:f"{x:.3f}")
    c.rule();c.bar("탄소검증모듈 우대가격",["1등급","2등급"],[f["premium1"],f["premium2"]],"원/kWh",[TEAL,BLUE])
    c.txt("선정가격에 추가 · 1차와 동일 · 상한가와 낙찰가 혼동 금지",27,SUB)
    c.txt(f"신규 {f['term']:g}년 / 기존은 운영기간 차감",36,INK,True)
    c.flow("제도 및 사업 일정",["2026.12.9 마지막 RPS 공고","2026.12.16 설명회 "+f.get("briefing_time",""),"접수 마감 "+f.get("deadline","공식 시스템 재확인 전"),"2027~2029 매년 계약 전환시장","2029.12.31 REC 현물시장 종료"])
    c.txt("위험: 경쟁 입찰 단가 하락·계통 접속/출력제어·자금조달. 다음 확인: 적격 응찰 MW, 선정 MW·가격, 계약·착공.",30,SUB)
    c.txt("출처: 기후에너지환경부 2026.12.9 / 한국에너지공단",24,SUB)
    out.append(c.save(str(prefix)+"_2.png",True))
    return out

UNIT=r"(?:GW|MW|TWh|GWh|MWh|%|원/kWh|억원|조원|개월|종|기)"
def verified_pairs(report,body):
    """Only explicit before/after numbers, with same unit and both values
    present in the directly read source. Never infer missing units/dates."""
    out=[]; src=re.sub(r"\s+|,","",body.lower())
    for line in plain(report).splitlines():
        if not any(x in line for x in ("→","에서")):continue
        for m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*("+UNIT+r")?\s*(?:→|에서)\s*(\d[\d,]*(?:\.\d+)?)\s*("+UNIT+r")",line,re.I):
            a,ua,b,ub=m.groups();ua=ua or ub
            if ua.lower()!=ub.lower():continue
            aa_text=re.escape(a.replace(",",""))
            bb_text=re.escape(b.replace(",",""))
            unit=re.escape(ub.lower())
            if not re.search(r"(?<![\d.])"+aa_text+r"(?:"+unit+r")?(?:→|에서|대비)"+bb_text+unit+r"(?![\d.])",src):
                continue
            aa,bb=float(a.replace(",","")),float(b.replace(",",""))
            if aa==bb or not max(aa,bb):continue
            label=line[:m.start()].strip("• ：: ")
            out.append((label[-35:] or "원문 비교",aa,bb,ub))
    return list(dict.fromkeys(out))[:4]

def generic_page(row,report,prefix,checkpoint):
    body=str(row.get("_original_body") or "")
    c=Canvas();c.title(plain(row.get("title","전원믹스 정책 변화")))
    c.txt("현재 단계 | "+str(row.get("plan_stage") or "확인 중"),32,TEAL,True)
    pairs=verified_pairs(report,body)
    for label,a,b,u in pairs:
        c.bar(label,["기존","신규"],[a,b],u,[BLUE,TEAL])
        c.txt(f"{b-a:+g}{u} | {(b/a-1)*100:+.1f}%" if a else f"신규 발생 {b:g}{u}",32,TEAL if b>=a else RED,True)
    # Actual same-unit component capacities, only when labels and values exist
    # in the same original source and no explicit comparison was extracted.
    if not pairs and body:
        components={}
        for m in re.finditer(r"(태양광|해상풍력|육상풍력)\s*(?:발전|설비|용량|은|는|을|를)?\s*(\d+(?:\.\d+)?)\s*GW",body,re.I):
            components[m[1]]=float(m[2])
        if len(components)>=2:c.bar("원문에 명시된 발전원별 용량",list(components),list(components.values()),"GW")
    f=row.get("_solar_facts") or {}
    groups={}
    for label,value in f.get("metrics",{}).items():
        m=re.search(r"\(([^)]+)\)$",label)
        if m:groups.setdefault(m[1],[]).append((label[:m.start()].strip(),value))
        else:c.txt(f"{label} {value:g}",38,INK,True)
    for unit,items in groups.items():
        if len(items)>=2 and max(value for _,value in items)>0:
            c.bar("공식 입찰 지표 비교",[x[0] for x in items],[x[1] for x in items],unit)
        else:
            for label,value in items:c.txt(f"{label}: {value:g} {unit}",38,INK,True)
    if not c.bars:c.txt("동일 기준 비교 수치가 확인되지 않아 임의 막대·증감률은 만들지 않음.",27,SUB)
    c.rule();c.flow("정책·사업 확인 경로",[str(row.get("plan_stage") or "원문 확인"),"다음 확인: "+str(checkpoint),"실제 계약·발주·전원 인가·가동 여부 확인"])
    c.txt("경제·산업 영향: 계획과 실제 발주·매출을 구분. 정책 일정이나 가격·물량 변경이 확인될 때 투자 가시성이 달라짐.",30,SUB)
    c.txt("원문 게시일: "+str((row.get("_timeline_evidence") or {}).get("published","미확인"))[:10]+" | "+str(row.get("publisher","출처 미확인")),25,SUB)
    return [c.save(str(prefix)+"_1.png",bool(pairs))]

def plan_policy_page(row,prefix):
    f=row["_plan_policy"];c=Canvas()
    if f["kind"]=="jan-gas":
        c.title("가스공사 전원믹스 역할 제안")
        c.txt("2026.12.31 발언 | 정부안 반영 미확인",39,TEAL,True)
        c.flow("제안된 역할 분담",["원전: 기저전원, 출력 조정 제약","재생에너지: 확대, 기상에 따른 변동","가스발전: 빠른 기동·출력 조정으로 보완"])
        c.rule();c.txt("신규 LNG 발전용량·비중·발주 미확정",35,RED,True)
        c.flow("다음 확인",["12차 전기본 정부안","가스발전 설비량·유연성 보상","실제 발주·계통 접속"])
        c.txt("고립계통·전력수요 변동에 대응하자는 정책 건의. 실제 발전량 확대를 보장하지 않음.",30,SUB)
    elif f["kind"]=="coal-workforce":
        c.title("석탄발전 고용안정 협약")
        c.txt("2026.12.30 업무협약 체결",42,TEAL,True)
        c.bar("협력기관 구성 (중앙부처·지방관서 별도)",["발전공기업","노동부 산하기관"],[5,6],"개 기관",[BLUE,TEAL])
        c.txt("2027년 7기 폐지 / 2040년까지 총 60기 (기존 로드맵)",34,INK,True)
        c.flow("실행 절차",["폐지 일정 사전 안내","고용정보 구축·공동 재배치","직무훈련·재취업·창업 지원","2027년 9월 특별법 시행 예정"])
        c.txt("협약 체결은 지원체계 마련 단계. 대체 발전설비 발주·보상액 확정과 구분.",30,SUB)
    elif f["kind"]=="jan-minister":
        c.title("2027년 전원믹스 추진 방향")
        c.txt("장관 신년사 | 정부안 미확정",39,TEAL,True)
        c.flow("실행 방향",["원전·재생에너지 조화","2027년 GW급 해상풍력 착공 추진","변전소 건설기간 단축·민간 활용","정부안 및 프로젝트별 발주 확인"])
        if f.get("ev_budget_verified"):
            c.bar("전기차 재정지원 물량(기존 확정 예산)",["2026년","2027년"],[30,43],"만 대",[BLUE,TEAL])
            c.txt("+13만 대 (+43.3%) | 12월 2일 확정",30,TEAL,True)
        if f.get("coal_annual_verified"):c.txt("2027년 석탄 7기 폐지 일정 (기존 로드맵)",31,SUB)
        c.txt("원전 기수·해상풍력 개별 용량·전력망 발주 미확정.",30,SUB)
    elif f["kind"]=="schedule":
        c.title("12차 전기본 일정 정정")
        c.txt("정부안 목표 | 2027년 1월 초·중순",44,RED,True)
        c.txt("12월 17일 장관 발표 · 이미 공개된 정부안 아님",31,TEAL,True)
        if f.get("ranges"):
            a,b=f["ranges"]
            c.bar("2040년 전력소비량 잠정 전망 하단",["2026년 4월","2026년 8월"],[a[0],b[0]],"TWh",[BLUE,TEAL],lambda x:f"{x:.1f}")
            c.bar("2040년 전력소비량 잠정 전망 상단",["2026년 4월","2026년 8월"],[a[1],b[1]],"TWh",[BLUE,TEAL],lambda x:f"{x:.1f}")
            c.txt(f"↑ {b[0]-a[0]:.1f}~{b[1]-a[1]:.1f}TWh 범위 끝점 증가",32,TEAL,True)
            c.txt("12월 27일 보도에 나온 과거 잠정치 · 최종 수요 재산정 전",26,SUB)
        c.flow("향후 절차",["정부안 마련 목표","공청회·국회 보고 등","전력정책심의위원회 심의·최종 확정","발전원별 투자계획·송변전 후속 계획"])
        c.txt("위험: 수요 재산정·원전 기수·대체전원·송변전 발주 지연. 기존 계약 취소 확정 아님.",31,SUB)
    elif f["kind"]=="nuclear":
        c.title("원전 공론화 권고안 제출")
        c.txt("319명 숙의 · 750TWh 조건부 기준",37,TEAL,True)
        c.bar("권고 범위의 하한·상한 (상한 미포함)",["750TWh 이상 하한","750TWh 이상 상한","750TWh 미만 중심 하한","750TWh 미만 중심 상한"],[30,50,30,40],"%",[BLUE,BLUE,TEAL,TEAL])
        c.txt("750TWh 미만에서는 30% 미만도 함께 검토.",33,SUB)
        c.flow("확인 단계",["권고안 제출(12월 17일)","정부안 반영 내용","최종 전기본 및 신규 기수"])
        c.txt("발전량 비중과 설비용량·신규 원전 수는 다름.",30,SUB)
    elif f["kind"] in ("future-schedule","release-draft","release-final"):
        c.title(str(row.get("title")))
        c.txt(f.get("target",str(row.get("plan_stage"))),44,TEAL,True)
        c.flow("확인된 정책 단계",["원문 확인","정부안·최종 의결 상태 구분","전원별 세부 수치·송변전계획·발주 확인"])
        c.txt("확인된 비교 수치가 없으면 임의 추세나 용량을 만들지 않음.",30,SUB)
    else:
        c.title("석탄발전 폐지·지원 로드맵")
        c.txt("39기 → 60기 | +21기",48,TEAL,True)
        c.bar("기존 계획 대비 폐지 목표",["기존 11차 전기본(~2038)","정부 로드맵(~2040)"],[f["previous"],f["total"]],"기",[BLUE,TEAL])
        c.bar("기간별 폐지·전환 대상",["2027~2032","2033~2037","2038~2040"],f["periods"],"기")
        c.txt("최대 9기는 마지막 21기에 포함되는 비상 예비전원 지정 계획.",32,SUB)
        c.flow("다음 확인",["정부 로드맵","발전기별 폐지 및 대체전원 확정","입법·재원·실제 발주"])
        c.txt("LNG·양수·ESS 전환 방향과 실제 계약·준공 시점은 별도.",30,SUB)
    c.txt("정책 원문 발표일: "+f["event_day"],25,SUB)
    return [c.save(str(prefix)+"_1.png",f["kind"] in ("nuclear","coal","coal-workforce") or bool(f.get("ranges")) or bool(f.get("ev_budget_verified")))]

def render(row,report,prefix,checkpoint):
    prefix=Path(prefix);prefix.parent.mkdir(parents=True,exist_ok=True)
    if row.get("_plan_policy"):return plan_policy_page(row,prefix)
    if row.get("_solar_facts",{}).get("vintage"):return solar_pages(row,prefix)
    return generic_page(row,report,prefix,checkpoint)
