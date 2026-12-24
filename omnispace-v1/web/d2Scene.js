import { icon } from "./common.js"

export function scene(gate, opening) {
  const tv = opening || gate !== "playing",
    fresh = opening || !["fresh", "same_binding"].includes(gate),
    heat = opening || (fresh && gate !== "heating"),
    water = !opening && gate === "water"
  const caption = opening ? "开播，等候复查" : !fresh ? "取暖未知" : heat ? "取暖开启" : "取暖关闭"
  return `<div class="trialScene">
 <svg viewBox="0 0 600 244" aria-hidden="true">
  <defs>
    <linearGradient id="trialWall" x2="0" y2="1"><stop stop-color="#102f32"/><stop offset="1" stop-color="#285350"/></linearGradient>
    <linearGradient id="trialFilm" x2=".2" y2="1"><stop stop-color="#2c8c9d"/><stop offset=".64" stop-color="#a7d6b5"/><stop offset="1" stop-color="#f7cc97"/></linearGradient>
    <radialGradient id="trialLight"><stop stop-color="#ffd89b" stop-opacity=".4"/><stop offset="1" stop-color="#ffd89b" stop-opacity="0"/></radialGradient>
    <radialGradient id="trialScreen"><stop stop-color="#7ad3ca" stop-opacity=".58"/><stop offset="1" stop-color="#59b5ae" stop-opacity="0"/></radialGradient>
    <linearGradient id="trialHeat" x2="0" y2="1"><stop stop-color="#ffba68" stop-opacity=".48"/><stop offset="1" stop-color="#ffc781" stop-opacity="0"/></linearGradient>
    <pattern id="trialTile" width="34" height="30" patternUnits="userSpaceOnUse"><path d="M34 0H0V30" fill="none" stroke="#96c5bd" stroke-width="1" opacity=".34"/></pattern>
  </defs>
  <path fill="url(#trialWall)" d="M0 0H600V244H0z"/>
  <path fill="#122f30" d="M0 213H600V244H0z"/>
  <g stroke="#47736a" stroke-width="1" opacity=".5"><path d="M0 219H600M0 230H600M99 213l-32 31m144-31-8 31m115-31 12 31m120-31 18 31m60-31 42 31"/></g>
  <path fill="#294e4e" d="M366 0H600V213H366z"/><path fill="url(#trialTile)" d="M367 0H600V213H367z"/>
  <path fill="#132f31" d="M349 0h18v217h-18z"/><path fill="#92ada0" d="M349 0h3v213h-3z" opacity=".5"/>
  <g transform="translate(56 0)">
   <ellipse cx="0" cy="121" rx="92" ry="134" fill="url(#trialLight)"/>
   <path d="M0 0v62" stroke="#9d9e83" stroke-width="2"/><circle cy="75" r="10" fill="#ffdb9e"/>
   <path d="M-25 77l12-18h26l12 18Z" fill="#e2b478"/><path d="M-24 77h48" stroke="#ffefd2" stroke-width="3"/>
   <path d="M-9 183q-15-31-28-39 2 39 28 39m-2-8q-8-37 8-48 12 31-8 48m9 6q9-35 27-37-7 31-27 37" fill="#679584"/>
   <path d="M-23 179H8l-4 33h-22z" fill="#c29266"/>
  </g>
  ${tv ? '<ellipse cx="194" cy="109" rx="157" ry="118" fill="url(#trialScreen)"/>' : ""}
  <rect x="102" y="53" width="177" height="104" rx="6" fill="#112a2b" stroke="#68928a"/>
  ${
    tv
      ? `<rect x="108" y="59" width="165" height="91" rx="2" fill="url(#trialFilm)"/>
   <circle cx="226" cy="92" r="15" fill="#ffe3b2"/>
   <path d="M108 112l38-24 18 12 20-8 55 28 34-15v45H108Z" fill="#528d80"/>
   <path d="M108 103l46 17 21-8 36 12 62-26v52H108z" fill="#235764"/>
   <path d="M108 135l35-6 25 3 47-1 58-8v27H108z" fill="#163f47"/>
   <path d="M145 68h15m-3 3h21m52 4h18" stroke="#d9f0db" opacity=".64" stroke-linecap="round"/>`
      : ""
  }
  <path d="M177 157l-6 10h39l-6-10" fill="#102e31"/>
  <rect x="86" y="167" width="217" height="35" rx="3" fill="#926a4f"/>
  <path d="M90 168h207" stroke="#daa879" stroke-width="4"/>
  <path d="M155 171v28m73-28v28m-135 2v12m202-12v12" stroke="#5d5341" stroke-width="4"/>
  <path d="M110 182h14m131 0h14" stroke="#d7a682" stroke-linecap="round"/>
  <rect x="157" y="172" width="69" height="26" fill="#403d34"/>
  <rect x="166" y="179" width="48" height="11" rx="3" fill="#1c3330"/>
  <circle cx="174" cy="184" r="1.6" fill="#92dac0"/>
  <rect x="80" y="202" width="181" height="47" rx="12" fill="#254b43" stroke="#7ba392"/>
  <path d="M143 203v41m57-41v41" stroke="#577b70"/>
  <path d="M0 215h74q10 0 12 12l3 17H0Z" fill="#406c60"/><path d="M251 244v-16q0-14 13-14h37l4 30Z" fill="#406c60"/>
  <path d="M381 87v117h113V96" fill="#56908e" opacity=".26"/>
  <path d="M381 87v123m113-115v115M381 87h77" fill="none" stroke="#99c1ba" stroke-width="2"/>
  <path d="M396 177v-61q0-17 16-17h8" fill="none" stroke="#afcbc1" stroke-width="4"/>
  <path d="M409 105q12-20 25 0" fill="#b1c7b7"/>
  <path d="M412 111l-3 15m11-15v20m9-20 4 15" fill="none" stroke-linecap="round" stroke-width="2" stroke="${water ? "#bfecf0" : "transparent"}"/>
  <rect x="381" y="205" width="113" height="9" rx="3" fill="#95aa9f"/>
  ${
    heat
      ? `<path fill="url(#trialHeat)" d="M447 48H519L583 211H390Z"/>
  <ellipse cx="483" cy="63" rx="112" ry="103" fill="url(#trialLight)"/>
  <path d="M469 63q-5 7 0 14t0 14m14-28q-5 7 0 14t0 14m14-28q-5 7 0 14t0 14" stroke="#ffd296" stroke-width="2.4" fill="none" stroke-linecap="round"/>`
      : ""
  }
  <rect x="433" y="25" width="100" height="27" rx="6" fill="#d0d6bb"/>
  <rect x="441" y="31" width="84" height="14" rx="3" fill="${heat ? "#f09b4a" : "#4f7169"}"/>
  <path d="M445 36h76m-76 5h76" stroke="${heat ? "#ffe39a" : "#819b8f"}" stroke-width="2"/>
  <g fill="#c5d6c4"><rect x="518" y="109" width="51" height="41" rx="9" fill="#749a90" stroke="#bfd5c7"/><rect x="508" y="162" width="72" height="9" rx="3"/>
    <path d="M515 163q4 13 30 13t29-13"/><path d="M544 164v-9h7" fill="none" stroke="#bfd5c7" stroke-width="3"/></g>
  <path d="M515 173h59v36h-59z" fill="#936f54"/><path d="M544 173v35" stroke="#775a45" stroke-width="2"/>
 </svg>
 <div class="trialSceneFoot"><span>${icon("tv", 17)}客厅 · ${tv ? "播放中" : "已暂停"}</span>
 <span>${icon("flame", 17)}浴室 · ${caption}</span></div>
 </div>`
}
