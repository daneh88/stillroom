export type Theme='system'|'light'|'dark';
const media=window.matchMedia('(prefers-color-scheme: dark)');
export function preference():Theme{
 const value=localStorage.getItem('stillroom.appearance');
 return value==='dark'||value==='light'?value:'system';
}
function apply(){
 const choice=preference();
 document.documentElement.dataset.theme=choice==='system'?(media.matches?'dark':'light'):choice;
}
export function setTheme(theme:Theme){localStorage.setItem('stillroom.appearance',theme);apply()}
export function initialiseTheme(){apply();media.addEventListener('change',apply)}
