// Preserve the installed Chromium's generic font choices in Headless Shell.
// A fresh Chinese Chrome uses NSimSun for monospace; Shell defaults to Courier.
// Read a synthetic page, never a user browser profile or authored theme text.
import {openBrowser} from '@remotion/renderer';

export async function openExportBrowser(executable, referenceExecutable) {
  const reference=await openBrowser('chrome',{browserExecutable:referenceExecutable,logLevel:'error'});
  let fontFamilies;
  try {
    const page=await reference.newPage({context:null,logLevel:'error',indent:false,pageIndex:0,onBrowserLog:null,onLog:()=>{}});
    const client=page._client();
    await client.send('DOM.enable');await client.send('CSS.enable');
    const families={standard:'initial',fixed:'monospace',serif:'serif',sansSerif:'sans-serif',cursive:'cursive',fantasy:'fantasy'};
    await page.evaluate((entries)=>{document.documentElement.lang='zh-CN';document.body.innerHTML='';for(const [id,family] of Object.entries(entries)){const p=document.createElement('p');p.id=id;p.style.fontFamily=family;p.textContent='Abc012';document.body.append(p);}},families);
    await page.evaluate(async()=>{document.body.getBoundingClientRect();await document.fonts.ready;await new Promise(requestAnimationFrame);});
    await client.send('Page.captureScreenshot',{format:'png'});
    const documentNode=(await client.send('DOM.getDocument')).value.root.nodeId;
    fontFamilies={};
    for(const key of Object.keys(families)){
      const nodeId=(await client.send('DOM.querySelector',{nodeId:documentNode,selector:'#'+key})).value.nodeId;
      const fonts=(await client.send('CSS.getPlatformFontsForNode',{nodeId})).value.fonts;
      const selected=fonts.sort((a,b)=>b.glyphCount-a.glyphCount)[0];
      if(!selected?.familyName)throw new Error('Cannot resolve reference generic font: '+key);
      fontFamilies[key]=selected.familyName;
    }
  } finally {await reference.close({silent:true});}
  const browser=await openBrowser('chrome',{browserExecutable:executable,logLevel:'error'});
  // Remotion's public page factory is invoked once per worker. CDP preferences
  // are installed before navigation, without rewriting any authored font stack.
  for(const context of browser.browserContexts()){
    const create=context.newPage.bind(context);
    context.newPage=async(options)=>{
      const page=await create(options);
      await page._client().send('Page.setFontFamilies',{fontFamilies,forScripts:[{script:'Hans',fontFamilies},{script:'Latn',fontFamilies}]});
      return page;
    };
  }
  browser.exportFontFamilies=fontFamilies;
  return browser;
}
