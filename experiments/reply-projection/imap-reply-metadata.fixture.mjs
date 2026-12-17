import {normalizeImap as normalize} from './imap-reply-metadata.mjs';
const date='27-Oct-2024 02:15:00 +0200';
const a={scopeDigest:'a'.repeat(64),expectedUid:38,epochBefore:9,epochAfter:9,
 metadata:[`77 (UID 38 INTERNALDATE "${date}")`]};
const ref=normalize(a), expected=Date.UTC(2024,9,27,0,15);
if(ref.at!==expected||ref.keyParts[2]!==38)throw Error('valid metadata');
const reorder=normalize({...a,metadata:[`99 (INTERNALDATE "${date}" UID 38)`]});
if(JSON.stringify(reorder)!==JSON.stringify(ref))throw Error('mutable sequence');
if(normalize({...a,metadata:[`77 (UID 38 INTERNALDATE "${date.replace('+0200','+0100')}")`]}).at!==expected+3600000)throw Error('DST');
for(const [i,args] of [
 {epochAfter:10},{epochBefore:null},{expectedUid:0},{expectedUid:39},
 {metadata:[...a.metadata,...a.metadata]},{metadata:['77 (UID 38 RFC822 {24})']},
 {metadata:[a.metadata[0].replace('27-Oct','31-Feb')]},
 {metadata:[a.metadata[0].replace('+0200','+0260')]},
 {metadata:[a.metadata[0]+'\n']},{scopeDigest:'mailbox'}].entries())
 if(normalize({...a,...args})!==null)throw Error('reject '+i);
