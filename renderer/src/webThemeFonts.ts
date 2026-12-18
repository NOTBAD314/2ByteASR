import {staticFile} from 'remotion';

export const cssFontStack = (family: unknown) => {
  const generic = new Set(['serif','sans-serif','monospace','cursive','fantasy','system-ui','ui-serif','ui-sans-serif','ui-monospace','ui-rounded','emoji','math','fangsong']);
  return String(family || '').split(',').map(n=>n.trim().replace(/^["']|["']$/g,''))
    .filter(Boolean).map(n=>generic.has(n.toLowerCase())?n.toLowerCase():JSON.stringify(n)).join(', ') || 'sans-serif';
};

// Trusted assets only. Model-authored CSS cannot choose an asset URL.
const faces: Record<string, [string,string]> = {
  'Zhuque Fangsong':['ZhuqueFangsong-Regular.woff2','woff2'],
  'ZCOOL XiaoWei':['ZCOOLXiaoWei-Regular.woff2','woff2'],
  'Ma Shan Zheng':['MaShanZheng-Regular.woff2','woff2'],
  'Zhi Mang Xing':['ZhiMangXing-Regular.woff2','woff2'],
  'Orbitron':['Orbitron-Variable.ttf','truetype'],
  'Oxanium':['Oxanium-Variable.ttf','truetype'],
  'Cubic 11':['Cubic11.ttf','truetype'],
  'Source Han Serif SC':['SourceHanSerifSC-Medium.otf','opentype'],
  'Source Han Serif SC Medium':['SourceHanSerifSC-Medium.otf','opentype'],
  'Source Han Sans SC':['SourceHanSansSC-Medium.woff2','woff2'],
  'Source Han Sans SC Heavy':['SourceHanSansSC-Heavy.otf','opentype'],
  '思源黑体 Heavy':['SourceHanSansSC-Heavy.otf','opentype'],
  'Source Han Sans SC Medium':['SourceHanSansSC-Medium.otf','opentype'],
  'Smiley Sans':['SmileySans-Oblique.woff2','woff2'],
  'ZCOOL KuaiLe':['ZCOOLKuaiLe-Regular.ttf','truetype'],
  'ZCOOL QingKe HuangYou':['ZCOOLQingKeHuangYou-Regular.ttf','truetype'],
  // Template decoration only (hud-lock PLAY/REC/time code); a 404 falls back to system mono.
  'JetBrains Mono':['JetBrainsMono-Regular.ttf','truetype'],
};
export const bundledThemeFontCss = (family='') => family.split(',')
  .map(name=>name.trim().replace(/^['"]|['"]$/g,''))
  .filter(name=>Object.prototype.hasOwnProperty.call(faces,name))
  .map(name=>{
    const [file,format]=faces[name];
    const weight = (name === 'Source Han Serif SC' || name === 'Source Han Serif SC Medium') ? '500' : '100 900';
    return `@font-face{font-family:"${name}";src:url("${staticFile('fonts/'+file)}") format("${format}");font-weight:${weight};font-style:normal;font-display:block;}`;
  }).join('\n');
