#!/usr/bin/env python3
"""Read-only reconciliation of Feishu project flags and issued CSS invoices.

Writes only the two existing derived QC/detail tabs. Project-level outstanding flags do not prove an
invoice remains unpaid. No payments are marked settled without bank evidence.
"""
import datetime as dt
import json
import os
import re
import sys
import urllib.parse
from collections import Counter
from google.oauth2 import service_account
from google.auth.transport.requests import AuthorizedSession

SHEET = os.getenv("SFDC_UNIFIED_SHEET_ID", "1Fo0Tc6PQ3Ek0-33lmegScM_z8ST-ShUYQ0K3kD4PqnI")
TITLE = "Payment Reconciliation QC"
DETAIL_TITLE = "Payment Invoice Match Detail"
SOURCE_INVOICE = "Payment & Tax Invoice"
SOURCE_FEISHU = "Feishu Project Status"
BRIDGE = "Project ID Bridge Verified"
KST = dt.timezone(dt.timedelta(hours=9))

def norm(value):
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())

def invoice_scope_coverage(css, derived):
    """Report exact trimmed ID set coverage; not authority or paid evidence."""
    def collect(rows, index, header):
        if not rows or len(rows[0]) <= index or rows[0][index] != header:
            raise RuntimeError("QC_INVOICE_SCOPE_HEADER_CHANGED")
        values = []
        blank = 0
        for row in rows[1:]:
            if not any(str(v if v is not None else "").strip() for v in row):
                continue
            key = str(row[index] if len(row) > index and row[index] is not None else "").strip()
            if key:
                values.append(key)
            else:
                blank += 1
        return set(values), len(values) - len(set(values)), blank
    source, source_dup, source_blank = collect(css, 2, "invoice_number")
    target, target_dup, target_blank = collect(derived, 0, "Invoice Number")
    missing, extra = len(source - target), len(target - source)
    clean = bool(source and target) and not any((missing, extra, source_dup, target_dup,
                                                source_blank, target_blank))
    return {"state": "EXACT_SCOPE_MATCH_ONLY" if clean else "SCOPE_REVIEW",
            "css_ids": len(source), "derived_ids": len(target),
            "matched": len(source & target), "css_only": missing, "derived_only": extra,
            "css_duplicate_rows": source_dup, "derived_duplicate_rows": target_dup,
            "css_blank_ids": source_blank, "derived_blank_ids": target_blank,
            "paid_verified": False, "financial_authority_verified": False}


INVOICE_PRESERVE_SPECS = {
    "CSS Tax Invoices": ("N", ("invoice_number","project_id","issued_at","amount_krw")),
    "Quote Invoice Ledger": ("V", ("Invoice Number","AMEA Project / Quote ID","Invoice Issued KST","Invoice Amount KRW")),
    "Payment & Tax Invoice": ("P", ("Invoice Number","AMEA Project ID","Invoice Date","Invoice Amount (KRW)")),
    "Quotation Invoice Match": ("J", ("invoice_number","matched_project_id","issued_at","amount_krw")),
    "Revenue Invoice Base": ("R", ("Invoice No","AMEA ID","Issued At","Revenue KRW (Tax Invoice)",
                                  "Net Revenue KRW (VAT excl; per invoice)")),
}


def preservation_krw(raw):
    """Strict integer KRW (optional exact suffix), not permissive currency extraction."""
    value=str(raw if raw is not None else "").strip()
    if not re.fullmatch(r"-?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.0+)?(?: KRW)?",value):
        return None
    return int(value.removesuffix(" KRW").replace(",","").split(".")[0])


def preservation_day(raw):
    value=str(raw if raw is not None else "").strip()
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[ T][0-9]{2}:[0-9]{2}:[0-9]{2}(?: KST|\+09:00)?)?",value):
        return None
    try:
        return dt.datetime.fromisoformat(value.removesuffix(" KST")).date()
    except ValueError:
        return None


def invoice_preservation_preview(tables):
    """Exact-document, gross/date/project retention contract; no proposed writes."""
    if set(tables)!=set(INVOICE_PRESERVE_SPECS):
        raise RuntimeError("QC_PRESERVE_SOURCE_SET")
    indexes={}
    for name,(_,columns) in INVOICE_PRESERVE_SPECS.items():
        rows=tables[name]
        if not rows or any(rows[0].count(k)!=1 for k in columns):
            raise RuntimeError("QC_PRESERVE_SCHEMA")
        pos=[rows[0].index(k) for k in columns]
        index={}
        for row in rows[1:]:
            if not any(str(v if v is not None else "").strip() for v in row):
                continue
            vals=[str(row[i] if i<len(row) and row[i] is not None else "").strip() for i in pos]
            if not vals[0] or vals[0] in index:
                raise RuntimeError("QC_PRESERVE_DOCUMENT_KEY")
            index[vals[0]]=vals[1:]
        indexes[name]=index
    css,ledger,payment,match,revenue=[indexes[k] for k in INVOICE_PRESERVE_SPECS]
    if not css:
        raise RuntimeError("QC_PRESERVE_EMPTY_SOURCE")
    counts=Counter()
    gross=Counter()
    for inv,(project,issued,amount) in css.items():
        g=preservation_krw(amount)
        d=preservation_day(issued)
        if g is None or not project or d is None:
            counts["SOURCE_CORE_REVIEW"]+=1
            continue
        gross["source"]+=g
        copies=[x.get(inv) for x in (ledger,payment,match)]
        r=revenue.get(inv)
        net=preservation_krw(r[3]) if r else None
        # Exact integer arithmetic; tolerance one KRW in net amount.
        revenue_ok=(r is not None and preservation_krw(r[2])==g
                    and net is not None and abs(11*net-10*g)<=11)
        counts["REVENUE_GROSS_NET_MATCH" if revenue_ok else "REVENUE_REVIEW"]+=1
        # Gross/net equality does not establish the document's project or issue date.
        revenue_core_ok=(revenue_ok and r[0]==project and preservation_day(r[1])==d)
        counts["REVENUE_CORE_EXACT" if revenue_core_ok else "REVENUE_CORE_REVIEW"]+=1
        if not any(x is not None for x in copies):
            counts["MISSING_ALL_THREE"]+=1
            gross["missing"]+=g
            if revenue_core_ok and g>0 and net>0:
                counts["MISSING_ALREADY_COUNTED"]+=1
                gross["missing_net"]+=net
            continue
        if any(x is None for x in copies):
            counts["PARTIAL_DERIVED_REVIEW"]+=1
            continue
        counts["EXISTING_ALL_THREE"]+=1
        core=all(x[0]==project and preservation_day(x[1])==d
                 and preservation_krw(x[2])==g for x in copies)
        counts["EXISTING_CORE_EXACT" if core else "EXISTING_CORE_REVIEW"]+=1
        for name,row in zip(("ledger","payment","match"),copies):
            value=preservation_krw(row[2])
            if value is not None:gross[name]+=value
    extras={k:len(set(index)-set(css)) for k,index in indexes.items() if k!="CSS Tax Invoices"}
    candidate=(counts["MISSING_ALL_THREE"]==2 and counts["MISSING_ALREADY_COUNTED"]==2
               and counts["EXISTING_CORE_EXACT"]==len(css)-2
               and counts["REVENUE_GROSS_NET_MATCH"]==len(css)
               and counts["REVENUE_CORE_EXACT"]==len(css)
               and not any(extras.values())
               and all(gross[k]+gross["missing"]==gross["source"] for k in ("ledger","payment","match")))
    return {"source_documents":len(css),"states":dict(counts),"gross_krw":dict(gross),
            "extra_documents":extras,"missing_only_preservation_candidate":candidate,
            "native_issuance_verified":False,"paid_verified":False,
            "revenue_add_authorized":False,"writer_authorized":False,
            "source_writes":0,"target_writes":0}


def verify_missing_only_readback(before, after):
    """Pure post-repair acceptance check on independently obtained full value snapshots.

    No writer or repair payload. Value snapshots alone cannot attest formulas,
    native issuance, bank settlement, or exclusive writer access.
    """
    baseline=invoice_preservation_preview(before)
    if not baseline["missing_only_preservation_candidate"]:
        raise RuntimeError("QC_REPAIR_BASELINE_HOLD")
    if set(after)!=set(INVOICE_PRESERVE_SPECS):
        raise RuntimeError("QC_REPAIR_SOURCE_SET")
    for name in ("CSS Tax Invoices","Revenue Invoice Base"):
        if before[name]!=after[name]:
            raise RuntimeError("QC_REPAIR_IMMUTABLE_TABLE_CHANGED")

    def keyed(name,rows):
        header=rows[0]
        columns=INVOICE_PRESERVE_SPECS[name][1]
        if any(header.count(k)!=1 for k in columns):
            raise RuntimeError("QC_REPAIR_SCHEMA")
        pos=header.index(columns[0])
        result={}
        for row in rows[1:]:
            if not any(str(x if x is not None else "").strip() for x in row):
                continue
            key=str(row[pos] if pos<len(row) and row[pos] is not None else "").strip()
            if not key or key in result:
                raise RuntimeError("QC_REPAIR_KEY")
            result[key]=row
        return result
    names=("Quote Invoice Ledger","Payment & Tax Invoice","Quotation Invoice Match")
    source=keyed("CSS Tax Invoices",before["CSS Tax Invoices"])
    expected_missing=set(source)-set(keyed(names[0],before[names[0]]))
    if len(expected_missing)!=2:
        raise RuntimeError("QC_REPAIR_MISSING_SCOPE")
    for name in names:
        if not after[name] or before[name][0]!=after[name][0]:
            raise RuntimeError("QC_REPAIR_SCHEMA")
        original=keyed(name,before[name])
        current=keyed(name,after[name])
        if set(source)-set(original)!=expected_missing or set(current)!=set(source):
            raise RuntimeError("QC_REPAIR_SCOPE_CHANGED")
        if any(current[k]!=row for k,row in original.items()):
            raise RuntimeError("QC_REPAIR_EXISTING_ROW_CHANGED")
    final=invoice_preservation_preview(after)
    states=final["states"]
    n=len(source)
    if (states.get("EXISTING_CORE_EXACT",0)!=n or states.get("REVENUE_CORE_EXACT",0)!=n
            or any(final["extra_documents"].values())
            or any(final["gross_krw"].get(k)!=final["gross_krw"]["source"]
                   for k in ("ledger","payment","match"))):
        raise RuntimeError("QC_REPAIR_FINAL_CORE_HOLD")
    return {"status":"VALUE_SNAPSHOT_PRESERVATION_PASS","source_documents":n,
            "retained_documents_per_table":n-2,"added_documents_per_table":2,
            "derived_tables":3,"revenue_unchanged":True,"revenue_delta_krw":0,
            "native_issuance_verified":False,"paid_verified":False,
            "formula_preservation_verified":False,"writer_authorized":False,
            "source_writes":0,"target_writes":0}


def run_invoice_preservation_preview(session):
    def snapshot():
        meta=request(session,"GET","?fields=spreadsheetId,sheets(properties(title,sheetId,gridProperties(rowCount,columnCount)))")
        if meta.get("spreadsheetId")!=SHEET:
            raise RuntimeError("QC_PRESERVE_BOOK")
        bound={}
        for item in meta.get("sheets",[]):
            prop=item.get("properties",{})
            title=prop.get("title")
            if title not in INVOICE_PRESERVE_SPECS:continue
            grid=prop.get("gridProperties",{})
            n=grid.get("rowCount")
            width=grid.get("columnCount")
            sid=prop.get("sheetId")
            if (title in bound or type(n) is not int or not 1<=n<=10000
                    or type(width) is not int or width<ord(INVOICE_PRESERVE_SPECS[title][0])-64
                    or type(sid) is not int or sid<0):
                raise RuntimeError("QC_PRESERVE_GRID")
            bound[title]=(sid,n,width)
        if set(bound)!=set(INVOICE_PRESERVE_SPECS) or len({v[0] for v in bound.values()})!=len(bound):
            raise RuntimeError("QC_PRESERVE_GRID")
        tables={}
        for name,(last,_) in INVOICE_PRESERVE_SPECS.items():
            rows=value_range(session,name,"A1:"+last+str(bound[name][1]))
            if len(rows)>bound[name][1] or any(not isinstance(r,list) or len(r)>ord(last)-64 for r in rows):
                raise RuntimeError("QC_PRESERVE_BOUNDS")
            tables[name]=rows
        return bound,tables
    first=snapshot()
    if first!=snapshot():
        raise RuntimeError("QC_PRESERVE_SNAPSHOT_CHANGED")
    result=invoice_preservation_preview(first[1])
    result["repeated_snapshots_equal"]=True
    return result


def mapping(rows):
    """Require explicit pair and VERIFIED status; never strip project prefixes."""
    pairs = {}
    conflicts = set()
    for row in rows[1:]:
        row = (row + [""] * 4)[:4]
        x_id, h_id, status, evidence = row
        x_id, h_id = norm(x_id), norm(h_id)
        if status.strip().upper() != "VERIFIED" or not evidence.strip():
            continue
        if not x_id.startswith("X") or not h_id.startswith("H"):
            continue
        if x_id in pairs and pairs[x_id] != h_id:
            conflicts.add(x_id)
        pairs[x_id] = h_id
    for x_id in conflicts:
        pairs.pop(x_id, None)
    return pairs, len(conflicts)

RECEIPT_GROUPS=((0,2,3),(5,7,6),(9,11,12))
RECEIPT_HEADERS=((0,"Deposit Date"),(2,"Amount (KRW)"),(3,"CMS No."),
                 (5,"Date"),(6,"CMS No. [2]"),(7,"Amount"),
                 (9,"Date [2]"),(11,"Amount [2]"),(12,"CMS No. [3]"))
RECEIPT_NUMBER=re.compile(r"(?<![A-Z0-9])2091(?:25|26)\d{6}(?![A-Z0-9])")

def amount_int(value):
    clean=str(value or "").strip().replace(",","").replace("₩","")
    clean=re.sub(r"\s*KRW\s*$","",clean,flags=re.I).strip()
    if not re.fullmatch(r"\d+(?:\.0+)?",clean):
        return None
    return int(clean.split(".")[0])

def valid_receipt_date(value):
    text=str(value or "").strip()
    if re.fullmatch(r"\d{5}",text):
        day=int(text)
        return 40000 <= day <= 60000
    for fmt in ("%Y-%m-%d","%d-%b-%y","%d-%B-%y",
                "%d-%b-%Y","%d-%B-%Y"):
        try:
            dt.datetime.strptime(text,fmt)
            return True
        except ValueError:
            continue
    return False

def audit_receipt_candidates(receipts,invoice_amounts):
    """Match source CMS numbers for review; NEVER infer bank payment settlement.

    Each source row may contain three independent payment sections, and one
    section may cite multiple invoices. No grouped amount is allocated to
    individual invoices without authoritative allocation evidence.
    """
    if not receipts or len(receipts[0])<13 or any(
        str(receipts[0][i])!=header for i,header in RECEIPT_HEADERS
    ):
        raise RuntimeError("RECEIPT_SOURCE_HEADER_CHANGED")
    references={}
    source_entries=0
    for source_row in receipts[1:]:
        for date_col,amount_col,cms_col in RECEIPT_GROUPS:
            cms=str(source_row[cms_col]) if len(source_row)>cms_col else ""
            numbers=RECEIPT_NUMBER.findall(cms.upper())
            if not numbers:continue
            source_entries+=1
            money=amount_int(source_row[amount_col] if len(source_row)>amount_col else "")
            isdated=valid_receipt_date(source_row[date_col] if len(source_row)>date_col else "")
            for no in set(numbers):
                if no not in invoice_amounts:continue
                references.setdefault(no,[]).append((len(numbers),money,isdated))
    stats=Counter({"RECEIPT_SOURCE_ENTRIES":source_entries,
                   "RECEIPT_LINKED_INVOICE_IDS":len(references)})
    for invoice,records in references.items():
        if len(records)!=1:
            stats["RECEIPT_DUPLICATE_REFERENCE_REVIEW"]+=1
            continue
        group_count,money,isdated=records[0]
        if group_count!=1:
            stats["RECEIPT_GROUPED_ALLOCATION_REVIEW"]+=1
        elif not isdated:
            stats["RECEIPT_DATE_REVIEW"]+=1
        elif money is None or invoice_amounts[invoice] is None:
            stats["RECEIPT_AMOUNT_MISSING_REVIEW"]+=1
        elif money==invoice_amounts[invoice]:
            stats["RECEIPT_EXACT_AMOUNT_CANDIDATE"]+=1
        else:
            stats["RECEIPT_AMOUNT_MISMATCH_REVIEW"]+=1
    # Every matching invoice identifier is classified once.
    if sum(stats[k] for k in (
        "RECEIPT_DUPLICATE_REFERENCE_REVIEW",
        "RECEIPT_GROUPED_ALLOCATION_REVIEW","RECEIPT_DATE_REVIEW",
        "RECEIPT_AMOUNT_MISSING_REVIEW","RECEIPT_EXACT_AMOUNT_CANDIDATE",
        "RECEIPT_AMOUNT_MISMATCH_REVIEW"))!=len(references):
        raise RuntimeError("RECEIPT_CANDIDATE_ACCOUNTING_MISMATCH")
    return stats

def analyze(invoices, feishu, bridge_rows):
    bridges, conflicts = mapping(bridge_rows)
    by_h = {}
    duplicates = set()
    for x_id, h_id in bridges.items():
        if h_id in by_h and by_h[h_id] != x_id:
            duplicates.add(h_id)
        by_h[h_id] = x_id
    for h_id in duplicates:
        by_h.pop(h_id, None)
    flag = {}
    for r in feishu[1:]:
        if r and norm(r[0]):
            flag[norm(r[0])] = r
    stats = Counter()
    invoice_ids = set()
    for r in invoices[1:]:
        if not r or not str(r[0]).strip():
            continue
        invoice = norm(r[0])
        if invoice in invoice_ids:
            stats["DUPLICATE_INVOICE_ID"] += 1
            continue
        invoice_ids.add(invoice)
        stats["INVOICES"] += 1
        # Column D = AMEA project; do not confuse AMEA ID with Feishu's X ID.
        # Canonical H project ID comes from the Quote Invoice Ledger, not here.
    stats["FEISHU_PROJECTS"] = len(flag)
    stats["OUTSTANDING_FLAG_PROJECTS"] = sum(len(r)>2 and str(r[2]).upper()=="YES" for r in flag.values())
    stats["ETAX_UNISSUED_FLAG_PROJECTS"] = sum(len(r)>1 and str(r[1]).upper()=="YES" for r in flag.values())
    stats["VERIFIED_X_TO_H_BRIDGES"] = len(by_h)
    stats["BRIDGE_CONFLICTS"] = conflicts + len(duplicates)
    return stats, by_h, flag

def request(session, method, path, **kw):
    import random
    import time
    for attempt in range(6):
        resp = session.request(method, "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET + path, timeout=45, **kw)
        if resp.status_code in (429,500,502,503,504) and attempt < 5:
            time.sleep(2**attempt + random.uniform(0,1))
            continue
        if not resp.ok:
            raise RuntimeError("SHEETS_HTTP_" + str(resp.status_code))
        return resp.json() if resp.content else {}

def value_range(session, title, cellrange):
    q = urllib.parse.quote("'" + title.replace("'", "''") + "'!" + cellrange, safe="")
    return request(session, "GET", "/values/" + q).get("values", [])

def receipt_manifest_row(manifest, receipts):
    if not manifest or manifest[0][:6] != [
        "Source", "Source Date", "Synced At KST", "Source ID", "Rows", "Schema"
    ]:
        raise RuntimeError("QC_RECEIPT_MANIFEST_HEADER")
    matches = [r for r in manifest[1:] if r and r[0] == "Payment Receipt"]
    if len(matches) != 1 or len(matches[0]) < 6:
        raise RuntimeError("QC_RECEIPT_MANIFEST_IDENTITY")
    row = matches[0]
    if (not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(row[1]))
            or not row[2] or not row[3] or str(row[5]) != "HEADER_MATCHED"
            or str(row[4]) != str(len(receipts)-1)):
        raise RuntimeError("QC_RECEIPT_MANIFEST_PARITY")
    return row


def read_raw(session, title, address):
    q = urllib.parse.quote("'" + title.replace("'", "''") + "'!" + address, safe="")
    return request(session, "GET", "/values/" + q +
                   "?valueRenderOption=UNFORMATTED_VALUE").get("values", [])


def rectangular(rows, width):
    if any(len(r) > width for r in rows):
        raise RuntimeError("QC_OUTPUT_WIDTH")
    return [list(r) + [""] * (width-len(r)) for r in rows]


def prepare_publish(session, properties, stats, detail, out):
    """Read-only destination preflight, shared with the live publisher."""
    if any(stats[k] for k in ("DUPLICATE_INVOICE_ID", "BRIDGE_CONFLICTS",
                              "INVOICE_SUBJECT_CONFLICTS")):
        raise RuntimeError("QC_CONFLICT_REVIEW_REQUIRED")
    plans = [(DETAIL_TITLE, "L", 12, detail), (TITLE, "C", 3, out)]
    payload = []
    for title, last_col, width, rows in plans:
        grid = properties.get(title, {}).get("gridProperties", {})
        capacity = grid.get("rowCount", 0)
        if (not isinstance(capacity, int) or not len(rows) <= capacity <= 10000
                or grid.get("columnCount", 0) < width):
            raise RuntimeError("QC_DESTINATION_CAPACITY_OR_IDENTITY")
        prior = read_raw(session, title, "A1:" + last_col + str(capacity))
        if not prior or len(prior) > len(rows):
            raise RuntimeError("QC_DESTINATION_EMPTY_OR_SHRINK")
        if title == DETAIL_TITLE:
            if prior[0] != rows[0]:
                raise RuntimeError("QC_DETAIL_HEADER_CHANGED")
        elif (len(prior) < 2 or prior[0][0] != TITLE or prior[1] != rows[1]):
            raise RuntimeError("QC_SUMMARY_HEADER_CHANGED")
        payload.append({"range": "'" + title + "'!A1:" + last_col + str(len(rows)),
                        "values": rectangular(rows, width)})
    return plans, payload


def publish_verified(session, properties, stats, detail, out):
    plans, payload = prepare_publish(session, properties, stats, detail, out)
    # Single explicit batch request; never retry an uncertain write.
    resp = session.request("POST", "https://sheets.googleapis.com/v4/spreadsheets/" +
                           SHEET + "/values:batchUpdate", timeout=45,
                           json={"valueInputOption":"RAW", "data":payload})
    if not resp.ok:
        raise RuntimeError("QC_WRITE_HTTP_" + str(resp.status_code))
    for title, last_col, width, rows in plans:
        observed = read_raw(session, title, "A1:" + last_col + str(len(rows)))
        if rectangular(observed, width) != rectangular(rows, width):
            raise RuntimeError("QC_OUTPUT_READBACK_MISMATCH")


def main():
    preservation=sys.argv[1:]==["--invoice-preservation-preview"]
    if sys.argv[1:] and not preservation:
        raise RuntimeError("QC_UNSUPPORTED_ARGUMENT")
    preview = preservation or os.getenv("PAYMENT_QC_PREVIEW", "true").lower() != "false"
    scope = "https://www.googleapis.com/auth/spreadsheets"
    creds = service_account.Credentials.from_service_account_info(
        json.loads(os.environ["GCP_SERVICE_ACCOUNT_JSON"]),
        scopes=[scope + ".readonly" if preview else scope])
    session = AuthorizedSession(creds)
    if preservation:
        print("INVOICE_PRESERVATION_PREVIEW "+json.dumps(run_invoice_preservation_preview(session),sort_keys=True),flush=True)
        return
    meta = request(session, "GET", "?fields=sheets.properties(title,sheetId,gridProperties(rowCount,columnCount))")
    properties = {s["properties"]["title"]: s["properties"] for s in meta["sheets"]}
    titles = set(properties)
    if not {SOURCE_INVOICE, SOURCE_FEISHU, "Quote Invoice Ledger",
            "CSS Tax Invoices", "Feishu Latest Receipts", "Feishu Source Manifest", TITLE, DETAIL_TITLE}.issubset(titles):
        raise RuntimeError("REQUIRED_SOURCE_TABS_MISSING")
    invoices = value_range(session, SOURCE_INVOICE, "A1:P2000")
    projects = value_range(session, SOURCE_FEISHU, "A1:J2000")
    ledger = value_range(session, "Quote Invoice Ledger", "A1:P2000")
    bridge = value_range(session, BRIDGE, "A1:D2000") if BRIDGE in titles else []
    if not invoices or not projects or not ledger:
        raise RuntimeError("EMPTY_SOURCE_REFUSE_OVERWRITE")
    if invoices[0][0] != "Invoice Number" or projects[0][0] != "Project ID" or ledger[0][0] != "Invoice Number":
        raise RuntimeError("SOURCE_HEADER_CHANGED")
    stats, by_h, flags = analyze(invoices, projects, bridge)
    # Source invoice notification explicitly contains X and H IDs alongside
    # the invoice number; this provides an evidence-backed bridge.
    css = value_range(session, "CSS Tax Invoices", "A1:N2000")
    if not css or css[0][:6] != ["invoice_month", "issued_at", "invoice_number", "amount_krw", "project_id", "h_project_number"]:
        raise RuntimeError("CSS_INVOICE_HEADER_CHANGED")
    print("PAYMENT_INVOICE_SCOPE_COVERAGE " + json.dumps(invoice_scope_coverage(css, invoices), sort_keys=True), flush=True)
    invoice_set = {norm(r[0]) for r in invoices[1:] if r and r[0]}
    candidates = {}
    collisions = set()
    for row in css[1:]:
        row = row + [""] * max(0, 12 - len(row))
        inv, h, subject = norm(row[2]), norm(row[5]), str(row[11])
        x_ids = set(re.findall(r"(?<![A-Z0-9])X209SC[0-9]+(?![A-Z0-9])", subject.upper()))
        if inv not in invoice_set or len(x_ids) != 1 or h not in subject.upper() or inv not in norm(subject):
            continue
        x = next(iter(x_ids))
        if inv in candidates and candidates[inv] != (x, h):
            collisions.add(inv)
        candidates[inv] = (x, h)
    for inv in collisions:
        candidates.pop(inv, None)
    stats["INVOICE_X_H_SUBJECT_BRIDGES"] = len(candidates)
    stats["INVOICE_SUBJECT_CONFLICTS"] = len(collisions)
    # Exact X from Feishu project status; bridge must be anchored by invoice number.
    validated_links = sum(x in flags for x, h in candidates.values())
    outstanding_linked = sum(x in flags and len(flags[x]) > 2 and str(flags[x][2]).upper() == "YES"
                            for x, h in candidates.values())
    issued_linked = sum(x in flags and len(flags[x]) > 1 and str(flags[x][1]).upper() == "YES"
                        for x, h in candidates.values())
    # Detailed derived ledger: never equate a project outstanding flag with
    # an invoice-level unpaid balance or received payment.
    evidence_by_invoice = {}
    for row in css[1:]:
        if len(row) > 2 and norm(row[2]) not in evidence_by_invoice:
            evidence_by_invoice[norm(row[2])] = row
    detail = [["Invoice Number", "Institution", "Invoice KRW", "AMEA ID", "CSS H ID",
               "Feishu X ID", "Link Status", "Feishu Outstanding Flag",
               "Feishu eTAX Unissued Flag", "Verified Paid KRW", "Verified Outstanding KRW", "Evidence"]]
    for inv_row in invoices[1:]:
        if not inv_row or not str(inv_row[0]).strip():
            continue
        inv_row = inv_row + [""] * max(0, 16 - len(inv_row))
        number = norm(inv_row[0])
        proof = evidence_by_invoice.get(number, [])
        pair = candidates.get(number)
        x_id = pair[0] if pair else ""
        h_id = pair[1] if pair else ""
        flag = flags.get(x_id) if x_id else None
        status = "EXACT_X_FEISHU_PROJECT" if flag else ("INVOICE_SUBJECT_X_H_ONLY" if pair else "REVIEW_SOURCE_LINK")
        if number in collisions:
            status = "CONFLICT_REVIEW"
        detail.append([
            number, inv_row[4], inv_row[6], inv_row[3],
            h_id, x_id, status,
            str(flag[2]).upper() if flag and len(flag)>2 else "UNKNOWN",
            str(flag[1]).upper() if flag and len(flag)>1 else "UNKNOWN",
            "UNKNOWN", "UNKNOWN",
            "INVOICE_NUMBER_X_H_IN_NOTIFICATION; FEISHU_X_EXACT" if flag else
            ("INVOICE_NUMBER_X_H_IN_NOTIFICATION" if pair else "UNMATCHED_EVIDENCE")
        ])
    if len(detail) - 1 != stats["INVOICES"]:
        raise RuntimeError("DETAIL_INVOICE_COUNT_MISMATCH")
    receipt_manifest_before = value_range(session,"Feishu Source Manifest","A1:G30")
    receipt_rows=value_range(session,"Feishu Latest Receipts","A1:M1000")
    receipt_identity = receipt_manifest_row(receipt_manifest_before, receipt_rows)
    if receipt_manifest_row(value_range(session,"Feishu Source Manifest","A1:G30"), receipt_rows) != receipt_identity:
        raise RuntimeError("QC_RECEIPT_MANIFEST_CHANGED")
    gross_by_invoice={norm(row[0]):amount_int(row[2])
                      for row in detail[1:] if row and row[0]}
    receipt_stats=audit_receipt_candidates(receipt_rows,gross_by_invoice)
    stats["INVOICE_TO_FEISHU_EXACT_VERIFIED"] = validated_links
    stats["LINKED_OUTSTANDING_FLAGS"] = outstanding_linked
    stats["LINKED_UNISSUED_FLAGS"] = issued_linked
    now = dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST")
    out = [
        ["Payment Reconciliation QC", now, "READ_ONLY_SOURCE / DERIVED_OUTPUT"],
        ["Metric", "Value", "Meaning"],
        ["Invoice records", stats["INVOICES"], "Issued invoices, not receipts"],
        ["Feishu projects", stats["FEISHU_PROJECTS"], "Project-level status records"],
        ["Feishu outstanding flags", stats["OUTSTANDING_FLAG_PROJECTS"], "Not verified unpaid invoices"],
        ["Feishu eTAX unissued flags", stats["ETAX_UNISSUED_FLAG_PROJECTS"], "Not verified against CSS invoice number"],
        ["Verified X-to-H bridge pairs", stats["VERIFIED_X_TO_H_BRIDGES"], "Explicit bridge evidence only"],
        ["Bridge conflicts", stats["BRIDGE_CONFLICTS"], "Conflicting mappings excluded"],
        ["Invoice-to-Feishu verified links", stats["INVOICE_TO_FEISHU_EXACT_VERIFIED"], "Invoice subject contains matching invoice number, X and H; X is present in Feishu"],
        ["Invoice notification X/H bridges", stats["INVOICE_X_H_SUBJECT_BRIDGES"], "Explicit subject evidence, excludes conflicting invoice IDs"],
        ["Invoice subject conflicts", stats["INVOICE_SUBJECT_CONFLICTS"], "Ambiguous evidence excluded"],
        ["Linked Feishu outstanding flags", stats["LINKED_OUTSTANDING_FLAGS"], "Project flags only: NOT proven unpaid invoice amounts"],
        ["Linked Feishu eTAX unissued flags", stats["LINKED_UNISSUED_FLAGS"], "Review mismatched timing or invoice cycle"],
        ["Invoice-level verified paid count", "UNKNOWN", "Remittance and receipt evidence absent"],
        ["Invoice-level verified collected KRW", "UNKNOWN", "Never interpret as zero"],
        ["Invoice-level verified outstanding KRW", "UNKNOWN", "Never sum project flags as unpaid balances"],
        ["Duplicate invoice keys", stats["DUPLICATE_INVOICE_ID"], "Investigate if nonzero"],
        ["Status", "PAYMENT_PROOF_REQUIRED", "Project flags matched where explicit invoice subject evidence exists; bank remittance still required"],
        ["Source tabs", SOURCE_INVOICE + "; " + SOURCE_FEISHU + "; Quote Invoice Ledger", "No operational source values modified"],
        ["Receipt source entries",receipt_stats["RECEIPT_SOURCE_ENTRIES"],"Three independent payment sections; snapshot only"],
        ["Receipt linked invoice IDs",receipt_stats["RECEIPT_LINKED_INVOICE_IDS"],"Candidate ID overlap; not proof of collection"],
        ["Receipt single-ID exact-amount candidates",receipt_stats["RECEIPT_EXACT_AMOUNT_CANDIDATE"],"Date parses and amount matches, still NOT paid-certified"],
        ["Receipt grouped-allocation review",receipt_stats["RECEIPT_GROUPED_ALLOCATION_REVIEW"],"Several CMS invoice IDs in one source entry; do not distribute amount"],
        ["Receipt duplicate-ID review",receipt_stats["RECEIPT_DUPLICATE_REFERENCE_REVIEW"],"Invoice number appears in multiple source entries; no sum inference"],
        ["Receipt amount mismatch review",receipt_stats["RECEIPT_AMOUNT_MISMATCH_REVIEW"],"Single invoice referenced with differing receipt amount"],
        ["Receipt missing date/amount review",receipt_stats["RECEIPT_DATE_REVIEW"]+receipt_stats["RECEIPT_AMOUNT_MISSING_REVIEW"],"Missing or unparsable source evidence"],
        ["Receipt candidate disposition","REVIEW_ONLY_NOT_PAID","No invoice paid status, cash totals, or original source rows are changed"],
    ]
    if preview:
        plans, payload = prepare_publish(session, properties, stats, detail, out)
        differences = {}
        for title, last_col, width, rows in plans:
            observed = read_raw(session, title, "A1:" + last_col + str(len(rows)))
            left = rectangular(observed, width)
            right = rectangular(rows, width)
            # Ignore only the deliberately regenerated QC timestamp.
            if title == TITLE and left and right:
                left[0][1] = right[0][1]
            differences[title] = {
                "existing_rows": len(left), "proposed_rows": len(right),
                "mismatched_rows": sum(a != b for a,b in zip(left,right))
                                   + abs(len(left)-len(right))}
        print("PAYMENT_QC_READONLY_PREVIEW " + json.dumps({
            "status":"PREVIEW_READY", "stats":dict(stats),
            "receipt_stats":dict(receipt_stats), "receipt_manifest_rows":len(receipt_rows)-1,
            "receipt_source_date":str(receipt_identity[1]),
            "receipt_synced_at_kst":str(receipt_identity[2]),
            "destination_differences":differences,
            "write_ranges":len(payload), "source_writes":0,"target_writes":0,
            "paid_verified":"UNKNOWN","outstanding_verified":"UNKNOWN"
        }, sort_keys=True))
        return
    publish_verified(session, properties, stats, detail, out)
    print("PAYMENT_RECONCILIATION_QC_PASS invoices=%d projects=%d outstanding_flags=%d verified_invoice_links=%d" %
          (stats["INVOICES"], stats["FEISHU_PROJECTS"], stats["OUTSTANDING_FLAG_PROJECTS"], validated_links))
    print("PAYMENT_RECEIPT_CANDIDATES_REVIEW_ONLY linked=%d exact_candidate=%d grouped=%d duplicates=%d amount_review=%d date_or_missing=%d paid_certified=UNKNOWN" %
          (receipt_stats["RECEIPT_LINKED_INVOICE_IDS"],
           receipt_stats["RECEIPT_EXACT_AMOUNT_CANDIDATE"],
           receipt_stats["RECEIPT_GROUPED_ALLOCATION_REVIEW"],
           receipt_stats["RECEIPT_DUPLICATE_REFERENCE_REVIEW"],
           receipt_stats["RECEIPT_AMOUNT_MISMATCH_REVIEW"],
           receipt_stats["RECEIPT_DATE_REVIEW"]+receipt_stats["RECEIPT_AMOUNT_MISSING_REVIEW"]))

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("PAYMENT_RECONCILIATION_QC_FAILED " + type(exc).__name__, file=sys.stderr)
        sys.exit(1)
