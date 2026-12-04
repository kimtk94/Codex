// Subject-only task triage for the existing local unanswered-review queue.
// These are review hints, never evidence of a completed task or financial event.
export const MAIL_TASK_LABELS = Object.freeze({
 DEADLINE:"\uAE34\uAE09 \uAE30\uD55C", QUOTE:"\uACAC\uC801", SAMPLE:"\uC2DC\uB8CC/QC",
 ANALYSIS:"\uBD84\uC11D", DATA:"\uB370\uC774\uD130/\uBCF4\uACE0\uC11C",
 BILLING:"\uACB0\uC81C/\uC815\uC0B0", PROJECT:"\uACC4\uC57D/\uD504\uB85C\uC81D\uD2B8",
 MULTI_REVIEW:"\uBCF5\uD569 \uAC80\uD1A0", GENERAL:"\uC77C\uBC18 \uAC80\uD1A0"
});
const RULES = [
 ["DEADLINE", /(?:data deletion|deletion warning|(?:deadline|due date)\b|\uC0AD\uC81C\s*\uC608\uC815|\uB9C8\uAC10\s*\uC77C|\uAE30\uD55C)/i],
 ["QUOTE", /(?:\bquot(?:e|ation)s?\b|\bpricing\b|\uACAC\uC801|\uB2E8\uAC00)/i],
 ["SAMPLE", /(?:\bsamples?\s*(?:received|submission|shipment|qc|quality|requirements?)\b|\b(?:library|sample)\s+qc\b|\uC2DC\uB8CC|\uC0D8\uD50C|\uAC80\uCCB4)/i],
 ["ANALYSIS", /(?:\b(?:bioinformatics|bi analysis|data analysis|reanalysis|differential expression)\b|\uBD84\uC11D|\uC7AC\uBD84\uC11D)/i],
 ["DATA", /(?:\b(?:final report|report ready|data ready|data download|fastq|md5sum|raw data|hdd shipment)\b|\uB370\uC774\uD130|\uACB0\uACFC\s*\uBCF4\uACE0|\uB2E4\uC6B4\uB85C\uB4DC)/i],
 ["BILLING", /(?:\b(?:invoice|payment|statement confirmation|statement confirmed|statement ready|revised statement|refund)\b|\uC138\uAE08\uACC4\uC0B0\uC11C|\uAC70\uB798\uBA85\uC138\uC11C|\uACB0\uC81C|\uC785\uAE08|\uC815\uC0B0)/i],
 ["PROJECT", /(?:\b(?:sif|contract|purchase order|project status|project progress)\b|\uACC4\uC57D|\uBC1C\uC8FC|\uD504\uB85C\uC81D\uD2B8\s*\uC9C4\uD589)/i]
];
const PRIORITY = new Map(["P0","P1","P2","WATCH","OLD_REVIEW"].map((v,i)=>[v,i]));
const rank = v => PRIORITY.get(v) ?? PRIORITY.size;
const safeString = v => typeof v === "string" ? v : "";
export function classifyMailTask(mail) {
 const subject = safeString(mail?.subject).normalize("NFKC").slice(0,1000);
 const tags = RULES.filter(([,pattern])=>pattern.test(subject)).map(([type])=>type);
 const type = tags.length > 1 ? "MULTI_REVIEW" : tags[0] || "GENERAL";
 return {type,tags,source:"SUBJECT_ONLY",reviewOnly:true};
}
export function mailTaskCounts(rows) {
 const counts = Object.fromEntries(Object.keys(MAIL_TASK_LABELS).map(type=>[type,0]));
 for(const row of rows || []) counts[classifyMailTask(row).type]++;
 return counts;
}
function timestamp(value) {
 // The existing Sheets queue may use KST timestamps without an offset.
 // Never interpret a bare date/time using the browser's timezone.
 const s = safeString(value).trim();
 const match = s.match(/^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})(:\d{2}(?:\.\d{1,3})?)?$/);
 if (!match && !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}.*(?:Z|[+-]\d{2}:\d{2})$/i.test(s)) return null;
 const iso = match ? match[1]+"T"+match[2]+(match[3]||":00")+"+09:00" : s;
 const time = Date.parse(iso);
 return Number.isFinite(time) ? time : null;
}
export function sortMailTasks(rows, mode="PRIORITY_NEWEST") {
 if (mode === "SOURCE_ORDER") return [...rows];
 return [...rows].sort((a,b)=>{
   if(mode !== "NEWEST") {
     const d = rank(a.priority)-rank(b.priority);
     if(d) return d;
   }
   const ta=timestamp(a.received),tb=timestamp(b.received);
   if(ta===null && tb===null)return 0;
   if(ta===null)return 1;
   if(tb===null)return -1;
   return tb-ta;
 });
}

