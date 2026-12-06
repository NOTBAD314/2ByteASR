// Invoked by packaging, or explicitly by a source developer. No browser/job.
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {exportBundle} from './export-bundle.mjs';
const root=path.dirname(fileURLToPath(import.meta.url));
const target=path.join(root,'prebuilt-export');
const emit=(type,data)=>process.stdout.write(JSON.stringify({type,...data})+'\n');
let reused=false;
if(process.argv.includes('--reuse-verified')) {
  const existing=await exportBundle(emit);
  try { reused=path.resolve(existing.serveUrl)===target; }
  finally { await existing.release(); }
}
if(!reused) {
  const built=await exportBundle(emit,{buildTo:target});
  await built.release();
}
