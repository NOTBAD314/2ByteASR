import {staticFile} from 'remotion';

// Trusted assets only. Model-authored CSS cannot choose an asset URL.
const faces: Record<string, [string,string]> = {
  'Source Han Sans SC':['SourceHanSansSC-Medium.woff2','woff2'],
  'Smiley Sans':['SmileySans-Oblique.woff2','woff2'],
  'ZCOOL KuaiLe':['ZCOOLKuaiLe-Regular.ttf','truetype'],
  'ZCOOL QingKe HuangYou':['ZCOOLQingKeHuangYou-Regular.ttf','truetype'],
};
export const bundledThemeFontCss = (family='') => family.split(',')
  .map(name=>name.trim().replace(/^['"]|['"]$/g,''))
  .filter(name=>Object.prototype.hasOwnProperty.call(faces,name))
  .map(name=>{
    const [file,format]=faces[name];
    return `@font-face{font-family:"${name}";src:url("${staticFile('fonts/'+file)}") format("${format}");font-weight:100 900;font-style:normal;font-display:block;}`;
  }).join('\n');
