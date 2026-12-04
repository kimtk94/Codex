"""Restricted Drive transport contract. Injected service/media helpers; never authenticates itself."""
import hashlib
import re
import validation_checkpoint as c

FOLDER="application/vnd.google-apps.folder"
ZIP="application/zip"
FIELDS="id,name,mimeType,parents,trashed,driveId,size,md5Checksum,capabilities(canAddChildren,canShare)"
NAME=re.compile(r"\d{4}-\d{2}-\d{2}-(?:SYNTHETIC|PROVIDER_VALIDATION)-([0-9a-f]{64})\.zip")
ID=re.compile(r"[A-Za-z0-9_-]{1,180}")

class DriveStore:
    def __init__(self,service,folder_chain,allowed_permissions,media_factory,download):
        if not folder_chain or len(set(folder_chain))!=len(folder_chain) or not all(ID.fullmatch(x) for x in folder_chain):
            raise ValueError("FOLDER_CHAIN")
        if not allowed_permissions or any(role not in {"owner","writer","reader"} for role in allowed_permissions.values()):
            raise ValueError("PERMISSION_ALLOWLIST")
        self.service=service;self.chain=tuple(folder_chain);self.allowed=dict(allowed_permissions)
        self.media_factory=media_factory;self.download=download

    def metadata(self,id):
        m=self.service.files().get(fileId=id,fields=FIELDS,supportsAllDrives=True).execute()
        if m.get("id")!=id or m.get("trashed") is not False or m.get("driveId"):
            raise ValueError("DRIVE_IDENTITY")
        return m

    def permissions(self,id):
        # Require visibility of the entire permission list, not just current user.
        token=None;seen=set();actual={}
        while True:
            q=dict(fileId=id,fields="nextPageToken,permissions(id,type,role,deleted)",pageSize=100,supportsAllDrives=True)
            if token: q["pageToken"]=token
            p=self.service.permissions().list(**q).execute()
            for x in p.get("permissions",[]):
                pid=x.get("id")
                if x.get("type")!="user" or x.get("deleted") or pid in actual or self.allowed.get(pid)!=x.get("role"):
                    raise ValueError("DRIVE_PERMISSION")
                actual[pid]=x["role"]
            token=p.get("nextPageToken")
            if not token: break
            if token in seen: raise ValueError("PERMISSION_PAGINATION")
            seen.add(token)
        if not actual or sum(v=="owner" for v in actual.values())!=1:
            raise ValueError("PERMISSION_VISIBILITY")

    def preflight(self,write=False):
        # leaf->root, caller supplies pinned IDs and independently approved identities.
        for i,id in enumerate(self.chain):
            m=self.metadata(id)
            expected=[self.chain[i+1]] if i+1<len(self.chain) else []
            if m.get("mimeType")!=FOLDER or m.get("parents",[])!=expected or not m.get("capabilities",{}).get("canShare"):
                raise ValueError("DRIVE_PARENT_OR_VISIBILITY")
            if write and i==0 and not m["capabilities"].get("canAddChildren"):
                raise ValueError("DRIVE_WRITE_PERMISSION")
            self.permissions(id)

    def check_file(self,id):
        m=self.metadata(id)
        if m.get("mimeType")!=ZIP or m.get("parents")!=[self.chain[0]] or not NAME.fullmatch(m.get("name","")) or not m.get("capabilities",{}).get("canShare"):
            raise ValueError("DRIVE_FILE_SCOPE")
        self.permissions(id)
        size=int(m.get("size",0))
        if not 0<size<=c.MAX_ARCHIVE: raise ValueError("DRIVE_SIZE")
        return m,size

    def create(self,name,data):
        match=NAME.fullmatch(name)
        if not match or match[1]!=c.sha(data) or not 0<len(data)<=c.MAX_ARCHIVE:
            raise ValueError("ARCHIVE_NAME_OR_SIZE")
        self.preflight(write=True)
        # Create only, no update, sharing, delete or permission changes.
        result=self.service.files().create(body={"name":name,"parents":[self.chain[0]],"mimeType":ZIP},
            media_body=self.media_factory(data),fields="id",supportsAllDrives=True).execute()
        id=result.get("id","")
        if not ID.fullmatch(id): raise ValueError("DRIVE_CREATE_ID")
        m,size=self.check_file(id)
        if m["name"]!=name or size!=len(data): raise ValueError("DRIVE_CREATE_READBACK")
        return id

    def get(self,id):
        self.preflight()
        m,size=self.check_file(id)
        # download helper must enforce this byte cap while streaming.
        data=self.download(id,size)
        if len(data)!=size or c.sha(data)!=NAME.fullmatch(m["name"])[1] or hashlib.md5(data).hexdigest()!=m.get("md5Checksum"):
            raise ValueError("DRIVE_READBACK")
        return data
