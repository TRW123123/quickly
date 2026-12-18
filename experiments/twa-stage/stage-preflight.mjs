// Offline, structural test only. No signing, package install, networking or authentication.
const prod='quickly.136.92.29.163.sslip.io',pkg='de.quickly.app';
const fp=x=>typeof x==='string'&&/^(?:[0-9A-F]{2}:){31}[0-9A-F]{2}$/.test(x);
export function verify({origin,id,cert,productionCerts,manifest:m,links}={}){
 const host=typeof origin==='string'&&/^https:\/\/(([a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9])$/.exec(origin)?.[1];
 if(!host||host===prod||typeof id!=='string'||!/^de\.quickly\.app\.staging(?:\.[a-z][a-z0-9_]*)?$/.test(id)||
  !fp(cert)||!Array.isArray(productionCerts)||!productionCerts.length||!productionCerts.every(fp)||productionCerts.includes(cert))return false;
 if(!m||m.host!==host||m.packageId!==id||m.startUrl!=='/m/overview'||m.fullScopeUrl!==origin+'/'||
  m.webManifestUrl!==origin+'/manifest.webmanifest'||(m.additionalTrustedOrigins!==undefined&&
   (!Array.isArray(m.additionalTrustedOrigins)||m.additionalTrustedOrigins.length)))return false;
 for(const key of ['iconUrl','maskableIconUrl','monochromeIconUrl']){
  if(typeof m[key]!=='string'||!m[key].startsWith(origin+'/icons/')||!/^[a-zA-Z0-9/_-]+\.png$/.test(m[key].slice(origin.length+1)))return false;
 }
 if(!Array.isArray(links)||links.some(v=>!v||v.target?.package_name===pkg))return false;
 const matches=links.filter(v=>v.target?.package_name===id);
 if(matches.length!==1)return false;
 const {target,relation}=matches[0];
 return target.namespace==='android_app'&&Array.isArray(relation)&&relation.includes('delegate_permission/common.handle_all_urls')&&
  Array.isArray(target.sha256_cert_fingerprints)&&target.sha256_cert_fingerprints.length===1&&target.sha256_cert_fingerprints[0]===cert;
}
