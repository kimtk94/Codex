"""Standalone private HTML view. No external scripts, analytics, remote assets or raw contact fields."""
import argparse,csv,html,json,re,unittest
from pathlib import Path
from urllib.parse import urlparse
from g2b_dashboard import load,read

LABELS={
"production_evidence":"생산 명시","analysis_candidate":"분석 후보",
"territory_confirmation_required":"담당 확인","amount_or_duplicate_review":"금액·중복 검토",
"outside_core_service_review":"비핵심 서비스 검토","excluded_from_user_sales":"영업 제외",
"open_or_due_today":"마감일상 접수 가능","historical":"과거 공고","award_observed":"낙찰 확인","unknown_deadline":"마감일 미확인",
"candidate_review_required":"원문 검토 필요","review_candidates":"추출 후보 검토","review_text_or_format":"본문·형식 확인","no_matching_fields":"일치 표현 없음",
"quantity":"수량","restriction":"제한조건","platform":"장비·플랫폼","sequencing_depth":"데이터 용량","read_length":"Read Length",
"genomics_unresolved":"유전체 (세부 확인 필요)","transcriptomics":"전사체","single_cell_nucleus":"Single Cell / Nucleus",
"spatial_single_cell_combined":"Spatial + Single Cell","spatial":"Spatial","long_read":"Long-read",
"proteomics":"Proteomics","metabolomics":"Metabolomics","proteome_metabolome_combined":"Proteomics + Metabolomics",
"proteome_metabolome_immune_combined":"Proteomics + Metabolomics + 면역 프로파일",
"microbiome":"Microbiome","genotyping_array":"Genotyping array","sanger_oligo":"Sanger / Oligo",
"sequencing_unresolved":"시퀀싱 (세부 확인 필요)","unresolved":"미분류","title":"공고 제목","document_review":"원문 검토",
"unit_or_placeholder":"단가·특수 금액","review_duplicate":"중복 검토","notice_budget":"공고 배정예산",
"specification_missing":"과업 근거 부족","duplicate_review":"중복 검토","amount_basis_unresolved":"금액 기준 미확인","quantity_unverified":"수량 미확정"
}
def esc(x):return html.escape(str(x if x is not None else ""),quote=True)
def lab(x):return LABELS.get(x,x)
def integer(x):
    try:return int(x)
    except (TypeError,ValueError):return 0
def num(x):return f"{integer(x):,}"
def krw(x):return f"{integer(x)/100000000:,.2f}억 원"
def official(url):
    try:
        p=urlparse(url)
        return p.scheme=="https" and p.hostname in ("www.g2b.go.kr","g2b.go.kr") and not p.username and not p.password and p.port in (None,443)
    except ValueError:return False
def link(url):
    return '<a rel="noopener noreferrer" target="_blank" href="'+esc(url)+'">원공고</a>' if official(url) else "—"
def table(headers,rows,ident):
    if not re.fullmatch("[a-z0-9-]+",ident):raise ValueError("invalid table id")
    # Every cell is already escaped by its constructor. No dynamic innerHTML.
    h="".join("<th scope='col'>"+esc(x)+"</th>" for x in headers)
    b="".join("<tr>"+"".join("<td>"+x+"</td>" for x in row)+"</tr>" for row in rows)
    return f'<div class="table-wrap"><table id="{ident}"><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table></div>'
def bars(rows,field="group",value="gross_award_krw"):
    largest=max([integer(x[value]) for x in rows]+[1])
    body=[]
    for r in rows:
        v=integer(r[value]); width=max(0,min(100,v/largest*100))
        body.append('<div class="bar-item"><div class="bar-label"><span>'+esc(lab(r[field]))+'</span><strong>'+esc(krw(v))+'</strong></div><div class="track"><div class="fill" style="width:'+f"{width:.3f}"+'%"></div></div><small>'+esc(num(r.get("award_lots",0)))+'건 · 검토 금액 '+esc(krw(r.get("flagged_krw",0)))+'</small></div>')
    return "".join(body)
def render(m,companies,agencies,services,opportunities,repeats,docs):
    card=lambda label,value,sub: '<div class="kpi"><div>'+esc(label)+'</div><strong>'+esc(value)+'</strong><small>'+esc(sub)+'</small></div>'
    cards="".join([
      card("고유 입찰공고",num(m["distinct_notices"])+"건","정정 이력 "+num(m["notice_versions"])+"개"),
      card("낙찰 반환",num(m["returned_award_rows"])+"건","정확 일치 "+num(m["exact_award_matches"])+"건"),
      card("선별 낙찰 총액",krw(m["gross_screened_award_krw"]),"계약금액 또는 시장 총액이 아님"),
      card("중복·특수 금액 검토",krw(m["flagged_award_krw"]),"별도 확인이 필요한 낙찰"),
      card("과업 문서",num(m["documents_processed"])+"개","자동 확정 없음"),
      card("추가 낙찰 조회",num(m["award_queue_eligible"])+"건","미조회·재조회 대상")
    ])
    cov=[]
    for r in m["annual_coverage"]:
        p=max(0,min(100,float(r["coverage_percent"])))
        cov.append("<div class='bar-item'><div class='bar-label'><span>"+esc(r["year"])+"년</span><strong>"+f"{p:.2f}%"+'</strong></div><div class="track"><div class="fill" style="width:'+f"{p:.3f}"+'%"></div></div><small>'+esc(num(r["completed_date_term_units"]))+" / "+esc(num(r["target_date_term_units"]))+" 날짜·검색어 단위</small></div>")
    # No contact data, company business IDs or raw document snippets are exposed.
    opp=table(["기관","사업명","기술","검토 상태","마감일","배정예산","점수","출처"],[
      [esc(r["agency"]),esc(r["title"]),esc(lab(r["technology"])),esc(lab(r["review_status"])),esc(r["deadline"]),esc(krw(r["notice_budget_krw"])),esc(r["review_score"]),link(r.get("source_url",""))] for r in opportunities],"opportunities")
    rep=table(["기관","과거 사업","후속 사업","유사도","출처"],[[esc(r["agency"]),esc(r["older_title"]),esc(r["newer_title"]),esc(f'{float(r["title_similarity"]):.3f}'),link(r.get("source_url",""))] for r in repeats],"recurrence")
    doc=table(["기관","사업명","본문 추출 상태","수량 표현 수","검토 후보","출처"],[
      [esc(r["agency"]),esc(r["title"]),esc(lab(r["review_state"])),esc(r["distinct_quantity_expressions"]),esc(" / ".join(str(lab(k))+" "+str(v) for k,v in r["candidate_fields"].items())),link(r.get("source_url",""))] for r in docs],"documents")
    def ranking(rows,id):
        return table(["구분","낙찰 건수","낙찰금액","검토 금액"],[[esc(lab(r["group"])),esc(num(r["award_lots"])),esc(krw(r["gross_award_krw"])),esc(krw(r["flagged_krw"]))] for r in rows],id)
    return """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; object-src 'none'">
<title>G2B Procurement Intelligence</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f5f9;color:#14243b;font:14px/1.55 system-ui,'Malgun Gothic',sans-serif}header{padding:30px 5%;background:#132945;color:white}header h1{margin:0;font-size:28px;letter-spacing:-.7px}header p{margin:6px 0;color:#c9d9ea}main{max-width:1500px;margin:auto;padding:24px 4% 40px}h2{font-size:19px;margin:0 0 14px}h3{font-size:15px;margin:16px 0 8px}.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin-bottom:20px}.kpi,section{background:white;border:1px solid #dce3eb;border-radius:10px;padding:17px}.kpi strong{display:block;font-size:26px;margin:7px 0}.kpi small,small{color:#536477}.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:15px}section{margin-bottom:18px}nav{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:20px}nav a{color:#184a80;background:#e8eef6;padding:7px 12px;border-radius:5px;text-decoration:none}a{color:#1b528f}a:hover{text-decoration:underline}.bar-item{margin:12px 0}.bar-label{display:flex;justify-content:space-between;gap:10px}.track{background:#e8edf3;height:8px;border-radius:4px;overflow:hidden;margin:5px 0}.fill{background:#287a83;height:100%;border-radius:4px}.table-wrap{max-height:460px;overflow:auto;border:1px solid #e4e8ed;border-radius:6px}table{border-collapse:collapse;width:100%;min-width:520px}th,td{padding:9px 10px;text-align:left;border-bottom:1px solid #e5eaf0;vertical-align:top}th{position:sticky;top:0;background:#e9eff6;z-index:1}tr:nth-child(even){background:#f8fafc}input{width:min(420px,100%);padding:10px 12px;border:1px solid #aab9ca;border-radius:5px;margin:5px 0 12px}button{padding:8px 12px;border:1px solid #b5c4d5;background:white;border-radius:5px;cursor:pointer}footer{color:#536477}p.note{color:#526477;font-size:13px}details summary{cursor:pointer;font-weight:600;margin:10px 0} @media print{body{background:white}nav,input,button{display:none}.table-wrap{max-height:none;overflow:visible}section{break-inside:auto}.kpi{break-inside:avoid}header{color:#14243b;background:white}header p{color:#536477}}
</style></head><body><header><h1>나라장터 Procurement Intelligence</h1><p>Novogene Korea · 내부 검토용 · 기준일 """+esc(m["as_of"])+"""</p></header><main>
<nav><a href="#overview">수집 현황</a><a href="#vendors">경쟁사</a><a href="#market">수요기관·기술</a><a href="#sales">영업 검토</a><a href="#repeat">반복 발주</a><a href="#spec">과업 문서</a></nav>
<div class="kpis">"""+cards+"""</div>
<section id="overview"><h2>수집 범위</h2><p class="note">기본 검색어의 날짜별 조회 완료율이며, 전체 시장 포착률은 아닙니다.</p>"""+''.join(cov)+"""</section>
<section id="vendors"><h2>경쟁사별 낙찰 실적</h2>"""+bars(companies[:10])+"""<details><summary>전체 업체 목록</summary>"""+ranking(companies,"companies")+"""</details></section>
<div class="cols"><section id="market"><h2>수요기관별 낙찰 실적</h2>"""+bars(agencies[:10])+"""<details><summary>전체 기관</summary>"""+ranking(agencies,"agencies")+"""</details></section>
<section><h2>기술별 낙찰 실적</h2>"""+bars(services[:10])+"""<details><summary>전체 기술</summary>"""+ranking(services,"services")+"""</details></section></div>
<section id="sales"><h2>영업 검토 목록</h2><p class="note">담당 미확정은 자동 배정하지 않습니다. 마감일상 접수 가능은 실시간 입찰 상태 확인이 필요합니다. 제외 고객과 비핵심 서비스도 검토 상태를 명시합니다.</p><label>기관·사업명·기술·상태 검색 <input data-filter="opportunities" placeholder="예: Spatial, 담당 확인"></label>"""+opp+"""</section>
<section id="repeat"><h2>연도 간 유사 발주</h2><p class="note">제목 유사성에 따른 후보이며 후속 발주를 확정하거나 예측하지 않습니다.</p><label>검색 <input data-filter="recurrence" placeholder="기관 또는 사업명"></label>"""+rep+"""</section>
<section id="spec"><h2>과업지시서 원문 검토</h2><p class="note">표의 수량 표현 수는 실제 검체 수가 아닙니다. 페이지별 검토 자료는 같은 스냅샷의 analysis/spec_review에 있습니다.</p><label>검색 <input data-filter="documents" placeholder="기관 또는 사업명"></label>"""+doc+"""</section>
<footer>원본 공고·낙찰 자료와 대조 완료된 집계만 표시합니다. 낙찰 총액은 최종 계약금액 또는 전체 시장 규모가 아닙니다. HTML은 Drive에서 다운로드 후 브라우저로 열어 사용합니다. 파일은 외부로 데이터를 전송하지 않습니다.</footer></main>
<script>document.querySelectorAll('input[data-filter]').forEach(function(input){input.addEventListener('input',function(){var q=input.value.toLocaleLowerCase();document.querySelectorAll('#'+input.dataset.filter+' tbody tr').forEach(function(row){row.hidden=!row.textContent.toLocaleLowerCase().includes(q);});});});</script></body></html>"""
def make(work):
    d=work/"analysis/dashboard"
    m=load(d/"dashboard.json")
    companies=read(d/"company_awards.csv");agencies=read(d/"agency_awards.csv");services=read(d/"primary_service_awards.csv")
    o=read(work/"analysis/opportunities/review_queue.csv");r=read(work/"analysis/commercial_review/repeat_similarity_review.csv");docs=load(work/"analysis/spec_review/document_queue.json")
    for rr in (companies,agencies,services):
        if sum(integer(x["gross_award_krw"]) for x in rr)!=m["gross_screened_award_krw"]:raise ValueError("view amount mismatch")
    if len(docs)!=m["documents_processed"] or len(o)!=sum(m["opportunity_review"].values()) or len(r)!=m["historical_similarity_pairs"]:raise ValueError("view row mismatch")
    text=render(m,companies,agencies,services,o,r,docs)
    (d/"dashboard.html").write_text(text,encoding="utf-8")
    return {"file":"analysis/dashboard/dashboard.html","opportunities":len(o),"documents":len(docs),"repeat_pairs":len(r),"bytes":len(text.encode("utf-8"))}
class Tests(unittest.TestCase):
    def test_links(self):
        self.assertTrue(official("https://www.g2b.go.kr/link/PNPE027_01/single/?bidPbancNo=R1"))
        for x in ("javascript:alert(1)","https://www.g2b.go.kr.evil.invalid","https://evil@www.g2b.go.kr","http://www.g2b.go.kr"):
            self.assertFalse(official(x))
    def test_escape(self):
        self.assertEqual(esc("<script>"),"&lt;script&gt;")
        self.assertNotIn("javascript:",link("javascript:alert(1)"))
    def test_view(self):
        m={"as_of":"2026-12-09","distinct_notices":1,"notice_versions":1,"returned_award_rows":0,"exact_award_matches":0,"gross_screened_award_krw":0,"flagged_award_krw":0,"documents_processed":0,"award_queue_eligible":0,"annual_coverage":[]}
        h=render(m,[],[],[],[],[],[])
        self.assertIn('id="opportunities"',h);self.assertIn("default-src 'none'",h)
        self.assertNotIn("src=",h)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--work",type=Path);p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.work:p.error("verified workspace required")
    print(json.dumps(make(a.work),ensure_ascii=True));return 0
if __name__=="__main__":raise SystemExit(main())
