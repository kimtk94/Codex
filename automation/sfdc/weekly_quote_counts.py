"""Pure immutable-ID approval counts; unknown creation dates remain blank."""
import datetime as dt
from collections import defaultdict

def week(day):
    return day-dt.timedelta(days=(day.weekday()-4)%7)

def text(row, idx):
    return str(row[idx] if idx<len(row) and row[idx] is not None else "").strip()

def fields(rows, names):
    if not rows or any(rows[0].count(n)!=1 for n in names):
        raise RuntimeError("WEEKLY_QUOTE_SCHEMA")
    return [rows[0].index(n) for n in names]

def quote_counts(dedup, legacy, auto, parse_date):
    ad, rid, period=fields(dedup,["Approval KST","SFDC Record ID","Week Status"])
    approved=defaultdict(set)
    bound={}
    for row in dedup[1:]:
        if not any(str(x or "").strip() for x in row):continue
        identifier=text(row,rid)
        day=parse_date(text(row,ad))
        if not identifier or day is None:
            raise RuntimeError("WEEKLY_QUOTE_ID_OR_DATE")
        w=week(day)
        if text(row,period)!=f"{w.isoformat()} ~ {(w+dt.timedelta(days=6)).isoformat()}":
            raise RuntimeError("WEEKLY_QUOTE_PERIOD_CONFLICT")
        if identifier in bound and bound[identifier]!=w:
            raise RuntimeError("WEEKLY_QUOTE_ID_WEEK_CONFLICT")
        bound[identifier]=w
        approved[w].add(identifier)
    if not approved:raise RuntimeError("WEEKLY_QUOTE_EMPTY_EVIDENCE")
    dates=defaultdict(set)
    for rows,is_auto in ((legacy,False),(auto,True)):
        names=["salesforce_record_id","quotation_created_date"]
        if is_auto:names.append("approval_evidence")
        cols=fields(rows,names)
        for row in rows[1:]:
            identifier=text(row,cols[0])
            if identifier not in bound:continue
            if is_auto and text(row,cols[2]) not in (
                    "APPROVED_TEXT","EXISTS_IN_LEGACY","VERIFIED_LEGACY_RECORD"):
                continue
            day=parse_date(text(row,cols[1]))
            if day is not None:dates[identifier].add(day)
    result={}
    for w, ids in approved.items():
        # H requires a unique source creation date for every counted ID.
        # Do not use a Quote name, mail arrival date, or total G as a substitute.
        complete=all(len(dates[i])==1 and next(iter(dates[i]))<=w+dt.timedelta(days=6) for i in ids)
        h=sum(week(next(iter(dates[i])))==w for i in ids) if complete else ""
        result[w]=(len(ids),h)
    return result

def normalized(rows, width):
    return [(list(row)+[""]*width)[:width] for row in rows]

def prepare_weekly_publish(old, proposed, head, capacity):
    """Only replace the owned rectangle; preserve every prior week and fail closed."""
    if not old or not proposed or proposed[0]!=head:
        raise RuntimeError("WEEKLY_PUBLISH_HEADER")
    old_head=list(old[0])
    if len(old_head)>16 and old_head[16]=="approved_active_kusd":
        old_head[16]="approved_active_k_usd"
    if old_head!=head:
        raise RuntimeError("WEEKLY_PUBLISH_HEADER")
    def keys(rows):
        values=[str(r[0]).strip() for r in rows[1:] if r and str(r[0]).strip()]
        if len(values)!=len(set(values)) or len(values)!=len(rows)-1:
            raise RuntimeError("WEEKLY_PUBLISH_KEYS")
        return set(values)
    if not keys(old).issubset(keys(proposed)) or len(proposed)<len(old):
        raise RuntimeError("WEEKLY_PUBLISH_SHRINK")
    if any(len(r)!=len(head) for r in proposed) or capacity[0]<len(proposed) or capacity[1]<len(head):
        raise RuntimeError("WEEKLY_PUBLISH_CAPACITY")
    # A valid key set does not authorize erasing another writer's existing
    # Active Quote projection. Incomplete source is UNKNOWN, not a clear.
    active_names=("approved_active_count","approved_active_krw","approved_active_k_usd")
    if all(name in head for name in active_names):
        cols=[head.index(name) for name in active_names]
        state=head.index("approved_active_status")
        by_week={str(r[0]).strip():r for r in proposed[1:]}
        for row in old[1:]:
            before=normalized([row],len(head))[0]
            after=by_week[str(row[0]).strip()]
            if any(str(before[i] if before[i] is not None else "").strip() for i in cols):
                if after[state]!="VERIFIED" or any(
                        str(before[i] if before[i] is not None else "").strip()
                        and not str(after[i] if after[i] is not None else "").strip()
                        for i in cols):
                    raise RuntimeError("WEEKLY_PUBLISH_ACTIVE_PROJECTION_HOLD")
    return proposed

def verify_weekly_readback(actual, proposed, width):
    if len(actual)!=len(proposed) or normalized(actual,width)!=normalized(proposed,width):
        raise RuntimeError("WEEKLY_PUBLISH_READBACK")
