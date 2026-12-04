import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {classifyMailTask,mailTaskCounts,sortMailTasks} from "../lib/css-mail-task-triage.mjs";
const mail=(subject,priority="P1",received="2026-12-04 10:00:00",role="TO")=>({subject,priority,received,role});
test("known bilingual categories and deadline hints",()=>{
  for(const [subject,type] of [
    ["Quotation request","QUOTE"],["\uACAC\uC801 \uC694\uCCAD","QUOTE"],["Sample QC","SAMPLE"],
    ["BI analysis","ANALYSIS"],["Data ready","DATA"],["Tax invoice issued","BILLING"],
    ["SIF received","PROJECT"],["Data deletion in 10 days","DEADLINE"],["hello","GENERAL"]]){
    assert.equal(classifyMailTask(mail(subject)).type,type);
  }
});
test("ambiguous subject stays a single multi-review candidate",()=>{
  const result=classifyMailTask(mail("Quotation and payment confirmation"));
  assert.equal(result.type,"MULTI_REVIEW");
  assert.deepEqual(result.tags,["QUOTE","BILLING"]);
  assert.equal(result.reviewOnly,true);
  assert.equal(result.source,"SUBJECT_ONLY");
});
test("no status or recipient changes; body is not used",()=>{
  const row={...mail("hello","P0",undefined,"CC_ONLY"),body:"Payment received",evidence:"UNVERIFIED"};
  const frozen=Object.freeze(row);
  assert.equal(classifyMailTask(frozen).type,"GENERAL");
  assert.equal(frozen.priority,"P0");
  assert.equal(frozen.role,"CC_ONLY");
  assert.equal(frozen.evidence,"UNVERIFIED");
});
test("count is exhaustive and does not double-count mixed candidates",()=>{
  const rows=[mail("Quote"),mail("Invoice"),mail("Quote invoice"),mail("hi")];
  const counts=mailTaskCounts(rows);
  assert.equal(Object.values(counts).reduce((a,b)=>a+b,0),rows.length);
  assert.equal(counts.MULTI_REVIEW,1);
});
test("newest respects source priority and KST times",()=>{
  const rows=[mail("A","P1","2026-12-04 11:00:00"),mail("B","P0","2026-12-03 10:00:00"),
    mail("C","P1","2026-12-04T03:00:00Z"),mail("D","P1","unknown")];
  assert.deepEqual(sortMailTasks(rows).map(x=>x.subject),["B","C","A","D"]);
  assert.deepEqual(sortMailTasks(rows,"NEWEST").map(x=>x.subject),["C","A","B","D"]);
  assert.deepEqual(sortMailTasks(rows,"SOURCE_ORDER"),rows);
  assert.equal(rows[0].subject,"A");
});
test("invalid dates and unknown priority do not create inferred urgency",()=>{
  const rows=[mail("unknown","OTHER","today"),mail("existing","OLD_REVIEW","invalid"),mail("old","P2","2026-12-01 12:00")];
  assert.deepEqual(sortMailTasks(rows).map(x=>x.subject),["old","existing","unknown"]);
});
test("local page uses triage and keeps explicit review confirmation",()=>{
  const page=readFileSync(new URL("../app/sales/mail/page.jsx",import.meta.url),"utf8");
  assert.match(page,/classifyMailTask/);
  assert.match(page,/sortMailTasks/);
  assert.match(page,/mailTaskFilter/);
  assert.match(page,/SUBJECT_ONLY/);
  assert.match(page,/data-testid="confirm-review-action"/);
});

