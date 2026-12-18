import {verifyPackagedEvidence as verify} from './packaged-evidence.mjs';
const expectedId='de.quickly.app.staging',expectedCert='AA:'.repeat(31)+'AA';
const identity={exitCode:0,stdout:expectedId+'\n'};
const output='Verifies\nVerified using v2 scheme (APK Signature Scheme v2): true\nNumber of signers: 1\nSigner #1 certificate SHA-256 digest: '+'aa'.repeat(32)+'\n';
const signature={exitCode:0,stdout:output};
const good={expectedId,expectedCert,identity,signature};
const bad=[{identity:{...identity,exitCode:1}},{signature:{...signature,exitCode:1}},
 {identity:{...identity,stdout:'de.quickly.app'}},
 {identity:{...identity,stdout:expectedId+'\nextra'}},{expectedId:'de.quickly.app'},
 {expectedCert:'BB:'.repeat(31)+'BB'},
 {signature:{...signature,stdout:output.replace('Verifies','DOES NOT VERIFY')}},
 {signature:{...signature,stdout:output.replace('true','false')}},
 {signature:{...signature,stdout:output.replace('signers: 1','signers: 2')}},
 {signature:{...signature,stdout:output+'Signer #2 certificate SHA-256 digest: '+'aa'.repeat(32)+'\n'}},
 {signature:{...signature,stdout:output.replace('Signer #1 certificate SHA-256','Signer #1 public key SHA-256')}}];
if(!verify(good))throw Error('valid Android tool output rejected');
for(const [i,args] of bad.entries())if(verify({...good,...args}))throw Error('unexpected pass '+i);
