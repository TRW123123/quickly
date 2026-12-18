// Parse independently captured outputs of official Android tools.
// Both command exit codes must come from the runner, not from APK metadata.
// This verifies package/signing evidence, not origin association or login.
export function verifyPackagedEvidence({expectedId,expectedCert,identity,signature}={}){
 if(typeof expectedId!=='string'||!/^de\.quickly\.app\.staging(?:\.[a-z][a-z0-9_]*)?$/.test(expectedId)||
  typeof expectedCert!=='string'||!/^(?:[0-9A-F]{2}:){31}[0-9A-F]{2}$/.test(expectedCert)||
  !identity||identity.exitCode!==0||typeof identity.stdout!=='string'||
  identity.stdout.trim()!==expectedId||
  !signature||signature.exitCode!==0||typeof signature.stdout!=='string')return false;
 const out=signature.stdout.split(/\r?\n/);
 const counts=out.filter(l=>l.startsWith('Number of signers:'));
 const digests=out.filter(l=>/^Signer #[0-9]+ certificate SHA-256 digest:/.test(l));
 if(!out.includes('Verifies')||counts.length!==1||counts[0]!=='Number of signers: 1'||digests.length!==1||
    !out.some(l=>/^Verified using v[23](\.1)? scheme .*: true$/.test(l)))return false;
 const match=/^Signer #1 certificate SHA-256 digest: ([0-9a-fA-F]{64})$/.exec(digests[0]);
 return !!match&&match[1].toUpperCase()===expectedCert.replace(/:/g,'');
}
