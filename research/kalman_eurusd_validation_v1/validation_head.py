"""Local transactional receipt head reference implementation, no remote authorization."""
import sqlite3
import validation_receipt as r

class Head:
    def __init__(self, path):
        self.path=str(path)
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS receipts (digest TEXT PRIMARY KEY, date TEXT NOT NULL, mode TEXT NOT NULL, version INTEGER NOT NULL, raw BLOB NOT NULL, UNIQUE(date,mode,version))")
            db.execute("CREATE TABLE IF NOT EXISTS heads (date TEXT NOT NULL, mode TEXT NOT NULL, digest TEXT NOT NULL REFERENCES receipts(digest), PRIMARY KEY(date,mode))")

    def connect(self):
        db=sqlite3.connect(self.path,timeout=10)
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def current(self,date,mode,now):
        r.c.authorize(date,mode,now)
        with self.connect() as db:
            row=db.execute("SELECT r.raw,r.digest FROM heads h JOIN receipts r ON r.digest=h.digest WHERE h.date=? AND h.mode=?",(date,mode)).fetchone()
        if row is None: return None
        r.verify_receipt(*row,date,mode,now)
        return row

    def advance(self,store,raw,pin,date,mode,now,expected):
        """Only one writer can advance the same local DB head. No remote CAS claim."""
        candidate=r.verify_receipt(raw,pin,date,mode,now)
        r.read_archive(store,candidate,now)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT r.raw,r.digest FROM heads h JOIN receipts r ON r.digest=h.digest WHERE h.date=? AND h.mode=?",(date,mode)).fetchone()
            actual=None if row is None else row[1]
            if actual!=expected: raise ValueError("STALE_HEAD")
            if actual==pin: return "UNCHANGED"
            if row is None:
                if candidate["version"]!=1 or candidate["previous_receipt_sha256"] is not None:
                    raise ValueError("GENESIS")
            else:
                previous=r.verify_receipt(*row,date,mode,now)
                if candidate["version"]!=previous["version"]+1 or candidate["previous_receipt_sha256"]!=actual:
                    raise ValueError("FORK_OR_GAP")
                if any(candidate["members"].get(n)!=h for n,h in previous["members"].items()):
                    raise ValueError("PRIOR_MEMBER_CHANGED")
                r.read_archive(store,previous,now)
            db.execute("INSERT INTO receipts VALUES (?,?,?,?,?)",(pin,date,mode,candidate["version"],raw))
            db.execute("INSERT INTO heads VALUES (?,?,?) ON CONFLICT(date,mode) DO UPDATE SET digest=excluded.digest",(date,mode,pin))
            return "ADVANCED"
