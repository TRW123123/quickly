import {verify} from './stage-preflight.mjs';
// Reserved example host and synthetic certificates only.
const origin='https://quickly-stage.example',id='de.quickly.app.staging',cert='33:'.repeat(31)+'33',old='22:'.repeat(31)+'22';
const icon=origin+'/icons/x.png';
const manifest={host:'quickly-stage.example',packageId:id,startUrl:'/m/overview',fullScopeUrl:origin+'/',
 webManifestUrl:origin+'/manifest.webmanifest',iconUrl:icon,maskableIconUrl:icon,monochromeIconUrl:icon};
const entry={relation:['delegate_permission/common.handle_all_urls'],
 target:{namespace:'android_app',package_name:id,sha256_cert_fingerprints:[cert]}};
const good={origin,id,cert,productionCerts:[old],manifest,links:[entry]};
const bad=[{origin:'https://quickly.136.92.29.163.sslip.io'},{origin:origin+'/path'},{origin:origin+'@attacker.example'},
 {id:'de.quickly.app'},{cert:old},{productionCerts:[]},{manifest:{...manifest,startUrl:'/m/replies'}},
 {manifest:{...manifest,iconUrl:'https://elsewhere.example/icons/x.png'}},
 {manifest:{...manifest,additionalTrustedOrigins:['https://elsewhere.example']}},
 {links:[entry,{...entry,target:{...entry.target,package_name:'de.quickly.app'}}]},
 {links:[{...entry,target:{...entry.target,sha256_cert_fingerprints:[old]}}]},
 {links:[entry,entry]},{links:[{...entry,relation:[]}]}];
if(!verify(good))throw Error('valid staging receipt rejected');
for(const [i,args] of bad.entries())if(verify({...good,...args}))throw Error('unexpected pass '+i);
