// Run locally with the owner's browser-generated public key on stdin.
const c = require('node:crypto'), fs = require('node:fs'), path = require('node:path');
const request = fs.readFileSync(0,'utf8').replace(/\s/g,'');
if (!/^DPA1\.[A-Za-z0-9+/]{392}$/.test(request)) throw Error('Invalid device request');
const key = c.createPublicKey({key: Buffer.from(request.slice(5),'base64'), format:'der', type:'spki'});
if(key.asymmetricKeyType!=='rsa'||key.asymmetricKeyDetails.modulusLength!==2048||key.asymmetricKeyDetails.publicExponent!==65537n) throw Error('Unsupported device');
const raw=Buffer.from(fs.readFileSync(path.join(__dirname,'../data/private-dashboard/unlock.txt'),'ascii').trim(),'base64url');
if(raw.length!==32) throw Error('Invalid local key');
console.log('DPA2.'+c.publicEncrypt({key,oaepHash:'sha256',padding:c.constants.RSA_PKCS1_OAEP_PADDING},raw).toString('base64'));
