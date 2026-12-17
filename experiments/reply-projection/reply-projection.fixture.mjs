import {project} from './reply-projection.mjs';
const a='a'.repeat(64),b='b'.repeat(64);
const e=(k,at,kind='human')=>({key:k.repeat(64),at,kind});
const s=(scope,start,end,events=[],complete=true)=>({scope,start,end,events,complete});
const x=e('1',10),y=e('2',11),robot=e('3',12,'automated');
const scans=[s(a,5,20,[e('4',9),x,y,robot]),s(a,10,25,[x,y,robot,e('5',20)]),s(b,10,20)];
const cases=[[scans,2],[scans.slice(0,2),null],[[s(a,10,14),s(a,15,20),s(b,10,20)],null],
 [[s(a,10,14),s(a,14,20),s(b,10,20)],0],
 [[...scans,s(a,10,20,[],false)],null],[[...scans,s(a,10,20)],null],
 [[...scans,s(a,10,20,[{...x,at:15},y,robot])],null],
 [[...scans,s(a,10,20,[x,y,{...robot,kind:'uncertain'}])],null],
 [[s(a,10,20,[{...x,key:'raw-id'}]),s(b,10,20)],null],
 [[s(a,10,20,[e('6',20)]),s(b,10,20)],null],
 [[...scans,s(a,20,25,[],false)],2]];
for(const [i,[candidate,expected]] of cases.entries())
 if(project(true,0,10,20,25,[a,b],candidate)!==expected)throw Error('case '+i);
if(project(false,0,10,20,25,[a,b],scans)!==null||project(true,11,10,20,25,[a,b],scans)!==null)throw Error('off/baseline');
