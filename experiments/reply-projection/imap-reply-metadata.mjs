// Offline reference for metadata-only UID FETCH <uid> (UID INTERNALDATE).
// The caller must exclusively own the selected read-only session, verify the
// canonical configured mailbox and obtain UIDVALIDITY before and after fetch.
// scopeDigest is HMAC-bound to the stable provider account + selected mailbox.
// This is a mailbox-occurrence identity, not proof of cross-folder identity or
// human reply provenance. Epoch changes must invalidate coverage, not add data.
const months='Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
const uid=x=>Number.isSafeInteger(x)&&x>=1&&x<=4294967295;
export function normalizeImap({scopeDigest,expectedUid,epochBefore,epochAfter,metadata}={}){
 if(typeof scopeDigest!=='string'||!/^[a-f0-9]{64}$/.test(scopeDigest)||!uid(expectedUid)||
    !uid(epochBefore)||epochBefore!==epochAfter||!Array.isArray(metadata)||metadata.length!==1||
    typeof metadata[0]!=='string'||metadata[0].length>140)return null;
 // Accept only this restricted one-record, metadata-only response grammar.
 const m=/^([1-9][0-9]*) \((UID [1-9][0-9]* INTERNALDATE "[^"]+"|INTERNALDATE "[^"]+" UID [1-9][0-9]*)\)$/.exec(metadata[0]);
 if(!m||m[0]!==metadata[0]||!uid(Number(m[1]))||Number(/\bUID ([1-9][0-9]*)/.exec(m[2])[1])!==expectedUid)return null;
 const date=/INTERNALDATE "([ 0-9][0-9])-([A-Za-z]{3})-([0-9]{4}) ([0-9]{2}):([0-9]{2}):([0-9]{2}) ([+-])([0-9]{2})([0-9]{2})"/.exec(m[2]);
 if(!date)return null;
 const [,d,mon,y,hh,mm,ss,sign,zh,zm]=date, month=months.indexOf(mon);
 const year=+y, day=+d, h=+hh, min=+mm, sec=+ss;
 if(month<0||year<1970||day<1||day>31||h>23||min>59||sec>59||+zh>23||+zm>59)return null;
 const local=Date.UTC(year,month,day,h,min,sec);
 if(new Date(local).getUTCDate()!==day)return null;
 const at=local-(sign==='+'?1:-1)*(+zh*60 + +zm)*60000;
 // Internal only: a trusted sink must compute key as HMAC over
 // this canonical tuple *inside* the private boundary before producing events.
 return {at, keyParts:[scopeDigest,epochBefore,expectedUid]};
}
